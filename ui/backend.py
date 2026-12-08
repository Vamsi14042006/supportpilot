"""Two ways for the UI to reach the support engine:

* HttpBackend  - calls the FastAPI service (production-style: separate frontend and backend).
* LocalBackend - runs SupportService inside the Streamlit process (one-app deployment, e.g.
                 Streamlit Community Cloud, or running locally without starting the API).

Set API_URL to use the HTTP backend; leave it empty for the local one.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Iterator

import httpx

ROOT = Path(__file__).resolve().parents[1]


class HttpBackend:
    mode = "api"

    def __init__(self, url: str, admin_key: str):
        self.url, self.admin_key = url.rstrip("/"), admin_key

    def _req(self, method: str, path: str, customer: str | None = None, admin: bool = False, **kw):
        headers = {"X-Customer-Id": customer} if customer else {}
        if admin:
            headers["X-Admin-Key"] = self.admin_key
        r = httpx.request(method, f"{self.url}{path}", headers=headers, timeout=120, **kw)
        r.raise_for_status()
        return r.json()

    def health(self):
        return self._req("GET", "/health")

    def orders(self, customer):
        return self._req("GET", "/me/orders", customer=customer)

    def thread(self, customer, thread_id):
        return self._req("GET", f"/threads/{thread_id}", customer=customer)["messages"]

    def stream(self, customer, message, thread_id, photo: bytes | None = None,
               photo_mime: str = "image/jpeg") -> Iterator[dict]:
        import base64
        body = {"message": message, "thread_id": thread_id}
        if photo:
            body |= {"image_base64": base64.b64encode(photo).decode(), "image_mime": photo_mime}
        with httpx.stream("POST", f"{self.url}/chat/stream", json=body,
                          headers={"X-Customer-Id": customer}, timeout=120) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("data: "):
                    yield json.loads(line[6:])

    def transcribe(self, customer, audio: bytes) -> str:
        r = httpx.post(f"{self.url}/transcribe", files={"file": ("voice.wav", audio, "audio/wav")},
                       headers={"X-Customer-Id": customer}, timeout=120)
        if r.status_code == 501:
            raise NotImplementedError(r.json().get("detail"))
        r.raise_for_status()
        return r.json()["text"]

    def evidence(self, path):
        return None  # photos stay on the API server

    def approvals(self):
        return self._req("GET", "/admin/approvals", admin=True)

    def decide(self, refund_id, decision, reviewer, note):
        return self._req("POST", f"/admin/approvals/{refund_id}", admin=True,
                         json={"decision": decision, "reviewer": reviewer, "note": note})

    def tickets(self):
        return self._req("GET", "/admin/tickets", admin=True)

    def metrics(self):
        return self._req("GET", "/admin/metrics", admin=True)

    def graph(self):
        return self._req("GET", "/admin/graph", admin=True)["mermaid"]

    def reset(self):
        self._req("POST", "/admin/reset-demo", admin=True)


class LocalBackend:
    mode = "embedded"

    def __init__(self):
        sys.path.insert(0, str(ROOT))
        from supportpilot.config import settings
        from supportpilot.support import SupportService

        settings.policies_dir = str(ROOT / "data" / "policies")  # independent of the working directory
        settings.data_dir = str(ROOT / "storage")
        self.settings = settings
        self.svc = SupportService.create(memory_vectors=True)

    def health(self):
        return {"llm_provider": self.settings.llm_provider, "model": self.svc.llm.model}

    def orders(self, customer):
        return self.svc.services.list_orders(customer)

    def thread(self, customer, thread_id):
        return self.svc.get_thread(customer, thread_id)["messages"]

    def stream(self, customer, message, thread_id, photo: bytes | None = None,
               photo_mime: str = "image/jpeg") -> Iterator[dict]:
        yield from self.svc.stream(customer, message, thread_id, photo, photo_mime)

    def transcribe(self, customer, audio: bytes) -> str:
        return self.svc.transcribe(audio)

    def evidence(self, path):
        try:
            return Path(path).read_bytes() if path else None
        except OSError:
            return None

    def approvals(self):
        return self.svc.pending_approvals()

    def decide(self, refund_id, decision, reviewer, note):
        from supportpilot.schemas import ApprovalDecision
        return self.svc.resume_refund(refund_id, ApprovalDecision(decision=decision, reviewer=reviewer, note=note))

    def tickets(self):
        return self.svc.services.list_tickets()

    def metrics(self):
        return self.svc.metrics()

    def graph(self):
        return self.svc.graph.mermaid()

    def reset(self):
        self.svc.db.seed()


def load_secrets_into_env() -> None:
    """Streamlit Cloud stores settings in st.secrets; copy top-level ones into env vars
    so supportpilot.config picks them up (must run before supportpilot is imported)."""
    try:
        import streamlit as st
        for key, value in st.secrets.items():
            if isinstance(value, (str, int, float)):
                os.environ.setdefault(key, str(value))
    except Exception:
        pass  # no secrets file - fine when running locally with .env
