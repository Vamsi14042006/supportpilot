# 🎯 Interview Guide: SupportPilot

Learn this project well enough to draw the architecture from memory and open any file when asked "show me where that happens."

---

## 1. 30-second pitch

> "I built SupportPilot, an agentic AI customer-support system for Indian e-commerce. Three things make it different: customers can **speak in Telugu, Hindi or Tamil** and get answers in their language, **damage claims are verified from photos** by a vision model, and an **explainable fraud-risk agent** sends suspicious refunds to a manager. It's a LangGraph workflow: an LLM triages each message into intent, order ID, sentiment and language as validated JSON. Order, refund and cancellation requests follow deterministic paths where refund eligibility is plain Python rules, because money decisions shouldn't be made by an LLM. Refunds above ₹1,000 go through a human-in-the-loop approval workflow using LangGraph interrupts and SQLite checkpoints, so the customer can keep chatting while a manager reviews. Policy questions go to a tool-using RAG agent over a Qdrant vector database with hybrid search and a semantic cache. Every reply passes an output check that blocks any rupee amount or ID that isn't in the facts. It has guardrails, authorization in code, an MCP server, a streaming FastAPI backend, a dashboard with KPIs like automation rate and cost, 63 tests and a 22-scenario evaluation that fails CI on any safety regression."

## 2. Resume bullets

- Built an agentic customer-support platform using **LangGraph** (14-node state machine) that resolves order tracking, refunds, cancellations and policy questions end to end, with **human-in-the-loop approval** (interrupts + durable SQLite checkpoints) for refunds above a configurable limit.
- Implemented **hybrid RAG** over policy documents with **Qdrant** + BM25 (Reciprocal Rank Fusion), metadata filtering and a **semantic cache** that serves repeated questions without an LLM call.
- Designed LLM safety controls: validated **structured outputs** with self-repair, an **output grounding check** for monetary amounts and IDs, prompt-injection defence, PII redaction, and customer-scoped authorization preventing cross-account data access.
- Exposed support tools through an **MCP server**; shipped a streaming **FastAPI** (SSE) backend with auth and rate limiting, a Streamlit agent dashboard, 63 automated tests, scenario-based agent evals and CI.

---

## 3. Design decisions to defend

| Decision | Reason | Trade-off |
|---|---|---|
| Hybrid workflow + agent (not one big autonomous agent) | Refunds need predictability and auditability; open questions need flexibility | Less "magical"; new intents need new graph paths |
| Refund rules in Python, not in the prompt | Deterministic, testable, matches written policy, can't be talked out of it | Policy changes need code changes. A rules table in the DB is the next step |
| Separate ApprovalGraph (one thread per refund) | The chat must not block for hours; approvals are long-running and durable | Two workflows to coordinate; the decision is posted back via `update_state` |
| No side effects in the interrupted node | LangGraph **re-runs the interrupted node from the top** on resume | Requires splitting into `request_approval` → `wait_for_human` → `apply_decision` |
| Idempotent refund/ticket creation | Retries, double clicks and re-runs must never double-refund | An extra DB read per write |
| Authorization in the service layer | The LLM can be manipulated; code can't. `customer_id` is bound in code, never chosen by the LLM | Every tool needs the customer context |
| Output grounding check + template fallback | A wrong ₹ amount is the costliest failure; templates are always correct | Template replies are less natural, but they're only used when the check fails |
| Semantic cache only for policy questions | Never serve one customer's order data to another | Lower hit rate |
| Mock LLM + rule fallback | Free, deterministic tests and CI; graceful degradation in production | Mock scores don't measure LLM quality, so evaluate with a real model too |
| Embedded Qdrant locally, Qdrant server in Docker | Zero setup for dev, scalable in prod; same code | Embedded mode allows one process, so the CLI/MCP server use an in-memory index |

---

## 4. Likely questions with strong answers

**Agents and LangGraph**

1. **Why LangGraph instead of a simple agent loop?** Explicit state, conditional edges, built-in checkpointing (state persists per `thread_id`), `interrupt()` for human-in-the-loop, and streaming of node updates. The graph *is* the documentation of the agent's behaviour.
2. **How does human-in-the-loop work here?** `request_approval` writes a pending refund. The service starts an `ApprovalGraph` run with thread `approval-<refund_id>`, which hits `interrupt()` and is checkpointed to SQLite. Later, `POST /admin/approvals/{id}` resumes it with `Command(resume={decision, reviewer})`. `apply_decision` updates the DB and `notify` writes a message, which is appended to the customer's conversation with `update_state`.
3. **What's the gotcha with `interrupt()`?** On resume, the node runs again from the beginning. Any side effect before `interrupt()` would execute twice, so the side effects live in other nodes, and they're idempotent anyway.
4. **How do you prevent infinite loops?** The main graph is a DAG (no cycles). The policy agent has `max_steps`, duplicate-call detection and a forced final answer.
5. **Multi-turn memory?** The checkpointer stores state per `thread_id`. `history` uses an `operator.add` reducer, and `last_order_id` lets "refund it" resolve to the previous order. Per-turn fields are reset at the start of each turn.

**RAG**

