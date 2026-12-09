"""Multi-tenant store registry.

Every seller gets an isolated tenant: its own SQLite database, its own vector collection,
its own checkpoints and its own approved StoreRules. Agents for one store physically
cannot query another store's data (database-per-tenant isolation).

    registry = StoreRegistry()
    sid = registry.create_store("Kalamkari Kraft", policy_text, orders_csv, rules)
    registry.service(sid).chat("C1A2B3C", "where is my order ORD-77?")
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
import shutil
import threading
import uuid
from dataclasses import replace
from pathlib import Path

from .config import Settings, settings as default_settings
from .db import Database
from .llm import BaseLLM, get_llm
from .persistence import Snapshotter
from .schemas import StoreRules
from .support import SupportService

DEMO_ID = "shopverse"


DEFAULT_POLICY = ("Returns are accepted within 7 days of delivery for unused items with tags and original packaging. "
                  "Damaged or wrong items must be reported within 48 hours with photos. Refunds go to the original "
                  "payment method within 5-7 working days; Cash on Delivery orders are refunded by UPI or bank "
                  "transfer. Orders can be cancelled until they are shipped. Innerwear, cosmetics and perishable "
                  "items cannot be returned.")


def _ts(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def shopify_app() -> tuple[str, str]:
    """SellerPilot's own Shopify app (set once by the operator, never by sellers)."""
    return os.getenv("SHOPIFY_CLIENT_ID", "").strip(), os.getenv("SHOPIFY_CLIENT_SECRET", "").strip()


