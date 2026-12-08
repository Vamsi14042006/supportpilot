import json

import pytest
from fastapi.testclient import TestClient

import api
from supportpilot.llm import MockLLM
from supportpilot.stores import StoreRegistry

ADMIN = {"X-Admin-Key": "admin-demo-key"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_registry", StoreRegistry(llm=MockLLM(), root=tmp_path / "stores",
                                                         policies_dir="data/policies"))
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


def test_seller_endpoints(client):
    from pathlib import Path
    policy = Path("data/sample_store/policy.md").read_text()
    csv = Path("data/sample_store/orders.csv").read_text()
    assert client.post("/onboarding/extract-rules", json={"policy_text": policy},
                       headers={"X-Admin-Key": "wrong"}).status_code == 403
    r = client.post("/onboarding/extract-rules", json={"policy_text": policy}, headers=ADMIN).json()
    assert r["rules"]["return_window_days"]["fashion"] == 15
    sid = client.post("/stores", json={"name": "Kalamkari Kraft", "category": "fashion", "policy_text": policy,
                                       "orders_csv": csv, "rules": r["rules"]}, headers=ADMIN).json()["store_id"]
    assert {s["store_id"] for s in client.get("/stores").json()} >= {"shopverse", sid}
    cod = client.get(f"/stores/{sid}/cod-risk", headers=ADMIN).json()
    assert cod["orders"] and cod["orders"][0]["level"] == "high"
    msg = client.post(f"/stores/{sid}/cod-risk/{cod['orders'][0]['order_id']}/message", headers=ADMIN).json()
    assert cod["orders"][0]["order_id"] in msg["message"]
    ins = client.get(f"/stores/{sid}/insights", headers=ADMIN).json()
    assert ins["summary"]["returns"] > 0
    ans = client.post(f"/stores/{sid}/ask", json={"question": "Which products are returned the most?"},
                      headers=ADMIN).json()
    assert ans["rows"]
    tr = client.get(f"/stores/{sid}/trends", headers=ADMIN).json()
    assert tr["monthly"] and "cities" in tr
    # customers are scoped to their store
    cust = client.get(f"/stores/{sid}/customers", headers=ADMIN).json()[0]["customer_id"]
    h = {"X-Customer-Id": cust, "X-Store-Id": sid}
    assert client.get("/me/orders", headers=h).status_code == 200
    assert client.get("/me/orders", headers={"X-Customer-Id": cust}).status_code == 401  # not a demo customer
    assert client.get("/me/orders", headers={"X-Customer-Id": cust, "X-Store-Id": "nope-1"}).status_code == 404
