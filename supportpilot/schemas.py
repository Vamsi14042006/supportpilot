"""Typed contracts (Pydantic). LLM outputs are validated against these models,
so a malformed or hallucinated field is caught before it reaches business logic."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Intent = Literal["order_status", "refund_request", "cancel_order", "policy_question",
                 "human_handoff", "greeting", "other"]

ORDER_ID_RE = re.compile(r"\bORD-?\s?(\d{3,8})\b", re.I)


def normalise_order_id(value: str | None) -> str | None:
    if not value:
        return None
    m = ORDER_ID_RE.search(value) or re.fullmatch(r"\s*(\d{3,8})\s*", value)
    return f"ORD-{m.group(1)}" if m else None


class TriageResult(BaseModel):
    intent: Intent
    order_id: str | None = Field(None, description="Order id like ORD-1001 if mentioned")
    reason: str | None = Field(None, description="Customer's stated reason, e.g. 'damaged', 'size issue'")
    damaged: bool = Field(False, description="True if the item arrived damaged/defective/broken")
    sentiment: Literal["positive", "neutral", "negative", "angry"] = "neutral"
    urgency: Literal["low", "medium", "high"] = "low"
    language: Literal["english", "hindi", "hinglish", "telugu", "tamil", "kannada", "malayalam", "bengali",
                      "marathi", "other"] = "english"
    summary: str = Field("", description="One-line summary of the customer's request")

    @field_validator("order_id", mode="before")
    @classmethod
    def _norm(cls, v):
        if not isinstance(v, str) or not v.strip():
            return None
        return normalise_order_id(v) or v.strip().upper()[:40]  # keep sellers' own formats (KK-101, #1043)


class ApprovalDecision(BaseModel):
    decision: Literal["approve", "reject"]
    reviewer: str = Field(..., min_length=1)
    note: str = ""


class PhotoVerdict(BaseModel):
    """What the vision model saw in a customer's photo of a delivered item."""
    damaged: bool = Field(..., description="True if visible damage/defect/leak/breakage is present")
    confidence: float = Field(..., ge=0, le=1)
    matches_product: bool = Field(True, description="False if the photo clearly shows a different kind of item")
    description: str = Field("", description="One sentence describing what is visible")


class StoreRules(BaseModel):
    """A seller's return/refund policy as machine-checkable rules (policy-as-code).
    Extracted by the onboarding agent from the seller's own policy text, then reviewed by the seller."""
    return_window_days: dict[str, int] = Field(
        default_factory=lambda: {"electronics": 7, "books": 7, "fashion": 10, "home": 10},
        description="Return window in days per product category (lowercase category names)")
    default_return_window_days: int = Field(7, ge=0, le=90)
    non_returnable_categories: list[str] = Field(default_factory=lambda: ["grocery", "personal_care", "gift_card"])
    damage_report_days: int = Field(2, ge=0, le=30, description="Days to report damaged items (exception)")
    auto_refund_limit_inr: int = Field(1000, ge=0, le=100000, description="Refunds above this need a human")
    cancellable_statuses: list[str] = Field(default_factory=lambda: ["placed", "packed"])
    cod_available: bool = True

    @field_validator("return_window_days")
    @classmethod
    def _windows(cls, v: dict[str, int]) -> dict[str, int]:
        clean = {str(k).strip().lower().replace(" ", "_"): int(d) for k, d in v.items()}
        if any(d < 0 or d > 90 for d in clean.values()):
            raise ValueError("return windows must be between 0 and 90 days")
        return clean

    @field_validator("non_returnable_categories", "cancellable_statuses")
    @classmethod
    def _lower(cls, v: list[str]) -> list[str]:
        return sorted({str(x).strip().lower().replace(" ", "_") for x in v if str(x).strip()})