class StoreRegistry:
    def __init__(self, cfg: Settings | None = None, llm: BaseLLM | None = None, root: str | Path | None = None,
                 policies_dir: str | Path | None = None, snapshots: Snapshotter | None = None):
        self.cfg = cfg or default_settings
        self.root = Path(root or Path(self.cfg.data_dir) / "stores")
        self.root.mkdir(parents=True, exist_ok=True)
        self.llm = llm or get_llm(self.cfg)
        self.demo_policies = Path(policies_dir or self.cfg.policies_dir)
        self.snapshots = snapshots if snapshots is not None else Snapshotter.from_env(self.root)
        if self.snapshots:
            try:
                self.snapshots.restore()  # free hosts wipe the disk on restart; bring every store back first
            except Exception:  # noqa: BLE001
                # never save over the good copy with an empty disk: run without permanent storage this time
                self.snapshots = None
        self.meta = Database(self.root / "registry.db")
        self.meta.execute("CREATE TABLE IF NOT EXISTS stores (store_id TEXT PRIMARY KEY, name TEXT, category TEXT, "
                          "rules TEXT, is_demo INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        self.meta.execute("CREATE TABLE IF NOT EXISTS connections (store_id TEXT PRIMARY KEY, kind TEXT, shop TEXT, "
                          "client_id TEXT, secret TEXT, last_sync TEXT, last_status TEXT, last_report TEXT)")
        self.meta.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        self._clients: dict = {}
        self._last_poll: dict[str, float] = {}
        cols = {r["name"] for r in self.meta.query("PRAGMA table_info(stores)")}
        if "owner_id" not in cols:
            self.meta.execute("ALTER TABLE stores ADD COLUMN owner_id TEXT")
        self._services: dict[str, SupportService] = {}
        self._lock = threading.Lock()
        if not self.get(DEMO_ID):
            self.meta.execute("INSERT INTO stores (store_id, name, category, rules, is_demo) VALUES (?,?,?,?,1)",
                              (DEMO_ID, "Shopverse (demo)", "multi-category", StoreRules().model_dump_json()))

    # ---------------------------------------------------------------- metadata
    def list_stores(self, user_id: str | None = None, include_all: bool = False,
                    include_demo: bool = True) -> list[dict]:
        """Stores someone may open: their own, plus the sample store if shown (or every store, for the admin API)."""
        cols = "store_id, name, category, is_demo, owner_id, created_at"
        if include_all:
            return self.meta.query(f"SELECT {cols} FROM stores ORDER BY is_demo DESC, created_at")
        demo = "is_demo=1 OR " if include_demo else ""
        return self.meta.query(f"SELECT {cols} FROM stores WHERE {demo}(owner_id IS NOT NULL AND owner_id=?) "
                               "ORDER BY is_demo DESC, created_at", (user_id or "",))

    def can_access(self, store_id: str, user_id: str | None) -> bool:
        row = self.meta.one("SELECT is_demo, owner_id FROM stores WHERE store_id=?", (store_id,))
        return bool(row) and (bool(row["is_demo"]) or (row["owner_id"] is not None and row["owner_id"] == user_id))

    def owned_count(self, user_id: str) -> int:
        return self.meta.one("SELECT COUNT(*) AS n FROM stores WHERE owner_id=?", (user_id,))["n"]

    def persist(self) -> None:
        """Save changed files to permanent storage (no-op without DATABASE_URL)."""
        if self.snapshots:
            self.snapshots.save()

    def get(self, store_id: str) -> dict | None:
        row = self.meta.one("SELECT * FROM stores WHERE store_id=?", (store_id,))
        if row:
            row["rules"] = StoreRules.model_validate_json(row["rules"])
        return row

    def store_dir(self, store_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9-]{3,40}", store_id):
            raise ValueError("invalid store id")
        return self.root / store_id

    # ---------------------------------------------------------------- onboarding
    def create_store(self, name: str, policy_text: str, orders_csv: str, rules: StoreRules,
                     category: str = "general", owner_id: str | None = None) -> str:
        name = name.strip()[:60]
        if not name:
            raise ValueError("Store name is required")
        if len(policy_text.strip()) < 40:
            raise ValueError("Please paste your full return/refund policy (at least a few sentences)")
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "store"
        store_id = f"{slug}-{uuid.uuid4().hex[:4]}"
        d = self.store_dir(store_id)
        try:
            (d / "policies").mkdir(parents=True)
            (d / "policies" / "policy.md").write_text(f"# {name}: Returns, Refunds and Shipping Policy\n\n"
                                                      f"{policy_text.strip()}\n", encoding="utf-8")
            store_db = Database(d / "supportpilot.db")
            report = store_db.import_orders_csv(orders_csv) if orders_csv.strip() else \
                {"customers": 0, "orders": 0, "returns": 0, "errors": [], "note": "connect a live source"}
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise
        self.meta.execute("INSERT INTO stores (store_id, name, category, rules, owner_id) VALUES (?,?,?,?,?)",
                          (store_id, name, category, rules.model_dump_json(), owner_id))
        (d / "import_report.json").write_text(json.dumps(report))
        self.persist()
        return store_id

    def update_rules(self, store_id: str, rules: StoreRules) -> None:
        self.meta.execute("UPDATE stores SET rules=? WHERE store_id=?", (rules.model_dump_json(), store_id))
        with self._lock:
            svc = self._services.get(store_id)
        if svc:
            svc.services.rules = rules
        self.persist()

    # ---------------------------------------------------------------- per-store agents
    def service(self, store_id: str = DEMO_ID) -> SupportService:
        with self._lock:
            if store_id in self._services:
                return self._services[store_id]
            meta = self.get(store_id)
            if meta is None:
                raise KeyError(f"unknown store {store_id}")
            if meta["is_demo"]:
                cfg = replace(self.cfg, data_dir=str(self.store_dir(store_id)), policies_dir=str(self.demo_policies),
                              collection="policies_demo")
            else:
                cfg = replace(self.cfg, data_dir=str(self.store_dir(store_id)),
                              policies_dir=str(self.store_dir(store_id) / "policies"),
                              collection=f"policies_{store_id.replace('-', '_')}")
            svc = SupportService.create(cfg, llm=self.llm, memory_vectors=True, rules=meta["rules"],
                                        seed_if_empty=bool(meta["is_demo"]))
            svc.store_id, svc.store_name = store_id, meta["name"]
            self._services[store_id] = svc
            return svc

    # ---------------------------------------------------------------- live connections (Shopify)
    def _fernet(self):
        """Encrypts Shopify tokens at rest. SECRET_KEY (kept in the host's secrets, not the database) is used when
        set; a key generated earlier and stored in the database still decrypts old data, so adding SECRET_KEY
        later breaks nothing (new writes use SECRET_KEY)."""
        from cryptography.fernet import Fernet, MultiFernet

        def make(k: str) -> Fernet:
            return Fernet(base64.urlsafe_b64encode(hashlib.sha256(k.encode()).digest()))
        row = self.meta.one("SELECT value FROM settings WHERE key='fernet'")
        env = os.getenv("SECRET_KEY", "").strip()
        if env:
            return MultiFernet([make(env)] + ([make(row["value"])] if row else []))
        key = row["value"] if row else secrets.token_urlsafe(32)
        if not row:
            self.meta.execute("INSERT INTO settings VALUES ('fernet', ?)", (key,))
        return MultiFernet([make(key)])

    def secret_key_set(self) -> bool:
        return bool(os.getenv("SECRET_KEY", "").strip())

    def connection(self, store_id: str) -> dict | None:
        """Public view of a store's live connection (never includes the secret)."""
        row = self.meta.one("SELECT kind, shop, client_id, last_sync, last_status, last_report FROM connections "
                            "WHERE store_id=?", (store_id,))
        if row:
            row["client_id"] = row["client_id"][:6] + "…" if row["client_id"] else ""
            row["last_report"] = json.loads(row["last_report"] or "{}")
        return row

    def _client(self, store_id: str):
        from .shopify import ShopifyClient
        if store_id not in self._clients:
            row = self.meta.one("SELECT * FROM connections WHERE store_id=?", (store_id,))
            if not row:
                return None
            secret = self._fernet().decrypt(row["secret"].encode()).decode()
            if row["kind"] == "woocommerce":
                from .woocommerce import WooClient
                self._clients[store_id] = WooClient(row["shop"], row["client_id"], secret, http=self._http)
            elif row["kind"] == "shopify_oauth":
                from .shopify import OAuthShopifyClient
                app_id, app_secret = shopify_app()
                self._clients[store_id] = OAuthShopifyClient(
                    row["shop"], app_id, app_secret, json.loads(secret), http=self._http,
                    on_refresh=lambda t, sid=store_id: self._save_tokens(sid, t))
            else:
                self._clients[store_id] = ShopifyClient(row["shop"], row["client_id"], secret, http=self._http)
        return self._clients[store_id]

    _http = None  # tests inject an httpx client with a mock transport

    def connect_shopify(self, store_id: str, shop: str, client_id: str, client_secret: str) -> dict:
        """Check the credentials with Shopify, save them encrypted, and run the first full sync."""
        from .shopify import ShopifyClient
        client = ShopifyClient(shop, client_id, client_secret, http=self._http)
        client.token()  # fails fast with a seller-friendly message if anything is wrong
        self.meta.execute("INSERT OR REPLACE INTO connections (store_id, kind, shop, client_id, secret) VALUES "
                          "(?, 'shopify', ?, ?, ?)", (store_id, client.shop, client.client_id,
                                                      self._fernet().encrypt(client_secret.encode()).decode()))
        self._clients[store_id] = client
        return self.sync(store_id, force=True)

    def is_shopify(self, store_id: str) -> bool:
        row = self.meta.one("SELECT kind FROM connections WHERE store_id=?", (store_id,))
        return bool(row) and row["kind"] in ("shopify", "shopify_oauth")

    def connect_woocommerce(self, store_id: str | None, site: str, key: str, secret: str,
                            owner_id: str | None = None, owner_check=None) -> dict:
        """Check a WooCommerce key against the seller's site, save it encrypted and import orders. With no
        store_id a store is created, named after the website. Returns {store_id, name, new, sync}."""
        from .woocommerce import WooClient, WooError
        client = WooClient(site, key, secret, http=self._http)
        info = client.check()  # fails with a plain message before anything is saved
        new = not store_id
        if new:
            row = self.meta.one("SELECT c.store_id FROM connections c JOIN stores s USING(store_id) "
                                "WHERE c.shop=? AND s.owner_id IS ?", (client.shop, owner_id))
            store_id = row["store_id"] if row else None
            new = store_id is None
        if new:
            if owner_check:
                owner_check(owner_id)
            from .onboarding import extract_rules
            try:
                rules, _ = extract_rules(self.llm, DEFAULT_POLICY)
            except Exception:  # noqa: BLE001
                rules = StoreRules()
            store_id = self.create_store(info["name"], DEFAULT_POLICY, "", rules, "general", owner_id=owner_id)
        self.meta.execute("INSERT OR REPLACE INTO connections (store_id, kind, shop, client_id, secret) VALUES "
                          "(?, 'woocommerce', ?, ?, ?)", (store_id, client.shop, client.client_id,
                                                         self._fernet().encrypt(client.secret.encode()).decode()))
        self._clients[store_id] = client
        try:
            rep = self.sync(store_id, force=True)
        except WooError as err:
            rep = {"error": str(err)}
        self.persist()
        return {"store_id": store_id, "name": self.get(store_id)["name"], "new": new, "sync": rep}

    # ---- one click: "Connect with Shopify"
    def oauth_state(self, user_id: str, store_id: str | None = None) -> str:
        """Signed, 15-minute ticket that brings the seller back to their account after Shopify's approval page."""
        return self._fernet().encrypt(json.dumps({"u": user_id, "s": store_id,
                                                  "n": secrets.token_hex(8)}).encode()).decode()

    def read_state(self, state: str) -> dict:
        from cryptography.fernet import InvalidToken
        try:
            return json.loads(self._fernet().decrypt(state.encode(), ttl=900))
        except (InvalidToken, ValueError) as err:
            raise PermissionError("This connect link expired. Click Connect with Shopify again.") from err

    def _save_tokens(self, store_id: str, tokens: dict) -> None:
        self.meta.execute("UPDATE connections SET secret=? WHERE store_id=?",
                          (self._fernet().encrypt(json.dumps(tokens).encode()).decode(), store_id))
        self.persist()

    def finish_oauth(self, params: dict, owner_check=None) -> dict:
        """Callback from Shopify: verify, swap the code for tokens, create the store if needed, turn on the
        automations and import orders. Returns {user_id, store_id, name, sync}."""
        from . import automations
        from .shopify import OAuthShopifyClient, ShopifyError, exchange_code, shop_profile, verify_callback
        app_id, app_secret = shopify_app()
        if not app_id:
            raise ShopifyError("Shopify connect isn't configured on this server.")
        if not verify_callback(params, app_secret):
            raise PermissionError("That didn't come from Shopify. Click Connect with Shopify again.")
        st = self.read_state(str(params.get("state") or ""))
        shop = str(params["shop"])
        tokens = exchange_code(shop, app_id, app_secret, str(params["code"]), http=self._http)
        client = OAuthShopifyClient(shop, app_id, app_secret, tokens, http=self._http)
        sid = st.get("s")
        if sid and not self.can_access(sid, st["u"]):
            raise PermissionError("That store isn't yours.")
        if not sid:  # same shop connected before by this seller? reuse it instead of a duplicate
            row = self.meta.one("SELECT c.store_id FROM connections c JOIN stores s USING(store_id) "
                                "WHERE c.shop=? AND s.owner_id=?", (client.shop, st["u"]))
            sid = row["store_id"] if row else None
        new = not sid
        if new:
            if owner_check:
                owner_check(st["u"])
            prof = shop_profile(client)
            policy = prof["refund_policy"] if len(prof["refund_policy"]) >= 40 else DEFAULT_POLICY
            from .onboarding import extract_rules
            try:
                rules, _ = extract_rules(self.llm, policy)
            except Exception:  # noqa: BLE001
                rules = StoreRules()
            sid = self.create_store(prof["name"], policy, "", rules, "general", owner_id=st["u"])
        self.meta.execute("INSERT OR REPLACE INTO connections (store_id, kind, shop, client_id, secret) VALUES "
                          "(?, 'shopify_oauth', ?, ?, ?)", (sid, client.shop, app_id,
                                                           self._fernet().encrypt(json.dumps(tokens).encode()).decode()))
        client.on_refresh = lambda t, s=sid: self._save_tokens(s, t)
        self._clients[sid] = client
        if new:  # sellers shouldn't have to find switches: start with the useful automations on
            db = self.service(sid).db
            for key in automations.AUTOMATIONS:
                automations.set_state(db, key, True)
        try:
            rep = self.sync(sid, force=True)
        except ShopifyError as err:
            rep = {"error": str(err)}
        self.persist()
        return {"user_id": st["u"], "store_id": sid, "name": self.get(sid)["name"], "new": new, "sync": rep}

    def tag_order(self, store_id: str, order_id: str, tags: list[str]) -> list[str]:
        from .shopify import ShopifyError, tag_order
        from . import automations
        client = self._client(store_id) if self.is_shopify(store_id) else None
        db = self.service(store_id).db
        if client is None:
            automations.log(db, "failed", f"Couldn't tag {order_id}: the store isn't connected to Shopify")
            raise ShopifyError("Connect this store to Shopify first.", "auth")
        try:
            out = tag_order(client, order_id, tags)
        except ShopifyError as err:
            automations.log(db, "failed", f"Couldn't tag {order_id} in Shopify: {err}")
            raise
        # remember it: the COD queue shows "Tagged in Shopify" only after Shopify confirmed the write
        automations.queue_message(db, "tagged", order_id, "", "", ", ".join(tags), None)
        automations.log(db, "shopify", f"Tagged {order_id} in Shopify: {', '.join(tags)}")
        self.persist()
        return out

    def status(self, store_id: str) -> dict:
        """One answer to "is my store connected and is the data fresh?" with the next step to take."""
        meta = self.get(store_id) or {}
        conn = self.connection(store_id)
        n = self.service(store_id).db.one("SELECT COUNT(*) AS n FROM orders")["n"]
        base = {"orders": n, "shop": conn["shop"] if conn else None,
                "last_sync": conn.get("last_sync") if conn else None}
        if meta.get("is_demo"):
            return base | {"state": "sample", "label": "Sample data", "detail": "A demo store with made-up orders.",
                           "action": None}
        if not conn:
            if n:
                return base | {"state": "csv", "label": "Orders added by you", "detail": f"{n} orders added here or "
                               "from a file. Connect a website to bring orders in automatically.", "action": None}
            return base | {"state": "disconnected", "label": "Not connected",
                           "detail": "Connect your website (Shopify or WooCommerce) to bring in orders.", "action": "setup"}
        if conn.get("last_status") not in (None, "ok"):
            return base | {"state": "error", "label": "Sync problem", "detail": conn["last_status"],
                           "action": "setup"}
        if not conn.get("last_sync"):
            return base | {"state": "connecting", "label": "Connecting", "detail": "First import is starting.",
                           "action": None}
        age = (time.time() - _ts(conn["last_sync"])) / 60
        if n == 0:
            return base | {"state": "empty", "label": "Connected, no orders yet", "detail": f"Connected to "
                           f"{conn['shop']}. Your store has no orders yet; new ones appear within 30 seconds.",
                           "action": None}
        if age > 15:
            return base | {"state": "stale", "label": "Not synced recently", "detail": f"Last successful sync "
                           f"{int(age)} minutes ago. Open SellerPilot to resume, or press Sync now.", "action": "setup"}
        return base | {"state": "ok", "label": "Live", "detail": f"Connected to {conn['shop']}. {n} orders.",
                       "action": None}

    def disconnect(self, store_id: str) -> None:
        self.meta.execute("DELETE FROM connections WHERE store_id=?", (store_id,))
        self._clients.pop(store_id, None)
        self.persist()

    def sync(self, store_id: str, force: bool = False, min_interval: float = 25.0) -> dict | None:
        """Pull new and updated orders from the live source. Cheap to call often: rate-limited per store."""
        from .shopify import ShopifyError, sync_store
        client = self._client(store_id)
        if client is None:
            return None
        woo = not self.is_shopify(store_id)
        if woo:
            from .woocommerce import sync_store
        now = time.time()
        if not force and now - self._last_poll.get(store_id, 0) < min_interval:
            return {"skipped": True}
        self._last_poll[store_id] = now
        row = self.meta.one("SELECT last_sync FROM connections WHERE store_id=?", (store_id,))
        try:
            report = sync_store(self.service(store_id).db, client, None if force else row["last_sync"])
        except ShopifyError as err:
            self.meta.execute("UPDATE connections SET last_status=? WHERE store_id=?", (str(err), store_id))
            raise
        except Exception as err:  # network blips: keep the old data, report, try again next poll
            self.meta.execute("UPDATE connections SET last_status=? WHERE store_id=?",
                              (f"Couldn't reach {'your website' if woo else 'Shopify'} ({type(err).__name__}). "
                               "Retrying.", store_id))
            return {"error": type(err).__name__}
        self.meta.execute("UPDATE connections SET last_sync=?, last_status='ok', last_report=? WHERE store_id=?",
                          (report["synced_at"], json.dumps(report), store_id))
        report["automations"] = self.run_automations(store_id)
        if report["fetched"] or report["automations"]:
            self.persist()
        return report

    def carts(self, store_id: str) -> list[dict]:
        """Open abandoned checkouts from Shopify (empty if the store isn't connected)."""
        from .shopify import abandoned_checkouts
        client = self._client(store_id) if self.is_shopify(store_id) else None
        return abandoned_checkouts(client) if client else []

    def run_automations(self, store_id: str) -> list[str]:
        from . import automations
        on = automations.states(self.service(store_id).db)
        if not any(on.values()):
            return []
        try:
            carts = self.carts(store_id) if on["cart_recovery"] else None
        except Exception as err:  # noqa: BLE001 - carts are best-effort; orders still get handled
            carts = None
            automations.log(self.service(store_id).db, "failed", f"Couldn't read abandoned carts: {err}")
        return automations.run(self, store_id, carts)

    def reset_demo(self) -> None:
        self.service(DEMO_ID).db.seed()
        self.persist()
