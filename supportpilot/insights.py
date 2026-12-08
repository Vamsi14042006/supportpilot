"""Returns root-cause analyst ("voice of the customer").

Small sellers see refunds one at a time and never the pattern behind them. This agent reads
every return reason and complaint, groups them into root causes per product (size/fit,
defects, transit damage, not as described, ...), and turns each into a concrete fix with
an estimated ₹ saving, e.g.:

    Running Shoes: 18 of 64 delivered came back (28%), 61% say "runs small"
    -> Add a measured size chart + "order one size up" note. Est. saving ₹4,100/month.

Classification uses the LLM in one batched structured call when available (handles Hinglish,
typos, any wording) and falls back to keyword rules offline.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from pydantic import BaseModel, Field

from .db import Database
from .llm import BaseLLM
from .rto import RTO_COST_INR

THEMES = {
    "size_fit": ("Size / fit", r"size|fit|tight|small|large|loose|big|chhota|bada"),
    "quality_defect": ("Defect / quality", r"defect|not working|stopped|broken|faulty|no sound|charg|battery|"
                                           r"disconnect|stitch|torn seam|quality|noisy|missing pages|pages missing|"
                                           r"one side|side not"),
    "damaged_in_transit": ("Damaged in transit", r"damag|arrived torn|packet|leak|crush|dent|bag was|on arrival|"
                                                 r"broken on arrival"),
    "not_as_described": ("Not as described", r"colour|color|different|not as described|photo|faded|fake|bleed"),
    "changed_mind": ("Changed mind", r"changed? (my )?mind|don.?t want|no longer|ordered by mistake|not needed"),
    "late_delivery": ("Late delivery", r"late|delay|took too long"),
}
# theme -> (fix, expected share of those returns the fix prevents)
FIXES = {
    "size_fit": ("Add a size chart with real body measurements, a clear 'runs small, order one size up' note, and a "
                 "fit question at checkout. Offer an exchange for a different size instead of a refund.", 0.40),
    "quality_defect": ("Quality-check the current batch before dispatch, and raise the defect rate with your supplier "
                       "(or switch suppliers). Add a 'test before packing' step for this product.", 0.50),
    "damaged_in_transit": ("Upgrade packaging (double box, shrink-wrap or bubble wrap) and compare courier "
                           "damage rates on the affected routes.", 0.60),
    "not_as_described": ("Re-shoot product photos in natural daylight, state the exact colour and fabric, and add "
                         "care/wash instructions to the listing.", 0.50),
    "changed_mind": ("Offer instant exchange or store credit (plus a small bonus) before the refund step.", 0.25),
    "late_delivery": ("Show a realistic delivery date and switch courier on slow pincodes.", 0.30),
    "other": ("Read these returns manually; they don't fit a common pattern yet.", 0.10),
}
REVERSE_SHIPPING_INR = 65
MIN_SAMPLE = 5  # delivered orders needed before a product's return rate is trusted


class _Labels(BaseModel):
    labels: dict[str, str] = Field(..., description="reason text -> one theme key")


def keyword_theme(reason: str) -> str:
    low = (reason or "").lower()
    for key in ("damaged_in_transit", "size_fit", "not_as_described", "quality_defect", "changed_mind",
                "late_delivery"):
        if re.search(THEMES[key][1], low):
            return key
    return "other"


def classify_reasons(llm: BaseLLM | None, reasons: list[str]) -> dict[str, str]:
    unique = sorted({r for r in reasons if r})
    labels = {r: keyword_theme(r) for r in unique}
    if llm is not None and not llm.offline and unique:
        try:
            keys = ", ".join(list(THEMES) + ["other"])
            out = llm.structured(_Labels, f"ROLE: classifier\nLabel each customer return reason with exactly one "
                                          f"theme key from: {keys}. Reasons may be Hinglish or have typos.",
                                 "\n".join(f"- {r}" for r in unique[:200]), label="return_themes")
            labels.update({r: t for r, t in out.labels.items() if r in labels and t in FIXES})
        except Exception:
            pass  # keep keyword labels
    return labels


def returns_report(db: Database, llm: BaseLLM | None = None, days: int = 180, today: date | None = None) -> dict:
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    sales = db.query("SELECT product, category, COUNT(*) AS orders, SUM(status='delivered') AS delivered, "
                     "SUM(status='rto') AS rto, SUM(payment_method='COD' AND status IN ('rto','delivered')) AS cod, "
                     "AVG(amount) AS price FROM orders WHERE order_date >= ? GROUP BY product, category", (since,))
    returns = db.query("SELECT o.product, r.reason, r.amount, r.created_at FROM refunds r JOIN orders o USING(order_id) "
                       "WHERE r.status='approved' AND o.order_date >= ?", (since,))
    labels = classify_reasons(llm, [r["reason"] for r in returns])
    by_product: dict[str, list[dict]] = defaultdict(list)
    for r in returns:
        by_product[r["product"]].append(r | {"theme": labels.get(r["reason"], "other")})

    months = max(1.0, days / 30)
    products = []
    for s in sales:
        rets = by_product.get(s["product"], [])
        delivered = s["delivered"] or 0
        themes = Counter(r["theme"] for r in rets)
        top, top_n = (themes.most_common(1)[0] if themes else ("other", 0))
        refunded = sum(int(r["amount"] or 0) for r in rets)
        rto_loss = (s["rto"] or 0) * RTO_COST_INR
        fix, prevent = FIXES[top]
        saving = round(((refunded + REVERSE_SHIPPING_INR * len(rets)) * (top_n / max(1, len(rets))) * prevent) / months)
        products.append({
            "product": s["product"], "category": s["category"], "orders": s["orders"], "delivered": delivered,
            "returns": len(rets), "return_rate": round(len(rets) / delivered, 3) if delivered else 0.0,
            "rto": s["rto"] or 0, "cod_rto_rate": round((s["rto"] or 0) / s["cod"], 3) if s["cod"] else 0.0,
            "refunded_inr": refunded, "rto_loss_inr": rto_loss, "money_lost_inr": refunded + rto_loss,
            "themes": {THEMES.get(k, ("Other",))[0]: v for k, v in themes.most_common()},
            "top_theme": THEMES.get(top, ("Other",))[0] if rets else None, "top_theme_key": top if rets else None,
            "top_share": round(top_n / len(rets), 2) if rets else 0.0,
            "examples": [r["reason"] for r in rets if r["theme"] == top][:3],
            "fix": fix if rets else None, "est_monthly_saving_inr": saving if rets else 0,
            "low_sample": delivered < MIN_SAMPLE,  # too few sales to trust the percentages yet
        })
    products.sort(key=lambda p: (p["low_sample"], -p["est_monthly_saving_inr"], -p["returns"]))
    total_ret = sum(p["returns"] for p in products)
    total_del = sum(p["delivered"] for p in products)
    theme_totals = Counter()
    for p in products:
        theme_totals.update(p["themes"])
    return {"days": days, "products": products,
            "summary": {"returns": total_ret, "return_rate": round(total_ret / total_del, 3) if total_del else 0.0,
                        "refunded_inr": sum(p["refunded_inr"] for p in products),
                        "rto_orders": sum(p["rto"] for p in products),
                        "rto_loss_inr": sum(p["rto_loss_inr"] for p in products),
                        "top_themes": dict(theme_totals.most_common()),
                        "est_monthly_saving_inr": sum(p["est_monthly_saving_inr"] for p in products
                                                      if not p["low_sample"]),
                        "classified_by": "ai" if llm is not None and not llm.offline else "keywords"}}


def draft_listing_fix(llm: BaseLLM | None, product: dict) -> str:
    """Seller-ready text to paste into the product listing, addressing the top return reason."""
    if not product.get("top_theme_key"):
        return "No returns yet for this product."
    examples = "; ".join(product["examples"])
    if llm is not None and not llm.offline:
        try:
            prompt = (f"Product: {product['product']} ({product['category']}). {product['returns']} returns, "
                      f"{product['top_share']:.0%} because of '{product['top_theme']}'. Customer words: {examples}. "
                      "Write the exact text the seller should add to the product listing to prevent these returns "
                      "(max 70 words, bullet points allowed, no false claims, Indian English).")
            text = (llm.chat([{"role": "system", "content": "ROLE: copywriter"}, {"role": "user", "content": prompt}],
                             label="listing_fix").content or "").strip()
            if text:
                return text
        except Exception:
            pass
    templates = {
        "size_fit": f"📏 Fit note: {product['product']} runs about one size small. If you are between sizes, please "
                    "order one size up. Check the size chart (measured in inches/cm) before ordering. Easy size "
                    "exchange available.",
        "not_as_described": "🎨 Colour note: actual colour may look slightly different on screens. Photos taken in "
                            "natural daylight. Wash separately in cold water for the first wash.",
        "quality_defect": "✅ Every unit is now tested before dispatch. Covered by a 7-day replacement guarantee.",
        "damaged_in_transit": "📦 Now shipped in reinforced double packaging. Report any transit damage within "
                              "48 hours with a photo for an instant replacement.",
        "changed_mind": "🔁 Not sure? Choose an instant exchange or store credit instead of waiting for a refund.",
    }
    return templates.get(product["top_theme_key"], "Review recent returns for this product.")
