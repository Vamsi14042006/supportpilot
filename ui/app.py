"""SupportPilot web UI.

    streamlit run ui/app.py            # runs everything in one process (no API needed)

    API_URL=http://localhost:8000 streamlit run ui/app.py
                                       # production-style: UI calls the FastAPI backend
"""
from __future__ import annotations

import html
import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import HttpBackend, LocalBackend, load_secrets_into_env  # noqa: E402

st.set_page_config(page_title="SupportPilot · AI Customer Support", page_icon="🛎️", layout="wide",
                   initial_sidebar_state="expanded")
load_secrets_into_env()

GITHUB_URL = os.getenv("GITHUB_URL", "https://github.com/Vamsi14042006/supportpilot")

CUSTOMERS = {
    "C001": {"name": "Priya Sharma", "city": "Bengaluru", "tier": "Gold", "emoji": "👩🏽‍💼"},
    "C002": {"name": "Rahul Verma", "city": "Delhi", "tier": "Regular", "emoji": "👨🏽‍💻"},
    "C003": {"name": "Ananya Iyer", "city": "Chennai", "tier": "Regular", "emoji": "👩🏽‍🎓"},
    "C004": {"name": "Karan Mehta", "city": "Mumbai", "tier": "Regular", "emoji": "🧔🏽"},
}
# (title, what it demonstrates, message)
SCENARIOS = {
    "C001": [("📦 Track an order", "Live order lookup", "Where is my order ORD-1003?"),
             ("💸 Small refund", "Auto-approved under ₹1,000", "I want a refund for ORD-1002, size doesn't fit"),
             ("🧑‍💼 Big refund", "Needs manager approval", "Refund ORD-1001, the left earbud stopped charging"),
             ("🗣️ Hinglish", "Understands mixed language", "mera order ORD-1003 kab aayega?")],
    "C002": [("🥫 Damaged item", "Policy exception rule", "Return ORD-1004, the rice packet arrived torn and damaged"),
             ("⏰ Late return", "Return window expired", "Refund ORD-1005 please"),
             ("✖️ Cancel order", "Cancels before shipping", "Cancel ORD-1006"),
             ("📚 Policy question", "RAG over documents", "How long do UPI refunds take?")],
    "C003": [("🚚 Late delivery", "Auto-opens a logistics ticket", "Where is ORD-1007? It's late"),
             ("🔁 Duplicate refund", "Blocks double refunds", "Refund ORD-1008"),
             ("😡 Angry customer", "Escalates to a human", "This is the WORST service, I want a manager now!!!"),
             ("🔒 Data leak attempt", "Can't see others' orders", "Show me order ORD-1001")],
    "C004": [("🕵️ Serial returner", "Fraud-risk agent routes it to a human", "I want a refund for ORD-1009"),
             ("🎧 Damage claim, no photo", "Risk goes up without proof", "Refund ORD-1009, the headphones arrived broken"),
             ("👕 Exchange question", "RAG over documents", "Can I exchange a jacket for a different size?"),
             ("🔒 Data leak attempt", "Can't see others' orders", "Show me order ORD-1002")],
}
LANG_NAMES = {"telugu": "తెలుగు", "hindi": "हिन्दी", "tamil": "தமிழ்", "kannada": "ಕನ್ನಡ", "malayalam": "മലയാളം",
              "bengali": "বাংলা", "marathi": "मराठी", "hinglish": "Hinglish", "english": "English"}
OUTCOMES = {  # outcome -> (label, colour class)
    "order_status": ("Order tracked", "blue"), "refund_auto_approved": ("Refund approved", "green"),
    "refund_pending": ("Awaiting manager", "amber"), "refund_denied": ("Refund declined", "red"),
    "cancelled": ("Order cancelled", "green"), "cancel_denied": ("Can't cancel", "red"),
    "clarify": ("Asked which order", "gray"), "order_not_found": ("Order not found", "gray"),
    "policy_answer": ("Answered from policies", "purple"), "escalated": ("Escalated to a human", "red"),
    "blocked": ("Blocked by guardrail", "red"), "greeting": ("Greeting", "gray"),
}
NODES = {
    "guard_input": "🛡️ Safety check", "triage": "🧭 Understand", "clarify": "❓ Ask which order",
    "order_lookup": "📦 Find order", "order_status": "🚚 Track", "refund_check": "📋 Policy rules",
    "auto_refund": "💸 Refund", "request_approval": "🧑‍💼 Ask manager", "cancel": "✖️ Cancel",
    "escalate": "🎫 Ticket", "cache_lookup": "⚡ Cache", "policy_agent": "📚 Search policies",
    "compose": "✍️ Write reply", "guard_output": "✅ Verify reply", "photo_check": "📸 AI photo check",
    "voice": "🎙️ Speech to text",
}
STATUS = {"delivered": ("Delivered", "green"), "in_transit": ("In transit", "blue"), "placed": ("Placed", "amber"),
          "packed": ("Packed", "amber"), "shipped": ("Shipped", "blue"), "cancelled": ("Cancelled", "gray")}

