"""The support workflow as a LangGraph state machine.

Design choice: a *hybrid* of workflow and agent. Predictable, high-stakes paths
(order lookup, refunds, cancellations) are fixed graph edges with deterministic
business rules; the open-ended path (policy / other questions) is a tool-using
agent. This is how production support bots are usually built: autonomy where
it's safe, determinism where money is involved.

  START -> guard_input -> triage --+--> escalate --------------------------------+
               |                   +--> clarify ---------------------------------+
               |                   +--> order_lookup -> order_status ------------+
               |                   |              +--> refund_check -> auto_refund ----+
               |                   |              |          +-> request_approval ---------------------------+
               |                   |              +--> cancel -------------------+
               |                   +--> cache_lookup -> policy_agent ------------+
               |                                                                 v
               +----(blocked)----------------------------------------------> compose -> guard_output -> END

Refunds above the auto-approve limit start a second, long-running workflow (ApprovalGraph):
  wait_for_human (interrupt - may wait hours, state checkpointed in SQLite) -> apply_decision -> notify
The customer can keep chatting meanwhile; the decision is posted back into their conversation.
"""
from __future__ import annotations

import functools
import operator
import re
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agents import PolicyAgent, cited_refs, compose_reply, run_triage, summarise
from .guardrails import check_user_input, grounding_violations, redact_pii
from .knowledge import PolicyKnowledgeBase, SemanticCache
from .llm import BaseLLM, MockLLM
from .observability import current_tracer
from .fraud import assess_refund_risk
from .services import SupportServices
from .templates import render_reply

ORDER_INTENTS = {"order_status", "refund_request", "cancel_order"}
_PRONOUN = re.compile(r"\b(it|this|that|same|the order|uska|iska|woh|ye)\b", re.I)
ORDER_FIELDS = ("order_id", "product", "category", "amount", "payment_method", "status", "order_date",
                "expected_date", "delivered_date", "courier", "tracking_id", "is_delayed", "customer_id")


class SupportState(TypedDict, total=False):
    customer_id: str
    customer_name: str
    thread_id: str
    message: str
    history: Annotated[list[dict], operator.add]
    last_order_id: str | None
    triage: dict
    order: dict | None
    orders: list[dict]
    eligibility: dict | None
    refund: dict | None
    ticket: dict | None
    policy: dict | None
    photo_verdict: dict | None
    photo_path: str | None
    risk: dict | None
    outcome: str
    facts: dict
    reply: str
    path: list[str]
    blocked: bool


