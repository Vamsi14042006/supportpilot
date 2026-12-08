"""SupportService: the application facade used by the API, UI, CLI, MCP server and evals.

Responsibilities: build components, enforce thread ownership, run/stream the graph,
resume it after a human decision, and record analytics for every run.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from langgraph.types import Command

from .config import Settings, settings as default_settings
from .db import Database
from .embeddings import get_embedder
from .graph import ApprovalGraph, SupportGraph
from .knowledge import PolicyKnowledgeBase, SemanticCache
from .llm import BaseLLM, get_llm
from .multimodal import text_to_speech, transcribe_audio, verify_damage_photo
from .schemas import normalise_order_id
from .observability import Tracer, _current
from .schemas import ApprovalDecision, StoreRules
from .services import SupportServices

# Turns fully handled by the AI (no human needed). Approval decisions are human work, not counted.
RESOLVED = {"order_status", "refund_auto_approved", "refund_denied", "cancelled", "cancel_denied",
            "policy_answer", "greeting", "clarify", "order_not_found"}


class SupportService:
    def __init__(self, graph: SupportGraph, approvals: ApprovalGraph, services: SupportServices, db: Database,
                 llm: BaseLLM, data_dir: str | Path = "storage"):
        self.graph, self.approvals, self.services, self.db, self.llm = graph, approvals, services, db, llm
        self.data_dir = Path(data_dir)

    # ---------------------------------------------------------------- factory
    @classmethod
    def create(cls, cfg: Settings | None = None, in_memory: bool = False, llm: BaseLLM | None = None,
               reseed: bool = False, memory_vectors: bool = False,
               rules: "StoreRules | None" = None, seed_if_empty: bool = True) -> "SupportService":
        """in_memory: everything in RAM (tests). memory_vectors: keep the database on disk but build the
        small policy index in RAM - lets the CLI/MCP server run alongside the API, because embedded
        (local-folder) Qdrant allows only one process at a time."""
        cfg = cfg or default_settings
        data = Path(cfg.data_dir)
        db = Database(":memory:" if in_memory else data / "supportpilot.db")
        if reseed or (seed_if_empty and db.is_empty()):
            db.seed()
        embedder = get_embedder(cfg)
        local_vectors = in_memory or memory_vectors
        kb = PolicyKnowledgeBase(embedder, ":memory:" if local_vectors else str(data / "qdrant"),
                                 "" if in_memory else cfg.qdrant_url,  # a Qdrant server handles many processes
                                 cfg.collection)
        if kb.count() == 0:
            kb.index_directory(cfg.policies_dir)
        if in_memory:
            from langgraph.checkpoint.memory import InMemorySaver
            checkpointer = InMemorySaver()
        else:
            from langgraph.checkpoint.sqlite import SqliteSaver
            data.mkdir(parents=True, exist_ok=True)
            checkpointer = SqliteSaver(sqlite3.connect(data / "checkpoints.db", check_same_thread=False))
        services = SupportServices(db, cfg.auto_refund_limit_inr, rules=rules)
        llm = llm or get_llm(cfg)
        cache = SemanticCache(db, embedder, cfg.semantic_cache_threshold)
        graph = SupportGraph(llm, services, kb, cache, checkpointer, cfg.max_agent_steps)
        approvals = ApprovalGraph(llm, services, checkpointer)
        return cls(graph, approvals, services, db, llm, data if not in_memory else Path(tempfile.mkdtemp()))

    # ---------------------------------------------------------------- chat
    def chat(self, customer_id: str, message: str, thread_id: str | None = None, photo: bytes | None = None,
             photo_mime: str = "image/jpeg") -> dict:
        final: dict = {}
        for event in self.stream(customer_id, message, thread_id, photo, photo_mime):
            if event["type"] == "final":
                final = event
        return final

    def transcribe(self, audio: bytes, filename: str = "voice.wav") -> str:
        """Speech -> text (Whisper). Raises NotImplementedError in offline demo mode."""
        return transcribe_audio(self.llm, audio, filename)

    def speak(self, text: str, language: str = "english") -> bytes | None:
        return text_to_speech(text, language)

    def _check_photo(self, customer_id: str, message: str, photo: bytes, mime: str, tracer: Tracer) -> tuple:
        """Save the photo as evidence and ask the vision model what it shows."""
        evidence_dir = self.data_dir / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        path = evidence_dir / f"{uuid.uuid4().hex[:12]}.{'png' if 'png' in mime else 'jpg'}"
        path.write_bytes(photo)
        oid = normalise_order_id(message)
        order = self.services.get_order(customer_id, oid) if oid else None
        token = _current.set(tracer)
        try:
            verdict = verify_damage_photo(self.llm, photo, mime, order["product"] if order else "the ordered item")
        finally:
            _current.reset(token)
        return (verdict.model_dump() if verdict else None), str(path)

    def stream(self, customer_id: str, message: str, thread_id: str | None = None, photo: bytes | None = None,
               photo_mime: str = "image/jpeg") -> Iterator[dict]:
        customer = self.services.get_customer(customer_id)
        if customer is None:
            raise KeyError(f"unknown customer {customer_id}")
        thread_id = thread_id or f"th-{uuid.uuid4().hex[:10]}"
        cfg = {"configurable": {"thread_id": thread_id}}
        snap = self.graph.app.get_state(cfg)
        if snap.values and snap.values.get("customer_id") != customer_id:
            raise PermissionError("this conversation belongs to another customer")
        inputs = {"customer_id": customer_id, "customer_name": customer["name"], "thread_id": thread_id,
                  "message": message, "history": [{"role": "user", "content": message}],
                  "triage": {}, "order": None, "orders": [], "eligibility": None, "refund": None,
                  "ticket": None, "policy": None, "outcome": "", "facts": {}, "reply": "", "path": [],
                  "blocked": False, "photo_verdict": None, "photo_path": None, "risk": None}
        pre_tracer = Tracer()
        if photo:
            verdict, path = self._check_photo(customer_id, message, photo, photo_mime, pre_tracer)
            inputs.update(photo_verdict=verdict, photo_path=path)
            yield {"type": "step", "node": "photo_check",
                   "detail": (f"damaged={verdict['damaged']} ({verdict['confidence']:.0%}): {verdict['description']}"
                              if verdict else "photo saved; AI vision unavailable, a human will review it")}
        yield from self._run(inputs, cfg, thread_id, customer_id, pre_tracer)

    def _start_approval(self, values: dict) -> None:
        """Launch the durable approval workflow; it pauses immediately at interrupt()."""
        refund = values["refund"]
        self.approvals.app.invoke(
            {"customer_id": values["customer_id"], "customer_name": values["customer_name"],
             "conversation_thread_id": values["thread_id"], "order": values["order"], "refund": refund,
             "eligibility": values["eligibility"]},
            {"configurable": {"thread_id": f"approval-{refund['refund_id']}"}})

    def resume_refund(self, refund_id: str, decision: ApprovalDecision) -> dict:
        refund = self.services.get_refund(refund_id)
        if refund is None:
            raise KeyError(refund_id)
        cfg = {"configurable": {"thread_id": f"approval-{refund_id}"}}
        if "wait_for_human" not in (self.approvals.app.get_state(cfg).next or ()):
            raise ValueError(f"refund {refund_id} is not waiting for approval")
        tracer, t0 = Tracer(), time.perf_counter()
        token = _current.set(tracer)
        try:
            result = self.approvals.app.invoke(Command(resume=decision.model_dump()), cfg)
        finally:
            _current.reset(token)
        # Post the decision into the customer's conversation (a notification message).
        conv_cfg = {"configurable": {"thread_id": refund["thread_id"]}}
        self.graph.app.update_state(conv_cfg, {"history": [{"role": "assistant", "content": result["reply"]}]},
                                    as_node="guard_output")
        latency = round((time.perf_counter() - t0) * 1000, 1)
        metrics = tracer.summary() | {"latency_ms": latency}
        self.db.execute("INSERT INTO runs (thread_id, customer_id, intent, outcome, path, latency_ms, tokens, "
                        "cost_usd, cache_hit) VALUES (?,?,?,?,?,?,?,?,0)",
                        (refund["thread_id"], refund["customer_id"], "refund_approval", result["outcome"],
                         json.dumps(["wait_for_human", "apply_decision", "notify"]), latency,
                         metrics["prompt_tokens"] + metrics["completion_tokens"], metrics["cost_usd"]))
        return {"refund": result["refund"], "outcome": result["outcome"], "reply": result["reply"],
                "thread_id": refund["thread_id"], "metrics": metrics}

    def pending_approvals(self) -> list[dict]:
        return self.services.pending_refunds()

    def _run(self, inputs: Any, cfg: dict, thread_id: str, customer_id: str,
             tracer: Tracer | None = None) -> Iterator[dict]:
        tracer, t0 = tracer or Tracer(), time.perf_counter()
        iterator = self.graph.app.stream(inputs, cfg, stream_mode="updates")
        while True:
            token = _current.set(tracer)  # set/reset around each step: safe across threads
            try:
                update = next(iterator)
            except StopIteration:
                break
            finally:
                _current.reset(token)
            for node_name, upd in update.items():
                if node_name == "__interrupt__":
                    yield {"type": "paused", "detail": "waiting for human approval"}
                else:
                    yield {"type": "step", "node": node_name, "detail": _describe(node_name, upd or {})}
        yield {"type": "final", **self._finalize(cfg, thread_id, customer_id, tracer, t0)}

    def _finalize(self, cfg, thread_id, customer_id, tracer: Tracer, t0: float) -> dict:
        snap = self.graph.app.get_state(cfg)
        v = snap.values
        if v.get("outcome") == "refund_pending" and v.get("refund"):
            self._start_approval(v)
        latency = round((time.perf_counter() - t0) * 1000, 1)
        policy = v.get("policy") or {}
        metrics = tracer.summary() | {"latency_ms": latency}
        triage = v.get("triage") or {}
        self.db.execute(
            "INSERT INTO runs (thread_id, customer_id, intent, outcome, path, language, sentiment, latency_ms, "
            "tokens, cost_usd, cache_hit) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (thread_id, customer_id, triage.get("intent", "blocked" if v.get("blocked") else None), v.get("outcome"),
             json.dumps(v.get("path", [])), triage.get("language"), triage.get("sentiment"), latency,
             metrics["prompt_tokens"] + metrics["completion_tokens"], metrics["cost_usd"],
             int(bool(policy.get("from_cache")))))
        return {"thread_id": thread_id, "reply": v.get("reply", ""), "outcome": v.get("outcome"),
                "intent": triage.get("intent"), "language": triage.get("language"),
                "sentiment": triage.get("sentiment"), "path": v.get("path", []),
                "risk": v.get("risk"), "photo_verdict": v.get("photo_verdict"),
                "pending_approval": v.get("outcome") == "refund_pending", "refund": v.get("refund"), "ticket": v.get("ticket"),
                "citations": [c for c in policy.get("citations", []) if c.get("cited")],
                "cache_hit": bool(policy.get("from_cache")), "metrics": metrics, "trace": tracer.to_list()}

    # ---------------------------------------------------------------- read models
    def get_thread(self, customer_id: str, thread_id: str) -> dict:
        snap = self.graph.app.get_state({"configurable": {"thread_id": thread_id}})
        if not snap.values:
            return {"thread_id": thread_id, "messages": []}
        if snap.values.get("customer_id") != customer_id:
            raise PermissionError("this conversation belongs to another customer")
        return {"thread_id": thread_id, "messages": snap.values.get("history", [])}

    def metrics(self) -> dict:
        runs = self.db.query("SELECT * FROM runs WHERE intent IS NOT 'refund_approval'")  # customer turns only
        if not runs:
            return {"conversation_turns": 0}
        outcomes = Counter(r["outcome"] for r in runs)
        lat = sorted(r["latency_ms"] for r in runs)
        policy_runs = [r for r in runs if r["intent"] == "policy_question"]
        n = len(runs)
        return {
            "conversation_turns": n,
            "automation_rate": round(sum(outcomes[o] for o in RESOLVED) / n, 3),
            "escalation_rate": round(outcomes["escalated"] / n, 3),
            "blocked_rate": round(outcomes["blocked"] / n, 3),
            "pending_approvals": len(self.pending_approvals()),
            "open_tickets": len(self.services.list_tickets()),
            "avg_latency_ms": round(statistics.mean(lat), 1),
            "p95_latency_ms": lat[min(n - 1, int(0.95 * n))],
            "cache_hit_rate": round(sum(r["cache_hit"] for r in policy_runs) / len(policy_runs), 3)
            if policy_runs else None,
            "human_decisions": self.db.one("SELECT COUNT(*) AS n FROM runs WHERE intent='refund_approval'")["n"],
            "total_tokens": sum(r["tokens"] or 0 for r in runs),
            "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in runs), 5),
            "refunds_auto_approved_inr": self.db.one(
                "SELECT COALESCE(SUM(amount),0) AS s FROM refunds WHERE status='approved' AND auto_approved=1")["s"],
            "by_intent": dict(Counter(r["intent"] for r in runs)),
            "by_outcome": dict(outcomes),
            "by_language": dict(Counter(r["language"] for r in runs if r["language"])),
        }


def _describe(node: str, upd: dict) -> str:
    if node == "triage":
        t = upd.get("triage", {})
        return (f"intent={t.get('intent')}, sentiment={t.get('sentiment')}, language={t.get('language')}"
                + (f", order={t.get('order_id')}" if t.get("order_id") else ""))
    if node == "order_lookup":
        o = upd.get("order")
        return f"found {o['order_id']} ({o['status']})" if o else "order not found on this account"
    if node == "refund_check":
        el = upd.get("eligibility", {})
        return f"eligible={el.get('eligible')}: {el.get('reason')}"
    if node in ("auto_refund", "request_approval"):
        r = upd.get("refund", {})
        return f"{r.get('refund_id')} ₹{r.get('amount')} status={r.get('status')}"
    if node == "human_approval":
        r = upd.get("refund", {})
        return f"human decision: {r.get('status')} by {r.get('reviewer')}"
    if node == "cache_lookup":
        return "cache hit" if upd.get("policy") else "cache miss"
    if node == "policy_agent":
        p = upd.get("policy", {})
        return f"tools used: {p.get('tools_used')}"
    if node == "escalate":
        t = upd.get("ticket", {})
        return f"ticket {t.get('ticket_id')} priority={t.get('priority')}"
    if node == "guard_input":
        return "blocked" if upd.get("blocked") else "passed"
    if node == "guard_output":
        return "reply verified"
    return upd.get("outcome", "") or "done"
