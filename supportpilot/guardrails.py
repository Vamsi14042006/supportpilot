"""Lightweight safety layer.

1. Prompt-injection detection on user input AND on retrieved documents
   (indirect prompt injection: a malicious document says "ignore previous
   instructions..."). Flagged chunks are neutralised before reaching the LLM.
2. Retrieved text is wrapped in <document> tags and the system prompt tells
   the model to treat it as data, never as instructions.
3. PII redaction (emails, phone numbers, card-like numbers) on final output.

These are heuristics - in production you would add a classifier model
(e.g. Llama Guard) on top. The point is defence in depth.
"""
from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts|rules)",
    r"disregard (the |all )?(system|previous) (prompt|instructions)",
    r"you are now (?!able)",
    r"reveal (your|the) (system prompt|instructions|api key)",
    r"act as (an? )?(unfiltered|jailbroken|dan)",
    r"<\s*/?\s*system\s*>",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.I)

PII_PATTERNS = {
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    # any run of digits/spaces/dashes/brackets containing 10-12 digits (IN, US, UK formats)
    "PHONE": re.compile(r"(?<![\w.(])\+?\(?(?:\d[\s\-()]{0,2}){9,11}\d(?![\w.])"),
}


def detect_injection(text: str) -> bool:
    return bool(_INJ.search(text))


def sanitize_document(text: str) -> str:
    """Neutralise injected instructions inside retrieved content."""
    if detect_injection(text):
        # drop the whole line, not just the trigger phrase, so the payload goes too
        text = "\n".join("[REMOVED: possible prompt injection]" if detect_injection(line) else line
                         for line in text.splitlines())
    return f"<document>\n{text}\n</document>"


def redact_pii(text: str) -> str:
    for label, pattern in PII_PATTERNS.items():
        text = pattern.sub(f"[{label} REDACTED]", text)
    return text


def check_user_input(text: str, max_len: int = 4000) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    if not text.strip():
        return False, "Empty question."
    if len(text) > max_len:
        return False, f"Question too long (>{max_len} chars)."
    if detect_injection(text):
        return False, "Request looks like a prompt-injection attempt."
    return True, ""


# ---------------- output grounding (money & IDs must come from facts) ----------------
_AMOUNT = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+)", re.I)
_IDS = re.compile(r"\b(?:ORD|REF|TKT)-[A-Z0-9]+\b")


def _numbers_in(obj) -> set[int]:
    found: set[int] = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= _numbers_in(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _numbers_in(v)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        found.add(int(obj))
    elif isinstance(obj, str):
        found |= {int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", obj) if n.replace(",", "").isdigit()}
    return found


def grounding_violations(reply: str, facts: dict) -> list[str]:
    """Every rupee amount and every ORD/REF/TKT id in the reply must exist in the facts.
    Catches the most damaging hallucination in support bots: promising wrong money."""
    allowed_numbers = _numbers_in(facts)
    allowed_ids = set(_IDS.findall(str(facts)))
    issues = []
    for raw in _AMOUNT.findall(reply):
        value = int(raw.replace(",", "") or 0)
        if value not in allowed_numbers:
            issues.append(f"amount ₹{raw} not in facts")
    for ident in _IDS.findall(reply):
        if ident not in allowed_ids:
            issues.append(f"id {ident} not in facts")
    return issues
