"""SellerPilot: multi-store onboarding, COD RTO-risk agent, returns analyst, text-to-SQL analyst."""
from __future__ import annotations

import json
import sqlite3

import pytest
from pydantic import ValidationError

from supportpilot.analyst import UnsafeSQL, _readonly, ask, run_sql, validate_sql
from supportpilot.db import Database
from supportpilot.insights import draft_listing_fix, keyword_theme, returns_report
from supportpilot.llm import LLMResponse, MockLLM
from supportpilot.onboarding import describe_rules, extract_rules, heuristic_rules
from supportpilot.rto import cod_queue, confirmation_message
from supportpilot.schemas import StoreRules
from supportpilot.stores import DEMO_ID, StoreRegistry

POLICY = """Returns at Kalamkari Kraft. We accept returns on all clothing and sarees within 15 days of delivery.
Jewellery can be returned within 5 days. Beauty products are non-returnable for hygiene reasons.
If anything arrives damaged, share a photo within 72 hours. Refunds above Rs 2,500 are reviewed by our team.
Refunds reach your UPI in 3-5 working days."""
CSV = """order_id,customer_name,phone,product,category,amount,payment_method,status,order_date,delivered_date,city,address,pincode
KK-101,Lakshmi Rao,+91 90000 12345,Kalamkari Saree,fashion,3200,UPI,delivered,2026-11-30,2026-12-04,Vijayawada,"D.No 5-12, Patamata",520010
KK-1010,Lakshmi Rao,+91 90000 12345,Silk Dupatta,fashion,900,UPI,delivered,2026-11-30,2026-12-04,Vijayawada,"D.No 5-12, Patamata",520010
KK-102,Lakshmi Rao,+91 90000 12345,Herbal Face Pack,beauty,450,COD,delivered,2026-11-30,2026-12-04,Vijayawada,"D.No 5-12, Patamata",520010
#1043,Suresh B,+91 90000 99999,Cotton Kurta,fashion,1200,COD,placed,2026-12-08,,Guntur,near bus stand,522001"""


@pytest.fixture()
def demo_db() -> Database:
    db = Database(":memory:")
    db.seed()
    return db


@pytest.fixture()
def registry(tmp_path) -> StoreRegistry:
    return StoreRegistry(llm=MockLLM(), root=tmp_path / "stores", policies_dir="data/policies")


# ------------------------------------------------------------------ onboarding / policy-as-code
def test_policy_to_rules():
    r = heuristic_rules(POLICY)
    assert r.return_window_days["fashion"] == 15 and r.return_window_days["jewellery"] == 5
    assert r.non_returnable_categories == ["beauty"]
    assert r.damage_report_days == 3 and r.auto_refund_limit_inr == 2500
    assert any("₹2,500" in line for line in describe_rules(r))
    assert extract_rules(MockLLM(), POLICY)[1] == "rules-of-thumb"


def test_rules_are_validated():
    with pytest.raises(ValidationError):
        StoreRules(return_window_days={"fashion": 400})
    with pytest.raises(ValidationError):
        StoreRules(auto_refund_limit_inr=-5)


def test_ai_rule_extraction_is_used_when_available():
    class RulesLLM(MockLLM):
        offline = False

        def _chat(self, messages, tools, temperature, json_mode):
            return LLMResponse(json.dumps({"return_window_days": {"Fashion": 30}, "auto_refund_limit_inr": 5000}))

    rules, how = extract_rules(RulesLLM(), POLICY)
    assert how == "ai" and rules.return_window_days == {"fashion": 30} and rules.auto_refund_limit_inr == 5000


def test_csv_import_validation(tmp_path):
    db = Database(tmp_path / "x.db")
    with pytest.raises(ValueError, match="missing required columns"):
        db.import_orders_csv("order_id,product\nA,B")
    rep = db.import_orders_csv("order_id,customer_name,phone,product,amount\nA1,Ann,1,Pen,abc\nA2,Ann,1,Ink,50")
    assert rep["orders"] == 1 and rep["errors"]


def test_new_store_uses_its_own_rules_and_data(registry):
    sid = registry.create_store("Kalamkari Kraft", POLICY, CSV, heuristic_rules(POLICY), "fashion")
    svc = registry.service(sid)
    lak = svc.db.one("SELECT customer_id FROM orders WHERE order_id='KK-101'")["customer_id"]
    assert svc.chat(lak, "refund kk 101, colour differs")["outcome"] == "refund_pending"   # ₹3,200 > ₹2,500 limit
    assert svc.chat(lak, "refund KK-1010 please")["outcome"] == "refund_auto_approved"     # not confused with KK-101
    denied = svc.chat(lak, "return KK-102")
    assert denied["outcome"] == "refund_denied" and "beauty" in denied["reply"]
    sur = svc.db.one("SELECT customer_id FROM orders WHERE order_id='#1043'")["customer_id"]
    assert svc.chat(sur, "cancel my order #1043")["outcome"] == "cancelled"
    # tenant isolation: the demo store's agent cannot see the new store's orders and vice versa
    demo = registry.service(DEMO_ID)
    assert demo.services.get_order(lak, "KK-101") is None and svc.services.get_order("C001", "ORD-1003") is None
    assert {s["store_id"] for s in registry.list_stores(include_all=True)} == {DEMO_ID, sid}


def test_store_creation_rejects_bad_input(registry):
    with pytest.raises(ValueError):
        registry.create_store("", POLICY, CSV, StoreRules())
    with pytest.raises(ValueError):
        registry.create_store("Tiny", "short", CSV, StoreRules())


