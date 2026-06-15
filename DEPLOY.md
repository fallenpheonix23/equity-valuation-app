# Deploying (always-on, no downtime)

The whole app — **dashboard + API** — runs as **one container** (the FastAPI app
serves the dashboard at `/`). Deploy that container to a host whose free tier
stays **always-on** (unlike Render, which sleeps after ~15 min idle). No Netlify,
no proxy, no two-piece setup.

A `Dockerfile` is included, so the same image runs on Koyeb, Fly.io, Railway, etc.

> Why not Netlify? Netlify can't run Python (or Java) — only static sites + JS/Go
> functions. And the downtime you hit on Render is a *host* issue, not a language
> issue, so there's no reason to rewrite the engine. We just pick a no-sleep host.

---

## Recommended: Koyeb (free, always-on, no credit card)

1. Push the repo to GitHub (see the main README's push steps).
2. Go to https://app.koyeb.com → sign up with GitHub.
3. **Create Web Service** → **GitHub** → pick your `equity-valuation` repo.
4. Koyeb detects the **Dockerfile** automatically — leave the builder on Docker.
5. **Instance:** select the **Free** instance.
6. **Ports:** ensure the service port is **8000** (Koyeb sets `$PORT`; the
   Dockerfile honors it).
7. **Environment variables** → add:
   - `EVR_EDGAR_USER_AGENT` = `equity-valuation (your-email@example.com)`
     *(SEC requires a real contact)*
8. Click **Deploy**. After ~2–4 min you get a URL like
   `https://equity-valuation-yourname.koyeb.app`.
9. Open it — the **full dashboard loads there**. Done. It does not sleep.

Health check: `https://<your-app>.koyeb.app/health` → `{"status":"ok",...}`.

---

## Alternative: Fly.io (always-on; needs the flyctl CLI + a card for verification)

`fly.toml` is included and pins the app to **no auto-stop** (always running).

```bash
# install the CLI (macOS)
curl -L https://fly.io/install.sh | sh
fly auth signup            # or: fly auth login
fly launch --no-deploy     # edit the app name when prompted (must be unique)
fly secrets set EVR_EDGAR_USER_AGENT="equity-valuation (you@example.com)"
fly deploy
fly open                   # opens your live dashboard
```

`min_machines_running = 1` + `auto_stop_machines = false` in `fly.toml` keep it
awake 24/7 (no cold starts).

---

## Run the container locally first (optional sanity check)

```bash
docker build -t equity-valuation .
docker run -p 8000:8000 equity-valuation
# open http://localhost:8000
```

---

## Keeping it all-local (no hosting at all)
`python run.py` still serves the dashboard + API at `http://127.0.0.1:8000`.
