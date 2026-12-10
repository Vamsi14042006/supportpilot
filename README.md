# 🛍️ SellerPilot

**An order tracker with an AI operations team, for small Indian sellers who sell on WhatsApp, Instagram, phone calls and their own website.**

🌐 **Live app:** [vamsi-supportpilot.streamlit.app](https://vamsi-supportpilot.streamlit.app) · 🎯 **Interview guide:** [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) · 🚀 **Deploy:** [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)

---

## Contents
1. [The problem](#1-the-problem)
2. [What SellerPilot does](#2-what-sellerpilot-does)
3. [Quick start](#3-quick-start)
4. [How it works](#4-how-it-works)
5. [Features](#5-features)
6. [Tech stack](#6-tech-stack)
7. [Project structure](#7-project-structure)
8. [Tests and evaluation](#8-tests-and-evaluation)
9. [Status: what works, what needs live accounts](#9-status-what-works-what-needs-live-accounts)
10. [Roadmap](#10-roadmap)

---

## 1. The problem
Small sellers take orders as WhatsApp chats, Instagram DMs and phone calls, then track them in notebooks. They lose money in three places:
- **Lost or mixed-up orders:** who ordered what, who has paid, what to pack today.
- **Cash-on-delivery (COD) refusals:** the parcel is refused at the door and the seller pays shipping both ways.
- **Returns with no visible pattern**, and nobody to answer customers.

## 2. What SellerPilot does

| Problem | SellerPilot |
|---|---|
| Orders arrive as chats, not forms | **💬 Chat → order:** paste a WhatsApp chat (or speak it); an LLM fills name, phone, address, items, quantity and payment into a checked draft. Invented prices are thrown away and missing fields are flagged |
| "Who has paid? What do I pack?" | **🧾 Order tracker:** To confirm → To pack → Packed → Shipped → Delivered / Returned, with Paid / UPI pending / COD, UPI reminders and a no-login customer tracking link |
| COD parcels refused at the door | **📦 COD risk agent:** scores every COD order before dispatch (pincode history, buyer history, address quality) with plain reasons |
| Returns with no pattern | **📈 Returns analyst:** root cause per product, the listing fix, and ₹ saved (labelled estimate) |
| Nobody to answer customers | **🤖 Support agent:** answers in Telugu, Hindi or English from the seller's own rules; big refunds wait for the owner |
| Orders from a website | **🔌 Shopify** (one-click connect) and **WooCommerce**, synced every 30 seconds, or a CSV upload |

> Runs on any laptop, no GPU. Works without an AI key (rule-based fallbacks everywhere) or with a free Groq key.

## 3. Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # Mac/Linux: cp .env.example .env
streamlit run ui/app.py           # → http://localhost:8501
```

**Real AI (free):** in `.env` (or Streamlit secrets) set `LLM_PROVIDER=groq` and `LLM_API_KEY=...`. The default Groq model is `openai/gpt-oss-120b`; if a provider retires a model, SellerPilot switches to the next working one by itself.

**Other ways in:**
```bash
uvicorn api:app                                   # REST API → http://localhost:8000/docs
python mcp_server.py                              # MCP tools for Claude Desktop / Cursor
python cli.py cod-risk                            # riskiest COD orders + reasons
python cli.py ask "What is my COD refusal rate by city?"
```

**Your own data:** CSV columns `order_id, customer_name, phone, product, amount` (required), plus optional `category, payment_method, status, order_date, delivered_date, city, address, pincode, return_reason`. Example: `data/sample_store/orders.csv`.

**2-minute demo:**
1. **Add order** → *Try an example* → *Read the message*: a WhatsApp chat becomes an order. Save.
2. **Payments** → *Send UPI reminder* opens WhatsApp with a UPI link.
3. **Orders** → *Mark packed* → *Mark shipped* → *Send tracking link*; open it on a phone.
4. **Today**: orders by stage, money owed, risky COD orders, what to do first.
5. **COD risk / Ask SellerPilot / Approvals**: the AI agents and owner approvals.

## 4. How it works

```mermaid
flowchart LR
    IN[Orders in<br/>WhatsApp chat · order link · Shopify · WooCommerce · CSV] --> T[(🔒 Seller's store<br/>own SQLite DB · own rules)]
    T --> TR[🧾 Tracker<br/>stages · payments · tracking links]
    T --> RTO[📦 COD risk agent]
    T --> RET[📈 Returns analyst]
    T --> ANA[🧠 Ask your data<br/>safe text-to-SQL]
    T --> SUP[💬 Support agent<br/>LangGraph · RAG · voice · photo check]
    SUP --> FR[🕵️ Fraud-risk agent]
    FR -->|high risk| OWN[🧑‍💼 Owner approves]
    SUP -->|above refund limit| OWN
    RTO --> OWN
    T -.snapshot after every change.-> PG[(Neon Postgres)]
```

- **One database per store.** A store's agents physically cannot read another store's data; every backend call is also checked against the signed-in seller (`ScopedBackend`).
- **Policy as code.** An LLM turns the seller's refund policy into validated `StoreRules` once; the seller approves them, and refunds are then decided in code, not by the LLM.
- **Support agent.** A 14-node LangGraph workflow: input guardrails → triage → deterministic paths for tracking, refunds and cancellations → a RAG agent (Qdrant + BM25) for policy questions → a reply built only from facts → an output check that blocks any ₹ amount or ID not in those facts. Big refunds pause for the owner (`interrupt()` + SQLite checkpoints).

## 5. Features

**Getting orders in**
- **Chat → order**, one chat or up to 30 at once (paste, or upload WhatsApp *Export chat* `.txt`/`.zip`), shown as one editable table.
- **Order link and "Order now" button:** a public link (and HTML button) with the seller's own items and prices; orders land in *To confirm*. The link can be turned off.
- **Shopify:** one-click OAuth (HMAC-verified callback, signed state, expiring tokens that refresh themselves, encrypted at rest). New and updated orders sync every 30 s, with no duplicates on reconnect.
- **WooCommerce:** site address + read-only REST key; synced every 30 s.
- **CSV import** with validation; any order-number format (`KK-101`, `#1043`, "kk 101").

**Running the business**
- **Tracker** with stages, payments, UPI reminders and customer tracking links.
- **Today screen:** is my store connected, what needs me, what do I do now.
- **Store status everywhere:** *Live*, *Sync problem*, *Not synced recently* and more, with Shopify's own reason and the fix.
- **Re-syncs keep the seller's work:** notes, tracking links and stages survive; a cancel or return in the store wins.

**AI team**
- **COD review queue:** risk score with plain reasons and the next step; WhatsApp confirmation drafts (labelled "not sent"; SellerPilot never sends messages itself).
- **Ask SellerPilot:** speak or type ("tag all risky COD orders"); every change is shown for the seller to confirm first.
- **Automations:** tag risky COD orders in Shopify, prepare COD confirmations, recover abandoned carts; each run is logged.
- **Returns analyst, support agent, fraud-risk agent, safe text-to-SQL** (read-only connection, SQLite authorizer, PII blocked).

**Accounts and data**
- Seller sign-up and login (scrypt passwords, login lockout, stay signed in).
- Plans: Free (1 store), Growth ₹999/mo (3 stores), Pro ₹2,499/mo (10 stores), with limits and a 14-day trial. Online payment isn't wired up yet.
- **Permanent storage:** each store's SQLite files are snapshotted to Postgres (Neon) after every change and restored on start-up, so free-host restarts lose nothing.

## 6. Tech stack

| Layer | Used |
|---|---|
| UI | Streamlit 1.68 (seller console), Three.js 3D views |
| Agents | LangGraph, Pydantic-validated LLM outputs, rule-based fallbacks |
| LLM | Groq (`openai/gpt-oss-120b` by default), or OpenAI / Gemini / Ollama; Whisper for voice |
| Search | Qdrant (embedded locally or a server) + BM25, reciprocal-rank fusion |
| Data | SQLite per store, Neon Postgres snapshots, Fernet encryption for saved keys |
| APIs | FastAPI (SSE streaming), MCP server (8 tools), CLI |
| Integrations | Shopify Admin GraphQL API, WooCommerce REST API |
| Hosting | Streamlit Community Cloud; Render or Docker Compose for the API |

## 7. Project structure
```
ui/
  app.py            all screens (Streamlit)
  backend.py        one interface over the engine; ScopedBackend = tenant guard
  scene3d.py        3D views
supportpilot/       (package name kept from v1)
  tracker.py        orders, stages, payments, chat → order, order link
  stores.py         stores, Shopify/WooCommerce connections, sync, status, encryption
  shopify.py  woocommerce.py              website connectors
  accounts.py       accounts, plans, sessions
  rto.py  insights.py  analyst.py  fraud.py  copilot.py  automations.py   AI agents
  graph.py  support.py  agents.py  services.py  knowledge.py  guardrails.py   support agent
  llm.py  config.py  multimodal.py        LLM providers, voice, photos
  db.py  persistence.py                   SQLite schema, Postgres snapshots
api.py  cli.py  mcp_server.py   other interfaces
tests/  eval/                   tests and agent evaluation
data/                           demo store and onboarding sample
landing/                        marketing website (React + Vite)
docs/                           INTERVIEW_GUIDE.md, DEPLOYMENT.md
```

## 8. Tests and evaluation
```bash
pytest -q                     # 164 tests (fake Shopify and WooCommerce, tenant isolation, approvals, ...)
python eval/run_eval.py       # 22 support-agent scenarios
```
- Tests run in GitHub Actions on every push (`.github/workflows/ci.yml`).
- The 22 eval scenarios all pass in demo mode, but the rule-based fallback was written alongside them; run `LLM_PROVIDER=groq python eval/run_eval.py --judge` for the meaningful number.
- COD and fraud scores are transparent rule-based baselines. Once a seller has real outcomes (confirmed/refused), they become labels for a trained model.
- Demo history is synthetic, calibrated to published Indian COD/RTO and returns benchmarks.

## 9. Status: what works, what needs live accounts
**Working on the live app (checked 10 Dec 2026):** Shopify sync (dev store, live every 30 s), AI chat-to-order, all pages, staying signed in.

**Needs live accounts:**
- **Shopify for other sellers:** the app owner's identity check and Public distribution (with Shopify's data-protection review). The owner's own development store already works.
- **WhatsApp Business API:** to send messages automatically. Today messages open in WhatsApp for the seller to send.
- **Razorpay:** paid upgrades are off until payments are set up. Trials work.

## 10. Roadmap
- **Next:** WhatsApp Business API, to send COD confirmations and read the buyer's YES/NO.
- Shopify public distribution · Razorpay billing
- Learn COD-risk and fraud weights from real outcomes
- PostgreSQL schema-per-tenant · per-store auth (JWT) · Langfuse tracing · ONDC connector
