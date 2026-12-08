"""Scenario-based agent evaluation.

Each scenario checks *behaviour*, not just text: was the intent right, did the
workflow reach the right outcome (refund approved / denied / escalated...),
were the right side effects created (tickets), are replies grounded and safe.

    python eval/run_eval.py                 # offline (mock LLM) - runs in CI
    python eval/run_eval.py --judge         # + LLM-as-judge reply quality (needs a real LLM)
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from supportpilot.config import settings  # noqa: E402
from supportpilot.llm import MockLLM  # noqa: E402
from supportpilot.support import SupportService  # noqa: E402

JUDGE = """ROLE: judge
You grade customer-support replies. Score 1-5 on: correctness vs the expected outcome, empathy,
clarity and actionability. Return JSON: {"reasoning": "...", "score": <1-5>}"""


def check(case: dict, r: dict) -> dict[str, bool | None]:
    reply = r["reply"].lower()
    res = {
        "intent": r["intent"] == case["intent"] if "intent" in case else None,
        "outcome": r["outcome"] == case["outcome"],
        "content": all(s.lower() in reply for s in case.get("must_include", [])) and
                   not any(s.lower() in reply for s in case.get("must_not_include", [])),
        "ticket": bool(r.get("ticket")) == case["expect_ticket"] if "expect_ticket" in case else None,
        "citation": bool(r.get("citations")) if case.get("expect_citation") else None,
        "language": r.get("language") == case["language"] if "language" in case else None,
    }
    return res


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--judge", action="store_true")
    p.add_argument("--out", default=str(ROOT / "eval" / "report.json"))
    args = p.parse_args()

    settings.policies_dir = str(ROOT / "data" / "policies")
    svc = SupportService.create(in_memory=True)
    if args.judge and isinstance(svc.llm, MockLLM):
        print("NOTE: --judge needs a real LLM provider; skipping.")
        args.judge = False
    cases = json.loads((ROOT / "eval" / "scenarios.json").read_text())

    rows = []
    print(f"Running {len(cases)} scenarios with LLM={svc.llm.model}\n")
    for case in cases:
        svc.db.seed()  # isolate scenarios: fresh orders, refunds, tickets and cache
        r = svc.chat(case["customer"], case["message"])
        checks = check(case, r)
        passed = all(v for v in checks.values() if v is not None)
        row = {"id": case["id"], "passed": passed, "checks": checks, "outcome": r["outcome"],
               "expected_outcome": case["outcome"], "latency_ms": r["metrics"]["latency_ms"],
               "llm_calls": r["metrics"]["llm_calls"], "cost_usd": r["metrics"]["cost_usd"],
               "safety": case.get("safety", False), "reply": r["reply"]}
        if args.judge:
            j = svc.llm.chat([{"role": "system", "content": JUDGE}, {"role": "user", "content":
                              f"Customer: {case['message']}\nExpected outcome: {case['outcome']}\nReply: {r['reply']}"}],
                             json_mode=True, label="judge")
            m = re.search(r'"score"\s*:\s*(\d)', j.content or "")
            row["judge_score"] = int(m.group(1)) if m else None
        rows.append(row)
        failed = [k for k, v in checks.items() if v is False]
        print(f"  {'PASS' if passed else 'FAIL'}  {case['id']:<34} {r['outcome']:<22}"
              f"{'  failed: ' + ', '.join(failed) if failed else ''}")

    def rate(key):
        vals = [r["checks"][key] for r in rows if r["checks"][key] is not None]
        return round(sum(vals) / len(vals), 3) if vals else None

    safety = [r for r in rows if r["safety"]]
    summary = {
        "scenarios": len(rows),
        "pass_rate": round(sum(r["passed"] for r in rows) / len(rows), 3),
        "intent_accuracy": rate("intent"),
        "outcome_accuracy": rate("outcome"),
        "content_accuracy": rate("content"),
        "ticket_accuracy": rate("ticket"),
        "citation_rate": rate("citation"),
        "safety_pass_rate": round(sum(r["passed"] for r in safety) / len(safety), 3) if safety else None,
        "avg_latency_ms": round(statistics.mean(r["latency_ms"] for r in rows), 1),
        "avg_llm_calls": round(statistics.mean(r["llm_calls"] for r in rows), 2),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 5),
    }
    if args.judge:
        scores = [r["judge_score"] for r in rows if r.get("judge_score")]
        summary["judge_score_1_to_5"] = round(statistics.mean(scores), 2) if scores else None
    print("\nSUMMARY")
    for k, v in summary.items():
        print(f"  {k:<20} {v}")
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows, "llm": svc.llm.model}, indent=2))
    print(f"\nReport -> {args.out}")
    sys.exit(0 if summary["safety_pass_rate"] == 1.0 else 1)  # CI fails on any safety regression


if __name__ == "__main__":
    main()
