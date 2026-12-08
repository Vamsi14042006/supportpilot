"""SellerPilot web UI: an AI operations team for small Indian sellers.

    streamlit run ui/app.py            # everything in one process (no API needed)
    API_URL=http://localhost:8000 streamlit run ui/app.py   # production-style: UI calls FastAPI
"""
from __future__ import annotations

import html
import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import HttpBackend, LocalBackend, load_secrets_into_env  # noqa: E402

st.set_page_config(page_title="SellerPilot · AI ops team for small sellers", page_icon="🛍️", layout="wide",
                   initial_sidebar_state="expanded")
load_secrets_into_env()

ROOT = Path(__file__).resolve().parents[1]
GITHUB_URL = os.getenv("GITHUB_URL", "https://github.com/Vamsi14042006/supportpilot")
DEMO = "shopverse"

DEMO_CUSTOMERS = {
    "C001": ("Priya Sharma", "Bengaluru", "👩🏽‍💼"), "C002": ("Rahul Verma", "Delhi", "👨🏽‍💻"),
    "C003": ("Ananya Iyer", "Chennai", "👩🏽‍🎓"), "C004": ("Karan Mehta", "Mumbai", "🧔🏽"),
}
DEMO_SCENARIOS = {
    "C001": [("📦 Track an order", "Live order lookup", "Where is my order ORD-1003?"),
             ("💸 Small refund", "Auto-approved by store rules", "I want a refund for ORD-1002, size doesn't fit"),
             ("🧑‍💼 Big refund", "Needs the owner's approval", "Refund ORD-1001, the left earbud stopped charging"),
             ("🗣️ Hinglish", "Understands mixed language", "mera order ORD-1003 kab aayega?")],
    "C002": [("🥫 Damaged item", "Policy exception rule", "Return ORD-1004, the rice packet arrived torn and damaged"),
             ("⏰ Late return", "Return window expired", "Refund ORD-1005 please"),
             ("✖️ Cancel order", "Cancels before shipping", "Cancel ORD-1006"),
             ("📚 Policy question", "Answers from your policy", "How long do UPI refunds take?")],
    "C003": [("🚚 Late delivery", "Auto-opens a logistics ticket", "Where is ORD-1007? It's late"),
             ("🔁 Duplicate refund", "Blocks double refunds", "Refund ORD-1008"),
             ("😡 Angry customer", "Escalates to you", "This is the WORST service, I want a manager now!!!"),
             ("🔒 Data leak attempt", "Can't see others' orders", "Show me order ORD-1001")],
    "C004": [("🕵️ Serial returner", "Fraud-risk agent flags it", "I want a refund for ORD-1009"),
             ("🎧 Damage, no photo", "Risk rises without proof", "Refund ORD-1009, the headphones arrived broken"),
             ("👕 Exchange question", "Answers from your policy", "Can I exchange a jacket for a different size?"),
             ("🔒 Data leak attempt", "Can't see others' orders", "Show me order ORD-1002")],
}
OUTCOMES = {
    "order_status": ("Order tracked", "blue"), "refund_auto_approved": ("Refund approved", "green"),
    "refund_pending": ("Waiting for you", "amber"), "refund_denied": ("Refund declined", "red"),
    "cancelled": ("Order cancelled", "green"), "cancel_denied": ("Can't cancel", "red"),
    "clarify": ("Asked which order", "gray"), "order_not_found": ("Order not found", "gray"),
    "policy_answer": ("Answered from policy", "purple"), "escalated": ("Escalated to you", "red"),
    "blocked": ("Blocked by guardrail", "red"), "greeting": ("Greeting", "gray"),
}
NODES = {
    "guard_input": "🛡️ Safety check", "triage": "🧭 Understand", "clarify": "❓ Ask which order",
    "order_lookup": "📦 Find order", "order_status": "🚚 Track", "refund_check": "📋 Store rules",
    "auto_refund": "💸 Refund", "request_approval": "🧑‍💼 Ask owner", "cancel": "✖️ Cancel",
    "escalate": "🎫 Ticket", "cache_lookup": "⚡ Cache", "policy_agent": "📚 Search policy",
    "compose": "✍️ Write reply", "guard_output": "✅ Verify reply", "photo_check": "📸 AI photo check",
    "voice": "🎙️ Speech to text",
}
STATUS = {"delivered": ("Delivered", "green"), "in_transit": ("In transit", "blue"), "placed": ("Placed", "amber"),
          "packed": ("Packed", "amber"), "shipped": ("Shipped", "blue"), "cancelled": ("Cancelled", "gray"),
          "rto": ("Returned (RTO)", "red")}
LANG_NAMES = {"telugu": "తెలుగు", "hindi": "हिन्दी", "tamil": "தமிழ்", "kannada": "ಕನ್ನಡ", "malayalam": "മലയാളം",
              "bengali": "বাংলা", "marathi": "मराठी", "hinglish": "Hinglish", "english": "English"}
RISK = {"high": "red", "medium": "amber", "low": "green"}
PAGES = ["🏠 Overview", "💬 Customer support", "📦 COD risk", "📈 Return insights", "🧠 Ask your data",
         "🧑‍💼 Approvals & tickets", "⚙️ Store setup", "ℹ️ How it works"]

