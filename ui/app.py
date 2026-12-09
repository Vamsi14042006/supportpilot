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
from backend import HttpBackend, LocalBackend, ScopedBackend, load_secrets_into_env  # noqa: E402
from scene3d import parcel_scene  # noqa: E402

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
from supportpilot.accounts import PLANS, TRIAL_DAYS, LimitError  # noqa: E402
from supportpilot.rto import whatsapp_link  # noqa: E402
from supportpilot.shopify import ShopifyError  # noqa: E402

st.set_page_config(page_title="SellerPilot · AI ops team for small sellers", page_icon="🛍️", layout="wide",
                   initial_sidebar_state="auto")  # collapsed on phones, open on desktop
load_secrets_into_env()

ROOT = Path(__file__).resolve().parents[1]
GITHUB_URL = os.getenv("GITHUB_URL", "https://github.com/Vamsi14042006/supportpilot")
DEMO = "shopverse"
def _code_fingerprint() -> str:
    """Changes whenever the backend code changes, so a redeploy never reuses a backend object built from old code
    (Streamlit Cloud keeps cached objects across code updates)."""
    import hashlib
    h = hashlib.sha1()
    for f in sorted([ROOT / "ui" / "backend.py", *(ROOT / "supportpilot").glob("*.py")]):
        try:
            h.update(f.read_bytes())
        except OSError:
            pass
    return h.hexdigest()[:10]


APP_VERSION = "sellerpilot-6.2-" + _code_fingerprint()

# ---------------------------------------------------------------- design tokens
INK, MUTED, GRID = "#F3F2FF", "#B9B7D9", "#262844"
PEACOCK, MARIGOLD = "#8A76F2", "#E57126"          # chart series (validated: CVD-safe, 3:1 on #12142B)
BODY_FONT = "IBM Plex Sans"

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
.block-container {padding-top: 3.6rem; padding-bottom: 4rem; max-width: 1180px;}
h1, h2, h3 {letter-spacing: -0.015em;}

/* sidebar brand */
.brand {display:flex; align-items:center; gap:12px; margin: 2px 0 14px 0;}
.brand .mark {width:38px; height:38px; border-radius:50%; background:#FF7A1A; color:#1E1A4D; display:flex;
  align-items:center; justify-content:center; font: 800 21px 'Archivo', sans-serif; flex: none;}
