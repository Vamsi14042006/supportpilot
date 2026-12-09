"""Remembered sign-ins and deleting a mistaken order."""
import time

from supportpilot import tracker
from supportpilot.accounts import Accounts
from supportpilot.db import Database


def test_session_token_signs_in_until_logout_or_expiry():
    acc = Accounts(Database(":memory:"))
    u = acc.signup("asha@example.test", "Asha", "a-long-password")
    tok = acc.new_session(u["user_id"])
    assert acc.session_user(tok)["user_id"] == u["user_id"]
    raw = acc.db.query("SELECT token_hash FROM sessions")
    assert tok not in str(raw)  # only the hash is stored
    assert acc.session_user("x" * 43) is None and acc.session_user("") is None
    acc.end_session(tok)
    assert acc.session_user(tok) is None
    old = acc.new_session(u["user_id"])
    acc.db.execute("UPDATE sessions SET expires_at=?", (time.time() - 1,))
    assert acc.session_user(old) is None


def test_delete_order_removes_it_and_an_orphan_customer():
    db = Database(":memory:")
    tracker.ensure(db)
    keep = tracker.add_order(db, {"customer_name": "Ravi", "phone": "9182675658", "product": "Saree",
                                  "unit_price": 999})
    test = tracker.add_order(db, {"customer_name": "Test Buyer", "product": "Test Kurta", "unit_price": 499})
    assert tracker.delete_order(db, test["order_id"])
    assert tracker.get(db, test["order_id"]) is None and tracker.get(db, keep["order_id"])
    assert not db.one("SELECT 1 AS x FROM customers WHERE name='Test Buyer'")
    assert db.one("SELECT 1 AS x FROM customers WHERE name='Ravi'")
    assert not db.query("SELECT * FROM order_events WHERE order_id=?", (test["order_id"],))
    assert tracker.delete_order(db, "NOPE") is False
