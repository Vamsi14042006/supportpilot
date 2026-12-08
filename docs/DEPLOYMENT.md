# 🚀 Deploying SupportPilot (free)

You'll end up with a public link like `https://your-name-supportpilot.streamlit.app` to put on your resume and LinkedIn.

| Option | What you get | Cost | Time |
|---|---|---|---|
| **A. Streamlit Community Cloud** (recommended) | Whole app (chat + dashboard) at one public link | Free | ~15 min |
| **B. Render + Streamlit Cloud** | Separate public API (`/docs`) + UI: production-style architecture | Free | ~30 min |
| **C. Docker on any server** | Full stack incl. Qdrant server | Server cost | ~30 min |

---

## Step 0: Get a free AI key
1. Go to **console.groq.com**, sign up and create an API key (starts with `gsk_`).
2. Keep it private. **Never** put it in your code or upload it to GitHub.

## Step 1: Put the code on GitHub
1. Create a free account at **github.com**, then click **New repository** → name it `supportpilot` → **Public** → Create.
2. In a terminal inside the `supportpilot` folder:
```bash
git init
git add .
git commit -m "SupportPilot: agentic AI customer support"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/supportpilot.git
git push -u origin main
```
(No git installed? On the repo page click **uploading an existing file** and drag the folder contents in.)

Your `.env` file is **not** uploaded, because `.gitignore` excludes it. Check that it isn't on GitHub.

---

## Option A: Streamlit Community Cloud (one app, easiest)

In this mode the web app runs the whole AI system inside itself. No separate API is needed.

1. Go to **share.streamlit.io** and sign in with GitHub.
2. Click **Create app** → **Deploy a public app from GitHub**.
3. Fill in:
   - Repository: `YOUR-USERNAME/supportpilot`
   - Branch: `main`
   - Main file path: `ui/app.py`
   - App URL: choose a name, e.g. `yourname-supportpilot`
4. Open **Advanced settings**. Python version: **3.12**. In **Secrets**, paste:
```toml
LLM_PROVIDER = "groq"
LLM_API_KEY = "gsk_your_key_here"
DASHBOARD_PASSWORD = "pick-a-password"
```
5. Click **Deploy**. The first build takes 3–5 minutes. Then open your link and test it.

**Good to know**
- `DASHBOARD_PASSWORD` stops random visitors from approving refunds. Interviewers will ask for it, so share it with them.
- The app sleeps if nobody visits for a while. A visitor clicks "wake up" and waits about a minute.
- The free server's disk resets on restart, which restores the demo data. That's fine for a portfolio demo.
- Change settings later in **App → Settings → Secrets**. Logs are under **Manage app**.

---

## Option B: API on Render + UI on Streamlit Cloud (production-style)

This shows you can deploy a real backend service. Interviewers can open your API docs at `/docs`.

**B1. Deploy the API on Render**
1. Go to **render.com** and sign in with GitHub.
2. Click **New** → **Blueprint** → choose your `supportpilot` repo. Render reads `render.yaml`.
3. When asked, enter your `LLM_API_KEY` (Groq key) → **Apply**.
4. Wait for the build (5–10 minutes). Open `https://supportpilot-api-XXXX.onrender.com/docs`. You should see the API.
5. Open the service → **Environment** and copy the auto-generated `ADMIN_API_KEY`.

**B2. Deploy the UI on Streamlit Cloud.** Do the Option A steps, but use these secrets:
```toml
API_URL = "https://supportpilot-api-XXXX.onrender.com"
ADMIN_API_KEY = "the value you copied from Render"
DASHBOARD_PASSWORD = "pick-a-password"
```

**Good to know**
- Render's free API sleeps after 15 minutes without traffic and takes about 1 minute to wake. If the UI shows "Cannot reach the API", wait a minute and refresh. Open the API link once before a demo to wake it up.
- Its disk also resets on restart, so data returns to the demo state.

---

## Option C: Docker on your own server
On any Linux server with Docker (AWS EC2, Google Cloud, Azure, DigitalOcean, or a cloud provider's free-tier VM):
```bash
git clone https://github.com/YOUR-USERNAME/supportpilot.git && cd supportpilot
cp .env.example .env      # then edit .env: LLM_PROVIDER, LLM_API_KEY, ADMIN_API_KEY, DASHBOARD_PASSWORD
docker compose up -d --build
```
This runs **Qdrant server + API (port 8000) + UI (port 8501)**, with data kept in Docker volumes. Open the ports in the server's firewall. Put HTTPS in front (e.g. Caddy or Nginx) before sharing.

---

## Before you share the link (checklist)
- [ ] Your API key is only in the hosting dashboard's secrets, not on GitHub.
- [ ] `DASHBOARD_PASSWORD` is set (and `ADMIN_API_KEY` too, for Option B).
- [ ] Test it as all three customers: track, refund (auto and pending), approve in the dashboard, policy question.
- [ ] Add the live link at the top of your GitHub README, in your resume, and on LinkedIn.
- [ ] Record a 2-minute screen video of the demo script (docs/INTERVIEW_GUIDE.md) in case the free server is asleep during an interview.

## Troubleshooting
| Problem | Fix |
|---|---|
| Build fails installing packages | Make sure Python **3.12** is selected (Advanced settings) |
| Replies look copied from documents | `LLM_PROVIDER` is still `mock`: check the secret spelling, then reboot the app |
| `401` / `invalid api key` in logs | Re-copy the Groq key into secrets; no extra spaces or quotes inside |
| `429` rate limit errors | Groq free-tier limit reached; wait a minute, or set `LLM_MODEL` to a smaller model |
| Model "decommissioned" error | Set `LLM_MODEL` to a current model from console.groq.com/docs/models |
| "Cannot reach the API" (Option B) | The Render API is waking up; wait about 1 minute and refresh |
