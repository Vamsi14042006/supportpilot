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
        return normalise_order_id(v) if isinstance(v, str) else None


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
