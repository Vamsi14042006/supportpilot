"""Seller accounts, plans and limits, store privacy, and permanent storage."""
import os
from pathlib import Path

import pytest

from supportpilot.accounts import Accounts, LimitError, hash_password, verify_password
from supportpilot.llm import MockLLM
from supportpilot.persistence import Snapshotter
from supportpilot.schemas import StoreRules
from supportpilot.stores import DEMO_ID, StoreRegistry

POLICY = "Returns accepted within 10 days of delivery. Refunds go back to the original payment method in 5 days."
CSV = ("order_id,customer_name,phone,product,amount,payment_method,status,order_date,city\n"
       "A-1,Asha Rao,9876500001,Cotton Saree,1800,COD,placed,2026-11-20,Hyderabad\n"
       "A-2,Vikram,9876500002,Silk Dupatta,900,UPI,delivered,2026-11-02,Pune\n")


def reg(tmp_path, snapshots=None, name="stores"):
    return StoreRegistry(llm=MockLLM(), root=tmp_path / name, policies_dir="data/policies", snapshots=snapshots)


def test_password_hashing():
    h = hash_password("correct horse battery")
    assert h.startswith("scrypt$") and "correct" not in h
    assert verify_password("correct horse battery", h)
    assert not verify_password("wrong", h) and not verify_password("x", "garbage")
    assert hash_password("same-password") != hash_password("same-password")  # salted


def test_signup_login_rules(tmp_path):
    acc = Accounts(reg(tmp_path).meta)
    u = acc.signup("Asha@Kalamkari.in ", "Asha", "handloom-2026")
    assert u["email"] == "asha@kalamkari.in" and u["effective_plan"] == "free"
    assert acc.login("asha@kalamkari.in", "handloom-2026")["user_id"] == u["user_id"]
    assert acc.login("asha@kalamkari.in", "wrong-password") is None
    assert acc.login("nobody@x.in", "handloom-2026") is None
    for email, pw in [("bad-email", "longenough1"), ("b@x.in", "short"), ("c@x.in", "password"),
                      ("asha@kalamkari.in", "another-pass-1")]:
        with pytest.raises(ValueError):
            acc.signup(email, "X", pw)


def test_trial_and_limits(tmp_path):
    acc = Accounts(reg(tmp_path).meta)
    u = acc.signup("ravi@shop.in", "Ravi", "longpassword1")
    acc.check_new_store(u, owned_stores=0, order_rows=500)
    with pytest.raises(LimitError):
        acc.check_new_store(u, owned_stores=1, order_rows=10)          # free = 1 store
    with pytest.raises(LimitError):
        acc.check_new_store(u, owned_stores=0, order_rows=5_000)       # free = 1,000 orders
    u = acc.start_trial(u["user_id"])
    assert u["effective_plan"] == "growth"
    acc.check_new_store(u, owned_stores=2, order_rows=5_000)
    with pytest.raises(LimitError):
        acc.start_trial(u["user_id"])                                  # one trial per account
    acc.db.execute("UPDATE users SET trial_ends='2000-01-01T00:00:00+00:00' WHERE user_id=?", (u["user_id"],))
    assert acc.get(u["user_id"])["effective_plan"] == "free"           # trial expired
    assert acc.set_plan(u["user_id"], "pro")["effective_plan"] == "pro"


def test_stores_are_private_to_their_owner(tmp_path):
    r = reg(tmp_path)
    acc = Accounts(r.meta)
    a, b = acc.signup("a@x.in", "A", "longpassword1"), acc.signup("b@x.in", "B", "longpassword2")
    sid = r.create_store("Asha Sarees", POLICY, CSV, StoreRules(), owner_id=a["user_id"])
    assert {s["store_id"] for s in r.list_stores(a["user_id"])} == {DEMO_ID, sid}
    assert {s["store_id"] for s in r.list_stores(b["user_id"])} == {DEMO_ID}
    assert {s["store_id"] for s in r.list_stores(None)} == {DEMO_ID}
    assert r.can_access(sid, a["user_id"]) and not r.can_access(sid, b["user_id"]) and not r.can_access(sid, None)
    assert r.can_access(DEMO_ID, None)
    assert len(r.list_stores(include_all=True)) == 2


