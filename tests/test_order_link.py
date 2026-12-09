"""Getting orders in without typing: many chats at once, and the seller's public order link."""
import sys

import pytest

from supportpilot import tracker
from supportpilot.db import Database
from supportpilot.llm import MockLLM

sys.path.insert(0, "ui")

TWO = """[9/12, 10:12] Meera Joshi: Hi! I want 2 cotton kurta sets, size M
[9/12, 10:13] You: Sure, 799 each
[9/12, 10:14] Meera Joshi: Address: 14 Shanti Nagar, Jaipur 302006
9/12/26, 11:00 am - Ravi Kumar: need 1 bedsheet for 1299 rupees COD
please send fast
9/12/26, 11:05 am - Ravi Kumar: deliver to: Flat 22, MG Road, Pune 411001"""


def test_split_chats_groups_by_customer_and_keeps_seller_replies():
    chats = tracker.split_chats(TWO)
    assert [c["customer"] for c in chats] == ["Meera Joshi", "Ravi Kumar"]
    assert "799 each" in chats[0]["text"] and "please send fast" in chats[1]["text"]
    plain = tracker.split_chats("Asha: I want a saree\n\nRavi: need kurta\n---\nSita: 2 dupattas")
    assert [c["customer"] for c in plain] == ["Asha", "Ravi", "Sita"]


def test_catalog_lines_need_a_price():
    items = tracker.parse_catalog("Cotton kurta set - 799\n• Silk saree ₹2,499\nDupatta: 349/-\nno price\n"
                                  "Cotton kurta set - 999")
    assert items == [{"name": "Cotton kurta set", "price": 799}, {"name": "Silk saree", "price": 2499},
                     {"name": "Dupatta", "price": 349}]


@pytest.fixture
def db():
    d = Database(":memory:")
    tracker.ensure(d)
    return d


GOOD = {"product": "Silk saree", "quantity": 2, "customer_name": "Lakshmi K", "phone": "9182675658",
        "address": "Flat 4, Near Benz Circle", "city": "Vijayawada", "pincode": "520010", "payment": "cod"}


def test_link_order_uses_the_sellers_price_not_the_form(db):
    cat = tracker.parse_catalog("Silk saree - 2499")
    o = tracker.place_link_order(db, GOOD | {"unit_price": 1, "amount": 1}, cat)
    assert o["amount"] == 4998 and o["channel"] == "link" and o["order_id"].startswith("OL-")
    assert o["status"] == "placed" and o["payment"] == "cod"


@pytest.mark.parametrize("bad, msg", [({"product": "Gold ring"}, "Pick an item"), ({"phone": "12345"}, "10-digit"),
                                      ({"pincode": "12"}, "PIN"), ({"address": "Vij"}, "address"),
                                      ({"customer_name": " "}, "name")])
def test_link_order_rejects_incomplete_forms(db, bad, msg):
    with pytest.raises(ValueError, match=msg):
        tracker.place_link_order(db, GOOD | bad, tracker.parse_catalog("Silk saree - 2499"))


def test_order_link_end_to_end(tmp_path):
    from backend import LocalBackend
    from supportpilot.accounts import Accounts
    from supportpilot.schemas import StoreRules
    from supportpilot.stores import StoreRegistry
    b = LocalBackend.__new__(LocalBackend)
    b.reg = StoreRegistry(llm=MockLLM(), root=tmp_path / "s", policies_dir="data/policies")
    b.llm, b.accounts = b.reg.llm, Accounts(b.reg.meta)
    uid = b.accounts.signup("s@example.test", "Seller", "testpass123")["user_id"]
    sid = b.reg.create_store("Play Wood", "x" * 50, "", StoreRules(), owner_id=uid)
    assert b.order_link(sid) is None
    b.set_store_setting(sid, "catalog", "Wooden toy car - 450")
    link = b.order_link(sid, create=True)
    ref = link.split("order=")[1]
    form = b.public_order_form(ref)
    assert form["store_name"] == "Play Wood" and form["catalog"] == [{"name": "Wooden toy car", "price": 450}]
    r = b.public_place_order(ref, GOOD | {"product": "Wooden toy car", "quantity": 1})
    assert r["amount"] == 450 and "?t=" in r["track"]
    assert b.tracker_order(sid, r["order_id"])["stage"] == "To confirm"
    assert b.public_order_form(f"{sid}~wrongcode") is None  # guessing the store id isn't enough
    assert b.public_order_form("shopverse~anything") is None  # never on the shared demo store
    b.disable_order_link(sid)
    assert b.public_order_form(ref) is None
    with pytest.raises(PermissionError):
        b.public_place_order(ref, GOOD | {"product": "Wooden toy car"})
    many = b.extract_many(sid, tracker.split_chats(TWO))
    assert [m["draft"]["customer_name"] for m in many] == ["Meera Joshi", "Ravi Kumar"]
    assert many[1]["draft"]["quantity"] == 1 and many[1]["draft"]["unit_price"] == 1299


def test_rules_reader_takes_the_sellers_quoted_price():
    d = tracker.heuristic_draft("[9/12, 10:12] Meera: I want 2 cotton kurta sets\n[9/12, 10:13] You: Sure, 799 each")
    assert d.quantity == 2 and d.unit_price == 799
