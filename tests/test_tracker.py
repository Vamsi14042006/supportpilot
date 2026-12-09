"""Order tracker: AI chat-to-order extraction, stages, payments and the customer's tracking page."""
import pytest

from supportpilot import tracker
from supportpilot.db import Database
from supportpilot.llm import MockLLM

MEERA = """[9/12, 10:12] Meera Joshi: Hi! I want 2 cotton kurta sets, size M, blue colour
[9/12, 10:13] Meera Joshi: Address: 14 Shanti Nagar, near Ganesh temple, Jaipur 302006
[9/12, 10:13] Meera Joshi: I'll pay by UPI. Phone 98290 11223"""


class LiarLLM(MockLLM):
    """An AI that invents a price the chat never mentioned."""
    offline = False

    def structured(self, schema, system, user, label=""):
        return schema(customer_name="Meera Joshi", phone="9829011223", product="Cotton Kurta Set", quantity=2,
                      unit_price=5000, pincode="302006", address="14 Shanti Nagar, Jaipur", payment="upi_pending")


@pytest.fixture
def db():
    d = Database(":memory:")
    tracker.ensure(d)
    return d


def test_reads_a_whatsapp_chat_without_ai():
    d, how, warn = tracker.extract_order(MockLLM(), MEERA)
    assert how == "rules" and d.is_order
    assert d.customer_name == "Meera Joshi" and d.phone == "9829011223" and d.pincode == "302006"
    assert d.quantity == 2 and "kurta" in d.product.lower() and d.payment == "upi_pending"
    assert any("Price" in w for w in warn)  # the chat has no price: the seller is asked, never guessed


def test_price_from_the_sellers_own_list_and_cod_detected():
    d, _, warn = tracker.extract_order(MockLLM(), "Name: Ravi\nI want 1 Silk Saree. Cash on delivery. "
                                                  "Address: 12 MG Road, Patna 800020. 91826 75658",
                                       catalog={"Silk Saree": 4499})
    assert d.unit_price == 4499 and d.payment == "cod" and d.phone == "9182675658"
    assert not any("Price" in w for w in warn)


def test_an_invented_price_is_thrown_away():
    d, how, warn = tracker.extract_order(LiarLLM(), MEERA)
    assert how == "ai" and d.unit_price == 0 and any("Price" in w for w in warn)


def test_a_question_is_not_an_order():
    d, _, warn = tracker.extract_order(MockLLM(), "Pooja: How many days to deliver to Chennai?")
    assert not d.is_order and any("question" in w for w in warn)


def test_add_track_and_pay(db):
    o = tracker.add_order(db, {"customer_name": "Meera Joshi", "phone": "98290 11223", "product": "Cotton Kurta Set",
                               "quantity": 2, "unit_price": 1299, "pincode": "302006", "channel": "whatsapp",
                               "payment": "upi_pending", "address": "14 Shanti Nagar, Jaipur"})
    assert o["order_id"].startswith("WA-") and o["amount"] == 2598 and o["stage"] == "To confirm"
    s = tracker.summary(db)
    assert s["upi_pending"] == 2598 and s["counts"]["To confirm"] == 1 and s["channels"]["whatsapp"] == 1
    assert [p["order_id"] for p in tracker.payments_due(db)] == [o["order_id"]]
    tracker.set_payment(db, o["order_id"], "paid")
    tracker.set_stage(db, o["order_id"], "confirmed")
    tracker.set_stage(db, o["order_id"], "confirmed")  # a double click logs nothing new
    o = tracker.set_stage(db, o["order_id"], "shipped", courier="Delhivery", tracking_id="AWB123")
    assert o["stage"] == "Shipped" and tracker.payments_due(db) == []
    assert [e["kind"] for e in o["events"]] == ["created", "payment", "stage", "stage"]


def test_cod_is_collected_on_delivery_and_refused_on_return(db):
    a = tracker.add_order(db, {"customer_name": "Ravi", "product": "Saree", "unit_price": 4499, "payment": "cod"})
    b = tracker.add_order(db, {"customer_name": "Rohit", "product": "Bedsheet", "unit_price": 2199, "payment": "cod"})
    assert tracker.summary(db)["cod_to_collect"] == 6698
    assert tracker.set_stage(db, a["order_id"], "delivered")["payment"] == "collected"
    assert tracker.set_stage(db, b["order_id"], "rto")["payment"] == "refused"
    assert tracker.summary(db)["cod_to_collect"] == 0


def test_tracking_link_shows_only_that_order_and_no_personal_details(db):
    o = tracker.add_order(db, {"customer_name": "Meera Joshi", "phone": "9829011223", "product": "Kurta",
                               "unit_price": 999, "address": "14 Shanti Nagar", "pincode": "302006"})
    tracker.add_order(db, {"customer_name": "Someone Else", "product": "Saree", "unit_price": 10})
    tracker.set_stage(db, o["order_id"], "packed")
    v = tracker.public_view(db, tracker.token_for(db, o["order_id"]))
    assert v["first_name"] == "Meera" and v["stage"] == "Packed"
    assert [s["done"] for s in v["steps"]] == [True, True, True, False, False]
    text = str(v)
    assert "9829011223" not in text and "Shanti" not in text and "Someone" not in text
    assert tracker.public_view(db, "guess") is None and tracker.public_view(db, "x" * 16) is None


def test_saving_needs_a_name_product_and_price(db):
    with pytest.raises(ValueError):
        tracker.add_order(db, {"customer_name": "", "product": "Kurta", "unit_price": 10})
    with pytest.raises(ValueError):
        tracker.add_order(db, {"customer_name": "Meera", "product": "Kurta", "unit_price": 0})


def test_reminder_uses_the_sellers_upi_id(db):
    o = tracker.add_order(db, {"customer_name": "Meera Joshi", "product": "Kurta", "unit_price": 1299})
    msg = tracker.reminder_text(o, "Asha Handlooms", "asha@okaxis")
    assert "upi://pay?pa=asha@okaxis" in msg and "am=1299" in msg and o["order_id"] in msg
    assert "[add your UPI ID" in tracker.reminder_text(o, "Asha Handlooms", "")


def test_price_comes_from_an_earlier_order_of_the_same_item():
    d, _, warn = tracker.extract_order(MockLLM(), MEERA, catalog={"Cotton Kurta Set, M, blue": 1299})
    assert d.unit_price == 1299 and not any("Price" in w for w in warn)


def test_rules_reader_ignores_street_numbers_and_strips_price_words():
    from supportpilot.tracker import heuristic_draft
    d = heuristic_draft("Test Buyer: Hi, I want 1 Test Kurta for 499 rupees, cash on delivery.\n"
                        "Test Buyer: Address: 12 Test Street, Benz Circle, Vijayawada 520010")
    assert d.quantity == 1 and d.product == "Test Kurta" and d.unit_price == 499 and d.payment == "cod"
    d = heuristic_draft("Ravi: need 3 bedsheets at ₹1,299 each, COD\nRavi: deliver to: Flat 22, MG Road, Pune 411001")
    assert d.quantity == 3 and d.product == "bedsheets" and d.unit_price == 1299


def test_failed_ai_call_is_reported_not_called_off():
    from supportpilot.tracker import extract_order

    class Broken:
        offline = False

        def structured(self, *a, **k):
            raise RuntimeError("401 invalid key")
    d, how, _ = extract_order(Broken(), "Asha: I want 2 cotton kurtas for 999 rupees")
    assert how == "ai_failed" and d.quantity == 2
