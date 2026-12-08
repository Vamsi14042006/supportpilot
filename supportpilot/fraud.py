"""Explainable refund fraud-risk scoring.

"Refund abuse" (serial returners, fake damage claims, wardrobing) costs Indian e-commerce
companies crores every year. A black-box model is hard to justify to customers and auditors, so
this is a transparent points-based score: every point comes with a human-readable reason that
the support manager sees. High risk never auto-denies; it only sends the refund to a human.
The customer is never told they were flagged, only that a routine check is happening.

    score >= 60  -> high    (manual review, even for small amounts)
    score >= 30  -> medium  (shown to the reviewer as a caution)
    otherwise    -> low
"""
from __future__ import annotations

from datetime import date, timedelta

from .db import Database


def assess_refund_risk(db: Database, customer_id: str, order: dict, claims_damage: bool,
                       photo: dict | None, today: date | None = None) -> dict:
    today = today or date.today()
    since = (today - timedelta(days=90)).isoformat()
    score, reasons = 0, []

    def add(points: int, reason: str) -> None:
        nonlocal score
        score += points
        reasons.append(f"{'+' if points >= 0 else ''}{points}: {reason}")

    recent = db.one("SELECT COUNT(*) AS n FROM refunds WHERE customer_id=? AND status IN ('approved',"
                    "'pending_approval') AND created_at >= ?", (customer_id, since))["n"]
    if recent >= 5:
        add(45, f"{recent} refunds in the last 90 days")
    elif recent >= 3:
        add(35, f"{recent} refunds in the last 90 days")
    elif recent == 2:
        add(15, "2 refunds in the last 90 days")

    stats = db.one("SELECT COUNT(*) AS delivered, SUM(CASE WHEN order_id IN (SELECT order_id FROM refunds WHERE "
                   "status='approved') THEN 1 ELSE 0 END) AS refunded FROM orders WHERE customer_id=? AND "
                   "status IN ('delivered')", (customer_id,))
    delivered, refunded = stats["delivered"] or 0, stats["refunded"] or 0
    if delivered >= 3 and refunded / delivered >= 0.5:
        add(20, f"refunded {refunded} of {delivered} delivered orders")

    if claims_damage and not photo:
        add(10, "damage claimed without a photo")
    if photo:
        if photo.get("damaged") and photo.get("confidence", 0) >= 0.7 and photo.get("matches_product", True):
            add(-15, "photo verified by AI shows damage")
        if claims_damage and not photo.get("damaged") and photo.get("confidence", 0) >= 0.7:
            add(40, "photo shows no visible damage")
        if not photo.get("matches_product", True):
            add(30, "photo does not match the ordered product")

    if int(order["amount"]) >= 5000:
        add(10, "high-value item")
    first = db.one("SELECT MIN(order_date) AS d FROM orders WHERE customer_id=?", (customer_id,))["d"]
    if first and (today - date.fromisoformat(first)).days < 30 and int(order["amount"]) > 2000:
        add(15, "new account with a high-value refund")

    score = max(0, min(100, score))
    level = "high" if score >= 60 else "medium" if score >= 30 else "low"
    return {"score": score, "level": level, "reasons": reasons or ["no risk signals"]}
