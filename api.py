"""SupportPilot REST API.   Run:  uvicorn api:app --reload   ->  docs at http://localhost:8000/docs

Auth is simplified for the demo: customers send `X-Customer-Id`, support staff send
`X-Admin-Key`. In production, replace both with JWT/OAuth from your identity provider.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from supportpilot.config import settings
from supportpilot.schemas import ApprovalDecision
from supportpilot.support import SupportService

app = FastAPI(title="SupportPilot API", version="2.0.0",
              description="Agentic AI customer support: LangGraph workflow, RAG over policies, "
                          "human-in-the-loop refunds, guardrails and analytics.")
_service: SupportService | None = None
_lock = threading.Lock()


def get_service() -> SupportService:
    global _service
    with _lock:
        if _service is None:
            _service = SupportService.create()
    return _service


# ---------------- auth & rate limiting ----------------
class RateLimiter:
    """Sliding-window limiter: max `limit` requests per `window` seconds per key."""

    def __init__(self, limit: int = 20, window: float = 60):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def check(self, key: str) -> None:
        now, q = time.time(), self.hits[key]
        while q and q[0] < now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many requests - please wait a minute.")
        q.append(now)


limiter = RateLimiter()


def customer_auth(x_customer_id: str = Header(..., description="Demo auth: C001, C002 or C003")) -> str:
    if get_service().services.get_customer(x_customer_id) is None:
        raise HTTPException(401, "Unknown customer")
    limiter.check(x_customer_id)
    return x_customer_id


def admin_auth(x_admin_key: str = Header(...)) -> None:
    if x_admin_key != settings.admin_api_key:
        raise HTTPException(403, "Invalid admin key")


# ---------------- models ----------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    thread_id: str | None = None
    include_trace: bool = False
    image_base64: str | None = Field(None, description="Optional photo of the item (e.g. damage proof)")
    image_mime: str = "image/jpeg"

    def photo(self) -> bytes | None:
        if not self.image_base64:
            return None
        data = base64.b64decode(self.image_base64, validate=True)
        if len(data) > 8 * 1024 * 1024:
            raise HTTPException(413, "Photo larger than 8 MB")
        return data


# ---------------- customer endpoints ----------------
@app.get("/health")
def health():
    svc = get_service()
    return {"status": "ok", "llm_provider": settings.llm_provider, "model": svc.llm.model,
            "policy_chunks": svc.graph.kb.count()}


@app.post("/chat")
def chat(req: ChatRequest, customer_id: str = Depends(customer_auth)):
    try:
        result = get_service().chat(customer_id, req.message, req.thread_id, req.photo(), req.image_mime)
    except PermissionError as err:
        raise HTTPException(403, str(err))
    if not req.include_trace:
        result.pop("trace", None)
    result.pop("type", None)
    return result


@app.post("/chat/stream")
def chat_stream(req: ChatRequest, customer_id: str = Depends(customer_auth)):
    """Server-Sent Events: one event per graph node, then the final reply."""
    svc = get_service()
    try:
        events = svc.stream(customer_id, req.message, req.thread_id, req.photo(), req.image_mime)
        first = next(events)  # surface auth errors before the stream starts
    except PermissionError as err:
        raise HTTPException(403, str(err))

    def gen():
        for event in (first, *events):
            if not req.include_trace:
                event.pop("trace", None)
            yield f"data: {json.dumps(event, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...), customer_id: str = Depends(customer_auth)):
    """Speech -> text (Whisper). Works in Telugu, Hindi, Tamil, English and many more languages."""
    audio = await file.read()
    try:
        return {"text": get_service().transcribe(audio, file.filename or "voice.wav")}
    except NotImplementedError as err:
        raise HTTPException(501, str(err))


@app.get("/threads/{thread_id}")
def get_thread(thread_id: str, customer_id: str = Depends(customer_auth)):
    try:
        return get_service().get_thread(customer_id, thread_id)
    except PermissionError as err:
        raise HTTPException(403, str(err))


@app.get("/me/orders")
def my_orders(customer_id: str = Depends(customer_auth)):
    return get_service().services.list_orders(customer_id)


# ---------------- support-team (admin) endpoints ----------------
@app.get("/admin/approvals", dependencies=[Depends(admin_auth)])
def pending_approvals():
    return get_service().services.pending_refunds()


@app.post("/admin/approvals/{refund_id}", dependencies=[Depends(admin_auth)])
def decide(refund_id: str, decision: ApprovalDecision):
    try:
        return get_service().resume_refund(refund_id, decision)
    except KeyError:
        raise HTTPException(404, "Refund not found")
    except ValueError as err:
        raise HTTPException(409, str(err))


@app.get("/admin/tickets", dependencies=[Depends(admin_auth)])
def tickets(status: str = "open"):
    return get_service().services.list_tickets(status)


@app.get("/admin/metrics", dependencies=[Depends(admin_auth)])
def metrics():
    return get_service().metrics()


@app.get("/admin/graph", dependencies=[Depends(admin_auth)])
def graph():
    return {"mermaid": get_service().graph.mermaid()}


@app.post("/admin/reset-demo", dependencies=[Depends(admin_auth)])
def reset_demo():
    get_service().db.seed()
    return {"status": "demo data re-seeded"}


@app.get("/customers", dependencies=[Depends(admin_auth)])
def customers():
    return get_service().db.query("SELECT customer_id, name, city, tier FROM customers")
