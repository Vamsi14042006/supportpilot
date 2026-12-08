"""MCP (Model Context Protocol) server exposing Shopverse support tools.

Any MCP client - Claude Desktop, Cursor, VS Code, or another agent - can plug into
these tools without custom integration code. Intended for internal support staff.

    python mcp_server.py                     # stdio transport (for desktop clients)
    python mcp_server.py --http              # streamable HTTP on port 8001

Example Claude Desktop config (claude_desktop_config.json):
    {"mcpServers": {"shopverse": {"command": "python", "args": ["/path/to/supportpilot/mcp_server.py"]}}}
"""
from __future__ import annotations

import atexit
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.mcpserver import MCPServer  # noqa: E402  (mcp >= 2.0)

from supportpilot.analyst import ask  # noqa: E402
from supportpilot.insights import returns_report  # noqa: E402
from supportpilot.rto import cod_queue  # noqa: E402
from supportpilot.stores import DEMO_ID, StoreRegistry  # noqa: E402

_registry: StoreRegistry | None = None


def registry() -> StoreRegistry:
    global _registry
    if _registry is None:
        _registry = StoreRegistry()
    return _registry


def service(store: str = DEMO_ID):
    svc = registry().service(store)
    atexit.register(svc.graph.kb.client.close)
    return svc


mcp = MCPServer("sellerpilot", instructions="SellerPilot tools for a small online store's team: policy search, "
                                           "order lookup, refund eligibility, tickets, COD RTO risk, returns "
                                           "insights and read-only business questions. Pass store='shopverse' "
                                           "for the demo store.")


@mcp.tool()
def search_policy(query: str, topic: str | None = None, store: str = DEMO_ID) -> str:
    """Search Shopverse policies (returns, shipping, cancellation, payments, warranty)."""
    passages = service(store).graph.kb.search(query, k=4, topic=topic)
    return "\n\n".join(f"[{p.source}] {p.text}" for p in passages) or "No matching policy."


@mcp.tool()
def get_order(customer_id: str, order_id: str, store: str = DEMO_ID) -> str:
    """Look up an order. Requires the customer id; returns nothing for another customer's order."""
    order = service(store).services.get_order(customer_id, order_id.upper())
    return json.dumps(order, default=str) if order else "Order not found for this customer."


@mcp.tool()
def check_refund_eligibility(customer_id: str, order_id: str, damaged: bool = False, store: str = DEMO_ID) -> str:
    """Apply Shopverse refund rules to an order and explain the decision. Does not issue a refund."""
    svc = service(store).services
    order = svc.get_order(customer_id, order_id.upper())
    if order is None:
        return "Order not found for this customer."
    return json.dumps(svc.check_refund_eligibility(order, damaged))


@mcp.tool()
def create_ticket(customer_id: str, summary: str, priority: str = "medium", order_id: str | None = None, store: str = DEMO_ID) -> str:
    """Open a support ticket for a human specialist. priority: low | medium | high."""
    if priority not in ("low", "medium", "high"):
        return "priority must be low, medium or high"
    return json.dumps(service(store).services.create_ticket(customer_id, summary, priority, order_id, "mcp"))


@mcp.tool()
def support_metrics(store: str = DEMO_ID) -> str:
    """Current support KPIs: automation rate, escalations, latency, cost."""
    return json.dumps(service(store).metrics())


@mcp.tool()
def cod_risk_queue(store: str = DEMO_ID) -> str:
    """COD orders waiting to ship, riskiest first, with reasons and the recommended action."""
    return json.dumps([{k: o[k] for k in ("order_id", "product", "amount", "score", "level", "reasons", "action")}
                       for o in cod_queue(service(store).db)])


@mcp.tool()
def returns_insights(store: str = DEMO_ID) -> str:
    """Return root causes per product with recommended fixes and estimated monthly savings."""
    rep = returns_report(service(store).db, registry().llm)
    return json.dumps({"summary": rep["summary"], "products": [
        {k: p[k] for k in ("product", "return_rate", "top_theme", "examples", "fix", "est_monthly_saving_inr")}
        for p in rep["products"] if p["returns"] and not p["low_sample"]]})


@mcp.tool()
def ask_business_question(question: str, store: str = DEMO_ID) -> str:
    """Answer a question about the store's orders, returns and sales using safe, read-only SQL."""
    out = ask(registry().llm, service(store).db, question)
    return json.dumps(out | {"rows": [list(r) for r in out["rows"]]}, default=str)


if __name__ == "__main__":
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http", port=8001)
    else:
        mcp.run()
