# 🎯 Interview Guide: SellerPilot

Know this well enough to draw the architecture from memory and open any file when asked "show me where that happens."

---

## 1. The problem (say this first, in 20 seconds)

> "Big Indian marketplaces run AI for support, return fraud and delivery risk in-house. Small sellers, like D2C brands, Instagram shops and ONDC sellers, can't, and they lose the most money in three places. Cash-on-delivery orders get refused at the door, so they pay shipping both ways for nothing. Returns pile up with no visible pattern. And there's no one to answer customers. SellerPilot is an AI operations team a small seller can switch on in two minutes."

## 2. The solution (30-second pitch)

> "A seller types their Shopify store address and clicks Connect. OAuth brings them back with a signed, HMAC-verified callback; SellerPilot creates the store, reads the refund policy, imports orders and keeps syncing every 30 seconds (a CSV upload is the fallback). An onboarding agent turns the policy into validated rules (policy-as-code) that the seller approves, and the store gets an isolated tenant with its own database. Then five agents work on that store's data. First, a **support agent**: a LangGraph workflow with hybrid RAG, voice in Telugu and Hindi, AI photo checks, and the seller's own refund rules enforced in code, plus human approval for big refunds. Second, a **fraud-risk agent**. Third, a **COD RTO-risk agent** that scores cash-on-delivery orders before dispatch from pincode and buyer history and drafts WhatsApp confirmations. Fourth, a **returns analyst** that finds root causes per product and writes the listing fix with rupees saved. Fifth, a **safe text-to-SQL analyst**. It's deployed on Streamlit Cloud, with a FastAPI backend, an MCP server, 164 tests and a 22-scenario agent eval in CI. The home screen answers three questions: is my store connected, what needs me, and what do I do now."

## 3. Resume bullets

- Built **SellerPilot**, a multi-tenant agentic AI platform giving small Indian sellers an AI operations team: customer support, COD return-to-origin (RTO) risk, return root-cause analysis, fraud screening and natural-language analytics (LangGraph, Groq LLMs, Qdrant, FastAPI, Streamlit).
- Designed **policy-as-code onboarding**: an LLM extracts Pydantic-validated refund rules from each seller's policy for owner review; rules are enforced deterministically, with database-per-tenant isolation.
- Built an explainable **COD RTO-risk agent** (pincode refusal history, buyer history, address quality) and a **returns analyst** (LLM theme clustering → product fixes with ₹ impact), on demo data calibrated to Indian COD/RTO benchmarks.
- Shipped a **safe text-to-SQL analyst** with layered defences (schema without PII, SQL validator, read-only connection, SQLite authorizer); 164 automated tests, scenario evals in CI, live deployment.
- Built **one-click Shopify onboarding** (OAuth authorization-code grant, HMAC callback verification, signed state, expiring tokens with automatic refresh) and an honest action model: Shopify writes, WhatsApp drafts and refund approvals are shown as done only when they actually happened.

---

## 4. Design decisions to defend

| Decision | Why | Trade-off |
|---|---|---|
| Database-per-tenant (one SQLite file per store) | Strongest isolation: a bug or prompt injection in one store's agent can't reach another store's rows | Many files; in production use Postgres schema-per-tenant or row-level security |
| Policy-as-code, not "LLM reads the policy at refund time" | Money decisions must be deterministic, auditable and testable; the LLM only proposes rules once, and the human approves | Unusual policies may need fields the schema lacks |
| Seller reviews extracted rules | Extraction can be wrong; a human in the loop at config time is cheap | One extra step during onboarding |
| Transparent points for RTO and fraud | No labelled data on day one; sellers need to trust *why*; easy to tune | Less accurate than a trained model. Outcomes become labels for one later |
| Fraud flag → human review, never auto-reject | False positives hurt honest customers; the customer only hears "routine check" | Owner workload on flagged cases |
| Text-to-SQL with 4 layers | A validator alone can be bypassed; the SQLite authorizer enforces read-only and blanks PII at the engine level | Some legitimate queries are rejected (e.g. ones that mention `address`) |
| Returns analyst low-sample guard | One return out of one sale isn't a "100% return rate" | Small products surface later |
| Graph for support, plain functions for analysts | Support needs branching, pauses and checkpoints; analytics are single-pass pipelines | Two styles in one codebase |
| One-click OAuth instead of pasted keys | Sellers can't create apps or copy secrets; the platform owns one app and each seller only approves it | Needs Shopify identity check, distribution and protected-data approval before outside stores can connect |
| Show an action as done only after it happened | Sellers act on what the screen says; a "tagged" toast that hides a failure costs real money | More states to design (draft, written, failed, sent) |
| Refund "approve" records a decision; money moves in Shopify | SellerPilot holds no payment credentials, and moving money needs its own audit and permissions | The owner does one more step; the screen says so plainly |
| Server-side tenant guard (`ScopedBackend`) as well as the store picker | The UI isn't a security boundary; every store-level call checks ownership | One more lookup per call |
| 3D only where it helps decide | The conveyor shows today's COD mix at a glance; the 3D map shows where refusals cluster. Tables and bars carry exact numbers | WebGL cost; text fallback and reduced-motion handled |
| Offline demo mode everywhere | Free, deterministic tests and CI; the app never breaks without a key | Demo-mode quality isn't LLM quality, so evaluate with a real model |

---

## 5. Likely questions with strong answers

