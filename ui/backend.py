"""Two ways for the UI to reach the agents:

* LocalBackend - runs the StoreRegistry (all stores + agents) inside the Streamlit process
                 (one-app deployment such as Streamlit Community Cloud, or local use).
* HttpBackend  - calls the FastAPI service (production-style separate frontend/backend).

Set API_URL to use the HTTP backend; leave it empty for the local one. Every method takes a
store_id: each seller's data lives in its own isolated store.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Iterator

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class LocalBackend:
    mode = "embedded"

    def __init__(self):
        from supportpilot.config import settings
        from supportpilot.stores import StoreRegistry

        settings.policies_dir = str(ROOT / "data" / "policies")
        settings.data_dir = str(ROOT / "storage")
        self.settings = settings
        from supportpilot.accounts import Accounts
        self.reg = StoreRegistry(settings)
        self.llm = self.reg.llm
        self.accounts = Accounts(self.reg.meta)

    def svc(self, store):
        return self.reg.service(store)

    # ---- platform
    def health(self):
        return {"llm_provider": self.settings.llm_provider, "model": self.llm.model,
                "permanent_storage": bool(self.reg.snapshots), "accounts": True}

    show_demo = os.getenv("SHOW_DEMO", "").lower() in ("1", "true", "yes")

    def stores(self, user_id=None):
        return self.reg.list_stores(user_id, include_demo=self.show_demo)

    def order_count(self, store):
        return self.svc(store).db.one("SELECT COUNT(*) AS n FROM orders")["n"]

    def tag_order(self, store, order_id, tags):
        out = self.reg.tag_order(store, order_id, tags)
        return out

    def can_access(self, store, user_id):
        return self.reg.can_access(store, user_id)

    def store_status(self, store):
        return self.reg.status(store)

    # ---- order tracker (website, WhatsApp, Instagram, phone)
    def _db(self, store):
        from supportpilot import tracker
        db = self.svc(store).db
        tracker.ensure(db)
        return db

    def tracker_summary(self, store):
        from supportpilot import tracker
        return tracker.summary(self._db(store))

    def tracker_orders(self, store, stage=None, channel=None):
        from supportpilot import tracker
        return tracker.orders(self._db(store), stage, channel)

    def tracker_order(self, store, order_id):
        from supportpilot import tracker
        return tracker.get(self._db(store), order_id)

    def payments_due(self, store):
        from supportpilot import tracker
        return tracker.payments_due(self._db(store))

    def extract_order(self, store, text):
        from supportpilot import tracker
        db = self._db(store)
        catalog = {r["product"]: int(r["amount"] / max(1, r["q"] or 1)) for r in db.query(
            "SELECT product, amount, quantity AS q FROM orders WHERE amount > 0 ORDER BY order_date")}
        draft, how, warn = tracker.extract_order(self.llm, text, catalog)
        return draft.model_dump(), how, warn

    def add_order(self, store, data):
        from supportpilot import tracker
        o = tracker.add_order(self._db(store), data)
        self.reg.persist()
        return o

    def set_stage(self, store, order_id, status, courier="", tracking_id=""):
        from supportpilot import tracker
        o = tracker.set_stage(self._db(store), order_id, status, courier, tracking_id)
        self.reg.persist()
        return o

    def set_payment(self, store, order_id, payment):
        from supportpilot import tracker
        o = tracker.set_payment(self._db(store), order_id, payment)
        self.reg.persist()
        return o

    def delete_order(self, store, order_id):
        from supportpilot import tracker
        ok = tracker.delete_order(self._db(store), order_id)
        self.reg.persist()
        return ok

    def store_setting(self, store, key, default=""):
        from supportpilot import tracker
        return tracker.setting(self._db(store), key, default)

    def set_store_setting(self, store, key, value):
        from supportpilot import tracker
        tracker.set_setting(self._db(store), key, value)
        self.reg.persist()

    def tracking_link(self, store, order_id):
        from supportpilot import tracker
        tok = tracker.token_for(self._db(store), order_id)
        self.reg.persist()
        base = os.getenv("APP_URL", "https://vamsi-supportpilot.streamlit.app/").rstrip("/")
        return f"{base}/?t={store}~{tok}"

    def public_track(self, ref):
        """Customer's tracking page: no login. ref = '<store>~<token>'; only that one order is visible."""
        from supportpilot import tracker
        store, _, tok = (ref or "").partition("~")
        meta = self.reg.get(store) if store else None
        if not meta:
            return None
        view = tracker.public_view(self._db(store), tok)
        return view | {"store_name": meta["name"]} if view else None

    # ---- many chats at once
    def extract_many(self, store, chats: list[dict], limit: int = 30):
        """Read up to `limit` customer chats into order drafts for one review table."""
        out = []
        for c in chats[:limit]:
            d, how, warn = self.extract_order(store, c["text"])
            if not d.get("customer_name") and c.get("customer"):
                d["customer_name"] = c["customer"]
                warn = [w for w in warn if not w.startswith("Customer name")]
            out.append({"draft": d, "how": how, "warnings": warn})
        return out

    # ---- the seller's public order link
    def order_link(self, store, create=False):
        """'<APP_URL>/?order=<store>~<code>' when the link is on, else None. create=True turns it on."""
        import secrets as _secrets
        from supportpilot import tracker
        db = self._db(store)
        code = tracker.setting(db, "order_link")
        if not code and create:
            code = _secrets.token_urlsafe(6)
            tracker.set_setting(db, "order_link", code)
            self.reg.persist()
        if not code:
            return None
        base = os.getenv("APP_URL", "https://vamsi-supportpilot.streamlit.app/").rstrip("/")
        return f"{base}/?order={store}~{code}"

    def disable_order_link(self, store):
        from supportpilot import tracker
        tracker.set_setting(self._db(store), "order_link", "")
        self.reg.persist()

    def _link_store(self, ref):
        from supportpilot import tracker
        store, _, code = (ref or "").partition("~")
        meta = self.reg.get(store) if store else None
        if not meta or meta.get("is_demo") or len(code) < 6:
            return None, None
        db = self._db(store)
        saved = tracker.setting(db, "order_link")
        import hmac as _hmac
        if not saved or not _hmac.compare_digest(saved, code):
            return None, None
        return store, db

    def public_order_form(self, ref):
        """What a customer sees on the order link: the shop's name, its items and prices. Nothing else."""
        from supportpilot import tracker
        store, db = self._link_store(ref)
        if not store:
            return None
        return {"store_name": self.reg.get(store)["name"],
                "catalog": tracker.parse_catalog(tracker.setting(db, "catalog")),
                "upi": bool(tracker.setting(db, "upi_id"))}

    def public_place_order(self, ref, form):
        from supportpilot import tracker
        store, db = self._link_store(ref)
        if not store:
            raise PermissionError("This order link isn't active any more. Ask the seller for a new one.")
        o = tracker.place_link_order(db, form, tracker.parse_catalog(tracker.setting(db, "catalog")))
        self.reg.persist()
        return {"order_id": o["order_id"], "amount": o["amount"], "product": o["product"],
                "quantity": o.get("quantity") or 1, "track": self.tracking_link(store, o["order_id"])}

    # ---- WooCommerce (WordPress) websites
    def woo_key_page(self, site):
        from supportpilot.woocommerce import key_page_url
        return key_page_url(site)

    def woo_connect(self, user_id, site, key, secret, store=None):
        if not user_id:
            raise PermissionError("Sign in first.")
        if store and not self.reg.can_access(store, user_id):
            raise PermissionError("That store isn't yours.")

        def check(uid):
            user = self.accounts.get(uid)
            if user is None:
                raise PermissionError("Account not found. Sign in and try again.")
            self.accounts.check_new_store(user, self.reg.owned_count(uid), 0)
        return self.reg.connect_woocommerce(store, site, key, secret, owner_id=user_id, owner_check=check)

    def order_actions(self, store):
        from supportpilot import automations
        return automations.order_actions(self.svc(store).db)

    def prepare_cod_draft(self, store, order: dict, language: str) -> dict:
        """Write the WhatsApp confirmation once and keep it in the Outbox (survives reloads; never sent by us)."""
        from supportpilot import automations
        from supportpilot.rto import confirmation_message
        db = self.svc(store).db
        automations.ensure(db)
        row = db.one("SELECT message FROM outbox WHERE ref=?", (f"cod_confirm:{order['order_id']}",))
        if row:  # already prepared: same text, no second AI call, no duplicate
            return {"message": row["message"], "new": False}
        msg = confirmation_message(self.llm, order, self.reg.get(store)["name"], language)
        new = automations.queue_message(db, "cod_confirm", order["order_id"], order.get("customer_name") or "",
                                        order.get("phone") or "", msg)
        automations.log(db, "draft", f"Prepared a WhatsApp confirmation for {order['order_id']}")
        self.reg.persist()
        return {"message": msg, "new": new}

    # ---- live data (Shopify)
    def connection(self, store):
        return self.reg.connection(store)

    def connect_shopify(self, store, shop, client_id, client_secret):
        return self.reg.connect_shopify(store, shop, client_id, client_secret)

    def disconnect(self, store):
        self.reg.disconnect(store)

    # ---- one-click Shopify connect
    def shopify_ready(self):
        from supportpilot.stores import shopify_app
        return bool(shopify_app()[0] and shopify_app()[1])

    def shopify_connect_url(self, user_id, shop, store=None):
        from supportpilot.shopify import authorize_url
        from supportpilot.stores import shopify_app
        import os
        if not user_id:
            raise PermissionError("Sign in first.")
        if store and not self.reg.can_access(store, user_id):
            raise PermissionError("That store isn't yours.")
        redirect = os.getenv("APP_URL", "https://vamsi-supportpilot.streamlit.app/")
        return authorize_url(shop, shopify_app()[0], redirect, self.reg.oauth_state(user_id, store))

    def finish_shopify(self, params):
        def check(uid):
            user = self.accounts.get(uid)
            if user is None:
                raise PermissionError("Account not found. Sign in and try again.")
            self.accounts.check_new_store(user, self.reg.owned_count(uid), 0)
        return self.reg.finish_oauth(params, owner_check=check)

    def sync(self, store, force=False):
        return self.reg.sync(store, force=force)

    # ---- copilot & automations
    def copilot(self, store, text):
        from supportpilot.copilot import run
        return run(self.reg, store, text)

    def copilot_execute(self, store, action):
        from supportpilot.copilot import execute
        return execute(self.reg, store, action)

    def automations(self, store):
        from supportpilot import automations
        db = self.svc(store).db
        return {"states": automations.states(db), "catalog": automations.AUTOMATIONS,
                "outbox": automations.outbox(db), "activity": automations.activity(db),
                "last": {k: automations.last_result(db, k) for k in automations.AUTOMATIONS}}

    def set_automation(self, store, key, enabled):
        from supportpilot import automations
        automations.set_state(self.svc(store).db, key, enabled)
        self.reg.persist()

    def run_automations(self, store):
        return self.reg.run_automations(store)

    def mark_outbox(self, store, outbox_id, status):
        from supportpilot import automations
        automations.mark(self.svc(store).db, outbox_id, status)
        self.reg.persist()

    def carts(self, store):
        return self.reg.carts(store)

    # ---- accounts & plans
    def signup(self, email, name, password):
        user = self.accounts.signup(email, name, password)
        self.reg.persist()
        return user

    def login(self, email, password):
        return self.accounts.login(email, password)

    def user(self, user_id):
        return self.accounts.get(user_id)

    def new_session(self, user_id):
        tok = self.accounts.new_session(user_id)
        self.reg.persist()  # survives a restart of the free host
        return tok

    def session_user(self, token):
        return self.accounts.session_user(token)

    def end_session(self, token):
        self.accounts.end_session(token)
        self.reg.persist()

    def start_trial(self, user_id, plan="growth"):
        user = self.accounts.start_trial(user_id, plan)
        self.reg.persist()
        return user

    def usage(self, user_id):
        """Stores owned and AI customer replies used this month across them."""
        since = self.accounts.month_start()
        stores = [s for s in self.reg.list_stores(user_id) if s["owner_id"] == user_id]
        msgs = sum(self.svc(s["store_id"]).db.one("SELECT COUNT(*) AS n FROM runs WHERE created_at >= ?",
                                                    (since,))["n"] for s in stores)
        return {"stores": len(stores), "ai_messages": msgs}

    def rules(self, store):
        return self.reg.get(store)["rules"].model_dump()

    def update_rules(self, store, rules: dict):
        from supportpilot.schemas import StoreRules
        self.reg.update_rules(store, StoreRules.model_validate(rules))

    def extract_rules(self, policy: str):
        from supportpilot.onboarding import extract_rules
        rules, how = extract_rules(self.llm, policy)
        return rules.model_dump(), how

    def create_store(self, name, category, policy, csv_text, rules: dict, user_id=None):
        from supportpilot.schemas import StoreRules
        user = self.accounts.get(user_id) if user_id else None
        if user is None:
            raise PermissionError("Create a free account first, so your store stays private to you.")
        rows = max(0, len([ln for ln in csv_text.splitlines() if ln.strip()]) - 1)
        self.accounts.check_new_store(user, self.reg.owned_count(user_id), rows)
        return self.reg.create_store(name, policy, csv_text, StoreRules.model_validate(rules), category,
                                     owner_id=user_id)

    # ---- customer support
    def customers(self, store, limit=25):
        return self.svc(store).db.query("SELECT c.customer_id, c.name, c.city, c.tier, COUNT(o.order_id) AS orders FROM "
                                        "customers c JOIN orders o USING(customer_id) GROUP BY c.customer_id "
                                        "ORDER BY MAX(o.order_date) DESC LIMIT ?", (limit,))

    def orders(self, store, customer):
        return self.svc(store).services.list_orders(customer)

    def thread(self, store, customer, thread_id):
        return self.svc(store).get_thread(customer, thread_id)["messages"]

    def stream(self, store, customer, message, thread_id, photo=None, photo_mime="image/jpeg") -> Iterator[dict]:
        owner = (self.reg.get(store) or {}).get("owner_id")
        if owner:
            user = self.accounts.get(owner)
            lim = self.accounts.limits(user)
            if user and self.usage(owner)["ai_messages"] >= lim["ai_messages"]:
                yield {"type": "final", "reply": "Sorry, this store has used its AI replies for this month. The owner "
                       "will reply to you personally.", "thread_id": thread_id or "", "outcome": "escalated",
                       "path": [], "metrics": {}, "limit_reached": True}
                return
        yield from self.svc(store).stream(customer, message, thread_id, photo, photo_mime)
        self.reg.persist()

    def transcribe(self, store, customer, audio: bytes) -> str:
        return self.svc(store).transcribe(audio)

    def evidence(self, path):
        try:
            return Path(path).read_bytes() if path else None
        except OSError:
            return None

    # ---- seller ops
    def approvals(self, store):
        return self.svc(store).pending_approvals()

    def decide(self, store, refund_id, decision, reviewer, note):
        from supportpilot.schemas import ApprovalDecision
        out = self.svc(store).resume_refund(refund_id, ApprovalDecision(decision=decision, reviewer=reviewer,
                                                                        note=note))
        self.reg.persist()
        return out

    def tickets(self, store):
        return self.svc(store).services.list_tickets()

    def metrics(self, store):
        return self.svc(store).metrics()

    def graph(self, store):
        return self.svc(store).graph.mermaid()

    def reset(self, store):
        self.svc(store).db.seed()

    def cod_queue(self, store):
        from supportpilot.rto import cod_queue, store_cod_rto_rate
        db = self.svc(store).db
        prepaid = db.one("SELECT SUM(status='rto') AS r, COUNT(*) AS n FROM orders WHERE payment_method!='COD' AND "
                         "status IN ('rto','delivered')")
        return {"orders": cod_queue(db), "cod_rto_rate": store_cod_rto_rate(db),
                "prepaid_rto_rate": (prepaid["r"] or 0) / prepaid["n"] if prepaid and prepaid["n"] else None}

    def cod_message(self, store, risk: dict, language: str):
        from supportpilot.rto import confirmation_message
        return confirmation_message(self.llm, risk, self.reg.get(store)["name"], language)

    def insights(self, store):
        from supportpilot.insights import returns_report
        return returns_report(self.svc(store).db, self.llm)

    def listing_fix(self, store, product: dict):
        from supportpilot.insights import draft_listing_fix
        return draft_listing_fix(self.llm, product)

    def ask(self, store, question: str):
        from supportpilot.analyst import ask
        out = ask(self.llm, self.svc(store).db, question)
        return out | {"rows": [list(r) for r in out["rows"]]}

    def trends(self, store):
        from supportpilot.analyst import trends
        return trends(self.svc(store).db)


