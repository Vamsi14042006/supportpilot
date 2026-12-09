"""Live Shopify connector: pulls real orders into a store every few seconds.

Shopify (2026) issues custom apps a Client ID + Client Secret in the Dev Dashboard; the app exchanges
them for a short-lived Admin API token with the *client credentials grant*, then reads orders with
the GraphQL Admin API. We poll incrementally (only orders updated since the last sync), so the
dashboard, COD-risk queue and support agent see new orders within seconds, with no public webhook
server needed. (A webhook receiver is the next step once the API is hosted.)
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone

import httpx

API_VERSION = "2026-07"
SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}\.myshopify\.com$")
ORDERS_QUERY = """
query Orders($first: Int!, $query: String, $after: String) {
  orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      name createdAt updatedAt cancelledAt tags
      displayFinancialStatus displayFulfillmentStatus paymentGatewayNames
      totalPriceSet { shopMoney { amount } }
      customer { id displayName defaultPhoneNumber { phoneNumber } defaultEmailAddress { emailAddress } }
      shippingAddress { name address1 address2 city zip phone }
      lineItems(first: 5) { nodes { title quantity product { productType } } }
      fulfillments(first: 3) { displayStatus deliveredAt estimatedDeliveryAt trackingInfo(first: 1) { company number } }
      refunds(first: 3) { createdAt note }
    }
  }
}"""
# product type needs the read_products scope, which SellerPilot doesn't ask for; without it Shopify refuses the whole
# query, so sync falls back to this version (category becomes "general")
ORDERS_QUERY_BASIC = ORDERS_QUERY.replace(" product { productType }", "")


class ShopifyError(RuntimeError):
    """kind: 'protected_data' | 'scope' | 'auth' | 'not_found' | 'other'. The message is seller-readable and keeps
    Shopify's own words at the end, so nothing is hidden."""

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind


def explain(errors, status: int | None = None) -> ShopifyError:
    """Turn a Shopify API error into a plain-language ShopifyError with a recovery hint."""
    if isinstance(errors, list):  # GraphQL: [{'message': ..., 'locations': ..., 'extensions': ...}] -> just the words
        msgs = [e.get("message", "") if isinstance(e, dict) else str(e) for e in errors]
        raw = "; ".join(dict.fromkeys(m for m in msgs if m)) or str(errors)
    elif isinstance(errors, dict) and "message" in errors:
        raw = str(errors["message"])
    else:
        raw = str(errors)
    raw = re.sub(r"\s*See https?://\S+ for more details\.?", "", raw)[:200]
    low = raw.lower()
    if status in (401,) or "invalid api key or access token" in low:
        return ShopifyError("Shopify no longer accepts SellerPilot's access (the app was removed or the access "
                            "expired). Reconnect the store with Connect with Shopify.", "auth")
    if "not approved to" in low or "protected customer data" in low:
        return ShopifyError("Shopify is holding back order and customer details until the app owner finishes "
                            "Shopify's identity check and picks the app's distribution (dev.shopify.com → your app → "
                            f"Distribution). Then press Try again. Shopify said: \"{raw}\"", "protected_data")
    if status == 403 or "access denied" in low or "required access" in low or "scope" in low:
        return ShopifyError("SellerPilot doesn't have permission for this in Shopify (access scopes read_orders, "
                            f"write_orders, read_customers). Reconnect to grant it. Shopify said: {raw}", "scope")
    if status == 404:
        return ShopifyError("Shopify store not found. Check the .myshopify.com address.", "not_found")
    return ShopifyError(f"Shopify said: {raw}", "other")
    """Something the seller can fix (wrong shop, wrong credentials, missing scope); message says what."""


