"""SellerPilot web UI: an AI operations team for small Indian sellers.

    streamlit run ui/app.py            # everything in one process (no API needed)
    API_URL=http://localhost:8000 streamlit run ui/app.py   # production-style: UI calls FastAPI
"""
from __future__ import annotations

import html
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import math
import re
from urllib.parse import quote

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import HttpBackend, LocalBackend, load_secrets_into_env  # noqa: E402
from scene3d import parcel_scene  # noqa: E402

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
from supportpilot.accounts import PLANS, TRIAL_DAYS, LimitError  # noqa: E402
from supportpilot.rto import whatsapp_link  # noqa: E402
from supportpilot.shopify import ShopifyError  # noqa: E402

st.set_page_config(page_title="SellerPilot · AI ops team for small sellers", page_icon="🛍️", layout="wide",
                   initial_sidebar_state="expanded")
load_secrets_into_env()

ROOT = Path(__file__).resolve().parents[1]
GITHUB_URL = os.getenv("GITHUB_URL", "https://github.com/Vamsi14042006/supportpilot")
DEMO = "shopverse"
APP_VERSION = "sellerpilot-4.3"

# ---------------------------------------------------------------- design tokens
INK, MUTED, GRID = "#132A2C", "#5E6F70", "#E4EAE8"
PEACOCK, MARIGOLD = "#008E99", "#C97A0A"          # chart series (validated: CVD-safe, 3:1 on white)
BODY_FONT = "Mukta"

DEMO_CUSTOMERS = {
    "C001": ("Priya Sharma", "Bengaluru", "👩🏽‍💼"), "C002": ("Rahul Verma", "Delhi", "👨🏽‍💻"),
    "C003": ("Ananya Iyer", "Chennai", "👩🏽‍🎓"), "C004": ("Karan Mehta", "Mumbai", "🧔🏽"),
}
DEMO_SCENARIOS = {
    "C001": [("📦 Track an order", "Live order lookup", "Where is my order ORD-1003?"),
             ("💸 Small refund", "Auto-approved by store rules", "I want a refund for ORD-1002, size doesn't fit"),
             ("🧑‍💼 Big refund", "Needs your approval", "Refund ORD-1001, the left earbud stopped charging"),
             ("🗣️ Hinglish", "Understands mixed language", "mera order ORD-1003 kab aayega?")],
    "C002": [("🥫 Damaged item", "Policy exception rule", "Return ORD-1004, the rice packet arrived torn and damaged"),
             ("⏰ Late return", "Return window expired", "Refund ORD-1005 please"),
             ("✖️ Cancel order", "Cancels before shipping", "Cancel ORD-1006"),
             ("📚 Policy question", "Answers from your policy", "How long do UPI refunds take?")],
    "C003": [("🚚 Late delivery", "Opens a courier ticket", "Where is ORD-1007? It's late"),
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
    "guard_input": "Safety check", "triage": "Understand", "clarify": "Ask which order",
    "order_lookup": "Find order", "order_status": "Track", "refund_check": "Store rules",
    "auto_refund": "Refund", "request_approval": "Ask owner", "cancel": "Cancel",
    "escalate": "Ticket", "cache_lookup": "Cache", "policy_agent": "Search policy",
    "compose": "Write reply", "guard_output": "Verify reply", "photo_check": "Photo check",
    "voice": "Speech to text",
}
STATUS = {"delivered": ("Delivered", "green"), "in_transit": ("In transit", "blue"), "placed": ("Placed", "amber"),
          "packed": ("Packed", "amber"), "shipped": ("Shipped", "blue"), "cancelled": ("Cancelled", "gray"),
          "rto": ("Returned (RTO)", "red")}
LANG_NAMES = {"telugu": "తెలుగు", "hindi": "हिन्दी", "tamil": "தமிழ்", "kannada": "ಕನ್ನಡ", "malayalam": "മലയാളം",
              "bengali": "বাংলা", "marathi": "मराठी", "hinglish": "Hinglish", "english": "English"}
RISK = {"high": "red", "medium": "amber", "low": "green"}

CSS = """
<style>
.block-container {padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1180px;}
h1, h2, h3 {letter-spacing: -0.015em;}

/* sidebar brand */
.brand {display:flex; align-items:center; gap:12px; margin: 2px 0 14px 0;}
.brand .mark {width:38px; height:38px; border-radius:50%; background:#F2B53A; color:#0B3438; display:flex;
  align-items:center; justify-content:center; font: 800 21px 'Bricolage Grotesque', sans-serif; flex: none;}
.brand b {font: 750 1.25rem/1.1 'Bricolage Grotesque', sans-serif; color:#FFFFFF; display:block;}
.brand small {color:#A9C3BF; font-size: 0.8rem;}
.mode {display:inline-flex; align-items:center; gap:7px; font-size: 0.8rem; color:#CFE0DC; margin: 0 0 6px 0;}
.mode i {width:8px; height:8px; border-radius:50%; display:inline-block;}
.mode.live i {background:#4ADE80;} .mode.demo i {background:#F2B53A;}
.live {display:flex; align-items:center; gap:8px; font-size:0.8rem; color:#CFE0DC; background:#14474C;
  border:1px solid #23565A; border-radius:10px; padding:7px 10px; margin: 8px 0 0 0;}
.live i {width:8px; height:8px; border-radius:50%; background:#4ADE80; box-shadow:0 0 0 0 rgba(74,222,128,.7);
  animation: pulse 2s infinite;}
.live.err i {background:#F87171; animation:none;}
@keyframes pulse {0% {box-shadow:0 0 0 0 rgba(74,222,128,.6);} 70% {box-shadow:0 0 0 8px rgba(74,222,128,0);}
  100% {box-shadow:0 0 0 0 rgba(74,222,128,0);}}
@media (prefers-reduced-motion: reduce) {.live i {animation:none;}}
.navlabel {font-size: 0.75rem; color:#8FB0AB; margin: 14px 0 2px 2px; font-weight: 600;}

/* page header */
.ph {margin: 0 0 20px 0;}
.ph h1 {font-size: 2.1rem; line-height: 1.15; margin: 0; padding: 0;}
.ph p {color:#5E6F70; margin: 6px 0 0 0; font-size: 1.02rem; max-width: 68ch;}

/* KPI strip: one panel split by rules, not four identical cards */
.strip {display:flex; background:#FFFFFF; border:1px solid #DCE4E2; border-radius:14px; margin: 0 0 22px 0;}
.strip > div {flex:1 1 0; padding: 14px 20px; border-left: 1px solid #E7EDEB; min-width: 0;}
.strip > div:first-child {border-left: none;}
.strip .l {font-size: 0.85rem; color:#5E6F70;}
.strip .v {font: 700 1.75rem/1.2 'Bricolage Grotesque', sans-serif; color:#132A2C; margin-top: 2px;}
.strip .v.risk {color:#B4321F;} .strip .v.good {color:#0E7A55;}
.strip .h {font-size: 0.8rem; color:#7D8C8D;}
@media (max-width: 760px) {
  .strip {flex-wrap: wrap;}
  .strip > div {flex: 1 1 50%; border-left: none; border-top: 1px solid #E7EDEB;}
  .strip > div:nth-child(-n+2) {border-top: none;}
  .ph h1 {font-size: 1.7rem;}
}

/* "needs you today" list: the one loud element on the overview */
.todo {display:flex; align-items:center; gap:14px; background:#FFFFFF; border:1px solid #DCE4E2;
  border-left: 5px solid #F2B53A; border-radius: 12px; padding: 12px 16px; min-height: 58px;}
.todo .t {flex:1; font-size: 1rem; color:#132A2C; line-height: 1.35;}
.todo .t small {display:block; color:#5E6F70; font-size: 0.85rem;}
.todo .amt {font: 700 1.05rem 'Bricolage Grotesque', sans-serif; color:#132A2C; white-space: nowrap;}

.sec {font: 650 1.15rem 'Bricolage Grotesque', sans-serif; color:#132A2C; margin: 26px 0 10px 0;}
.sub {color:#5E6F70; font-size: 0.9rem; margin: -6px 0 10px 0;}

.badge {display:inline-block; padding: 1px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
        line-height: 22px; white-space: nowrap;}
.badge.green {background:#E1F4EC; color:#0E6B4B;} .badge.blue {background:#E2F0F7; color:#155E85;}
.badge.amber {background:#FCEFD6; color:#8A4B05;} .badge.red {background:#FBE4DF; color:#9B2C1A;}
.badge.gray {background:#EDF1F0; color:#43534F;} .badge.purple {background:#ECEBFA; color:#4A3F9E;}

.card {border: 1px solid #DCE4E2; border-radius: 12px; padding: 10px 12px; margin-bottom: 8px; background:#FFFFFF;}
[data-testid="stSidebar"] .card {background:#14474C; border-color:#23565A;}
[data-testid="stSidebar"] .card .prod {color:#F1F7F5;} [data-testid="stSidebar"] .card .meta {color:#A9C3BF;}
[data-testid="stSidebar"] .card .oid {color:#F2B53A;}
.row {display:flex; justify-content: space-between; align-items:center; gap: 8px;}
.oid {font-weight: 700; font-size: 0.85rem; color:#0B6E75;}
.prod {font-size: 0.95rem; margin-top: 2px; color:#132A2C;}
.meta {font-size: 0.82rem; color:#5E6F70; margin-top: 2px;}
.timeline {display:flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 6px 0;}
.step {font-size: 0.78rem; padding: 2px 9px; border-radius: 8px; background:#EAF4F3; color:#0B4F54;}
.meta-row {font-size: 0.82rem; color:#5E6F70; display:flex; gap: 10px; align-items:center; flex-wrap: wrap;}
.reason {font-size: 0.88rem; color:#3A4A4C; margin: 2px 0; padding-left: 12px; position: relative;}
.reason:before {content:''; position:absolute; left:0; top:0.62em; width:5px; height:5px; border-radius:50%;
  background:#9DB0AE;}

/* COD risk score block */
.order {display:flex; gap:16px; align-items:flex-start;}
.score {flex:none; width:74px; border-radius:12px; text-align:center; padding: 8px 0 6px 0;}
.score b {display:block; font: 750 1.7rem/1 'Bricolage Grotesque', sans-serif;}
.score span {font-size: 0.72rem; font-weight: 600;}
.score.high {background:#FBE4DF; color:#9B2C1A;} .score.medium {background:#FCEFD6; color:#8A4B05;}
.score.low {background:#E1F4EC; color:#0E6B4B;}
.order .body {flex:1; min-width:0;}
.order .amt {font: 700 1.3rem 'Bricolage Grotesque', sans-serif; text-align:right; white-space:nowrap;}
.action {margin-top: 8px; font-weight: 600; font-size: 0.95rem; color:#0B4F54;}

.agent {background:#FFFFFF; border:1px solid #DCE4E2; border-radius:12px; padding: 14px 16px; height: 100%;}
.agent b {font: 650 1.02rem 'Bricolage Grotesque', sans-serif;}
.agent p {color:#5E6F70; font-size: 0.9rem; margin: 4px 0 0 0;}
div[data-testid="stChatMessage"] {border-radius: 14px;}

/* overview hero: peacock panel with a jaali (lattice screen) pattern */
.hero {position:relative; overflow:hidden; border-radius:20px; padding:28px 32px; margin:0 0 22px 0; color:#FFFFFF;
  background-color:#0B3438; background-image: JAALI; display:flex; gap:28px; align-items:flex-end;
  justify-content:space-between; flex-wrap:wrap; animation: rise .55s cubic-bezier(.2,.7,.2,1) both;}
.hero:after {content:''; position:absolute; inset:0; pointer-events:none;
  background: radial-gradient(120% 140% at 100% 0%, rgba(242,181,58,.18), transparent 55%);}
.hero > div {position:relative; z-index:1;}
.hero h1 {color:#FFFFFF; font-size:2.35rem; line-height:1.1; margin:0; padding:0;}
.hero p {color:#C3D9D5; margin:8px 0 0 0; font-size:1.02rem; max-width:52ch;}
.hero .stake {text-align:right;}
.hero .stake .k {color:#C3D9D5; font-size:0.9rem;}
.hero .stake .n {font: 800 3rem/1 'Bricolage Grotesque', sans-serif; color:#F2B53A; margin:4px 0;}
.hero .stake .s {color:#E4EFEC; font-size:0.9rem;}
.hero .stake .s b {color:#7EE2B0;}
@keyframes rise {from {opacity:0; transform: translateY(10px);} to {opacity:1; transform:none;}}
@media (prefers-reduced-motion: reduce) {.hero {animation:none;}}
@media (max-width: 760px) {.hero .stake {text-align:left;} .hero h1 {font-size:1.8rem;}}
.strip .sp {margin-top:6px; height:30px;}
.todo .ic {flex:none; width:38px; height:38px; border-radius:50%; background:#FDF3DC; display:flex;
  align-items:center; justify-content:center; font-size:18px;}
.lead {font-size:1.12rem; color:#C3D9D5; max-width:56ch; margin:10px 0 0 0;}
.hero.big {padding:44px 40px; align-items:center;}
.hero.big h1 {font-size:2.9rem; max-width:18ch;}
.hero .facts {display:flex; gap:26px; flex-wrap:wrap;}
.hero .facts div b {display:block; font:800 2rem/1 'Bricolage Grotesque', sans-serif; color:#F2B53A;}
.hero .facts div span {font-size:0.85rem; color:#C3D9D5;}
.grid3 {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:14px; margin: 4px 0 8px 0;}
@media (max-width: 900px) {.grid3 {grid-template-columns: 1fr;}}
.agent .ico {width:40px; height:40px; border-radius:12px; display:flex; align-items:center; justify-content:center;
  font-size:20px; background:#E3F1EF; margin-bottom:10px;}
.steps {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:14px;}
@media (max-width: 900px) {.steps {grid-template-columns: 1fr;}}
.steps div {border-top: 3px solid #F2B53A; padding: 12px 2px 0 0;}
.steps b {font: 750 1.5rem 'Bricolage Grotesque', sans-serif; color:#0B6E75; display:block;}
.check {display:flex; align-items:center; gap:12px; padding:10px 14px; border-bottom:1px solid #E7EDEB;}
.check:last-child {border-bottom:none;}
.check .dot {width:26px; height:26px; border-radius:50%; flex:none; display:flex; align-items:center;
  justify-content:center; font-size:14px; font-weight:700; border:2px solid #C9D6D3; color:#7D8C8D;}
.check.done .dot {background:#0E7A55; border-color:#0E7A55; color:#fff;}
.check.done .t {color:#5E6F70; text-decoration: line-through;}
.check .t {flex:1;}
.checklist {background:#fff; border:1px solid #DCE4E2; border-radius:14px; margin: 0 0 18px 0;}
/* WhatsApp phone preview: what the customer will actually see */
.phone {width: 270px; max-width:100%; border-radius: 34px; border: 9px solid #101414; background:#101414;
  box-shadow: 0 18px 40px rgba(11,52,56,.22); overflow:hidden; margin: 6px auto 10px auto;}
.phone .pbar {background:#075E54; color:#fff; display:flex; align-items:center; gap:9px; padding: 12px 12px 10px;}
.phone .pav {width:32px; height:32px; border-radius:50%; background:#F2B53A; color:#0B3438; display:flex;
  align-items:center; justify-content:center; font: 800 15px 'Bricolage Grotesque', sans-serif;}
.phone .pbar b {display:block; font-size:0.88rem; line-height:1.1;} .phone .pbar small {font-size:0.7rem; opacity:.8;}
.phone .pchat {background:#ECE5DD; padding: 14px 10px 18px; min-height: 170px;}
.phone .bubble {background:#fff; border-radius: 0 10px 10px 10px; padding: 8px 10px 16px; font-size:0.83rem;
  color:#111B21; line-height:1.4; position:relative; max-width: 92%; white-space: pre-wrap; word-break: break-word;
  box-shadow: 0 1px 1px rgba(0,0,0,.08);}
.phone .bubble a {color:#027EB5;}
.phone .bubble .tm {position:absolute; right:8px; bottom:3px; font-size:0.62rem; color:#667781;}
.phone .to {font-size:0.72rem; color:#667781; text-align:center; margin-bottom:8px;}
.ask {background:#0B3438; background-image: JAALI; border-radius:18px; padding:20px 24px; color:#fff; margin:0 0 16px 0;}
.ask h1 {color:#fff; font-size:2rem; margin:0;} .ask p {color:#C3D9D5; margin:6px 0 0 0;}
.feed {font-size:0.88rem; color:#3A4A4C; padding:7px 0; border-bottom:1px solid #E7EDEB;}
.feed small {color:#7D8C8D; display:block;}
.ringwrap {flex:none; text-align:center; width:78px;}
.ringwrap span {display:block; font-size:0.72rem; font-weight:600; margin-top:-2px;}
/* depth: layered shadows and a gentle lift on hover (no motion for reduced-motion users) */
.strip {box-shadow: 0 1px 2px rgba(11,52,56,.06), 0 8px 24px -12px rgba(11,52,56,.18);}
.strip > div {transition: transform .25s ease, background .25s ease; border-radius: 12px;}
.strip > div:hover {transform: perspective(700px) translateZ(14px) rotateX(3deg); background:#F7FBFA;}
.agent {box-shadow: 0 1px 2px rgba(11,52,56,.05), 0 10px 26px -16px rgba(11,52,56,.25);
        transition: transform .3s cubic-bezier(.2,.8,.2,1), box-shadow .3s;}
.agent:hover {transform: perspective(800px) rotateX(4deg) rotateY(-3deg) translateY(-4px);
        box-shadow: 0 2px 4px rgba(11,52,56,.06), 0 22px 40px -18px rgba(11,52,56,.35);}
.agent .ico {box-shadow: inset 0 -3px 0 rgba(0,0,0,.08), 0 6px 14px -6px rgba(11,110,117,.45);}
.hero {box-shadow: 0 24px 50px -28px rgba(7,35,38,.7);}
.welcome {display:flex; gap:10px; flex-wrap:wrap; margin:-6px 0 16px 0;}
.welcome span {background:#E3F1EF; color:#0B4F54; border-radius:999px; padding:4px 12px; font-size:.88rem;}
@media (prefers-reduced-motion: reduce) {.strip > div:hover, .agent:hover {transform:none;}}
</style>
"""
def _jaali() -> str:
    """A tileable lattice screen (jaali) as an inline SVG background."""
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='48' height='48' viewBox='0 0 48 48'>"
           "<g fill='none' stroke='#F2B53A' stroke-opacity='0.13' stroke-width='1.2'>"
           "<circle cx='24' cy='24' r='11'/><path d='M24 4 L44 24 L24 44 L4 24 Z'/>"
           "<circle cx='0' cy='0' r='11'/><circle cx='48' cy='0' r='11'/><circle cx='0' cy='48' r='11'/>"
           "<circle cx='48' cy='48' r='11'/></g></svg>")
    return f'url("data:image/svg+xml,{quote(svg)}")'


