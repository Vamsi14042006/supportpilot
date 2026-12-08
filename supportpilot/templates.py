"""Deterministic reply templates.

Used as (1) the offline mock 'LLM' output and (2) the safe fallback when an
LLM-written reply fails the output grounding check (e.g. it mentions a refund
amount that is not in the facts). Money-related messages must never be wrong.
"""
from __future__ import annotations


def inr(amount: float | int | None) -> str:
    return f"₹{int(amount or 0):,}"


def _order_line(o: dict) -> str:
    return f"{o['order_id']} ({o['product']}, {inr(o['amount'])})"


def render_reply(f: dict) -> str:
    name = (f.get("customer_name") or "there").split()[0]
    o, el, rf, tk = f.get("order") or {}, f.get("eligibility") or {}, f.get("refund") or {}, f.get("ticket") or {}
    sorry = "I'm really sorry about this experience. " if f.get("sentiment") in ("negative", "angry") else ""
    outcome = f.get("outcome")

    if outcome == "greeting":
        return (f"Hi {name}! I'm the Shopverse support assistant. I can track orders, process returns, "
                "refunds and cancellations, or answer policy questions. How can I help?")
    if outcome == "order_not_found":
        return (f"Sorry {name}, I couldn't find order {f.get('requested_order_id')} on your account. "
                "Please check the order ID (it looks like ORD-1234) in 'My Orders'.")
    if outcome == "clarify":
        orders = f.get("orders") or []
        if not orders:
            return f"Hi {name}, I couldn't find any orders on your account. Could you share the order ID?"
        listing = "\n".join(f"- {_order_line(x)} - {x['status'].replace('_', ' ')}" for x in orders[:5])
        return f"Sure {name}, which order is this about?\n{listing}\nPlease reply with the order ID."
    if outcome == "order_status":
        st = o.get("status", "").replace("_", " ")
        if o.get("status") == "delivered":
            return f"{sorry}Your order {_order_line(o)} was delivered on {o.get('delivered_date')}."
        if o.get("status") == "cancelled":
            return f"Your order {_order_line(o)} was cancelled."
        msg = f"{sorry}Your order {_order_line(o)} is currently **{st}**"
        if o.get("courier"):
            msg += f" with {o['courier']} (tracking {o.get('tracking_id')})"
        msg += f". Expected delivery: {o.get('expected_date')}."
        if o.get("is_delayed"):
            msg += (" I apologise - this order is running late. I've flagged it to our logistics team "
                    "and you'll get an SMS update within 24 hours.")
        return msg
    photo = f.get("photo_check") or {}
    seen = "Our AI checked your photo and confirmed the damage. " if photo.get("damaged") else ""
    if outcome == "refund_auto_approved":
        return (f"{sorry}{seen}Done! Your refund of {inr(rf.get('amount'))} for {o.get('order_id')} has been approved "
                f"(reference {rf.get('refund_id')}). {rf.get('timeline', '')}")
    if outcome == "refund_pending" and rf.get("review_reason") == "verification":
        return (f"{sorry}{seen}I've raised a refund request of {inr(rf.get('amount'))} for {o.get('order_id')} "
                f"(reference {rf.get('refund_id')}). To keep every account safe, our team does a quick routine check "
                "on some requests. You'll get an update here within 24 hours.")
    if outcome == "refund_pending":
        return (f"{sorry}{seen}I've raised a refund request of {inr(rf.get('amount'))} for {o.get('order_id')} "
                f"(reference {rf.get('refund_id')}). Refunds above {inr(f.get('auto_limit'))} are reviewed by our "
                "team - you'll get an update here within 24 hours.")
    if outcome == "refund_approved_by_human":
        return (f"Good news {name}! Your refund of {inr(rf.get('amount'))} for {o.get('order_id')} has been "
                f"approved by our team (reference {rf.get('refund_id')}). {rf.get('timeline', '')}")
    if outcome == "refund_rejected_by_human":
        note = f" Reviewer note: {rf.get('note')}." if rf.get("note") else ""
        return (f"Hi {name}, after review we're unable to approve the refund for {o.get('order_id')}.{note} "
                "If you believe this is a mistake, reply 'talk to an agent' and a specialist will help.")
    if outcome == "refund_denied":
        return f"{sorry}I'm unable to process a refund for {o.get('order_id')}: {el.get('reason')}"
    if outcome == "cancelled":
        return (f"Your order {_order_line(o)} has been cancelled. "
                f"{'A full refund will be credited within 5-7 business days.' if o.get('payment_method') != 'COD' else 'No payment was taken as this was a Cash on Delivery order.'}")
    if outcome == "cancel_denied":
        return f"Sorry {name}, {el.get('reason')}"
    if outcome == "escalated":
        return (f"{sorry}I've connected your case to a human specialist (ticket {tk.get('ticket_id')}, "
                f"priority {tk.get('priority')}). They will contact you within "
                f"{'2 hours' if tk.get('priority') == 'high' else '24 hours'}.")
    return f"Sorry {name}, I can help with orders, returns, refunds, cancellations and store policies."
