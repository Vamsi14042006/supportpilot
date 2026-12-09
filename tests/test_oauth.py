"""One-click "Connect with Shopify": OAuth callback, auto store creation, token refresh."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from supportpilot import automations
from supportpilot.llm import MockLLM
from supportpilot.shopify import OAuthShopifyClient, authorize_url, verify_callback
from supportpilot.stores import StoreRegistry
from tests.test_shopify import order

SECRET = "shpss_platform"
SHOP = "ravi-store.myshopify.com"


class FakeShop:
    def __init__(self):
        self.orders = [order("#1001", tags=["COD"])]
        self.token = "tok_a"
        self.refreshes = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/admin/oauth/access_token":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            assert form["client_secret"] == SECRET
            if form.get("grant_type") == "refresh_token":
                assert form["refresh_token"] == "ref_a"
                self.refreshes += 1
                self.token = "tok_b"
                return httpx.Response(200, json={"access_token": "tok_b", "refresh_token": "ref_b",
                                                 "expires_in": 3600})
            if form.get("code") != "good" or form.get("expiring") != "1":
                return httpx.Response(400, json={"error": "invalid_request"})
            return httpx.Response(200, json={"access_token": "tok_a", "refresh_token": "ref_a", "expires_in": 3600,
                                             "scope": "read_orders,write_orders,read_customers"})
        if req.url.path.endswith("/graphql.json"):
            assert req.headers["X-Shopify-Access-Token"] == self.token
            q = json.loads(req.content)["query"]
            if "shop {" in q:
                return httpx.Response(200, json={"data": {"shop": {
                    "name": "Ravi Electronics", "email": "r@example.com", "currencyCode": "INR",
                    "contactEmail": None, "billingAddress": {"city": "Patna"},
                    "shopPolicies": [{"type": "REFUND_POLICY", "body": "<p>Returns accepted within 10 days of "
                                      "delivery. Refunds go to the original payment method in 5 days.</p>"}]}}})
            if "abandonedCheckouts" in q:
                return httpx.Response(200, json={"data": {"abandonedCheckouts": {"nodes": []}}})
            if "tagsAdd" in q or "query Find" in q:
                return httpx.Response(200, json={"data": {"orders": {"nodes": []}, "tagsAdd": {"userErrors": []}}})
            return httpx.Response(200, json={"data": {"orders": {"pageInfo": {"hasNextPage": False, "endCursor": None},
                                                                  "nodes": self.orders}}})
        return httpx.Response(404)


def signed(params: dict) -> dict:
    msg = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return params | {"hmac": hmac.new(SECRET.encode(), msg.encode(), hashlib.sha256).hexdigest()}


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOPIFY_CLIENT_ID", "app123")
    monkeypatch.setenv("SHOPIFY_CLIENT_SECRET", SECRET)
    fake = FakeShop()
    r = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    r._http = httpx.Client(transport=httpx.MockTransport(fake))
    return r, fake


def test_authorize_url_and_signature_check():
    url = authorize_url("ravi-store", "app123", "https://x.streamlit.app/", "st8")
    q = parse_qs(urlparse(url).query)
    assert urlparse(url).netloc == SHOP and q["client_id"] == ["app123"] and "write_orders" in q["scope"][0]
    p = signed({"code": "good", "shop": SHOP, "state": "st8", "timestamp": "1"})
    assert verify_callback(p, SECRET)
    assert not verify_callback(p | {"code": "evil"}, SECRET)
    assert not verify_callback(signed({"code": "good", "shop": "evil.com", "state": "s"}), SECRET)


def test_one_click_creates_store_imports_orders_and_turns_on_automations(reg):
    r, fake = reg
    p = signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u1"), "timestamp": "1"})
    out = r.finish_oauth(p)
    assert out["user_id"] == "u1" and out["new"] and out["name"] == "Ravi Electronics"
    assert out["sync"]["fetched"] == 1
    assert r.can_access(out["store_id"], "u1") and not r.can_access(out["store_id"], "u2")
    db = r.service(out["store_id"]).db
    assert all(automations.states(db).values())
    assert "10 days" in (r.store_dir(out["store_id"]) / "policies" / "policy.md").read_text()
    conn = r.connection(out["store_id"])
    assert conn["kind"] == "shopify_oauth" and "tok_a" not in json.dumps(conn)
    # connecting the same shop again reuses the store instead of making a duplicate
    again = r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u1"), "timestamp": "2"}))
    assert again["store_id"] == out["store_id"] and not again["new"]


def test_rejects_forged_or_stale_callbacks(reg):
    r, _ = reg
    with pytest.raises(PermissionError):
        r.finish_oauth({"code": "good", "shop": SHOP, "state": r.oauth_state("u1"), "hmac": "00"})
    with pytest.raises(PermissionError):
        r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": "not-a-ticket"}))
    sid = r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u1")}))["store_id"]
    with pytest.raises(PermissionError):  # someone else can't attach a shop to your store
        r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u2", sid)}))


def test_expiring_token_refreshes_itself_and_is_saved(reg):
    r, fake = reg
    sid = r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u1")}))["store_id"]
    client = r._client(sid)
    assert isinstance(client, OAuthShopifyClient)
    client.tokens["expires_at"] = time.time() - 1  # an hour later
    assert r.sync(sid, force=True)["fetched"] == 1 and fake.refreshes == 1
    r._clients.clear()  # after a restart the saved, refreshed pair is used
    assert r._client(sid).tokens["refresh_token"] == "ref_b"


def test_adding_secret_key_later_keeps_old_tokens_readable(reg, monkeypatch):
    r, _ = reg
    sid = r.finish_oauth(signed({"code": "good", "shop": SHOP, "state": r.oauth_state("u1")}))["store_id"]
    monkeypatch.setenv("SECRET_KEY", "a-long-random-production-secret")
    r._clients.clear()
    assert r._client(sid).tokens["access_token"] == "tok_a"  # encrypted before the key existed, still readable
