"""SQLite data layer + realistic demo data for the fictional store 'Shopverse'.

Each store (tenant) gets its OWN SQLite file - database-per-tenant isolation, so one
seller's customers can never leak into another seller's agent. Seed dates are relative
to today, so return-window rules behave the same whenever you run the demo.
Swap SQLite for PostgreSQL (schema-per-tenant) in production.
"""
from __future__ import annotations

import csv
import hashlib
import io
import random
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
    delivered_date TEXT, courier TEXT, tracking_id TEXT, address TEXT, pincode TEXT);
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
ORDER_COLS = ("order_id", "customer_id", "product", "category", "amount", "payment_method", "status", "order_date",
              "expected_date", "delivered_date", "courier", "tracking_id", "address", "pincode")
MIGRATIONS = {
    "refunds": [("risk_score", "INTEGER DEFAULT 0"), ("risk_level", "TEXT DEFAULT 'low'"), ("risk_reasons", "TEXT"),
                ("evidence", "TEXT"), ("photo_path", "TEXT")],
    "orders": [("address", "TEXT"), ("pincode", "TEXT")],
}

# demo history: product -> (category, price, return probability, typical return reasons)
CATALOG = {
    "Cotton Kurta Set": ("fashion", 899, 0.30, ["size too small", "fits small, need one size up", "colour looks "
                         "different from the photo", "size runs small", "changed my mind"]),
    "Running Shoes": ("fashion", 2199, 0.28, ["too tight", "size small", "tight at the toes", "fit is small"]),
    "Denim Jacket": ("fashion", 1499, 0.20, ["colour faded after first wash", "size issue", "colour bleeding"]),
    "Bluetooth Speaker": ("electronics", 1299, 0.18, ["stopped working after a week", "no sound from left side",
                                                      "defective, not charging", "bluetooth keeps disconnecting"]),
    "Wireless Earbuds Pro": ("electronics", 1799, 0.15, ["left earbud not charging", "battery drains fast",
                                                         "one side not working"]),
    "Basmati Rice 5kg": ("grocery", 649, 0.08, ["packet arrived torn", "bag was damaged in transit"]),
    "Mixer Grinder 750W": ("home", 3299, 0.05, ["very noisy", "jar lid broken on arrival"]),
    "Novel Paperback Set": ("books", 750, 0.03, ["pages missing"]),
}
CITIES = [("Bengaluru", "560102", 1.0), ("Delhi", "110059", 1.0), ("Mumbai", "400070", 1.0), ("Chennai", "600042", 1.0),
          ("Hyderabad", "500072", 1.0), ("Patna", "800020", 2.4), ("Lucknow", "226016", 2.0), ("Jaipur", "302012", 1.2),
          ("Guwahati", "781005", 2.2)]


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        with self.conn() as c:
            c.executescript(SCHEMA)
            for table, cols in MIGRATIONS.items():  # upgrade databases created by older versions
                have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                for col, typ in cols:
                    if col not in have:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")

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

    def _reset(self, c) -> None:
        for table in ("tickets", "refunds", "orders", "customers", "runs", "answer_cache"):
            c.execute(f"DELETE FROM {table}")

    # ------------------------------------------------------------------ demo store
    def seed(self, today: date | None = None, history: bool = True) -> None:
        """(Re)create the Shopverse demo: support scenarios + 6 months of order history."""
        t = today or date.today()
        d = lambda n: (t + timedelta(days=n)).isoformat()  # noqa: E731
        customers = [
            ("C001", "Priya Sharma", "priya.sharma@example.com", "+91 98450 11223", "Bengaluru", "gold"),
            ("C002", "Rahul Verma", "rahul.verma@example.com", "+91 99100 44556", "Delhi", "regular"),
            ("C003", "Ananya Iyer", "ananya.iyer@example.com", "+91 94440 77889", "Chennai", "regular"),
            ("C004", "Karan Mehta", "karan.mehta@example.com", "+91 98200 33445", "Mumbai", "regular"),
        ]
        a = {"C001": ("Flat 204, Prestige Lakeside, 3rd Main, HSR Layout", "560102"),
             "C002": ("B-14, Ganesh Nagar, Near Metro Pillar 112", "110059"),
             "C003": ("12/4 Lake View Street, Velachery", "600042"),
             "C004": ("Room 9, Shivaji Chawl, Kurla West", "400070")}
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
        orders = [o + a[o[1]] for o in orders]
        refunds = [("REF-5001", "ORD-1008", "C003", 750, "changed mind", d(-4)),
                   ("REF-4101", "ORD-1010", "C004", 499, "not as described", d(-52)),
                   ("REF-4102", "ORD-1011", "C004", 799, "stopped working", d(-38)),
                   ("REF-4103", "ORD-1012", "C004", 649, "damaged", d(-24)),
                   ("REF-4104", "ORD-1013", "C004", 1999, "damaged", d(-14)),
                   ("REF-4105", "ORD-1014", "C004", 1499, "size issue", d(-8))]
        if history:
            hc, ho, hr = _demo_history(t)
            customers += hc
            orders += ho
            refunds += hr
        with self.conn() as c:
            self._reset(c)
            c.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", customers)
            c.executemany(f"INSERT INTO orders ({','.join(ORDER_COLS)}) VALUES ({','.join('?' * len(ORDER_COLS))})",
                          orders)
            c.executemany("INSERT INTO refunds (refund_id, order_id, customer_id, amount, reason, status, "
                          "auto_approved, created_at) VALUES (?,?,?,?,?,'approved',1,?)", refunds)

    # ------------------------------------------------------------------ seller import
    def import_orders_csv(self, text: str) -> dict:
        """Load a seller's order export. Required columns: order_id, customer_name, phone, product, amount.
        Optional: category, payment_method, status, order_date, expected_date, delivered_date, courier,
        tracking_id, city, address, pincode, email, return_reason."""
        reader = csv.DictReader(io.StringIO(text.strip()))
        cols = {c.strip().lower() for c in (reader.fieldnames or [])}
        missing = {"order_id", "customer_name", "phone", "product", "amount"} - cols
        if missing:
            raise ValueError(f"CSV is missing required columns: {sorted(missing)}")
        customers, orders, refunds, errors = self._records(
            ({k.strip().lower(): (v or "").strip() for k, v in raw.items() if k} for raw in reader), start=2)
        if not orders:
            raise ValueError("No valid order rows found. " + "; ".join(errors[:3]))
        with self.conn() as c:
            self._reset(c)
            c.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?)", list(customers.values()))
            c.executemany(f"INSERT OR REPLACE INTO orders ({','.join(ORDER_COLS)}) VALUES "
                          f"({','.join('?' * len(ORDER_COLS))})", orders)
            c.executemany("INSERT OR IGNORE INTO refunds (refund_id, order_id, customer_id, amount, reason, status, "
                          "auto_approved, created_at) VALUES (?,?,?,?,?,'approved',1,?)", refunds)
        return {"customers": len(customers), "orders": len(orders), "returns": len(refunds), "errors": errors}

    @staticmethod
    def _records(rows, start: int = 1):
        """Normalise order rows (CSV or a live connector) into customer, order and refund records."""
        customers, orders, refunds, errors = {}, [], [], []
        for n, r in enumerate(rows, start=start):
            try:
                amount = int(float(str(r["amount"]).replace(",", "").replace("₹", "")))
            except (ValueError, KeyError):
                errors.append(f"row {n}: bad amount '{r.get('amount')}'")
                continue
            key = r.get("phone") or r.get("email") or r.get("customer_key") or r.get("customer_name") or ""
            cid = "C" + hashlib.sha1(key.encode()).hexdigest()[:6].upper()
            customers[cid] = (cid, r.get("customer_name") or "Customer", r.get("email", ""), r.get("phone", ""),
                              r.get("city", ""), "regular")
            oid = str(r["order_id"]).upper()
            orders.append((oid, cid, r.get("product") or "Item", (r.get("category") or "general").lower(), amount,
                           r.get("payment_method") or "UPI", (r.get("status") or "placed").lower().replace(" ", "_"),
                           r.get("order_date") or date.today().isoformat(), r.get("expected_date") or None,
                           r.get("delivered_date") or None, r.get("courier") or None, r.get("tracking_id") or None,
                           r.get("address", ""), r.get("pincode", "")))
            if r.get("return_reason"):
                refunds.append((f"REF-{oid[-6:]}", oid, cid, amount, r["return_reason"],
                                r.get("delivered_date") or r.get("order_date") or date.today().isoformat()))
        return customers, orders, refunds, errors

    def upsert_orders(self, rows: list[dict]) -> dict:
        """Add or update orders from a live connector (keeps everything else, unlike a CSV import)."""
        customers, orders, refunds, errors = self._records(rows)
        # Update in place, never delete-and-reinsert: the seller's own columns (tracking link, notes, payment
        # they marked) survive a re-sync, and a stage the seller moved forward isn't pulled back by a store that
        # hasn't caught up yet. Cancelled / returned from the store always win.
        rank = ("CASE {c} WHEN 'placed' THEN 0 WHEN 'confirmed' THEN 1 WHEN 'packed' THEN 2 WHEN 'shipped' THEN 3 "
                "WHEN 'in_transit' THEN 3 WHEN 'out_for_delivery' THEN 4 WHEN 'delivered' THEN 5 ELSE 9 END")
        keep = [col for col in ORDER_COLS if col not in ("order_id", "status")]
        upsert = (f"INSERT INTO orders ({','.join(ORDER_COLS)}) VALUES ({','.join('?' * len(ORDER_COLS))}) "
                  f"ON CONFLICT(order_id) DO UPDATE SET {', '.join(f'{k}=excluded.{k}' for k in keep)}, "
                  f"status = CASE WHEN excluded.status IN ('cancelled','rto') OR "
                  f"{rank.format(c='excluded.status')} >= {rank.format(c='orders.status')} "
                  f"THEN excluded.status ELSE orders.status END")
        with self.conn() as c:
            c.executemany("INSERT OR REPLACE INTO customers VALUES (?,?,?,?,?,?)", list(customers.values()))
            c.executemany(upsert, orders)
            c.executemany("INSERT OR IGNORE INTO refunds (refund_id, order_id, customer_id, amount, reason, status, "
                          "auto_approved, created_at) VALUES (?,?,?,?,?,'approved',1,?)", refunds)
        return {"customers": len(customers), "orders": len(orders), "returns": len(refunds), "errors": errors}