def test_backend_enforces_accounts_and_plan(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))
    from backend import LocalBackend
    be = LocalBackend.__new__(LocalBackend)
    be.reg = reg(tmp_path)
    be.llm, be.accounts = be.reg.llm, Accounts(be.reg.meta)
    rules = StoreRules().model_dump()
    with pytest.raises(PermissionError):
        be.create_store("No Login", "fashion", POLICY, CSV, rules)
    u = be.signup("seller@x.in", "Seller", "longpassword1")
    sid = be.create_store("Seller One", "fashion", POLICY, CSV, rules, user_id=u["user_id"])
    with pytest.raises(LimitError):
        be.create_store("Seller Two", "fashion", POLICY, CSV, rules, user_id=u["user_id"])
    assert be.usage(u["user_id"]) == {"stores": 1, "ai_messages": 0}
    cust = be.customers(sid)[0]["customer_id"]
    final = [e for e in be.stream(sid, cust, "where is my order A-1?", None) if e["type"] == "final"][0]
    assert final["reply"] and be.usage(u["user_id"])["ai_messages"] == 1
    monkeypatch.setitem(__import__("supportpilot.accounts").accounts.PLANS["free"], "ai_messages", 1)
    blocked = [e for e in be.stream(sid, cust, "and A-2?", None) if e["type"] == "final"][0]
    assert blocked.get("limit_reached")
    assert any(o.get("phone") for o in be.cod_queue(sid)["orders"])  # owner can WhatsApp their own buyers


def _roundtrip(tmp_path, url):
    snap = Snapshotter(url, tmp_path / "a")
    r = reg(tmp_path, snapshots=snap, name="a")
    acc = Accounts(r.meta)
    u = acc.signup("keep@x.in", "Keep", "longpassword1")
    sid = r.create_store("Kept Store", POLICY, CSV, StoreRules(auto_refund_limit_inr=2500), owner_id=u["user_id"])
    r.service(sid).chat(r.service(sid).db.query("SELECT customer_id FROM customers")[0]["customer_id"], "hi")
    r.persist()
    # a brand-new, empty disk (what a free host gives you after a restart)
    r2 = reg(tmp_path, snapshots=Snapshotter(url, tmp_path / "b"), name="b")
    assert Accounts(r2.meta).login("keep@x.in", "longpassword1")
    assert r2.get(sid)["rules"].auto_refund_limit_inr == 2500 and r2.get(sid)["owner_id"] == u["user_id"]
    assert r2.service(sid).db.one("SELECT COUNT(*) AS n FROM orders")["n"] == 2
    assert r2.service(sid).db.one("SELECT COUNT(*) AS n FROM runs")["n"] >= 1
    assert snap.save() == 0  # nothing changed, nothing re-uploaded


def test_permanent_storage_sqlite(tmp_path):
    _roundtrip(tmp_path, f"sqlite:///{tmp_path / 'remote.db'}")


@pytest.mark.skipif(not os.getenv("PG_TEST_URL"), reason="set PG_TEST_URL to test against a real Postgres")
def test_permanent_storage_postgres(tmp_path):
    import psycopg
    with psycopg.connect(os.environ["PG_TEST_URL"], autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS sellerpilot_files")
    _roundtrip(tmp_path, os.environ["PG_TEST_URL"])


def test_storage_rejects_path_escape(tmp_path):
    import sqlite3
    url = f"sqlite:///{tmp_path / 'remote.db'}"
    Snapshotter(url, tmp_path / "x")
    con = sqlite3.connect(tmp_path / "remote.db")
    con.execute("INSERT INTO sellerpilot_files (path, data, sha) VALUES ('../evil.txt', x'00', 's')")
    con.commit()
    with pytest.raises(ValueError):
        Snapshotter(url, tmp_path / "x").restore()
    assert not (tmp_path / "evil.txt").exists()
    with pytest.raises(ValueError):
        Snapshotter("mysql://nope", tmp_path / "y")


def test_whatsapp_link():
    from supportpilot.rto import whatsapp_link
    assert whatsapp_link("98765 43210", "Hi Ravi, reply YES") == "https://wa.me/919876543210?text=Hi%20Ravi%2C%20reply%20YES"
    assert whatsapp_link("+91-98765-43210", "x").startswith("https://wa.me/919876543210")
    assert whatsapp_link("09876543210", "x").startswith("https://wa.me/919876543210")
    assert whatsapp_link("12345", "x") is None and whatsapp_link(None, "x") is None


def test_bad_storage_link_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "PASTE_NEON_LINK_HERE")
    assert Snapshotter.from_env(tmp_path) is None
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:x@127.0.0.1:1/none")
    r = reg(tmp_path)                       # unreachable database: app still starts, just without saving
    assert r.snapshots is None and r.get(DEMO_ID)


def test_login_locks_after_five_wrong_passwords():
    from supportpilot.accounts import Accounts, LockedError
    from supportpilot.db import Database
    acc = Accounts(Database(":memory:"))
    acc.signup("lock@example.test", "Lock", "rightpass123")
    for _ in range(5):
        assert acc.login("lock@example.test", "wrong-pass") is None
    with pytest.raises(LockedError):
        acc.login("lock@example.test", "rightpass123")  # even the right password waits out the lock