# Every method whose first argument is a store id. ScopedBackend checks ownership before any of them runs.
STORE_METHODS = {
    "order_count", "tag_order", "connection", "connect_shopify", "disconnect", "sync", "copilot", "copilot_execute",
    "automations", "set_automation", "run_automations", "mark_outbox", "carts", "rules", "update_rules", "customers",
    "orders", "thread", "stream", "transcribe", "approvals", "decide", "tickets", "metrics", "graph", "reset",
    "cod_queue", "cod_message", "insights", "listing_fix", "ask", "trends", "store_status", "order_actions",
    "prepare_cod_draft", "tracker_summary", "tracker_orders", "tracker_order", "payments_due", "extract_order",
    "add_order", "set_stage", "set_payment", "store_setting", "set_store_setting", "tracking_link",
    "extract_many", "order_link", "disable_order_link", "delete_order",
}


class ScopedBackend:
    """Tenant guard: wraps a backend for one signed-in seller. Any call on a store that isn't theirs (or the shared
    demo store) raises PermissionError on the server side, whatever the UI sends."""

    def __init__(self, inner, user_fn):
        self._inner, self._user_fn = inner, user_fn

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if name not in STORE_METHODS or not callable(attr):
            return attr

        def guarded(store, *args, **kwargs):
            if not self._inner.can_access(store, self._user_fn()):
                raise PermissionError("That store isn't yours.")
            return attr(store, *args, **kwargs)
        return guarded


