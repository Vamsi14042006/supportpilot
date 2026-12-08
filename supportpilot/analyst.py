"""'Ask your data' business analyst: natural-language questions -> SQL -> answer.

Text-to-SQL is powerful and dangerous, so it is fenced in on several layers:
  1. The LLM only sees a schema WITHOUT personal columns (phone, email, address).
  2. The SQL is validated: one statement, SELECT/WITH only, no write/DDL/PRAGMA/ATTACH keywords,
     no personal columns, LIMIT enforced.
  3. It runs on a read-only connection with a SQLite *authorizer* that denies anything other than
     reads and blanks personal columns, so even a validator bypass cannot write or leak PII.
  4. Errors are fed back to the LLM for one repair attempt; the user always sees the SQL used.
Offline, common questions map to vetted queries so the feature still works without a key.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager

from pydantic import BaseModel, Field

from .db import Database
from .llm import BaseLLM

PII_COLUMNS = {"phone", "email", "address"}
FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|attach|detach|pragma|create|replace|vacuum|reindex|"
                       r"trigger|begin|commit|rollback|savepoint|load_extension)\b", re.I)
SCHEMA_DOC = """Tables (SQLite):
orders(order_id, customer_id, product, category, amount INTEGER rupees, payment_method ['UPI','Card','COD',
  'Net banking'], status ['placed','packed','shipped','in_transit','delivered','rto','cancelled'], order_date
  'YYYY-MM-DD', expected_date, delivered_date, courier, pincode)
  -- status 'rto' = COD/delivery refused and returned to the seller
refunds(refund_id, order_id, customer_id, amount INTEGER rupees, reason TEXT, status ['approved',
  'pending_approval','rejected'], created_at, risk_level)