**Product and problem**
1. **Isn't this just what Amazon or Myntra already do?** Yes, for themselves, in-house. The point is packaging those capabilities for the long tail of sellers who can't build them, with tenant isolation and two-minute onboarding.
2. **How would you validate the impact?** Use A/B tests per seller: the RTO rate on confirmed versus unconfirmed high-risk COD orders; the return rate per product before and after the listing fix; the percentage of support messages resolved without the owner; and ₹ saved per month.
3. **Why COD/RTO specifically?** It's a uniquely Indian cost: COD is popular, refused COD orders cost shipping both ways, and pincode and address quality are strong, explainable signals.

**Agents and LLMs**
4. **Walk me through onboarding.** Policy text → `llm.structured(StoreRules, …)` (JSON mode + Pydantic validation + one self-repair retry) → if that fails, a regex rule-of-thumb parser → the seller edits the rules in a form → saved to the registry → `SupportServices` enforces them in code. Changing rules later applies live.
5. **How does the support agent use the seller's rules?** `refund_check` calls `check_refund_eligibility` with the store's `StoreRules` (windows, non-returnable categories, damage window, auto-approve limit). The LLM never decides refunds; it only explains them.
6. **Text-to-SQL safety?** (1) The prompt schema omits phone, email and address. (2) The validator allows SELECT/WITH only, one statement, no PRAGMA/ATTACH/DDL, no PII columns, and enforces a LIMIT. (3) It runs on a `mode=ro` connection. (4) A SQLite `set_authorizer` denies non-read actions and returns NULL for PII columns, so even `SELECT *` can't leak. Tests cover injection attempts and a malicious LLM.
7. **How does the returns analyst handle messy text?** One batched structured LLM call labels unique reasons (Hinglish, typos), with keyword rules as a fallback. Then it aggregates per product: return rate, top theme share, ₹ refunded, RTO loss → fix + estimated saving = (refunds + reverse shipping) × theme share × the fix's expected prevention rate.
8. **How is the COD risk computed?** Points: pincode refusal rate (from the store's own history, minimum 5 orders), past refusals versus received COD orders, first-time buyer, address without a house number or landmark-only, high value, several COD orders at once. Levels: ≥60 high, ≥35 medium. Expected loss = estimated p(RTO) × ~₹145 of wasted two-way shipping.

**Workflows and honesty**
12. **What happens when Shopify blocks access?** `explain()` classifies Shopify's error (protected customer data, scope, auth, not found). The store status turns to *Sync problem* with Shopify's own words, and the home screen offers *Try again* and *Reconnect*. Existing orders are kept, and upserts mean nothing is imported twice.
13. **How do you stop double actions?** Outbox rows are unique per (kind, order); Shopify tag results are recorded only after Shopify confirms; refunds are idempotent per order and can be decided only once (the LangGraph approval thread must be waiting); Ask SellerPilot shows a confirm step (store, change, orders) and won't re-run a finished action.
14. **Is approval enforced on the server?** Yes. The refund path compares the amount with the store's limit in code, and above-limit or high-fraud refunds are created as `pending_approval`; only `resume_refund` on a waiting thread can change them.

**Engineering**
9. **How do you test non-deterministic agents?** MockLLM and scripted LLMs for exact edge cases (hallucinated amounts, invalid JSON, malicious SQL, AI outages), unit tests for every scoring rule, an end-to-end UI smoke test, and scenario evals with a real model.
10. **How would you scale it?** Postgres with row-level security or schema-per-tenant, a Qdrant cluster with a collection per tenant, a worker queue for imports and nightly analytics, a Redis rate limiter, per-store JWT auth, and webhooks from Shopify/ONDC instead of CSV.
11. **What would you build next?** A WhatsApp Business API integration to actually send and receive confirmations; learning RTO and fraud weights from outcomes (logistic regression or GBM, compared against the rule baseline); and a feedback loop where owner approvals and rejections calibrate the thresholds.

(The support-agent questions from v1 still apply: LangGraph `interrupt()` re-runs the node so side effects live elsewhere; authorization in code against IDOR; the output grounding check for ₹ amounts; semantic cache only for customer-independent answers; hybrid search with RRF.)

---

## 6. Five-minute demo script
1. **Overview**: the three status cards (store connection, what needs you, do now), then *Open* on the top item.
2. **COD risk**: Ravi's ₹4,499 order scores 90/100. Read the reasons, prepare the WhatsApp message (saved as "draft ready, not sent", copyable), and show the 3D refusal map.
3. **Return insights**: Running Shoes, 47% returned, all size. Draft the listing fit note.
4. **Ask your data**: "COD refusal rate by city?" Open the SQL, then mention that "give me phone numbers" is blocked.
5. **Customer support**: as Karan (serial returner), his ₹999 refund goes to the owner while he's told "routine check". Approve it in **Approvals**.
6. **Ask SellerPilot**: "Which COD orders are risky?" → the confirm card lists the store, the change and the orders.
7. **Store setup**: show the one-click Shopify connect box, then create Kalamkari Kraft from the CSV sample in 30 seconds. Its rules (15 days, ₹2,500 limit, beauty non-returnable) apply immediately, and its data is isolated.

## 7. Make it yours
- Run with a free Groq key and record real eval numbers.
- Onboard a real small business's policy (a friend's shop) and report what the agents found.
- Implement one next step yourself; WhatsApp confirmations are the most impressive.
- Record a 2-minute demo video for when the free server is asleep.
