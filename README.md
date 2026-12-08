# 🛍️ SellerPilot: an AI operations team for small Indian sellers

**🌐 Live demo: [vamsi-supportpilot.streamlit.app](https://vamsi-supportpilot.streamlit.app)**: open *Overview*, then try *COD risk*, *Return insights* and *Store setup* (add your own store in 2 minutes).

Amazon, Flipkart, Myntra and Meesho run in-house AI for customer support, return fraud and delivery risk. **India's small sellers** (D2C brands, Instagram/WhatsApp shops, ONDC sellers) can't build that, yet they lose the most money to:

| Problem | How big | SellerPilot agent |
|---|---|---|
| 💸 **COD orders refused at the door (RTO)**: shipping paid both ways, zero revenue | COD orders come back several times more often than prepaid ones (35% vs 4% in the demo data, in line with published Indian benchmarks) | **📦 COD RTO-risk agent** scores every COD order *before* dispatch and drafts a WhatsApp confirmation |
| ↩️ **Returns with no visible pattern** | Fashion returns commonly run 20–40% | **📈 Returns analyst** finds the root cause per product ("47% of shoes: runs small") and writes the listing fix, with ₹ saved |
| 📞 **No support team** | Owner answers WhatsApp at midnight | **💬 Support agent** answers 24×7 in Telugu/Hindi/English from *the seller's own policy*, checks damage photos and fraud, escalates big refunds |
| 📊 **No analyst** | Decisions made in Excel, if at all | **🧠 Ask your data**: plain-English questions → safe, read-only SQL → answer |

**Setup takes 2 minutes:** paste your return policy and upload your orders CSV. The **🤖 onboarding agent** turns the policy into machine-checkable rules that you review, and your store gets its own isolated database.

> Runs on any laptop, no GPU. Works offline in demo mode (rule-based AI) or with a free Groq/Gemini key for the real model, voice and photo checks.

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
| Quality | 112 tests, 22-scenario agent eval (CI fails on safety regressions), GitHub Actions, Docker | `tests/`, `eval/` |

---

## 💼 Product features
- **Seller accounts:** sign up / log in (scrypt-hashed passwords); each seller sees only their own stores; anyone can explore the demo store.
- **Plans:** Free (1 store), Growth ₹999/mo (3 stores), Pro ₹2,499/mo (10 stores), with order and AI-reply limits enforced, and a 14-day free trial. Online payments (Razorpay) are the next step.
- **One-tap WhatsApp:** COD confirmations open WhatsApp with the message ready (click-to-chat, no Business API needed).
- **Ask SellerPilot (copilot):** speak (Whisper) or type requests like "tag all risky COD orders" or "recover abandoned carts". An LLM planner turns them into a validated intent (keyword router offline); read-only answers come straight from live data, and every write (Shopify tags, WhatsApp messages, automations, rules) is proposed as an action the seller confirms.
- **Automations:** auto-tag high-risk COD orders in Shopify, prepare WhatsApp COD confirmations, and recover abandoned carts (Shopify `abandonedCheckouts` with recovery links), run on every sync, idempotent, with an outbox and activity log.
- **Live Shopify orders:** connect a store with the Client ID and secret from Shopify's Dev Dashboard (client-credentials grant, secret encrypted at rest). New and updated orders sync every 30 seconds, incrementally (`updated_at` watermark), and are scored for COD risk as they arrive. The support agent answers customers about their real orders.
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
pytest -q && python eval/run_eval.py                    # 112 tests + 22 agent scenarios
```

**Your own data:** CSV columns `order_id, customer_name, phone, product, amount` (required) plus optional `category, payment_method, status, order_date, delivered_date, city, address, pincode, return_reason`. See `data/sample_store/orders.csv`.

## 🌐 Deploy
See **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**: Streamlit Community Cloud (one public link), Render for the API (`render.yaml`), or Docker Compose (Qdrant + API + UI).

## 📊 Evaluation (honest notes)
- `eval/run_eval.py`: 22 support-agent scenarios (intent, outcome, side effects, citations, language, safety, fraud). All pass in demo mode, but the rule-based fallback was written alongside them, so run `LLM_PROVIDER=groq python eval/run_eval.py --judge` for the meaningful number.
- The COD and fraud scores are transparent rule-based baselines. Once a seller has outcomes (confirmed/refused, approved/rejected), they become labels to train and compare a gradient-boosted model.
- Demo history is synthetic but calibrated to published Indian COD/RTO and returns benchmarks.

## 📁 Structure
```
supportpilot/          (package name kept from v1)
  stores.py  onboarding.py  rto.py  insights.py  analyst.py      ← SellerPilot agents & tenancy
  graph.py  support.py  agents.py  services.py  fraud.py  multimodal.py  knowledge.py
  llm.py  guardrails.py  heuristics.py  templates.py  schemas.py  observability.py  db.py
ui/ (app.py, backend.py)   api.py   cli.py   mcp_server.py   eval/   tests/
data/policies (demo store)   data/sample_store (onboarding sample)   docs/ (INTERVIEW_GUIDE, DEPLOYMENT)
```

## 🛣️ Next steps
Real WhatsApp Business API for confirmations · Shopify/WooCommerce/ONDC connectors instead of CSV · learn RTO and fraud weights from outcomes · PostgreSQL schema-per-tenant · per-store auth (JWT) · Langfuse tracing.