class HttpBackend:
    """Same interface over the REST API (see api.py). Seller accounts live in the embedded app; the API is the
    admin/integration surface (protected by ADMIN_API_KEY), so it sees every store."""
    mode = "api"

    def can_access(self, store, user_id):
        return True

    def _no_accounts(self, *a, **k):
        raise NotImplementedError("Seller accounts are available when the app runs without API_URL.")

    signup = login = user = start_trial = usage = connect_shopify = disconnect = tag_order = _no_accounts
    copilot = copilot_execute = automations = set_automation = run_automations = mark_outbox = carts = _no_accounts
    tracker_summary = tracker_orders = tracker_order = payments_due = extract_order = add_order = _no_accounts
    set_stage = set_payment = store_setting = set_store_setting = tracking_link = public_track = _no_accounts
    extract_many = order_link = disable_order_link = public_order_form = public_place_order = _no_accounts
    delete_order = _no_accounts
    woo_key_page = woo_connect = new_session = session_user = end_session = _no_accounts
    show_demo = True

    def order_count(self, store):
        return 1

    def connection(self, store):
        return None

    def shopify_ready(self):
        return False

    def store_status(self, store):
        return {"state": "api", "label": "Admin API", "detail": "", "action": None, "orders": None, "shop": None,
                "last_sync": None}

    def order_actions(self, store):
        return {}

    def prepare_cod_draft(self, store, order, language):
        return {"message": self.cod_message(store, order, language), "new": True}

    def sync(self, store, force=False):
        return None

    def __init__(self, url: str, admin_key: str):
        self.url, self.admin_key = url.rstrip("/"), admin_key

    def _req(self, method, path, store=None, customer=None, admin=False, **kw):
        headers = {}
        if store:
            headers["X-Store-Id"] = store
        if customer:
            headers["X-Customer-Id"] = customer
        if admin:
            headers["X-Admin-Key"] = self.admin_key
        r = httpx.request(method, f"{self.url}{path}", headers=headers, timeout=120, **kw)
        if r.status_code == 501:
            raise NotImplementedError(r.json().get("detail"))
        r.raise_for_status()
        return r.json()

    def health(self):
        return self._req("GET", "/health")

    def stores(self, user_id=None):
        return self._req("GET", "/stores")

    def rules(self, store):
        return self._req("GET", f"/stores/{store}/rules", admin=True)

    def update_rules(self, store, rules):
        self._req("PUT", f"/stores/{store}/rules", admin=True, json=rules)

    def extract_rules(self, policy):
        r = self._req("POST", "/onboarding/extract-rules", admin=True, json={"policy_text": policy})
        return r["rules"], r["how"]

    def create_store(self, name, category, policy, csv_text, rules, user_id=None):
        return self._req("POST", "/stores", admin=True, json={"name": name, "category": category,
                                                              "policy_text": policy, "orders_csv": csv_text,
                                                              "rules": rules})["store_id"]

    def customers(self, store, limit=25):
        return self._req("GET", f"/stores/{store}/customers", admin=True)

    def orders(self, store, customer):
        return self._req("GET", "/me/orders", store=store, customer=customer)

    def thread(self, store, customer, thread_id):
        return self._req("GET", f"/threads/{thread_id}", store=store, customer=customer)["messages"]

    def stream(self, store, customer, message, thread_id, photo=None, photo_mime="image/jpeg"):
        import base64
        body = {"message": message, "thread_id": thread_id}
        if photo:
            body |= {"image_base64": base64.b64encode(photo).decode(), "image_mime": photo_mime}
        with httpx.stream("POST", f"{self.url}/chat/stream", json=body, timeout=120,
                          headers={"X-Customer-Id": customer, "X-Store-Id": store}) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("data: "):
                    yield json.loads(line[6:])

    def transcribe(self, store, customer, audio):
        return self._req("POST", "/transcribe", store=store, customer=customer,
                         files={"file": ("voice.wav", audio, "audio/wav")})["text"]

    def evidence(self, path):
        return None  # photos stay on the API server

    def approvals(self, store):
        return self._req("GET", "/admin/approvals", store=store, admin=True)

    def decide(self, store, refund_id, decision, reviewer, note):
        return self._req("POST", f"/admin/approvals/{refund_id}", store=store, admin=True,
                         json={"decision": decision, "reviewer": reviewer, "note": note})

    def tickets(self, store):
        return self._req("GET", "/admin/tickets", store=store, admin=True)

    def metrics(self, store):
        return self._req("GET", "/admin/metrics", store=store, admin=True)

    def graph(self, store):
        return self._req("GET", "/admin/graph", store=store, admin=True)["mermaid"]

    def reset(self, store):
        self._req("POST", "/admin/reset-demo", store=store, admin=True)

    def cod_queue(self, store):
        return self._req("GET", f"/stores/{store}/cod-risk", admin=True)

    def cod_message(self, store, risk, language):
        return self._req("POST", f"/stores/{store}/cod-risk/{risk['order_id']}/message", admin=True,
                         params={"language": language})["message"]

    def insights(self, store):
        return self._req("GET", f"/stores/{store}/insights", admin=True)

    def listing_fix(self, store, product):
        return self._req("POST", f"/stores/{store}/insights/listing-fix", admin=True, json=product)["text"]

    def ask(self, store, question):
        return self._req("POST", f"/stores/{store}/ask", admin=True, json={"question": question})

    def trends(self, store):
        return self._req("GET", f"/stores/{store}/trends", admin=True)


def load_secrets_into_env() -> None:
    """Streamlit Cloud stores settings in st.secrets; copy top-level ones into env vars
    so supportpilot.config picks them up (must run before supportpilot is imported)."""
    try:
        import streamlit as st
        for key, value in st.secrets.items():
            if isinstance(value, (str, int, float)):
                os.environ.setdefault(key, str(value))
    except Exception:
        pass  # no secrets file - fine when running locally with .env
