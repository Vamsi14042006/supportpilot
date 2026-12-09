"""Live Shopify connector, tested against a fake Shopify (httpx MockTransport)."""
import json

import httpx
import pytest

from supportpilot.llm import MockLLM
from supportpilot.rto import cod_queue
from supportpilot.schemas import StoreRules
from supportpilot.shopify import ShopifyClient, ShopifyError, map_order, normalise_shop
from supportpilot.stores import StoreRegistry

POLICY = "Returns accepted within 10 days of delivery. Refunds go back to the original payment method in 5 days."


def order(name, gateway="Cash on Delivery (COD)", status=None, created="2026-12-07T10:00:00Z", phone="+919876500001",
          city="Patna", address1="near temple", total="2499.00", tags=(), refund=None, cancelled=None):
    return {"name": name, "createdAt": created, "updatedAt": created, "cancelledAt": cancelled, "tags": list(tags),
            "displayFinancialStatus": "PENDING", "displayFulfillmentStatus": "UNFULFILLED",
            "paymentGatewayNames": [gateway], "totalPriceSet": {"shopMoney": {"amount": total}},
            "customer": {"id": f"gid://shopify/Customer/{phone[-4:]}", "displayName": "Ravi Prasad",
                         "defaultPhoneNumber": {"phoneNumber": phone}, "defaultEmailAddress": None},
            "shippingAddress": {"name": "Ravi", "address1": address1, "address2": None, "city": city, "zip": "800020",
                                "phone": phone},
            "lineItems": {"nodes": [{"title": "Smart Watch X2", "quantity": 1, "product": {"productType": "Electronics"}}]},
            "fulfillments": [{"displayStatus": status, "deliveredAt": "2026-12-01T09:00:00Z" if status == "DELIVERED"
                              else None, "estimatedDeliveryAt": None, "trackingInfo": []}] if status else [],
            "refunds": [{"createdAt": "2026-12-03T00:00:00Z", "note": refund}] if refund else []}


class FakeShopify:
    def __init__(self):
        self.orders, self.queries, self.token_calls, self.carts = [], [], 0, []
        self.secret = "shpss_good"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/admin/oauth/access_token":
            self.token_calls += 1
            form = dict(x.split("=") for x in request.content.decode().split("&"))
            if form.get("client_secret") != self.secret or form.get("grant_type") != "client_credentials":
                return httpx.Response(400, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "tok_123", "scope": "read_orders", "expires_in": 86399})
        if request.url.path.endswith("/graphql.json"):
            assert request.headers["X-Shopify-Access-Token"] == "tok_123"
            body = json.loads(request.content)
            if "tagsAdd" in body["query"]:
                self.tagged = (body["variables"]["id"], body["variables"]["tags"])
                return httpx.Response(200, json={"data": {"tagsAdd": {"userErrors": []}}})
            if "abandonedCheckouts" in body["query"]:
                return httpx.Response(200, json={"data": {"abandonedCheckouts": {"nodes": self.carts}}})
            if "query Find" in body["query"]:
                name = body["variables"]["q"].removeprefix("name:")
                hit = [{"id": f"gid://shopify/Order/{name[1:]}", "name": name, "tags": ["vip"]}
                       for o in self.orders if o["name"] == name]
                return httpx.Response(200, json={"data": {"orders": {"nodes": hit}}})
            self.queries.append(body["variables"]["query"])
            return httpx.Response(200, json={"data": {"orders": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                                  "nodes": self.orders}}})
        return httpx.Response(404)


@pytest.fixture
def setup(tmp_path):
    fake = FakeShopify()
    reg = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    reg._http = httpx.Client(transport=httpx.MockTransport(fake))
    sid = reg.create_store("Live Shop", POLICY, "", StoreRules(), owner_id="u1")
    return reg, sid, fake


def test_shop_address_and_mapping():
    assert normalise_shop("https://Kalamkari-Kraft.myshopify.com/admin") == "kalamkari-kraft.myshopify.com"
    assert normalise_shop("kalamkari-kraft") == "kalamkari-kraft.myshopify.com"
    with pytest.raises(ShopifyError):
        normalise_shop("evil.com/x")
    r = map_order(order("#1001"))
    assert r["payment_method"] == "COD" and r["status"] == "placed" and r["amount"] == 2499.0
    assert map_order(order("#1002", "shopify_payments", status="DELIVERED"))["status"] == "delivered"
    assert map_order(order("#1003", tags=["RTO"]))["status"] == "rto"
    assert map_order(order("#1006", "manual"))["payment_method"] == "COD"            # admin order, payment pending
    assert map_order(order("#1007", "bogus", tags=["COD"]))["payment_method"] == "COD"
    paid = order("#1008", "manual"); paid["displayFinancialStatus"] = "PAID"
    assert map_order(paid)["payment_method"] == "Prepaid"
    assert map_order(order("#1004", cancelled="2026-12-07T11:00:00Z"))["status"] == "cancelled"
    assert map_order(order("#1005", status="DELIVERED", refund="Size too small"))["return_reason"] == "Size too small"


def test_new_live_store_starts_empty_not_demo(setup):
    reg, sid, _ = setup
    assert reg.service(sid).db.one("SELECT COUNT(*) AS n FROM orders")["n"] == 0


