"""SellerPilot Copilot: talk to your store.

The seller says or types what they want ("tag all risky COD orders", "why are kurtis returned?",
"turn on cart recovery"). The copilot:

1. plans: an LLM turns the request into a validated `CopilotPlan` (one intent + arguments), with a
   keyword router as the offline fallback, so it never guesses free-form actions;
2. answers read-only questions straight away from the store's live data (COD queue, returns,
   abandoned carts, text-to-SQL analyst);
3. *proposes* anything that changes the world (Shopify tags, WhatsApp messages, automations, rules)
   as explicit actions the seller confirms. Nothing is written until they click.
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from . import automations
from .analyst import ask as ask_data
from .insights import returns_report
from .rto import cod_queue, confirmation_message

Intent = Literal["overview", "risky_cod", "returns", "ask_data", "carts", "automation", "set_rule", "help"]
RULE_FIELDS = {"auto_refund_limit_inr": "auto-approve refunds up to ₹", "default_return_window_days": "return window (days)",
               "damage_report_days": "damage report window (days)"}


class CopilotPlan(BaseModel):
    intent: Intent
    level: Literal["high", "medium", "all"] = "all"
    want_tags: bool = False
    want_whatsapp: bool = False
    product: str | None = None
    question: str | None = None
    automation: Literal["cod_tag_high", "cod_whatsapp", "cart_recovery"] | None = None
    enabled: bool | None = None
    rule_field: Literal["auto_refund_limit_inr", "default_return_window_days", "damage_report_days"] | None = None
    rule_value: int | None = Field(None, ge=0, le=100000)


PLANNER = """ROLE: copilot-planner
You turn a small Indian online seller's request into ONE intent for their store assistant. Intents:
- overview: what needs attention today / summary
- risky_cod: cash-on-delivery orders at risk of refusal. Set want_tags if they want orders tagged/flagged in
  Shopify, want_whatsapp if they want customers messaged/confirmed. level = high | medium | all.
- returns: why products are returned / which products to fix (product = a product name if mentioned)
- ask_data: any other question about their orders, revenue, cities, customers (question = their question)
- carts: abandoned carts / cart recovery messages
- automation: turn an automation on or off. automation = cod_tag_high (auto-tag risky COD in Shopify),
  cod_whatsapp (auto WhatsApp confirmations for risky COD), cart_recovery (WhatsApp cart recovery); enabled = true/false
- set_rule: change a store rule. rule_field = auto_refund_limit_inr | default_return_window_days |
  damage_report_days, rule_value = the number
