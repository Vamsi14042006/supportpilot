"""Copilot (talk-to-your-store), automations and cart recovery."""
import httpx
import pytest

from supportpilot import automations
from supportpilot.copilot import execute, route, run
from supportpilot.llm import MockLLM
from supportpilot.schemas import StoreRules
from supportpilot.stores import DEMO_ID, StoreRegistry
from tests.test_shopify import FakeShopify, order

POLICY = "Returns accepted within 10 days of delivery. Refunds go back to the original payment method in 5 days."


def cart(cid="gid://shopify/AbandonedCheckout/1", hours_ago=3, phone="+919812345678"):
    from datetime import datetime, timedelta, timezone
    created = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"id": cid, "name": "#C1", "abandonedCheckoutUrl": "https://shop.example/recover/abc", "createdAt": created,
            "completedAt": None, "totalPriceSet": {"shopMoney": {"amount": "1299.00"}},
            "customer": {"displayName": "Meera Rao", "defaultPhoneNumber": {"phoneNumber": phone}},
            "shippingAddress": {"name": "Meera", "phone": phone, "city": "Hyderabad"},
            "lineItems": {"nodes": [{"title": "Cotton Kurti", "quantity": 1}]}}


@pytest.fixture
def live(tmp_path):
    fake = FakeShopify()
    fake.orders = [order("#1001", total="4999.00"), order("#1002", "UPI", status="DELIVERED", phone="+919000000002",
                                                          city="Pune", address1="House 12, MG Road")]
    fake.carts = [cart(), cart("gid://shopify/AbandonedCheckout/2", hours_ago=0.2)]
    reg = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    reg._http = httpx.Client(transport=httpx.MockTransport(fake))
    sid = reg.create_store("Live Shop", POLICY, "", StoreRules(), owner_id="u1")
    reg.connect_shopify(sid, "live-shop", "cid", "shpss_good")
    return reg, sid, fake


def test_router_understands_common_requests():
    assert route("tag all high risk COD orders").intent == "risky_cod"
    assert route("tag all high risk COD orders").want_tags and route("tag all high risk cod").level == "high"
    assert route("why are kurtis returned?").intent == "returns"
    assert route("turn on cart recovery on whatsapp").automation == "cart_recovery"
    assert route("switch off auto tagging").enabled is False
    p = route("auto-approve refunds up to 2,000")
    assert (p.intent, p.rule_field, p.rule_value) == ("set_rule", "auto_refund_limit_inr", 2000)
    assert route("show abandoned carts").intent == "carts"
    assert route("what is my revenue by month?").intent == "ask_data"


def test_risky_cod_proposes_and_executes_only_on_confirm(live):
    reg, sid, fake = live
    out = run(reg, sid, "which COD orders are risky? tag them")
    assert out["table"] and out["table"][0]["Order"] == "#1001"
    kinds = {a["kind"]: a for a in out["actions"]}
    assert {"tag_orders", "queue_cod"} <= set(kinds) and out["previews"]
    assert not hasattr(fake, "tagged")                          # nothing written before the seller confirms
    assert "Tagged 1 order" in execute(reg, sid, kinds["tag_orders"])
    assert fake.tagged[1] == ["cod-verify"]
    assert "Prepared 1" in execute(reg, sid, kinds["queue_cod"])
    box = automations.outbox(reg.service(sid).db)
    assert box[0]["phone"] == "+919876500001" and "#1001" in box[0]["message"]
    assert "Prepared 0" in execute(reg, sid, kinds["queue_cod"])  # idempotent: never queued twice


def test_carts_and_automation_run_on_sync(live):
    reg, sid, fake = live
    out = run(reg, sid, "recover abandoned carts")
    assert "2 abandoned carts" in out["answer"] and out["previews"][0]["message"].endswith("recover/abc")
    on = [a for a in out["actions"] if a["kind"] == "set_automation"][0]
    execute(reg, sid, on)
    execute(reg, sid, {"kind": "set_automation", "args": {"key": "cod_tag_high", "enabled": True}})
    done = reg.run_automations(sid)
    assert any("cart-recovery" in d for d in done)              # only the cart abandoned > 1 hour ago
    assert sum("cart-recovery" in d for d in done) == 1
    assert reg.run_automations(sid) == []                       # already handled: nothing repeats
    log = [a["text"] for a in automations.activity(reg.service(sid).db)]
    assert any("Turned on" in t for t in log)


def test_rules_and_data_questions(live):
    reg, sid, _ = live
    out = run(reg, sid, "auto-approve refunds up to 1500")
    execute(reg, sid, out["actions"][0])
    assert reg.get(sid)["rules"].auto_refund_limit_inr == 1500
    assert run(reg, DEMO_ID, "what is my COD refusal (RTO) rate by city?")["table"]
    assert "risky" in run(reg, DEMO_ID, "hi")["answer"]
    assert run(reg, DEMO_ID, "show carts")["answer"].startswith("Connect your store")
