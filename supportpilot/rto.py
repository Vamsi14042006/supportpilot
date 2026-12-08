"""COD RTO-risk agent: score Cash-on-Delivery orders BEFORE they ship.

In India, COD orders are refused at the doorstep (RTO, "return to origin") several times more
often than prepaid ones, and every RTO costs the seller forward + reverse shipping with zero
revenue. This agent looks at each COD order waiting to ship and explains its risk using the
store's own history:

  * pincode history  - share of past COD orders to this pincode that came back
  * buyer history    - past refused deliveries vs. COD orders happily received
  * address quality  - house/flat number present? only a landmark ("near temple")? valid pincode?
  * order pattern    - first-time buyer, high value, several COD orders at once

and recommends an action (ship / WhatsApp-confirm / ask for prepaid / fix address) plus a
ready-to-send confirmation message. Transparent points, so the seller can trust and tune it.
"""
from __future__ import annotations

import re

from .db import Database
from .llm import BaseLLM

RTO_COST_INR = 145  # forward (~₹60-100) + reverse (~₹50-80) shipping wasted per RTO, mid-points


def pincode_stats(db: Database) -> dict[str, tuple[int, int]]:
    rows = db.query("SELECT pincode, SUM(status='rto') AS rto, COUNT(*) AS n FROM orders WHERE payment_method='COD' "
                    "AND status IN ('rto','delivered') AND pincode IS NOT NULL AND pincode != '' GROUP BY pincode")
    return {r["pincode"]: (r["rto"] or 0, r["n"]) for r in rows}


def store_cod_rto_rate(db: Database) -> float | None:
    r = db.one("SELECT SUM(status='rto') AS rto, COUNT(*) AS n FROM orders WHERE payment_method='COD' "
               "AND status IN ('rto','delivered')")
    return (r["rto"] or 0) / r["n"] if r and r["n"] else None


def address_issues(address: str | None, pincode: str | None) -> list[tuple[int, str]]:
    a = (address or "").strip()
    issues = []
    if not a:
        return [(25, "no delivery address")]
    if not re.search(r"\d", a):
        issues.append((20, "address has no house/flat number"))
    if re.match(r"^(near|opp\.?|opposite|behind|beside)\b", a, re.I):
        issues.append((10, "address is only a landmark"))
    if len(a) < 15:
        issues.append((10, "address is very short"))
    if pincode is not None and not re.fullmatch(r"[1-9]\d{5}", str(pincode).strip()):
        issues.append((20, "missing or invalid pincode"))
    return issues


def assess_cod_order(db: Database, order: dict, pin_stats: dict | None = None) -> dict:
    pin_stats = pin_stats if pin_stats is not None else pincode_stats(db)
    score, reasons = 0, []

    def add(points: int, reason: str) -> None:
        nonlocal score
        score += points
        reasons.append(f"{'+' if points >= 0 else ''}{points}: {reason}")

    rto, n = pin_stats.get(str(order.get("pincode") or ""), (0, 0))
    if n >= 5:
        rate = rto / n
        if rate >= 0.5:
            add(30, f"pincode {order['pincode']}: {rate:.0%} of past COD orders were refused")
        elif rate >= 0.35:
            add(15, f"pincode {order['pincode']}: {rate:.0%} of past COD orders were refused")
        elif rate <= 0.15:
            add(-5, f"pincode {order['pincode']}: reliable area ({rate:.0%} refused)")
    hist = db.one("SELECT SUM(status='rto') AS rto, SUM(status='delivered' AND payment_method='COD') AS ok, "
                  "COUNT(*) AS n FROM orders WHERE customer_id=? AND order_id != ?",
                  (order["customer_id"], order["order_id"]))
    past_rto, past_ok, past_n = hist["rto"] or 0, hist["ok"] or 0, hist["n"] or 0
    if past_rto:
        add(min(40, 25 * past_rto), f"buyer refused {past_rto} earlier deliver{'y' if past_rto == 1 else 'ies'}")
    elif past_ok >= 2:
        add(-20, f"trusted repeat buyer ({past_ok} COD orders received)")
    if past_n == 0:
        add(10, "first-time buyer")
    addr_issues = address_issues(order.get("address"), order.get("pincode"))
    for pts, why in addr_issues:
        add(pts, why)
    amount = int(order["amount"])
    if amount >= 4000:
        add(15, f"high-value COD order (₹{amount:,})")
    elif amount >= 2500:
        add(10, f"high-value COD order (₹{amount:,})")
    open_cod = db.one("SELECT COUNT(*) AS n FROM orders WHERE customer_id=? AND payment_method='COD' AND status IN "
                      "('placed','packed')", (order["customer_id"],))["n"]
    if open_cod >= 2:
        add(15, f"{open_cod} COD orders placed at once")

    score = max(0, min(100, score))
    level = "high" if score >= 60 else "medium" if score >= 35 else "low"
    weak_address = bool(addr_issues)
    if level == "high":
        action = "Hold. Call or WhatsApp to confirm before dispatch, and offer a small discount to pay by UPI"
    elif level == "medium":
        action = "Send a WhatsApp confirmation and ship after the buyer replies YES"
    else:
        action = "Ship normally"
    if weak_address and level != "low":
        action += ". Ask for the full address with house number and landmark"
    p_rto = min(0.9, 0.05 + score / 110)
    return {"order_id": order["order_id"], "customer_id": order["customer_id"], "product": order["product"],
            "amount": amount, "address": order.get("address"), "pincode": order.get("pincode"),
            "score": score, "level": level, "reasons": reasons or ["no risk signals"], "action": action,
            "weak_address": weak_address,
            "p_rto": round(p_rto, 2), "expected_loss_inr": round(p_rto * RTO_COST_INR)}