- help: greetings or unclear requests
Return only the JSON object."""


def route(text: str) -> CopilotPlan:
    """Offline planner: keyword rules good enough for the common requests."""
    t = text.lower()
    num = re.search(r"(\d[\d,]*)", t)
    value = int(num.group(1).replace(",", "")) if num else None
    on = not re.search(r"\b(turn off|switch off|disable|stop|pause)\b", t)
    if re.search(r"\b(automat|auto[- ]?tag|automatically|turn on|switch on|enable|turn off|switch off|disable)\b", t):
        key = "cart_recovery" if re.search(r"cart|abandon|checkout", t) else \
            "cod_tag_high" if "tag" in t else "cod_whatsapp" if re.search(r"whatsapp|message|confirm", t) else None
        if key:
            return CopilotPlan(intent="automation", automation=key, enabled=on)
    if value is not None and re.search(r"limit|refund up to|auto[- ]?approve", t):
        return CopilotPlan(intent="set_rule", rule_field="auto_refund_limit_inr", rule_value=value)
    if value is not None and re.search(r"return window|return within|days to return", t):
        return CopilotPlan(intent="set_rule", rule_field="default_return_window_days", rule_value=value)
    if re.search(r"cart|abandon|checkout", t):
        return CopilotPlan(intent="carts", want_whatsapp=True)
    if re.search(r"\bcod\b|rto|risky|refus|cash on delivery|tag", t):
        level = "high" if "high" in t else "medium" if "medium" in t else "all"
        return CopilotPlan(intent="risky_cod", level=level, want_tags="tag" in t or "flag" in t,
                           want_whatsapp=bool(re.search(r"whatsapp|message|confirm", t)))
    if re.search(r"return|returned|refund reason|why .* (back|return)", t):
        prod = re.search(r"(?:why (?:are|is|do)\s+)([a-z0-9 ]+?)(?:\s+(?:returned|coming back|being returned)|\?|$)", t)
        return CopilotPlan(intent="returns", product=prod.group(1).strip() if prod else None)
    if re.search(r"today|overview|summary|what needs|how am i doing|status", t):
        return CopilotPlan(intent="overview")
    if re.fullmatch(r"\W*(hi|hello|hey|namaste|help)\W*", t):
        return CopilotPlan(intent="help")
    return CopilotPlan(intent="ask_data", question=text)


def plan(llm, text: str) -> tuple[CopilotPlan, str]:
    if not llm.offline:
        try:
            return llm.structured(CopilotPlan, PLANNER, text, label="copilot_plan"), "ai"
        except Exception:  # noqa: BLE001 - fall back to rules rather than fail the seller
            pass
    return route(text), "rules"


def _inr(x) -> str:
    return f"₹{int(x or 0):,}"


def run(reg, store_id: str, text: str) -> dict:
    """Answer the request; return proposed actions (never executed here)."""
    p, how = plan(reg.llm, text)
    svc, store = reg.service(store_id), reg.get(store_id)
    db, name = svc.db, store["name"]
    out = {"intent": p.intent, "planned_by": how, "answer": "", "table": None, "actions": [], "previews": []}
    connected = bool(reg.connection(store_id))

    if p.intent == "help":
        out["answer"] = ("I can check risky COD orders, tag them in Shopify, prepare WhatsApp confirmations, recover "
                         "abandoned carts, explain returns, answer questions about your sales, and switch automations "
                         "on or off. Try: \"tag all high-risk COD orders\" or \"why are kurtis returned?\"")
    elif p.intent == "overview":
        q = cod_queue(db)
        high = [o for o in q if o["level"] == "high"]
        rep = returns_report(db, reg.llm)
        pend = svc.pending_approvals()
        top = next((x for x in rep["products"] if not x["low_sample"] and x["returns"]), None)
        bits = [f"{len(high)} of {len(q)} COD orders waiting to ship are high risk ({_inr(sum(o['amount'] for o in high))})"
                if q else "no COD orders are waiting to ship",
                f"{len(pend)} refund{'s' if len(pend) != 1 else ''} waiting for your approval" if pend else "no refunds waiting",
                f"{top['product']} is your most-returned product ({top['return_rate']:.0%}, mostly {top['top_theme'].lower()})"
                if top else "returns look normal"]
        out["answer"] = "Today: " + "; ".join(bits) + "."
        if high:
            out["actions"].append({"kind": "queue_cod", "label": f"Prepare WhatsApp confirmations for {len(high)} high-risk orders",
                                   "args": {"order_ids": [o["order_id"] for o in high]}})
    elif p.intent == "risky_cod":
        q = [o for o in cod_queue(db) if o["level"] != "low" and (p.level == "all" or o["level"] == p.level)]
        if not q:
            out["answer"] = "No risky COD orders right now. Every COD order waiting to ship looks safe."
        else:
            out["answer"] = (f"{len(q)} risky COD order{'s' if len(q) > 1 else ''} worth {_inr(sum(o['amount'] for o in q))}. "
                             f"Riskiest: {q[0]['order_id']} ({q[0]['score']}/100) because {q[0]['reasons'][0].split(': ', 1)[-1]}.")
            out["table"] = [{"Order": o["order_id"], "Customer": o.get("customer_name"), "City": o.get("city"),
                             "Amount": _inr(o["amount"]), "Risk": f"{o['score']}/100 {o['level']}"} for o in q]
            ids = [o["order_id"] for o in q]
            if connected:
                out["actions"].append({"kind": "tag_orders", "label": f"Tag {len(ids)} order{'s' if len(ids) > 1 else ''} "
                                       "\"cod-verify\" in Shopify", "args": {"order_ids": ids}})
            with_phone = [o for o in q if o.get("phone")]
            if with_phone:
                out["actions"].append({"kind": "queue_cod", "label": f"Prepare WhatsApp confirmations for "
                                       f"{len(with_phone)} customer{'s' if len(with_phone) > 1 else ''}",
                                       "args": {"order_ids": [o["order_id"] for o in with_phone]}})
                for o in with_phone[:2]:
                    out["previews"].append({"customer": o.get("customer_name"), "phone": o["phone"],
                                            "message": confirmation_message(reg.llm, o, name, "english")})
            if not p.want_tags and not p.want_whatsapp and connected:
                out["answer"] += " I can tag them in Shopify or prepare WhatsApp confirmations."
    elif p.intent == "returns":
        rep = returns_report(db, reg.llm)
        prods = [x for x in rep["products"] if x["returns"] and not x["low_sample"]]
        if p.product:
            match = [x for x in rep["products"] if p.product.lower().rstrip("s") in x["product"].lower()]
            prods = match or prods
        if not prods:
            out["answer"] = "Not enough delivered orders yet to see a return pattern (I need at least 5 per product)."
        else:
            x = prods[0]
            out["answer"] = (f"{x['product']}: {x['return_rate']:.0%} returned ({x['returns']} of {x['delivered']}), "
                             f"{x['top_share']:.0%} of them because of {x['top_theme'].lower()}. Fix: {x['fix']} "
                             f"That could save about {_inr(x['est_monthly_saving_inr'])} a month.")
            out["table"] = [{"Product": y["product"], "Returned": f"{y['return_rate']:.0%}", "Main reason": y["top_theme"],
                             "Saving/month": _inr(y["est_monthly_saving_inr"])} for y in prods[:6]]
            out["actions"].append({"kind": "listing_fix", "label": f"Write the listing fix for {x['product']}",
                                   "args": {"product": x["product"]}})
    elif p.intent == "ask_data":
        r = ask_data(reg.llm, db, p.question or text)
        out["answer"] = r["answer"]
        if r.get("rows"):
            out["table"] = [dict(zip(r["columns"], row)) for row in r["rows"][:20]]
        out["sql"] = r.get("sql")
    elif p.intent == "carts":
        if not connected:
            out["answer"] = "Connect your store to Shopify first; abandoned carts come straight from Shopify."
        else:
            carts = reg.carts(store_id)
            with_phone = [c for c in carts if c.get("phone")]
            out["answer"] = (f"{len(carts)} abandoned cart{'s' if len(carts) != 1 else ''} in the last 7 days worth "
                             f"{_inr(sum(c['total'] for c in carts))}; {len(with_phone)} have a phone number for WhatsApp."
                             if carts else "No abandoned carts in the last 7 days.")
            out["table"] = [{"Customer": c["customer_name"], "Items": ", ".join(c["items"]), "Value": _inr(c["total"]),
                             "Phone": "yes" if c["phone"] else "no"} for c in carts] or None
            if with_phone:
                out["actions"].append({"kind": "queue_carts", "label": f"Prepare {len(with_phone)} WhatsApp recovery "
                                       f"message{'s' if len(with_phone) > 1 else ''}",
                                       "args": {"cart_ids": [c["id"] for c in with_phone]}})
                for c in with_phone[:2]:
                    out["previews"].append({"customer": c["customer_name"], "phone": c["phone"],
                                            "message": automations.cart_message(reg.llm, c, name)})
            out["actions"].append({"kind": "set_automation", "label": "Do this automatically for every new cart",
                                   "args": {"key": "cart_recovery", "enabled": True}})
    elif p.intent == "automation":
        key = p.automation or "cod_whatsapp"
        enabled = True if p.enabled is None else p.enabled
        title = automations.AUTOMATIONS[key][0]
        current = automations.states(db)[key]
        if current == enabled:
            out["answer"] = f"\"{title}\" is already {'on' if enabled else 'off'}."
        else:
            out["answer"] = (f"{'Turn on' if enabled else 'Turn off'} \"{title}\"? "
                             f"{automations.AUTOMATIONS[key][1] if enabled else ''}").strip()
            out["actions"].append({"kind": "set_automation", "label": f"{'Turn on' if enabled else 'Turn off'}: {title}",
                                   "args": {"key": key, "enabled": enabled}})
    elif p.intent == "set_rule":
        field, value = p.rule_field, p.rule_value
        if not field or value is None:
            out["answer"] = "Which rule, and what number? For example: \"auto-approve refunds up to ₹1500\"."
        else:
            old = getattr(store["rules"], field)
            out["answer"] = f"Change {RULE_FIELDS[field]} from {old} to {value}?"
            out["actions"].append({"kind": "set_rule", "label": f"Set {RULE_FIELDS[field]} to {value}",
                                   "args": {"field": field, "value": value}})
    automations.log(db, "copilot", f"Asked: {text[:120]}")
    return out


def execute(reg, store_id: str, action: dict) -> str:
    """Carry out one action the seller confirmed. Returns a one-line result."""
    kind, a = action["kind"], action.get("args") or {}
    svc, store = reg.service(store_id), reg.get(store_id)
    db = svc.db
    if kind == "tag_orders":
        ok, failed, why = [], [], ""
        for oid in a["order_ids"]:
            try:
                reg.tag_order(store_id, oid, ["cod-verify"])
                ok.append(oid)
            except Exception as err:  # noqa: BLE001
                failed.append(oid)
                why = why or str(err)
        if not ok:  # nothing happened: say so, never report success
            raise RuntimeError(f"Nothing was tagged. {why}")
        msg = f"Tagged {len(ok)} order{'s' if len(ok) != 1 else ''} in Shopify" + (
            f". Couldn't tag {', '.join(failed)}: {why}" if failed else "")
    elif kind == "queue_cod":
        by_id = {o["order_id"]: o for o in cod_queue(db)}
        n = sum(automations.queue_message(db, "cod_confirm", oid, by_id[oid].get("customer_name") or "", by_id[oid]["phone"],
                                          confirmation_message(reg.llm, by_id[oid], store["name"], "english"))
                for oid in a["order_ids"] if oid in by_id and by_id[oid].get("phone"))
        msg = f"Prepared {n} WhatsApp confirmation{'s' if n != 1 else ''}. Send them from Automations → Outbox."
    elif kind == "queue_carts":
        carts = {c["id"]: c for c in reg.carts(store_id)}
        n = sum(automations.queue_message(db, "cart", cid, carts[cid]["customer_name"], carts[cid]["phone"],
                                          automations.cart_message(reg.llm, carts[cid], store["name"]), carts[cid]["url"])
                for cid in a["cart_ids"] if cid in carts)
        msg = f"Prepared {n} cart-recovery message{'s' if n != 1 else ''}. Send them from Automations → Outbox."
    elif kind == "set_automation":
        automations.set_state(db, a["key"], bool(a["enabled"]))
        msg = f"{'Turned on' if a['enabled'] else 'Turned off'}: {automations.AUTOMATIONS[a['key']][0]}"
    elif kind == "set_rule":
        rules = store["rules"].model_copy(update={a["field"]: int(a["value"])})
        reg.update_rules(store_id, type(store["rules"]).model_validate(rules.model_dump()))
        msg = f"Updated: {RULE_FIELDS[a['field']]} {a['value']}"
    elif kind == "listing_fix":
        from .insights import draft_listing_fix
        prod = next((x for x in returns_report(db, reg.llm)["products"] if x["product"] == a["product"]), None)
        return draft_listing_fix(reg.llm, prod) if prod else "Product not found."
    else:
        raise ValueError(f"Unknown action {kind}")
    automations.log(db, "copilot", msg)
    reg.persist()
    return msg
