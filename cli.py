"""Command-line interface (works without the API server).

    python cli.py chat --customer C001          # chat as a customer
    python cli.py approvals                     # list refunds waiting for a human
    python cli.py approve REF-ABC123 --reviewer Neha [--reject --note "reason"]
    python cli.py metrics | tickets | graph | reset
    python cli.py cod-risk                      # COD orders to ship, riskiest first
    python cli.py insights                      # return root causes + fixes
    python cli.py ask "Which products are returned the most?"
    Add --store <id> to any command (default: the shopverse demo store).
"""
from __future__ import annotations

import argparse
import json
import sys

from supportpilot.config import settings
from supportpilot.schemas import ApprovalDecision
from supportpilot.stores import DEMO_ID, StoreRegistry


def main() -> None:
    p = argparse.ArgumentParser(description="SellerPilot CLI")
    p.add_argument("--store", default=DEMO_ID, help="store id (see the web app or GET /stores)")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chat")
    c.add_argument("--customer", default="C001", help="C001 (Priya), C002 (Rahul), C003 (Ananya)")
    c.add_argument("--trace", action="store_true")
    a = sub.add_parser("approve")
    a.add_argument("refund_id")
    a.add_argument("--reviewer", required=True)
    a.add_argument("--reject", action="store_true")
    a.add_argument("--note", default="")
    for name in ("approvals", "tickets", "metrics", "graph", "reset", "cod-risk", "insights"):
        sub.add_parser(name)
    q = sub.add_parser("ask")
    q.add_argument("question")
    args = p.parse_args()

    print(f"[LLM: {settings.llm_provider} | embeddings: {settings.embedding_provider}]", file=sys.stderr)
    reg = StoreRegistry()
    svc = reg.service(args.store)

    if args.cmd == "chat":
        customer = svc.services.get_customer(args.customer)
        print(f"Chatting as {customer['name']} ({args.customer}). Orders: "
              f"{', '.join(o['order_id'] for o in svc.services.list_orders(args.customer))}. Type 'exit' to quit.")
        thread = None
        while True:
            try:
                msg = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if msg.lower() in ("exit", "quit"):
                break
            if not msg:
                continue
            for ev in svc.stream(args.customer, msg, thread):
                if ev["type"] == "step":
                    print(f"   · {ev['node']:<16} {ev['detail']}")
                elif ev["type"] == "final":
                    thread = ev["thread_id"]
                    print(f"\nBot: {ev['reply']}")
                    m = ev["metrics"]
                    if m:
                        print(f"   [{ev['outcome']} | {m['latency_ms']} ms | {m['llm_calls']} LLM calls | "
                              f"{m['prompt_tokens'] + m['completion_tokens']} tokens"
                              f"{' | CACHE HIT' if ev['cache_hit'] else ''}]")
                    if ev.get("pending_approval"):
                        print(f"   >> Waiting for human approval. Run: python cli.py approve "
                              f"{ev['refund']['refund_id']} --reviewer YourName")
                    if args.trace:
                        for s in ev["trace"]:
                            print(f"      {s['kind']:<9} {s['name']:<26} {s['latency_ms']} ms")
    elif args.cmd == "approve":
        decision = ApprovalDecision(decision="reject" if args.reject else "approve", reviewer=args.reviewer,
                                    note=args.note)
        try:
            result = svc.resume_refund(args.refund_id, decision)
        except (KeyError, ValueError) as err:
            sys.exit(f"Cannot decide {args.refund_id}: {err}")
        print(f"{result['outcome']}\nMessage posted to the customer's chat: {result['reply']}")
    elif args.cmd == "approvals":
        print(json.dumps(svc.services.pending_refunds(), indent=2) or "none")
    elif args.cmd == "tickets":
        print(json.dumps(svc.services.list_tickets(), indent=2))
    elif args.cmd == "metrics":
        print(json.dumps(svc.metrics(), indent=2))
    elif args.cmd == "graph":
        print(svc.graph.mermaid())
    elif args.cmd == "cod-risk":
        from supportpilot.rto import cod_queue
        for o in cod_queue(svc.db):
            print(f"{o['order_id']:<10} ₹{o['amount']:>6,}  {o['level'].upper():<6} {o['score']:>3}/100  {o['action']}")
            for r in o["reasons"]:
                print(f"{'':12}- {r}")
    elif args.cmd == "insights":
        from supportpilot.insights import returns_report
        rep = returns_report(svc.db, reg.llm)
        print(json.dumps(rep["summary"], indent=2))
        for prod in [x for x in rep["products"] if x["returns"] and not x["low_sample"]][:8]:
            print(f"\n{prod['product']}: {prod['return_rate']:.0%} returned, mostly {prod['top_theme']} "
                  f"(save ~₹{prod['est_monthly_saving_inr']:,}/month)\n  Fix: {prod['fix']}")
    elif args.cmd == "ask":
        from supportpilot.analyst import ask
        out = ask(reg.llm, svc.db, args.question)
        print(out["answer"])
        if out["sql"]:
            print(f"\nSQL: {out['sql']}")
        for row in out["rows"][:15]:
            print("  ", row)
    elif args.cmd == "reset":
        svc.db.seed()
        print("Demo data re-seeded.")
    svc.graph.kb.client.close()


if __name__ == "__main__":
    main()
