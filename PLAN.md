# Donna — build plan

The README is the spec. The BUILD_NOTES is the implementation guide. This file
is the live punch list: what's done, what's next, and decisions we've taken
that diverge from the spec.

## Adjustments from the original spec

- **Project named `donna`** (was `cos-agent` in the notes).
- **Heartbeat runs hourly**, not every 15 min. Cheaper, and 15 min was
  overkill given how rarely it would actually surface anything.
- **Strava is the primary physio signal**, not Todoist. Adam logs every
  physio session as a Strava activity, so the daily Todoist task is
  optional supporting evidence at best.
- **Dashboard homepage at `/`** — a new addition not in the original spec.
  Single page that shows everything Donna is tracking. Health check moved
  to `/healthz`.

## Status

### Pre-written (scaffold, in repo already)

- `src/agent.py` — tool-use loop with cost accounting
- `src/main.py` — FastAPI app + Telegram webhook
- `src/scheduler.py` — APScheduler with all cron jobs registered (no-ops
  until the capability modules exist)
- `src/config.py` — pydantic-settings env loader
- `src/db.py` — SQLite schema + helpers
- `src/prompts.py` — system, heartbeat, morning brief, triage, extraction,
  weekly regen
- `src/tool_schemas.py` — Claude tool JSON schemas + tool registries
- `src/tool_dispatch.py` — dispatch table (imports modules that don't
  exist yet, so the app currently won't import — that's expected, the
  next step closes those gaps)
- `vault_template/adam.md` + empty journal/people/projects/decisions
- `pyproject.toml`, `Dockerfile`, `fly.toml`, `.env.example`

### TODO — tool implementations (Weekend 1+2 work)

- [ ] `src/vault.py` — VaultManager with file ops + Git sync
- [ ] `src/tools/telegram.py` — `send(text)`
- [ ] `src/tools/obsidian.py` — thin wrappers over VaultManager
- [ ] `src/tools/todoist.py` — add / complete / find / completion_history
- [ ] `src/tools/gmail.py` — search / get_thread
- [ ] `src/tools/strava.py` — recent_activities with OAuth refresh
- [ ] `src/tools/sqlite_tool.py` — query / execute with SELECT-vs-write gate

### TODO — capabilities (Weekend 3 work)

- [ ] `src/capabilities/heartbeat.py` — hourly Haiku check, JSON decision
- [ ] `src/capabilities/inbox_triage.py` — classify overnight email
- [ ] `src/capabilities/physio_check.py` — Strava-primary, Todoist-secondary
- [ ] `src/capabilities/morning_brief.py` — pre-fetch + Sonnet synth + send
- [ ] `src/capabilities/nightly_extraction.py` — Opus on today's journal
- [ ] (later) weekly profile regen — Opus rewrites `adam.md`

### TODO — scripts (one-time setup)

- [ ] `scripts/oauth_gmail.py` — local OAuth flow → refresh token
- [ ] `scripts/oauth_strava.py` — manual code exchange → refresh token
- [ ] `scripts/bootstrap_vault.py` — claude.ai memory dump → populated vault

### TODO — Donna homepage (new, not in original spec)

A single HTML page at `/` showing live state. Server-rendered with Jinja2,
no client JS framework. Auto-refresh every 30s with a meta tag.

Sections, top to bottom:

1. **Header** — current time (Toronto), "last heartbeat: 23m ago",
   today's date.
2. **What's on her radar right now** — pending Todoist tasks for today +
   overdue, with priority chips. Pulled from Todoist API via cache.
3. **Recent conversation** — last 10 Telegram messages in/out from the
   `messages` table, with timestamps.
4. **Heartbeat log** — last 24h of heartbeat decisions, color-coded
   sleep vs surface, with reasoning.
5. **Email triage** — overnight triage from `email_triage` table grouped
   by category, VIPs/action items flagged.
6. **Physio** — current streak, last 14 days as a row of green/red dots,
   last Strava activity.
7. **Vault** — list of files in `people/` and `projects/` with last-modified
   timestamps, link to view each (renders the markdown).
8. **Costs** — last 7 days of API spend by capability, from `api_usage`.
9. **Scheduled jobs** — next-fire-time for each APScheduler job.

Implementation plan:
- `src/dashboard.py` — Jinja2 templates + FastAPI router mounted at `/`
- `templates/dashboard.html` — single-file template
- `static/dashboard.css` — minimal styling, dark mode
- Lock behind the same `telegram_webhook_secret` (basic-auth or a query
  param) so it's not publicly readable, since it shows journal contents.

## Build order

I'll follow the BUILD_NOTES order with the dashboard as a parallel track:

1. **Foundation** — `vault.py`, `tools/telegram.py`, `tools/obsidian.py`,
   `tools/sqlite_tool.py`. After this, `uvicorn src.main:app` starts
   cleanly and Telegram chat → reply → journal works.
2. **Integrations** — Todoist, Gmail, Strava tools + their OAuth scripts.
3. **Capabilities** — heartbeat, physio, triage, morning brief, nightly.
4. **Dashboard** — once we have data flowing into SQLite, the homepage
   becomes useful. Build it after step 2.
5. **Bootstrap script** — last, after the vault layer is solid.

## Open questions

- Where to host? Fly.io (`fly.toml` is already wired) or your Mac with
  Cloudflare Tunnel? Fly is more reliable but ~$8/mo + API costs.
- Vault Git remote — do you want me to set up a private repo for the vault
  contents, or leave `VAULT_GIT_REMOTE` empty so it stays server-local
  for now? Empty is fine for development.
- Bootstrap dump — when you're ready, paste your claude.ai memory dump
  into a local file and we'll run `bootstrap_vault.py` against it.