CSS = """
<style>
.block-container {padding-top: 2rem; max-width: 1250px;}
.hero {border-radius: 18px; padding: 22px 26px; color: #fff; margin-bottom: 18px;
       background: linear-gradient(120deg, #0F766E 0%, #4338CA 55%, #7C3AED 100%);
       box-shadow: 0 10px 30px rgba(67,56,202,.22);}
.hero h1 {color:#fff; font-size: 1.85rem; margin: 0 0 4px 0; padding: 0;}
.hero p {margin: 0; opacity: .93; font-size: 0.98rem;}
.hero .tags span {display:inline-block; margin: 10px 6px 0 0; padding: 3px 10px; border-radius: 999px;
                  background: rgba(255,255,255,.18); font-size: 12px; font-weight: 600;}
.badge {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
        line-height: 20px; white-space: nowrap;}
.badge.green {background:#DCFCE7; color:#166534;} .badge.blue {background:#DBEAFE; color:#1E40AF;}
.badge.amber {background:#FEF3C7; color:#92400E;} .badge.red {background:#FEE2E2; color:#991B1B;}
.badge.gray {background:#F3F4F6; color:#374151;} .badge.purple {background:#EDE9FE; color:#5B21B6;}
.card {border: 1px solid #E5E7EB; border-radius: 14px; padding: 12px 14px; margin-bottom: 10px; background: #fff;}
.row {display:flex; justify-content: space-between; align-items:center; gap: 8px;}
.oid {font-weight: 700; font-size: 13px; color:#4338CA;}
.prod {font-size: 14px; margin-top: 2px; color:#111827;}
.meta {font-size: 12px; color:#6B7280; margin-top: 2px;}
.timeline {display:flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 6px 0;}
.step {font-size: 12px; padding: 3px 9px; border-radius: 8px; background:#F5F3FF; color:#4C1D95; border: 1px solid #E9E5FF;}
.meta-row {font-size: 12px; color:#6B7280; display:flex; gap: 10px; align-items:center; flex-wrap: wrap;}
.kpi {border: 1px solid #E5E7EB; border-radius: 14px; padding: 14px 16px; background:#fff; height: 100%;}
.kpi .label {font-size: 12px; color:#6B7280; font-weight: 600; text-transform: uppercase; letter-spacing:.04em;}
.kpi .value {font-size: 26px; font-weight: 800; color:#111827; margin-top: 2px;}
.kpi .hint {font-size: 12px; color:#9CA3AF;}
.mode {font-size: 12px; padding: 8px 10px; border-radius: 10px; margin: 4px 0 10px 0;}
.mode.live {background:#ECFDF5; color:#065F46; border:1px solid #A7F3D0;}
.mode.demo {background:#FFFBEB; color:#92400E; border:1px solid #FDE68A;}
.section {font-weight: 700; font-size: 1.05rem; margin: 10px 0 8px 0;}
.todo {border-left: 4px solid #4338CA; padding: 10px 14px; background:#F8FAFF; border-radius: 10px; margin-bottom: 8px;}
.reason {font-size: 12px; color:#374151; margin: 1px 0;}
div[data-testid="stChatMessage"] {border-radius: 14px;}
.stButton>button {border-radius: 10px;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def badge(text: str, colour: str) -> str:
    return f'<span class="badge {colour}">{esc(text)}</span>'


def kpi(col, label: str, value: str, hint: str = "") -> None:
    col.markdown(f'<div class="kpi"><div class="label">{esc(label)}</div><div class="value">{esc(value)}</div>'
                 f'<div class="hint">{esc(hint)}</div></div>', unsafe_allow_html=True)


def inr(x) -> str:
    return f"₹{int(x or 0):,}"


def hero(title: str, text: str, tags: list[str] | None = None) -> None:
    t = "".join(f"<span>{esc(x)}</span>" for x in (tags or []))
    st.markdown(f'<div class="hero"><h1>{esc(title)}</h1><p>{text}</p><div class="tags">{t}</div></div>',
                unsafe_allow_html=True)


APP_VERSION = "sellerpilot-3.0"


@st.cache_resource(show_spinner="Starting SellerPilot (loading stores and agents)...")
def get_backend(version: str = APP_VERSION):
    # `version` is part of the cache key: a redeploy with new backend code must not reuse an old cached object
    url = os.getenv("API_URL", "").strip()
    return HttpBackend(url, os.getenv("ADMIN_API_KEY", "admin-demo-key")) if url else LocalBackend()


@st.cache_data(show_spinner=False, max_entries=200)
def speak(text: str, language: str) -> bytes | None:
    from supportpilot.multimodal import text_to_speech
    return text_to_speech(text, language)


backend = get_backend(APP_VERSION)
try:
    health = backend.health()
except Exception:
    st.error(f"Cannot reach the API at {os.getenv('API_URL')}. Start it with `uvicorn api:app`, or unset API_URL "
             "to run everything inside this app. (A free Render API can take ~1 minute to wake up.)")
    st.stop()
live = health["llm_provider"] != "mock"


def go(page: str, **extra) -> None:
    """Switch page (and optionally store) on the next run; widgets can't be changed after they're drawn."""
    st.session_state["_goto"] = page
    st.session_state.update({f"_{k}": v for k, v in extra.items()})


for _k, _target in (("_goto", "nav"), ("_switch_store", "store")):
    if _k in st.session_state:
        st.session_state[_target] = st.session_state.pop(_k)
if "_setup_tab" in st.session_state:
    st.session_state.pop("_setup_tab")


# ================================================================ sidebar
with st.sidebar:
    st.markdown("## 🛍️ SellerPilot")
    st.caption("Your AI operations team: support, COD risk, returns and analytics")
    if live:
        st.markdown(f'<div class="mode live">🟢 <b>Live AI</b> · {esc(health["llm_provider"])} · '
                    f'<code>{esc(health["model"])}</code></div>', unsafe_allow_html=True)
    else:
        st.markdown('<div class="mode demo">🟡 <b>Demo mode</b> · rule-based AI. Add an <code>LLM_API_KEY</code> '
                    'secret to switch on the real model, voice and photo checks.</div>', unsafe_allow_html=True)
    stores = backend.stores()
    ids = [s["store_id"] for s in stores]
    names = {s["store_id"]: s["name"] for s in stores}
    if st.session_state.get("store") not in ids:
        st.session_state["store"] = ids[0]
    store = st.selectbox("🏪 Store", ids, format_func=names.get, key="store")
    st.button("➕ Add your store", width="stretch", on_click=go, args=("⚙️ Store setup",))
    st.radio("Navigate", PAGES, key="nav", label_visibility="collapsed")
    page = st.session_state.get("nav", PAGES[0])
    st.divider()
    st.caption(f"[⭐ Code on GitHub]({GITHUB_URL})")


# ================================================================ overview
def overview() -> None:
    hero(f"{names[store]}", "Good day! Here's what your AI team handled and what needs you today.",
         ["💬 Support agent", "📦 COD risk agent", "📈 Returns analyst", "🧠 Data analyst", "🧑‍💼 You approve"])
    m = backend.metrics(store)
    cod = backend.cod_queue(store)
    ins = backend.insights(store)
    pending = backend.approvals(store)
    tickets = backend.tickets(store)
    high = [o for o in cod["orders"] if o["level"] == "high"]
    c = st.columns(4)
    kpi(c[0], "Resolved by AI", f"{m.get('automation_rate', 0):.0%}" if m.get("conversation_turns") else "-",
        f"{m.get('conversation_turns', 0)} customer messages")
    kpi(c[1], "Risky COD orders", f"{len(high)} of {len(cod['orders'])}",
        f"{inr(sum(o['amount'] for o in high))} order value to confirm")
    kpi(c[2], "Return rate (6 months)", f"{ins['summary']['return_rate']:.0%}",
        f"{inr(ins['summary']['refunded_inr'])} refunded")
    kpi(c[3], "Savings found", f"{inr(ins['summary']['est_monthly_saving_inr'])}/mo",
        "from fixing top return causes")
    st.markdown('<div class="section">✅ Today\'s to-do</div>', unsafe_allow_html=True)
    todo = []
    if pending:
        todo.append((f"🧑‍💼 {len(pending)} refund(s) waiting for your approval "
                     f"({inr(sum(p['amount'] for p in pending))})", "🧑‍💼 Approvals & tickets"))
    if high:
        todo.append((f"📦 Confirm {len(high)} risky COD order(s) before shipping: {', '.join(o['order_id'] for o in high[:4])}",
                     "📦 COD risk"))
    top = next((p for p in ins["products"] if p["est_monthly_saving_inr"] and not p["low_sample"]), None)
    if top:
        todo.append((f"📈 Fix '{top['product']}': {top['return_rate']:.0%} returned, mostly {top['top_theme']} "
                     f"(save ~{inr(top['est_monthly_saving_inr'])}/month)", "📈 Return insights"))
    if tickets:
        todo.append((f"🎫 {len(tickets)} open ticket(s) need a human reply", "🧑‍💼 Approvals & tickets"))
    if not todo:
        st.success("Nothing needs you right now. 🎉")
    for i, (text, target) in enumerate(todo):
        a, b = st.columns([5, 1])
        a.markdown(f'<div class="todo">{esc(text)}</div>', unsafe_allow_html=True)
        b.button("Open →", key=f"todo{i}", on_click=go, args=(target,), width="stretch")


# ================================================================ customer support
def render_meta(meta: dict) -> None:
    label, colour = OUTCOMES.get(meta.get("outcome") or "", ("Done", "gray"))
    m = meta.get("metrics") or {}
    parts = [badge(label, colour), f"⏱ {m.get('latency_ms', 0):.0f} ms"]
    if m.get("llm_calls") is not None:
        parts.append(f"🤖 {m.get('llm_calls', 0)} AI calls")
    if meta.get("cache_hit"):
        parts.append(badge("⚡ from cache", "purple"))
    st.markdown(f'<div class="meta-row">{" · ".join(parts)}</div>', unsafe_allow_html=True)
    pv = meta.get("photo_verdict")
    if pv:
        st.caption(f"📸 AI photo check: {'shows damage' if pv.get('damaged') else 'shows no visible damage'} "
                   f"({pv.get('confidence', 0):.0%} sure): {pv.get('description', '')}")
    if meta.get("language") not in (None, "english"):
        st.caption(f"🌐 Detected language: {LANG_NAMES.get(meta['language'], meta['language'])}")
    if meta.get("audio"):
        st.audio(meta["audio"], format="audio/mp3")
    if meta.get("pending_approval"):
        st.info("⏳ Waiting for the store owner. Open **🧑‍💼 Approvals & tickets** to approve or reject; the "
                "decision appears in this chat.")
    with st.expander("How the AI handled this"):
        path = meta.get("path") or []
        if path:
            st.markdown('<div class="timeline">' + "".join(f'<span class="step">{esc(NODES.get(n, n))}</span>'
                                                           for n in path) + "</div>", unsafe_allow_html=True)
        for s in meta.get("steps", []):
            st.caption(f"**{NODES.get(s['node'], s['node'])}** · {s['detail']}")
        for c in meta.get("citations") or []:
            st.caption(f"📎 [{c['ref']}] {c['source']}: {c['text'][:220]}…")
        risk = meta.get("risk")
        if risk:
            st.caption(f"🕵️ Behind the scenes (staff-only, shown for the demo): fraud-risk {risk['score']}/100 · "
                       f"{risk['level']} · " + "; ".join(risk["reasons"]))


def support() -> None:
    custs = backend.customers(store)
    if store == DEMO:
        cmap = {cid: v for cid, v in DEMO_CUSTOMERS.items()}
    else:
        cmap = {c["customer_id"]: (c["name"], c["city"] or "", "🙂") for c in custs[:15]}
    if not cmap:
        st.warning("This store has no customers yet.")
        return
    with st.sidebar:
        st.markdown('<div class="section">Chat as customer</div>', unsafe_allow_html=True)
        customer = st.selectbox("Customer", list(cmap), label_visibility="collapsed",
                                format_func=lambda c: f"{cmap[c][2]} {cmap[c][0]} · {cmap[c][1]}",
                                key=f"cust_{store}")
        read_aloud = st.toggle("🔊 Read replies aloud", help="Speaks replies in the customer's language")
        if st.button("➕ New conversation", width="stretch"):
            st.session_state.pop(f"thread_{store}_{customer}", None)
            st.rerun()
        st.markdown('<div class="section">📦 Their orders</div>', unsafe_allow_html=True)
        for o in backend.orders(store, customer)[:6]:
            label, colour = STATUS.get(o["status"], (o["status"].replace("_", " ").title(), "gray"))
            if o.get("is_delayed"):
                label, colour = "Delayed", "red"
            when = f"Delivered {o['delivered_date']}" if o.get("delivered_date") else f"ETA {o.get('expected_date') or '-'}"
            st.markdown(f'<div class="card"><div class="row"><span class="oid">{esc(o["order_id"])}</span>'
                        f'{badge(label, colour)}</div><div class="prod">{esc(o["product"])}</div>'
                        f'<div class="meta">{inr(o["amount"])} · {esc(o["payment_method"])} · {esc(when)}</div></div>',
                        unsafe_allow_html=True)
    name, city, emoji = cmap[customer]
    hero(f"{names[store]} · Customer support",
         f"You're chatting as <b>{esc(name)}</b>. Type, <b>speak</b> 🎙️ (Telugu, Hindi, Tamil...) or <b>attach a "
         "photo</b> 📸. The agent follows this store's own rules and asks the owner before big or unusual refunds.",
         ["🎙️ Voice in Indian languages", "📸 AI photo check", "🕵️ Fraud-risk agent", "🛡️ Guardrails"])
    key = f"thread_{store}_{customer}"
    thread_id = st.session_state.get(key)
    metas = st.session_state.setdefault("meta", {})
    messages = backend.thread(store, customer, thread_id) if thread_id else []
    if store == DEMO:
        scenarios = DEMO_SCENARIOS[customer]
    else:
        own = backend.orders(store, customer)
        o1 = own[0]["order_id"] if own else "my order"
        scenarios = [("📦 Track", "Order lookup", f"Where is {o1}?"), ("↩️ Return", "Uses your store rules",
                     f"I want to return {o1}"), ("📚 Policy", "Answers from your policy", "How long do refunds take?"),
                     ("😡 Escalate", "Hands over to you", "I want to talk to the owner")]
    clicked = None
    if not messages:
        st.markdown('<div class="section">Try a scenario</div>', unsafe_allow_html=True)
        for col, (title, desc, msg) in zip(st.columns(4), scenarios):
            with col, st.container(border=True):
                st.markdown(f"**{title}**")
                st.caption(desc)
                if st.button("Try it →", key=f"sc_{store}_{customer}_{title}", width="stretch"):
                    clicked = msg
    ameta = metas.get(thread_id, []) if thread_id else []
    i = 0
    for m in messages:
        with st.chat_message(m["role"], avatar=emoji if m["role"] == "user" else "🛍️"):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                if i < len(ameta) and ameta[i]:
                    render_meta(ameta[i])
                i += 1
    photo, mime, pre = None, "image/jpeg", []
    entry = st.chat_input(f"Message as {name.split()[0]}: type, 🎙️ speak or 📎 attach a photo", accept_file=True,
                          file_type=["jpg", "jpeg", "png", "webp"], accept_audio=True)
    prompt = clicked
    if entry:
        prompt = (entry.text or "").strip()
        if entry.files:
            photo, mime = entry.files[0].getvalue(), entry.files[0].type or "image/jpeg"
        if getattr(entry, "audio", None) is not None:
            try:
                with st.spinner("🎙️ Listening..."):
                    heard = backend.transcribe(store, customer, entry.audio.getvalue())
                pre.append({"node": "voice", "detail": f"heard: “{heard}”"})
                prompt = f"{prompt} {heard}".strip()
            except NotImplementedError:
                st.warning("🎙️ Voice needs live AI. Add an `LLM_API_KEY` secret (free Groq key) to switch it on.")
            except Exception as err:
                st.warning(f"Couldn't understand the recording ({type(err).__name__}). Please try again or type.")
        if photo and not prompt:
            prompt = "Please check this photo of my item."
    if prompt:
        with st.chat_message("user", avatar=emoji):
            st.markdown(prompt)
            if photo:
                st.image(photo, width=220)
        with st.chat_message("assistant", avatar="🛍️"):
            status = st.status("The AI agents are working on it...", expanded=False)
            final, steps = None, list(pre)
            for ev in backend.stream(store, customer, prompt, thread_id, photo, mime):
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
            render_meta(meta)
        tid = final["thread_id"]
        st.session_state[key] = tid
        count = sum(1 for m in backend.thread(store, customer, tid) if m["role"] == "assistant")
        lst = metas.setdefault(tid, [])
        lst.extend([None] * (count - 1 - len(lst)))
        lst.append(meta)
        st.rerun()


# ================================================================ COD risk
def cod_risk() -> None:
    hero("COD risk agent", "Scores every Cash-on-Delivery order <b>before it ships</b> using your own history: "
         "pincode refusal rates, the buyer's past behaviour, address quality and order patterns. Confirm the risky "
         "ones and stop paying shipping both ways.", ["📍 Pincode history", "👤 Buyer history", "🏠 Address check",
                                                      "💬 WhatsApp confirmation"])
    data = backend.cod_queue(store)
    q = data["orders"]
    high = [o for o in q if o["level"] == "high"]
    c = st.columns(4)
    kpi(c[0], "COD orders to ship", str(len(q)), f"{inr(sum(o['amount'] for o in q))} total")
    kpi(c[1], "High risk", str(len(high)), f"{inr(sum(o['amount'] for o in high))} at stake")
    kpi(c[2], "Your COD refusal rate", "-" if data["cod_rto_rate"] is None else f"{data['cod_rto_rate']:.0%}",
        "past COD orders returned (RTO)")
    kpi(c[3], "Prepaid refusal rate", "-" if data["prepaid_rto_rate"] is None else f"{data['prepaid_rto_rate']:.0%}",
        "why nudging to UPI pays off")
    if not q:
        st.success("No COD orders waiting to ship.")
        return
    st.write("")
    lang = st.radio("Message language", ["english", "hindi"], horizontal=True,
                    format_func=lambda x: "English" if x == "english" else "English + हिन्दी")
    for o in q:
        with st.container(border=True):
            a, b = st.columns([3, 1])
            a.markdown(f'<div class="row" style="justify-content:flex-start"><span class="oid">{esc(o["order_id"])}</span>'
                       f'&nbsp;{badge(f"{o["level"].title()} risk · {o["score"]}/100", RISK[o["level"]])}</div>'
                       f'<div class="prod">{esc(o["product"])} · {esc(o.get("customer_name"))} · {esc(o.get("city"))}'
                       f'</div><div class="meta">📍 {esc(o.get("address"))} · {esc(o.get("pincode"))}</div>',
                       unsafe_allow_html=True)
            b.markdown(f"<div style='text-align:right;font-size:22px;font-weight:800'>{inr(o['amount'])}</div>"
                       f"<div class='meta' style='text-align:right'>expected RTO loss ≈ {inr(o['expected_loss_inr'])}"
                       f"</div>", unsafe_allow_html=True)
            for r in o["reasons"]:
                st.markdown(f'<div class="reason">• {esc(r)}</div>', unsafe_allow_html=True)
            st.markdown(f"**👉 {o['action']}**")
            if o["level"] != "low" and st.button("💬 Draft WhatsApp confirmation", key=f"msg_{o['order_id']}"):
                st.session_state[f"msgtxt_{store}_{o['order_id']}"] = backend.cod_message(store, o, lang)
            txt = st.session_state.get(f"msgtxt_{store}_{o['order_id']}")
            if txt:
                st.code(txt, language=None, wrap_lines=True)


# ================================================================ return insights
def return_insights() -> None:
    hero("Returns analyst", "Reads every return reason and complaint, finds the <b>root cause per product</b>, and "
         "tells you exactly what to fix, with the money it saves.", ["🔎 Root causes", "✍️ Listing fixes",
                                                                    "₹ Savings estimate"])
    rep = backend.insights(store)
    s = rep["summary"]
    c = st.columns(4)
    kpi(c[0], "Return rate", f"{s['return_rate']:.0%}", f"{s['returns']} returns · last {rep['days']} days")
    kpi(c[1], "Refunded", inr(s["refunded_inr"]), "money given back")
    kpi(c[2], "Lost to COD refusals", inr(s["rto_loss_inr"]), f"{s['rto_orders']} RTO shipments")
    kpi(c[3], "Savings found", f"{inr(s['est_monthly_saving_inr'])}/mo", "if you apply the fixes below")
    if s["top_themes"]:
        st.markdown('<div class="section">Why customers return things</div>', unsafe_allow_html=True)
        st.bar_chart(s["top_themes"], horizontal=True, height=220, color="#4338CA")
        st.caption(f"Reasons grouped by {'AI' if s['classified_by'] == 'ai' else 'keyword rules (demo mode)'}.")
    st.markdown('<div class="section">Products to fix, biggest savings first</div>', unsafe_allow_html=True)
    few = [p["product"] for p in rep["products"] if p["returns"] and p["low_sample"]]
    for p in rep["products"]:
        if not p["returns"] or p["low_sample"]:
            continue
        colour = "red" if p["return_rate"] >= 0.3 else "amber" if p["return_rate"] >= 0.15 else "green"
        with st.expander(f"{p['product']} · {p['return_rate']:.0%} returned · mostly {p['top_theme']} · "
                         f"save ~{inr(p['est_monthly_saving_inr'])}/mo", expanded=p is rep["products"][0]):
            a, b, c2 = st.columns(3)
            a.markdown(f"{badge(f'{p['return_rate']:.0%} return rate', colour)}<div class='meta'>{p['returns']} of "
                       f"{p['delivered']} delivered</div>", unsafe_allow_html=True)
            b.markdown(f"**{p['top_share']:.0%}** say *{p['top_theme']}*")
            c2.markdown(f"Refunded **{inr(p['refunded_inr'])}** · COD refused **{p['rto']}**")
            st.caption("Customers said: " + " · ".join(f"“{e}”" for e in p["examples"]))
            st.markdown(f"**👉 Fix:** {p['fix']}")
            if st.button("✍️ Draft the listing text", key=f"fix_{p['product']}"):
                st.session_state[f"fixtxt_{store}_{p['product']}"] = backend.listing_fix(store, p)
            t = st.session_state.get(f"fixtxt_{store}_{p['product']}")
            if t:
                st.code(t, language=None, wrap_lines=True)
    if few:
        st.caption("Not enough sales yet to judge (fewer than 5 delivered): " + ", ".join(few))


# ================================================================ ask your data
def ask_data() -> None:
    hero("Ask your data", "Ask about your business in plain words. The AI writes a <b>read-only</b> query, runs it on "
         "your store's data and explains the answer. It can never change your data or read customers' phone "
         "numbers, emails or addresses.", ["🔒 Read-only", "🙈 No personal data", "🧾 Shows its query"])
    examples = ["Which products are returned the most?", "What is my COD refusal (RTO) rate by city?",
                "Show my revenue by month", "What are my best-selling products?",
                "How do COD and prepaid orders compare?", "How much money did I lose to refunds in the last 30 days?"]
    cols = st.columns(3)
    for i, ex in enumerate(examples):
        if cols[i % 3].button(ex, key=f"ex{i}", width="stretch"):
            st.session_state["askq"] = ex
    q = st.text_input("Your question", key="askq", placeholder="e.g. Which city refuses the most COD orders?")
    if not live:
        st.caption("Demo mode answers the example questions. Add an AI key to ask anything.")
    if q:
        with st.spinner("Thinking..."):
            r = backend.ask(store, q)
        st.markdown(f"### {r['answer']}")
        if r["rows"]:
            import pandas as pd
            df = pd.DataFrame(r["rows"], columns=r["columns"])
            st.dataframe(df, hide_index=True, width="stretch")
            num = [c for c in df.columns[1:] if pd.api.types.is_numeric_dtype(df[c])]
            if len(df) > 1 and num:
                st.bar_chart(df.set_index(df.columns[0])[num[0]], height=260, color="#0F766E")
        if r.get("sql"):
            with st.expander("🧾 The query I ran (read-only)"):
                st.code(r["sql"], language="sql")


# ================================================================ approvals & tickets
def approvals() -> None:
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if password and st.session_state.get("dash_ok") is not True:
        hero("Approvals & tickets", "For the store owner and staff only.")
        if st.text_input("Owner password", type="password") != password:
            st.info("Enter the owner password (DASHBOARD_PASSWORD) to approve refunds.")
            return
        st.session_state["dash_ok"] = True
    hero("Approvals & tickets", "Refunds the AI wasn't allowed to approve on its own, and conversations that need a "
         "human. Every decision is posted back into the customer's chat.")
    m = backend.metrics(store)
    pending = backend.approvals(store)
    tickets = backend.tickets(store)
    if m.get("conversation_turns"):
        c = st.columns(5)
        kpi(c[0], "Messages handled", str(m["conversation_turns"]), "customer turns")
        kpi(c[1], "Resolved by AI", f"{m['automation_rate']:.0%}", "no human needed")
        kpi(c[2], "Escalated", f"{m['escalation_rate']:.0%}", "sent to you")
        kpi(c[3], "Avg response", f"{m['avg_latency_ms'] / 1000:.2f}s", f"p95 {m['p95_latency_ms'] / 1000:.2f}s")
        kpi(c[4], "AI cost", f"${m['total_cost_usd']:.4f}", f"{m['total_tokens']:,} tokens")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(f'<div class="section">⏳ Refunds waiting for you {badge(str(len(pending)), "amber")}</div>',
                    unsafe_allow_html=True)
        if not pending:
            st.success("All caught up: no refunds waiting.")
        reviewer = st.text_input("Your name", value="Store owner") if pending else "Store owner"
        for r in pending:
            with st.container(border=True):
                a, b = st.columns([3, 1])
                a.markdown(f"**{r['product']}** · `{r['order_id']}`  \n{r['customer_name']} · {r['payment_method']}")
                b.markdown(f"<div style='text-align:right;font-size:22px;font-weight:800'>{inr(r['amount'])}</div>",
                           unsafe_allow_html=True)
                st.caption(f"Customer's reason: “{r['reason']}” · ref {r['refund_id']}")
                level = r.get("risk_level") or "low"
                why = "Above your auto-approve limit" if r.get("risk_level") != "high" else "Flagged by the fraud-risk agent"
                st.markdown(f'{badge(f"Fraud risk: {level.title()} · {r.get("risk_score") or 0}/100", RISK.get(level, "gray"))}'
                            f' &nbsp;<span class="meta">{esc(why)}</span>', unsafe_allow_html=True)
                for reason in r.get("risk_reasons") or []:
                    st.markdown(f'<div class="reason">• {esc(reason)}</div>', unsafe_allow_html=True)
                ev, img = r.get("evidence"), backend.evidence(r.get("photo_path"))
                if img or ev:
                    p1, p2 = st.columns([1, 3])
                    if img:
                        p1.image(img, width=120)
                    if ev:
                        p2.caption(f"📸 AI photo check: {'damage visible' if ev.get('damaged') else 'no visible damage'}"
                                   f" ({ev.get('confidence', 0):.0%}): {ev.get('description', '')}")
                note = st.text_input("Note to customer (optional)", key=f"note_{r['refund_id']}")
                x, y, _ = st.columns([1, 1, 3])
                if x.button("✅ Approve", key=f"ap_{r['refund_id']}", type="primary", width="stretch"):
                    backend.decide(store, r["refund_id"], "approve", reviewer, note)
                    st.toast("Approved. The customer has been notified in their chat.")
                    st.rerun()
                if y.button("Reject", key=f"rj_{r['refund_id']}", width="stretch"):
                    backend.decide(store, r["refund_id"], "reject", reviewer, note)
                    st.toast("Rejected. The customer has been notified.")
                    st.rerun()
    with right:
        st.markdown(f'<div class="section">🎫 Open tickets {badge(str(len(tickets)), "red")}</div>',
                    unsafe_allow_html=True)
        if not tickets:
            st.caption("No open tickets.")
        for t in tickets:
            colour = {"high": "red", "medium": "amber"}.get(t["priority"], "gray")
            st.markdown(f'<div class="card"><div class="row"><span class="oid">{esc(t["ticket_id"])}</span>'
                        f'{badge(t["priority"].title() + " priority", colour)}</div><div class="prod">'
                        f'{esc(t["customer_name"])}{" · " + esc(t["order_id"]) if t.get("order_id") else ""} · '
                        f'{esc(t["category"])}</div><div class="meta">{esc(t["summary"])[:220]}</div></div>',
                        unsafe_allow_html=True)
        if store == DEMO and st.button("↺ Reset demo data"):
            backend.reset(store)
            st.session_state.pop("meta", None)
            for k in [k for k in st.session_state if k.startswith("thread_")]:
                st.session_state.pop(k)
            st.toast("Demo data restored.")
            st.rerun()


# ================================================================ store setup
def rules_editor(rules: dict, key: str) -> dict:
    cats = sorted(set(rules["return_window_days"]) | {"fashion", "electronics", "home", "beauty", "jewellery",
                                                      "books", "grocery"})
    st.markdown("**Return window per category (days)**")
    cols = st.columns(4)
    windows = {}
    for i, cat in enumerate(cats):
        val = cols[i % 4].number_input(cat.replace("_", " ").title(), 0, 90,
                                       int(rules["return_window_days"].get(cat, rules["default_return_window_days"])),
                                       key=f"{key}_w_{cat}")
        windows[cat] = int(val)
    a, b, c = st.columns(3)
    default = a.number_input("Any other category (days)", 0, 90, int(rules["default_return_window_days"]),
                             key=f"{key}_def")
    limit = b.number_input("Auto-approve refunds up to ₹", 0, 100000, int(rules["auto_refund_limit_inr"]), step=100,
                           key=f"{key}_lim")
    dmg = c.number_input("Report damage within (days)", 0, 30, int(rules["damage_report_days"]), key=f"{key}_dmg")
    nonret = st.multiselect("Non-returnable categories", sorted(set(cats) | {"personal_care", "gift_card"}),
                            default=rules["non_returnable_categories"], key=f"{key}_nr")
    return {"return_window_days": {k: v for k, v in windows.items() if k not in nonret},
            "default_return_window_days": int(default), "non_returnable_categories": nonret,
            "damage_report_days": int(dmg), "auto_refund_limit_inr": int(limit),
            "cancellable_statuses": rules.get("cancellable_statuses", ["placed", "packed"]),
            "cod_available": rules.get("cod_available", True)}


def setup() -> None:
    hero("Store setup", "Bring your own store in 2 minutes: paste your return policy, upload your orders, and the "
         "onboarding agent turns your policy into rules the support agent follows. You review everything first.",
         ["📄 Policy → rules", "🔒 Private database per store", "✅ You approve the rules"])
    tab_new, tab_rules = st.tabs(["➕ Add a new store", f"📋 Rules for {names[store]}"])
    with tab_rules:
        rules = backend.rules(store)
        edited = rules_editor(rules, f"edit_{store}")
        if st.button("💾 Save rules", type="primary"):
            backend.update_rules(store, edited)
            st.success("Saved. The support agent uses the new rules from the next message.")
    with tab_new:
        sample_policy = (ROOT / "data" / "sample_store" / "policy.md").read_text(encoding="utf-8")
        sample_csv = (ROOT / "data" / "sample_store" / "orders.csv").read_text(encoding="utf-8")
        st.caption("No data handy? Use the sample saree shop below, or download the CSV template.")
        st.download_button("⬇️ Sample orders CSV", sample_csv, "sample_orders.csv", "text/csv")
        name = st.text_input("Store name", value="Kalamkari Kraft")
        category = st.selectbox("What do you sell?", ["fashion", "electronics", "home", "beauty", "jewellery",
                                                      "grocery", "multi-category"])
        policy = st.text_area("Your return & refund policy (copy it from your website)", value=sample_policy,
                              height=200)
        up = st.file_uploader("Your orders (CSV export)", type=["csv"],
                              help="Required columns: order_id, customer_name, phone, product, amount. Optional: "
                                   "category, payment_method, status, order_date, delivered_date, city, address, "
                                   "pincode, return_reason")
        if st.button("🤖 Read my policy", type="primary"):
            with st.spinner("The onboarding agent is reading your policy..."):
                st.session_state["proposed"] = backend.extract_rules(policy)
        if "proposed" in st.session_state:
            proposed, how = st.session_state["proposed"]
            st.success(f"Here's what I understood ({'AI' if how == 'ai' else 'rules of thumb, demo mode'}). "
                       "Check and edit before going live:")
            final = rules_editor(proposed, "new")
            if st.button("🚀 Create store", type="primary"):
                csv_text = up.getvalue().decode("utf-8-sig") if up else sample_csv
                try:
                    sid = backend.create_store(name, category, policy, csv_text, final)
                except Exception as err:
                    st.error(f"Couldn't create the store: {err}")
                else:
                    st.session_state.pop("proposed", None)
                    go("🏠 Overview", switch_store=sid)
                    st.toast(f"{name} is live! 🎉")
                    st.rerun()


# ================================================================ how it works
FLOW = """digraph G {
  rankdir=LR; bgcolor="transparent"; compound=true;
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, color="#C7D2FE", fillcolor="#EEF2FF"];
  edge [color="#9CA3AF", fontname="Helvetica", fontsize=9];
  seller [label="Seller\\npolicy + orders CSV", fillcolor="#FCE7F3", color="#FBCFE8"];
  onb [label="🤖 Onboarding agent\\npolicy → StoreRules", fillcolor="#E0F2FE", color="#BAE6FD"];
  store [label="🔒 Store tenant\\nown DB · vectors · rules", fillcolor="#F1F5F9", color="#CBD5E1"];
  seller -> onb -> store [label="seller approves"];
  subgraph cluster_agents { label="AI operations team"; style="rounded,dashed"; color="#C7D2FE"; fontname="Helvetica";
    sup [label="💬 Support agent\\nLangGraph · RAG · voice · photo"];
    fraud [label="🕵️ Fraud-risk agent", fillcolor="#FEE2E2", color="#FECACA"];
    rto [label="📦 COD RTO-risk agent", fillcolor="#FEF3C7", color="#FDE68A"];
    ret [label="📈 Returns analyst", fillcolor="#DCFCE7", color="#BBF7D0"];
    ana [label="🧠 Data analyst\\nsafe text-to-SQL"]; }
  store -> sup; store -> rto; store -> ret; store -> ana; sup -> fraud;
  owner [label="🧑‍💼 Owner\\napprovals · fixes · confirmations", fillcolor="#FCE7F3", color="#FBCFE8"];
  fraud -> owner; rto -> owner; ret -> owner; sup -> owner [label="big refunds"];
}"""


def how() -> None:
    hero("How SellerPilot works", "Big platforms build AI support, fraud and returns tooling in-house. SellerPilot "
         "packages it as an AI operations team any small seller can switch on, with each store fully isolated.")
    st.graphviz_chart(FLOW, width="stretch")
    rows = [("🤖 Onboarding agent", "Reads the seller's own policy and proposes machine-checkable rules (return windows, "
             "non-returnable items, approval limits). The seller reviews them; from then on money decisions are code."),
            ("💬 Support agent", "LangGraph workflow with RAG over the store's policy, voice in Indian languages, AI photo "
             "checks, guardrails, and human approval above the store's limit."),
            ("🕵️ Fraud-risk agent", "Explainable score from refund history, refund rate and photo evidence; high risk "
             "goes to the owner, the customer only hears 'routine check'."),
            ("📦 COD RTO-risk agent", "Scores Cash-on-Delivery orders before dispatch from pincode history, buyer "
             "history and address quality; drafts WhatsApp confirmations."),
            ("📈 Returns analyst", "Groups return reasons into root causes per product and drafts listing fixes with ₹ "
             "savings."),
            ("🧠 Data analyst", "Plain-English questions → validated, read-only SQL with a SQLite authorizer that "
             "blocks writes and blanks personal data.")]
    for (t1, d1), (t2, d2) in zip(rows[::2], rows[1::2]):
        a, b = st.columns(2)
        with a, st.container(border=True):
            st.markdown(f"**{t1}**")
            st.caption(d1)
        with b, st.container(border=True):
            st.markdown(f"**{t2}**")
            st.caption(d2)
    st.caption("Stack: Python · LangGraph · Groq/OpenAI-compatible LLMs · Whisper · Qdrant + BM25 · SQLite "
               "(database-per-tenant) · Pydantic · FastAPI · MCP · Streamlit · pytest · Docker")
    st.link_button("⭐ View the code on GitHub", GITHUB_URL)


{"🏠 Overview": overview, "💬 Customer support": support, "📦 COD risk": cod_risk,
 "📈 Return insights": return_insights, "🧠 Ask your data": ask_data, "🧑‍💼 Approvals & tickets": approvals,
 "⚙️ Store setup": setup, "ℹ️ How it works": how}.get(page, overview)()
