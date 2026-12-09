"""Regression tests for the seller-workflow fixes: tenant guard, honest Shopify errors, store status,
recorded Shopify writes, no false success, and refunds that can't skip approval."""
import httpx
import pytest

from supportpilot import automations
from supportpilot.copilot import execute
from supportpilot.llm import MockLLM
from supportpilot.schemas import ApprovalDecision, StoreRules
from supportpilot.shopify import ShopifyError, explain
from supportpilot.stores import StoreRegistry
from supportpilot.support import SupportService
from tests.test_shopify import FakeShopify, order
from ui.backend import ScopedBackend

POLICY = "Returns accepted within 10 days of delivery. Refunds go back to the original payment method in 5 days."


class Inner:
    mode = "embedded"

    def can_access(self, store, user):
        return (store, user) in {("mine", "u1"), ("demo", None), ("demo", "u1")}

    def cod_queue(self, store):
        return f"queue of {store}"

    def health(self):
        return "ok"


def test_tenant_guard_blocks_other_sellers_stores():
    me = {"id": "u1"}
    b = ScopedBackend(Inner(), lambda: me["id"])
    assert b.cod_queue("mine") == "queue of mine" and b.health() == "ok" and b.mode == "embedded"
    with pytest.raises(PermissionError):
        b.cod_queue("someone-else")
    me["id"] = None  # signed out: only the shared demo store
    assert b.cod_queue("demo") == "queue of demo"
    with pytest.raises(PermissionError):
        b.cod_queue("mine")


def test_shopify_errors_are_explained_with_their_kind():
    pcd = explain([{"message": "This app is not approved to access the Order object."}])
    assert pcd.kind == "protected_data" and "not approved" in str(pcd) and "identity" in str(pcd)
    assert explain("Invalid API key or access token", 401).kind == "auth"
    assert explain([{"message": "Access denied for orders field. Required access: read_orders"}]).kind == "scope"
    assert explain("x", 404).kind == "not_found"


@pytest.fixture
def live(tmp_path):
    fake = FakeShopify()
    reg = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    reg._http = httpx.Client(transport=httpx.MockTransport(fake))
    sid = reg.create_store("Live Shop", POLICY, "", StoreRules(), owner_id="u1")
    return reg, sid, fake


def test_store_status_walks_through_every_state(live):
    reg, sid, fake = live
    assert reg.status(sid)["state"] == "disconnected"
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    st = reg.status(sid)
    assert st["state"] == "empty" and st["shop"] == "live-shop.myshopify.com"
    fake.orders = [order("#1001")]
    reg.sync(sid, force=True)
    assert reg.status(sid)["state"] == "ok" and reg.status(sid)["orders"] == 1
    assert reg.status("shopverse")["state"] == "sample"


def test_blocked_sync_shows_shopifys_reason_and_keeps_orders(live):
    reg, sid, fake = live
    fake.orders = [order("#1001")]
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    real = fake.__call__

    def blocked(req):
        if req.url.path.endswith("/graphql.json"):
            return httpx.Response(200, json={"errors": [{"message": "This app is not approved to access the "
                                                                   "Order object."}]})
        return real(req)
    reg._clients.clear()
    reg._http = httpx.Client(transport=httpx.MockTransport(blocked))
    with pytest.raises(ShopifyError) as e:
        reg.sync(sid, force=True)
    assert e.value.kind == "protected_data"
    st = reg.status(sid)
    assert st["state"] == "error" and "not approved" in st["detail"] and st["orders"] == 1  # nothing lost


def test_tag_is_recorded_only_after_shopify_confirms(live):
    reg, sid, fake = live
    fake.orders = [order("#1001")]
    db = reg.service(sid).db
    with pytest.raises(ShopifyError):  # not connected: nothing recorded as done
        reg.tag_order(sid, "#1001", ["cod-verify"])
    assert "#1001" not in automations.order_actions(db)
    assert any("Couldn't tag" in a["text"] for a in automations.activity(db))
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    reg.tag_order(sid, "#1001", ["cod-verify", "rto-risk-high"])
    assert automations.order_actions(db)["#1001"]["tagged"] == "cod-verify, rto-risk-high"
    assert automations.outbox(db) == []  # a Shopify write is not a message to send


def test_copilot_never_reports_success_when_nothing_happened(live):
    reg, sid, _ = live  # not connected to Shopify
    with pytest.raises(RuntimeError, match="Nothing was tagged"):
        execute(reg, sid, {"kind": "tag_orders", "args": {"order_ids": ["#1001"]}})


def test_whatsapp_draft_is_prepared_once():
    from supportpilot.db import Database
    db = Database(":memory:")
    assert automations.queue_message(db, "cod_confirm", "#9", "Ravi", "9182675658", "hi")
    assert not automations.queue_message(db, "cod_confirm", "#9", "Ravi", "9182675658", "hi again")
    assert automations.order_actions(db)["#9"]["draft"] == "ready"
    assert len(automations.outbox(db)) == 1


def test_over_limit_refund_waits_for_the_owner_and_is_decided_once():
    svc = SupportService.create(in_memory=True)
    r = svc.chat("C001", "I want a refund for ORD-1001, not working")  # ₹1,799 > ₹1,000 auto limit
    assert r["outcome"] == "refund_pending"
    ref = svc.pending_approvals()[0]
    assert ref["status"] == "pending_approval" and ref["amount"] == 1799
    svc.resume_refund(ref["refund_id"], ApprovalDecision(decision="approve", reviewer="owner"))
    assert svc.services.get_refund(ref["refund_id"])["status"] == "approved"
    with pytest.raises(ValueError):  # a second click can't decide it again
        svc.resume_refund(ref["refund_id"], ApprovalDecision(decision="reject", reviewer="owner"))
