"""Multi-tenant store registry.

Every seller gets an isolated tenant: its own SQLite database, its own vector collection,
its own checkpoints and its own approved StoreRules. Agents for one store physically
cannot query another store's data (database-per-tenant isolation).

    registry = StoreRegistry()
    sid = registry.create_store("Kalamkari Kraft", policy_text, orders_csv, rules)
    registry.service(sid).chat("C1A2B3C", "where is my order ORD-77?")
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from dataclasses import replace
from pathlib import Path

from .config import Settings, settings as default_settings
from .db import Database
from .llm import BaseLLM, get_llm
from .schemas import StoreRules
from .support import SupportService

DEMO_ID = "shopverse"


class StoreRegistry:
    def __init__(self, cfg: Settings | None = None, llm: BaseLLM | None = None, root: str | Path | None = None,
                 policies_dir: str | Path | None = None):
        self.cfg = cfg or default_settings
        self.root = Path(root or Path(self.cfg.data_dir) / "stores")
        self.root.mkdir(parents=True, exist_ok=True)
        self.llm = llm or get_llm(self.cfg)
        self.demo_policies = Path(policies_dir or self.cfg.policies_dir)
        self.meta = Database(self.root / "registry.db")
        self.meta.execute("CREATE TABLE IF NOT EXISTS stores (store_id TEXT PRIMARY KEY, name TEXT, category TEXT, "
                          "rules TEXT, is_demo INTEGER DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
        self._services: dict[str, SupportService] = {}
        self._lock = threading.Lock()
        if not self.get(DEMO_ID):
            self.meta.execute("INSERT INTO stores (store_id, name, category, rules, is_demo) VALUES (?,?,?,?,1)",
                              (DEMO_ID, "Shopverse (demo)", "multi-category", StoreRules().model_dump_json()))

    # ---------------------------------------------------------------- metadata
    def list_stores(self) -> list[dict]:
        return self.meta.query("SELECT store_id, name, category, is_demo, created_at FROM stores "
                               "ORDER BY is_demo DESC, created_at")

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
                     category: str = "general") -> str:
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
            report = Database(d / "supportpilot.db").import_orders_csv(orders_csv)
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            raise
        self.meta.execute("INSERT INTO stores (store_id, name, category, rules) VALUES (?,?,?,?)",
                          (store_id, name, category, rules.model_dump_json()))
        (d / "import_report.json").write_text(json.dumps(report))
        return store_id

    def update_rules(self, store_id: str, rules: StoreRules) -> None:
        self.meta.execute("UPDATE stores SET rules=? WHERE store_id=?", (rules.model_dump_json(), store_id))
        with self._lock:
            svc = self._services.get(store_id)
        if svc:
            svc.services.rules = rules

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
            svc = SupportService.create(cfg, llm=self.llm, memory_vectors=True, rules=meta["rules"])
            svc.store_id, svc.store_name = store_id, meta["name"]
            self._services[store_id] = svc
            return svc

    def reset_demo(self) -> None:
        self.service(DEMO_ID).db.seed()
