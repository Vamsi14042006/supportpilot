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


class ShopifyError(RuntimeError):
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


class ShopifyClient:
    def __init__(self, shop: str, client_id: str, client_secret: str, http: httpx.Client | None = None):
        self.shop = normalise_shop(shop)
        self.client_id, self.client_secret = client_id.strip(), client_secret.strip()
        self.http = http or httpx.Client(timeout=20)
        self._token, self._expires = None, 0.0
        self._lock = threading.Lock()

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
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            msg = str(body["errors"])
            if "access" in msg.lower() or "scope" in msg.lower():
                raise ShopifyError("The app needs the read_orders, write_orders and read_customers access scopes "
                                   "(and protected customer data access) in the Dev Dashboard.")
            raise ShopifyError(f"Shopify said: {msg[:200]}")
        return body["data"]

    def orders(self, since: str | None = None, limit: int = 250) -> list[dict]:
        q = f"updated_at:>'{since}'" if since else None
        out, after = [], None
        while len(out) < limit:
            r = self.http.post(f"https://{self.shop}/admin/api/{API_VERSION}/graphql.json",
                               headers={"X-Shopify-Access-Token": self.token()},
                               json={"query": ORDERS_QUERY, "variables": {"first": min(50, limit - len(out)),
                                                                           "query": q, "after": after}})
            r.raise_for_status()
            body = r.json()
            if body.get("errors"):
                msg = str(body["errors"])
                if "access" in msg.lower() or "scope" in msg.lower():
                    raise ShopifyError("The app needs the read_orders and read_customers access scopes (and "
                                       "protected customer data access) in the Dev Dashboard.")
                raise ShopifyError(f"Shopify said: {msg[:200]}")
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