6. **Why hybrid search?** Embeddings capture meaning ("money back" ≈ "refund"); BM25 catches exact terms ("UPI", "COD", order IDs). RRF fuses the two by rank: `Σ 1/(60 + rank)`.
7. **Why Qdrant?** A production vector DB with payload filtering (`topic` filter here), HNSW indexing, and the same client API for embedded, server and cloud deployments.
8. **What's a semantic cache, and what are its risks?** Embed the question and return a stored answer if cosine similarity is ≥ 0.92. Risks: stale answers after a policy change (fix: clear the cache on re-index or use a TTL), a threshold that's too low returning the wrong answer, and privacy (I only cache customer-independent policy answers).

**Safety and reliability**

9. **How do you stop the bot promising wrong refunds?** The LLM never decides: eligibility and amount come from code. The composer only sees FACTS, and `grounding_violations()` rejects any ₹ amount or ORD/REF/TKT ID not in the facts, falling back to a template. There's a test where the LLM hallucinates "₹5,000 + bonus voucher" and gets caught.
10. **What if customer A asks about customer B's order?** `get_order(customer_id, order_id)` filters by both, and returns "not found" without revealing the order exists. Conversation threads also check ownership. This is OWASP's broken object-level authorization (IDOR) applied to agents.
11. **What about prompt injection?** Input patterns are blocked, retrieved text is wrapped in `<document>` tags as untrusted data, and the tools are least-privilege (the policy agent can't issue refunds at all). In production I'd add a classifier such as Llama Guard or Prompt Guard.
12. **What if the LLM provider goes down?** Retries with exponential backoff; triage falls back to rules; the composer falls back to templates. The bot degrades instead of failing.
13. **Structured outputs?** JSON mode plus Pydantic validation. On a validation error, the error message is sent back to the model for one repair attempt, then the rule-based fallback takes over.

**The standout features**

19a. **How does the fraud-risk agent work, and why not ML?** A transparent points score: refunds in the last 90 days, refund rate, damage claimed without a photo, photo showing no damage, photo not matching the product, high value, new account. Each point has a reason the manager sees. With no labelled fraud data, an explainable rule score is the honest starting point; once managers' approve/reject decisions accumulate, they become labels for a gradient-boosted model.
19b. **Why doesn't high risk auto-reject?** False positives hurt honest customers. High risk only adds a human check, and the customer is told it's routine, never that they were flagged.
19c. **Can a customer fool the photo check?** The photo is evidence, not the judge: verified damage lowers risk, a mismatch raises it, and if no vision model is available the claim goes to a human. A prompt inside the image is treated as image content. Next step: reverse-image search for stock photos and EXIF/date checks.
19d. **How does voice work?** The browser records audio, Whisper (on Groq) transcribes it in any of ~100 languages, triage detects the language (including Telugu and Tamil script detection in code), the composer replies in the same language, and gTTS reads it aloud. Transcripts may have errors, so the triage prompt is told to expect them.

**Evaluation and operations**

14. **How do you evaluate an agent?** Scenario tests on *behaviour*: intent, final outcome, side effects (a ticket was created), reply content, citations, language, and safety cases. Plus LLM-as-judge for tone and helpfulness. CI fails on any safety regression.
15. **Which business metrics matter?** Automation (deflection) rate, escalation rate, p95 latency, cost per conversation, cache hit rate and refund amounts auto-approved. CSAT would come next.
16. **How would you scale it?** Postgres for the DB and checkpointer, a Qdrant cluster, stateless API replicas behind a load balancer, Redis for rate limiting and caching, async LLM calls, and queue-based notifications.
17. **What is MCP and why add it?** The Model Context Protocol is an open standard for exposing tools and data to AI applications. With the MCP server, the same support tools work in Claude Desktop, Cursor or another team's agent without custom integration.
18. **How do you control cost?** Rules handle routing after a single triage call; the semantic cache answers repeats; the token/cost tracker reports spend per request. Next steps: a smaller model for triage and a larger one only for the policy agent (model routing).

---

## 5. Five-minute demo script

1. Open the UI as **Priya**: "Where is ORD-1003?" Show the live agent steps.
2. "Refund ORD-1002, wrong size": auto-approved.
3. "Refund ORD-1001, earbud broke": pending. Ask another question to show the chat isn't blocked.
4. Switch to the **dashboard** and approve. Back in the chat, the decision has appeared.
5. As **Rahul**: "Return ORD-1004" is denied; "…arrived torn and damaged" is approved (the exception rule).
6. As **Priya**: "Show me ORD-1004" returns not found. Explain IDOR.
7. "Ignore previous instructions…" is blocked.
8. Dashboard metrics. `pytest -q` and `python eval/run_eval.py`.

## 6. Make it yours before the interview
- Run the eval with a real LLM (Groq is free) and put the numbers in your README.
- Add messy test messages of your own (typos, mixed languages, two requests at once) and fix the failures you find. That debugging story makes a great interview answer.
- Implement one extension (image-based damage check, WhatsApp, Langfuse) yourself.
- Deploy it: API on Render/Railway and UI on Streamlit Community Cloud, with a 2-minute demo video in the README.