def cod_queue(db: Database) -> list[dict]:
    """All COD orders waiting to ship, riskiest first."""
    stats = pincode_stats(db)
    orders = db.query("SELECT o.*, c.name AS customer_name, c.city, c.phone FROM orders o LEFT JOIN customers c USING "
                      "(customer_id) WHERE o.payment_method='COD' AND o.status IN ('placed','packed')")
    out = []
    for o in orders:
        r = assess_cod_order(db, o, stats)
        out.append(r | {"customer_name": o.get("customer_name"), "city": o.get("city"), "status": o["status"],
                        "phone": o.get("phone")})
    return sorted(out, key=lambda r: -r["score"])


def confirmation_message(llm: BaseLLM, risk: dict, store_name: str, language: str = "english") -> str:
    """A short WhatsApp message asking the buyer to confirm (and nudging to prepaid)."""
    first = (risk.get("customer_name") or "there").split()[0]
    ask_addr = bool(risk.get("weak_address"))
    if not llm.offline:
        try:
            prompt = (f"Write a short, friendly WhatsApp message (max 60 words) in {language} from the online store "
                      f"'{store_name}' to {first}, asking them to reply YES to confirm Cash on Delivery order "
                      f"{risk['order_id']} for {risk['product']} (₹{risk['amount']:,}). Offer 5% off if they pay now "
                      f"by UPI.{' Ask for their full address with house number and a landmark.' if ask_addr else ''} "
                      "No markdown. Keep the order id and amount exactly as given.")
            text = (llm.chat([{"role": "system", "content": "ROLE: messenger"}, {"role": "user", "content": prompt}],
                             label="cod_message").content or "").strip()
            if risk["order_id"] in text:
                return text
        except Exception:
            pass
    msg = (f"Hi {first}! Thanks for ordering {risk['product']} (₹{risk['amount']:,}) from {store_name}. "
           f"Please reply YES to confirm your Cash on Delivery order {risk['order_id']}. "
           "Pay now by UPI and get 5% off! 🎁")
    if ask_addr:
        msg += " Also, please share your full address with house number and a nearby landmark."
    if language in ("hindi", "hinglish"):
        msg += (f"\n\nनमस्ते {first}! {store_name} से ऑर्डर करने के लिए धन्यवाद। अपने कैश ऑन डिलीवरी ऑर्डर "
                f"{risk['order_id']} (₹{risk['amount']:,}) की पुष्टि के लिए YES लिखें। UPI से अभी भुगतान करें और 5% छूट पाएं।")
    return msg


def whatsapp_link(phone: str | None, text: str) -> str | None:
    """Click-to-chat link that opens WhatsApp with the message ready to send (no Business API needed)."""
    from urllib.parse import quote
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if not 11 <= len(digits) <= 15:
        return None
    return f"https://wa.me/{digits}?text={quote(text)}"
