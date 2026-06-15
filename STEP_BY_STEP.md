# Step-by-step: get this live with no downtime (beginner-friendly)

Goal: put this project on GitHub, then deploy it to **Koyeb** — a free host that
stays **always-on** (no sleeping, no cold starts). The app serves both the
dashboard and the API, so this is **one deployment** and you're done.

Everything below is free and needs no credit card. Take it one numbered step at
a time.

---

## Part A — Install Git (skip if you already have it)

Open **Terminal** (press `Cmd+Space`, type `Terminal`, Enter) and run:

```bash
git --version
```

- If it prints a version → you're set, go to Part B.
- If it asks to install "command line developer tools" → click **Install**, wait,
  then re-run `git --version`.

---

## Part B — Run it locally once (optional, to see it work)

```bash
cd ~/equity-valuation-app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

A browser opens at `http://127.0.0.1:8000`. Type `AAPL`, click **Generate
report**. When done, press `Ctrl+C` in Terminal to stop. (This step is just to
confirm it works — it's not required for deploying.)

---

## Part C — Put the code on GitHub

### C1. Create an empty repo on GitHub
1. Sign up / log in at https://github.com
2. Go to https://github.com/new
3. **Repository name:** `equity-valuation-app`
4. **Public** is fine. **Do NOT** add a README, .gitignore, or license.
5. Click **Create repository**. Keep that page open — note the URL, which looks
   like `https://github.com/YOURNAME/equity-valuation-app.git`.

### C2. Push the code (in Terminal)
Paste these one line at a time, replacing **YOURNAME**:

```bash
cd ~/equity-valuation-app
git remote add origin https://github.com/YOURNAME/equity-valuation-app.git
git branch -M main
git push -u origin main
```

### C3. If it asks for a username & password
GitHub needs a **token**, not your account password:
1. Open https://github.com/settings/tokens → **Generate new token (classic)**.
2. Name it `deploy`, tick the **`repo`** checkbox, click **Generate token**.
3. **Copy** the `ghp_...` string.
4. Back in Terminal: **Username** = your GitHub name; **Password** = paste the
   token (it stays invisible — that's normal) → Enter.

✅ Refresh your GitHub repo page — the files are now there.

> Hate the command line? Install **GitHub Desktop** (https://desktop.github.com),
> choose *Add Local Repository* → `~/equity-valuation-app` → *Publish*. It logs
> you in for you.

---

## Part D — Deploy to Koyeb (always-on, free)

1. Go to https://app.koyeb.com and **sign up with GitHub**.
2. Click **Create Web Service**.
3. Choose **GitHub** as the source, authorize Koyeb if asked, and pick your
   **`equity-valuation-app`** repo.
4. Koyeb sees the **`Dockerfile`** and selects **Docker** as the builder — leave
   that as is.
5. **Instance:** pick the **Free** one.
6. **Port:** make sure it says **8000**.
7. Open the **Environment variables** section and add one:
   - **Name:** `EVR_EDGAR_USER_AGENT`
   - **Value:** `equity-valuation (your-email@example.com)`  ← put your real email
     *(the SEC requires a contact for data requests)*
8. Click **Deploy**. Wait ~2–4 minutes until the status is **Healthy**.
9. At the top you'll see a public URL like
   `https://equity-valuation-app-YOURNAME.koyeb.app`.

✅ Open that URL — the full dashboard loads, and it **won't go to sleep**.

Quick health check: add `/health` to the URL → you should see
`{"status":"ok",...}`.

---

## Part E — Use it

Open your Koyeb URL anytime, type a ticker, get a report:
- US tickers: `AAPL`, `MSFT`, `NVDA`, `JPM` (bank → no DCF), `O` (REIT)
- India: `RELIANCE.NS`, `INFY.NS` (NSE) or `500325.BO` (BSE)
- Download buttons give you the Excel workbook and the PDF memo.

---

## Updating later
Change code locally, then:
```bash
cd ~/equity-valuation-app
git add -A
git commit -m "describe your change"
git push
```
Koyeb auto-redeploys on every push.

---

## Troubleshooting
- **Push rejected / asks password repeatedly:** your token is wrong or lacks the
  `repo` scope — make a new one (Part C3).
- **Koyeb build fails:** confirm the builder is **Docker** and the repo has the
  `Dockerfile` at its root.
- **Page loads but reports error:** open `/health`; if that's fine, the data
  source (SEC/Yahoo) may be rate-limiting — wait a minute and retry. Make sure
  you set `EVR_EDGAR_USER_AGENT`.
- **Want a different host:** `DEPLOY.md` also covers Fly.io (also always-on).
