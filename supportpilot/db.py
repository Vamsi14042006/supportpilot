"""SQLite data layer + realistic seed data for the fictional store 'Shopverse'.

Seed dates are relative to today, so return-window rules always behave the same
whenever you run the demo. Swap SQLite for PostgreSQL in production.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY, name TEXT, email TEXT, phone TEXT, city TEXT, tier TEXT);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY, customer_id TEXT REFERENCES customers, product TEXT, category TEXT,
    amount INTEGER, payment_method TEXT, status TEXT, order_date TEXT, expected_date TEXT,
    delivered_date TEXT, courier TEXT, tracking_id TEXT);
CREATE TABLE IF NOT EXISTS refunds (
    refund_id TEXT PRIMARY KEY, order_id TEXT REFERENCES orders, customer_id TEXT, amount INTEGER,
    reason TEXT, status TEXT, auto_approved INTEGER, thread_id TEXT, reviewer TEXT, note TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP, decided_at TEXT, risk_score INTEGER DEFAULT 0,
    risk_level TEXT DEFAULT 'low', risk_reasons TEXT, evidence TEXT, photo_path TEXT);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY, customer_id TEXT, order_id TEXT, priority TEXT, status TEXT,
    category TEXT, summary TEXT, thread_id TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT, customer_id TEXT, intent TEXT, outcome TEXT,
    path TEXT, language TEXT, sentiment TEXT, latency_ms REAL, tokens INTEGER, cost_usd REAL,
    cache_hit INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS answer_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT, answer TEXT, vector BLOB, hits INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        with self.conn() as c:
            c.executescript(SCHEMA)
            cols = {r[1] for r in c.execute("PRAGMA table_info(refunds)")}
            for col, typ in [("risk_score", "INTEGER DEFAULT 0"), ("risk_level", "TEXT DEFAULT 'low'"),
                             ("risk_reasons", "TEXT"), ("evidence", "TEXT"), ("photo_path", "TEXT")]:
                if col not in cols:  # migrate databases created by older versions
                    c.execute(f"ALTER TABLE refunds ADD COLUMN {col} {typ}")

    @contextmanager
    def conn(self):
        con = self._mem or sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            if self._mem is None:
                con.close()

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def execute(self, sql: str, params: tuple = ()) -> None:
        with self.conn() as c:
            c.execute(sql, params)

    def is_empty(self) -> bool:
        return self.one("SELECT COUNT(*) AS n FROM customers")["n"] == 0

    def seed(self, today: date | None = None) -> None:
        """(Re)create demo customers and orders covering every support scenario."""
        t = today or date.today()
        d = lambda n: (t + timedelta(days=n)).isoformat()  # noqa: E731
        customers = [
            ("C001", "Priya Sharma", "priya.sharma@example.com", "+91 98450 11223", "Bengaluru", "gold"),
            ("C002", "Rahul Verma", "rahul.verma@example.com", "+91 99100 44556", "Delhi", "regular"),
            ("C003", "Ananya Iyer", "ananya.iyer@example.com", "+91 94440 77889", "Chennai", "regular"),
            ("C004", "Karan Mehta", "karan.mehta@example.com", "+91 98200 33445", "Mumbai", "regular"),
        ]
        # (id, customer, product, category, amount, payment, status, ordered, expected, delivered, courier, tracking)
        orders = [
            ("ORD-1001", "C001", "Wireless Earbuds Pro", "electronics", 1799, "UPI", "delivered", d(-8), d(-4), d(-3), "BlueLine Express", "BLX88231"),
            ("ORD-1002", "C001", "Cotton Kurta Set", "fashion", 899, "Card", "delivered", d(-6), d(-3), d(-2), "SwiftShip", "SWS55120"),
            ("ORD-1003", "C001", "Smart Watch X2", "electronics", 4499, "UPI", "in_transit", d(-2), d(2), None, "BlueLine Express", "BLX88977"),
            ("ORD-1004", "C002", "Basmati Rice 5kg", "grocery", 649, "COD", "delivered", d(-3), d(-1), d(-1), "SwiftShip", "SWS56001"),
            ("ORD-1005", "C002", "Mixer Grinder 750W", "home", 3299, "Card", "delivered", d(-20), d(-16), d(-15), "BlueLine Express", "BLX80112"),
            ("ORD-1006", "C002", "Running Shoes", "fashion", 2199, "UPI", "placed", d(0), d(4), None, None, None),
            ("ORD-1007", "C003", "Bluetooth Speaker", "electronics", 1299, "Net banking", "in_transit", d(-7), d(-3), None, "SwiftShip", "SWS54410"),
            ("ORD-1008", "C003", "Novel Paperback Set", "books", 750, "UPI", "delivered", d(-9), d(-6), d(-5), "SwiftShip", "SWS53999"),
            # C004: a serial returner, to demonstrate the fraud-risk agent
            ("ORD-1009", "C004", "Bluetooth Headphones", "electronics", 999, "UPI", "delivered", d(-5), d(-3), d(-2), "SwiftShip", "SWS57120"),
            ("ORD-1010", "C004", "Smartphone Case", "electronics", 499, "UPI", "delivered", d(-58), d(-55), d(-54), "SwiftShip", "SWS41002"),
            ("ORD-1011", "C004", "Wireless Mouse", "electronics", 799, "Card", "delivered", d(-44), d(-41), d(-40), "BlueLine Express", "BLX70211"),
            ("ORD-1012", "C004", "Phone Charger", "electronics", 649, "UPI", "delivered", d(-30), d(-27), d(-26), "SwiftShip", "SWS49933"),
            ("ORD-1013", "C004", "Fitness Band", "electronics", 1999, "UPI", "delivered", d(-20), d(-17), d(-16), "BlueLine Express", "BLX71540"),
            ("ORD-1014", "C004", "Denim Jacket", "fashion", 1499, "Card", "delivered", d(-14), d(-11), d(-10), "SwiftShip", "SWS50077"),
        ]
        with self.conn() as c:
            for table in ("tickets", "refunds", "orders", "customers", "runs", "answer_cache"):
                c.execute(f"DELETE FROM {table}")
            c.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)
            c.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", orders)
            past = [("REF-5001", "ORD-1008", "C003", 750, "changed mind", d(-4)),
                    ("REF-4101", "ORD-1010", "C004", 499, "not as described", d(-52)),
                    ("REF-4102", "ORD-1011", "C004", 799, "stopped working", d(-38)),
                    ("REF-4103", "ORD-1012", "C004", 649, "damaged", d(-24)),
                    ("REF-4104", "ORD-1013", "C004", 1999, "damaged", d(-14)),
                    ("REF-4105", "ORD-1014", "C004", 1499, "size issue", d(-8))]
            c.executemany("INSERT INTO refunds (refund_id, order_id, customer_id, amount, reason, status, "
                          "auto_approved, created_at) VALUES (?,?,?,?,?,'approved',1,?)", past)
