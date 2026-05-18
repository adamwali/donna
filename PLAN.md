# Donna — build plan

## Adjustments from the original spec

- Project renamed `cos-agent` → `donna`.
- Heartbeat runs hourly, not every 15 min.
- Strava is the primary physio signal — Adam logs every session there.
- Dashboard homepage at `/`. Health check moved to `/healthz`.

## Status — v1 complete

### Tool modules (`src/`)

- `vault.py` — VaultManager: init from template, git init/remote, append
  journal in Toronto time, safe read/write/list, hourly commit + push.
- `tools/telegram.py` — `send(text)` with Markdown fallback to plain on 400.
- `tools/obsidian.py` — thin wrappers over VaultManager singleton.
- `tools/sqlite_tool.py` — `query()` (SELECT/WITH only) + `execute()`
  (INSERT/UPDATE/DELETE only). Hard regex gate so the agent can't cross
  lanes.
- `tools/todoist.py` — REST v2 + Sync v9 over httpx. Project name → id
  cache. `add_task` / `complete_task` / `find_tasks` / `completion_history`.
- `tools/gmail.py` — google-api-python-client. Refresh-token only (no
  on-disk cache). `search` + `get_thread` + `list_unread_since` helper for
  the triage capability. Walks MIME parts, prefers text/plain, falls back
  to stripped text/html.
- `tools/strava.py` — access token cache, `recent_activities(days_back, type_filter)`.

### Capabilities (`src/capabilities/`)

- `heartbeat.py` — hourly Haiku check. Pulls today's Todoist + recent
  Strava as cheap context, formats the heartbeat prompt, runs the model
  with **no tools**, parses JSON, surfaces only if appropriate. Bails if
  it already surfaced something in the last 12h (anti-spam).
- `physio_check.py` — writes a `physio_log` row for yesterday from Strava
  (primary) + Todoist (supporting). `WeightTraining`, `Crossfit`, `Yoga`,
  `Workout` all count, plus anything with "physio/knee/rehab/stretch/
  mobility" in the name.
- `inbox_triage.py` — fetches unread mail since yesterday 7am, classifies
  each with Haiku, writes to `email_triage`. Skips already-classified
  messages so a retry doesn't double-charge.
- `morning_brief.py` — pre-fetches weather (Open-Meteo, no key), tasks,
  triage summary, physio streak, yesterday's Strava — then one Sonnet
  call to format the brief, one Telegram send.
- `nightly_extraction.py` — reads today's journal, runs Opus, writes
  proposed people/projects updates to `proposals/<date>.json` for review.

### Dashboard (`src/dashboard.py` + `src/templates/`)

- HTTP Basic auth — username `donna`, password = `TELEGRAM_WEBHOOK_SECRET`.
- Auto-refresh every 60s.
- Panels: today's tasks, physio streak + 14-day strip, inbox triage with
  needs-reply chips, 24h heartbeat log, recent chat, vault file lists,
  API spend last 7 days, scheduled jobs.
- `/file/{path}` renders any vault markdown file as HTML. Path traversal
  blocked.

### Scripts (`scripts/`)

- `oauth_gmail.py` — runs locally, opens browser, prints refresh token.
- `oauth_strava.py` — prints authorize URL, you paste the code, prints
  refresh token.
- `bootstrap_vault.py` — paste your claude.ai memory dump, Opus
  organizes it into adam.md + people/* + projects/*, commits and pushes.

### Verified

- All 16 new Python files parse.
- App imports cleanly with placeholder env vars.
- Vault initializes from template, journal append works, git init works.
- Dashboard renders 200 with auth, 401 without, 401 with bad auth.
- All 14 tools resolve through the dispatch table.
- All 5 capability functions are importable and callable.
- Path traversal blocked on `/file/`.

## How to run locally

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .

cp .env.example .env
# fill in ANTHROPIC_API_KEY + TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID +
# TELEGRAM_WEBHOOK_SECRET to start; other integrations can be added later

python scripts/oauth_gmail.py    # paste GMAIL_REFRESH_TOKEN into .env
python scripts/oauth_strava.py   # paste STRAVA_REFRESH_TOKEN into .env
python scripts/bootstrap_vault.py path/to/claude_ai_dump.md

uvicorn src.main:app --reload --port 8000
# Dashboard:  http://localhost:8000/   (basic auth: donna / <webhook_secret>)
# Health:     http://localhost:8000/healthz
```

Then point Telegram at the webhook:
```
https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://<public-url>/webhook/<TELEGRAM_WEBHOOK_SECRET>
```

For dev use ngrok or Cloudflare Tunnel for the public URL.

## What's NOT in v1 (deferred)

- Weekly Sunday 6pm `adam.md` profile regeneration. The scheduler has a
  commented-out slot for it. Add when journal volume justifies it.
- Auto-applying nightly extraction proposals. Right now we write JSON
  proposals; review by hand or extend with a Telegram approval flow.
- Sending email on Adam's behalf. Gmail is read-only by design.
- Calendar, iMessage, subscription monitor, voice memos, wearables.

## Open questions for the user

- Hosting: Fly.io (`fly.toml` ready) or Mac + Cloudflare Tunnel?
- Vault remote: leave `VAULT_GIT_REMOTE` empty for now, or create a
  private GitHub repo and wire it up so Obsidian on your Mac can pull?
- Profile bootstrap: have your claude.ai memory dump ready? Once you do,
  one shell command populates the vault.
