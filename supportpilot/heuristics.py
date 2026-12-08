"""Rule-based triage.

Used (1) by the offline MockLLM and (2) as a fallback when the real LLM fails
or returns invalid JSON twice. Graceful degradation: the bot keeps working,
just less cleverly, instead of returning a 500 error.
"""
from __future__ import annotations

import re

from .schemas import TriageResult, normalise_order_id

_HINGLISH = re.compile(r"\b(mera|meri|mujhe|kab|kahan|kaha|hai|nahi|kyun|paisa|paise|wapas|aayega|"
                       r"kar|karo|chahiye|abhi|bhai|kya)\b", re.I)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_SCRIPTS = [("telugu", r"[ఀ-౿]"), ("tamil", r"[஀-௿]"), ("kannada", r"[ಀ-೿]"),
            ("malayalam", r"[ഀ-ൿ]"), ("bengali", r"[ঀ-৿]")]
_TELUGU_LATIN = re.compile(r"\b(naa|na|naaku|ekkada|eppudu|vastundi|kavali|ledu|undi|cheyyandi|enti|emi)\b", re.I)

_RULES = [  # order matters: first match wins
    ("human_handoff", r"\b(human|real person|agent|manager|supervisor|call me|speak to|talk to)\b"),
    ("cancel_order", r"\b(cancel|cancellation)\b"),
    ("refund_request", r"\b(refund|return|money back|paisa wapas|paise wapas|replace|replacement|"
                       r"damaged|broken|defective|wrong item)\b"),
    ("order_status", r"\b(where|track|tracking|status|deliver|delivery|arrive|shipped|kab aayega|"
                     r"kahan|late|delayed|not received)\b"),
    ("policy_question", r"\b(policy|how (long|many|much|do|can)|what is|can i|do you|is there|"
                        r"charges?|fee|warranty|cod|upi|emi|exchange|window)\b"),
    ("greeting", r"^\s*(hi|hello|hey|namaste|good (morning|evening|afternoon))\b[\s!.]*$"),
]
_ANGRY = r"\b(worst|terrible|pathetic|useless|fraud|scam|cheat|angry|furious|disgusting|ridiculous)\b"
_NEGATIVE = r"\b(not happy|unhappy|disappointed|bad|poor|issue|problem|late|delayed|damaged|broken)\b"
_DAMAGED = r"\b(damaged|broken|defective|torn|leaking|cracked|not working|faulty)\b"


def heuristic_triage(text: str) -> TriageResult:
    low = text.lower()
    intent = next((name for name, pat in _RULES if re.search(pat, low)), "other")
    order_id = normalise_order_id(text)
    if intent == "policy_question" and order_id:
        intent = "order_status"
    # "Is there a delivery charge?" is a policy question, "where is my delivery?" is not
    if intent == "order_status" and not order_id and re.search(_RULES[4][1], low) \
            and not re.search(r"\b(my|mera|meri)\b", low):
        intent = "policy_question"
    if intent == "other" and order_id:
        intent = "order_status"

    angry = bool(re.search(_ANGRY, low)) or text.count("!") >= 3 or \
        (sum(c.isupper() for c in text) > 0.5 * max(1, sum(c.isalpha() for c in text)) and len(text) > 12)
    sentiment = "angry" if angry else "negative" if re.search(_NEGATIVE, low) else "neutral"
    damaged = bool(re.search(_DAMAGED, low))
    reason_match = re.search(r"\b(because|as|since|reason|,)\s+(.{3,80})", text, re.I)
    script = next((lang for lang, pat in _SCRIPTS if re.search(pat, text)), None)
    language = script or ("hindi" if _DEVANAGARI.search(text) else
                          "telugu" if len(_TELUGU_LATIN.findall(low)) >= 2 else
                          "hinglish" if len(_HINGLISH.findall(low)) >= 2 else "english")
    return TriageResult(
        intent=intent, order_id=order_id, damaged=damaged,
        reason="damaged" if damaged else (reason_match.group(2).strip() if reason_match else None),
        sentiment=sentiment,
        urgency="high" if angry or intent == "human_handoff" else "medium" if sentiment == "negative" else "low",
        language=language, summary=text.strip()[:140])