def node(name: str):
    """Decorator: trace the node and append it to the execution path."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, state: SupportState) -> dict:
            with current_tracer().span("node", name):
                update = fn(self, state) or {}
            update["path"] = state.get("path", []) + [name]
            return update
        return wrapper
    return deco


class SupportGraph:
    def __init__(self, llm: BaseLLM, services: SupportServices, kb: PolicyKnowledgeBase,
                 cache: SemanticCache | None, checkpointer, max_agent_steps: int = 5):
        self.llm, self.services, self.kb, self.cache = llm, services, kb, cache
        self.policy_agent = PolicyAgent(llm, kb, services, max_agent_steps)
        self.app = self._build().compile(checkpointer=checkpointer)

    # ------------------------------------------------------------------ nodes
    @node("guard_input")
    def guard_input(self, s: SupportState) -> dict:
        ok, reason = check_user_input(s["message"])
        if ok:
            return {"blocked": False}
        with current_tracer().span("guardrail", "input_blocked", reason=reason):
            pass
        return {"blocked": True, "outcome": "blocked",
                "reply": "Sorry, I can't help with that request. I can help with your orders, returns, "
                         "refunds, cancellations and our store policies."}

    @node("triage")
    def triage(self, s: SupportState) -> dict:
        t = run_triage(self.llm, s["message"], s.get("history", [])[:-1])
        # Sellers use their own order-number formats (KK-101, #1043, 100234...). Match any of THIS
        # customer's own order ids that appear in the message (never other customers' orders).
        own = {o["order_id"].upper(): o["order_id"] for o in self.services.list_orders(s["customer_id"], 100)}
        if not t.order_id or t.order_id.upper() not in own:
            text = re.sub(r"\s+", " ", s["message"].upper())
            def pattern(oid: str) -> str:  # "KK-101" also matches "kk 101", "KK101", "#KK-101"
                return r"[\s\-#]*".join(re.escape(p) for p in re.findall(r"[A-Z]+|\d+", oid))
            hits = [oid for oid in own if re.findall(r"[A-Z]+|\d+", oid)
                    and re.search(rf"(?<![A-Z0-9]){pattern(oid)}(?![A-Z0-9])", text)]
            if hits:
                t.order_id = own[max(hits, key=len)]
        if not t.order_id and t.intent in ORDER_INTENTS and s.get("last_order_id") \
                and _PRONOUN.search(s["message"]):
            t.order_id = s["last_order_id"]  # resolve "refund it" using conversation context
        return {"triage": t.model_dump(), "last_order_id": t.order_id or s.get("last_order_id")}

    @node("clarify")
    def clarify(self, s: SupportState) -> dict:
        orders = self.services.list_orders(s["customer_id"])
        return {"outcome": "clarify",
                "orders": [{k: o[k] for k in ("order_id", "product", "amount", "status")} for o in orders]}

    @node("order_lookup")
    def order_lookup(self, s: SupportState) -> dict:
        oid = s["triage"]["order_id"]
        with current_tracer().span("tool", "get_order", order_id=oid):
            order = self.services.get_order(s["customer_id"], oid)
        if order is None:
            return {"order": None, "outcome": "order_not_found"}
        return {"order": {k: order.get(k) for k in ORDER_FIELDS}}

    @node("order_status")
    def order_status(self, s: SupportState) -> dict:
        order, ticket = s["order"], None
        if order.get("is_delayed"):  # proactive: open a logistics ticket for late orders
            ticket = self.services.create_ticket(s["customer_id"], f"Delayed delivery for {order['order_id']}",
                                                 "medium", order["order_id"], "delivery_delay", s["thread_id"])
        return {"outcome": "order_status", "ticket": ticket}

    @node("refund_check")
    def refund_check(self, s: SupportState) -> dict:
        photo = s.get("photo_verdict")
        photo_confirms = bool(photo and photo.get("damaged") and photo.get("confidence", 0) >= 0.7
                              and photo.get("matches_product", True))
        claims_damage = bool(s["triage"].get("damaged")) or bool(s.get("photo_path"))
        with current_tracer().span("tool", "check_refund_eligibility", order_id=s["order"]["order_id"]):
            el = self.services.check_refund_eligibility(s["order"], damaged=claims_damage or photo_confirms)
        if not el["eligible"]:
            return {"eligibility": el, "outcome": "refund_denied"}
        with current_tracer().span("tool", "assess_refund_risk") as sp:
            risk = assess_refund_risk(self.services.db, s["customer_id"], s["order"], claims_damage, photo,
                                      self.services.today)
            sp.detail.update(score=risk["score"], level=risk["level"])
        # A damage exception that rests on an unverified photo also needs a human look.
        unverified_photo = (bool(s.get("photo_path")) and not photo
                            and s["order"]["category"] in self.services.rules.non_returnable_categories)
        el = el | {"review_reason": "amount" if el["requires_approval"] else
                   "verification" if risk["level"] == "high" or unverified_photo else None}
        el["needs_review"] = el["review_reason"] is not None
        return {"eligibility": el, "risk": risk}

    @node("auto_refund")
    def auto_refund(self, s: SupportState) -> dict:
        with current_tracer().span("tool", "create_refund", mode="auto"):
            refund = self.services.create_refund(s["customer_id"], s["order"], s["eligibility"]["amount"],
                                                 s["triage"].get("reason") or s["eligibility"]["reason"],
                                                 "approved", s["thread_id"], s.get("risk"),
                                                 s.get("photo_verdict"), s.get("photo_path"))
        return {"refund": refund, "outcome": "refund_auto_approved"}

    @node("request_approval")
    def request_approval(self, s: SupportState) -> dict:
        # Records the pending refund; the SupportService then starts a separate ApprovalGraph
        # run that pauses (interrupt) until a human decides. The chat itself never blocks.
        with current_tracer().span("tool", "create_refund", mode="pending_approval"):
            refund = self.services.create_refund(s["customer_id"], s["order"], s["eligibility"]["amount"],
                                                 s["triage"].get("reason") or s["eligibility"]["reason"],
                                                 "pending_approval", s["thread_id"], s.get("risk"),
                                                 s.get("photo_verdict"), s.get("photo_path"))
        return {"refund": refund, "outcome": "refund_pending"}

    @node("cancel")
    def cancel(self, s: SupportState) -> dict:
        with current_tracer().span("tool", "cancel_order", order_id=s["order"]["order_id"]):
            result = self.services.cancel_order(s["customer_id"], s["order"])
        if result["cancelled"]:
            return {"outcome": "cancelled", "order": {**s["order"], "status": "cancelled"}}
        return {"outcome": "cancel_denied", "eligibility": {"eligible": False, "reason": result["reason"]}}

    @node("escalate")
    def escalate(self, s: SupportState) -> dict:
        t = s["triage"]
        summary = summarise(self.llm, s.get("history", []))
        priority = "high" if t["sentiment"] == "angry" or t["urgency"] == "high" else "medium"
        with current_tracer().span("tool", "create_ticket", priority=priority):
            ticket = self.services.create_ticket(s["customer_id"], summary, priority, t.get("order_id"),
                                                 "complaint" if t["sentiment"] == "angry" else "handoff",
                                                 s["thread_id"])
        return {"ticket": ticket, "outcome": "escalated"}

    @node("cache_lookup")
    def cache_lookup(self, s: SupportState) -> dict:
        if self.cache is None or s["triage"]["intent"] != "policy_question":
            return {}
        with current_tracer().span("cache", "semantic_cache") as sp:
            hit = self.cache.lookup(s["message"])
            sp.detail["hit"] = bool(hit)
        if not hit:
            return {}
        return {"policy": {"answer": hit[0], "citations": [], "from_cache": True, "similarity": round(hit[1], 3)},
                "reply": hit[0], "outcome": "policy_answer"}

    @node("policy_agent")
    def policy_agent_node(self, s: SupportState) -> dict:
        try:
            res = self.policy_agent.run(s["customer_id"], s["message"], s.get("history", [])[:-1])
        except Exception as err:  # LLM down / rate-limited / bad key: answer from the policies directly
            with current_tracer().span("guardrail", "policy_agent_fallback", error=str(err)[:200]):
                res = self._fallback_policy_answer(s["message"])
        refs = cited_refs(res.answer)
        citations = [c | {"cited": c["ref"] in refs} for c in res.citations]
        customer_specific = any(t != "search_policy" for t in res.tools_used)
        if self.cache and refs and not customer_specific and s["triage"]["intent"] == "policy_question":
            self.cache.store(s["message"], res.answer)
        return {"policy": {"answer": res.answer, "citations": citations, "from_cache": False,
                           "tools_used": res.tools_used},
                "reply": res.answer, "outcome": "policy_answer"}

    @node("compose")
    def compose(self, s: SupportState) -> dict:
        facts = self._facts(s)
        if s.get("outcome") in ("blocked", "policy_answer"):
            return {"facts": facts}
        try:
            reply = compose_reply(self.llm, s["message"], facts)
        except Exception:
            reply = ""
        return {"facts": facts, "reply": reply or render_reply(facts), "outcome": facts["outcome"]}

    @node("guard_output")
    def guard_output(self, s: SupportState) -> dict:
        reply, facts = s.get("reply", ""), s.get("facts", {})
        if s.get("outcome") not in ("blocked", "policy_answer"):
            issues = grounding_violations(reply, facts)
            if issues:  # never let a hallucinated amount/id reach the customer
                with current_tracer().span("guardrail", "grounding_fallback", issues=issues):
                    reply = render_reply(facts)
        reply = redact_pii(reply)
        return {"reply": reply, "history": [{"role": "assistant", "content": reply}]}

    # ------------------------------------------------------------------ helpers
    def _fallback_policy_answer(self, question: str):
        from .agents import PolicyAgentResult
        from .guardrails import sanitize_document
        from .llm import _extractive_answer

        passages = self.kb.search(question, k=3)
        citations = [{"ref": i, "source": p.source, "text": p.text} for i, p in enumerate(passages, 1)]
        evidence = "\n".join(f"[{c['ref']}] {c['source']}\n{sanitize_document(c['text'])}" for c in citations)
        return PolicyAgentResult(_extractive_answer(evidence, question), citations, ["search_policy"])

    def _facts(self, s: SupportState) -> dict[str, Any]:
        t = s.get("triage") or {}
        outcome = s.get("outcome") or ("greeting" if t.get("intent") == "greeting" else "unsupported")
        facts = {"customer_name": s.get("customer_name"), "outcome": outcome, "sentiment": t.get("sentiment"),
                 "language": t.get("language", "english"), "auto_limit": self.services.auto_refund_limit}
        if s.get("order"):
            facts["order"] = {k: v for k, v in s["order"].items() if k != "customer_id"}
        if outcome == "order_not_found":
            facts["requested_order_id"] = t.get("order_id")
        for key in ("eligibility", "ticket", "orders"):
            if s.get(key):
                facts[key] = s[key]
        if s.get("refund"):
            facts["refund"] = {k: s["refund"].get(k) for k in ("refund_id", "amount", "status", "timeline", "note")}
            facts["refund"]["review_reason"] = (s.get("eligibility") or {}).get("review_reason")
        if s.get("photo_verdict"):  # what the vision model saw (never the risk score: that stays internal)
            facts["photo_check"] = {k: s["photo_verdict"].get(k) for k in ("damaged", "description")}
        if s.get("ticket"):
            facts["ticket"] = {k: s["ticket"].get(k) for k in ("ticket_id", "priority", "category")}
        return facts

    # ------------------------------------------------------------------ routing
    @staticmethod
    def route_after_guard(s: SupportState) -> str:
        return "compose" if s.get("blocked") else "triage"

    @staticmethod
    def route_after_triage(s: SupportState) -> str:
        t = s["triage"]
        if t["intent"] == "human_handoff" or t["sentiment"] == "angry":
            return "escalate"
        if t["intent"] in ORDER_INTENTS:
            return "order_lookup" if t.get("order_id") else "clarify"
        if t["intent"] == "greeting":
            return "compose"
        return "cache_lookup"

    @staticmethod
    def route_after_lookup(s: SupportState) -> str:
        if s.get("order") is None:
            return "compose"
        return {"order_status": "order_status", "refund_request": "refund_check",
                "cancel_order": "cancel"}[s["triage"]["intent"]]

    @staticmethod
    def route_after_refund_check(s: SupportState) -> str:
        el = s["eligibility"]
        if not el["eligible"]:
            return "compose"
        return "request_approval" if el.get("needs_review", el["requires_approval"]) else "auto_refund"

    @staticmethod
    def route_after_cache(s: SupportState) -> str:
        return "compose" if s.get("outcome") == "policy_answer" else "policy_agent"

    def _build(self) -> StateGraph:
        g = StateGraph(SupportState)
        for name, fn in [("guard_input", self.guard_input), ("triage", self.triage), ("clarify", self.clarify),
                         ("order_lookup", self.order_lookup), ("order_status", self.order_status),
                         ("refund_check", self.refund_check), ("auto_refund", self.auto_refund),
                         ("request_approval", self.request_approval),
                         ("cancel", self.cancel), ("escalate", self.escalate), ("cache_lookup", self.cache_lookup),
                         ("policy_agent", self.policy_agent_node), ("compose", self.compose),
                         ("guard_output", self.guard_output)]:
            g.add_node(name, fn)
        g.add_edge(START, "guard_input")
        g.add_conditional_edges("guard_input", self.route_after_guard, ["compose", "triage"])
        g.add_conditional_edges("triage", self.route_after_triage,
                                ["escalate", "order_lookup", "clarify", "compose", "cache_lookup"])
        g.add_conditional_edges("order_lookup", self.route_after_lookup,
                                ["compose", "order_status", "refund_check", "cancel"])
        g.add_conditional_edges("refund_check", self.route_after_refund_check,
                                ["compose", "request_approval", "auto_refund"])
        g.add_conditional_edges("cache_lookup", self.route_after_cache, ["compose", "policy_agent"])
        for n in ("clarify", "order_status", "auto_refund", "request_approval", "cancel", "escalate",
                  "policy_agent"):
            g.add_edge(n, "compose")
        g.add_edge("compose", "guard_output")
        g.add_edge("guard_output", END)
        return g

    def mermaid(self) -> str:
        return self.app.get_graph().draw_mermaid()


class ApprovalState(TypedDict, total=False):
    customer_id: str
    customer_name: str
    conversation_thread_id: str
    order: dict
    refund: dict
    eligibility: dict
    decision: dict
    outcome: str
    facts: dict
    reply: str


class ApprovalGraph:
    """Human-in-the-loop refund approval as its own durable workflow (one thread per refund)."""

    def __init__(self, llm: BaseLLM, services: SupportServices, checkpointer):
        self.llm, self.services = llm, services
        g = StateGraph(ApprovalState)
        g.add_node("wait_for_human", self.wait_for_human)
        g.add_node("apply_decision", self.apply_decision)
        g.add_node("notify", self.notify)
        g.add_edge(START, "wait_for_human")
        g.add_edge("wait_for_human", "apply_decision")
        g.add_edge("apply_decision", "notify")
        g.add_edge("notify", END)
        self.app = g.compile(checkpointer=checkpointer)

    def wait_for_human(self, s: ApprovalState) -> dict:
        # interrupt() pauses here. On resume LangGraph re-runs this node from the top and
        # interrupt() returns the human's answer - so this node must have NO side effects.
        r, o = s["refund"], s["order"]
        decision = interrupt({"type": "refund_approval", "refund_id": r["refund_id"], "order_id": o["order_id"],
                              "customer_id": s["customer_id"], "product": o["product"], "amount": r["amount"],
                              "reason": r.get("reason"), "policy_basis": s["eligibility"]["reason"]})
        return {"decision": decision}

    def apply_decision(self, s: ApprovalState) -> dict:
        d = s["decision"]
        with current_tracer().span("tool", "decide_refund", decision=d["decision"]):
            refund = self.services.decide_refund(s["refund"]["refund_id"], d["decision"], d["reviewer"],
                                                 d.get("note", ""))
        outcome = "refund_approved_by_human" if refund["status"] == "approved" else "refund_rejected_by_human"
        return {"refund": refund, "outcome": outcome}

    def notify(self, s: ApprovalState) -> dict:
        facts = {"customer_name": s["customer_name"], "outcome": s["outcome"], "language": "english",
                 "order": {k: v for k, v in s["order"].items() if k != "customer_id"},
                 "refund": {k: s["refund"].get(k) for k in ("refund_id", "amount", "status", "timeline", "note")}}
        try:
            reply = compose_reply(self.llm, "(refund decision notification)", facts)
        except Exception:
            reply = ""
        if not reply or grounding_violations(reply, facts):
            reply = render_reply(facts)
        return {"facts": facts, "reply": redact_pii(reply)}


__all__ = ["SupportGraph", "SupportState", "ApprovalGraph", "MockLLM"]