def normalise_shop(shop: str) -> str:
    s = (shop or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    if s and "." not in s:
        s += ".myshopify.com"
    if not SHOP_RE.match(s):
        raise ShopifyError("Enter your shop's .myshopify.com address, e.g. kalamkari-kraft.myshopify.com")
    return s


def is_cod(gateways: list[str], tags: list[str] | None = None, financial: str | None = None) -> bool:
    """COD if the gateway says so, the seller tagged it "COD", or it's a manual order still awaiting payment
    (how phone/WhatsApp COD orders are usually entered in the Shopify admin)."""
    if any(re.search(r"cash|cod\b|cod\)", g or "", re.I) for g in gateways or []):
        return True
    if any((t or "").strip().lower() in ("cod", "cash on delivery") for t in tags or []):
        return True
    manual = all((g or "manual").lower() in ("manual", "") for g in gateways or [])
    return manual and (financial or "").upper() in ("PENDING", "AUTHORIZED")


def map_order(o: dict) -> dict:
    """One Shopify order -> one SellerPilot order row (same columns as the CSV import)."""
    cust = o.get("customer") or {}
    ship = o.get("shippingAddress") or {}
    phone = ((cust.get("defaultPhoneNumber") or {}).get("phoneNumber") or ship.get("phone") or "").strip()
    email = ((cust.get("defaultEmailAddress") or {}).get("emailAddress") or "").strip()
    items = (o.get("lineItems") or {}).get("nodes") or []
    product = items[0]["title"] if items else "Item"
    if len(items) > 1:
        product += f" + {len(items) - 1} more"
    category = ((items[0].get("product") or {}).get("productType") if items else "") or "general"
    fulfils = o.get("fulfillments") or []
    shown = {(f.get("displayStatus") or "").upper() for f in fulfils}
    tags = {t.lower() for t in o.get("tags") or []}
    if o.get("cancelledAt"):
        status = "cancelled"
    elif "rto" in tags or "returned to origin" in tags or "FAILURE" in shown:
        status = "rto"
    elif "DELIVERED" in shown:
        status = "delivered"
    elif fulfils:
        status = "shipped"
    elif (o.get("displayFulfillmentStatus") or "").upper() in {"IN_PROGRESS", "PARTIALLY_FULFILLED"}:
        status = "packed"
    else:
        status = "placed"
    delivered = next((f["deliveredAt"][:10] for f in fulfils if f.get("deliveredAt")), None)
    eta = next((f["estimatedDeliveryAt"][:10] for f in fulfils if f.get("estimatedDeliveryAt")), None)
    track = next(((f.get("trackingInfo") or [{}])[0] for f in fulfils if f.get("trackingInfo")), {}) or {}
    refund_note = next((r.get("note") for r in o.get("refunds") or [] if r.get("note")), "")
    if not refund_note and (o.get("refunds") or []) and status == "delivered":
        refund_note = "Refunded in Shopify"
    return {
        "order_id": o["name"], "customer_name": cust.get("displayName") or ship.get("name") or "Customer",
        "phone": phone, "email": email, "customer_key": cust.get("id") or "",
        "product": product, "category": category.lower(),
        "amount": float(((o.get("totalPriceSet") or {}).get("shopMoney") or {}).get("amount") or 0),
        "payment_method": "COD" if is_cod(o.get("paymentGatewayNames"), o.get("tags"),
                                          o.get("displayFinancialStatus")) else "Prepaid",
        "status": status, "order_date": (o.get("createdAt") or "")[:10], "expected_date": eta,
        "delivered_date": delivered, "courier": track.get("company"), "tracking_id": track.get("number"),
        "city": ship.get("city") or "", "pincode": ship.get("zip") or "",
        "address": ", ".join(x for x in (ship.get("address1"), ship.get("address2"), ship.get("city")) if x),
        "return_reason": refund_note,
    }


def _body_errors(r) -> str:
    try:
        return str(r.json().get("errors") or r.text)
    except ValueError:
        return r.text[:300]


class ShopifyClient:
    def __init__(self, shop: str, client_id: str, client_secret: str, http: httpx.Client | None = None):
        self.shop = normalise_shop(shop)
        self.client_id, self.client_secret = client_id.strip(), client_secret.strip()
        self.http = http or httpx.Client(timeout=20)
        self._token, self._expires = None, 0.0
        self._lock = threading.Lock()
        self._basic = False  # True once Shopify refused the product-type field (no read_products scope)

    def token(self) -> str:
        with self._lock:
            if self._token and time.time() < self._expires - 300:
                return self._token
            r = self.http.post(f"https://{self.shop}/admin/oauth/access_token",
                               data={"grant_type": "client_credentials", "client_id": self.client_id,
                                     "client_secret": self.client_secret})
            if r.status_code in (400, 401, 403):
                raise ShopifyError("Shopify rejected the Client ID / Client Secret. Check them in the Dev Dashboard, "
                                   "and that the app is installed on this store.")
            if r.status_code == 404:
                raise ShopifyError("Shopify store not found. Check the .myshopify.com address.")
            r.raise_for_status()
            body = r.json()
            self._token, self._expires = body["access_token"], time.time() + float(body.get("expires_in", 86399))
            return self._token

    def graphql(self, query: str, variables: dict) -> dict:
        r = self.http.post(f"https://{self.shop}/admin/api/{API_VERSION}/graphql.json",
                           headers={"X-Shopify-Access-Token": self.token()},
                           json={"query": query, "variables": variables})
        if r.status_code in (401, 402, 403, 404, 423):
            raise explain(_body_errors(r), r.status_code)
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            raise explain(body["errors"])
        return body["data"]

    def orders(self, since: str | None = None, limit: int = 250) -> list[dict]:
        try:
            return self._orders(since, limit)
        except ShopifyError as err:
            if self._basic or err.kind != "scope" or "product" not in str(err).lower():
                raise
            self._basic = True
            return self._orders(since, limit)

    def _orders(self, since: str | None, limit: int) -> list[dict]:
        q = f"updated_at:>'{since}'" if since else None
        out, after = [], None
        while len(out) < limit:
            r = self.http.post(f"https://{self.shop}/admin/api/{API_VERSION}/graphql.json",
                               headers={"X-Shopify-Access-Token": self.token()},
                               json={"query": ORDERS_QUERY_BASIC if self._basic else ORDERS_QUERY, "variables": {"first": min(50, limit - len(out)),
                                                                           "query": q, "after": after}})
            if r.status_code in (401, 402, 403, 404, 423):
                raise explain(_body_errors(r), r.status_code)
            r.raise_for_status()
            body = r.json()
            if body.get("errors"):
                raise explain(body["errors"])
            page = body["data"]["orders"]
            out.extend(page["nodes"])
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        return out


TAG_MUTATION = """
mutation Tag($id: ID!, $tags: [String!]!) { tagsAdd(id: $id, tags: $tags) { userErrors { field message } } }"""
FIND_ORDER = """query Find($q: String!) { orders(first: 1, query: $q) { nodes { id name tags } } }"""


def tag_order(client: "ShopifyClient", order_name: str, tags: list[str]) -> list[str]:
    """Write back to Shopify: add tags to an order (needs the write_orders scope). Returns the tags now on it."""
    found = client.graphql(FIND_ORDER, {"q": f"name:{order_name}"})["orders"]["nodes"]
    if not found:
        raise ShopifyError(f"Order {order_name} wasn't found in Shopify.")
    errs = client.graphql(TAG_MUTATION, {"id": found[0]["id"], "tags": tags})["tagsAdd"]["userErrors"]
    if errs:
        raise ShopifyError(f"Shopify couldn't tag the order: {errs[0]['message']}")
    return sorted(set(found[0].get("tags") or []) | set(tags))


def sync_store(db, client: ShopifyClient, since: str | None) -> dict:
    """Pull orders updated since `since` into the store. Returns counts and the new watermark."""
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = client.orders(since)
    rows = [map_order(o) for o in raw]
    report = db.upsert_orders(rows) if rows else {"orders": 0, "customers": 0, "returns": 0, "errors": []}
    cod_new = sum(1 for r in rows if r["payment_method"] == "COD" and r["status"] in ("placed", "packed"))
    return report | {"fetched": len(raw), "cod_to_ship": cod_new, "synced_at": started}


ABANDONED_QUERY = """
query Carts($query: String) {
  abandonedCheckouts(first: 50, query: $query, reverse: true) {
    nodes {
      id name abandonedCheckoutUrl createdAt completedAt
      totalPriceSet { shopMoney { amount } }
      customer { displayName defaultPhoneNumber { phoneNumber } }
      shippingAddress { name phone city }
      lineItems(first: 5) { nodes { title quantity } }
    }
  }
}"""


def abandoned_checkouts(client: "ShopifyClient", days: int = 7) -> list[dict]:
    """Open (not completed) abandoned checkouts from the last few days, with their recovery links."""
    since = datetime.now(timezone.utc).timestamp() - days * 86400
    q = "created_at:>'" + datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "'"
    out = []
    for c in client.graphql(ABANDONED_QUERY, {"query": q})["abandonedCheckouts"]["nodes"]:
        if c.get("completedAt"):
            continue
        cust, ship = c.get("customer") or {}, c.get("shippingAddress") or {}
        items = [f"{i['title']}" + (f" ×{i['quantity']}" if i.get("quantity", 1) > 1 else "")
                 for i in (c.get("lineItems") or {}).get("nodes") or []]
        out.append({"id": c["id"], "name": c.get("name") or c["id"].split("/")[-1], "url": c["abandonedCheckoutUrl"],
                    "created": c["createdAt"], "items": items,
                    "total": float(((c.get("totalPriceSet") or {}).get("shopMoney") or {}).get("amount") or 0),
                    "customer_name": cust.get("displayName") or ship.get("name") or "there",
                    "phone": ((cust.get("defaultPhoneNumber") or {}).get("phoneNumber") or ship.get("phone") or ""),
                    "city": ship.get("city") or ""})
    return out


# ---------------------------------------------------------------- one-click connect (OAuth authorization code grant)
SCOPES = "read_orders,write_orders,read_customers"


def authorize_url(shop: str, client_id: str, redirect_uri: str, state: str, scopes: str = SCOPES) -> str:
    """Where the seller's browser goes to approve SellerPilot on their store."""
    from urllib.parse import urlencode
    q = urlencode({"client_id": client_id, "scope": scopes, "redirect_uri": redirect_uri, "state": state})
    return f"https://{normalise_shop(shop)}/admin/oauth/authorize?{q}"


def verify_callback(params: dict, client_secret: str) -> bool:
    """Shopify signs the redirect; reject anything it didn't sign (or a shop address that isn't Shopify's)."""
    import hashlib
    import hmac as _hmac
    given = str(params.get("hmac") or "")
    shop = str(params.get("shop") or "")
    if not given or not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", shop):
        return False
    msg = "&".join(f"{k}={v}" for k, v in sorted((k, str(v)) for k, v in params.items() if k not in ("hmac", "signature")))
    want = _hmac.new(client_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return _hmac.compare_digest(want, given)


def _token_response(r) -> dict:
    if r.status_code in (400, 401, 403):
        raise ShopifyError("Shopify didn't accept the approval. Please click Connect with Shopify again.")
    r.raise_for_status()
    b = r.json()
    now = time.time()
    return {"access_token": b["access_token"], "refresh_token": b.get("refresh_token"),
            "expires_at": now + float(b["expires_in"]) if b.get("expires_in") else None,
            "scope": b.get("scope", "")}


def exchange_code(shop: str, client_id: str, client_secret: str, code: str, http: httpx.Client | None = None) -> dict:
    """Swap the one-time code for an expiring offline token + refresh token (required for apps made after Dec 2026)."""
    http = http or httpx.Client(timeout=20)
    r = http.post(f"https://{normalise_shop(shop)}/admin/oauth/access_token",
                  data={"client_id": client_id, "client_secret": client_secret, "code": code, "expiring": "1"})
    return _token_response(r)


class OAuthShopifyClient(ShopifyClient):
    """Uses the seller-approved token and refreshes it by itself; `on_refresh` saves the new pair."""

    def __init__(self, shop: str, client_id: str, client_secret: str, tokens: dict, on_refresh=None,
                 http: httpx.Client | None = None):
        super().__init__(shop, client_id, client_secret, http=http)
        self.tokens, self.on_refresh = dict(tokens), on_refresh

    def token(self) -> str:
        with self._lock:
            exp = self.tokens.get("expires_at")
            if exp is None or time.time() < exp - 300:
                return self.tokens["access_token"]
            if not self.tokens.get("refresh_token"):
                raise ShopifyError("Shopify access expired. Click Connect with Shopify again.")
            r = self.http.post(f"https://{self.shop}/admin/oauth/access_token",
                               data={"client_id": self.client_id, "client_secret": self.client_secret,
                                     "grant_type": "refresh_token", "refresh_token": self.tokens["refresh_token"]})
            if r.status_code in (400, 401, 403):
                raise ShopifyError("Shopify access was removed (app uninstalled?). Click Connect with Shopify again.")
            self.tokens = _token_response(r)
            if self.on_refresh:
                self.on_refresh(self.tokens)
            return self.tokens["access_token"]


SHOP_QUERY = """{ shop { name email currencyCode contactEmail
  billingAddress { city province country }
  shopPolicies { type body } } }"""


def shop_profile(client: ShopifyClient) -> dict:
    """Store name and refund policy, so the seller doesn't type them."""
    try:
        s = client.graphql(SHOP_QUERY, {})["shop"]
    except ShopifyError:  # policies may need another scope: fall back to the basics
        s = client.graphql("{ shop { name email currencyCode } }", {})["shop"]
    pol = {p["type"]: re.sub(r"<[^>]+>", " ", p.get("body") or "") for p in s.get("shopPolicies") or []}
    refund = re.sub(r"\s+", " ", pol.get("REFUND_POLICY", "")).strip()
    return {"name": s.get("name") or client.shop.split(".")[0], "email": s.get("contactEmail") or s.get("email"),
            "currency": s.get("currencyCode"), "refund_policy": refund,
            "city": ((s.get("billingAddress") or {}).get("city") or "")}