st.markdown(CSS.replace("JAALI", _jaali()), unsafe_allow_html=True)


# ---------------------------------------------------------------- small helpers
def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def badge(text: str, colour: str) -> str:
    return f'<span class="badge {colour}">{esc(text)}</span>'


def inr(x) -> str:
    return f"₹{int(x or 0):,}"


def header(title: str, text: str = "") -> None:
    st.markdown(f'<div class="ph"><h1>{esc(title)}</h1>{f"<p>{text}</p>" if text else ""}</div>',
                unsafe_allow_html=True)


def strip(items: list[tuple]) -> None:
    """items: (label, value, hint[, tone[, sparkline_svg]]) where tone is '', 'risk' or 'good'."""
    cells = "".join(f'<div><div class="l">{esc(i[0])}</div><div class="v {i[3] if len(i) > 3 else ""}">'
                    f'{esc(i[1])}</div><div class="h">{esc(i[2])}</div>{i[4] if len(i) > 4 else ""}</div>'
                    for i in items)
    st.markdown(f'<div class="strip">{cells}</div>', unsafe_allow_html=True)


def spark(values: list, colour: str = PEACOCK, w: int = 140, h: int = 30) -> str:
    """Inline sparkline: area + line + last point. Recessive, no axes; the tile's number carries the value."""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    pts = [(2 + i * (w - 6) / (len(vals) - 1), h - 3 - (v - lo) / rng * (h - 8)) for i, v in enumerate(vals)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"M{pts[0][0]:.1f},{h} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f" L{pts[-1][0]:.1f},{h} Z"
    x, y = pts[-1]
    return (f'<svg class="sp" viewBox="0 0 {w} {h}" width="100%" height="{h}" preserveAspectRatio="none" '
            f'role="img" aria-label="trend over the last {len(vals)} months"><path d="{area}" fill="{colour}" '
            f'fill-opacity="0.12"/><polyline points="{line}" fill="none" stroke="{colour}" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>'
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{colour}"/></svg>')


RING = {"high": "#C8372D", "medium": "#C97A0A", "low": "#0E7A55"}


def ring(score: int, level: str, label: str) -> str:
    """Circular score gauge (0-100)."""
    r, c = 27, 2 * math.pi * 27
    col = RING.get(level, MUTED)
    dash = c * max(0, min(100, score or 0)) / 100
    return (f'<div class="ringwrap"><svg width="74" height="74" viewBox="0 0 74 74" role="img" '
            f'aria-label="{esc(label)} {score} out of 100"><circle cx="37" cy="37" r="{r}" fill="none" '
            f'stroke="#E7EDEB" stroke-width="7"/><circle cx="37" cy="37" r="{r}" fill="none" stroke="{col}" '
            f'stroke-width="7" stroke-linecap="round" stroke-dasharray="{dash:.1f} {c:.1f}" '
            f'transform="rotate(-90 37 37)"/><text x="37" y="43" text-anchor="middle" '
            f'style="font: 750 19px Bricolage Grotesque, sans-serif" fill="{INK}">{score}</text></svg>'
            f'<span style="color:{col}">{esc(label)}</span></div>')


CITY_LATLON = {
    "Patna": (25.59, 85.14), "Lucknow": (26.85, 80.95), "Guwahati": (26.14, 91.74), "Chennai": (13.08, 80.27),
    "Bengaluru": (12.97, 77.59), "Bangalore": (12.97, 77.59), "Jaipur": (26.91, 75.79), "Hyderabad": (17.39, 78.49),
    "Delhi": (28.61, 77.21), "New Delhi": (28.61, 77.21), "Mumbai": (19.08, 72.88), "Pune": (18.52, 73.86),
    "Kolkata": (22.57, 88.36), "Ahmedabad": (23.02, 72.57), "Surat": (21.17, 72.83), "Indore": (22.72, 75.86),
    "Bhopal": (23.26, 77.41), "Kochi": (9.93, 76.27), "Coimbatore": (11.02, 76.96), "Vijayawada": (16.51, 80.65),
    "Visakhapatnam": (17.69, 83.22), "Nagpur": (21.15, 79.09), "Chandigarh": (30.73, 76.78), "Ranchi": (23.34, 85.31),
    "Bhubaneswar": (20.30, 85.82), "Kanpur": (26.45, 80.33), "Varanasi": (25.32, 82.97), "Noida": (28.54, 77.39),
    "Gurugram": (28.46, 77.03), "Thiruvananthapuram": (8.52, 76.94), "Mysuru": (12.30, 76.64), "Warangal": (17.97, 79.59),
}


def refusal_map(cities: list[dict]) -> None:
    """3D India map: one column per city, height = settled COD orders, colour = refusal rate."""
    import pydeck as pdk
    rows = []
    for c in cities:
        ll = CITY_LATLON.get((c["city"] or "").strip().title())
        if not ll:
            continue
        rate = c["rto_rate"] or 0
        t = min(1.0, rate / 0.6)  # peacock (low) -> marigold -> sindoor (high)
        col = [int(0 + t * 200), int(142 - t * 87), int(153 - t * 108), 200]
        rows.append({"city": c["city"], "lat": ll[0], "lon": ll[1], "rate": f"{rate:.0%}", "orders": c["orders"],
                     "radius": 26000 + 4200 * c["orders"], "colour": col})
    if not rows:
        st.caption("Add city names to your orders to see them on the map.")
        return
    top = max(r["orders"] for r in rows) or 1
    for r in rows:
        r["elev"] = 60000 + 900000 * r["orders"] / top
    layer = pdk.Layer("ColumnLayer", rows, get_position="[lon, lat]", get_elevation="elev", elevation_scale=1,
                      radius=38000, disk_resolution=24, get_fill_color="colour", extruded=True, pickable=True,
                      auto_highlight=True, material={"ambient": 0.55, "diffuse": 0.7, "shininess": 40})
    labels = pdk.Layer("TextLayer", rows, get_position="[lon, lat]", get_text="rate", get_size=13,
                       get_color=[19, 42, 44], get_pixel_offset=[0, 16], font_family="Mukta", font_weight=700)
    st.pydeck_chart(pdk.Deck(layers=[layer, labels], map_style="light",
                             initial_view_state=pdk.ViewState(latitude=20.5, longitude=80.5, zoom=3.7, pitch=48,
                                                              bearing=-12),
                             tooltip={"text": "{city}: {rate} of {orders} COD orders refused"}),
                    height=400)
    st.caption("Drag to rotate (right-click or Ctrl + drag). Taller = more COD orders, redder = more refusals.")


def phone(store_name: str, customer: str, message: str, phone_no: str = "") -> str:
    """HTML mock of the customer's WhatsApp screen."""
    body = re.sub(r"(https?://[^\s<]+)", r"<a>\1</a>", esc(message))
    initial = esc((store_name or "S")[:1].upper())
    return (f'<div class="phone"><div class="pbar"><div class="pav">{initial}</div><div><b>{esc(store_name)}</b>'
            f'<small>business account</small></div></div><div class="pchat"><div class="to">To '
            f'{esc(customer or "customer")}{" · " + esc(phone_no) if phone_no else ""}</div><div class="bubble">'
            f'{body}<span class="tm">now ✓✓</span></div></div></div>')


def section(title: str, sub: str = "") -> None:
    st.markdown(f'<div class="sec">{esc(title)}</div>' + (f'<div class="sub">{esc(sub)}</div>' if sub else ""),
                unsafe_allow_html=True)


def show_chart(chart, height: int, right_pad: int = 5) -> None:
    chart = (chart.properties(height=height, background="transparent",
                              padding={"left": 5, "top": 5, "bottom": 5, "right": right_pad})
             .configure_view(stroke=None)
             .configure_axis(labelFont=BODY_FONT, titleFont=BODY_FONT, labelColor=MUTED, titleColor=MUTED,
                             labelFontSize=12, titleFontSize=12, titleFontWeight=500, gridColor=GRID,
                             domain=False, ticks=False, labelPadding=6)
             .configure_legend(labelFont=BODY_FONT, labelColor=INK, labelFontSize=12, orient="top-left",
                               title=None, symbolStrokeWidth=3, symbolSize=120)
             .configure_text(font=BODY_FONT))
    st.altair_chart(chart, width="stretch", theme=None)


def bar_chart(df: pd.DataFrame, cat: str, val: str, fmt: str, tip_label: str, colour: str = PEACOCK) -> None:
    """Horizontal bars, biggest first, value labelled at the bar end instead of an x axis."""
    base = alt.Chart(df).encode(
        y=alt.Y(f"{cat}:N", sort="-x", title=None, axis=alt.Axis(labelLimit=170, labelFontSize=13,
                                                                   labelColor=INK)),
        x=alt.X(f"{val}:Q", title=None, axis=None, scale=alt.Scale(nice=False, padding=40)))
    bars = base.mark_bar(color=colour, cornerRadiusEnd=4, size=18).encode(
        tooltip=[alt.Tooltip(f"{cat}:N", title=cat.title()), alt.Tooltip(f"{val}:Q", title=tip_label, format=fmt)])
    labels = base.mark_text(align="left", dx=6, color=INK, fontSize=12, fontWeight=600).encode(
        text=alt.Text(f"{val}:Q", format=fmt))
    show_chart(bars + labels, 34 * len(df) + 8)


def orders_chart(monthly: list[dict]) -> None:
    df = pd.DataFrame(monthly)
    df["label"] = pd.to_datetime(df["month"] + "-01").dt.strftime("%b")
    order = list(dict.fromkeys(df.sort_values("month")["label"]))
    colour = alt.Color("payment:N", scale=alt.Scale(domain=["Prepaid", "COD"], range=[PEACOCK, MARIGOLD]),
                       legend=alt.Legend(orient="top-left", direction="horizontal"))
    x = alt.X("label:N", sort=order, title=None, axis=alt.Axis(labelAngle=0, labelColor=INK))
    y = alt.Y("orders:Q", title="Orders", axis=alt.Axis(tickCount=4))
    lines = alt.Chart(df).mark_line(strokeWidth=2, interpolate="monotone").encode(x=x, y=y, color=colour)
    points = alt.Chart(df).mark_point(filled=True, size=70, stroke="white", strokeWidth=2, opacity=1).encode(
        x=x, y=y, color=colour, tooltip=[alt.Tooltip("month:N", title="Month"), alt.Tooltip("payment:N", title="Paid by"),
                                         alt.Tooltip("orders:Q", title="Orders")])
    last = df[df["month"] == df["month"].max()]
    ends = alt.Chart(last).mark_text(align="left", dx=9, fontSize=12, fontWeight=600, color=INK).encode(
        x=x, y=y, text="payment:N")
    show_chart(lines + points + ends, 250, right_pad=62)


def user_id() -> str | None:
    return st.session_state.get("user_id")


def current_user() -> dict | None:
    uid = user_id()
    if not uid or backend.mode == "api":
        return None
    try:
        return backend.user(uid)
    except Exception:
        return None


@st.fragment(run_every=30)
def live_sync(store_id: str) -> None:
    """Polls the store's live source (Shopify) every 30s; refreshes the page when new orders arrive."""
    conn = backend.connection(store_id)
    if not conn:
        return
    try:
        rep = backend.sync(store_id) or {}
    except ShopifyError as err:
        st.markdown(f'<div class="live err"><i></i>Shopify: {esc(str(err))[:90]}</div>', unsafe_allow_html=True)
        return
    conn = backend.connection(store_id) or conn
    when = conn.get("last_sync")
    ago = ""
    if when:
        secs = int((datetime.now(ZoneInfo("UTC")) - datetime.fromisoformat(when.replace("Z", "+00:00"))).total_seconds())
        ago = f"{secs}s ago" if secs < 90 else f"{secs // 60} min ago"
    bad = conn.get("last_status") not in (None, "ok")
    text = conn["last_status"] if bad else f"Live from Shopify, synced {ago}"
    st.markdown(f'<div class="live {"err" if bad else ""}"><i></i>{esc(text)}</div>', unsafe_allow_html=True)
    if rep.get("fetched"):
        st.toast(f"{rep['fetched']} new or updated Shopify order{'s' if rep['fetched'] > 1 else ''}",
                 icon=":material/shopping_bag:")
        st.rerun(scope="app")


def go(page: str, **extra) -> None:
    """Switch page (and optionally store) on the next run; widgets can't be changed after they're drawn."""
    st.session_state["_goto"] = page
    st.session_state.update({f"_{k}": v for k, v in extra.items()})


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
    st.error(f"Can't reach the API at {os.getenv('API_URL')}. Start it with `uvicorn api:app`, or unset API_URL to "
             "run everything inside this app. A free Render API can take about a minute to wake up.")
    st.stop()
live = health["llm_provider"] != "mock"


# ================================================================ overview
def overview() -> None:
    if not require_store("Welcome to SellerPilot"):
        return
    hour = datetime.now(ZoneInfo("Asia/Kolkata")).hour
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    n_orders = backend.order_count(store)
    if store != DEMO and not setup_checklist(backend.connection(store), n_orders) and n_orders == 0:
        return
    if store == DEMO and not user_id() and backend.mode != "api":
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.info("You're exploring a demo store with sample data. Create a free account to add your own store.",
               icon=":material/storefront:")
        b.button("Sign up free", type="primary", on_click=go, args=("account",), width="stretch", key="ov_signup")
    m = backend.metrics(store)
    cod = backend.cod_queue(store)
    ins = backend.insights(store)
    pending = backend.approvals(store)
    tickets = backend.tickets(store)
    high = [o for o in cod["orders"] if o["level"] == "high"]
    s = ins["summary"]
    t = backend.trends(store)
    k = t.get("kpis") or []
    stake = sum(o["amount"] for o in high) + sum(p["amount"] for p in pending)
    st.markdown(
        f'<div class="hero"><div><h1>{greet}</h1><p>Here\'s what your AI team found at <b>{esc(names[store])}</b> '
        f'and what needs you today.</p></div><div class="stake"><div class="k">Money waiting on your decisions</div>'
        f'<div class="n">{inr(stake)}</div><div class="s">and <b>{inr(s["est_monthly_saving_inr"])}/month</b> in '
        f'savings found</div></div></div>', unsafe_allow_html=True)
    last_rev = k[-1]["revenue"] if k else None
    strip([
        ("Revenue last month", inr(last_rev) if last_rev is not None else "-", "6-month trend", "",
         spark([r["revenue"] for r in k])),
        ("COD refusal rate", "-" if cod["cod_rto_rate"] is None else f"{cod['cod_rto_rate']:.0%}",
         "-" if cod["prepaid_rto_rate"] is None else f"vs {cod['prepaid_rto_rate']:.0%} for prepaid", "",
         spark([r["cod_rto_rate"] for r in k], MARIGOLD)),
        ("Return rate", f"{s['return_rate']:.0%}", f"{inr(s['refunded_inr'])} refunded in 6 months", "",
         spark([r["return_rate"] for r in k], MARIGOLD)),
        ("Risky COD orders", f"{len(high)} of {len(cod['orders'])}", f"{inr(sum(o['amount'] for o in high))} to confirm",
         "risk" if high else ""),
    ])

    lv = {k: sum(o["level"] == k for o in cod["orders"]) for k in ("high", "medium", "low")}
    if sum(lv.values()):
        parcel_scene(lv, 250, f"{sum(lv.values())} COD orders waiting to ship",
                     f"{lv['high']} to confirm first · {lv['medium']} to watch · {lv['low']} safe to ship")
    section("Needs you today")
    todo = []
    if high:
        todo.append(("📦", "Confirm risky COD orders before they ship",
                     ", ".join(o["order_id"] for o in high[:4]) + (" and more" if len(high) > 4 else ""),
                     inr(sum(o["amount"] for o in high)), "cod"))
    if pending:
        todo.append(("🧑‍💼", f"Approve or reject {len(pending)} refund{'s' if len(pending) > 1 else ''}",
                     "Above your auto-approve limit or flagged for fraud", inr(sum(p["amount"] for p in pending)),
                     "approvals"))
    top = next((p for p in ins["products"] if p["est_monthly_saving_inr"] and not p["low_sample"]), None)
    if top:
        todo.append(("↩️", f"Fix the listing for {top['product']}",
                     f"{top['return_rate']:.0%} returned, mostly {top['top_theme'].lower()}",
                     f"save {inr(top['est_monthly_saving_inr'])}/mo", "returns"))
    if tickets:
        todo.append(("🎫", f"Reply to {len(tickets)} open ticket{'s' if len(tickets) > 1 else ''}",
                     "Customers the AI handed over to you", "", "approvals"))
    if not todo:
        st.success("Nothing needs you right now.")
    for i, (icon, title, detail, amount, target) in enumerate(todo):
        a, b = st.columns([6, 1], vertical_alignment="center")
        a.markdown(f'<div class="todo"><div class="ic">{icon}</div><div class="t">{esc(title)}<small>{esc(detail)}</small></div>'
                   f'<div class="amt">{esc(amount)}</div></div>', unsafe_allow_html=True)
        b.button("Open", key=f"todo{i}", on_click=go, args=(target,), width="stretch")

    left, right = st.columns(2, gap="large")
    with left:
        section("Orders per month", "COD against prepaid (UPI, cards, net banking), full months only")
        if t["monthly"]:
            orders_chart(t["monthly"])
        else:
            st.caption("No completed months of orders yet.")
    with right:
        section("Where COD orders get refused", "Share of delivered-or-refused COD orders that came back, by city")
        if t["cities"]:
            df = pd.DataFrame(t["cities"])
            bar_chart(df, "city", "rto_rate", ".0%", "Refused", MARIGOLD)
        else:
            st.caption("Needs at least 5 settled COD orders in a city.")
    if m.get("conversation_turns"):
        st.caption(f"Support agent so far: {m['conversation_turns']} customer messages, "
                   f"{m['automation_rate']:.0%} resolved without you.")


# ================================================================ customer support
def render_meta(meta: dict) -> None:
    label, colour = OUTCOMES.get(meta.get("outcome") or "", ("Done", "gray"))
    m = meta.get("metrics") or {}
    parts = [badge(label, colour), f"{m.get('latency_ms', 0) / 1000:.1f}s"]
    if m.get("llm_calls"):
        parts.append(f"{m['llm_calls']} AI calls")
    if meta.get("cache_hit"):
        parts.append(badge("From cache", "purple"))
    st.markdown(f'<div class="meta-row">{"".join(f"<span>{p}</span>" for p in parts)}</div>', unsafe_allow_html=True)
    pv = meta.get("photo_verdict")
    if pv:
        st.caption(f"Photo check: {'shows damage' if pv.get('damaged') else 'no visible damage'} "
                   f"({pv.get('confidence', 0):.0%} sure). {pv.get('description', '')}")
    if meta.get("language") not in (None, "english"):
        st.caption(f"Replied in {LANG_NAMES.get(meta['language'], meta['language'])}")
    if meta.get("audio"):
        st.audio(meta["audio"], format="audio/mp3")
    if meta.get("pending_approval"):
        st.info("Waiting for you. Approve or reject it in **Approvals & tickets**; your decision appears in this chat.")
    with st.expander("How the AI handled this"):
        path = meta.get("path") or []
        if path:
            st.markdown('<div class="timeline">' + "".join(f'<span class="step">{esc(NODES.get(n, n))}</span>'
                                                           for n in path) + "</div>", unsafe_allow_html=True)
        for s in meta.get("steps", []):
            st.caption(f"**{NODES.get(s['node'], s['node'])}**: {s['detail']}")
        for c in meta.get("citations") or []:
            st.caption(f"Source [{c['ref']}] {c['source']}: {c['text'][:220]}…")
        risk = meta.get("risk")
        if risk:
            st.caption(f"Staff-only, shown for the demo: fraud risk {risk['score']}/100 ({risk['level']}). "
                       + "; ".join(risk["reasons"]))


def support() -> None:
    if not require_store("Customer support"):
        return
    custs = backend.customers(store)
    if store == DEMO:
        cmap = dict(DEMO_CUSTOMERS)
    else:
        cmap = {c["customer_id"]: (c["name"], c["city"] or "", "🙂") for c in custs[:15]}
    if not cmap:
        st.warning("This store has no customers yet. Add orders in Store setup.")
        return
    with st.sidebar:
        st.markdown('<div class="navlabel">Chat as customer</div>', unsafe_allow_html=True)
        customer = st.selectbox("Customer", list(cmap), label_visibility="collapsed",
                                format_func=lambda c: f"{cmap[c][2]} {cmap[c][0]}, {cmap[c][1]}",
                                key=f"cust_{store}")
        read_aloud = st.toggle("Read replies aloud", help="Speaks replies in the customer's language")
        if st.button("New conversation", icon=":material/add_comment:", width="stretch"):
            st.session_state.pop(f"thread_{store}_{customer}", None)
            st.rerun()
        st.markdown('<div class="navlabel">Their orders</div>', unsafe_allow_html=True)
        for o in backend.orders(store, customer)[:6]:
            label, colour = STATUS.get(o["status"], (o["status"].replace("_", " ").title(), "gray"))
            if o.get("is_delayed"):
                label, colour = "Delayed", "red"
            when = f"delivered {o['delivered_date']}" if o.get("delivered_date") else f"due {o.get('expected_date') or '-'}"
            st.markdown(f'<div class="card"><div class="row"><span class="oid">{esc(o["order_id"])}</span>'
                        f'{badge(label, colour)}</div><div class="prod">{esc(o["product"])}</div>'
                        f'<div class="meta">{inr(o["amount"])}, {esc(o["payment_method"])}, {esc(when)}</div></div>',
                        unsafe_allow_html=True)
    name, city, emoji = cmap[customer]
    header("Customer support", f"You're chatting as <b>{esc(name)}</b>. Type, speak in any Indian language, or attach "
           "a photo. The agent follows this store's rules and asks you before big or unusual refunds.")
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
        section("Try a scenario")
        for col, (title, desc, msg) in zip(st.columns(4), scenarios):
            with col, st.container(border=True):
                st.markdown(f"**{title}**")
                st.caption(desc)
                if st.button("Try it", key=f"sc_{store}_{customer}_{title}", width="stretch"):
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
    entry = st.chat_input(f"Message as {name.split()[0]}", accept_file=True,
                          file_type=["jpg", "jpeg", "png", "webp"], accept_audio=True)
    prompt = clicked
    if entry:
        prompt = (entry.text or "").strip()
        if entry.files:
            photo, mime = entry.files[0].getvalue(), entry.files[0].type or "image/jpeg"
        if getattr(entry, "audio", None) is not None:
            try:
                with st.spinner("Listening..."):
                    heard = backend.transcribe(store, customer, entry.audio.getvalue())
                pre.append({"node": "voice", "detail": f"heard “{heard}”"})
                prompt = f"{prompt} {heard}".strip()
            except NotImplementedError:
                st.warning("Voice needs live AI. Add an `LLM_API_KEY` secret (a free Groq key) to switch it on.")
            except Exception as err:
                st.warning(f"Couldn't understand the recording ({type(err).__name__}). Try again or type instead.")
        if photo and not prompt:
            prompt = "Please check this photo of my item."
    if prompt:
        with st.chat_message("user", avatar=emoji):
            st.markdown(prompt)
            if photo:
                st.image(photo, width=220)
        with st.chat_message("assistant", avatar="🛍️"):
            status = st.status("The AI team is working on it...", expanded=False)
            final, steps = None, list(pre)
            for ev in backend.stream(store, customer, prompt, thread_id, photo, mime):
                if ev["type"] == "step":
                    steps.append({"node": ev["node"], "detail": ev["detail"]})
                    status.update(label=f"{NODES.get(ev['node'], ev['node'])}…")
                    status.write(f"**{NODES.get(ev['node'], ev['node'])}**: {ev['detail']}")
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
    if not require_store("COD risk"):
        return
    header("COD risk", "Every cash-on-delivery order is scored before it ships, using your own history. Confirm the "
           "risky ones and stop paying shipping both ways.")
    data = backend.cod_queue(store)
    conn = backend.connection(store)
    q = data["orders"]
    high = [o for o in q if o["level"] == "high"]
    strip([
        ("COD orders to ship", str(len(q)), f"{inr(sum(o['amount'] for o in q))} in total"),
        ("High risk", str(len(high)), f"{inr(sum(o['amount'] for o in high))} at stake", "risk" if high else ""),
        ("Your COD refusal rate", "-" if data["cod_rto_rate"] is None else f"{data['cod_rto_rate']:.0%}",
         "past COD orders sent back"),
        ("Prepaid refusal rate", "-" if data["prepaid_rto_rate"] is None else f"{data['prepaid_rto_rate']:.0%}",
         "why nudging buyers to UPI pays off", "good"),
    ])
    if not q:
        st.success("No COD orders waiting to ship.")
        return
    a, b = st.columns([3, 2], vertical_alignment="bottom")
    counts = {lvl: sum(o["level"] == lvl for o in q) for lvl in ("high", "medium", "low")}
    show = a.segmented_control("Show", ["all", "high", "medium", "low"], default="all", key="cod_filter",
                               format_func=lambda x: f"All {len(q)}" if x == "all" else f"{x.title()} {counts[x]}")
    lang = b.segmented_control("Message language", ["english", "hindi"], default="english", key="cod_lang",
                               format_func=lambda x: "English" if x == "english" else "English + हिन्दी")
    show, lang = show or "all", lang or "english"
    cities = backend.trends(store).get("cities") or []
    if cities:
        with st.expander("Map: where COD orders get refused", expanded=True, icon=":material/map:"):
            refusal_map(cities)
            st.caption("Bigger circle = more COD orders. Colour runs from teal (few refused) to red (most refused).")
    for o in q:
        if show != "all" and o["level"] != show:
            continue
        with st.container(border=True):
            reasons = "".join(f'<div class="reason">{esc(r)}</div>' for r in o["reasons"])
            st.markdown(
                f'<div class="order">{ring(o["score"], o["level"], o["level"].title() + " risk")}<div class="body"><div class="row"><div><span class="oid">{esc(o["order_id"])}</span>'
                f'<div class="prod">{esc(o["product"])} for {esc(o.get("customer_name"))}, {esc(o.get("city"))}</div>'
                f'<div class="meta">{esc(o.get("address"))} {esc(o.get("pincode"))}</div></div><div><div class="amt">'
                f'{inr(o["amount"])}</div><div class="meta" style="text-align:right">likely loss {inr(o["expected_loss_inr"])}'
                f'</div></div></div>{reasons}<div class="action">{esc(o["action"])}</div></div></div>',
                unsafe_allow_html=True)
            if o["level"] != "low" and conn and st.button("Tag in Shopify", key=f"tag_{o['order_id']}",
                                                         icon=":material/sell:"):
                try:
                    tags = backend.tag_order(store, o["order_id"], ["cod-verify", f"rto-risk-{o['level']}"])
                    st.toast(f"{o['order_id']} tagged in Shopify: {', '.join(tags)}", icon=":material/sell:")
                except ShopifyError as err:
                    st.error(str(err))
            if o["level"] != "low" and st.button("Draft WhatsApp confirmation", key=f"msg_{o['order_id']}",
                                                 icon=":material/chat:"):
                st.session_state[f"msgtxt_{store}_{o['order_id']}"] = backend.cod_message(store, o, lang)
            txt = st.session_state.get(f"msgtxt_{store}_{o['order_id']}")
            if txt:
                st.markdown(phone(names[store], o.get("customer_name"), txt, o.get("phone") or ""),
                            unsafe_allow_html=True)
                link = whatsapp_link(o.get("phone"), txt)
                if link:
                    st.link_button("Send on WhatsApp", link, icon=":material/send:", type="primary")
                    st.caption("Opens WhatsApp with this message ready. You press send.")


# ================================================================ return insights
def return_insights() -> None:
    if not require_store("Return insights"):
        return
    header("Return insights", "Every return reason is read and grouped into root causes per product, with the fix "
           "and the money it saves.")
    rep = backend.insights(store)
    s = rep["summary"]
    strip([
        ("Return rate", f"{s['return_rate']:.0%}", f"{s['returns']} returns in {rep['days']} days"),
        ("Refunded", inr(s["refunded_inr"]), "money given back"),
        ("Lost to COD refusals", inr(s["rto_loss_inr"]), f"{s['rto_orders']} parcels sent back", "risk"),
        ("Savings found", f"{inr(s['est_monthly_saving_inr'])}/mo", "if you apply the fixes below", "good"),
    ])
    products = [p for p in rep["products"] if p["returns"] and not p["low_sample"]]
    left, right = st.columns(2, gap="large")
    with left:
        section("Why customers return things",
                f"Reasons grouped by {'AI' if s['classified_by'] == 'ai' else 'keyword rules (demo mode)'}")
        if s["top_themes"]:
            total = sum(s["top_themes"].values()) or 1
            df = pd.DataFrame([{"reason": k, "share": v / total} for k, v in s["top_themes"].items()])
            bar_chart(df, "reason", "share", ".0%", "Share of returns")
    with right:
        section("Return rate by product", "Products with at least 5 delivered orders")
        if products:
            df = pd.DataFrame([{"product": p["product"], "rate": p["return_rate"]} for p in products[:8]])
            bar_chart(df, "product", "rate", ".0%", "Returned", MARIGOLD)
    section("What to fix first", "Biggest monthly savings at the top")
    few = [p["product"] for p in rep["products"] if p["returns"] and p["low_sample"]]
    for p in products:
        colour = "red" if p["return_rate"] >= 0.3 else "amber" if p["return_rate"] >= 0.15 else "green"
        with st.expander(f"**{p['product']}**: {p['return_rate']:.0%} returned, mostly {p['top_theme'].lower()}. "
                         f"Save about {inr(p['est_monthly_saving_inr'])}/month", expanded=p is products[0]):
            a, b, c2 = st.columns(3)
            a.markdown(f"{badge(f'{p['return_rate']:.0%} return rate', colour)}<div class='meta'>{p['returns']} of "
                       f"{p['delivered']} delivered</div>", unsafe_allow_html=True)
            b.markdown(f"**{p['top_share']:.0%}** say *{p['top_theme'].lower()}*")
            c2.markdown(f"Refunded **{inr(p['refunded_inr'])}**, COD refused **{p['rto']}**")
            st.caption("Customers said: " + "  ".join(f"“{e}”" for e in p["examples"]))
            st.markdown(f"**Fix:** {p['fix']}")
            if st.button("Draft the listing text", key=f"fix_{p['product']}", icon=":material/edit_note:"):
                st.session_state[f"fixtxt_{store}_{p['product']}"] = backend.listing_fix(store, p)
            t = st.session_state.get(f"fixtxt_{store}_{p['product']}")
            if t:
                st.code(t, language=None, wrap_lines=True)
    if few:
        st.caption("Too few sales to judge yet (under 5 delivered): " + ", ".join(few))


# ================================================================ ask your data
def ask_data() -> None:
    if not require_store("Ask your data"):
        return
    header("Ask your data", "Ask about your business in plain words. The AI writes a read-only query, runs it on this "
           "store's data and explains the answer. It can't change data or see customers' phone numbers, emails or "
           "addresses.")
    examples = ["Which products are returned the most?", "What is my COD refusal (RTO) rate by city?",
                "Show my revenue by month", "What are my best-selling products?",
                "How do COD and prepaid orders compare?", "How much money did I lose to refunds in the last 30 days?"]
    q = st.text_input("Your question", key="askq", placeholder="e.g. Which city refuses the most COD orders?",
                      label_visibility="collapsed")
    picked = st.pills("Try one", examples, key="ask_pick", label_visibility="collapsed")
    if picked and not q:
        q = picked
    if not live:
        st.caption("Demo mode answers the example questions. Add an AI key to ask anything.")
    if q:
        with st.spinner("Thinking..."):
            r = backend.ask(store, q)
        st.markdown(f"### {r['answer']}")
        if r["rows"]:
            df = pd.DataFrame(r["rows"], columns=r["columns"])
            num = [c for c in df.columns[1:] if pd.api.types.is_numeric_dtype(df[c])]
            if 1 < len(df) <= 12 and num:
                chart_df = df[[df.columns[0], num[0]]].copy()
                chart_df.columns = ["item", "value"]
                chart_df["item"] = chart_df["item"].astype(str)
                is_rate = chart_df["value"].between(0, 1).all() and chart_df["value"].dtype.kind == "f"
                bar_chart(chart_df, "item", "value", ".0%" if is_rate else ",.0f", str(num[0]))
            st.dataframe(df, hide_index=True, width="stretch")
        if r.get("sql"):
            with st.expander("The query I ran (read-only)"):
                st.code(r["sql"], language="sql")


# ================================================================ approvals & tickets
def approvals() -> None:
    if not require_store("Approvals & tickets"):
        return
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if password and store == DEMO and st.session_state.get("dash_ok") is not True:
        header("Approvals & tickets", "For the store owner and staff only.")
        if st.text_input("Owner password", type="password") != password:
            st.info("Enter the owner password to approve refunds.")
            return
        st.session_state["dash_ok"] = True
    header("Approvals & tickets", "Refunds the AI wasn't allowed to approve on its own, and conversations that need a "
           "person. Every decision is posted back into the customer's chat.")
    m = backend.metrics(store)
    pending = backend.approvals(store)
    tickets = backend.tickets(store)
    if m.get("conversation_turns"):
        strip([
            ("Messages handled", str(m["conversation_turns"]), "customer messages"),
            ("Resolved by AI", f"{m['automation_rate']:.0%}", "no person needed", "good"),
            ("Escalated", f"{m['escalation_rate']:.0%}", "sent to you"),
            ("Average reply", f"{m['avg_latency_ms'] / 1000:.1f}s", f"slowest 5%: {m['p95_latency_ms'] / 1000:.1f}s"),
            ("AI cost", f"${m['total_cost_usd']:.4f}", f"{m['total_tokens']:,} tokens"),
        ])
    left, right = st.columns([3, 2], gap="large")
    with left:
        section(f"Refunds waiting for you ({len(pending)})")
        if not pending:
            st.success("All caught up. No refunds waiting.")
        reviewer = st.text_input("Your name", value="Store owner") if pending else "Store owner"
        for r in pending:
            level = r.get("risk_level") or "low"
            with st.container(border=True):
                why = "Flagged by the fraud-risk agent" if level == "high" else "Above your auto-approve limit"
                reasons = "".join(f'<div class="reason">{esc(x)}</div>' for x in r.get("risk_reasons") or [])
                st.markdown(
                    f'<div class="order">{ring(r.get("risk_score") or 0, level, "Fraud risk")}<div class="body"><div class="row"><div><span class="oid">{esc(r["order_id"])}</span>'
                    f'<div class="prod">{esc(r["product"])} for {esc(r["customer_name"])}</div><div class="meta">'
                    f'{esc(why)}. Paid by {esc(r["payment_method"])}.</div></div><div class="amt">{inr(r["amount"])}'
                    f'</div></div><div class="meta" style="margin-top:6px">Reason given: “{esc(r["reason"])}”</div>'
                    f'{reasons}</div></div>', unsafe_allow_html=True)
                ev, img = r.get("evidence"), backend.evidence(r.get("photo_path"))
                if img or ev:
                    p1, p2 = st.columns([1, 3])
                    if img:
                        p1.image(img, width=120)
                    if ev:
                        p2.caption(f"Photo check: {'damage visible' if ev.get('damaged') else 'no visible damage'} "
                                   f"({ev.get('confidence', 0):.0%}). {ev.get('description', '')}")
                note = st.text_input("Note to customer (optional)", key=f"note_{r['refund_id']}")
                x, y, _ = st.columns([1, 1, 3])
                if x.button("Approve", key=f"ap_{r['refund_id']}", type="primary", width="stretch",
                            icon=":material/check:"):
                    backend.decide(store, r["refund_id"], "approve", reviewer, note)
                    st.toast("Approved. The customer has been told in their chat.")
                    st.rerun()
                if y.button("Reject", key=f"rj_{r['refund_id']}", width="stretch"):
                    backend.decide(store, r["refund_id"], "reject", reviewer, note)
                    st.toast("Rejected. The customer has been told in their chat.")
                    st.rerun()
    with right:
        section(f"Open tickets ({len(tickets)})")
        if not tickets:
            st.caption("No open tickets.")
        for t in tickets:
            colour = {"high": "red", "medium": "amber"}.get(t["priority"], "gray")
            st.markdown(f'<div class="card"><div class="row"><span class="oid">{esc(t["ticket_id"])}</span>'
                        f'{badge(t["priority"].title() + " priority", colour)}</div><div class="prod">'
                        f'{esc(t["customer_name"])}{", " + esc(t["order_id"]) if t.get("order_id") else ""}</div>'
                        f'<div class="meta">{esc(t["category"]).replace("_", " ").capitalize()}: '
                        f'{esc(t["summary"])[:220]}</div></div>', unsafe_allow_html=True)
        if store == DEMO and st.button("Reset demo data", icon=":material/restart_alt:"):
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
    nonret = st.multiselect("Non-returnable categories", sorted(set(cats) | {"personal_care", "gift_card"}),
                            default=rules["non_returnable_categories"], key=f"{key}_nr")
    st.markdown("**Return window per category (days)**")
    cols = st.columns(4)
    windows = {}
    for i, cat in enumerate(c for c in cats if c not in nonret):
        val = cols[i % 4].number_input(cat.replace("_", " ").title(), 1, 90,
                                       max(1, int(rules["return_window_days"].get(cat) or
                                                  rules["default_return_window_days"] or 7)),
                                       key=f"{key}_w_{cat}")
        windows[cat] = int(val)
    a, b, c = st.columns(3)
    default = a.number_input("Any other category (days)", 1, 90, max(1, int(rules["default_return_window_days"] or 7)),
                             key=f"{key}_def")
    limit = b.number_input("Auto-approve refunds up to ₹", 0, 100000, int(rules["auto_refund_limit_inr"]), step=100,
                           key=f"{key}_lim")
    dmg = c.number_input("Report damage within (days)", 1, 30, max(1, int(rules["damage_report_days"] or 2)),
                         key=f"{key}_dmg")
    return {"return_window_days": {k: v for k, v in windows.items() if k not in nonret},
            "default_return_window_days": int(default), "non_returnable_categories": nonret,
            "damage_report_days": int(dmg), "auto_refund_limit_inr": int(limit),
            "cancellable_statuses": rules.get("cancellable_statuses", ["placed", "packed"]),
            "cod_available": rules.get("cod_available", True)}


def rules_tab() -> None:
    rules = backend.rules(store)
    st.markdown("SellerPilot read these rules from your refund policy. The support agent follows them exactly.")
    try:
        from supportpilot.onboarding import describe_rules
        from supportpilot.schemas import StoreRules as _R
        st.markdown("\n".join(f"- {ln}" for ln in describe_rules(_R.model_validate(rules))))
    except Exception:
        pass
    with st.expander("Change the rules", icon=":material/tune:"):
        edited = rules_editor(rules, f"edit_{store}")
    demo_locked = store == DEMO and backend.mode != "api"
    if demo_locked:
        st.caption("The demo store's rules are shared by every visitor, so they're read-only. Your own store's "
                   "rules can be changed here any time.")
    if st.button("Save rules", type="primary", icon=":material/save:", disabled=demo_locked, key="save_rules"):
        backend.update_rules(store, edited)
        st.success("Saved. The support agent uses the new rules from the next message.")


def setup() -> None:
    header("Store setup", "Create a store, connect it to Shopify for live orders, and check the rules your AI "
           "team follows.")
    if store:
        tab_new, tab_live, tab_rules = st.tabs(["Add a new store", "Connect Shopify (live orders)",
                                                f"Rules for {names[store]}"])
        with tab_live:
            connect_tab()
    else:
        tab_new, tab_rules = st.container(), None
    if tab_rules is not None:
        with tab_rules:
            rules_tab()
    with tab_new:
        if backend.mode != "api" and not user_id():
            st.info("Create a free account first, so your store and your customers' data stay private to you.",
                    icon=":material/lock:")
            st.button("Sign up free", type="primary", on_click=go, args=("account",), key="setup_signup")
            return
        if backend.shopify_ready():
            connect_box("new")
            with st.expander("No Shopify? Set up a store from a CSV export instead", icon=":material/upload_file:"):
                manual_store_form(csv_only=True)
        else:
            manual_store_form(csv_only=False)


def connect_box(key: str, store_id: str | None = None) -> None:
    """The whole Shopify setup for a seller: type the address, click, approve. We do the rest."""
    st.markdown('<div class="ask"><b>Connect your Shopify store</b><p class="meta">One click. SellerPilot creates '
                'your store, reads your refund policy, imports your orders and switches on COD checks and cart '
                'recovery. No keys to copy.</p></div>', unsafe_allow_html=True)
    shop = st.text_input("Your Shopify store address", placeholder="my-shop.myshopify.com", key=f"shop_{key}",
                         help="Find it in Shopify admin → Settings → Domains. Just the name (my-shop) works too.")
    if not shop.strip():
        return
    try:
        url = backend.shopify_connect_url(user_id(), shop, store_id)
    except Exception as err:
        st.warning(str(err))
        return
    st.link_button("Connect with Shopify", url, type="primary", icon=":material/link:")
    st.caption("Shopify opens in a new tab. Click **Install** there and you'll come back here, connected.")


def manual_store_form(csv_only: bool) -> None:
    a, b = st.columns(2)
    name = a.text_input("Store name", placeholder="e.g. Kalamkari Kraft")
    category = b.selectbox("What do you sell?", ["fashion", "electronics", "home", "beauty", "jewellery",
                                                 "grocery", "multi-category"])
    policy = st.text_area("Your return and refund policy (copy it from your website)", height=160,
                          placeholder="e.g. We accept returns within 7 days of delivery for unused items. "
                                      "Refunds go to the original payment method within 5-7 days...")
    source = "csv" if csv_only else st.radio(
        "Where do your orders come from?", ["shopify", "csv"], horizontal=True,
        format_func=lambda x: "Shopify (live, recommended)" if x == "shopify" else "Upload a CSV export")
    up = None if source == "shopify" else st.file_uploader(
        "Your orders (CSV export)", type=["csv"],
        help="Required columns: order_id, customer_name, phone, product, amount. Optional: category, payment_method, "
             "status, order_date, delivered_date, city, address, pincode, return_reason")
    if st.button("Create store", type="primary", icon=":material/rocket_launch:"):
        if source == "csv" and up is None:
            st.warning("Upload your orders CSV, or choose Shopify.")
            st.stop()
        try:
            with st.spinner("Reading your policy and setting up your store..."):
                rules, _ = backend.extract_rules(policy)
                csv_text = "" if source == "shopify" else up.getvalue().decode("utf-8-sig")
                sid = backend.create_store(name, category, policy, csv_text, rules, user_id=user_id())
        except LimitError as err:
            st.warning(str(err), icon=":material/workspace_premium:")
            st.button("See plans", on_click=go, args=("account",), key="limit_plans")
        except Exception as err:
            st.error(f"Couldn't create the store: {err}")
        else:
            go("setup" if source == "shopify" else "overview", switch_store=sid)
            st.toast(f"{name} is live. You can review its rules any time in Store setup → Rules.")
            st.rerun()


SHOPIFY_STEPS = """
1. Go to **dev.shopify.com/dashboard**, sign in, and create a free **development store** (Stores → Create store).
2. In the same dashboard, click **Create app**. Under **Access**, pick the scopes **read_orders**,
   **write_orders** (so SellerPilot can tag risky orders) and **read_customers**, and in **Protected customer
   data** allow name, email, phone and address.
3. **Release** the app version, then **Install** it on your development store.
4. Open the app's **Settings** and copy the **Client ID** and **Client secret**.
5. Paste them below with your store address (like `my-shop.myshopify.com`) and click **Connect**.
6. Place a few test orders in your store (turn on **Cash on Delivery** under Settings → Payments → Manual payment
   methods). They appear here within 30 seconds, already scored for COD risk.
"""


def connect_tab() -> None:
    if backend.mode == "api":
        st.caption("Live connections are set up in the all-in-one app.")
        return
    if store == DEMO:
        st.info("The demo store uses sample data. Create your own store first, then connect it to Shopify here.",
                icon=":material/storefront:")
        return
    conn = backend.connection(store)
    if conn:
        rep = conn.get("last_report") or {}
        st.success(f"Connected to **{conn['shop']}**. New and updated orders sync every 30 seconds.",
                   icon=":material/check_circle:")
        strip([("Last sync", (conn.get("last_sync") or "-").replace("T", " ")[:16], "UTC"),
               ("Orders in last sync", str(rep.get("fetched", 0)), "new or updated"),
               ("COD orders to ship", str(rep.get("cod_to_ship", 0)), "scored for risk")])
        a, b = st.columns(2)
        if a.button("Sync now", icon=":material/sync:", type="primary"):
            try:
                r = backend.sync(store, force=True) or {}
                st.toast(f"Synced {r.get('fetched', 0)} orders from Shopify.")
            except ShopifyError as err:
                st.error(str(err))
            st.rerun()
        if b.button("Disconnect", icon=":material/link_off:"):
            backend.disconnect(store)
            st.rerun()
        return
    if backend.shopify_ready():
        connect_box("existing", store)
    adv = st.expander("Advanced: connect with your own Shopify app keys", icon=":material/key:",
                      expanded=not backend.shopify_ready())
    with adv:
        st.markdown(SHOPIFY_STEPS)
    with adv.form("shopify"):
        shop = st.text_input("Store address", placeholder="my-shop.myshopify.com")
        cid = st.text_input("Client ID")
        secret = st.text_input("Client secret", type="password",
                               help="Stored encrypted. Only used to fetch a short-lived Shopify token.")
        if st.form_submit_button("Connect", type="primary", icon=":material/link:"):
            try:
                with st.spinner("Checking with Shopify and importing your orders..."):
                    r = backend.connect_shopify(store, shop, cid, secret)
            except ShopifyError as err:
                st.error(str(err))
            except Exception as err:
                st.error(f"Couldn't reach Shopify ({type(err).__name__}). Check the address and try again.")
            else:
                st.success(f"Connected. Imported {r['fetched']} orders; {r['cod_to_ship']} COD orders are waiting "
                           "to ship and have been scored.")
                st.rerun()

# ================================================================ how it works
FLOW = """digraph G {
  rankdir=LR; bgcolor="transparent"; compound=true; nodesep=0.25;
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, color="#BFD3D0", fillcolor="#FFFFFF",
        fontcolor="#132A2C", penwidth=1.2];
  edge [color="#8FA5A2", fontname="Helvetica", fontsize=9, fontcolor="#5E6F70"];
  seller [label="Seller\\npolicy + orders CSV", fillcolor="#FCEFD6", color="#E9C886"];
  onb [label="Onboarding agent\\npolicy → rules"];
  store [label="Store tenant\\nown database, vectors, rules", fillcolor="#E3F1EF", color="#9CC7C2"];
  seller -> onb -> store [label="seller approves"];
  subgraph cluster_agents { label="AI operations team"; style="rounded,dashed"; color="#9CC7C2"; fontname="Helvetica";
    fontcolor="#0B6E75";
    sup [label="Support agent\\nLangGraph, RAG, voice, photo"];
    fraud [label="Fraud-risk agent"];
    rto [label="COD risk agent"];
    ret [label="Returns analyst"];
    ana [label="Data analyst\\nsafe text-to-SQL"]; }
  store -> sup; store -> rto; store -> ret; store -> ana; sup -> fraud;
  owner [label="Owner\\napprovals, fixes, confirmations", fillcolor="#FCEFD6", color="#E9C886"];
  fraud -> owner; rto -> owner; ret -> owner; sup -> owner [label="big refunds"];
}"""


def how() -> None:
    header("How SellerPilot works", "Big platforms build AI support, fraud and returns tools in-house. SellerPilot "
           "gives any small seller the same team, with each store's data kept separate.")
    st.graphviz_chart(FLOW, width="stretch")
    rows = [("Onboarding agent", "Reads the seller's own policy and proposes rules (return windows, non-returnable "
             "items, approval limits). The seller reviews them; from then on, money decisions are made in code."),
            ("Support agent", "A LangGraph workflow that searches the store's policy, understands voice in Indian "
             "languages, checks damage photos, and asks the owner above the store's limit."),
            ("Fraud-risk agent", "An explainable score from refund history and photo evidence. High risk goes to "
             "the owner; the customer only hears 'routine check'."),
            ("COD risk agent", "Scores cash-on-delivery orders before dispatch from pincode history, buyer history "
             "and address quality, and drafts WhatsApp confirmations."),
            ("Returns analyst", "Groups return reasons into root causes per product and drafts listing fixes with "
             "the rupees they save."),
            ("Data analyst", "Turns plain questions into checked, read-only SQL. The database itself blocks writes "
             "and hides personal data.")]
    for pair in (rows[0:2], rows[2:4], rows[4:6]):
        cols = st.columns(2)
        for col, (title, text) in zip(cols, pair):
            col.markdown(f'<div class="agent"><b>{esc(title)}</b><p>{esc(text)}</p></div>', unsafe_allow_html=True)
        st.write("")
    st.caption("Built with Python, LangGraph, Groq and OpenAI-compatible LLMs, Whisper, Qdrant with BM25, SQLite "
               "(one database per store), Pydantic, FastAPI, MCP, Streamlit, pytest and Docker.")
    st.link_button("View the code on GitHub", GITHUB_URL, icon=":material/code:")



# ================================================================ plans & account
def plan_cards(user: dict | None) -> None:
    cols = st.columns(3, gap="medium")
    current_plan = user["effective_plan"] if user else None
    for col, (key, p) in zip(cols, PLANS.items()):
        with col, st.container(border=True):
            price = "Free" if not p["price_inr"] else f"₹{p['price_inr']:,}/mo"
            tag = badge("Your plan", "green") if key == current_plan else ""
            st.markdown(f'<div class="row"><b style="font-family:Bricolage Grotesque;font-size:1.2rem">{p["name"]}'
                        f'</b>{tag}</div><div class="strip-v" style="font:700 1.35rem Bricolage Grotesque;white-space:nowrap;margin:4px 0 '
                        f'8px 0">{price}</div>' + "".join(f'<div class="reason">{esc(f)}</div>' for f in p["features"]),
                        unsafe_allow_html=True)
            if not user or key == "free" or key == current_plan:
                continue
            if not user.get("trial_ends"):
                if st.button(f"Try {p['name']} free for {TRIAL_DAYS} days", key=f"trial_{key}", width="stretch",
                             type="primary" if key == "growth" else "secondary"):
                    backend.start_trial(user["user_id"], key)
                    st.toast(f"{p['name']} trial started. Enjoy!")
                    st.rerun()
            else:
                st.button(f"Upgrade to {p['name']}", key=f"up_{key}", width="stretch", disabled=True,
                          help="Online payments (UPI and cards via Razorpay) open soon.")


def account() -> None:
    if backend.mode == "api":
        header("Plans & account", "Seller accounts run in the all-in-one app. This copy talks to the admin API.")
        plan_cards(None)
        return
    user = current_user()
    if not user:
        header("Plans & account", "Create a free account to add your own store. Your store's data is private to "
               "you, and you can explore the demo store without signing up.")
        left, right = st.columns([2, 3], gap="large")
        with left, st.container(border=True):
            tab_up, tab_in = st.tabs(["Create account", "Log in"])
            with tab_up, st.form("signup"):
                name = st.text_input("Your name")
                email = st.text_input("Email")
                pw = st.text_input("Password", type="password", help="At least 8 characters")
                if st.form_submit_button("Create free account", type="primary", width="stretch"):
                    try:
                        u = backend.signup(email, name, pw)
                    except ValueError as err:
                        st.error(str(err))
                    else:
                        st.session_state["user_id"] = u["user_id"]
                        go("setup")
                        st.rerun()
            with tab_in, st.form("login"):
                email = st.text_input("Email", key="li_email")
                pw = st.text_input("Password", type="password", key="li_pw")
                fails = st.session_state.get("login_fails", 0)
                if st.form_submit_button("Log in", type="primary", width="stretch"):
                    if fails >= 5:
                        st.error("Too many attempts. Reload the page and try again in a minute.")
                    elif (u := backend.login(email, pw)) is None:
                        st.session_state["login_fails"] = fails + 1
                        st.error("That email and password don't match.")
                    else:
                        st.session_state.pop("login_fails", None)
                        st.session_state["user_id"] = u["user_id"]
                        own = [x for x in backend.stores(u["user_id"]) if x.get("owner_id") == u["user_id"]]
                        go("overview", **({"switch_store": own[0]["store_id"]} if own else {}))
                        st.rerun()
        with right:
            section("Plans", "Start free. Every paid plan has a free trial.")
            plan_cards(None)
        return
    lim = PLANS[user["effective_plan"]]
    header(f"Hi, {user['name'].split()[0]}", f"Signed in as {esc(user['email'])}.")
    use = backend.usage(user["user_id"])
    trial = ""
    if user.get("trial_plan") and user["effective_plan"] == user["trial_plan"]:
        trial = f"trial until {user['trial_ends'][:10]}"
    strip([
        ("Plan", lim["name"], trial or ("free forever" if user["effective_plan"] == "free" else "monthly")),
        ("Stores", f"{use['stores']} of {lim['stores']}", "you own"),
        ("AI replies this month", f"{use['ai_messages']:,}", f"of {lim['ai_messages']:,} included",
         "risk" if use["ai_messages"] >= lim["ai_messages"] else ""),
        ("Storage", "Permanent" if health.get("permanent_storage") else "This server only",
         "saved to Postgres" if health.get("permanent_storage") else "add DATABASE_URL to keep data",
         "good" if health.get("permanent_storage") else "risk"),
    ])
    section("Plans")
    plan_cards(user)
    st.write("")
    if st.button("Log out", icon=":material/logout:"):
        for k in ("user_id", "store", "meta"):
            st.session_state.pop(k, None)
        st.rerun()



# ================================================================ copilot (talk to your store)
SUGGESTIONS = ["What needs my attention today?", "Which COD orders are risky? Tag them in Shopify",
               "Recover abandoned carts on WhatsApp", "Why are products being returned?",
               "Turn on automatic WhatsApp confirmations", "What is my revenue by month?"]


def ask_copilot(text: str) -> None:
    with st.spinner("Working on it..."):
        out = backend.copilot(store, text)
    st.session_state["copilot"][store].append({"q": text, "out": out, "done": {}})


def copilot() -> None:
    if not require_store("Ask SellerPilot"):
        return
    st.markdown('<div class="ask"><h1>Ask SellerPilot</h1><p>Speak or type. I answer from your live store data and '
                'take actions, like tagging orders in Shopify or preparing WhatsApp messages, once you confirm.'
                '</p></div>', unsafe_allow_html=True)
    hist = st.session_state.setdefault("copilot", {}).setdefault(store, [])
    if not hist:
        pick = st.pills("Try", SUGGESTIONS, key=f"cp_pick_{store}", label_visibility="collapsed")
        if pick:
            ask_copilot(pick)
            st.rerun()
    for i, turn in enumerate(hist):
        with st.chat_message("user", avatar="🧑🏽‍💼"):
            st.markdown(turn["q"])
        with st.chat_message("assistant", avatar="🛍️"):
            out = turn["out"]
            st.markdown(out["answer"])
            if out.get("table"):
                st.dataframe(pd.DataFrame(out["table"]), hide_index=True, width="stretch")
            if out.get("previews"):
                cols = st.columns(min(2, len(out["previews"])))
                for col, pv in zip(cols, out["previews"]):
                    col.markdown(phone(names[store], pv["customer"], pv["message"], pv["phone"]),
                                 unsafe_allow_html=True)
            for j, act in enumerate(out.get("actions") or []):
                done = turn.setdefault("done", {}).get(str(j))
                if done:
                    if act["kind"] == "listing_fix":
                        st.code(done, language=None, wrap_lines=True)
                    else:
                        st.success(done, icon=":material/check_circle:")
                elif st.button(act["label"], key=f"cp_{store}_{i}_{j}", type="primary" if j == 0 else "secondary",
                               icon=":material/bolt:"):
                    try:
                        turn["done"][str(j)] = backend.copilot_execute(store, act)
                    except Exception as err:  # noqa: BLE001
                        turn["done"][str(j)] = f"Couldn't do that: {err}"
                    st.rerun()
            if out.get("sql"):
                with st.expander("The query I ran (read-only)"):
                    st.code(out["sql"], language="sql")
            st.caption(f"Understood by {'AI' if out.get('planned_by') == 'ai' else 'rules (basic mode)'}.")
    entry = st.chat_input("Ask or tell SellerPilot what to do", accept_audio=True)
    if entry:
        text = (entry.text or "").strip()
        if getattr(entry, "audio", None) is not None:
            try:
                with st.spinner("Listening..."):
                    text = f"{text} {backend.transcribe(store, None, entry.audio.getvalue())}".strip()
            except NotImplementedError:
                st.warning("Voice needs the AI key (LLM_API_KEY). Type your request instead.")
            except Exception as err:  # noqa: BLE001
                st.warning(f"Couldn't understand the recording ({type(err).__name__}).")
        if text:
            ask_copilot(text)
            st.rerun()


# ================================================================ automations
def automations_page() -> None:
    if not require_store("Automations"):
        return
    header("Automations", "Switch these on once. They run every time new orders arrive from Shopify, and everything "
           "they do is logged below.")
    data = backend.automations(store)
    conn = backend.connection(store)
    on = sum(data["states"].values())
    strip([("Automations on", f"{on} of {len(data['states'])}", "run on every sync", "good" if on else ""),
           ("Messages ready", str(len(data["outbox"])), "waiting for you to send"),
           ("Shopify", "Connected" if conn else "Not connected", conn["shop"] if conn else "connect in Store setup",
            "good" if conn else "risk")])
    for key, (title, desc) in data["catalog"].items():
        with st.container(border=True):
            a, b = st.columns([5, 1], vertical_alignment="center")
            a.markdown(f"**{title}**")
            a.caption(desc)
            new = b.toggle("On", value=data["states"][key], key=f"auto_{store}_{key}", label_visibility="collapsed")
            if new != data["states"][key]:
                backend.set_automation(store, key, new)
                st.toast(f"{'Turned on' if new else 'Turned off'}: {title}")
                st.rerun()
    if on and st.button("Run now", icon=":material/play_arrow:"):
        done = backend.run_automations(store)
        st.toast(f"{len(done)} thing{'s' if len(done) != 1 else ''} done" if done else "Nothing new to do.")
        st.rerun()
    left, right = st.columns([3, 2], gap="large")
    with left:
        section(f"Outbox ({len(data['outbox'])})", "WhatsApp messages ready to go. One tap opens WhatsApp with the "
                "message filled in.")
        if not data["outbox"]:
            st.caption("Nothing waiting. Prepared messages appear here.")
        for m in data["outbox"][:12]:
            with st.container(border=True):
                c1, c2 = st.columns([3, 2], vertical_alignment="center")
                c1.markdown(phone(names[store], m["customer"], m["message"], m["phone"]), unsafe_allow_html=True)
                kind = {"cod_confirm": "COD confirmation", "cart": "Cart recovery"}.get(m["kind"], m["kind"])
                c2.markdown(f"**{kind}**")
                c2.caption(str(m["created_at"])[:16].replace("T", " "))
                link = whatsapp_link(m["phone"], m["message"])
                if link:
                    c2.link_button("Send on WhatsApp", link, type="primary", icon=":material/send:", width="stretch")
                if c2.button("Mark as sent", key=f"sent_{m['id']}", width="stretch"):
                    backend.mark_outbox(store, m["id"], "sent")
                    st.rerun()
                if c2.button("Discard", key=f"drop_{m['id']}", width="stretch"):
                    backend.mark_outbox(store, m["id"], "discarded")
                    st.rerun()
    with right:
        section("Activity", "What your AI team did, newest first")
        if not data["activity"]:
            st.caption("No activity yet.")
        for a in data["activity"][:25]:
            st.markdown(f'<div class="feed">{esc(a["text"])}<small>{esc(str(a["created_at"])[:16])} UTC</small></div>',
                        unsafe_allow_html=True)

# ================================================================ landing (visitors)
FEATURES = [
    ("📦", "COD risk, before you ship", "Every cash-on-delivery order is scored from your own history: pincode, "
     "buyer record and address quality. Risky ones get a WhatsApp confirmation and a tag in Shopify."),
    ("💬", "A support agent that knows your rules", "Answers customers in Hindi, Telugu, Tamil or English, tracks "
     "orders, and handles refunds by your policy. Big refunds wait for you."),
    ("↩️", "Why things come back", "Reads every return reason, finds the root cause per product, and writes the "
     "listing fix, with the rupees it saves."),
    ("🕵️", "Fraud checks", "Spots serial returners and photo mismatches, and sends them to you instead of paying out."),
    ("🧠", "Ask your data", "Ask plain questions like 'COD refusals by city' and get answers from your store. "
     "Read-only, and private data stays hidden."),
    ("🔌", "Live from Shopify", "Connect once. New orders arrive within 30 seconds; no spreadsheets."),
]


def landing() -> None:
    left, right = st.columns([1, 1.05], gap="large", vertical_alignment="center")
    left.markdown(
        '<div class="hero big" style="margin:0"><div><h1>Stop paying shipping twice on COD orders.</h1>'
        '<p class="lead">SellerPilot is an AI operations team for Indian online sellers. It scores every COD order '
        'before it ships, answers your customers, and finds why products come back, using your live Shopify '
        'orders.</p></div><div class="facts"><div><b>28–35%</b><span>of COD orders come back</span></div><div>'
        '<b>4–8%</b><span>of prepaid orders do</span></div></div></div>', unsafe_allow_html=True)
    with right:
        parcel_scene(None, 330, "Every COD order, checked before it ships",
                     "Risky ones are held for a WhatsApp confirmation.")
    a, b, _ = st.columns([1, 1, 3])
    a.button("Start free", type="primary", icon=":material/rocket_launch:", on_click=go, args=("account",),
             width="stretch", key="hero_start")
    b.button("Log in", icon=":material/login:", on_click=go, args=("account",), width="stretch", key="hero_login")
    st.caption("Industry benchmarks for Indian D2C brands. Free plan, no card needed.")
    section("What your AI team does")
    st.markdown('<div class="grid3">' + "".join(
        f'<div class="agent"><div class="ico">{i}</div><b>{esc(t)}</b><p>{esc(d)}</p></div>' for i, t, d in FEATURES)
        + "</div>", unsafe_allow_html=True)
    section("Up and running in three steps")
    st.markdown('<div class="steps"><div><b>1</b><strong>Connect Shopify</strong><p class="meta">Type your store '
                'address and click Connect. Orders sync every 30 seconds.</p></div><div><b>2</b><strong>Check your rules</strong>'
                '<p class="meta">The AI reads your return policy and turns it into rules you approve.</p></div><div>'
                '<b>3</b><strong>Act on what matters</strong><p class="meta">Confirm risky COD orders, approve big '
                'refunds, fix the listings that cause returns.</p></div></div>', unsafe_allow_html=True)
    section("Plans", "Start free. Paid plans have a 14-day free trial.")
    plan_cards(None)


def setup_checklist(conn: dict | None, orders: int) -> bool:
    """First-run checklist. Returns True when the store is fully set up."""
    items = [("Create your account", True), ("Create your store", True),
             ("Connect Shopify for live orders", bool(conn)), ("Receive your first live order", orders > 0)]
    if all(done for _, done in items):
        return True
    rows = "".join(f'<div class="check {"done" if d else ""}"><div class="dot">{"✓" if d else n}</div>'
                   f'<div class="t">{esc(t)}</div></div>' for n, (t, d) in enumerate(items, 1))
    section("Finish setting up", "Your dashboard fills in as soon as live orders arrive.")
    st.markdown(f'<div class="checklist">{rows}</div>', unsafe_allow_html=True)
    if not conn and backend.shopify_ready():
        connect_box("checklist", store)
    elif not conn:
        st.button("Connect Shopify", type="primary", icon=":material/link:", on_click=go, args=("setup",),
                  key="chk_connect")
    else:
        st.info("Place a test order in your Shopify store. It shows up here within 30 seconds.",
                icon=":material/shopping_bag:")
    return False


def require_store(title: str) -> bool:
    """Every working page needs a store with data; otherwise show the next step instead of an empty page."""
    if store:
        return True
    header(title, "Connect your store to get started. It takes one click.")
    if backend.mode != "api" and user_id() and backend.shopify_ready():
        connect_box(f"need_{title}")
        st.button("No Shopify? Set up from a CSV", icon=":material/upload_file:", on_click=go, args=("setup",),
                  key=f"need_{title}")
    else:
        st.button("Create my store", type="primary", icon=":material/add_business:", on_click=go, args=("setup",),
                  key=f"need_{title}")
    return False

# ================================================================ navigation & sidebar
def shopify_return() -> None:
    qp = st.query_params
    if backend.mode == "api" or "code" not in qp or "shop" not in qp:
        return
    params = {k: qp.get(k) for k in qp.keys()}
    st.query_params.clear()
    try:
        with st.spinner("Connecting your Shopify store and importing your orders..."):
            r = backend.finish_shopify(params)
    except Exception as err:  # noqa: BLE001
        st.session_state["_flash"] = ("warning", str(err))
        return
    st.session_state["user_id"] = r["user_id"]
    st.session_state["_switch_store"] = r["store_id"]
    st.session_state["_goto"] = "overview"
    rep = r.get("sync") or {}
    st.session_state["_flash"] = ("warning", f"Connected, but the first import failed: {rep['error']}") \
        if rep.get("error") else ("success", f"**{r['name']}** is connected. Imported {rep.get('fetched', 0)} orders; "
                                             "COD checks and cart recovery are on. New orders arrive by themselves.")


shopify_return()
if user_id() and current_user() is None:
    st.session_state.pop("user_id", None)
visitor = backend.mode != "api" and not user_id() and not backend.show_demo

PAGES = {
    "home": ("Home", ":material/home:", landing),
    "overview": ("Overview", ":material/space_dashboard:", overview),
    "copilot": ("Ask SellerPilot", ":material/graphic_eq:", copilot),
    "automations": ("Automations", ":material/bolt:", automations_page),
    "support": ("Customer support", ":material/forum:", support),
    "cod": ("COD risk", ":material/local_shipping:", cod_risk),
    "returns": ("Return insights", ":material/assignment_return:", return_insights),
    "ask": ("Ask your data", ":material/query_stats:", ask_data),
    "approvals": ("Approvals & tickets", ":material/task_alt:", approvals),
    "setup": ("Store setup", ":material/storefront:", setup),
    "account": ("Plans & account", ":material/account_circle:", account),
    "how": ("How it works", ":material/schema:", how),
}
visible = ["home", "account", "how"] if visitor else [k for k in PAGES if k != "home"]
default = visible[0]
pages = {k: st.Page(PAGES[k][2], title=PAGES[k][0], icon=PAGES[k][1], default=k == default,
                    **({} if k == default else {"url_path": k})) for k in visible}
current = st.navigation(list(pages.values()), position="hidden")

# The store picker is a widget; switching pages before it is drawn would drop its value, so keep a plain copy.
if "_switch_store" in st.session_state:
    st.session_state["store"] = st.session_state["active_store"] = st.session_state.pop("_switch_store")
elif "store" in st.session_state:
    st.session_state["active_store"] = st.session_state["store"]
if "_goto" in st.session_state:
    target = st.session_state.pop("_goto")
    st.switch_page(pages.get(target) or pages["account" if visitor else "overview"])

with st.sidebar:
    st.markdown('<div class="brand"><div class="mark">₹</div><div><b>SellerPilot</b><small>Your AI operations team'
                '</small></div></div>', unsafe_allow_html=True)
    me = current_user()
    if me:
        st.markdown(f'<div class="mode live"><i></i>{esc(me["name"])}, {esc(PLANS[me["effective_plan"]]["name"])} '
                    'plan</div>', unsafe_allow_html=True)
    stores = [] if visitor else backend.stores(user_id())
    ids = [s["store_id"] for s in stores]
    names = {s["store_id"]: s["name"] for s in stores}
    store = None
    if ids:
        if st.session_state.get("store") not in ids:
            keep = st.session_state.get("active_store")
            st.session_state["store"] = keep if keep in ids else ids[0]
        store = st.selectbox("Store", ids, format_func=names.get, key="store")
        st.session_state["active_store"] = store
        live_sync(store)
    if visitor:
        st.button("Start free", icon=":material/person_add:", width="stretch", type="primary", on_click=go,
                  args=("account",), key="sb_signup")
        groups = (("", ["home", "account", "how"]),)
    else:
        st.button("Add a store", icon=":material/add_business:", width="stretch", on_click=go, args=("setup",))
        groups = (("Today", ["overview"]), ("Your AI team", ["copilot", "automations", "cod", "returns", "support", "ask"]),
                  ("Your desk", ["approvals", "setup", "account"]), ("About", ["how"]))
    for label, keys in groups:
        if label:
            st.markdown(f'<div class="navlabel">{label}</div>', unsafe_allow_html=True)
        for k in keys:
            st.page_link(pages[k], width="stretch")
    st.markdown(f'<div class="mode {"live" if live else "demo"}" style="margin-top:14px"><i></i>'
                f'{"AI: " + esc(health["model"]) if live else "AI in basic mode"}</div>', unsafe_allow_html=True)
    st.caption(f"[Code on GitHub]({GITHUB_URL})")

flash = st.session_state.pop("_flash", None)
if flash:
    getattr(st, flash[0])(flash[1], icon=":material/check_circle:" if flash[0] == "success" else ":material/info:")
current.run()