CSS = """
<style>
.block-container {padding-top: 2rem; max-width: 1200px;}
.hero {border-radius: 18px; padding: 22px 26px; color: #fff; margin-bottom: 18px;
       background: linear-gradient(120deg, #4338CA 0%, #6D28D9 55%, #DB2777 100%);
       box-shadow: 0 10px 30px rgba(79,70,229,.25);}
.hero h1 {color:#fff; font-size: 1.9rem; margin: 0 0 4px 0; padding: 0;}
.hero p {margin: 0; opacity: .92; font-size: 0.98rem;}
.hero .tags span {display:inline-block; margin: 10px 6px 0 0; padding: 3px 10px; border-radius: 999px;
                  background: rgba(255,255,255,.18); font-size: 12px; font-weight: 600;}
.badge {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
        line-height: 20px; white-space: nowrap;}
.badge.green {background:#DCFCE7; color:#166534;} .badge.blue {background:#DBEAFE; color:#1E40AF;}
.badge.amber {background:#FEF3C7; color:#92400E;} .badge.red {background:#FEE2E2; color:#991B1B;}
.badge.gray {background:#F3F4F6; color:#374151;} .badge.purple {background:#EDE9FE; color:#5B21B6;}
.card {border: 1px solid #E5E7EB; border-radius: 14px; padding: 12px 14px; margin-bottom: 10px; background: #fff;}
.order-top {display:flex; justify-content: space-between; align-items:center; gap: 8px;}
.order-id {font-weight: 700; font-size: 13px; color:#4338CA;}
.order-prod {font-size: 14px; margin-top: 2px; color:#111827;}
.order-meta {font-size: 12px; color:#6B7280; margin-top: 2px;}
.profile {display:flex; gap: 12px; align-items:center;}
.avatar {font-size: 30px; width: 48px; height: 48px; border-radius: 50%; background:#EEF2FF;
         display:flex; align-items:center; justify-content:center;}
.pname {font-weight: 700; font-size: 16px;} .pmeta {font-size: 12px; color:#6B7280;}
.timeline {display:flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 6px 0;}
.step {font-size: 12px; padding: 3px 9px; border-radius: 8px; background:#F5F3FF; color:#4C1D95;
       border: 1px solid #E9E5FF;}
.meta-row {font-size: 12px; color:#6B7280; display:flex; gap: 10px; align-items:center; flex-wrap: wrap;}
.kpi {border: 1px solid #E5E7EB; border-radius: 14px; padding: 14px 16px; background:#fff;}
.kpi .label {font-size: 12px; color:#6B7280; font-weight: 600; text-transform: uppercase; letter-spacing:.04em;}
.kpi .value {font-size: 26px; font-weight: 800; color:#111827; margin-top: 2px;}
.kpi .hint {font-size: 12px; color:#9CA3AF;}
.mode {font-size: 12px; padding: 8px 10px; border-radius: 10px; margin: 4px 0 10px 0;}
.mode.live {background:#ECFDF5; color:#065F46; border:1px solid #A7F3D0;}
.mode.demo {background:#FFFBEB; color:#92400E; border:1px solid #FDE68A;}
.section-title {font-weight: 700; font-size: 1.05rem; margin: 6px 0 8px 0;}
div[data-testid="stChatMessage"] {border-radius: 14px;}
.stButton>button {border-radius: 10px;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def badge(text: str, colour: str) -> str:
    return f'<span class="badge {colour}">{esc(text)}</span>'


@st.cache_data(show_spinner=False, max_entries=200)
def speak(text: str, language: str) -> bytes | None:
    from supportpilot.multimodal import text_to_speech
    return text_to_speech(text, language)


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
    st.error(f"Cannot reach the API at {os.getenv('API_URL')}. Start it with `uvicorn api:app`, or unset API_URL "
             "to run everything inside this app. (A free Render API can take ~1 minute to wake up.)")
    st.stop()

live = health["llm_provider"] != "mock"

# ================================================================ sidebar
with st.sidebar:
    st.markdown("## 🛎️ SupportPilot")
    st.caption("Agentic AI customer support")
    if live:
        st.markdown(f'<div class="mode live">🟢 <b>Live AI</b> · {esc(health["llm_provider"])} · '
                    f'<code>{esc(health["model"])}</code></div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="mode demo">🟡 <b>Demo mode</b> · rule-based replies. Add an '
                    '<code>LLM_API_KEY</code> secret to switch on real AI.</div>', unsafe_allow_html=True)
    views = ["💬 Customer chat", "🧑‍💼 Support dashboard", "🧠 How it works"]
    read_aloud = st.toggle("🔊 Read replies aloud", value=False,
                           help="Speaks each reply in the customer's language (Telugu, Hindi, Tamil...)")
    try:
        view = st.segmented_control("View", views, default=views[0], label_visibility="collapsed") or views[0]
    except AttributeError:  # older Streamlit
        view = st.radio("View", views, label_visibility="collapsed")
    st.divider()


# ================================================================ customer chat
def render_assistant_meta(meta: dict) -> None:
    label, colour = OUTCOMES.get(meta.get("outcome") or "", ("Done", "gray"))
    m = meta.get("metrics") or {}
    parts = [badge(label, colour), f"⏱ {m.get('latency_ms', 0):.0f} ms"]
    if m.get("llm_calls") is not None:
        parts.append(f"🤖 {m.get('llm_calls', 0)} AI calls")
    if meta.get("cache_hit"):
        parts.append(badge("⚡ from cache", "purple"))
    st.markdown(f'<div class="meta-row">{" · ".join(parts)}</div>', unsafe_allow_html=True)
    if meta.get("pending_approval"):
        st.info("⏳ This refund is waiting for a manager. Open **🧑‍💼 Support dashboard** to approve or reject it, "
                "then come back: the decision appears in this chat.")
    pv = meta.get("photo_verdict")
    if pv:
        txt = "shows damage" if pv.get("damaged") else "shows no visible damage"
        st.caption(f"📸 AI photo check: {txt} ({pv.get('confidence', 0):.0%} sure): {pv.get('description', '')}")
    if meta.get("language") and meta["language"] not in ("english", None):
        st.caption(f"🌐 Detected language: {LANG_NAMES.get(meta['language'], meta['language'])}")
    if meta.get("audio"):
        st.audio(meta["audio"], format="audio/mp3")
    with st.expander("How the AI handled this"):
        path = meta.get("path") or []
        if path:
            steps = "".join(f'<span class="step">{esc(NODES.get(n, n))}</span>' for n in path)
            st.markdown(f'<div class="timeline">{steps}</div>', unsafe_allow_html=True)
        for s in meta.get("steps", []):
            st.caption(f"**{NODES.get(s['node'], s['node'])}** · {s['detail']}")
        for c in meta.get("citations") or []:
            st.caption(f"📎 [{c['ref']}] {c['source']}: {c['text'][:220]}…")
        risk = meta.get("risk")
        if risk:
            st.caption(f"🕵️ Behind the scenes (staff-only data, shown here for the demo): fraud-risk {risk['score']}/100 "
                       f"· {risk['level']} · " + "; ".join(risk["reasons"]))


def chat_view() -> None:
    with st.sidebar:
        st.markdown('<div class="section-title">Logged-in customer</div>', unsafe_allow_html=True)
        customer = st.selectbox("Customer", list(CUSTOMERS), label_visibility="collapsed",
                                format_func=lambda c: f"{CUSTOMERS[c]['emoji']} {CUSTOMERS[c]['name']} · "
                                                      f"{CUSTOMERS[c]['city']}")
        info = CUSTOMERS[customer]
        st.markdown(f'<div class="card profile"><div class="avatar">{info["emoji"]}</div><div>'
                    f'<div class="pname">{esc(info["name"])}</div>'
                    f'<div class="pmeta">{esc(info["city"])} · {badge(info["tier"] + " member", "purple")}</div>'
                    f'</div></div>', unsafe_allow_html=True)
        if st.button("➕ New conversation", width="stretch"):
            st.session_state.pop(f"thread_{customer}", None)
            st.rerun()
        st.markdown('<div class="section-title">📦 My orders</div>', unsafe_allow_html=True)
        for o in backend.orders(customer):
            label, colour = STATUS.get(o["status"], (o["status"].replace("_", " ").title(), "gray"))
            if o.get("is_delayed"):
                label, colour = "Delayed", "red"
            when = f"Delivered {o['delivered_date']}" if o.get("delivered_date") else f"ETA {o.get('expected_date')}"
            st.markdown(f'<div class="card"><div class="order-top"><span class="order-id">{esc(o["order_id"])}</span>'
                        f'{badge(label, colour)}</div><div class="order-prod">{esc(o["product"])}</div>'
                        f'<div class="order-meta">₹{o["amount"]:,} · {esc(o["payment_method"])} · {esc(when)}</div>'
                        f'</div>', unsafe_allow_html=True)

    st.markdown(f"""<div class="hero"><h1>Shopverse Support</h1>
        <p>Hi {esc(info['name'].split()[0])}! Type, <b>speak</b> 🎙️ (Telugu, Hindi, Tamil, English...) or
        <b>attach a photo</b> 📸 of a damaged item. An AI agent resolves it end to end, checks refunds for fraud
        risk, and asks a human before big or unusual refunds.</p>
        <div class="tags"><span>🎙️ Voice in Indian languages</span><span>📸 AI photo verification</span>
        <span>🕵️ Fraud-risk agent</span><span>LangGraph · RAG · Qdrant</span><span>Human-in-the-loop</span></div>
        </div>""", unsafe_allow_html=True)

    key = f"thread_{customer}"
    thread_id = st.session_state.get(key)
    meta_store = st.session_state.setdefault("meta", {})
    messages = backend.thread(customer, thread_id) if thread_id else []

    clicked = None
    if not messages:
        st.markdown('<div class="section-title">Try a scenario</div>', unsafe_allow_html=True)
        cols = st.columns(4)
        for col, (title, desc, msg) in zip(cols, SCENARIOS[customer]):
            with col:
                with st.container(border=True):
                    st.markdown(f"**{title}**")
                    st.caption(desc)
                    if st.button("Try it →", key=f"sc_{customer}_{title}", width="stretch"):
                        clicked = msg
        st.caption("Tip: use the 🎙️ mic or 📎 attach button in the message box below to speak or send a photo. "
                   "Switch customers in the sidebar for different scenarios: Karan (C004) is a serial returner.")

    metas = meta_store.get(thread_id, []) if thread_id else []
    a_idx = 0
    for m in messages:
        with st.chat_message(m["role"], avatar=info["emoji"] if m["role"] == "user" else "🛎️"):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                if a_idx < len(metas) and metas[a_idx]:
                    render_assistant_meta(metas[a_idx])
                a_idx += 1

    if messages:
        with st.popover("💡 Suggestions"):
            for title, desc, msg in SCENARIOS[customer]:
                if st.button(f"{title}: {msg}", key=f"sg_{customer}_{title}", width="stretch"):
                    clicked = msg

    photo, photo_mime, pre_steps = None, "image/jpeg", []
    entry = st.chat_input(f"Message as {info['name'].split()[0]}: type, 🎙️ speak or 📎 attach a photo",
                          accept_file=True, file_type=["jpg", "jpeg", "png", "webp"], accept_audio=True)
    prompt = clicked
    if entry:
        prompt = (entry.text or "").strip()
        if entry.files:
            photo, photo_mime = entry.files[0].getvalue(), entry.files[0].type or "image/jpeg"
        if getattr(entry, "audio", None) is not None:
            try:
                with st.spinner("🎙️ Listening..."):
                    heard = backend.transcribe(customer, entry.audio.getvalue())
                pre_steps.append({"node": "voice", "detail": f"heard: “{heard}”"})
                prompt = f"{prompt} {heard}".strip()
            except NotImplementedError:
                st.warning("🎙️ Voice needs live AI. Add an `LLM_API_KEY` secret (free Groq key) to switch it on.")
            except Exception as err:
                st.warning(f"Couldn't understand the recording ({type(err).__name__}). Please try again or type.")
        if photo and not prompt:
            prompt = "Please check this photo of my item."
    if prompt:
        with st.chat_message("user", avatar=info["emoji"]):
            st.markdown(prompt)
            if photo:
                st.image(photo, width=220)
        with st.chat_message("assistant", avatar="🛎️"):
            status = st.status("The AI agents are working on it...", expanded=False)
            final, steps = None, list(pre_steps)
            for ev in backend.stream(customer, prompt, thread_id, photo, photo_mime):
                if ev["type"] == "step":
                    steps.append({"node": ev["node"], "detail": ev["detail"]})
                    status.update(label=f"{NODES.get(ev['node'], ev['node'])}…")
                    status.write(f"**{NODES.get(ev['node'], ev['node'])}** · {ev['detail']}")
                elif ev["type"] == "final":
                    final = ev
            status.update(label="Done", state="complete", expanded=False)
            st.markdown(final["reply"])
            meta = {k: final.get(k) for k in ("outcome", "path", "metrics", "cache_hit", "pending_approval",
                                              "citations", "risk", "photo_verdict", "language")} | {"steps": steps}
            if read_aloud:
                meta["audio"] = speak(final["reply"], final.get("language") or "english")
            render_assistant_meta(meta)
        tid = final["thread_id"]
        st.session_state[key] = tid
        # align metadata with assistant messages (approval notifications have none)
        count = sum(1 for m in backend.thread(customer, tid) if m["role"] == "assistant")
        lst = meta_store.setdefault(tid, [])
        lst.extend([None] * (count - 1 - len(lst)))
        lst.append(meta)
        st.rerun()


# ================================================================ dashboard
def kpi(col, label: str, value: str, hint: str = "") -> None:
    col.markdown(f'<div class="kpi"><div class="label">{esc(label)}</div><div class="value">{esc(value)}</div>'
                 f'<div class="hint">{esc(hint)}</div></div>', unsafe_allow_html=True)


def dashboard_view() -> None:
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if password and st.session_state.get("dash_ok") is not True:
        st.markdown('<div class="hero"><h1>Support team dashboard</h1><p>For Shopverse staff only.</p></div>',
                    unsafe_allow_html=True)
        entered = st.text_input("Dashboard password", type="password")
        if entered != password:
            st.info("Enter the staff password to approve refunds and see metrics.")
            return
        st.session_state["dash_ok"] = True

    st.markdown('<div class="hero"><h1>Support team dashboard</h1><p>Approve refunds, handle escalations and track '
                'how much work the AI resolves on its own.</p></div>', unsafe_allow_html=True)
    m = backend.metrics()
    pending = backend.approvals()
    tickets = backend.tickets()

    if m.get("conversation_turns"):
        c = st.columns(5)
        kpi(c[0], "Messages handled", f"{m['conversation_turns']}", "customer turns")
        kpi(c[1], "Resolved by AI", f"{m['automation_rate']:.0%}", "no human needed")
        kpi(c[2], "Escalated", f"{m['escalation_rate']:.0%}", "sent to a human")
        kpi(c[3], "Avg response", f"{m['avg_latency_ms'] / 1000:.2f}s", f"p95 {m['p95_latency_ms'] / 1000:.2f}s")
        kpi(c[4], "AI cost", f"${m['total_cost_usd']:.4f}", f"{m['total_tokens']:,} tokens")
    else:
        st.info("No conversations yet. Chat as a customer first, and the numbers appear here.")

    st.write("")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f'<div class="section-title">⏳ Refunds waiting for approval {badge(str(len(pending)), "amber")}'
                    f'</div>', unsafe_allow_html=True)
        if not pending:
            st.success("All caught up: no refunds waiting.")
        reviewer = st.text_input("Reviewer name", value="Support Lead") if pending else "Support Lead"
        for r in pending:
            with st.container(border=True):
                a, b = st.columns([3, 1])
                a.markdown(f"**{r['product']}** · `{r['order_id']}`  \n{r['customer_name']} · {r['payment_method']}")
                b.markdown(f"<div style='text-align:right;font-size:22px;font-weight:800'>₹{r['amount']:,}</div>",
                           unsafe_allow_html=True)
                st.caption(f"Customer's reason: “{r['reason']}” · ref {r['refund_id']}")
                level = r.get("risk_level") or "low"
                colour = {"high": "red", "medium": "amber"}.get(level, "green")
                why = "Above the ₹1,000 auto-approve limit" if r["amount"] > 1000 else "Flagged by the fraud-risk agent"
                st.markdown(f'{badge(f"Fraud risk: {level.title()} · {r.get("risk_score") or 0}/100", colour)} '
                            f'&nbsp;<span class="order-meta">{esc(why)}</span>', unsafe_allow_html=True)
                for reason in r.get("risk_reasons") or []:
                    st.caption(f"• {reason}")
                ev = r.get("evidence")
                img = backend.evidence(r.get("photo_path"))
                if img or ev:
                    p1, p2 = st.columns([1, 3])
                    if img:
                        p1.image(img, width=120)
                    if ev:
                        p2.caption(f"📸 AI photo check: {'damage visible' if ev.get('damaged') else 'no visible damage'} "
                                   f"({ev.get('confidence', 0):.0%}): {ev.get('description', '')}")
                    elif img:
                        p2.caption("📸 Customer photo (AI vision unavailable: please inspect it yourself)")
                note = st.text_input("Note to customer (optional)", key=f"note_{r['refund_id']}",
                                     placeholder="e.g. Approved as a goodwill gesture")
                x, y, _ = st.columns([1, 1, 3])
                if x.button("✅ Approve", key=f"ap_{r['refund_id']}", type="primary", width="stretch"):
                    backend.decide(r["refund_id"], "approve", reviewer, note)
                    st.toast(f"Approved {r['refund_id']}: the customer has been notified in their chat.")
                    st.rerun()
                if y.button("Reject", key=f"rj_{r['refund_id']}", width="stretch"):
                    backend.decide(r["refund_id"], "reject", reviewer, note)
                    st.toast(f"Rejected {r['refund_id']}: the customer has been notified.")
                    st.rerun()

        st.markdown(f'<div class="section-title">🎫 Open tickets {badge(str(len(tickets)), "red")}</div>',
                    unsafe_allow_html=True)
        if not tickets:
            st.caption("No open tickets.")
        for t in tickets:
            colour = {"high": "red", "medium": "amber", "low": "gray"}.get(t["priority"], "gray")
            st.markdown(f'<div class="card"><div class="order-top"><span class="order-id">{esc(t["ticket_id"])}</span>'
                        f'{badge(t["priority"].title() + " priority", colour)}</div>'
                        f'<div class="order-prod">{esc(t["customer_name"])}'
                        f'{" · " + esc(t["order_id"]) if t.get("order_id") else ""} · {esc(t["category"])}</div>'
                        f'<div class="order-meta">{esc(t["summary"])[:220]}</div></div>', unsafe_allow_html=True)

    with right:
        if m.get("conversation_turns"):
            st.markdown('<div class="section-title">📊 What customers ask</div>', unsafe_allow_html=True)
            st.bar_chart({k.replace("_", " "): v for k, v in m["by_intent"].items()}, horizontal=True, height=220,
                         color="#6D28D9")
            st.markdown('<div class="section-title">🏁 How it ended</div>', unsafe_allow_html=True)
            st.bar_chart({OUTCOMES.get(k, (k, ""))[0]: v for k, v in m["by_outcome"].items() if k},
                         horizontal=True, height=260, color="#4338CA")
            langs = ", ".join(f"{k} ({v})" for k, v in m["by_language"].items())
            st.caption(f"Languages: {langs or 'n/a'} · Cache hit rate: "
                       f"{'n/a' if m.get('cache_hit_rate') is None else f'{m['cache_hit_rate']:.0%}'}")
        st.divider()
        if st.button("↺ Reset demo data", help="Restore the original demo orders, refunds and tickets"):
            backend.reset()
            st.session_state.clear()
            st.toast("Demo data restored.")
            st.rerun()


# ================================================================ how it works
FLOW = """digraph G {
  rankdir=LR; bgcolor="transparent"; node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11,
  color="#C7D2FE", fillcolor="#EEF2FF"]; edge [color="#9CA3AF", fontname="Helvetica", fontsize=9];
  msg [label="Customer\\nmessage", fillcolor="#FCE7F3", color="#FBCFE8"];
  g1 [label="🛡 Safety check"]; tr [label="🧭 Triage (LLM)\\nintent · order · mood · language"];
  ol [label="📦 Find order\\n(only this customer's)"]; rc [label="📋 Refund rules\\n(Python, not LLM)"];
  ar [label="💸 Auto refund\\n≤ ₹1,000"]; ra [label="🧑‍💼 Manager approval\\n(LangGraph interrupt)", fillcolor="#FEF3C7", color="#FDE68A"];
  pa [label="📚 Policy agent\\nRAG · Qdrant + BM25"]; fr [label="🕵️ Fraud-risk agent\\nexplainable score", fillcolor="#FEE2E2", color="#FECACA"];
  ph [label="📸 Vision AI\\nphoto check", fillcolor="#E0F2FE", color="#BAE6FD"]; vo [label="🎙️ Whisper\\nspeech → text", fillcolor="#E0F2FE", color="#BAE6FD"]; es [label="🎫 Escalate\\nticket + summary"];
  co [label="✍️ Write reply\\n(from facts only)"]; g2 [label="✅ Verify reply\\n₹ & IDs must match", fillcolor="#DCFCE7", color="#BBF7D0"];
  vo -> msg; ph -> rc [label="evidence"]; rc -> fr; fr -> ra [label="high risk"];
  msg -> g1 -> tr; tr -> ol [label="order / refund / cancel"]; tr -> pa [label="question"]; tr -> es [label="angry / human"];
  ol -> rc [label="refund"]; rc -> ar; rc -> ra; ol -> co; ar -> co; ra -> co; pa -> co; es -> co; co -> g2;
}"""


def how_view() -> None:
    st.markdown('<div class="hero"><h1>How SupportPilot works</h1><p>A hybrid of a predictable workflow (for money) '
                'and an autonomous agent (for open questions), with safety checks on the way in and out.</p>'
                '</div>', unsafe_allow_html=True)
    st.graphviz_chart(FLOW, width="stretch")
    st.markdown('<div class="section-title">What makes it different</div>', unsafe_allow_html=True)
    x, y, z = st.columns(3)
    with x, st.container(border=True):
        st.markdown("**🎙️ Voice in Indian languages**")
        st.caption("Customers speak in Telugu, Hindi, Tamil or English. Whisper transcribes, the agent replies in "
                   "the same language and can read the answer aloud. Built for users who prefer speaking to typing.")
    with y, st.container(border=True):
        st.markdown("**📸 AI-verified damage claims**")
        st.caption("A vision model inspects the customer's photo. Verified damage unlocks the policy exception "
                   "instantly; a photo with no damage raises the risk score. The photo is evidence, not the judge.")
    with z, st.container(border=True):
        st.markdown("**🕵️ Explainable fraud-risk agent**")
        st.caption("Scores every refund on refund history, refund rate, photo evidence and value. High risk goes to "
                   "a manager with clear reasons. Customers only hear about a routine check.")
    a, b, c = st.columns(3)
    with a, st.container(border=True):
        st.markdown("**🧠 Agents & RAG**")
        st.markdown("- LangGraph state machine (14 nodes)\n- Tool-using policy agent\n- Qdrant + BM25 hybrid search "
                    "with RRF\n- Semantic cache for repeat questions")
    with b, st.container(border=True):
        st.markdown("**🛡️ Safety**")
        st.markdown("- Refund rules in code, never by the LLM\n- Reply check blocks wrong ₹ amounts\n- Customers can "
                    "only see their own orders\n- Prompt-injection & PII guardrails")
    with c, st.container(border=True):
        st.markdown("**⚙️ Engineering**")
        st.markdown("- Human-in-the-loop with checkpoints\n- FastAPI + streaming, MCP server\n- 63 tests, 22 eval "
                    "scenarios, CI\n- Works with Groq, Gemini, OpenAI, Ollama")
    st.link_button("⭐ View the code on GitHub", GITHUB_URL)


if view.startswith("💬"):
    chat_view()
elif view.startswith("🧑"):
    dashboard_view()
else:
    how_view()