def _demo_history(t: date) -> tuple[list, list, list]:
    """Six months of deterministic order history: deliveries, COD refusals (RTO) and returns with reasons,
    plus today's COD orders waiting to ship. Powers the RTO-risk agent and the returns analyst."""
    rng = random.Random(42)
    d = lambda n: (t + timedelta(days=n)).isoformat()  # noqa: E731
    first = ["Amit", "Sneha", "Vikram", "Pooja", "Arjun", "Divya", "Rohit", "Kavya", "Suresh", "Meena", "Anil", "Ritu",
             "Manoj", "Lakshmi", "Deepak", "Neha", "Sanjay", "Swati", "Ramesh", "Asha", "Gaurav", "Nisha", "Harish",
             "Anjali", "Prakash", "Rekha", "Vivek", "Sunita", "Ajay", "Geeta"]
    last = ["Kumar", "Reddy", "Singh", "Patel", "Nair", "Gupta", "Das", "Yadav", "Joshi", "Rao"]
    streets = ["Shanti Nagar", "MG Road", "Gandhi Colony", "Station Road", "Ashok Vihar", "Indira Nagar"]
    customers, orders, refunds = [], [], []
    for i in range(30):
        cid = f"C{100 + i}"
        city, pin, _ = CITIES[i % len(CITIES)]
        customers.append((cid, f"{first[i]} {last[i % len(last)]}", f"{first[i].lower()}{i}@example.com",
                          f"+91 9{rng.randint(100000000, 999999999)}", city, "regular"))
    n = 0
    for day in range(-180, -6, 1):
        for _ in range(rng.choice([1, 1, 2, 3])):
            n += 1
            c = customers[rng.randrange(len(customers))]
            idx = int(c[0][1:]) - 100
            city, pin, rto_mult = CITIES[idx % len(CITIES)]
            product = rng.choice(list(CATALOG))
            category, price, ret_p, reasons = CATALOG[product]
            cod = rng.random() < 0.45
            weak_address = rng.random() < 0.25
            address = (f"near {rng.choice(['temple', 'bus stand', 'school', 'water tank'])}, {city}" if weak_address
                       else f"House {rng.randint(1, 400)}, {rng.choice(streets)}, {city}")
            rto_p = (0.22 if cod else 0.03) * rto_mult * (1.8 if weak_address else 1.0)
            oid = f"ORD-{3000 + n}"
            if rng.random() < rto_p:
                orders.append((oid, c[0], product, category, price, "COD" if cod else "UPI", "rto", d(day), d(day + 4),
                               None, "SwiftShip", f"SWS{60000 + n}", address, pin))
                continue
            orders.append((oid, c[0], product, category, price, "COD" if cod else "UPI", "delivered", d(day),
                           d(day + 4), d(day + 4), "SwiftShip", f"SWS{60000 + n}", address, pin))
            if rng.random() < ret_p:
                refunds.append((f"REF-{7000 + n}", oid, c[0], price, rng.choice(reasons), d(day + 7)))
    # today's COD orders waiting to ship (for the RTO-risk agent)
    customers += [("C201", "Ravi Prasad", "", "+91 97000 11111", "Patna", "new"),
                  ("C202", "Meera Joshi", "", "+91 96000 22222", "Jaipur", "new"),
                  ("C203", "Bhaskar Das", "", "+91 95000 33333", "Guwahati", "new")]
    regular = customers[0][0]  # a repeat buyer with clean history
    weak_hist = next(c[0] for c in customers[:30] if c[4] == "Lucknow")
    for k, (cust, status) in enumerate([(regular, "delivered")] * 3 + [(weak_hist, "rto")] * 2):
        pin = "560102" if cust == regular else "226016"
        orders.append((f"ORD-29{k:02d}", cust, "Novel Paperback Set", "books", 750, "COD", status, d(-60 + k * 9),
                       d(-56 + k * 9), d(-56 + k * 9) if status == "delivered" else None, "SwiftShip",
                       f"SWS59{k:03d}", "House 12, Gomti Nagar, Lucknow" if cust == weak_hist else
                       "Flat 302, Sai Residency, 4th Cross, HSR Layout, Bengaluru", pin))
    orders += [
        ("ORD-2001", regular, "Cotton Kurta Set", "fashion", 899, "COD", "placed", d(0), d(4), None, None, None,
         "Flat 302, Sai Residency, 4th Cross, HSR Layout, Bengaluru", "560102"),
        ("ORD-2002", "C201", "Smart Watch X2", "electronics", 4499, "COD", "placed", d(0), d(5), None, None, None,
         "near hanuman mandir", "800020"),
        ("ORD-2003", "C201", "Bluetooth Speaker", "electronics", 1299, "COD", "placed", d(0), d(5), None, None, None,
         "near hanuman mandir", "800020"),
        ("ORD-2004", weak_hist, "Running Shoes", "fashion", 2199, "COD", "placed", d(0), d(5), None, None, None,
         "House 12, Gomti Nagar, Lucknow", "226016"),
        ("ORD-2005", "C202", "Basmati Rice 5kg", "grocery", 649, "COD", "packed", d(-1), d(3), None, None, None,
         "Plot 45, Vaishali Nagar, Jaipur", "302012"),
        ("ORD-2006", "C203", "Wireless Earbuds Pro", "electronics", 1799, "COD", "placed", d(0), d(6), None, None,
         None, "Ganeshguri", "781005"),
    ]
    return customers, orders, refunds
