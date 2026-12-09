"""Automations: rules the seller switches on once, run on every live sync.

Each store keeps (in its own database) which automations are on, an outbox of WhatsApp messages
ready to send, and an activity log of everything the automations did, so the seller can see
and undo. Shopify write-backs (tags) happen directly; WhatsApp messages are queued with a one-tap
send link (fully automatic sending plugs in here once a WhatsApp Business API number is added).
"""
from __future__ import annotations

from datetime import datetime, timezone

from .db import Database
from .llm import BaseLLM
from .rto import confirmation_message, cod_queue

AUTOMATIONS = {
    "cod_tag_high": ("Tag high-risk COD orders in Shopify",
                     "Adds cod-verify and rto-risk-high to the order, so your packing team holds it."),
    "cod_whatsapp": ("Prepare WhatsApp confirmations for risky COD orders",
                     "Writes a confirmation message (with a UPI nudge) for every high or medium risk COD order."),
    "cart_recovery": ("Recover abandoned carts on WhatsApp",
                      "Writes a friendly reminder with the cart items and the checkout link, 1 hour after abandonment."),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS automations (key TEXT PRIMARY KEY, enabled INTEGER DEFAULT 0, updated_at TEXT);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, ref TEXT UNIQUE, customer TEXT,
    phone TEXT, message TEXT, link TEXT, status TEXT DEFAULT 'ready', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS activity (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def ensure(db: Database) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


def states(db: Database) -> dict[str, bool]:
    ensure(db)
    on = {r["key"]: bool(r["enabled"]) for r in db.query("SELECT key, enabled FROM automations")}
    return {k: on.get(k, False) for k in AUTOMATIONS}


def set_state(db: Database, key: str, enabled: bool) -> None:
    if key not in AUTOMATIONS:
        raise ValueError(f"Unknown automation {key}")
    ensure(db)
    db.execute("INSERT OR REPLACE INTO automations (key, enabled, updated_at) VALUES (?,?,?)",
               (key, int(enabled), datetime.now(timezone.utc).isoformat(timespec="seconds")))
    log(db, "setting", f"{'Turned on' if enabled else 'Turned off'}: {AUTOMATIONS[key][0]}")


def log(db: Database, kind: str, text: str) -> None:
    ensure(db)
    db.execute("INSERT INTO activity (kind, text) VALUES (?,?)", (kind, text))


def activity(db: Database, limit: int = 30) -> list[dict]:
    ensure(db)
    return db.query("SELECT kind, text, created_at FROM activity ORDER BY id DESC LIMIT ?", (limit,))


def outbox(db: Database, status: str | None = "ready") -> list[dict]:
    ensure(db)
    # 'tagged' rows only remember Shopify writes; they are not messages
    if status:
        return db.query("SELECT * FROM outbox WHERE status=? AND kind != 'tagged' ORDER BY id DESC", (status,))
    return db.query("SELECT * FROM outbox WHERE kind != 'tagged' ORDER BY id DESC LIMIT 100")


def order_actions(db: Database) -> dict[str, dict]:
    """What has already happened to each order: tags confirmed by Shopify, WhatsApp drafts and their status."""
    ensure(db)
    out: dict[str, dict] = {}
    for r in db.query("SELECT kind, ref, status, message FROM outbox WHERE kind IN ('tagged','cod_confirm')"):
        oid = r["ref"].split(":", 1)[1]
        if r["kind"] == "tagged":
            out.setdefault(oid, {})["tagged"] = r["message"] or "cod-verify"
        else:
            out.setdefault(oid, {})["draft"] = r["status"]
    return out


def last_result(db: Database, key: str) -> dict | None:
    """Latest activity line for one automation, for its status card."""
    ensure(db)
    pat = {"cod_tag_high": "%tag%", "cod_whatsapp": "%confirmation%", "cart_recovery": "%cart%"}[key]
    return db.one("SELECT text, kind, created_at FROM activity WHERE kind IN ('automation','failed','shopify') "
                  "AND text LIKE ? ORDER BY id DESC LIMIT 1", (pat,))


def queue_message(db: Database, kind: str, ref: str, customer: str, phone: str, message: str,
                  link: str | None = None) -> bool:
    """Add a message to the outbox once per (kind, ref). Returns False if it was already queued."""
    ensure(db)
    try:
        db.execute("INSERT INTO outbox (kind, ref, customer, phone, message, link) VALUES (?,?,?,?,?,?)",
                   (kind, f"{kind}:{ref}", customer, phone, message, link))
    except Exception:  # noqa: BLE001 - UNIQUE(ref): already queued
        return False
    return True


def mark(db: Database, outbox_id: int, status: str) -> None:
    db.execute("UPDATE outbox SET status=? WHERE id=?", (status, outbox_id))


def cart_message(llm: BaseLLM, cart: dict, store_name: str) -> str:
    first = (cart.get("customer_name") or "there").split()[0]
    items = ", ".join(cart.get("items") or ["your items"])
    if not llm.offline:
        try:
            text = (llm.chat([{"role": "system", "content": "ROLE: messenger"}, {"role": "user", "content": (
                f"Write a short, warm WhatsApp message (max 45 words) from '{store_name}' to {first}, who left "
                f"{items} (₹{cart['total']:,.0f}) in their cart. Mention the items, offer help with size or payment, "
                "and end with the line 'Complete your order:'. No markdown, no link, no emojis except one.")}],
                label="cart_recovery").content or "").strip()
            if text:
                return f"{text}\n{cart['url']}"
        except Exception:  # noqa: BLE001
            pass
    return (f"Hi {first}! You left {items} in your cart at {store_name} (₹{cart['total']:,.0f}). Need help with the "
            f"size or payment? Reply here and we'll sort it out.\nComplete your order: {cart['url']}")


def run(reg, store_id: str, carts: list[dict] | None = None) -> list[str]:
    """Run every enabled automation once. Idempotent: each order/cart is handled only once."""
    svc = reg.service(store_id)
    db, done = svc.db, []
    on = states(db)
    if not any(on.values()):
        return done
    name = reg.get(store_id)["name"]
    risky = [o for o in cod_queue(db) if o["level"] in ("high", "medium")]
    if on["cod_tag_high"] and reg.is_shopify(store_id):
        for o in (o for o in risky if o["level"] == "high"):
            if queue_message(db, "tagged", o["order_id"], o.get("customer_name") or "", "", "", None):
                try:
                    reg.tag_order(store_id, o["order_id"], ["cod-verify", "rto-risk-high"])
                    done.append(f"Tagged {o['order_id']} in Shopify (risk {o['score']}/100)")
                except Exception as err:  # noqa: BLE001
                    db.execute("DELETE FROM outbox WHERE ref=?", (f"tagged:{o['order_id']}",))
                    done.append(f"Couldn't tag {o['order_id']}: {err}")
    if on["cod_whatsapp"]:
        for o in risky:
            if not o.get("phone"):
                continue
            msg = confirmation_message(reg.llm, o, name, "english")
            if queue_message(db, "cod_confirm", o["order_id"], o.get("customer_name") or "", o["phone"], msg):
                done.append(f"Prepared a WhatsApp confirmation for {o['order_id']} ({o['level']} risk)")
    if on["cart_recovery"] and carts:
        now = datetime.now(timezone.utc)
        for c in carts:
            age_h = (now - datetime.fromisoformat(c["created"].replace("Z", "+00:00"))).total_seconds() / 3600
            if age_h < 1 or not c.get("phone"):
                continue
            if queue_message(db, "cart", c["id"], c["customer_name"], c["phone"], cart_message(reg.llm, c, name),
                             c["url"]):
                done.append(f"Prepared a cart-recovery message for {c['customer_name']} (₹{c['total']:,.0f})")
    for line in done:
        log(db, "automation", line)
    return done