def test_connect_sync_and_score_live_orders(setup):
    reg, sid, fake = setup
    fake.orders = [order("#1001"), order("#1002", "UPI", status="DELIVERED", phone="+919000000002", city="Pune",
                                         address1="House 12, MG Road"),
                   order("#1003", status="DELIVERED", refund="Strap broke", phone="+919000000003")]
    rep = reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    assert rep["fetched"] == 3 and rep["cod_to_ship"] == 1
    db = reg.service(sid).db
    assert db.one("SELECT COUNT(*) AS n FROM orders")["n"] == 3
    q = cod_queue(db)
    assert [o["order_id"] for o in q] == ["#1001"] and q[0]["phone"] == "+919876500001"
    assert any("landmark" in r or "house" in r for r in q[0]["reasons"])
    # the support agent can now answer the real customer about their real order
    cust = db.one("SELECT customer_id FROM orders WHERE order_id='#1001'")["customer_id"]
    assert reg.service(sid).chat(cust, "where is my order #1001?")["outcome"] == "order_status"
    # connection details never expose the secret; it's encrypted at rest
    conn = reg.connection(sid)
    assert conn["shop"] == "live-shop.myshopify.com" and "secret" not in conn and conn["last_status"] == "ok"
    stored = reg.meta.one("SELECT secret FROM connections WHERE store_id=?", (sid,))["secret"]
    assert "shpss_good" not in stored


def test_incremental_sync_and_rate_limit(setup):
    reg, sid, fake = setup
    fake.orders = [order("#1001")]
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    assert reg.sync(sid) == {"skipped": True}                  # polled again within 25s: no API call
    fake.orders = [order("#1001", status="DELIVERED"), order("#1010", created="2026-12-08T08:00:00Z")]
    rep = reg.sync(sid, min_interval=0)
    assert rep["fetched"] == 2 and fake.queries[-1].startswith("updated_at:>")   # only what changed
    db = reg.service(sid).db
    assert db.one("SELECT status FROM orders WHERE order_id='#1001'")["status"] == "delivered"
    assert db.one("SELECT COUNT(*) AS n FROM orders")["n"] == 2
    assert fake.token_calls == 1                                # token reused until it nears expiry


def test_bad_credentials_and_outage(setup):
    reg, sid, fake = setup
    with pytest.raises(ShopifyError, match="Client ID"):
        reg.connect_shopify(sid, "live-shop", "client_abc", "wrong")
    assert reg.connection(sid) is None
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")

    def down(request):
        raise httpx.ConnectError("offline")
    reg._clients[sid].http = httpx.Client(transport=httpx.MockTransport(down))
    assert reg.sync(sid, min_interval=0) == {"error": "ConnectError"}   # keeps old data, retries next poll
    assert "Retrying" in reg.connection(sid)["last_status"]


def test_client_token_flow():
    fake = FakeShopify()
    c = ShopifyClient("x-shop", "id", "shpss_good", http=httpx.Client(transport=httpx.MockTransport(fake)))
    assert c.token() == "tok_123" and c.token() == "tok_123" and fake.token_calls == 1


def test_write_back_tags_to_shopify(setup):
    reg, sid, fake = setup
    fake.orders = [order("#1001")]
    reg.connect_shopify(sid, "live-shop", "client_abc", "shpss_good")
    assert reg.tag_order(sid, "#1001", ["cod-verify"]) == ["cod-verify", "vip"]
    assert fake.tagged == ("gid://shopify/Order/1001", ["cod-verify"])
    with pytest.raises(ShopifyError, match="wasn't found"):
        reg.tag_order(sid, "#9999", ["x"])


def test_real_data_only_hides_sample_store(setup):
    reg, sid, _ = setup
    assert [s["store_id"] for s in reg.list_stores("u1", include_demo=False)] == [sid]
    assert reg.list_stores(None, include_demo=False) == []


def test_sync_works_without_read_products_scope():
    """Live bug (9 Dec): Shopify refused the whole order query because of product { productType }."""
    fake = FakeShopify()
    fake.orders = [order("#2001")]
    seen = []

    def no_products(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/graphql.json"):
            q = json.loads(request.content)["query"]
            seen.append("productType" in q)
            if "productType" in q:
                return httpx.Response(200, json={"errors": [{"message": "Access denied for product field. Required "
                                                             "access: `read_products` access scope."}]})
        return fake(request)

    c = ShopifyClient("x-shop", "id", "shpss_good", http=httpx.Client(transport=httpx.MockTransport(no_products)))
    got = c.orders()
    assert [o["name"] for o in got] == ["#2001"] and seen == [True, False]
    c.orders()
    assert seen[-1] is False  # remembers, doesn't ask for the refused field again
    assert map_order({**got[0], "lineItems": {"nodes": [{"title": "Kurta", "quantity": 1}]}})["category"] == "general"


def test_other_scope_errors_still_raise():
    def denied(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/graphql.json"):
            return httpx.Response(200, json={"errors": [{"message": "This app is not approved to access the Order "
                                                         "object."}]})
        return FakeShopify()(request)

    c = ShopifyClient("x-shop", "id", "shpss_good", http=httpx.Client(transport=httpx.MockTransport(denied)))
    with pytest.raises(ShopifyError):
        c.orders()