customers(customer_id, name, city, tier)
tickets(ticket_id, customer_id, order_id, priority, status, category, summary, created_at)"""
ANALYST_PROMPT = f"""ROLE: analyst
You write ONE SQLite SELECT query that answers a small online seller's question.
{SCHEMA_DOC}
Rules: SELECT or WITH only; never select phone, email or address; use readable column aliases; add ORDER BY
and LIMIT 20 for rankings; dates are ISO strings (use date('now','-30 day') etc.). Return JSON only."""

EXAMPLES = [
    ("Which products are returned the most?",
     "SELECT o.product, COUNT(*) AS returns, SUM(r.amount) AS refunded_inr FROM refunds r JOIN orders o "
     "USING(order_id) WHERE r.status='approved' GROUP BY o.product ORDER BY returns DESC LIMIT 10"),
    ("What is my COD refusal (RTO) rate by city?",
     "SELECT c.city, COUNT(*) AS cod_orders, ROUND(100.0*SUM(o.status='rto')/COUNT(*),1) AS rto_pct FROM orders o "
     "JOIN customers c USING(customer_id) WHERE o.payment_method='COD' AND o.status IN ('rto','delivered') "
     "GROUP BY c.city ORDER BY rto_pct DESC LIMIT 10"),
    ("Show my revenue by month",
     "SELECT substr(order_date,1,7) AS month, COUNT(*) AS orders, SUM(amount) AS revenue_inr FROM orders WHERE "
     "status='delivered' GROUP BY month ORDER BY month DESC LIMIT 12"),
    ("What are my best-selling products?",
     "SELECT product, COUNT(*) AS orders, SUM(amount) AS sales_inr FROM orders WHERE status NOT IN "
     "('cancelled','rto') GROUP BY product ORDER BY sales_inr DESC LIMIT 10"),
    ("How do COD and prepaid orders compare?",
     "SELECT CASE WHEN payment_method='COD' THEN 'COD' ELSE 'Prepaid' END AS payment, COUNT(*) AS orders, "
     "ROUND(100.0*SUM(status='rto')/COUNT(*),1) AS rto_pct, SUM(CASE WHEN status='delivered' THEN amount END) AS "
     "delivered_revenue_inr FROM orders WHERE status IN ('rto','delivered') GROUP BY payment"),
    ("How much money did I lose to refunds in the last 30 days?",
     "SELECT COUNT(*) AS refunds, SUM(amount) AS refunded_inr FROM refunds WHERE status='approved' AND "
     "created_at >= date('now','-30 day')"),
]
_OFFLINE = [(r"return|refund.*product|product.*refund", 0), (r"rto|cod.*(rate|refus)|refus|city", 1),
            (r"revenue|month|sales trend", 2), (r"best|top|selling|popular", 3), (r"cod.*prepaid|prepaid", 4),
            (r"lose|lost|refunded|last 30", 5)]


class _SQL(BaseModel):
    sql: str = Field(..., description="a single SQLite SELECT statement")
    explanation: str = ""


class UnsafeSQL(ValueError):
    pass


def validate_sql(sql: str, limit: int = 200) -> str:
    q = sql.strip().rstrip(";").strip()
    if not q:
        raise UnsafeSQL("empty query")
    if ";" in q:
        raise UnsafeSQL("only one statement is allowed")
    if not re.match(r"^(select|with)\b", q, re.I):
        raise UnsafeSQL("only SELECT queries are allowed")
    if FORBIDDEN.search(q):
        raise UnsafeSQL(f"forbidden keyword: {FORBIDDEN.search(q).group(0)}")
    if re.search(r"\b(" + "|".join(PII_COLUMNS) + r")\b", q, re.I):
        raise UnsafeSQL("personal data (phone, email, address) cannot be queried")
    if not re.search(r"\blimit\s+\d+", q, re.I):
        q = f"{q} LIMIT {limit}"
    return q


def _authorizer(action, arg1, arg2, dbname, source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        return sqlite3.SQLITE_IGNORE if (arg2 or "").lower() in PII_COLUMNS else sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY  # writes, schema changes, pragmas, attach...


@contextmanager
def _readonly(db: Database):
    if db.path == ":memory:":
        con = db._mem
        con.set_authorizer(_authorizer)
        try:
            yield con
        finally:
            con.set_authorizer(None)
    else:
        con = sqlite3.connect(f"file:{db.path}?mode=ro", uri=True, timeout=10)
        con.set_authorizer(_authorizer)
        try:
            yield con
        finally:
            con.close()


def run_sql(db: Database, sql: str) -> tuple[list[str], list[tuple]]:
    q = validate_sql(sql)
    with _readonly(db) as con:
        con.row_factory = None
        cur = con.execute(q)
        cols = [c[0] for c in cur.description or []]
        return cols, cur.fetchmany(200)


def _summarise(llm: BaseLLM, question: str, cols: list[str], rows: list[tuple]) -> str:
    if not rows:
        return "No matching data found."
    if not llm.offline:
        try:
            table = "\n".join([", ".join(cols)] + [", ".join(map(str, r)) for r in rows[:30]])
            text = llm.chat([{"role": "system", "content": "ROLE: analyst_summary\nAnswer the seller's question in "
                              "2-3 short sentences using ONLY the table. Mention the key numbers and one practical "
                              "takeaway. Amounts are in rupees."},
                             {"role": "user", "content": f"Question: {question}\n\nTable:\n{table}"}],
                            label="analyst_summary").content
            if text:
                return text.strip()
        except Exception:
            pass
    top = dict(zip(cols, rows[0]))
    lead = ", ".join(f"{k.replace('_', ' ')}: {v:,}" if isinstance(v, (int, float)) else f"{k.replace('_', ' ')}: {v}"
                     for k, v in top.items())
    return f"Top result: {lead}." + (f" ({len(rows)} rows shown below.)" if len(rows) > 1 else "")


def ask(llm: BaseLLM, db: Database, question: str) -> dict:
    question = question.strip()[:500]
    if llm.offline:
        idx = next((i for pat, i in _OFFLINE if re.search(pat, question, re.I)), None)
        if idx is None:
            return {"question": question, "sql": None, "columns": [], "rows": [], "how": "offline",
                    "answer": "In demo mode I can answer common questions. Try one of the examples, or add an AI key "
                              "to ask anything."}
        sql = EXAMPLES[idx][1]
        cols, rows = run_sql(db, sql)
        return {"question": question, "sql": validate_sql(sql), "columns": cols, "rows": rows, "how": "offline",
                "answer": _summarise(llm, question, cols, rows)}

    shots = "\n".join(f"Q: {q}\nSQL: {s}" for q, s in EXAMPLES[:3])
    user = f"Examples:\n{shots}\n\nQuestion: {question}"
    last_err = ""
    for attempt in range(2):
        out = llm.structured(_SQL, ANALYST_PROMPT, user + (f"\n\nYour previous SQL failed: {last_err}. Fix it."
                                                           if last_err else ""), label="text_to_sql")
        try:
            cols, rows = run_sql(db, out.sql)
            return {"question": question, "sql": validate_sql(out.sql), "columns": cols, "rows": rows, "how": "ai",
                    "answer": _summarise(llm, question, cols, rows)}
        except UnsafeSQL as err:
            return {"question": question, "sql": out.sql, "columns": [], "rows": [], "how": "blocked",
                    "answer": f"I can't run that query safely ({err})."}
        except sqlite3.Error as err:
            last_err = str(err)
    return {"question": question, "sql": None, "columns": [], "rows": [], "how": "error",
            "answer": f"I couldn't build a working query for that ({last_err}). Try rephrasing."}


def trends(db, months: int = 6, today=None) -> dict:
    """Chart data for the dashboard: orders per month by payment type (full months only) and the COD refusal
    rate per city (cities with at least 5 settled COD orders)."""
    from datetime import date
    current = (today or date.today()).strftime("%Y-%m")
    monthly = db.query(
        "SELECT substr(order_date,1,7) AS month, CASE WHEN payment_method='COD' THEN 'COD' ELSE 'Prepaid' END AS "
        "payment, COUNT(*) AS orders FROM orders WHERE order_date IS NOT NULL AND substr(order_date,1,7) < ? "
        "GROUP BY month, payment ORDER BY month", (current,))
    keep = sorted({r["month"] for r in monthly})[-months:]
    cities = db.query(
        "SELECT COALESCE(NULLIF(c.city,''),'Unknown') AS city, COUNT(*) AS orders, "
        "ROUND(AVG(o.status='rto'), 3) AS rto_rate FROM orders o LEFT JOIN customers c USING(customer_id) "
        "WHERE o.payment_method='COD' AND o.status IN ('rto','delivered') GROUP BY 1 HAVING COUNT(*) >= 5 "
        "ORDER BY rto_rate DESC LIMIT 8")
    kpis = db.query(
        "SELECT substr(o.order_date,1,7) AS month, SUM(CASE WHEN o.status!='cancelled' THEN o.amount ELSE 0 END) AS "
        "revenue, ROUND(AVG(CASE WHEN o.payment_method='COD' AND o.status IN ('rto','delivered') THEN "
        "(o.status='rto')*1.0 END), 3) AS cod_rto_rate, ROUND(AVG(CASE WHEN o.status='delivered' THEN "
        "(r.order_id IS NOT NULL)*1.0 END), 3) AS return_rate FROM orders o LEFT JOIN (SELECT DISTINCT order_id FROM "
        "refunds WHERE status IN ('approved','auto_approved')) r USING(order_id) WHERE o.order_date IS NOT NULL "
        "AND substr(o.order_date,1,7) < ? GROUP BY month ORDER BY month", (current,))
    return {"monthly": [r for r in monthly if r["month"] in keep], "cities": cities,
            "kpis": [r for r in kpis if r["month"] in keep]}
