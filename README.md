# 🛍️ SellerPilot: track every order from WhatsApp and your website, with an AI ops team

**🌐 Live app: [vamsi-supportpilot.streamlit.app](https://vamsi-supportpilot.streamlit.app)**

Small Indian sellers take orders on **WhatsApp, Instagram, phone calls and their own website**, then track them in notebooks and chats. SellerPilot puts every order in one place and adds an AI team on top:

| Problem | SellerPilot |
|---|---|
| Orders arrive as WhatsApp chats, not forms | **💬 Chat → order:** paste the chat (or speak it); an LLM extracts name, phone, address, items, quantity and payment into a validated draft. The seller checks and saves. Invented prices are thrown away; missing fields are flagged |
| "Who has paid? What do I pack today?" | **🧾 Order tracker:** to confirm → packed → shipped → delivered / returned, with paid / UPI pending / COD; one-tap WhatsApp confirmations, **UPI payment reminders** and **customer tracking links** (a no-login page showing only that order) |
| COD orders refused at the door: shipping paid both ways | **📦 COD risk agent** scores every COD order before dispatch (pincode history, buyer history, address quality) |
| Returns with no visible pattern | **📈 Returns analyst**: root cause per product and the listing fix, with ₹ saved (labelled estimate) |
| Nobody to answer customers | **💬 Support agent**: LangGraph, answers in Telugu/Hindi/English from the seller's own rules; big refunds wait for the owner |
| Website orders | **🔌 One-click Shopify** (OAuth, orders every 30 s) or a CSV upload |

> Runs on any laptop, no GPU. Works without an AI key (rule-based fallbacks everywhere) or with a free Groq key.

## 📄 For your resume
- Built **SellerPilot**, a deployed multi-tenant AI platform that tracks orders from WhatsApp, Instagram and websites for small Indian sellers; LLM chat-to-order extraction (Pydantic-validated, hallucinated prices rejected, rule-based fallback) turns pasted WhatsApp chats into orders.
- Designed LangGraph agents with human-in-the-loop approval for refunds, an explainable COD return-to-origin risk scorer, a returns root-cause analyst and a safe text-to-SQL analyst (read-only connection, SQLite authorizer, PII blocked).
- Shipped one-click Shopify OAuth (HMAC-verified callbacks, signed state, expiring tokens with refresh, Fernet encryption), server-side tenant isolation, login lockout, and permanent storage (SQLite per tenant snapshotted to Neon Postgres).
- 156 automated tests (fake Shopify and WooCommerce, extraction cases, tenant isolation, approvals) and a 22-scenario agent eval in CI; Streamlit UI verified at desktop and phone widths.

## 🎬 2-minute demo script
1. **Add order:** press *Try an example* → *Read the message*: the WhatsApp chat becomes Meera's order (name, phone, address, 2 × kurta, UPI). Note the price came from an earlier order, not a guess. Save.
2. **Payments:** Meera owes ₹2,598 → *Send UPI reminder* opens WhatsApp with a UPI link.
3. **Orders:** pick an order → *Mark packed* → *Mark shipped* (courier, tracking no.) → *Send tracking link*; open the link on a phone: the customer's tracking page.
4. **Today:** orders by stage, money owed, risky COD orders, what to do first.
5. **COD risk / Ask SellerPilot / Approvals:** the AI agents and the owner-approval flow.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    S[Seller: policy text + orders CSV] --> O[🤖 Onboarding agent<br/>policy → StoreRules<br/>Pydantic-validated]
    O -->|seller reviews & approves| T[(🔒 Store tenant<br/>own SQLite DB · own Qdrant collection<br/>own checkpoints · own rules)]
    T --> SUP[💬 Support agent<br/>LangGraph · hybrid RAG · Whisper voice · vision photo check]
    T --> RTO[📦 COD RTO-risk agent<br/>pincode + buyer history + address quality]
    T --> RET[📈 Returns analyst<br/>LLM/keyword theme clustering → fixes + ₹]
    T --> ANA[🧠 Data analyst<br/>text-to-SQL · validator · SQLite authorizer]
    SUP --> FR[🕵️ Fraud-risk agent<br/>explainable score]
    FR -->|high risk| OWN[🧑‍💼 Owner<br/>approvals · confirmations · fixes]
    SUP -->|above store's limit| OWN
    RTO --> OWN
    RET --> OWN
```

### Support agent (inside every store)
A 14-node **LangGraph** workflow: input guardrails → LLM triage (validated JSON: intent, order id, sentiment, language) → deterministic paths for tracking, refunds and cancellations that apply **the store's approved rules in code** → a tool-using RAG agent (Qdrant + BM25, RRF) for policy questions → reply composed only from facts → an **output check that blocks any ₹ amount or ID not in the facts**. Refunds above the store's limit, or flagged by the fraud agent, pause in a separate **human-approval workflow** (LangGraph `interrupt()` + SQLite checkpoints) while the customer keeps chatting.

### What's inside
| Capability | Detail | Code |
|---|---|---|
| Multi-tenant, database-per-store | A store's agents physically cannot query another store's data | `stores.py` |
| Policy-as-code onboarding | LLM (or rule-of-thumb parser offline) → `StoreRules` → seller edits → enforced in code | `onboarding.py`, `services.py` |
| Bring-your-own data | CSV import with validation; any order-number format (`KK-101`, `#1043`, "kk 101") | `db.py`, `graph.py` |
| COD RTO-risk agent | Transparent points: pincode refusal rate, buyer refusals vs. received COD orders, address quality, value, bulk COD; action + expected ₹ loss + EN/HI WhatsApp draft | `rto.py` |
| Returns analyst | Batched LLM classification of reasons (Hinglish/typos) with keyword fallback; per-product root cause, fix, ₹ saving; low-sample guard | `insights.py` |
| Safe text-to-SQL | PII-free schema prompt → validator (SELECT-only, one statement, no PRAGMA/ATTACH, no PII columns, LIMIT) → read-only connection + SQLite authorizer that denies writes and blanks PII → one self-repair retry | `analyst.py` |
| Voice in Indian languages | Whisper speech-to-text, Telugu/Tamil/Hindi script detection, replies in the same language, text-to-speech | `multimodal.py`, `heuristics.py` |
| AI photo verification | Vision model → validated `PhotoVerdict`; evidence for rules and fraud score, never the judge | `multimodal.py` |
| Fraud-risk agent | Refund history, refund rate, photo evidence, value; high risk → owner; customer hears "routine check" | `fraud.py` |
| Reliability | Structured outputs with repair, rule-based fallbacks when the LLM fails, idempotent refunds/tickets, rate limiting | `llm.py`, `heuristics.py`, `services.py` |
| Interfaces | Streamlit seller console, FastAPI (SSE streaming, per-store endpoints), MCP server (8 tools), CLI | `ui/`, `api.py`, `mcp_server.py`, `cli.py` |
| Quality | 156 tests, 22-scenario agent eval (CI fails on safety regressions), GitHub Actions, Docker | `tests/`, `eval/` |

---

## 💼 Product features
- **Seller accounts:** sign up / log in (scrypt-hashed passwords); each seller sees only their own stores; anyone can explore the demo store.
- **Plans:** Free (1 store), Growth ₹999/mo (3 stores), Pro ₹2,499/mo (10 stores), with order and AI-reply limits enforced, and a 14-day free trial. Online payments (Razorpay) are the next step.
- **One-tap WhatsApp:** COD confirmations open WhatsApp with the message ready (click-to-chat, no Business API needed).
- **Ask SellerPilot (copilot):** speak (Whisper) or type requests like "tag all risky COD orders" or "recover abandoned carts". An LLM planner turns them into a validated intent (keyword router offline); read-only answers come straight from live data, and every write (Shopify tags, WhatsApp messages, automations, rules) is proposed as an action the seller confirms.
- **Automations:** auto-tag high-risk COD orders in Shopify, prepare WhatsApp COD confirmations, and recover abandoned carts (Shopify `abandonedCheckouts` with recovery links), run on every sync, idempotent, with an outbox and activity log.
- **One-click Shopify:** OAuth authorization-code grant with HMAC-verified callback, a signed 15-minute state ticket, and expiring offline tokens that refresh themselves (required for Shopify apps created after Dec 1, 2026). Tokens are encrypted at rest. New and updated orders sync every 30 seconds, incrementally (`updated_at` watermark), with no duplicate imports on reconnect. An advanced option still accepts your own app's Client ID and secret.
- **WooCommerce websites:** connect with the site address and a read-only REST key (SellerPilot links straight to the *Add key* page in the seller's WordPress admin). Orders sync every 30 seconds (`modified_after` watermark); hosts that strip the Authorization header fall back to query-string auth; keys are checked before saving and stored encrypted.
- **Order link and Order now button:** the seller saves items and prices once and gets a public link (and an HTML button for any website). Customers pick an item and send their details; the order lands in *To confirm*. Prices always come from the seller's list, the link carries an unguessable code the seller can turn off, and it's never active on the shared demo store.
- **Many chats at once:** paste several customers' WhatsApp chats or upload *Export chat* files (.txt/.zip). SellerPilot splits them by customer, reads up to 30 in one go and shows one editable table to tick and save.
- **Re-syncs keep the seller's work:** live imports update orders in place (SQLite upsert), so tracking links, notes and a stage the seller moved forward survive; cancelled or returned in the store always wins.
- **Store status everywhere:** every store is *Live*, *Connected, no orders yet*, *Connecting*, *Sync problem*, *Not synced recently*, *Imported from CSV*, *Not connected* or *Sample data*. When Shopify blocks access, the seller sees Shopify's own reason (for example protected customer data, a missing scope or a removed app) and the recovery step. Existing orders are never lost.
- **Home screen:** answers three questions up front: is my store connected, what needs me (risky COD orders, refunds to approve, tickets, sync problems), and what do I do now. Each item opens the right screen.
- **COD review queue:** order, value, risk score with plain reasons, a note when missing pincode, address or buyer history limits the score, and the next step. Tagging in Shopify is shown as done only after Shopify confirms the write. WhatsApp drafts are saved once, labelled "not sent", and can be copied when there's no phone number. SellerPilot never sends messages itself.
- **Approvals:** refunds above the store's limit, or flagged by the fraud agent, wait for the owner (enforced in code, decided once). Approving records the decision and tells the customer. Money is issued in Shopify or the payment gateway, and the screen says so.
- **Tenant guard:** every store-level backend call is checked against the signed-in seller (`ScopedBackend`), not just the store picker.
- **3D views where they help:** a 3D COD conveyor (parcels sorted by risk) on the home screen and landing page, and a 3D India map of refusal rates by city on the COD page. Both fall back to text without WebGL and respect reduced-motion settings.
- **Permanent storage:** set `DATABASE_URL` to a free Postgres (Neon/Supabase). Each store's SQLite files are snapshotted to Postgres after every change and restored on start-up (Litestream-style), so free hosting restarts lose nothing.

## 🚀 Run it (Windows / Mac / Linux, no GPU)

```bash
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # Mac/Linux: cp .env.example .env
streamlit run ui/app.py           # → http://localhost:8501
```

Try: **Overview** → **COD risk** (draft a WhatsApp confirmation) → **Return insights** (draft a listing fix) → **Ask your data** → **Customer support** (chat as Priya or Karan) → **Approvals & tickets** → **Store setup** (create "Kalamkari Kraft" from the bundled sample policy and CSV, then explore it).

**Real AI (free):** set `LLM_PROVIDER=groq` and `LLM_API_KEY=...` in `.env` (or Streamlit secrets). Without a key, everything works in demo mode except voice and photo checks.

```bash
python cli.py cod-risk                                  # riskiest COD orders + reasons
python cli.py insights                                  # return root causes + fixes
python cli.py ask "What is my COD refusal rate by city?"
python cli.py chat --customer C001                      # support agent in the terminal
uvicorn api:app                                         # REST API → http://localhost:8000/docs
python mcp_server.py                                    # MCP tools for Claude Desktop / Cursor
pytest -q && python eval/run_eval.py                    # 156 tests + 22 agent scenarios
```

**Your own data:** CSV columns `order_id, customer_name, phone, product, amount` (required) plus optional `category, payment_method, status, order_date, delivered_date, city, address, pincode, return_reason`. See `data/sample_store/orders.csv`.

## 🌐 Deploy
See **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**: Streamlit Community Cloud (one public link), Render for the API (`render.yaml`), or Docker Compose (Qdrant + API + UI).

## 📊 Evaluation (honest notes)
- `eval/run_eval.py`: 22 support-agent scenarios (intent, outcome, side effects, citations, language, safety, fraud). All pass in demo mode, but the rule-based fallback was written alongside them, so run `LLM_PROVIDER=groq python eval/run_eval.py --judge` for the meaningful number.
- The COD and fraud scores are transparent rule-based baselines. Once a seller has outcomes (confirmed/refused, approved/rejected), they become labels to train and compare a gradient-boosted model.
- Demo history is synthetic but calibrated to published Indian COD/RTO and returns benchmarks.

## ✅ What's verified, and what still needs live access
Verified with fixtures (fake Shopify via `httpx.MockTransport`, in-memory stores) and a local browser run at desktop (1440 px) and phone (390 px) widths:
- sign-up → connect → callback → first import → sync; forged or stale callbacks rejected; tokens refresh; reconnecting reuses the store
- store states: populated sample store, empty store, Shopify blocked (protected customer data), disconnected, and AI unavailable (basic mode)
- COD: tag written only after Shopify confirms, failures logged and shown; drafts prepared once; Ask SellerPilot asks for confirmation (store, change, orders) and never reports success when nothing happened
- refunds over the limit wait for the owner and can't be decided twice; another seller's store can't be read or changed

Still needs live accounts:
- **Shopify:** the app owner must finish Shopify's identity check and choose Public distribution before Shopify releases order data. Other sellers' stores also need Shopify's protected-customer-data approval.
- **Meta (WhatsApp Business API):** needed to send messages automatically. Today messages open in WhatsApp for the seller to send.
- **Razorpay:** paid upgrades are disabled until payments are set up. Trials work.

## 📁 Structure
```
supportpilot/          (package name kept from v1)
  stores.py  onboarding.py  rto.py  insights.py  analyst.py      ← SellerPilot agents & tenancy
  graph.py  support.py  agents.py  services.py  fraud.py  multimodal.py  knowledge.py
  llm.py  guardrails.py  heuristics.py  templates.py  schemas.py  observability.py  db.py
ui/ (app.py, backend.py, scene3d.py)   api.py   cli.py   mcp_server.py   eval/   tests/
data/policies (demo store)   data/sample_store (onboarding sample)   docs/ (INTERVIEW_GUIDE, DEPLOYMENT)
```

## 🛣️ Next steps
Real WhatsApp Business API for confirmations · Shopify app approval for public installs · WooCommerce/ONDC connectors · Razorpay billing · learn RTO and fraud weights from outcomes · PostgreSQL schema-per-tenant · per-store auth (JWT) · Langfuse tracing.
