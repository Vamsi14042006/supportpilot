"""Business logic the agents call as tools.

Two principles that matter in real deployments:
1. AUTHORIZATION IN CODE, NOT IN THE PROMPT. Every function takes the logged-in
   customer_id and only returns that customer's data, so a prompt like "show me
   order ORD-1004" from another user fails no matter what the LLM decides
   (prevents IDOR / broken object-level authorization through the agent).
2. MONEY DECISIONS ARE DETERMINISTIC. Refund eligibility is plain Python applying the store's
   StoreRules (extracted from the seller's policy and approved by the seller). The LLM explains
   decisions; it never makes them.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime

from .db import Database
from .schemas import StoreRules

IN_TRANSIT = {"shipped", "in_transit", "out_for_delivery"}


def refund_timeline(payment_method: str) -> str:
    if payment_method == "COD":
        return ("As this was a Cash on Delivery order, the amount will be credited to your Shopverse "
                "wallet within 24 hours (or to your bank account in 5-7 business days if you add bank details).")
    return f"The amount will reach your original payment method ({payment_method}) in 5-7 business days."


class SupportServices:
    def __init__(self, db: Database, auto_refund_limit: int = 1000, today: date | None = None,
                 rules: StoreRules | None = None):
        self.db = db
        self.rules = rules or StoreRules(auto_refund_limit_inr=auto_refund_limit)
        self._today = today

    @property
    def auto_refund_limit(self) -> int:
        return self.rules.auto_refund_limit_inr

    @property
    def today(self) -> date:
        return self._today or date.today()

    # ---------------- customers & orders ----------------
    def get_customer(self, customer_id: str) -> dict | None:
        return self.db.one("SELECT * FROM customers WHERE customer_id=?", (customer_id,))

    def list_orders(self, customer_id: str, limit: int = 10) -> list[dict]:
        rows = self.db.query("SELECT * FROM orders WHERE customer_id=? ORDER BY order_date DESC LIMIT ?",
                             (customer_id, limit))
        return [self._enrich(r) for r in rows]

    def get_order(self, customer_id: str, order_id: str) -> dict | None:
        """Returns None both when the order doesn't exist and when it belongs to someone else
        (never reveal that another customer's order exists)."""
        row = self.db.one("SELECT * FROM orders WHERE order_id=? AND customer_id=?", (order_id, customer_id))
        return self._enrich(row) if row else None

    def _enrich(self, o: dict) -> dict:
        o = dict(o)
        o["is_delayed"] = bool(o["status"] in IN_TRANSIT and o["expected_date"]
                               and date.fromisoformat(o["expected_date"]) < self.today)
        return o

    # ---------------- refunds ----------------
    def active_refund(self, order_id: str) -> dict | None:
        return self.db.one("SELECT * FROM refunds WHERE order_id=? AND status IN ('approved','pending_approval')",
                           (order_id,))

    def check_refund_eligibility(self, order: dict, damaged: bool = False) -> dict:
        def no(reason: str, **extra) -> dict:
            return {"eligible": False, "reason": reason, "amount": 0, "requires_approval": False, **extra}

        existing = self.active_refund(order["order_id"])
        if existing:
            return no(f"a refund ({existing['refund_id']}) for this order already exists with status "
                      f"'{existing['status'].replace('_', ' ')}'.", existing_refund=existing["refund_id"])
        status, rules = order["status"], self.rules
        if status in rules.cancellable_statuses:
            return no("this order hasn't shipped yet. You can cancel it instead and get a full refund.",
                      suggest="cancel_order")
        if status in IN_TRANSIT:
            return no("this order is still on its way. Refunds are possible after delivery, "
                      "or you can refuse the delivery at your doorstep.")
        if status != "delivered":
            return no(f"this order is {status}.")

        days = (self.today - date.fromisoformat(order["delivered_date"])).days
        category = order["category"]
        window = rules.return_window_days.get(category, rules.default_return_window_days)
        hours = rules.damage_report_days * 24
        if damaged and days <= rules.damage_report_days:
            basis = f"damaged item reported within {hours} hours"
        elif category in rules.non_returnable_categories:
            return no(f"{category.replace('_', ' ')} items are non-returnable unless they arrive damaged "
                      f"and are reported within {hours} hours of delivery.")
        elif days > window:
            return no(f"the {window}-day return window for {category} items has ended "
                      f"(delivered {days} days ago).")
        else:
            basis = f"within the {window}-day return window"
        amount = int(order["amount"])
        return {"eligible": True, "reason": basis, "amount": amount,
                "requires_approval": amount > self.auto_refund_limit}

    def create_refund(self, customer_id: str, order: dict, amount: int, reason: str,
                      status: str, thread_id: str | None = None, risk: dict | None = None,
                      evidence: dict | None = None, photo_path: str | None = None) -> dict:
        """Idempotent: if an active refund exists for the order, return it instead of creating a duplicate
        (protects against retries, double clicks and LangGraph node re-execution)."""
        if order["customer_id"] != customer_id:
            raise PermissionError("order does not belong to customer")
        existing = self.active_refund(order["order_id"])
        if existing:
            return existing | {"timeline": refund_timeline(order["payment_method"])}
        refund_id = f"REF-{uuid.uuid4().hex[:6].upper()}"
        risk = risk or {"score": 0, "level": "low", "reasons": []}
        self.db.execute(
            "INSERT INTO refunds (refund_id, order_id, customer_id, amount, reason, status, auto_approved, "
            "thread_id, risk_score, risk_level, risk_reasons, evidence, photo_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (refund_id, order["order_id"], customer_id, amount, reason, status, int(status == "approved"), thread_id,
             risk["score"], risk["level"], json.dumps(risk["reasons"]), json.dumps(evidence) if evidence else None,
             photo_path))
        return self.get_refund(refund_id) | {"timeline": refund_timeline(order["payment_method"])}

    def get_refund(self, refund_id: str) -> dict | None:
        return self.db.one("SELECT * FROM refunds WHERE refund_id=?", (refund_id,))

    def decide_refund(self, refund_id: str, decision: str, reviewer: str, note: str = "") -> dict:
        refund = self.get_refund(refund_id)
        if refund is None:
            raise KeyError(refund_id)
        if refund["status"] != "pending_approval":
            return refund  # already decided - idempotent
        status = "approved" if decision == "approve" else "rejected"
        self.db.execute("UPDATE refunds SET status=?, reviewer=?, note=?, decided_at=? WHERE refund_id=?",
                        (status, reviewer, note, datetime.now().isoformat(timespec="seconds"), refund_id))
        order = self.db.one("SELECT payment_method FROM orders WHERE order_id=?", (refund["order_id"],))
        return self.get_refund(refund_id) | {"timeline": refund_timeline(order["payment_method"])}

    def pending_refunds(self) -> list[dict]:
        rows = self.db.query(
            "SELECT r.*, o.product, o.category, o.payment_method, c.name AS customer_name FROM refunds r "
            "JOIN orders o USING(order_id) JOIN customers c ON c.customer_id=r.customer_id "
            "WHERE r.status='pending_approval' ORDER BY r.risk_score DESC, r.created_at")
        for r in rows:
            r["risk_reasons"] = json.loads(r["risk_reasons"]) if r.get("risk_reasons") else []
            r["evidence"] = json.loads(r["evidence"]) if r.get("evidence") else None
        return rows

    # ---------------- cancellation ----------------
    def cancel_order(self, customer_id: str, order: dict) -> dict:
        if order["customer_id"] != customer_id:
            raise PermissionError("order does not belong to customer")
        if order["status"] not in self.rules.cancellable_statuses:
            reason = ("it has already been cancelled." if order["status"] == "cancelled" else
                      f"order {order['order_id']} has already shipped, so it can't be cancelled. You can refuse "
                      "the delivery or request a return after it arrives.")
            return {"cancelled": False, "reason": reason}
        self.db.execute("UPDATE orders SET status='cancelled' WHERE order_id=?", (order["order_id"],))
        return {"cancelled": True, "reason": "cancelled before shipping"}

    # ---------------- tickets ----------------
    def create_ticket(self, customer_id: str, summary: str, priority: str = "medium",
                      order_id: str | None = None, category: str = "general", thread_id: str | None = None) -> dict:
        existing = self.db.one("SELECT * FROM tickets WHERE thread_id=? AND status='open'", (thread_id,)) \
            if thread_id else None
        if existing:
            return existing
        ticket_id = f"TKT-{uuid.uuid4().hex[:6].upper()}"
        self.db.execute("INSERT INTO tickets (ticket_id, customer_id, order_id, priority, status, category, "
                        "summary, thread_id) VALUES (?,?,?,?,?,?,?,?)",
                        (ticket_id, customer_id, order_id, priority, "open", category, summary, thread_id))
        return self.db.one("SELECT * FROM tickets WHERE ticket_id=?", (ticket_id,))

    def list_tickets(self, status: str = "open") -> list[dict]:
        return self.db.query("SELECT t.*, c.name AS customer_name FROM tickets t JOIN customers c "
                             "USING(customer_id) WHERE t.status=? ORDER BY CASE t.priority WHEN 'high' THEN 0 "
                             "WHEN 'medium' THEN 1 ELSE 2 END, t.created_at", (status,))
