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

from supportpilot.support import SupportService  # noqa: E402

_service: SupportService | None = None


def service() -> SupportService:
    global _service
    if _service is None:
        _service = SupportService.create(memory_vectors=True)  # can run alongside the API
        atexit.register(_service.graph.kb.client.close)
    return _service


mcp = MCPServer("shopverse-support", instructions="Tools for Shopverse customer support staff: policy "
                                                  "search, order lookup, refund eligibility and tickets.")


@mcp.tool()
def search_policy(query: str, topic: str | None = None) -> str:
    """Search Shopverse policies (returns, shipping, cancellation, payments, warranty)."""
    passages = service().graph.kb.search(query, k=4, topic=topic)
    return "\n\n".join(f"[{p.source}] {p.text}" for p in passages) or "No matching policy."


@mcp.tool()
def get_order(customer_id: str, order_id: str) -> str:
    """Look up an order. Requires the customer id; returns nothing for another customer's order."""
    order = service().services.get_order(customer_id, order_id.upper())
    return json.dumps(order, default=str) if order else "Order not found for this customer."


@mcp.tool()
def check_refund_eligibility(customer_id: str, order_id: str, damaged: bool = False) -> str:
    """Apply Shopverse refund rules to an order and explain the decision. Does not issue a refund."""
    svc = service().services
    order = svc.get_order(customer_id, order_id.upper())
    if order is None:
        return "Order not found for this customer."
    return json.dumps(svc.check_refund_eligibility(order, damaged))


@mcp.tool()
def create_ticket(customer_id: str, summary: str, priority: str = "medium", order_id: str | None = None) -> str:
    """Open a support ticket for a human specialist. priority: low | medium | high."""
    if priority not in ("low", "medium", "high"):
        return "priority must be low, medium or high"
    return json.dumps(service().services.create_ticket(customer_id, summary, priority, order_id, "mcp"))


@mcp.tool()
def support_metrics() -> str:
    """Current support KPIs: automation rate, escalations, latency, cost."""
    return json.dumps(service().metrics())


if __name__ == "__main__":
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http", port=8001)
    else:
        mcp.run()
