import json

import pytest
from fastapi.testclient import TestClient

import api
from supportpilot.support import SupportService

ADMIN = {"X-Admin-Key": "admin-demo-key"}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(api, "_service", SupportService.create(in_memory=True))
    monkeypatch.setattr(api, "limiter", api.RateLimiter(limit=50))
    monkeypatch.setattr(api.settings, "admin_api_key", "admin-demo-key")
    return TestClient(api.app)


def test_auth(client):
    assert client.post("/chat", json={"message": "hi"}).status_code == 422          # no header
    assert client.post("/chat", json={"message": "hi"}, headers={"X-Customer-Id": "C999"}).status_code == 401
    assert client.get("/admin/metrics", headers={"X-Admin-Key": "nope"}).status_code == 403


def test_chat_and_thread_isolation(client):
    r = client.post("/chat", json={"message": "where is ORD-1003"}, headers={"X-Customer-Id": "C001"})
    body = r.json()
    assert r.status_code == 200 and body["outcome"] == "order_status" and "trace" not in body
    other = client.get(f"/threads/{body['thread_id']}", headers={"X-Customer-Id": "C002"})
    assert other.status_code == 403


def test_stream(client):
    with client.stream("POST", "/chat/stream", json={"message": "cancel ORD-1006"},
                       headers={"X-Customer-Id": "C002"}) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    assert events[-1]["type"] == "final" and events[-1]["outcome"] == "cancelled"
    assert any(e.get("node") == "triage" for e in events)


def test_approval_endpoints(client):
    r = client.post("/chat", json={"message": "Refund ORD-1001 please"}, headers={"X-Customer-Id": "C001"}).json()
    pending = client.get("/admin/approvals", headers=ADMIN).json()
    assert pending[0]["refund_id"] == r["refund"]["refund_id"]
    url = f"/admin/approvals/{r['refund']['refund_id']}"
    ok = client.post(url, json={"decision": "approve", "reviewer": "Neha"}, headers=ADMIN)
    assert ok.status_code == 200 and ok.json()["outcome"] == "refund_approved_by_human"
    assert client.post(url, json={"decision": "approve", "reviewer": "Neha"}, headers=ADMIN).status_code == 409
    assert client.post("/admin/approvals/REF-NOPE", json={"decision": "approve", "reviewer": "x"},
                       headers=ADMIN).status_code == 404
    assert client.get("/admin/metrics", headers=ADMIN).json()["human_decisions"] == 1


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(api, "limiter", api.RateLimiter(limit=2))
    h = {"X-Customer-Id": "C001"}
    codes = [client.get("/me/orders", headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_photo_and_voice_endpoints(client):
    import base64
    body = {"message": "Refund ORD-1004, see photo", "image_base64": base64.b64encode(b"jpg").decode()}
    r = client.post("/chat", json=body, headers={"X-Customer-Id": "C002"})
    assert r.status_code == 200 and r.json()["outcome"] == "refund_pending"
    v = client.post("/transcribe", files={"file": ("v.wav", b"RIFF", "audio/wav")}, headers={"X-Customer-Id": "C001"})
    assert v.status_code == 501  # demo mode has no speech-to-text