.brand b {font: 750 1.25rem/1.1 'Archivo', sans-serif; color:#FFFFFF; display:block;}
.brand small {color:#8E8CB3; font-size: 0.8rem;}
.mode {display:inline-flex; align-items:center; gap:7px; font-size: 0.8rem; color:#D4D2EE; margin: 0 0 6px 0;}
.mode i {width:8px; height:8px; border-radius:50%; display:inline-block;}
.mode.live i {background:#4ADE80;} .mode.demo i {background:#FF7A1A;}
.live {display:flex; align-items:center; gap:8px; font-size:0.8rem; color:#D4D2EE; background:rgba(255,255,255,.06);
  border:1px solid rgba(255,255,255,.12); border-radius:10px; padding:7px 10px; margin: 8px 0 0 0;}
.live i {width:8px; height:8px; border-radius:50%; background:#4ADE80; box-shadow:0 0 0 0 rgba(74,222,128,.7);
  animation: pulse 2s infinite;}
.live.err i {background:#F87171; animation:none;}
@keyframes pulse {0% {box-shadow:0 0 0 0 rgba(74,222,128,.6);} 70% {box-shadow:0 0 0 8px rgba(74,222,128,0);}
  100% {box-shadow:0 0 0 0 rgba(74,222,128,0);}}
@media (prefers-reduced-motion: reduce) {.live i {animation:none;}}
.navlabel {font-size: 0.75rem; color:#A78BFA; margin: 14px 0 2px 2px; font-weight: 600;}

/* page header */
.ph {margin: 0 0 20px 0;}
.ph h1 {font-size: 2.1rem; line-height: 1.15; margin: 0; padding: 0;}
.ph p {color:#B9B7D9; margin: 6px 0 0 0; font-size: 1.02rem; max-width: 68ch;}

/* KPI strip: one panel split by rules, not four identical cards */
.strip {display:flex; background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:14px; margin: 0 0 22px 0;}
.strip > div {flex:1 1 0; padding: 14px 20px; border-left: 1px solid rgba(255,255,255,.08); min-width: 0;}
.strip > div:first-child {border-left: none;}
.strip .l {font-size: 0.85rem; color:#B9B7D9;}
.strip .v {font: 700 1.75rem/1.2 'Archivo', sans-serif; color:#F3F2FF; margin-top: 2px;}
.strip .v.risk {color:#FF8A7A;} .strip .v.good {color:#6EE7B7;}
.strip .h {font-size: 0.8rem; color:#8E8CB3;}
@media (max-width: 760px) {
  .strip {flex-wrap: wrap;}
  .strip > div {flex: 1 1 50%; border-left: none; border-top: 1px solid rgba(255,255,255,.08);}
  .strip > div:nth-child(-n+2) {border-top: none;}
  .ph h1 {font-size: 1.7rem;}
}

/* "needs you today" list: the one loud element on the overview */
.todo {display:flex; align-items:center; gap:14px; background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10);
  border-left: 5px solid #FF7A1A; border-radius: 12px; padding: 12px 16px; min-height: 58px;}
.todo .t {flex:1; font-size: 1rem; color:#F3F2FF; line-height: 1.35;}
.todo .t small {display:block; color:#B9B7D9; font-size: 0.85rem;}
.todo .amt {font: 700 1.05rem 'Archivo', sans-serif; color:#F3F2FF; white-space: nowrap;}

.sec {font: 650 1.15rem 'Archivo', sans-serif; color:#F3F2FF; margin: 26px 0 10px 0;}
.sub {color:#B9B7D9; font-size: 0.9rem; margin: -6px 0 10px 0;}

.badge {display:inline-block; padding: 1px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
        line-height: 22px; white-space: nowrap;}
.badge.green {background:#E1F4EC; color:#0E6B4B;} .badge.blue {background:#E2F0F7; color:#155E85;}
.badge.amber {background:#FCEFD6; color:#8A4B05;} .badge.red {background:#FBE4DF; color:#9B2C1A;}
.badge.gray {background:rgba(255,255,255,.08); color:#D4D2EE;} .badge.purple {background:rgba(109,92,255,.18); color:#4A3F9E;}

.card {border: 1px solid rgba(255,255,255,.10); border-radius: 12px; padding: 10px 12px; margin-bottom: 8px; background:rgba(255,255,255,.055);}
[data-testid="stSidebar"] .card {background:rgba(255,255,255,.06); border-color:rgba(255,255,255,.12);}
[data-testid="stSidebar"] .card .prod {color:#F3F2FB;} [data-testid="stSidebar"] .card .meta {color:#8E8CB3;}
[data-testid="stSidebar"] .card .oid {color:#FF7A1A;}
.row {display:flex; justify-content: space-between; align-items:center; gap: 8px;}
.oid {font-weight: 700; font-size: 0.85rem; color:#A78BFA;}
.prod {font-size: 0.95rem; margin-top: 2px; color:#F3F2FF;}
.meta {font-size: 0.82rem; color:#B9B7D9; margin-top: 2px;}
.timeline {display:flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 6px 0;}
.step {font-size: 0.78rem; padding: 2px 9px; border-radius: 8px; background:rgba(109,92,255,.18); color:#C4B5FD;}
.meta-row {font-size: 0.82rem; color:#B9B7D9; display:flex; gap: 10px; align-items:center; flex-wrap: wrap;}
.reason {font-size: 0.88rem; color:#D4D2EE; margin: 2px 0; padding-left: 12px; position: relative;}
.reason:before {content:''; position:absolute; left:0; top:0.62em; width:5px; height:5px; border-radius:50%;
  background:rgba(255,255,255,.28);}

/* COD risk score block */
.order {display:flex; gap:16px; align-items:flex-start;}
.score {flex:none; width:74px; border-radius:12px; text-align:center; padding: 8px 0 6px 0;}
.score b {display:block; font: 750 1.7rem/1 'Archivo', sans-serif;}
.score span {font-size: 0.72rem; font-weight: 600;}
.score.high {background:#FBE4DF; color:#9B2C1A;} .score.medium {background:#FCEFD6; color:#8A4B05;}
.score.low {background:#E1F4EC; color:#0E6B4B;}
.order .body {flex:1; min-width:0;}
.order .amt {font: 700 1.3rem 'Archivo', sans-serif; text-align:right; white-space:nowrap;}
.action {margin-top: 8px; font-weight: 600; font-size: 0.95rem; color:#C4B5FD;}

.agent {background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:12px; padding: 14px 16px; height: 100%;}
.agent b {font: 650 1.02rem 'Archivo', sans-serif;}
.agent p {color:#B9B7D9; font-size: 0.9rem; margin: 4px 0 0 0;}
div[data-testid="stChatMessage"] {border-radius: 14px;}

/* overview hero: peacock panel with a jaali (lattice screen) pattern */
.hero {position:relative; overflow:hidden; border-radius:20px; padding:28px 32px; margin:0 0 22px 0; color:#FFFFFF;
  background-color:#1E1A4D; background-image: JAALI; display:flex; gap:28px; align-items:flex-end;
  justify-content:space-between; flex-wrap:wrap; animation: rise .55s cubic-bezier(.2,.7,.2,1) both;}
.hero:after {content:''; position:absolute; inset:0; pointer-events:none;
  background: radial-gradient(120% 140% at 100% 0%, rgba(255,122,26,.18), transparent 55%);}
.hero > div {position:relative; z-index:1;}
.hero h1 {color:#FFFFFF; font-size:2.35rem; line-height:1.1; margin:0; padding:0;}
.hero p {color:#B9B7D9; margin:8px 0 0 0; font-size:1.02rem; max-width:52ch;}
.hero .stake {text-align:right;}
.hero .stake .k {color:#B9B7D9; font-size:0.9rem;}
.hero .stake .n {font: 800 3rem/1 'Archivo', sans-serif; color:#FF7A1A; margin:4px 0;}
.hero .stake .s {color:#E6E4F7; font-size:0.9rem;}
.hero .stake .s b {color:#7EE2B0;}
@keyframes rise {from {opacity:0; transform: translateY(10px);} to {opacity:1; transform:none;}}
@media (prefers-reduced-motion: reduce) {.hero {animation:none;}}
@media (max-width: 760px) {.hero .stake {text-align:left;} .hero h1 {font-size:1.8rem;}}
.strip .sp {margin-top:6px; height:30px;}
.todo .ic {flex:none; width:38px; height:38px; border-radius:50%; background:rgba(255,122,26,.15); display:flex;
  align-items:center; justify-content:center; font-size:18px;}
.lead {font-size:1.12rem; color:#B9B7D9; max-width:56ch; margin:10px 0 0 0;}
.hero.big {padding:44px 40px; align-items:center;}
.hero.big h1 {font-size:2.9rem; max-width:18ch;}
.hero .facts {display:flex; gap:26px; flex-wrap:wrap;}
.hero .facts div b {display:block; font:800 2rem/1 'Archivo', sans-serif; color:#FF7A1A;}
.hero .facts div span {font-size:0.85rem; color:#B9B7D9;}
.grid3 {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:14px; margin: 4px 0 8px 0;}
@media (max-width: 900px) {.grid3 {grid-template-columns: 1fr;}}
.agent .ico {width:40px; height:40px; border-radius:12px; display:flex; align-items:center; justify-content:center;
  font-size:20px; background:rgba(109,92,255,.18); margin-bottom:10px;}
.steps {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:14px;}
@media (max-width: 900px) {.steps {grid-template-columns: 1fr;}}
.steps div {border-top: 3px solid #FF7A1A; padding: 12px 2px 0 0;}
.steps b {font: 750 1.5rem 'Archivo', sans-serif; color:#A78BFA; display:block;}
.check {display:flex; align-items:center; gap:12px; padding:10px 14px; border-bottom:1px solid rgba(255,255,255,.08);}
.check:last-child {border-bottom:none;}
.check .dot {width:26px; height:26px; border-radius:50%; flex:none; display:flex; align-items:center;
  justify-content:center; font-size:14px; font-weight:700; border:2px solid rgba(255,255,255,.22); color:#8E8CB3;}
.check.done .dot {background:#0E7A55; border-color:#0E7A55; color:#fff;}
.check.done .t {color:#B9B7D9; text-decoration: line-through;}
.check .t {flex:1;}
.checklist {background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:14px; margin: 0 0 18px 0;}
/* WhatsApp phone preview: what the customer will actually see */
.phone {width: 270px; max-width:100%; border-radius: 34px; border: 9px solid #101414; background:#101414;
  box-shadow: 0 18px 40px rgba(0,0,0,.22); overflow:hidden; margin: 6px auto 10px auto;}
.phone .pbar {background:#075E54; color:#fff; display:flex; align-items:center; gap:9px; padding: 12px 12px 10px;}
.phone .pav {width:32px; height:32px; border-radius:50%; background:#FF7A1A; color:#1E1A4D; display:flex;
  align-items:center; justify-content:center; font: 800 15px 'Archivo', sans-serif;}
.phone .pbar b {display:block; font-size:0.88rem; line-height:1.1;} .phone .pbar small {font-size:0.7rem; opacity:.8;}
.phone .pchat {background:#ECE5DD; padding: 14px 10px 18px; min-height: 170px;}
.phone .bubble {background:rgba(255,255,255,.055); border-radius: 0 10px 10px 10px; padding: 8px 10px 16px; font-size:0.83rem;
  color:#111B21; line-height:1.4; position:relative; max-width: 92%; white-space: pre-wrap; word-break: break-word;
  box-shadow: 0 1px 1px rgba(0,0,0,.08);}
.phone .bubble a {color:#027EB5;}
.phone .bubble .tm {position:absolute; right:8px; bottom:3px; font-size:0.62rem; color:#667781;}
.phone .to {font-size:0.72rem; color:#667781; text-align:center; margin-bottom:8px;}
.ask {background:#1E1A4D; background-image: JAALI; border-radius:18px; padding:20px 24px; color:#fff; margin:0 0 16px 0;}
.ask h1 {color:#fff; font-size:2rem; margin:0;} .ask p {color:#B9B7D9; margin:6px 0 0 0;}
.feed {font-size:0.88rem; color:#D4D2EE; padding:7px 0; border-bottom:1px solid rgba(255,255,255,.08);}
.feed small {color:#8E8CB3; display:block;}
.ringwrap {flex:none; text-align:center; width:78px;}
.ringwrap span {display:block; font-size:0.72rem; font-weight:600; margin-top:-2px;}
/* home status cards, pills, chips */
.status3 {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap:12px; margin: 4px 0 18px 0;}
.status3 .sc {background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:14px; padding:14px 16px;
  box-shadow: 0 1px 2px rgba(0,0,0,.05), 0 8px 22px -14px rgba(0,0,0,.22);}
.status3 .k {font-size:.85rem; color:#B9B7D9;}
.status3 .n {font:700 1.9rem/1.15 'Archivo', sans-serif; color:#F3F2FF;}
.status3 .t {font:650 1.05rem/1.3 'Archivo', sans-serif; color:#F3F2FF; margin-top:4px;}
.status3 .d {font-size:.85rem; color:#B9B7D9; margin-top:4px; overflow-wrap:anywhere;}
.status3 .pill {margin-top:6px;}
@media (max-width: 760px) {.status3 {grid-template-columns: 1fr;}}
.pill {display:inline-block; border-radius:999px; padding:2px 10px; font-size:.82rem; font-weight:600;
  background:rgba(255,255,255,.08); color:#D4D2EE; border:1px solid rgba(255,255,255,.10);}
.pill.good {background:#E4F4EC; color:#0B5E3F; border-color:#BFE3CF;}
.pill.risk {background:#FBE8E5; color:#9A2A1A; border-color:#F2C4BC;}
.pill.info {background:#E6F0FA; color:#1F4E7A; border-color:#C7DBEF;}
.chips {display:flex; gap:8px; flex-wrap:wrap; margin-top:8px;}
.gap {margin-top:6px; font-size:.86rem; color:#8A5A00; background:#FFF6E0; border-radius:8px; padding:4px 10px;}
:focus-visible {outline: 3px solid #FF7A1A !important; outline-offset: 2px;}
@media (max-width: 640px) {.order {flex-direction: column;} .hero.big h1 {font-size: 2.1rem;}}
/* depth: layered shadows and a gentle lift on hover (no motion for reduced-motion users) */
.strip {box-shadow: 0 1px 2px rgba(0,0,0,.06), 0 8px 24px -12px rgba(0,0,0,.18);}
.strip > div {transition: transform .25s ease, background .25s ease; border-radius: 12px;}
.strip > div:hover {transform: perspective(700px) translateZ(14px) rotateX(3deg); background:rgba(255,255,255,.09);}
.agent {box-shadow: 0 1px 2px rgba(0,0,0,.05), 0 10px 26px -16px rgba(0,0,0,.25);
        transition: transform .3s cubic-bezier(.2,.8,.2,1), box-shadow .3s;}
.agent:hover {transform: perspective(800px) rotateX(4deg) rotateY(-3deg) translateY(-4px);
        box-shadow: 0 2px 4px rgba(0,0,0,.06), 0 22px 40px -18px rgba(0,0,0,.35);}
.agent .ico {box-shadow: inset 0 -3px 0 rgba(0,0,0,.08), 0 6px 14px -6px rgba(59,51,184,.45);}
.hero {box-shadow: 0 24px 50px -28px rgba(18,15,51,.7);}
.welcome {display:flex; gap:10px; flex-wrap:wrap; margin:-6px 0 16px 0;}
.welcome span {background:rgba(109,92,255,.18); color:#C4B5FD; border-radius:999px; padding:4px 12px; font-size:.88rem;}
@media (prefers-reduced-motion: reduce) {.strip > div:hover, .agent:hover {transform:none;}}
/* order tracker */
.stApp {background: radial-gradient(900px 480px at 88% -120px, rgba(255,122,26,.20), transparent 62%),
  radial-gradient(1000px 560px at 6% -160px, rgba(109,92,255,.32), transparent 62%), #070815;}
.stages {display:grid; grid-template-columns: repeat(6, minmax(0,1fr)); gap:10px; margin: 2px 0 18px 0;}
@media (max-width: 900px) {.stages {grid-template-columns: repeat(3, minmax(0,1fr));}}
.stg {position:relative; background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:16px; padding:12px 14px 14px;
  overflow:hidden; box-shadow: 0 1px 2px rgba(0,0,0,.05), 0 10px 24px -16px rgba(0,0,0,.25);}
.stg span {display:block; font-size:.85rem; color:#B9B7D9;}
.stg b {display:block; font:700 1.9rem/1.1 'Archivo', sans-serif; color:#F3F2FF;}
.stg i {position:absolute; left:0; right:0; bottom:0; height:4px; background:rgba(255,255,255,.22);}
.stg i.warn {background:#FF7A1A;} .stg i.info {background:#8A76F2;} .stg i.good {background:#F3F2FF;}
.stg i.risk {background:#C2391B;}
.pill.warn {background:#FFF1D2; color:#7A4E00; border-color:#F3D9A0;}
.od {display:flex; justify-content:space-between; gap:12px; align-items:flex-start; flex-wrap:wrap; margin-bottom:6px;}
.odt {font:700 1.2rem/1.3 'Archivo', sans-serif; color:#F3F2FF;}
.odamt {font:700 1.5rem/1.1 'Archivo', sans-serif; color:#F3F2FF; white-space:nowrap;}
.riskbox {border-radius:12px; padding:10px 12px; font-size:.92rem; margin: 6px 0 10px;}
.riskbox.high {background:#FCE9E4; color:#7A2412;} .riskbox.medium {background:#FFF1D2; color:#6B4600;}
.tl {margin-top:12px; border-left:2px solid rgba(255,255,255,.10); padding-left:14px; display:flex; flex-direction:column; gap:8px;}
.tl div {position:relative; font-size:.9rem; color:#D4D2EE;}
.tl i {position:absolute; left:-20px; top:6px; width:10px; height:10px; border-radius:50%; background:#8A76F2;}
.tl small {display:block; color:#8E8CB3; font-size:.78rem;}
.trk {background:rgba(255,255,255,.055); border:1px solid rgba(255,255,255,.10); border-radius:24px; padding:28px 26px; margin-top:10px;
  box-shadow: 0 30px 60px -30px rgba(0,0,0,.35);}
.trk h1 {font:700 1.9rem/1.2 'Archivo', sans-serif; margin:4px 0 6px; padding:0;}
.trs {display:inline-block; background:#FF7A1A; color:#F3F2FF; font-weight:700; border-radius:999px; padding:3px 12px;}
.tsteps {margin:18px 0 10px; display:flex; flex-direction:column; gap:0;}
.ts {position:relative; padding:0 0 18px 30px; color:#8E8CB3; font-weight:500;}
.ts:before {content:''; position:absolute; left:8px; top:14px; bottom:-2px; width:2px; background:rgba(255,255,255,.10);}
.ts:last-child:before {display:none;}
.ts i {position:absolute; left:0; top:3px; width:18px; height:18px; border-radius:50%; border:2px solid rgba(255,255,255,.22);
  background:rgba(255,255,255,.055); box-sizing:border-box;}
.ts.done {color:#F3F2FF;} .ts.done i {background:#8A76F2; border-color:#8A76F2;}
.ts.done:before {background:#8A76F2;}
.ts.cur i {background:#FF7A1A; border-color:#FF7A1A; box-shadow:0 0 0 6px rgba(255,122,26,.25);}
.ts.cur span {font-weight:700;}
[data-testid="stSidebar"] {background-image: radial-gradient(500px 300px at 0% 0%, rgba(255,122,26,.10), transparent 70%);}

/* ---------------- midnight theme layer: matches the SellerPilot website ---------------- */
html, body, .stApp {color:#F3F2FF;}
.stApp:before {content:''; position:fixed; inset:0; pointer-events:none; z-index:0;
  background-image: linear-gradient(rgba(255,255,255,.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.035) 1px, transparent 1px);
  background-size: 56px 56px; mask-image: radial-gradient(ellipse at 50% 0%, #000 30%, transparent 75%);
  -webkit-mask-image: radial-gradient(ellipse at 50% 0%, #000 30%, transparent 75%);}
h1, h2, h3, .ph h1 {font-family:'Archivo', system-ui, sans-serif !important; font-weight:800 !important;
  letter-spacing:-0.03em !important;}
[data-testid="stHeader"] {background: rgba(7,8,21,.6); backdrop-filter: blur(14px);}
[data-testid="stSidebar"] {background: linear-gradient(180deg, #0d0f24, #070815) !important;
  border-right: 1px solid rgba(255,255,255,.08);}
[data-testid="stSidebar"] {background-image: radial-gradient(420px 300px at 0% 0%, rgba(109,92,255,.28), transparent 70%),
  linear-gradient(180deg, #0d0f24, #070815) !important;}
.brand .mark {background: linear-gradient(135deg, #FFB347, #FF7A1A); color:#1a0f05;
  box-shadow: 0 0 22px rgba(255,122,26,.55);}
.live {background: rgba(255,255,255,.05);}
/* glass surfaces */
.strip, .todo, .card, .agent, .status3 .sc, .stg, .checklist, .trk {
  backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);
  box-shadow: inset 0 1px 0 rgba(255,255,255,.06), 0 24px 50px -30px rgba(0,0,0,.8) !important;}
.todo {border-left: 4px solid #FF7A1A;}
.agent:hover {box-shadow: inset 0 1px 0 rgba(255,255,255,.08), 0 30px 60px -26px rgba(109,92,255,.55) !important;
  border-color: rgba(167,139,250,.45);}
.strip > div:hover {background: rgba(255,255,255,.06);}
.agent .ico {background: linear-gradient(135deg, rgba(109,92,255,.35), rgba(167,139,250,.15));
  box-shadow: 0 0 18px -4px rgba(109,92,255,.7);}
/* hero + ask panels: glowing glass, like the website hero */
.hero, .ask {background-color: transparent;
  background-image: radial-gradient(70% 120% at 100% 0%, rgba(255,122,26,.32), transparent 60%),
    radial-gradient(70% 140% at 0% 100%, rgba(109,92,255,.45), transparent 62%),
    linear-gradient(160deg, rgba(30,30,70,.85), rgba(14,15,38,.92));
  border: 1px solid rgba(255,255,255,.14); box-shadow: 0 40px 90px -40px rgba(76,60,255,.6);}
.hero:after {background: none;}
.hero h1, .ask h1 {font-size: clamp(1.9rem, 3.2vw, 2.6rem); letter-spacing: -0.035em;
  word-break: normal !important; overflow-wrap: normal !important; hyphens: none;}
.hero.big h1 {font-size: clamp(2.1rem, 3.6vw, 2.9rem) !important;}
.hero .stake .n, .hero .facts div b {background: linear-gradient(90deg, #FFB347, #FF7A1A 55%, #A78BFA);
  -webkit-background-clip: text; background-clip: text; color: transparent;}
.hero .stake .s b {color:#6EE7B7;}
.steps div {border-top: 2px solid; border-image: linear-gradient(90deg, #FF7A1A, #A78BFA) 1;}
.steps b {color:#FFB347;}
/* tinted status colours that read on midnight */
.badge.green, .pill.good, .score.low {background: rgba(52,211,153,.15); color:#86EFAC; border-color: rgba(52,211,153,.3);}
.badge.blue, .pill.info {background: rgba(110,160,255,.16); color:#BCD3FF; border-color: rgba(110,160,255,.3);}
.badge.amber, .pill.warn, .score.medium {background: rgba(255,160,77,.16); color:#FFD09E; border-color: rgba(255,160,77,.32);}
.badge.red, .pill.risk, .score.high {background: rgba(255,110,90,.16); color:#FFB3A8; border-color: rgba(255,110,90,.32);}
.badge.gray {background: rgba(255,255,255,.08); color:#D4D2EE;}
.badge.purple {background: rgba(167,139,250,.18); color:#DDD6FE;}
.riskbox.high {background: rgba(255,110,90,.14); color:#FFC4BA; border:1px solid rgba(255,110,90,.3);}
.riskbox.medium {background: rgba(255,160,77,.14); color:#FFD9AE; border:1px solid rgba(255,160,77,.3);}
.gap {background: rgba(255,160,77,.12); color:#FFD09E;}
.welcome span {background: rgba(109,92,255,.2); color:#DDD6FE; border:1px solid rgba(167,139,250,.3);}
.check.done .dot {background:#10B981; border-color:#10B981;}
.stg i.good {background:#A78BFA;} .stg i.risk {background:#FF6B57;}
.stg b, .status3 .n, .strip .v {font-family:'Archivo', system-ui, sans-serif; font-weight:800; letter-spacing:-0.02em;}
.tl i, .ts.done i {background:#8A76F2; border-color:#8A76F2; box-shadow:0 0 12px rgba(138,118,242,.7);}
.ts.cur i {background:#FF7A1A; border-color:#FF7A1A; box-shadow:0 0 0 6px rgba(255,122,26,.25), 0 0 18px rgba(255,122,26,.7);}
.trs {background: linear-gradient(90deg, #FFB347, #FF7A1A); color:#1a0f05;}
.phone {border-color:#000; background:#000; box-shadow: 0 30px 70px -20px rgba(109,92,255,.55);}
/* Streamlit widgets */
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"], .stLinkButton a[kind="primary"],
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(180deg, #FF9440, #FF7A1A) !important; color:#1a0f05 !important; border:0 !important;
  font-weight:700 !important; box-shadow: 0 10px 30px -10px rgba(255,122,26,.8) !important;}
[data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"] {
  background: rgba(255,255,255,.06) !important; border:1px solid rgba(255,255,255,.16) !important;}
[data-testid="stBaseButton-secondary"]:hover {border-color: rgba(167,139,250,.6) !important;}
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea, [data-testid="stNumberInput"] input,
[data-baseweb="select"] > div {background: rgba(255,255,255,.05) !important;}
[data-testid="stExpander"] details, [data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"] > div[style*="border"] {
  background: rgba(255,255,255,.035); border-color: rgba(255,255,255,.1) !important; border-radius: 16px;}
[data-testid="stTabs"] [aria-selected="true"] {color:#FFB347 !important;}
[data-testid="stDataFrame"] {border-radius: 14px; overflow: hidden; border:1px solid rgba(255,255,255,.1);}
div[data-testid="stChatMessage"] {background: rgba(255,255,255,.045); border:1px solid rgba(255,255,255,.08);}
[data-testid="stSidebarNav"] a[aria-current="page"], [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] {
  background: linear-gradient(90deg, rgba(255,122,26,.22), rgba(109,92,255,.12)) !important; border-radius:10px;}
::selection {background: rgba(255,122,26,.4);}
</style>
"""
def _jaali() -> str:
    """A tileable lattice screen (jaali) as an inline SVG background."""
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='48' height='48' viewBox='0 0 48 48'>"
           "<g fill='none' stroke='#A78BFA' stroke-opacity='0.10' stroke-width='1.2'>"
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
    sample = '<span class="pill info" style="margin-left:10px;vertical-align:middle">Sample data</span>' \
        if globals().get("store") == DEMO else ""
    st.markdown(f'<div class="ph"><h1>{esc(title)}{sample}</h1>{f"<p>{text}</p>" if text else ""}</div>',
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


RING = {"high": "#FF6B57", "medium": "#FFA04D", "low": "#34D399"}


def ring(score: int, level: str, label: str) -> str:
    """Circular score gauge (0-100)."""
    r, c = 27, 2 * math.pi * 27
    col = RING.get(level, MUTED)
    dash = c * max(0, min(100, score or 0)) / 100
    return (f'<div class="ringwrap"><svg width="74" height="74" viewBox="0 0 74 74" role="img" '
            f'aria-label="{esc(label)} {score} out of 100"><circle cx="37" cy="37" r="{r}" fill="none" '
            f'stroke="rgba(255,255,255,.1)" stroke-width="7"/><circle cx="37" cy="37" r="{r}" fill="none" stroke="{col}" '
            f'stroke-width="7" stroke-linecap="round" stroke-dasharray="{dash:.1f} {c:.1f}" '
            f'transform="rotate(-90 37 37)"/><text x="37" y="43" text-anchor="middle" '
            f'style="font: 800 19px Archivo, sans-serif" fill="{INK}">{score}</text></svg>'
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


# Remembered sign-in. Streamlit Community Cloud strips cookies before they reach the app, so the browser keeps
# a random token in localStorage and a tiny component hands it to the server over the app's own connection.
_KEEPER_JS = """
export default function(component) {
  const { data, setStateValue } = component;
  const K = 'sp_session';
  let t = '';
  try {
    if (data && data.set) localStorage.setItem(K, data.set);
    if (data && data.clear) localStorage.removeItem(K);
    t = localStorage.getItem(K) || '';
  } catch (e) {}
  setStateValue('token', t);
}
"""
_keeper = st.components.v2.component("sp_session_keeper", js=_KEEPER_JS)


def _stored_token() -> str:
    state = st.session_state.get("sp_keeper") or {}
    try:
        return state.get("token") or ""
    except AttributeError:
        return getattr(state, "token", "") or ""


def remember(uid: str) -> None:
    """Sign the seller in for this tab and keep them signed in for 30 days on this browser."""
    st.session_state["user_id"] = uid
    st.session_state.pop("_signed_out", None)
    try:
        st.session_state["_keep_set"] = backend.new_session(uid)
    except Exception:  # noqa: BLE001 - signing in still works for this tab
        pass


def session_keeper() -> None:
    """Mount the token keeper once per run: saves a new token, clears it on log out, and reports it back."""
    if backend.mode == "api":
        return
    data = {}
    if st.session_state.get("_keep_set"):
        data = {"set": st.session_state.pop("_keep_set")}
    elif st.session_state.pop("_keep_clear", False):
        data = {"clear": True}
    _keeper(data=data, key="sp_keeper", on_token_change=lambda: None)


def restore_session() -> None:
    """A refresh or a new tab: sign the seller back in from the token their browser kept."""
    if user_id() or backend.mode == "api" or st.session_state.get("_signed_out"):
        return
    tok = _stored_token()
    if not tok:
        return
    u = backend.session_user(tok)
    if u:
        st.session_state["user_id"] = u["user_id"]
    else:
        st.session_state["_keep_clear"] = True  # expired or signed out elsewhere


def current_user() -> dict | None:
    uid = user_id()
    if not uid or backend.mode == "api":
        return None
    try:
        return backend.user(uid)
    except Exception:
        return None


def _short(msg: str, limit: int = 110) -> str:
    """Shorten a message at a word boundary (before escaping, so an HTML entity is never cut in half)."""
    msg = " ".join(str(msg).split())
    return msg if len(msg) <= limit else msg[:limit - 1].rsplit(" ", 1)[0] + "…"


@st.fragment(run_every=30)
def live_sync(store_id: str) -> None:
    """Polls the store's live source (Shopify) every 30s; refreshes the page when new orders arrive."""
    conn = backend.connection(store_id)
    if not conn:
        return
    try:
        rep = backend.sync(store_id) or {}
    except ShopifyError as err:
        st.markdown(f'<div class="live err"><i></i>{esc(_short(str(err)))}</div>', unsafe_allow_html=True)
        return
    conn = backend.connection(store_id) or conn
    when = conn.get("last_sync")
    ago = ""
    if when:
        secs = int((datetime.now(ZoneInfo("UTC")) - datetime.fromisoformat(when.replace("Z", "+00:00"))).total_seconds())
        ago = f"{secs}s ago" if secs < 90 else f"{secs // 60} min ago"
    bad = conn.get("last_status") not in (None, "ok")
    src = "your website" if conn.get("kind") == "woocommerce" else "Shopify"
    # the full reason is on Today and Store setup; the sidebar only needs a short line
    text = f"Sync problem: {_short(conn['last_status'], 70)} (details on Today)" if bad else \
        f"Live from {src}, synced {ago}"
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


# every store-level call is checked against the signed-in seller (tenant isolation on the server side)
backend = ScopedBackend(get_backend(APP_VERSION), lambda: st.session_state.get("user_id"))
try:
    health = backend.health()
except Exception:
    st.error(f"Can't reach the API at {os.getenv('API_URL')}. Start it with `uvicorn api:app`, or unset API_URL to "
             "run everything inside this app. A free Render API can take about a minute to wake up.")
    st.stop()
live = health["llm_provider"] != "mock"


# ================================================================ overview
def store_state_panel(stt: dict) -> None:
    """Explains the store's connection state in plain words, with the way to recover."""
    state = stt["state"]
    if state == "disconnected":
        st.markdown('<div class="ask"><b>Sell on WhatsApp or Instagram?</b><p class="meta">Paste a customer\'s chat '
                    'and SellerPilot turns it into an order. No website needed.</p></div>', unsafe_allow_html=True)
        st.button("Add my first order", type="primary", icon=":material/add_circle:", on_click=go, args=("addorder",),
                  key=f"first_order_{st.session_state.get('_page_key', 'x')}")
        setup_checklist(None, 0)
    elif state == "connecting":
        st.info("Connected. Your first import from Shopify is starting; orders appear here within a minute.",
                icon=":material/hourglass_top:")
    elif state == "error":
        st.error(f"**Sync problem.** {stt['detail']}", icon=":material/sync_problem:")
        a, b = st.columns([1, 3])
        if a.button("Try again", icon=":material/sync:", type="primary", key="ov_retry"):
            try:
                with st.spinner("Checking with Shopify..."):
                    r = backend.sync(store, force=True) or {}
                st.toast(f"Synced {r.get('fetched', 0)} orders.")
            except ShopifyError as err:
                st.session_state["_flash"] = ("warning", str(err))
            st.rerun()
        conn = backend.connection(store) or {}
        woo = conn.get("kind") == "woocommerce"
        can_reconnect = not woo and backend.shopify_ready()
        b.caption(" ".join(filter(None, [
            "Your existing orders are safe." if stt.get("orders") else "",
            "If Shopify removed access, reconnect below; nothing is imported twice." if can_reconnect else
            "To reconnect, open Store setup." if woo else "",
            "Meanwhile you can still add orders from WhatsApp, Instagram or phone by hand."])))
        st.button("Add an order by hand", icon=":material/add_circle:", on_click=go, args=("addorder",),
                  key=f"err_add_{st.session_state.get('_page_key', 'x')}")
        if can_reconnect:
            connect_box("ov_reconnect", store)
    elif state == "empty":
        st.success(f"**Connected to {stt['shop']}.** Your store has no orders yet. Place a test order in Shopify "
                   "and it appears here within 30 seconds, already checked for COD risk.",
                   icon=":material/check_circle:")
    elif state == "stale":
        st.warning(stt["detail"], icon=":material/schedule:")


def status_cards(stt: dict, todo: list, stake: int) -> None:
    tone = {"ok": "good", "sample": "info", "csv": "info", "empty": "good", "connecting": "info"}.get(stt["state"],
                                                                                                    "risk")
    first = todo[0] if todo else None
    when = (stt.get("last_sync") or "").replace("T", " ")[:16]
    store_detail = (f"{stt['shop']} · last sync {when} UTC" if stt.get("shop") and when else stt["detail"])
    st.markdown(
        '<div class="status3">'
        f'<div class="sc"><div class="k">Store</div><div class="pill {tone}">{esc(stt["label"])}</div>'
        f'<div class="d">{esc(store_detail)}</div></div>'
        f'<div class="sc"><div class="k">Needs you</div><div class="n">{len(todo)}</div>'
        f'<div class="d">{"nothing waiting" if not todo else inr(stake) + " waiting on your decisions" if stake else "see below"}</div></div>'
        f'<div class="sc"><div class="k">Do now</div><div class="t">{esc(first[1]) if first else "You are all caught up"}'
        f'</div><div class="d">{esc(first[2]) if first else "New orders are checked as they arrive."}</div></div>'
        '</div>', unsafe_allow_html=True)


def overview() -> None:
    if not require_store("Welcome to SellerPilot"):
        return
    hour = datetime.now(ZoneInfo("Asia/Kolkata")).hour
    greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    stt = backend.store_status(store)
    header(greet, f"Here's {names[store]} today: what's connected, what needs you, and what to do next.")
    if store == DEMO and not user_id() and backend.mode != "api":
        a, b = st.columns([5, 1], vertical_alignment="center")
        a.info("You're exploring a demo store with sample data. Create a free account to add your own store.",
               icon=":material/storefront:")
        b.button("Sign up free", type="primary", on_click=go, args=("account",), width="stretch", key="ov_signup")
    if not stt["orders"]:
        store_state_panel(stt)
        return
    m = backend.metrics(store)
    cod = backend.cod_queue(store)
    ins = backend.insights(store)
    pending = backend.approvals(store)
    tickets = backend.tickets(store)
    high = [o for o in cod["orders"] if o["level"] == "high"]
    s = ins["summary"]
    t = backend.trends(store)
    k = t.get("kpis") or []
    todo = []
    if stt["state"] in ("error", "stale"):
        todo.append(("⚠️", "Fix the Shopify connection", stt["detail"][:140], "", "setup"))
    if high:
        todo.append(("📦", f"Confirm {len(high)} risky COD order{'s' if len(high) > 1 else ''} before they ship",
                     ", ".join(o["order_id"] for o in high[:4]) + (" and more" if len(high) > 4 else ""),
                     inr(sum(o["amount"] for o in high)), "cod"))
    if pending:
        todo.append(("🧑‍💼", f"Approve or reject {len(pending)} refund{'s' if len(pending) > 1 else ''}",
                     "Above your auto-approve limit or flagged for fraud", inr(sum(p["amount"] for p in pending)),
                     "approvals"))
    if tickets:
        todo.append(("🎫", f"Reply to {len(tickets)} open ticket{'s' if len(tickets) > 1 else ''}",
                     "Customers the AI handed over to you", "", "approvals"))
    top = next((p for p in ins["products"] if p["est_monthly_saving_inr"] and not p["low_sample"]), None)
    if top:
        todo.append(("↩️", f"Fix the listing for {top['product']}",
                     f"{top['return_rate']:.0%} returned, mostly {top['top_theme'].lower()}",
                     f"save ~{inr(top['est_monthly_saving_inr'])}/mo (estimate)", "returns"))
    ts = backend.tracker_summary(store)
    unpaid = [o for o in backend.payments_due(store) if o["payment"] == "upi_pending"]
    if unpaid:
        todo.insert(1 if high else 0, ("💸", f"Collect {inr(sum(o['amount'] for o in unpaid))} from {len(unpaid)} "
                                       f"customer{'s' if len(unpaid) > 1 else ''}",
                                       ", ".join(f"{o['order_id']} {o.get('customer_name') or ''}" for o in unpaid[:3]),
                                       inr(sum(o["amount"] for o in unpaid)), "payments"))
    topack = backend.tracker_orders(store, "To pack")
    if topack:
        todo.append(("📦", f"Pack {len(topack)} confirmed order{'s' if len(topack) > 1 else ''}",
                     ", ".join(o["order_id"] for o in topack[:4]), "", "orders"))
    stake = sum(o["amount"] for o in high) + sum(p["amount"] for p in pending) + sum(o["amount"] for o in unpaid)
    status_cards(stt, todo, stake)
    stage_tiles(ts)
    if stt["state"] in ("error", "stale"):
        store_state_panel(stt)
    section("Needs you today", "Most urgent first. Open takes you straight to the right screen.")
    if not todo:
        st.success("Nothing needs you right now. New orders are checked as they arrive.",
                   icon=":material/task_alt:")
    shown = [x for x in todo if not (x[4] == "setup" and stt["state"] in ("error", "stale"))]  # panel above has it
    if todo and not shown:
        st.caption("Fix the connection above; everything else is up to date.")
    for i, (icon, title, detail, amount, target) in enumerate(shown):
        a, b = st.columns([6, 1], vertical_alignment="center")
        a.markdown(f'<div class="todo"><div class="ic">{icon}</div><div class="t">{esc(title)}<small>{esc(detail)}'
                   f'</small></div><div class="amt">{esc(amount)}</div></div>', unsafe_allow_html=True)
        b.button("Open", key=f"todo{i}", on_click=go, args=(target,), width="stretch", type="primary" if i == 0
                 else "secondary", help=f"Go to {PAGES[target][0]}")
    lv = {lvl: sum(o["level"] == lvl for o in cod["orders"]) for lvl in ("high", "medium", "low")}
    if sum(lv.values()):
        section("COD orders waiting to ship", "Each parcel is checked before dispatch: red = confirm first, amber = "
                "watch, blue = safe to ship.")
        parcel_scene(lv, 220, f"{sum(lv.values())} COD orders waiting",
                     f"{lv['high']} confirm first · {lv['medium']} watch · {lv['low']} safe to ship")
    section("Your numbers", f"From your {stt['orders']} {'sample' if stt['state'] == 'sample' else 'store'} orders")
    last_rev = k[-1]["revenue"] if k else None
    strip([
        ("Revenue last month", inr(last_rev) if last_rev is not None else "-", "6-month trend", "",
         spark([r["revenue"] for r in k])),
        ("COD refusal rate", "-" if cod["cod_rto_rate"] is None else f"{cod['cod_rto_rate']:.0%}",
         "-" if cod["prepaid_rto_rate"] is None else f"vs {cod['prepaid_rto_rate']:.0%} for prepaid", "",
         spark([r["cod_rto_rate"] for r in k], MARIGOLD)),
        ("Return rate", f"{s['return_rate']:.0%}", f"{inr(s['refunded_inr'])} refunded in {ins['days']} days", "",
         spark([r["return_rate"] for r in k], MARIGOLD)),
        ("Savings found", f"~{inr(s['est_monthly_saving_inr'])}/mo", "estimate, see Return insights", "good"),
    ])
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
        with st.expander("3D map: where COD orders get refused", expanded=False, icon=":material/map:"):
            refusal_map(cities)
    done = backend.order_actions(store)
    if not conn:
        st.info("This is sample data, so tagging in Shopify is switched off. WhatsApp drafts work." if store == DEMO
                else "Tagging in Shopify needs a Shopify connection (Store setup). You can still prepare WhatsApp "
                "messages here.", icon=":material/link_off:")
    for o in q:
        if show != "all" and o["level"] != show:
            continue
        oid = o["order_id"]
        state = done.get(oid, {})
        with st.container(border=True):
            reasons = "".join(f'<div class="reason">{esc(r)}</div>' for r in o["reasons"])
            gaps = [g for g, miss in (("no pincode", not o.get("pincode")), ("no full address", not o.get("address")),
                                      ("no buyer history yet", any("first-time" in r for r in o["reasons"])))
                    if miss]
            gap = (f'<div class="gap">Assessment is limited: {esc(", ".join(gaps))}.</div>' if gaps else "")
            chips = ""
            if state.get("tagged"):
                chips += f'<span class="pill good">Tagged in Shopify: {esc(state["tagged"])}</span>'
            if state.get("draft"):
                chips += {"ready": '<span class="pill info">WhatsApp draft ready (not sent)</span>',
                          "sent": '<span class="pill good">Marked as sent</span>',
                          "discarded": '<span class="pill">Draft discarded</span>'}.get(state["draft"], "")
            st.markdown(
                f'<div class="order">{ring(o["score"], o["level"], o["level"].title() + " risk")}<div class="body"><div class="row"><div><span class="oid">{esc(oid)}</span>'
                f'<div class="prod">{esc(o["product"])} for {esc(o.get("customer_name"))}, {esc(o.get("city"))}</div>'
                f'<div class="meta">{esc(o.get("address"))}'
                f'{"" if (o.get("pincode") or "") in (o.get("address") or "") else " " + esc(o.get("pincode"))}'
                f'</div></div><div><div class="amt">'
                f'{inr(o["amount"])}</div><div class="meta" style="text-align:right">likely loss {inr(o["expected_loss_inr"])}'
                f'</div></div></div>{reasons}{gap}<div class="action">Next: {esc(o["action"])}</div>'
                f'{f"<div class=chips>{chips}</div>" if chips else ""}</div></div>', unsafe_allow_html=True)
            if o["level"] == "low":
                continue
            fail_key = f"codfail_{store}_{oid}"
            can_tag = bool(conn) and not state.get("tagged")
            c1, c2, _ = st.columns([1, 1, 1])
            if not can_tag:
                c1, c2 = c2, c1  # keep the visible button on the left
            if can_tag and c1.button("Tag in Shopify", key=f"tag_{oid}",
                                                              icon=":material/sell:", width="stretch"):
                try:
                    with st.spinner("Writing the tag to Shopify..."):
                        backend.tag_order(store, oid, ["cod-verify", f"rto-risk-{o['level']}"])
                    st.session_state.pop(fail_key, None)
                    st.toast(f"{oid} tagged in Shopify.", icon=":material/sell:")
                except Exception as err:  # noqa: BLE001
                    st.session_state[fail_key] = f"Tag not written. {err}"
                st.rerun()
            if not state.get("draft") and c2.button("Prepare WhatsApp message", key=f"msg_{oid}",
                                                    icon=":material/chat:", width="stretch"):
                try:
                    with st.spinner("Writing the message..."):
                        backend.prepare_cod_draft(store, o, lang)
                    st.session_state.pop(fail_key, None)
                except Exception as err:  # noqa: BLE001
                    st.session_state[fail_key] = f"Message not prepared. {err}"
                st.rerun()
            if st.session_state.get(fail_key):
                st.error(st.session_state[fail_key], icon=":material/error:")
            if state.get("draft") == "ready":
                txt = backend.prepare_cod_draft(store, o, lang)["message"]  # already saved: returns the same text
                with st.expander("WhatsApp message", expanded=True, icon=":material/chat:"):
                    st.markdown(phone(names[store], o.get("customer_name"), txt, o.get("phone") or ""),
                                unsafe_allow_html=True)
                    st.code(txt, language=None, wrap_lines=True)
                    link = whatsapp_link(o.get("phone"), txt)
                    if link:
                        st.link_button("Open in WhatsApp", link, icon=":material/send:", type="primary")
                        st.caption("Opens WhatsApp with the message filled in. You press send; SellerPilot doesn't "
                                   "send messages itself. Then mark it as sent in Automations → Outbox.")
                    else:
                        st.caption("No valid phone number on this order. Copy the message (icon at top right of the "
                                   "box) and send it yourself.")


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
        ("Savings found", f"~{inr(s['est_monthly_saving_inr'])}/mo", "estimate if you apply the fixes", "good"),
    ])
    st.caption(f"Based on the last {rep['days']} days of {'sample' if store == DEMO else 'your store'}'s orders: "
               f"{sum(p['delivered'] for p in rep['products'])} delivered, {s['returns']} returned. Products with fewer "
               "than 5 deliveries are listed separately because their percentages aren't reliable yet.")
    with st.expander("How the savings estimate works", icon=":material/calculate:"):
        st.markdown("For each product: (money refunded + ₹65 reverse shipping per return) × share of returns with "
                    "the top reason × the share that reason's fix usually prevents, spread over the months covered. "
                    "It's an estimate to rank fixes, not a promise.")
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
        try:
            with st.spinner("Thinking..."):
                r = backend.ask(store, q)
        except Exception as err:  # noqa: BLE001
            st.warning(f"I couldn't answer that ({type(err).__name__}). Try one of the example questions.")
            return
        st.markdown(f"### {r['answer']}")
        st.caption(f"Source: {'sample' if store == DEMO else names[store] + chr(39) + 's'} orders only, read-only. "
                   f"{len(r['rows'])} row{'s' if len(r['rows']) != 1 else ''}. The exact query is below.")
        if not r["rows"]:
            st.info("No matching data. Try a wider question, or one of the examples above.", icon=":material/search_off:")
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
    st.info("Approving records your decision and tells the customer. SellerPilot doesn't move money: issue the "
            "refund yourself in Shopify (Orders → the order → Refund) or your payment gateway.",
            icon=":material/info:")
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
                lim = backend.rules(store)["auto_refund_limit_inr"]
                why = ("Flagged by the fraud-risk agent" if level == "high"
                       else f"Above your auto-approve limit of {inr(lim)}")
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
                    st.session_state["_flash"] = ("success", f"Refund for {r['order_id']} approved and the customer "
                                                  f"was told. Now issue {inr(r['amount'])} in Shopify.")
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
    header("Store setup", "Bring orders in automatically from your website, share an order link, and check the rules "
           "your AI team follows.")
    if store:
        tab_live, tab_link, tab_new, tab_rules = st.tabs(["Connect your website", "Order link & button",
                                                          "Add a new store", f"Rules for {names[store]}"])
        with tab_live:
            connect_tab()
        with tab_link:
            order_link_tab()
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
        where = st.segmented_control("Where do you sell?", ["Shopify website", "WooCommerce (WordPress) website",
                                                            "WhatsApp, Instagram or other"],
                                     default="WhatsApp, Instagram or other", key="new_where")
        if where == "Shopify website" and backend.shopify_ready():
            connect_box("new")
        elif where == "WooCommerce (WordPress) website":
            woo_box("new")
        else:
            manual_store_form(csv_only=backend.shopify_ready())


def connect_box(key: str, store_id: str | None = None) -> None:
    """The whole Shopify setup for a seller: type the address, click, approve. We do the rest."""
    what = ("imports this store's orders and keeps them in sync every 30 seconds" if store_id else
            "creates your store, reads your refund policy, imports your orders and switches on COD checks and cart "
            "recovery")
    st.markdown(f'<div class="ask"><b>Connect your Shopify store</b><p class="meta">One click. SellerPilot {what}. '
                'No keys to copy.</p></div>', unsafe_allow_html=True)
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


def woo_box(key: str, store_id: str | None = None) -> None:
    """WooCommerce in three steps: site address, make a read-only key on your own site, paste it."""
    what = "imports this store's website orders" if store_id else "creates your store and imports your website orders"
    st.markdown(f'<div class="ask"><b>Connect your WooCommerce website</b><p class="meta">SellerPilot {what}, then '
                'checks for new ones every 30 seconds. It only reads orders; it can\'t change your site.</p></div>',
                unsafe_allow_html=True)
    site = st.text_input("1. Your website address", placeholder="mystore.in", key=f"woo_site_{key}")
    if not site.strip():
        return
    try:
        page = backend.woo_key_page(site)
    except Exception as err:  # noqa: BLE001
        st.warning(str(err))
        return
    st.markdown("**2. Make a key on your website.** The button opens the right page in your WordPress admin. "
                "Type *SellerPilot* as the description, choose **Read** as the permission, and press "
                "**Generate API key**.")
    st.link_button("Open the key page on my website", page, icon=":material/open_in_new:")
    with st.form(f"woo_{key}"):
        st.markdown("**3. Paste the two parts WordPress shows you.**")
        ck = st.text_input("Consumer key (starts with ck_)", key=f"woo_ck_{key}")
        cs = st.text_input("Consumer secret (starts with cs_)", type="password", key=f"woo_cs_{key}",
                           help="Stored encrypted and only sent to your own website.")
        if st.form_submit_button("Connect my website", type="primary", icon=":material/link:"):
            try:
                with st.spinner("Checking the key with your website and importing orders..."):
                    r = backend.woo_connect(user_id(), site, ck, cs, store_id)
            except LimitError as err:
                st.warning(str(err), icon=":material/workspace_premium:")
                return
            except (ShopifyError, PermissionError, ValueError) as err:
                st.error(str(err))
                return
            rep = r.get("sync") or {}
            if rep.get("error"):
                st.session_state["_flash"] = ("warning", f"Connected, but the first import failed: {rep['error']}")
            else:
                st.session_state["_flash"] = ("success", f"Connected {r['name']}. Imported {rep.get('fetched', 0)} "
                                              "orders; new ones arrive every 30 seconds.")
            go("orders", switch_store=r["store_id"])
            st.rerun()


def order_link_tab() -> None:
    """The seller's shareable order link (for WhatsApp bio, Instagram, or an 'Order now' button on any site)."""
    if store == DEMO:
        st.info("Create your own store to get an order link.", icon=":material/storefront:")
        return
    st.markdown("Customers open your link, pick an item and send their details. Each order appears in **Orders → "
                "To confirm**, so you never type it in. Prices always come from your list below.")
    cat = backend.store_setting(store, "catalog")
    if not cat:  # first time: suggest items the seller has already sold, with their prices
        seen = {}
        for o in backend.tracker_orders(store):
            if o.get("amount") and o.get("product"):
                seen.setdefault(o["product"].split(" + ")[0][:60], int(o["amount"] / max(1, o.get("quantity") or 1)))
        cat = "\n".join(f"{k} - {v}" for k, v in list(seen.items())[:15])
    with st.form("catalog"):
        text = st.text_area("Your items and prices (one per line, like: Cotton kurta set - 799)", value=cat,
                            height=160)
        if st.form_submit_button("Save items", icon=":material/save:"):
            from supportpilot.tracker import catalog_text, parse_catalog
            items = parse_catalog(text)
            backend.set_store_setting(store, "catalog", catalog_text(items))
            st.toast(f"Saved {len(items)} items." + ("" if items else " Add a price to each line."))
            st.rerun()
    from supportpilot.tracker import parse_catalog
    if not parse_catalog(backend.store_setting(store, "catalog")):
        st.caption("Add at least one item with a price to turn on your order link.")
        return
    link = backend.order_link(store)
    if not link:
        if st.button("Turn on my order link", type="primary", icon=":material/link:"):
            backend.order_link(store, create=True)
            st.rerun()
        return
    st.success("Your order link is on.", icon=":material/check_circle:")
    st.code(link, language=None, wrap_lines=True)
    a, b = st.columns(2)
    a.link_button("Open it like a customer", link, icon=":material/open_in_new:", width="stretch")
    from urllib.parse import quote
    b.link_button("Share on WhatsApp", f"https://wa.me/?text={quote(f'Order from {names[store]} here: {link}')}",
                  icon=":material/send:", width="stretch")
    st.markdown("**Add an Order now button to your website.** Paste this where you want the button:")
    st.code(f'<a href="{link}" target="_blank" rel="noopener" style="display:inline-block;padding:12px 22px;'
            'border-radius:10px;background:#ff7a1a;color:#1a0f05;font-weight:700;text-decoration:none">'
            'Order now</a>', language="html", wrap_lines=True)
    if st.button("Turn off this link", icon=":material/link_off:",
                 help="Use this if the link is getting fake orders. Turning it on again gives you a new link."):
        backend.disable_order_link(store)
        st.rerun()


def manual_store_form(csv_only: bool) -> None:
    a, b = st.columns(2)
    name = a.text_input("Store name", placeholder="e.g. Kalamkari Kraft")
    category = b.selectbox("What do you sell?", ["fashion", "electronics", "home", "beauty", "jewellery",
                                                 "grocery", "multi-category"])
    policy = st.text_area("Your return and refund policy (optional: leave empty for a standard 7-day policy)",
                          height=120,
                          placeholder="e.g. We accept returns within 7 days of delivery for unused items. "
                                      "Refunds go to the original payment method within 5-7 days...")
    opts = (["manual", "csv"] if csv_only else ["manual", "shopify", "csv"])
    source = st.radio("Where do your orders come from?", opts, horizontal=True, format_func={
        "manual": "WhatsApp / Instagram / phone (I'll add them)", "shopify": "Shopify",
        "csv": "Upload a CSV export"}.get)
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
                from supportpilot.stores import DEFAULT_POLICY
                policy = policy if len(policy.strip()) >= 40 else DEFAULT_POLICY
                rules, _ = backend.extract_rules(policy)
                csv_text = up.getvalue().decode("utf-8-sig") if source == "csv" else ""
                sid = backend.create_store(name, category, policy, csv_text, rules, user_id=user_id())
        except LimitError as err:
            st.warning(str(err), icon=":material/workspace_premium:")
            st.button("See plans", on_click=go, args=("account",), key="limit_plans")
        except Exception as err:
            st.error(f"Couldn't create the store: {err}")
        else:
            go({"shopify": "setup", "manual": "addorder"}.get(source, "overview"), switch_store=sid)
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
        stt = backend.store_status(store)
        if stt["state"] == "error":
            st.error(f"**Connected to {conn['shop']}, but the last sync failed.** {stt['detail']}",
                     icon=":material/sync_problem:")
            if conn.get("kind") == "woocommerce":
                woo_box("reconnect", store)
            elif backend.shopify_ready():
                connect_box("reconnect", store)
        elif stt["state"] == "connecting":
            st.info(f"Connected to **{conn['shop']}**. The first import hasn't finished yet.",
                    icon=":material/hourglass_top:")
        elif stt["state"] == "empty":
            st.success(f"Connected to **{conn['shop']}**. The store has no orders yet.", icon=":material/check_circle:")
        else:
            st.success(f"Connected to **{conn['shop']}**. New and updated orders sync every 30 seconds.",
                       icon=":material/check_circle:")
        last = conn.get("last_sync")
        strip([("Last successful sync", last.replace("T", " ")[:16] if last else "Never",
                "UTC" if last else "no sync has worked yet"),
               ("Orders in last sync", str(rep.get("fetched", 0)), "new or updated"),
               ("COD orders to ship", str(rep.get("cod_to_ship", 0)), "scored for risk")])
        a, b = st.columns(2)
        if a.button("Sync now", icon=":material/sync:", type="primary"):
            try:
                r = backend.sync(store, force=True) or {}
                src = "your website" if conn.get("kind") == "woocommerce" else "Shopify"
                st.toast(f"Synced {r.get('fetched', 0)} orders from {src}.")
            except ShopifyError as err:
                st.error(str(err))
            st.rerun()
        if b.button("Disconnect", icon=":material/link_off:"):
            backend.disconnect(store)
            st.rerun()
        return
    where = st.segmented_control("Your website runs on", ["Shopify", "WooCommerce (WordPress)", "Something else"],
                                 default="Shopify", key="live_where")
    if where == "WooCommerce (WordPress)":
        woo_box("existing", store)
        return
    if where == "Something else":
        st.markdown("For Dukaan, Instamojo, Wix or a site someone built for you:\n"
                    "- Put your **Order now button** on the site (see the *Order link & button* tab). Orders come "
                    "straight here.\n- Or export your orders as a CSV file and upload it when you add a store.")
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
  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, color="#3A3D66", fillcolor="#16183A",
        fontcolor="#F3F2FF", penwidth=1.2];
  edge [color="#6E6C99", fontname="Helvetica", fontsize=9, fontcolor="#B9B7D9"];
  seller [label="Seller\\npolicy + orders CSV", fillcolor="#3A2210", color="#FF7A1A"];
  onb [label="Onboarding agent\\npolicy → rules"];
  store [label="Store tenant\\nown database, vectors, rules", fillcolor="#231E52", color="#8A76F2"];
  seller -> onb -> store [label="seller approves"];
  subgraph cluster_agents { label="AI operations team"; style="rounded,dashed"; color="#8A76F2"; fontname="Helvetica";
    fontcolor="#C4B5FD";
    sup [label="Support agent\\nLangGraph, RAG, voice, photo"];
    fraud [label="Fraud-risk agent"];
    rto [label="COD risk agent"];
    ret [label="Returns analyst"];
    ana [label="Data analyst\\nsafe text-to-SQL"]; }
  store -> sup; store -> rto; store -> ret; store -> ana; sup -> fraud;
  owner [label="Owner\\napprovals, fixes, confirmations", fillcolor="#3A2210", color="#FF7A1A"];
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
            st.markdown(f'<div class="row"><b style="font-family:Archivo;font-size:1.2rem">{p["name"]}'
                        f'</b>{tag}</div><div class="strip-v" style="font:800 1.35rem Archivo;white-space:nowrap;margin:4px 0 '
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
                        remember(u["user_id"])
                        go("setup")
                        st.rerun()
            with tab_in, st.form("login"):
                email = st.text_input("Email", key="li_email")
                pw = st.text_input("Password", type="password", key="li_pw")
                if st.form_submit_button("Log in", type="primary", width="stretch"):
                    try:  # the account locks for 15 minutes after 5 wrong passwords (enforced on the server)
                        u = backend.login(email, pw)
                    except PermissionError as err:
                        u, locked = None, str(err)
                    else:
                        locked = ""
                    if locked:
                        st.error(locked)
                    elif u is None:
                        st.error("That email and password don't match.")
                    else:
                        remember(u["user_id"])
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
        try:
            backend.end_session(_stored_token())
        except Exception:  # noqa: BLE001
            pass
        for k in ("user_id", "store", "meta"):
            st.session_state.pop(k, None)
        st.session_state["_keep_clear"] = True
        st.session_state["_signed_out"] = True  # don't sign back in from the old token before it's cleared
        st.rerun()



# ================================================================ copilot (talk to your store)
SUGGESTIONS = ["What needs my attention today?", "Which COD orders are risky? Tag them in Shopify",
               "Recover abandoned carts on WhatsApp", "Why are products being returned?",
               "Turn on automatic WhatsApp confirmations", "What is my revenue by month?"]


def action_summary(act: dict) -> str:
    """What will change, where, and to which orders, before the seller confirms."""
    a = act.get("args") or {}
    ids = a.get("order_ids") or a.get("cart_ids") or []
    what = {"tag_orders": "Add the tag `cod-verify` to these orders in Shopify",
            "queue_cod": "Write WhatsApp confirmation drafts into your Outbox (nothing is sent)",
            "queue_carts": "Write cart-recovery drafts into your Outbox (nothing is sent)",
            "set_automation": f"Turn {'on' if a.get('enabled') else 'off'} this automation",
            "set_rule": f"Change the rule `{a.get('field')}` to {a.get('value')}",
            "listing_fix": "Write a listing fix you can copy (changes nothing)"}.get(act["kind"], act["kind"])
    lines = [f"- **Store:** {names[store]}", f"- **Change:** {what}"]
    if ids:
        lines.append(f"- **Affects:** {len(ids)}: {', '.join(map(str, ids[:8]))}{' …' if len(ids) > 8 else ''}")
    return "\n".join(lines)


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
                    elif done.startswith("FAILED: "):
                        st.error(f"Not done. {done[8:]}", icon=":material/error:")
                    elif "Couldn't" in done:
                        st.warning(done, icon=":material/warning:")
                    else:
                        st.success(done, icon=":material/check_circle:")
                elif turn.setdefault("confirm", {}).get(str(j)):
                    with st.container(border=True):
                        st.markdown(f"**Confirm:** {act['label']}")
                        st.markdown(action_summary(act))
                        y, n, _ = st.columns([1, 1, 3])
                        if y.button("Confirm", key=f"cpy_{store}_{i}_{j}", type="primary", icon=":material/check:"):
                            if not turn["done"].get(str(j)):  # never twice, even on a double click
                                try:
                                    turn["done"][str(j)] = backend.copilot_execute(store, act)
                                except Exception as err:  # noqa: BLE001
                                    turn["done"][str(j)] = f"FAILED: {err}"
                            st.rerun()
                        if n.button("Cancel", key=f"cpn_{store}_{i}_{j}"):
                            turn["confirm"].pop(str(j), None)
                            st.rerun()
                elif st.button(act["label"], key=f"cp_{store}_{i}_{j}", type="primary" if j == 0 else "secondary",
                               icon=":material/bolt:"):
                    turn["confirm"][str(j)] = True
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
    failing = bool(conn) and backend.store_status(store)["state"] == "error"
    src = "Website" if conn and conn.get("kind") == "woocommerce" else "Shopify"
    strip([("Automations on", f"{on} of {len(data['states'])}", "run on every sync", "good" if on else ""),
           ("Messages ready", str(len(data["outbox"])), "waiting for you to send"),
           (src, "Sync failing" if failing else "Connected" if conn else "Not connected",
            (f"{conn['shop']}: see Today" if failing else conn["shop"]) if conn else "connect in Store setup",
            "risk" if failing or not conn else "good")])
    trig = {"cod_tag_high": ("Every sync (30 s) finds a high-risk COD order", "Shopify connection", bool(conn)),
            "cod_whatsapp": ("Every sync finds a high or medium-risk COD order with a phone number", None, True),
            "cart_recovery": ("A Shopify checkout is abandoned for over 1 hour and has a phone number",
                              "Shopify connection (abandoned checkouts)", bool(conn))}
    for key, (title, desc) in data["catalog"].items():
        when, needs, ready = trig[key]
        last = (data.get("last") or {}).get(key)
        with st.container(border=True):
            a, b = st.columns([5, 1], vertical_alignment="center")
            on_now = data["states"][key]
            a.markdown(f"**{title}** <span class='pill {'good' if on_now and ready else 'risk' if on_now else ''}'>"
                       f"{'On' if on_now and ready else 'Waiting for ' + needs if on_now else 'Off'}</span>",
                       unsafe_allow_html=True)
            a.caption(f"When: {when}. Does: {desc}")
            if last:
                a.caption(f"Latest: {last['text']} ({str(last['created_at'])[:16]} UTC)")
            elif on_now:
                a.caption("Latest: nothing to do yet.")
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
    ("💬", "WhatsApp chat to order", "Paste the chat or speak it. The AI fills name, phone, address, items and "
     "payment; you check and save. Works for Instagram DMs and phone calls too."),
    ("🧾", "Track every order and rupee", "To confirm, packed, shipped, delivered. Who paid, who owes you, and "
     "one-tap UPI reminders and tracking links on WhatsApp."),
    ("📦", "COD risk, before you ship", "Every cash-on-delivery order is scored from your own history: pincode, "
     "buyer record and address quality. Risky ones get a WhatsApp confirmation and a tag in Shopify."),
    ("💬", "A support agent that knows your rules", "Answers customers in Hindi, Telugu, Tamil or English, tracks "
     "orders, and handles refunds by your policy. Big refunds wait for you."),
    ("↩️", "Why things come back", "Reads every return reason, finds the root cause per product, and writes the "
     "listing fix, with the rupees it saves."),
    ("🕵️", "Fraud checks", "Spots serial returners and photo mismatches, and sends them to you instead of paying out."),
    ("🧠", "Ask your data", "Ask plain questions like 'COD refusals by city' and get answers from your store. "
     "Read-only, and private data stays hidden."),
    ("🔌", "Your website too", "Shopify connects in one click; new orders arrive within 30 seconds. Any other "
     "site: upload a CSV."),
]


def landing() -> None:
    left, right = st.columns([1, 1.05], gap="large", vertical_alignment="center")
    left.markdown(
        '<div class="hero big" style="margin:0"><div><h1>Every order from WhatsApp and your website, in one place.</h1>'
        '<p class="lead">Paste a customer\'s WhatsApp chat and SellerPilot creates the order. Track packing, '
        'shipping and payments, send UPI reminders and tracking links in one tap, and catch risky COD orders '
        'before they ship.</p></div><div class="facts"><div><b>1 tap</b><span>chat to order</span></div><div>'
        '<b>28–35%</b><span>of COD orders come back: we flag them first</span></div></div></div>',
        unsafe_allow_html=True)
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
        if title in ("Automations", "Welcome to SellerPilot", "Add an order"):
            return True  # automations can be switched on before the first order; overview explains itself
        stt = backend.store_status(store)
        if stt["orders"]:
            return True
        header(title, "This screen fills in once your store has orders.")
        store_state_panel(stt)
        return False
    header(title, "Connect your store to get started. It takes one click.")
    if backend.mode != "api" and user_id() and backend.shopify_ready():
        connect_box(f"need_{title}")
        st.button("No Shopify? Set up from a CSV", icon=":material/upload_file:", on_click=go, args=("setup",),
                  key=f"need_{title}")
    else:
        st.button("Create my store", type="primary", icon=":material/add_business:", on_click=go, args=("setup",),
                  key=f"need_{title}")
    return False

# ================================================================ order tracker (website, WhatsApp, Instagram, phone)
from supportpilot.tracker import CHANNELS, NEXT, NEXT_LABEL, PAYMENTS, STAGES, reminder_text, tracking_text  # noqa: E402

STAGE_TONE = {"To confirm": "warn", "To pack": "info", "Packed": "info", "Shipped": "info", "Delivered": "good",
              "Returned": "risk", "Cancelled": ""}
PAY_TONE = {"paid": "good", "collected": "good", "upi_pending": "warn", "cod": "", "refused": "risk"}
EXAMPLE_CHAT = ("[9/12, 10:12] Meera Joshi: Hi! I want 2 cotton kurta sets, size M, blue colour\n"
                "[9/12, 10:13] Meera Joshi: Address: 14 Shanti Nagar, near Ganesh temple, Jaipur 302006\n"
                "[9/12, 10:13] Meera Joshi: I'll pay by UPI. Phone 98290 11223")


def stage_tiles(s: dict) -> None:
    tiles = "".join(f'<div class="stg"><span>{esc(lbl)}</span><b>{s["counts"].get(lbl, 0)}</b><i class="{STAGE_TONE[lbl]}">'
                    f'</i></div>' for _, lbl in STAGES[:6])
    st.markdown(f'<div class="stages">{tiles}</div>', unsafe_allow_html=True)


def wa_buttons(o: dict, container=None) -> None:
    """WhatsApp messages the seller sends with one tap (opens WhatsApp; the seller presses send)."""
    c = container or st
    name = names[store]
    msgs = []
    if o["status"] == "placed":
        msgs.append(("Confirm on WhatsApp", f"Hi {(o.get('customer_name') or 'there').split(' ')[0]}! Thanks for your "
                     f"order {o['order_id']} ({o['product']}, ₹{o['amount']:,}) from {name}. Please reply YES to "
                     "confirm, and share your full address with house number."))
    if o["payment"] == "upi_pending":
        msgs.append(("Send UPI reminder", reminder_text(o, name, backend.store_setting(store, "upi_id"))))
    msgs.append(("Send tracking link", tracking_text(o, name, backend.tracking_link(store, o["order_id"]))))
    cols = c.columns(len(msgs))
    for col, (label, text) in zip(cols, msgs):
        link = whatsapp_link(o.get("phone"), text)
        if link:
            col.link_button(label, link, icon=":material/send:", width="stretch",
                            type="primary" if label != "Send tracking link" else "secondary")
        else:
            with col.popover(label, width="stretch"):
                st.caption("No phone number on this order. Copy the message and send it yourself.")
                st.code(text, language=None, wrap_lines=True)


def order_detail(oid: str) -> None:
    o = backend.tracker_order(store, oid)
    if not o:
        return
    with st.container(border=True):
        pills = (f'<span class="pill">{esc(CHANNELS.get(o["channel"], o["channel"]))}</span> '
                 f'<span class="pill {STAGE_TONE.get(o["stage"], "")}">{esc(o["stage"])}</span> '
                 f'<span class="pill {PAY_TONE.get(o["payment"], "")}">{esc(PAYMENTS.get(o["payment"], o["payment"]))}</span>')
        st.markdown(f'<div class="od"><div><div class="odt">{esc(o["order_id"])} · {esc(o["product"])}'
                    f'{" × " + str(o["quantity"]) if (o.get("quantity") or 1) > 1 else ""}</div>'
                    f'<div class="meta">{esc(o.get("customer_name"))} · {esc(o.get("phone") or "no phone")} · '
                    f'{esc(o.get("address") or o.get("city") or "")}'
                    f'{"" if (o.get("pincode") or "") in (o.get("address") or "") else " " + esc(o.get("pincode"))}</div>'
                    f'<div style="margin-top:8px">{pills}</div></div><div class="odamt">{inr(o["amount"])}</div></div>',
                    unsafe_allow_html=True)
        if o["payment"] == "cod" and o["status"] in ("placed", "confirmed", "packed"):
            risk = next((r for r in backend.cod_queue(store)["orders"] if r["order_id"] == oid), None)
            if risk and risk["level"] != "low":
                st.markdown(f'<div class="riskbox {risk["level"]}"><b>COD risk {risk["score"]}/100 '
                            f'({esc(risk["level"])})</b> · {esc("; ".join(r.split(": ", 1)[-1] for r in risk["reasons"][:3]))}'
                            f'<div style="margin-top:4px"><b>Next:</b> {esc(risk["action"])}</div></div>',
                            unsafe_allow_html=True)
        nxt = NEXT.get(o["status"])
        a, b, c = st.columns([1.5, 1.2, 0.9])
        if nxt == "shipped":
            with a.popover("Mark shipped", icon=":material/local_shipping:", width="stretch"):
                courier = st.text_input("Courier", placeholder="Delhivery, DTDC, India Post…", key=f"cr_{oid}")
                awb = st.text_input("Tracking number (optional)", key=f"awb_{oid}")
                if st.button("Save: shipped", type="primary", key=f"ship_{oid}"):
                    backend.set_stage(store, oid, "shipped", courier, awb)
                    st.rerun()
        elif nxt and a.button(NEXT_LABEL[nxt], type="primary", icon=":material/arrow_forward:", width="stretch",
                              key=f"nx_{oid}"):
            backend.set_stage(store, oid, nxt)
            st.toast(f"{oid}: {NEXT_LABEL[nxt].replace('Mark ', '')}.")
            st.rerun()
        keys = list(PAYMENTS)
        pay = b.selectbox("Payment", keys, index=keys.index(o["payment"]) if o["payment"] in keys else 0,
                          format_func=PAYMENTS.get, key=f"pay_{oid}", label_visibility="collapsed")
        if pay != o["payment"]:
            backend.set_payment(store, oid, pay)
            st.rerun()
        with c.popover("More", icon=":material/more_horiz:", width="stretch"):
            if st.button("Customer refused / returned", key=f"rto_{oid}", width="stretch"):
                backend.set_stage(store, oid, "rto")
                st.rerun()
            if st.button("Cancel order", key=f"cx_{oid}", width="stretch"):
                backend.set_stage(store, oid, "cancelled")
                st.rerun()
            st.divider()
            sure = st.checkbox("Delete it for good (a test or duplicate order)", key=f"delok_{oid}")
            if st.button("Delete order", key=f"del_{oid}", width="stretch", icon=":material/delete:", disabled=not sure):
                backend.delete_order(store, oid)
                st.session_state["_flash"] = ("success", f"Deleted {oid}.")
                st.session_state.pop("ord_pick", None)
                st.rerun()
        wa_buttons(o)
        if o.get("events"):
            st.markdown('<div class="tl">' + "".join(
                f'<div><i></i><span>{esc(e["text"])}</span><small>{esc(str(e["created_at"])[:16].replace("T", " "))}'
                '</small></div>' for e in o["events"]) + "</div>", unsafe_allow_html=True)


def orders_page() -> None:
    if not require_store("Orders"):
        return
    header("Orders", "Every order from your website, WhatsApp, Instagram and phone calls, in one list. "
           "Pick one to move it forward.")
    s = backend.tracker_summary(store)
    stage_tiles(s)
    a, b, c = st.columns([3, 1.2, 1.6], vertical_alignment="bottom")
    labels = ["All"] + [lbl for _, lbl in STAGES[:6]]
    stage = a.segmented_control("Stage", labels, default="All", key="ord_stage",
                                format_func=lambda x: f"{x} {s['total'] if x == 'All' else s['counts'].get(x, 0)}")
    ch = b.selectbox("Came from", ["all"] + list(CHANNELS), key="ord_ch",
                     format_func=lambda x: "All channels" if x == "all" else CHANNELS[x])
    q = c.text_input("Search", placeholder="Order, name, phone or product", key="ord_q")
    rows = backend.tracker_orders(store, None if stage in (None, "All") else stage, None if ch == "all" else ch)
    if q.strip():
        k = q.strip().lower()
        rows = [o for o in rows if k in " ".join(str(o.get(f) or "") for f in
                                                 ("order_id", "customer_name", "phone", "product", "city")).lower()]
    if not rows:
        st.info("No orders match. Add one from WhatsApp, or clear the filters.", icon=":material/search_off:")
        st.button("Add an order", type="primary", icon=":material/add:", on_click=go, args=("addorder",),
                  key="ord_empty_add")
        return
    left, right = st.columns([1.25, 1], gap="medium")
    with left:
        short = {"paid": "Paid", "collected": "Paid", "upi_pending": "UPI due", "cod": "COD", "refused": "Refused"}
        df = pd.DataFrame([{"Order": o["order_id"], "Customer": o.get("customer_name") or "", "Amount": o["amount"],
                            "Pay": short.get(o["payment"], o["payment"]), "Stage": o["stage"], "Item": o["product"]}
                           for o in rows])
        ev = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key="ord_tbl", height=min(560, 40 + 35 * len(df)),
                          column_config={"Amount": st.column_config.NumberColumn(format="₹%d")})
        picked = ev.selection.rows if ev and ev.selection else []
        if picked:
            st.session_state["ord_sel"] = df.iloc[picked[0]]["Order"]
        st.caption(f"{len(rows)} order{'s' if len(rows) != 1 else ''}. Click a row to open it.")
    sel = st.session_state.get("ord_sel")
    if sel not in {o["order_id"] for o in rows}:  # open the first order that needs something, not a finished one
        sel = next((o["order_id"] for o in rows if o["status"] in ("placed", "confirmed", "packed")), rows[0]["order_id"])
    with right:
        order_detail(sel)


def _export_chats(files) -> list[dict]:
    """WhatsApp 'Export chat' files (.txt, or the .zip a phone makes): one file is one customer's chat. The
    customer's name comes from the file name; only the most recent part is read (the latest order)."""
    import io
    import zipfile
    out = []
    for f in files or []:
        raw, name = f.getvalue(), f.name
        if name.lower().endswith(".zip"):
            try:
                z = zipfile.ZipFile(io.BytesIO(raw))
                txt = next((n for n in z.namelist() if n.lower().endswith(".txt")), None)
                raw = z.read(txt) if txt else b""
            except (zipfile.BadZipFile, KeyError):
                raw = b""
        text = raw.decode("utf-8-sig", errors="ignore").strip()
        if not text:
            continue
        who = re.sub(r"(?i)^whatsapp chat\s*(?:with|-)\s*|\.(txt|zip)$", "", name).strip(" -_")
        out.append({"customer": who, "text": text[-4000:]})
    return out


PAY_LABEL = {"upi_pending": "UPI not paid", "paid": "Paid", "cod": "COD"}


def bulk_orders() -> None:
    """Many customers' chats in one go: read them all, check one table, save the ones you tick."""
    from supportpilot.tracker import split_chats
    txt = st.text_area("Paste chats from several customers", height=150, key="bulk_text",
                       placeholder="Copy messages from each customer's chat and paste them one after another. "
                                   "SellerPilot separates them by customer.")
    files = st.file_uploader("Or upload WhatsApp chat exports (in a chat: ⋮ → More → Export chat → Without media)",
                             type=["txt", "zip"], accept_multiple_files=True, key="bulk_files")
    if st.button("Read all chats", type="primary", icon=":material/auto_awesome:",
                 disabled=not (txt.strip() or files)):
        chats = split_chats(txt) + _export_chats(files)
        if not chats:
            st.warning("Couldn't find any customer messages in that. Paste the chats as copied from WhatsApp.")
            return
        if len(chats) > 30:
            st.info(f"Found {len(chats)} chats. Reading the first 30; add the rest in a second batch.")
        with st.spinner(f"Reading {min(30, len(chats))} chats..."):
            st.session_state["bulk_res"] = backend.extract_many(store, chats)
        st.session_state["bulk_v"] = st.session_state.get("bulk_v", 0) + 1
        st.rerun()
    res = st.session_state.get("bulk_res")
    if not res:
        return
    hows = {r["how"] for r in res}
    section(f"Check {len(res)} orders", "Edit anything in the table, untick the ones that aren't orders, then save. "
            + ("Read by AI." if hows == {"ai"} else "Read by simple rules (the AI is off or couldn't be reached), so "
               "check carefully."))
    rows = []
    for r in res:
        d, w = r["draft"], r["warnings"]
        blocking = not d.get("is_order", True) or not d.get("product") or not d.get("unit_price")
        rows.append({"Save": not blocking, "Customer": d.get("customer_name", ""), "Phone": d.get("phone", ""),
                     "Item": d.get("product", ""), "Qty": int(d.get("quantity") or 1),
                     "Price each ₹": int(d.get("unit_price") or 0), "Payment": PAY_LABEL.get(d.get("payment"), "UPI not paid"),
                     "Address": d.get("address", ""), "City": d.get("city", ""), "PIN": d.get("pincode", ""),
                     "Check": "; ".join(x.split(":")[0] for x in w) or "Looks complete"})
    edited = st.data_editor(
        pd.DataFrame(rows), key=f"bulk_ed_{st.session_state.get('bulk_v', 0)}", hide_index=True, width="stretch",
        column_config={"Save": st.column_config.CheckboxColumn(width="small"),
                       "Qty": st.column_config.NumberColumn(min_value=1, max_value=99, width="small"),
                       "Price each ₹": st.column_config.NumberColumn(min_value=0, step=1),
                       "Payment": st.column_config.SelectboxColumn(options=list(PAY_LABEL.values()), required=True),
                       "Check": st.column_config.TextColumn(disabled=True, width="medium")})
    a, b, _ = st.columns([1.3, 1, 2])
    n = int(edited["Save"].sum())
    if a.button(f"Save {n} orders", type="primary", icon=":material/check:", disabled=n == 0, width="stretch"):
        back = {v: k for k, v in PAY_LABEL.items()}
        saved, failed, keep = [], [], []
        for i, r in edited.iterrows():
            if not r["Save"]:
                continue
            try:
                o = backend.add_order(store, {"customer_name": r["Customer"], "phone": str(r["Phone"] or ""),
                                              "product": r["Item"], "quantity": int(r["Qty"] or 1),
                                              "unit_price": int(r["Price each ₹"] or 0),
                                              "payment": back.get(r["Payment"], "upi_pending"),
                                              "address": r["Address"], "city": r["City"], "pincode": str(r["PIN"] or ""),
                                              "channel": "whatsapp"})
                saved.append(o["order_id"])
            except ValueError as err:
                failed.append(f"{r['Customer'] or 'A row'}: {err}")
                keep.append(i)
        if failed:  # keep only the rows that still need fixing, with the seller's edits
            back_pay = {v: k for k, v in PAY_LABEL.items()}
            left = []
            for i in keep:
                r = edited.loc[i]
                d = res[i]["draft"] | {"customer_name": r["Customer"], "phone": str(r["Phone"] or ""),
                                       "product": r["Item"], "quantity": int(r["Qty"] or 1),
                                       "unit_price": int(r["Price each ₹"] or 0), "address": r["Address"],
                                       "city": r["City"], "pincode": str(r["PIN"] or ""),
                                       "payment": back_pay.get(r["Payment"], "upi_pending")}
                left.append(res[i] | {"draft": d})
            st.session_state["bulk_res"] = left
            st.session_state["bulk_v"] = st.session_state.get("bulk_v", 0) + 1
            st.session_state["_flash"] = ("warning", f"Saved {len(saved)}. Fix these and save again: "
                                          + " ".join(failed))
            st.rerun()
        else:
            st.session_state.pop("bulk_res", None)
            st.session_state["_flash"] = ("success", f"Saved {len(saved)} orders: {', '.join(saved)}. They're in "
                                          "Orders → To confirm.")
            go("orders")
            st.rerun()
    if b.button("Clear", width="stretch"):
        st.session_state.pop("bulk_res", None)
        st.rerun()


def add_order_page() -> None:
    if not require_store("Add an order"):
        return
    header("Add an order", "Got an order on WhatsApp, Instagram or a phone call? Paste the chat or speak it. "
           "SellerPilot fills the order; you check it and save.")
    saved = st.session_state.pop("ao_saved", None)
    if saved:
        o = backend.tracker_order(store, saved)
        st.success(f"Saved {saved} for {o.get('customer_name')} ({inr(o['amount'])}). Send them a message:",
                   icon=":material/check_circle:")
        wa_buttons(o)
        st.button("Open it in Orders", on_click=go, args=("orders",), key="ao_open")
    t1, tb, t2, t3 = st.tabs(["Paste the chat", "Many chats at once", "Speak it", "Type it"])
    with tb:
        bulk_orders()
    with t1:
        txt = st.text_area("Customer's messages", height=170, key="ao_text",
                           placeholder="Copy the messages from WhatsApp (long-press → Copy) and paste them here")
        x, y, _ = st.columns([1.2, 1, 2])
        if x.button("Read the message", type="primary", icon=":material/auto_awesome:", width="stretch",
                    disabled=not txt.strip()):
            with st.spinner("Reading the chat..."):
                st.session_state["ao_draft"] = backend.extract_order(store, txt) + ("whatsapp",)
            st.session_state["ao_v"] = st.session_state.get("ao_v", 0) + 1
            st.rerun()
        y.button("Try an example", width="stretch", on_click=lambda: st.session_state.update(ao_text=EXAMPLE_CHAT))
    with t2:
        audio = st.audio_input("Say the order: name, item, price, address and how they'll pay", key="ao_audio")
        if audio is not None and st.button("Use this recording", type="primary", icon=":material/graphic_eq:"):
            try:
                with st.spinner("Listening..."):
                    said = backend.transcribe(store, None, audio.getvalue())
                st.session_state["ao_draft"] = backend.extract_order(store, said) + ("phone",)
                st.session_state["ao_v"] = st.session_state.get("ao_v", 0) + 1
                st.rerun()
            except NotImplementedError:
                st.warning("Voice needs the AI key. Paste the chat or type the order instead.")
            except Exception as err:  # noqa: BLE001
                st.warning(f"Couldn't understand the recording ({type(err).__name__}). Try again or type it.")
    with t3:
        if st.button("Start a blank order", icon=":material/edit_note:"):
            st.session_state["ao_draft"] = ({}, "you", [], "phone")
            st.session_state["ao_v"] = st.session_state.get("ao_v", 0) + 1
            st.rerun()
    if "ao_draft" not in st.session_state:
        return
    d, how, warn, ch0 = st.session_state["ao_draft"]
    v = st.session_state.get("ao_v", 0)
    section("Check and save", "Filled by AI from the chat. Nothing is saved until you press Save." if how == "ai"
            else "The AI couldn't be reached just now, so simple rules filled this in. Please check every field."
            if how == "ai_failed"
            else "Filled from the chat by rules (AI is off). Please check every field." if how == "rules"
            else "Fill in the order.")
    for w in warn:
        st.warning(w, icon=":material/info:")
    # Not an st.form: inside a form the total can't update until Save is pressed, so it showed ₹0 while the
    # seller typed a price. Keys carry the draft number, so reading a new chat starts from fresh values.
    with st.container(border=True):
        k = f"ao_{v}_"
        a, b = st.columns(2)
        name = a.text_input("Customer name", d.get("customer_name", ""), key=k + "name")
        phone = b.text_input("Phone (10 digits)", d.get("phone", ""), key=k + "phone")
        addr = st.text_input("Delivery address", d.get("address", ""), key=k + "addr")
        a, b, c = st.columns(3)
        city = a.text_input("City", d.get("city", ""), key=k + "city")
        pin = b.text_input("PIN code", d.get("pincode", ""), key=k + "pin")
        chans = list(CHANNELS)
        ch = c.selectbox("Came from", chans, index=chans.index(ch0) if ch0 in chans else 1, format_func=CHANNELS.get,
                         key=k + "ch")
        a, b, c = st.columns([2, 1, 1])
        product = a.text_input("What they ordered (with size/colour)", d.get("product", ""), key=k + "product")
        qty = b.number_input("Quantity", 1, 999, int(d.get("quantity") or 1), key=k + "qty")
        price = c.number_input("Price each (₹)", 0, 10_000_000, int(d.get("unit_price") or 0), step=50,
                               key=k + "price")
        pays = ["upi_pending", "paid", "cod"]
        pay = st.radio("Payment", pays, index=pays.index(d.get("payment")) if d.get("payment") in pays else 0,
                       format_func=PAYMENTS.get, horizontal=True, key=k + "pay")
        st.markdown(f"**Total: {inr(qty * price)}**")
        if st.button("Save order", type="primary", icon=":material/check:", key=k + "save"):
            try:
                o = backend.add_order(store, {"customer_name": name, "phone": phone, "address": addr, "city": city,
                                              "pincode": pin, "product": product, "quantity": qty,
                                              "unit_price": price, "payment": pay, "channel": ch})
            except ValueError as err:
                st.error(str(err))
            else:
                st.session_state.pop("ao_draft", None)
                st.session_state["ao_saved"] = o["order_id"]
                st.session_state["ord_sel"] = o["order_id"]
                st.rerun()


def payments_page() -> None:
    if not require_store("Payments"):
        return
    header("Payments", "Who has paid, who hasn't, and one-tap WhatsApp reminders. SellerPilot never takes or "
           "holds money.")
    s = backend.tracker_summary(store)
    strip([("Received", inr(s["received"]), "paid by UPI, card or collected COD", "good"),
           ("UPI not paid yet", inr(s["upi_pending"]), "promised, not received", "risk" if s["upi_pending"] else ""),
           ("COD to collect", inr(s["cod_to_collect"]), "when the parcel is delivered")])
    upi = backend.store_setting(store, "upi_id")
    with st.expander("Your UPI ID for payment links" + ("" if upi else " (add it once)"), expanded=not upi,
                     icon=":material/qr_code_2:"):
        with st.form("upi_form"):
            val = st.text_input("UPI ID", upi, placeholder="yourname@okaxis")
            if st.form_submit_button("Save UPI ID", type="primary"):
                if val and not re.fullmatch(r"[\w.\-]{2,}@[A-Za-z]{2,}", val.strip()):
                    st.error("That doesn't look like a UPI ID (like yourname@okaxis).")
                else:
                    backend.set_store_setting(store, "upi_id", val)
                    st.rerun()
    due = backend.payments_due(store)
    section(f"Waiting for money ({len(due)})", "Oldest first")
    if not due:
        st.success("Everyone has paid. Nothing to chase.", icon=":material/task_alt:")
    for o in sorted(due, key=lambda r: r.get("order_date") or ""):
        with st.container(border=True):
            a, b, c = st.columns([3, 1.2, 1.6], vertical_alignment="center")
            a.markdown(f'**{esc(o["order_id"])} · {esc(o.get("customer_name"))}**  \n'
                       f'<span class="meta">{esc(o["product"])} · ordered {esc(o.get("order_date") or "")} · '
                       f'{esc(CHANNELS.get(o["channel"], o["channel"]))}</span>', unsafe_allow_html=True)
            b.markdown(f'<div class="odamt">{inr(o["amount"])}</div><span class="pill {PAY_TONE.get(o["payment"], "")}">'
                       f'{esc(PAYMENTS[o["payment"]])}</span>', unsafe_allow_html=True)
            if o["payment"] == "upi_pending":
                link = whatsapp_link(o.get("phone"), reminder_text(o, names[store], upi))
                if link:
                    c.link_button("Send UPI reminder", link, type="primary", icon=":material/send:", width="stretch")
                if c.button("Mark paid", key=f"pd_{o['order_id']}", width="stretch"):
                    backend.set_payment(store, o["order_id"], "paid")
                    st.rerun()
            else:
                c.caption("Collect when delivered. Mark it delivered in Orders.")


def track_view(ref: str) -> None:
    """The customer's tracking page: opened from a WhatsApp link, no login, only their own order."""
    st.markdown('<style>[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],'
                '[data-testid="stExpandSidebarButton"]{display:none}.block-container{max-width:560px}</style>',
                unsafe_allow_html=True)
    try:
        v = get_backend(APP_VERSION).public_track(ref)
    except Exception:  # noqa: BLE001
        v = None
    if not v:
        st.markdown('<div class="trk"><h1>Tracking link not found</h1><p>Please ask the seller to send it again.</p>'
                    '</div>', unsafe_allow_html=True)
        return
    steps = "".join(f'<div class="ts {"done" if s["done"] else ""} {"cur" if s["current"] else ""}"><i></i>'
                    f'<span>{esc(s["label"])}</span></div>' for s in v["steps"])
    ship = (f'<p class="meta">Shipped with {esc(v["courier"])}{" · tracking " + esc(v["tracking_id"]) if v.get("tracking_id") else ""}'
            '</p>' if v.get("courier") else "")
    head = "This order was returned or cancelled" if v["returned"] else f'{esc(v["stage"])}, {esc(v["first_name"])}'
    st.markdown(f'<div class="trk"><div class="trs">{esc(v["store_name"])}</div><h1>{head}</h1>'
                f'<p>{esc(v["product"])}{" × " + str(v["quantity"]) if (v.get("quantity") or 1) > 1 else ""} · '
                f'{inr(v["amount"])} · {esc(v["payment"])}</p>{ship}<div class="tsteps">{steps}</div>'
                f'<p class="meta">Order {esc(v["order_id"])}. Questions? Reply to the seller on WhatsApp.</p></div>',
                unsafe_allow_html=True)


def order_view(ref: str) -> None:
    """The seller's public order link: customers pick an item and send their details. No login. Prices come
    from the seller's list; the order lands in the seller's 'To confirm' column."""
    st.markdown('<style>[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],'
                '[data-testid="stExpandSidebarButton"]{display:none}.block-container{max-width:600px}</style>',
                unsafe_allow_html=True)
    b = get_backend(APP_VERSION)
    try:
        f = b.public_order_form(ref)
    except Exception:  # noqa: BLE001
        f = None
    if not f:
        st.markdown('<div class="trk"><h1>This order link isn\'t active</h1><p>Please ask the seller for a new '
                    'link.</p></div>', unsafe_allow_html=True)
        return
    done = st.session_state.get("_placed")
    if done:
        st.markdown(f'<div class="trk"><div class="trs">{esc(f["store_name"])}</div><h1>Order received</h1>'
                    f'<p>{esc(done["product"])}{" × " + str(done["quantity"]) if done["quantity"] > 1 else ""} · '
                    f'{inr(done["amount"])}</p><p class="meta">Order {esc(done["order_id"])}. The seller will confirm '
                    'it with you on WhatsApp.</p></div>', unsafe_allow_html=True)
        st.link_button("Track this order", done["track"], type="primary", icon=":material/local_shipping:",
                       width="stretch")
        if st.button("Place another order", width="stretch"):
            st.session_state.pop("_placed", None)
            st.rerun()
        return
    st.markdown(f'<div class="trk"><div class="trs">{esc(f["store_name"])}</div><h1>Place your order</h1>'
                '<p class="meta">Fill this in and the seller confirms it with you on WhatsApp. Nothing is charged '
                'here.</p></div>', unsafe_allow_html=True)
    if not f["catalog"]:
        st.info("The seller hasn't added their items yet. Please order on WhatsApp for now.")
        return
    items = {f'{c["name"]} · {inr(c["price"])}': c["name"] for c in f["catalog"]}
    with st.form("public_order"):
        pick = st.selectbox("What would you like?", list(items))
        a, c = st.columns([1, 2])
        qty = a.number_input("Quantity", 1, 20, 1)
        notes = c.text_input("Size, colour or note (optional)", max_chars=200)
        name = st.text_input("Your name", max_chars=60)
        phone = st.text_input("Mobile number (WhatsApp)", max_chars=14, placeholder="10 digits")
        addr = st.text_area("Delivery address (house or flat number, street, landmark)", height=80, max_chars=200)
        x, y = st.columns(2)
        city = x.text_input("City", max_chars=40)
        pin = y.text_input("PIN code", max_chars=6)
        pay = st.radio("How will you pay?", ["upi", "cod"], horizontal=True,
                       format_func={"upi": "UPI (the seller sends a payment link)", "cod": "Cash on delivery"}.get)
        hp = st.text_input("Leave this empty", key="hp_field", label_visibility="collapsed")  # bots fill it
        sent = st.form_submit_button("Send my order", type="primary", width="stretch")
    st.markdown('<style>div[data-testid="stTextInput"]:has(input[aria-label="Leave this empty"]){display:none}'
                '</style>', unsafe_allow_html=True)
    if sent:
        import time as _t
        if hp or _t.time() - st.session_state.get("_last_order", 0) < 30:
            st.warning("Please wait a moment before sending another order.")
            return
        try:
            r = b.public_place_order(ref, {"product": items[pick], "quantity": qty, "notes": notes,
                                           "customer_name": name, "phone": phone, "address": addr, "city": city,
                                           "pincode": pin, "payment": pay})
        except (ValueError, PermissionError) as err:
            st.warning(str(err))
            return
        st.session_state["_last_order"] = _t.time()
        st.session_state["_placed"] = r
        st.rerun()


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
    remember(r["user_id"])
    st.session_state["_switch_store"] = r["store_id"]
    st.session_state["_goto"] = "overview"
    rep = r.get("sync") or {}
    st.session_state["_flash"] = ("warning", f"Connected, but the first import failed: {rep['error']}") \
        if rep.get("error") else ("success", f"**{r['name']}** is connected. Imported {rep.get('fetched', 0)} orders; "
                                             "COD checks and cart recovery are on. New orders arrive by themselves.")


if st.query_params.get("t") and backend.mode != "api":
    track_view(st.query_params.get("t"))
    st.stop()
if st.query_params.get("order") and backend.mode != "api":
    order_view(st.query_params.get("order"))
    st.stop()
shopify_return()
restore_session()
if user_id() and current_user() is None:
    st.session_state.pop("user_id", None)
visitor = backend.mode != "api" and not user_id() and not backend.show_demo

def legal() -> None:
    header("Privacy and terms", "Plain words about what SellerPilot keeps, why, and what you agree to. "
           "Last updated 9 December 2026.")
    priv, terms = st.tabs(["Privacy", "Terms of use"])
    with priv:
        st.markdown(f"""
**What we keep.** Your account (name, email and a scrypt hash of your password, never the password itself), and
for each of your stores the orders you add or import: customer names, phone numbers, delivery addresses, items,
amounts, payment and delivery status. If you connect Shopify or WooCommerce, we keep the access key for it,
encrypted.

**Why.** Only to run SellerPilot for you: to show and track your orders, score cash-on-delivery risk, prepare
WhatsApp messages and tracking links. We don't sell data, show ads, or use your customers' details for anything
else.

**Who can see it.** Only you, signed in to your account. Your customers can see one order each, through the
tracking link you send them (first name, item, amount and status; never the address or phone number).

**AI.** When the AI is on, the chat text you paste is sent to the AI provider (Groq) to read it into an order.
Nothing is saved there by SellerPilot.

**Where it's stored.** On the app's server and, for backups, in a Postgres database (Neon). Connections use
HTTPS.

**Staying signed in.** Your browser keeps one random sign-in code for 30 days, so you don't have to log in on every
visit. Log out to remove it. No tracking or advertising cookies.

**Your choices.** You can delete any order (Orders → More → Delete order), disconnect a website, or ask us to delete
your account and all its stores by opening an issue on [GitHub]({GITHUB_URL}/issues).
""")
    with terms:
        st.markdown("""
**The service.** SellerPilot helps you track orders and prepares messages. It never sends WhatsApp messages,
takes payments, issues refunds or changes your website by itself; you do those, and you check what the AI fills in.

**Your customers' data.** You confirm that your customers shared their details with you to get their order, and
you use SellerPilot only to fulfil and support those orders.

**Fair use.** Don't use SellerPilot for spam, fake orders, or anything unlawful. We may suspend accounts that do.

**Plans.** The Free plan has the limits shown under Plans & account. Paid plans and trials show their price and
limits before you choose them.

**No guarantee.** COD risk scores and AI-read orders are guidance, not certainty. SellerPilot is provided as is,
and we aren't liable for losses from orders, deliveries or decisions made with it.

**Changes.** We'll show the date at the top when these terms change.
""")


PAGES = {
    "home": ("Home", ":material/home:", landing),
    "overview": ("Today", ":material/space_dashboard:", overview),
    "orders": ("Orders", ":material/inventory_2:", orders_page),
    "addorder": ("Add order", ":material/add_circle:", add_order_page),
    "payments": ("Payments", ":material/currency_rupee:", payments_page),
    "copilot": ("Ask SellerPilot", ":material/graphic_eq:", copilot),
    "automations": ("Automations", ":material/bolt:", automations_page),
    "support": ("Customer support", ":material/forum:", support),
    "cod": ("COD risk", ":material/local_shipping:", cod_risk),
    "returns": ("Return insights", ":material/assignment_return:", return_insights),
    "ask": ("Ask your data", ":material/query_stats:", ask_data),
    "approvals": ("Approvals & tickets", ":material/task_alt:", approvals),
    "setup": ("Channels & setup", ":material/storefront:", setup),
    "account": ("Plans & account", ":material/account_circle:", account),
    "how": ("How it works", ":material/schema:", how),
    "legal": ("Privacy and terms", ":material/policy:", legal),
}
visible = ["home", "account", "how", "legal"] if visitor else [k for k in PAGES if k != "home"]
default = visible[0]


def _signin_needed() -> None:
    """A signed-out visitor opened a seller page by its address (or a returning seller's sign-in is still being
    restored, which takes a moment): ask them to sign in instead of showing 'Page not found'."""
    header("Sign in to continue", "This page shows a seller's own orders. If you were signed in on this browser, "
           "it opens by itself in a moment.")
    st.button("Log in or create a free account", type="primary", icon=":material/login:", on_click=go,
              args=("account",), key="signin_needed")


# Register every page, so an address like /orders always resolves; pages a visitor can't use show a sign-in step.
pages = {k: st.Page(PAGES[k][2] if k in visible else _signin_needed, title=PAGES[k][0], icon=PAGES[k][1],
                    default=k == default, **({} if k == default else {"url_path": k})) for k in PAGES}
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
        groups = (("Your orders", ["overview", "orders", "addorder", "payments"]),
                  ("Your AI team", ["copilot", "cod", "support", "returns", "ask", "automations"]),
                  ("Your desk", ["approvals", "setup", "account"]), ("About", ["how"]))
    for label, keys in groups:
        if label:
            st.markdown(f'<div class="navlabel">{label}</div>', unsafe_allow_html=True)
        for k in keys:
            st.page_link(pages[k], width="stretch")
    st.markdown(f'<div class="mode {"live" if live else "demo"}" style="margin-top:14px"><i></i>'
                f'{"AI: " + esc(health["model"]) if live else "AI in basic mode"}</div>', unsafe_allow_html=True)
    st.caption(f"[Code on GitHub]({GITHUB_URL})")
    st.page_link(pages["legal"], label="Privacy and terms", icon=":material/policy:")

flash = st.session_state.pop("_flash", None)
if flash:
    getattr(st, flash[0])(flash[1], icon=":material/check_circle:" if flash[0] == "success" else ":material/info:")
session_keeper()  # after any page switch, so the browser actually receives it
current.run()
