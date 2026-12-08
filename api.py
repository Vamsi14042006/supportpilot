"""SellerPilot REST API.   Run:  uvicorn api:app --reload   ->  docs at http://localhost:8000/docs

Multi-store: send `X-Store-Id` (default: the "shopverse" demo store). Auth is simplified for
the demo: customers send `X-Customer-Id`, sellers/staff send `X-Admin-Key`. In production,
replace both with JWT/OAuth and per-store admin keys.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from supportpilot.analyst import ask as ask_data
from supportpilot.config import settings
from supportpilot.insights import draft_listing_fix, returns_report
from supportpilot.onboarding import extract_rules
from supportpilot.rto import confirmation_message, cod_queue, store_cod_rto_rate
from supportpilot.schemas import ApprovalDecision, StoreRules
from supportpilot.stores import DEMO_ID, StoreRegistry
from supportpilot.support import SupportService

app = FastAPI(title="SellerPilot API", version="3.0.0",
              description="AI operations team for small sellers: support agent (LangGraph + RAG + voice + photo), "
                          "fraud-risk, COD RTO-risk, returns analyst and safe text-to-SQL, per isolated store.")
_registry: StoreRegistry | None = None
_lock = threading.Lock()


def registry() -> StoreRegistry:
    global _registry
    with _lock:
        if _registry is None:
            _registry = StoreRegistry()
    return _registry


def store_id(x_store_id: str = Header(DEMO_ID, description="Store (tenant) id")) -> str:
    if registry().get(x_store_id) is None:
        raise HTTPException(404, "Unknown store")
    return x_store_id


def get_service(store: str = Depends(store_id)) -> SupportService:
    return registry().service(store)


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


def customer_auth(x_customer_id: str = Header(..., description="Demo store: C001-C004"),
                  svc: SupportService = Depends(get_service)) -> str:
    if svc.services.get_customer(x_customer_id) is None:
        raise HTTPException(401, "Unknown customer")
    limiter.check(f"{svc.store_id}:{x_customer_id}")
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


class NewStore(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    category: str = "general"
    policy_text: str = Field(..., min_length=40, max_length=20000)
    orders_csv: str = Field(..., min_length=10, max_length=5_000_000)
    rules: StoreRules


class PolicyIn(BaseModel):
    policy_text: str = Field(..., min_length=40, max_length=20000)


class Question(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)


# ---------------- platform ----------------
@app.get("/health")
def health():
    reg = registry()
    return {"status": "ok", "llm_provider": settings.llm_provider, "model": reg.llm.model,
            "stores": len(reg.list_stores(include_all=True))}


@app.get("/stores")
def list_stores():
    return registry().list_stores(include_all=True)


@app.post("/onboarding/extract-rules", dependencies=[Depends(admin_auth)])
def onboarding_extract(body: PolicyIn):
    rules, how = extract_rules(registry().llm, body.policy_text)
    return {"rules": rules.model_dump(), "how": how}


@app.post("/stores", dependencies=[Depends(admin_auth)])
def create_store(body: NewStore):
    try:
        sid = registry().create_store(body.name, body.policy_text, body.orders_csv, body.rules, body.category)
    except ValueError as err:
        raise HTTPException(422, str(err))
    return {"store_id": sid}


@app.get("/stores/{sid}/rules", dependencies=[Depends(admin_auth)])
def get_rules(sid: str):
    meta = registry().get(sid) or _404()
    return meta["rules"].model_dump()


@app.put("/stores/{sid}/rules", dependencies=[Depends(admin_auth)])
def put_rules(sid: str, rules: StoreRules):
    registry().get(sid) or _404()
    registry().update_rules(sid, rules)
    return {"status": "saved"}


@app.get("/stores/{sid}/customers", dependencies=[Depends(admin_auth)])
def store_customers(sid: str):
    db = _svc(sid).db
    return db.query("SELECT c.customer_id, c.name, c.city, c.tier, COUNT(o.order_id) AS orders FROM customers c "
                    "JOIN orders o USING(customer_id) GROUP BY c.customer_id ORDER BY MAX(o.order_date) DESC LIMIT 25")


# ---------------- seller agents ----------------
@app.get("/stores/{sid}/cod-risk", dependencies=[Depends(admin_auth)])
def cod_risk(sid: str):
    db = _svc(sid).db
    pre = db.one("SELECT SUM(status='rto') AS r, COUNT(*) AS n FROM orders WHERE payment_method!='COD' AND status IN "
                 "('rto','delivered')")
    return {"orders": cod_queue(db), "cod_rto_rate": store_cod_rto_rate(db),
            "prepaid_rto_rate": (pre["r"] or 0) / pre["n"] if pre and pre["n"] else None}


@app.post("/stores/{sid}/cod-risk/{order_id}/message", dependencies=[Depends(admin_auth)])
def cod_message(sid: str, order_id: str, language: str = "english"):
    risk = next((o for o in cod_queue(_svc(sid).db) if o["order_id"] == order_id), None)
    if risk is None:
        raise HTTPException(404, "No COD order waiting to ship with that id")
    return {"message": confirmation_message(registry().llm, risk, registry().get(sid)["name"], language)}


@app.get("/stores/{sid}/insights", dependencies=[Depends(admin_auth)])
def insights(sid: str, days: int = 180):
    return returns_report(_svc(sid).db, registry().llm, days=max(7, min(days, 730)))


@app.post("/stores/{sid}/insights/listing-fix", dependencies=[Depends(admin_auth)])
def listing_fix(sid: str, product: dict):
    return {"text": draft_listing_fix(registry().llm, product)}


@app.post("/stores/{sid}/ask", dependencies=[Depends(admin_auth)])
def ask(sid: str, body: Question):
    out = ask_data(registry().llm, _svc(sid).db, body.question)
    return out | {"rows": [list(r) for r in out["rows"]]}


@app.get("/stores/{sid}/trends", dependencies=[Depends(admin_auth)])
def trends(sid: str):
    from supportpilot.analyst import trends as store_trends
    return store_trends(_svc(sid).db)


def _svc(sid: str) -> SupportService:
    if registry().get(sid) is None:
        _404()
    return registry().service(sid)


def _404():
    raise HTTPException(404, "Unknown store")


# ---------------- customer endpoints ----------------
@app.post("/chat")
def chat(req: ChatRequest, customer_id: str = Depends(customer_auth), svc: SupportService = Depends(get_service)):
    try:
        result = svc.chat(customer_id, req.message, req.thread_id, req.photo(), req.image_mime)
    except PermissionError as err:
        raise HTTPException(403, str(err))
    registry().persist()
    if not req.include_trace:
        result.pop("trace", None)
    result.pop("type", None)
    return result


@app.post("/chat/stream")
def chat_stream(req: ChatRequest, customer_id: str = Depends(customer_auth),
                svc: SupportService = Depends(get_service)):
    """Server-Sent Events: one event per graph node, then the final reply."""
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
        registry().persist()

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...), customer_id: str = Depends(customer_auth),
                     svc: SupportService = Depends(get_service)):
    """Speech -> text (Whisper). Works in Telugu, Hindi, Tamil, English and many more languages."""
    audio = await file.read()
    try:
        return {"text": svc.transcribe(audio, file.filename or "voice.wav")}
    except NotImplementedError as err:
        raise HTTPException(501, str(err))


@app.get("/threads/{thread_id}")
def get_thread(thread_id: str, customer_id: str = Depends(customer_auth), svc: SupportService = Depends(get_service)):
    try:
        return svc.get_thread(customer_id, thread_id)
    except PermissionError as err:
        raise HTTPException(403, str(err))


@app.get("/me/orders")
def my_orders(customer_id: str = Depends(customer_auth), svc: SupportService = Depends(get_service)):
    return svc.services.list_orders(customer_id)


# ---------------- store staff (admin) endpoints ----------------
@app.get("/admin/approvals", dependencies=[Depends(admin_auth)])
def pending_approvals(svc: SupportService = Depends(get_service)):
    return svc.pending_approvals()


@app.post("/admin/approvals/{refund_id}", dependencies=[Depends(admin_auth)])
def decide(refund_id: str, decision: ApprovalDecision, svc: SupportService = Depends(get_service)):
    try:
        out = svc.resume_refund(refund_id, decision)
        registry().persist()
        return out
    except KeyError:
        raise HTTPException(404, "Refund not found")
    except ValueError as err:
        raise HTTPException(409, str(err))


@app.get("/admin/tickets", dependencies=[Depends(admin_auth)])
def tickets(status: str = "open", svc: SupportService = Depends(get_service)):
    return svc.services.list_tickets(status)


@app.get("/admin/metrics", dependencies=[Depends(admin_auth)])
def metrics(svc: SupportService = Depends(get_service)):
    return svc.metrics()


@app.get("/admin/graph", dependencies=[Depends(admin_auth)])
def graph(svc: SupportService = Depends(get_service)):
    return {"mermaid": svc.graph.mermaid()}


@app.post("/admin/reset-demo", dependencies=[Depends(admin_auth)])
def reset_demo(store: str = Depends(store_id)):
    if store != DEMO_ID:
        raise HTTPException(400, "Only the demo store can be reset")
    registry().reset_demo()
    return {"status": "demo data re-seeded"}


_ = ValidationError  # re-exported for clients catching validation errors
