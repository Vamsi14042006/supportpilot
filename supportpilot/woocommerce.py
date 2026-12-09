"""WooCommerce (WordPress) connector: pull a seller's website orders every 30 seconds.

The seller connects with their site address and a read-only REST API key. SellerPilot links straight to the
"Add key" page in their WordPress admin, so it's one form: description, permission "Read", Generate. Keys
are checked against the site before they are saved, stored encrypted, and only ever sent to that site over
HTTPS. Orders map to the same columns as Shopify and CSV orders, so COD risk, payments, tracking links and
the automations work unchanged.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from .shopify import ShopifyError


class WooError(ShopifyError):
    """A WooCommerce problem the seller can fix; the message says what to do. (Shares the live-store error
    type with Shopify so every place that shows a sync problem handles both.)"""


def normalise_site(url: str) -> str:
    """'mystore.in/', 'http://www.mystore.in/shop' -> 'https://www.mystore.in/shop'. HTTPS only: the key
    travels with every request, so plain http is refused (except a local test site)."""
    u = (url or "").strip().rstrip("/")
    if not u:
        raise WooError("Enter your website address, like mystore.in", "not_found")
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    p = urlparse(u)
    host = (p.hostname or "").lower()
    if not host or "." not in host and host != "localhost":
        raise WooError("That doesn't look like a website address. Try something like mystore.in", "not_found")
    local = host in ("localhost", "127.0.0.1") or host.endswith(".local") or host.endswith(".test")
    if p.scheme.lower() != "https" and not local:
        u = "https://" + u.split("://", 1)[1]
    path = re.sub(r"/wp-admin.*$|/wp-json.*$", "", p.path or "")
    return f"{'https' if not local else p.scheme}://{p.netloc}{path}".rstrip("/")


def key_page_url(site: str) -> str:
    """The WordPress admin page that opens the 'Add key' form directly."""
    return f"{normalise_site(site)}/wp-admin/admin.php?page=wc-settings&tab=advanced&section=keys&create-key=1"


def _explain(r: httpx.Response) -> WooError:
    try:
        body = r.json()
    except ValueError:
        body = {}
    code = str(body.get("code") or "")
    msg = re.sub(r"<[^>]+>", "", str(body.get("message") or ""))[:160]
    if r.status_code == 404 and (not code or code == "rest_no_route"):
        return WooError("WooCommerce wasn't found on this site. Check the address, and that WooCommerce is "
                        "installed and active.", "not_found")
    if r.status_code in (401, 403) or "cannot_view" in code or "authentication" in code:
        return WooError("Your website didn't accept the key. Make a new key with permission 'Read' (or "
                        "'Read/Write') and paste both parts again." + (f' Your site said: "{msg}"' if msg else ""),
                        "auth")
    return WooError(f"Your website answered with an error ({r.status_code})." + (f' It said: "{msg}"' if msg else ""))


class WooClient:
    def __init__(self, site: str, key: str, secret: str, http: httpx.Client | None = None):
        self.shop = normalise_site(site)  # 'shop' so the connections table and status messages stay uniform
        self.client_id = key.strip()
        self.secret = secret.strip()
        if not self.client_id.startswith("ck_") or not self.secret.startswith("cs_"):
            raise WooError("The two parts of a WooCommerce key start with ck_ (Consumer key) and cs_ (Consumer "
                           "secret). Copy both from the page WordPress shows after you press Generate.", "auth")
        self.http = http or httpx.Client(timeout=20, follow_redirects=True)
        self._query_auth = False  # some hosts strip the Authorization header; then the key goes in the URL

    def get(self, path: str, params: dict | None = None) -> httpx.Response:
        url = f"{self.shop}/wp-json/wc/v3/{path.lstrip('/')}"
        p = dict(params or {})
        try:
            if not self._query_auth:
                r = self.http.get(url, params=p, auth=(self.client_id, self.secret))
                if r.status_code != 401:
                    return r
                self._query_auth = True
            return self.http.get(url, params=p | {"consumer_key": self.client_id, "consumer_secret": self.secret})
        except httpx.HTTPError as err:
            raise WooError(f"Couldn't reach {self.shop} ({type(err).__name__}). Check the address and that the "
                           "site is online.") from err

    def check(self) -> dict:
        """Prove the key works before saving it. Returns {'name': site title}."""
        r = self.get("orders", {"per_page": 1})
        if r.status_code != 200:
            raise _explain(r)
        name = ""
        try:
            info = self.http.get(f"{self.shop}/wp-json", timeout=10)
            name = (info.json() or {}).get("name", "") if info.status_code == 200 else ""
        except (httpx.HTTPError, ValueError):
            pass
        return {"name": re.sub(r"<[^>]+>", "", name).strip() or urlparse(self.shop).hostname or "My website"}

    def orders(self, since: str | None, max_pages: int = 10) -> list[dict]:
        """Orders changed since `since` (ISO time), newest first; up to 1,000 on the first import."""
        out: list[dict] = []
        params = {"per_page": 100, "orderby": "modified" if since else "date", "order": "desc"}
        if since:
            params |= {"modified_after": since.rstrip("Z")[:19], "dates_are_gmt": "true"}
        for page in range(1, max_pages + 1):
            r = self.get("orders", params | {"page": page})
            if r.status_code != 200:
                raise _explain(r)
            batch = r.json()
            out += [o for o in batch if o.get("status") not in ("checkout-draft", "trash", "auto-draft")]
            if len(batch) < 100 or page >= int(r.headers.get("X-WP-TotalPages", page)):
                break
        return out


def _status(s: str) -> str:
    s = (s or "").lower()
    if s in ("cancelled", "failed", "refunded"):
        return "cancelled"
    if "rto" in s or "return" in s:
        return "rto"
    if s in ("completed", "delivered") or "deliver" in s:
        return "delivered"
    if "ship" in s or "dispatch" in s or "transit" in s:
        return "shipped"
    if "pack" in s or "ready" in s:
        return "packed"
    return "placed"  # pending, processing, on-hold and custom 'new' states: the seller confirms first


def map_order(o: dict) -> dict:
    """One WooCommerce order -> one SellerPilot order row (same columns as Shopify and CSV orders), plus
    tracker fields the sync writes separately."""
    ship = o.get("shipping") or {}
    bill = o.get("billing") or {}
    addr = ship if (ship.get("address_1") or ship.get("city")) else bill
    name = " ".join(x for x in (addr.get("first_name"), addr.get("last_name")) if x).strip() or \
        " ".join(x for x in (bill.get("first_name"), bill.get("last_name")) if x).strip() or "Customer"
    phone = re.sub(r"\D", "", (ship.get("phone") or bill.get("phone") or ""))[-10:]
    items = o.get("line_items") or []
    product = (items[0].get("name") or "Item") if items else "Item"
    if len(items) > 1:
        product += f" + {len(items) - 1} more"
    qty = sum(int(i.get("quantity") or 0) for i in items) or 1
    cod = (o.get("payment_method") or "").lower() == "cod"
    status = _status(o.get("status"))
    paid = bool(o.get("date_paid") or o.get("date_paid_gmt")) or o.get("status") in ("processing", "completed")
    if status == "placed" and paid and not cod:
        status = "confirmed"  # already paid online: nothing to confirm, it's ready to pack
    if cod:
        payment = {"delivered": "collected", "rto": "refused"}.get(status, "cod")
    else:
        payment = "paid" if paid else "upi_pending"
    refund = ""
    if o.get("refunds") and status == "delivered":
        refund = next((r.get("reason") for r in o["refunds"] if r.get("reason")), "") or "Refunded on website"
    return {
        "order_id": f"WC-{o.get('number') or o.get('id')}",
        "customer_name": name, "phone": phone, "email": (bill.get("email") or "").strip(),
        "customer_key": str(o.get("customer_id") or "") if o.get("customer_id") else "",
        "product": product[:120], "category": "general",
        "amount": float(o.get("total") or 0),
        "payment_method": "COD" if cod else (o.get("payment_method_title") or "Prepaid")[:30],
        "status": status, "order_date": (o.get("date_created") or "")[:10],
        "delivered_date": (o.get("date_completed") or "")[:10] or None if status == "delivered" else None,
        "city": addr.get("city") or "", "pincode": re.sub(r"\D", "", addr.get("postcode") or "")[:6],
        "address": ", ".join(x for x in (addr.get("address_1"), addr.get("address_2"), addr.get("city"),
                                         addr.get("state")) if x),
        "return_reason": refund,
        "_quantity": qty, "_payment": payment, "_note": (o.get("customer_note") or "")[:500],
    }


def sync_store(db, client: WooClient, since: str | None) -> dict:
    """Pull orders changed since `since` into the store. Same report shape as the Shopify sync."""
    from . import tracker
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = client.orders(since)
    rows = [map_order(o) for o in raw]
    report = db.upsert_orders(rows) if rows else {"orders": 0, "customers": 0, "returns": 0, "errors": []}
    if rows:
        tracker.ensure(db)
        with db.conn() as c:
            for r in rows:
                oid = r["order_id"].upper()
                c.execute("UPDATE orders SET channel=COALESCE(channel,'website'), quantity=?, "
                          "notes=COALESCE(NULLIF(notes,''), ?) WHERE order_id=?", (r["_quantity"], r["_note"], oid))
                # the website is the source of truth for money it handled; keep what the seller marked otherwise
                c.execute("UPDATE orders SET payment_status=? WHERE order_id=? AND (payment_status IS NULL OR "
                          "payment_status IN ('upi_pending','cod') OR ? IN ('paid','collected','refused'))",
                          (r["_payment"], oid, r["_payment"]))
    cod_new = sum(1 for r in rows if r["payment_method"] == "COD" and r["status"] in ("placed", "packed"))
    return report | {"fetched": len(raw), "cod_to_ship": cod_new, "synced_at": started}