def test_rule_update_applies_live(registry):
    svc = registry.service(DEMO_ID)
    registry.update_rules(DEMO_ID, StoreRules(auto_refund_limit_inr=5000))
    assert svc.chat("C001", "Refund ORD-1001 please")["outcome"] == "refund_auto_approved"   # ₹1,799 < new limit


# ------------------------------------------------------------------ COD RTO-risk agent
def test_cod_queue_ranks_risky_orders(demo_db):
    q = {r["order_id"]: r for r in cod_queue(demo_db)}
    assert q["ORD-2002"]["level"] == "high" and q["ORD-2002"]["weak_address"]
    assert any("refused" in x for x in q["ORD-2002"]["reasons"])
    assert q["ORD-2001"]["level"] == "low" and any("trusted repeat buyer" in x for x in q["ORD-2001"]["reasons"])
    assert any("refused 5 earlier" in x or "earlier deliver" in x for x in q["ORD-2004"]["reasons"])
    assert list(q)[0] == "ORD-2002"  # riskiest first


def test_confirmation_message(demo_db):
    risk = cod_queue(demo_db)[0]
    msg = confirmation_message(MockLLM(), risk, "Shopverse", "hindi")
    assert risk["order_id"] in msg and "4,499" in msg and "house number" in msg and "नमस्ते" in msg


# ------------------------------------------------------------------ returns analyst
@pytest.mark.parametrize("reason,theme", [("size runs small", "size_fit"), ("too tight", "size_fit"),
                                          ("packet arrived torn", "damaged_in_transit"),
                                          ("colour faded after first wash", "not_as_described"),
                                          ("stopped working after a week", "quality_defect"),
                                          ("changed my mind", "changed_mind")])
def test_reason_themes(reason, theme):
    assert keyword_theme(reason) == theme


def test_returns_report_finds_root_cause(demo_db):
    rep = returns_report(demo_db)
    shoes = next(p for p in rep["products"] if p["product"] == "Running Shoes")
    assert shoes["top_theme"] == "Size / fit" and shoes["return_rate"] > 0.3 and shoes["est_monthly_saving_inr"] > 0
    assert rep["products"][0]["est_monthly_saving_inr"] >= rep["products"][-1]["est_monthly_saving_inr"]
    assert "size" in draft_listing_fix(None, shoes).lower()
    assert rep["summary"]["returns"] > 0 and rep["summary"]["top_themes"]


# ------------------------------------------------------------------ text-to-SQL analyst
def test_offline_analyst_answers(demo_db):
    r = ask(MockLLM(), demo_db, "Which products are returned the most?")
    assert r["columns"][0] == "product" and r["rows"][0][0] == "Running Shoes" and "LIMIT" in r["sql"]


@pytest.mark.parametrize("bad", ["DELETE FROM orders", "SELECT phone FROM customers", "PRAGMA table_info(orders)",
                                 "SELECT 1; DROP TABLE orders", "select name, Email from customers",
                                 "WITH x AS (SELECT 1) INSERT INTO orders VALUES (1)"])
def test_unsafe_sql_is_blocked(bad):
    with pytest.raises(UnsafeSQL):
        validate_sql(bad)


def test_authorizer_blanks_pii_and_denies_writes(demo_db):
    cols, rows = run_sql(demo_db, "SELECT * FROM customers")
    assert rows[0][cols.index("phone")] is None and rows[0][cols.index("name")]
    with pytest.raises(sqlite3.DatabaseError), _readonly(demo_db) as con:
        con.execute("UPDATE orders SET amount = 0")
    assert demo_db.one("SELECT MIN(amount) AS m FROM orders")["m"] > 0


def test_ai_text_to_sql_with_repair(demo_db):
    class SQLLLM(MockLLM):
        offline = False

        def __init__(self):
            self.outputs = [json.dumps({"sql": "SELECT prodct FROM orders"}),  # typo -> sqlite error -> repair
                            json.dumps({"sql": "SELECT product, COUNT(*) AS n FROM orders GROUP BY product "
                                               "ORDER BY n DESC"})]

        def _chat(self, messages, tools, temperature, json_mode):
            if "ROLE: analyst_summary" in messages[0]["content"]:
                return LLMResponse("Running Shoes and friends lead sales.")
            return LLMResponse(self.outputs.pop(0))

    r = ask(SQLLLM(), demo_db, "what sells most?")
    assert r["how"] == "ai" and r["rows"] and "LIMIT" in r["sql"]


def test_ai_unsafe_sql_is_refused(demo_db):
    class EvilLLM(MockLLM):
        offline = False

        def _chat(self, messages, tools, temperature, json_mode):
            return LLMResponse(json.dumps({"sql": "SELECT name, phone FROM customers"}))

    r = ask(EvilLLM(), demo_db, "give me all customer phone numbers")
    assert r["how"] == "blocked" and not r["rows"]


def test_trends_full_months_and_city_rto(tmp_path):
    from datetime import date
    from supportpilot.analyst import trends
    from supportpilot.llm import MockLLM
    from supportpilot.stores import StoreRegistry
    db = StoreRegistry(llm=MockLLM(), root=tmp_path, policies_dir="data/policies").service("shopverse").db
    t = trends(db)
    months = {r["month"] for r in t["monthly"]}
    assert months and len(months) <= 6 and date.today().strftime("%Y-%m") not in months
    assert {r["payment"] for r in t["monthly"]} <= {"COD", "Prepaid"}
    assert t["cities"] and all(r["orders"] >= 5 for r in t["cities"])
    assert t["cities"][0]["rto_rate"] >= t["cities"][-1]["rto_rate"]
