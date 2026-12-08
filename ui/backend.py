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
                "outbox": automations.outbox(db), "activity": automations.activity(db)}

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
    show_demo = True

    def order_count(self, store):
        return 1

    def connection(self, store):
        return None

    def shopify_ready(self):
        return False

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
