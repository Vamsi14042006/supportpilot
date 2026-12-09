"""WooCommerce connector: connect with a read key, import orders, keep the seller's own changes on re-sync."""
import httpx
import pytest

from supportpilot import automations, tracker
from supportpilot.llm import MockLLM
from supportpilot.schemas import StoreRules
from supportpilot.stores import StoreRegistry
from supportpilot.woocommerce import WooClient, WooError, key_page_url, map_order, normalise_site

KEY, SECRET = "ck_" + "a" * 40, "cs_" + "b" * 40


def woo_order(num, status="processing", method="cod", total="1499.00", paid=None, **kw):
    return {"id": num, "number": str(num), "status": status, "payment_method": method,
            "payment_method_title": "Cash on delivery" if method == "cod" else "UPI", "total": total,
            "date_created": "2026-12-09T10:00:00", "date_paid": paid, "customer_note": kw.get("note", ""),
            "billing": {"first_name": "Lakshmi", "last_name": "K", "phone": "+91 91826 75658", "email": "l@x.test"},
            "shipping": {"first_name": "Lakshmi", "last_name": "K", "address_1": kw.get("addr", "Near Benz Circle"),
                         "address_2": "", "city": "Vijayawada", "state": "AP", "postcode": "520010"},
            "line_items": [{"name": "Kalamkari Saree", "quantity": kw.get("qty", 1)}], "refunds": []}


class FakeWoo:
    def __init__(self):
        self.orders, self.calls, self.strip_auth_header = [], [], False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        if req.url.path == "/wp-json":
            return httpx.Response(200, json={"name": "Asha Handlooms"})
        if req.url.path != "/wp-json/wc/v3/orders":
            return httpx.Response(404, json={"code": "rest_no_route", "message": "No route"})
        header_ok = req.headers.get("authorization") and not self.strip_auth_header
        if header_ok:
            import base64
            ok = base64.b64decode(req.headers["authorization"].split()[1]).decode() == f"{KEY}:{SECRET}"
        else:
            ok = req.url.params.get("consumer_key") == KEY and req.url.params.get("consumer_secret") == SECRET
        if not ok:
            return httpx.Response(401, json={"code": "woocommerce_rest_cannot_view",
                                             "message": "Sorry, you cannot list resources."})
        return httpx.Response(200, json=self.orders, headers={"X-WP-TotalPages": "1"})


@pytest.fixture
def woo(tmp_path):
    fake = FakeWoo()
    reg = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    reg._http = httpx.Client(transport=httpx.MockTransport(fake))
    return reg, fake


def test_site_addresses_are_cleaned_and_forced_to_https():
    assert normalise_site("mystore.in/") == "https://mystore.in"
    assert normalise_site("http://www.mystore.in/shop/wp-admin/index.php") == "https://www.mystore.in/shop"
    assert normalise_site("http://localhost:8080") == "http://localhost:8080"
    assert key_page_url("mystore.in").endswith("section=keys&create-key=1")
    with pytest.raises(WooError):
        normalise_site("not a site")


def test_wrong_key_shape_is_explained_before_any_request():
    with pytest.raises(WooError, match="ck_"):
        WooClient("mystore.in", "abc", "def")


def test_connect_creates_store_and_imports_orders(woo):
    reg, fake = woo
    fake.orders = [woo_order(1001), woo_order(1002, status="pending", method="upi", total="899.00", qty=2)]
    out = reg.connect_woocommerce(None, "ashahandlooms.in", KEY, SECRET, owner_id="u1")
    assert out["new"] and out["name"] == "Asha Handlooms" and out["sync"]["fetched"] == 2
    db = reg.service(out["store_id"]).db
    cod, upi = tracker.get(db, "WC-1001"), tracker.get(db, "WC-1002")
    assert cod["channel"] == "website" and cod["payment"] == "cod" and cod["stage"] == "To confirm"
    assert upi["payment"] == "upi_pending" and upi["quantity"] == 2 and upi["amount"] == 899
    assert cod["phone"] == "9182675658" and cod["pincode"] == "520010"
    st = reg.status(out["store_id"])
    assert st["state"] == "ok" and st["shop"] == "https://ashahandlooms.in"
    # the key is stored encrypted, never in plain text
    raw = reg.meta.one("SELECT secret FROM connections WHERE store_id=?", (out["store_id"],))["secret"]
    assert SECRET not in raw
    # same site again for the same seller reuses the store instead of making a duplicate
    again = reg.connect_woocommerce(None, "https://ashahandlooms.in/", KEY, SECRET, owner_id="u1")
    assert again["store_id"] == out["store_id"] and not again["new"]


def test_bad_key_is_rejected_and_nothing_is_saved(woo):
    reg, fake = woo
    sid = reg.create_store("Mine", "x" * 50, "", StoreRules(), owner_id="u1")
    with pytest.raises(WooError) as e:
        reg.connect_woocommerce(sid, "mystore.in", KEY, "cs_" + "z" * 40)
    assert e.value.kind == "auth" and "didn't accept the key" in str(e.value)
    assert reg.connection(sid) is None


def test_hosts_that_strip_the_auth_header_still_work(woo):
    reg, fake = woo
    fake.strip_auth_header = True
    fake.orders = [woo_order(7)]
    out = reg.connect_woocommerce(None, "mystore.in", KEY, SECRET, owner_id="u1")
    assert out["sync"]["fetched"] == 1


def test_resync_keeps_tracking_link_and_seller_progress(woo):
    reg, fake = woo
    fake.orders = [woo_order(1001)]
    sid = reg.connect_woocommerce(None, "mystore.in", KEY, SECRET, owner_id="u1")["store_id"]
    db = reg.service(sid).db
    token = tracker.token_for(db, "WC-1001")
    tracker.set_stage(db, "WC-1001", "confirmed")
    tracker.set_stage(db, "WC-1001", "packed")
    reg.sync(sid, force=True)  # website still says 'processing'
    o = tracker.get(db, "WC-1001")
    assert o["status"] == "packed" and tracker.token_for(db, "WC-1001") == token
    fake.orders = [woo_order(1001, status="cancelled")]  # cancelled on the website always wins
    reg.sync(sid, force=True)
    assert tracker.get(db, "WC-1001")["status"] == "cancelled"


def test_shopify_only_automations_are_skipped_for_websites(woo):
    reg, fake = woo
    fake.orders = [woo_order(n, addr="near temple") for n in range(1, 4)]
    sid = reg.connect_woocommerce(None, "mystore.in", KEY, SECRET, owner_id="u1")["store_id"]
    db = reg.service(sid).db
    for key in automations.AUTOMATIONS:
        automations.set_state(db, key, True)
    done = reg.run_automations(sid)
    assert not any("Tagged" in d or "Couldn't tag" in d for d in done)
    assert not any(a["kind"] == "failed" for a in automations.activity(db))


def test_order_mapping_covers_payment_and_status():
    assert map_order(woo_order(1, status="completed"))["status"] == "delivered"
    assert map_order(woo_order(1, status="completed"))["_payment"] == "collected"
    assert map_order(woo_order(1, status="processing", method="razorpay", paid="2026-12-09"))["_payment"] == "paid"
    assert map_order(woo_order(1, status="wc-shipped"))["status"] == "shipped"
    assert map_order(woo_order(1, status="refunded"))["status"] == "cancelled"
    assert map_order(woo_order(1, status="processing", method="razorpay", paid="2026-12-09"))["status"] == "confirmed"
    assert map_order(woo_order(1, status="pending", method="razorpay"))["status"] == "placed"
