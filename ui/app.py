"""SupportPilot web UI.

    streamlit run ui/app.py            # runs everything in one process (no API needed)

    API_URL=http://localhost:8000 streamlit run ui/app.py
                                       # production-style: UI calls the FastAPI backend
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import HttpBackend, LocalBackend, load_secrets_into_env  # noqa: E402

st.set_page_config(page_title="SupportPilot", page_icon="🛎️", layout="wide")
load_secrets_into_env()

CUSTOMERS = {"C001": "Priya Sharma (Bengaluru)", "C002": "Rahul Verma (Delhi)", "C003": "Ananya Iyer (Chennai)"}
EXAMPLES = {
    "C001": ["Where is my order ORD-1003?", "I want a refund for ORD-1002, size doesn't fit",
             "Refund ORD-1001, the left earbud stopped charging", "mera order ORD-1003 kab aayega?"],
    "C002": ["Return ORD-1004, the rice packet arrived torn and damaged", "Refund ORD-1005 please",
             "Cancel ORD-1006", "How long do UPI refunds take?"],
    "C003": ["Where is ORD-1007? It's late", "Refund ORD-1008",
             "This is the WORST service, I want a manager now!!!", "Show me order ORD-1001"],
}


@st.cache_resource(show_spinner="Starting SupportPilot (indexing policies)...")
def get_backend():
    url = os.getenv("API_URL", "").strip()
    if url:
        return HttpBackend(url, os.getenv("ADMIN_API_KEY", "admin-demo-key"))
    return LocalBackend()


backend = get_backend()
try:
    health = backend.health()
except Exception:
    st.error(f"Cannot reach the API at {os.getenv('API_URL')}. Start it with `uvicorn api:app`, "
             "or unset API_URL to run everything inside this app. (A free Render API can take ~1 minute "
             "to wake up - refresh in a moment.)")
    st.stop()

st.sidebar.title("🛎️ SupportPilot")
st.sidebar.caption(f"LLM: **{health['llm_provider']}** · `{health['model']}` · mode: {backend.mode}")
page = st.sidebar.radio("View", ["💬 Customer chat", "🧑‍💼 Support team dashboard"])

# ================================================================ customer chat
if page.startswith("💬"):
    customer = st.sidebar.selectbox("Logged-in customer", list(CUSTOMERS), format_func=CUSTOMERS.get)
    key = f"thread_{customer}"
    if st.sidebar.button("➕ New conversation"):
        st.session_state.pop(key, None)
    show_steps = st.sidebar.toggle("Show agent steps", value=True)

    with st.sidebar.expander("📦 My orders"):
        for o in backend.orders(customer):
            st.write(f"**{o['order_id']}** · {o['product']} · ₹{o['amount']:,} · {o['status'].replace('_', ' ')}")

    st.title("Shopverse Support")
    st.caption("Fictional store. Try an example or type your own question (English or Hinglish).")
    cols = st.columns(len(EXAMPLES[customer]))
    clicked = None
    for col, ex in zip(cols, EXAMPLES[customer]):
        if col.button(ex, width="stretch"):
            clicked = ex

    thread_id = st.session_state.get(key)
    messages = backend.thread(customer, thread_id) if thread_id else []
    for m in messages:
        with st.chat_message(m["role"], avatar="🧑" if m["role"] == "user" else "🛎️"):
            st.markdown(m["content"])

    prompt = st.chat_input("Type your message...") or clicked
    if prompt:
        with st.chat_message("user", avatar="🧑"):
            st.markdown(prompt)
        with st.chat_message("assistant", avatar="🛎️"):
            status = st.status("Agents working...", expanded=show_steps)
            final = None
            for ev in backend.stream(customer, prompt, thread_id):
                if ev["type"] == "step":
                    status.write(f"**{ev['node']}** · {ev['detail']}")
                elif ev["type"] == "final":
                    final = ev
            status.update(label=f"Done · {final['outcome']} · {final['metrics'].get('latency_ms', 0):.0f} ms",
                          state="complete", expanded=False)
            st.markdown(final["reply"])
            if final.get("citations"):
                with st.expander("📎 Policy sources"):
                    for c in final["citations"]:
                        st.caption(f"[{c['ref']}] {c['source']}: {c['text'][:300]}")
            if final.get("pending_approval"):
                st.info("⏳ This refund is waiting for a human. Open the **Support team dashboard** to approve it, "
                        "then come back here - the decision appears in this chat.")
            if final.get("cache_hit"):
                st.caption("⚡ Answered from semantic cache (no LLM call)")
        st.session_state[key] = final["thread_id"]

# ================================================================ admin dashboard
else:
    st.title("Support team dashboard")
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if password and st.session_state.get("dash_ok") is not True:
        entered = st.text_input("Dashboard password", type="password")
        if entered != password:
            st.info("The support dashboard is for staff. Enter the password set in DASHBOARD_PASSWORD.")
            st.stop()
        st.session_state["dash_ok"] = True
    m = backend.metrics()
    if m.get("conversation_turns"):
        c = st.columns(6)
        c[0].metric("Conversation turns", m["conversation_turns"])
        c[1].metric("Automation rate", f"{m['automation_rate']:.0%}")
        c[2].metric("Escalation rate", f"{m['escalation_rate']:.0%}")
        c[3].metric("Avg latency", f"{m['avg_latency_ms']:.0f} ms")
        c[4].metric("Pending approvals", m["pending_approvals"])
        c[5].metric("LLM cost", f"${m['total_cost_usd']:.4f}")
        a, b, c2 = st.columns(3)
        a.caption("By intent")
        a.bar_chart(m["by_intent"])
        b.caption("By outcome")
        b.bar_chart(m["by_outcome"])
        c2.caption("By language")
        c2.bar_chart(m["by_language"])
    else:
        st.info("No conversations yet - chat as a customer first.")

    st.subheader("⏳ Refunds waiting for approval")
    pending = backend.approvals()
    if not pending:
        st.caption("Nothing to review.")
    reviewer = st.text_input("Your name (reviewer)", value="Support Lead")
    for r in pending:
        with st.container(border=True):
            st.markdown(f"**{r['refund_id']}** · {r['customer_name']} · {r['order_id']} · {r['product']} "
                        f"· **₹{r['amount']:,}** · {r['payment_method']}")
            st.caption(f"Customer's reason: {r['reason']}")
            note = st.text_input("Note to customer (optional)", key=f"note_{r['refund_id']}")
            x, y, _ = st.columns([1, 1, 4])
            for col, decision in ((x, "approve"), (y, "reject")):
                if col.button(decision.title(), key=f"{decision}_{r['refund_id']}",
                              type="primary" if decision == "approve" else "secondary"):
                    res = backend.decide(r["refund_id"], decision, reviewer, note)
                    st.success(f"{res['outcome']}: message posted to the customer's chat.")
                    st.rerun()

    st.subheader("🎫 Open tickets")
    tickets = backend.tickets()
    if tickets:
        st.dataframe([{k: t[k] for k in ("ticket_id", "priority", "customer_name", "order_id", "category", "summary")}
                      for t in tickets], width="stretch", hide_index=True)
    else:
        st.caption("No open tickets.")

    with st.expander("🕸️ Agent workflow graph (Mermaid)"):
        st.code(backend.graph(), language="text")
    if st.button("Reset demo data"):
        backend.reset()
        st.success("Demo data re-seeded.")
