# Chief of Staff Agent — v1 Spec

A personal assistant that lives on Telegram, knows you, manages your Todoist, reads your Gmail, tracks your physio via Strava, and stores everything as markdown you can open in Obsidian.

This document is the single source of truth. Hand it to Claude Code with: *"build the v1 scope per README, following the build sequence."*

---

## What it does (v1 scope only)

1. **Chat via Telegram** — natural-language Todoist (add, complete, find), questions about your week, ad-hoc requests
2. **Morning brief at 7am** — today's top tasks, top emails needing reply, physio streak, yesterday's Strava
3. **Inbox triage** — classifies overnight email into action / FYI / receipt / reservation / newsletter, surfaces VIPs and items needing a reply
4. **Physio adherence** — checks Todoist completion + Strava `WeightTraining` activities, flags missed days
5. **Heartbeat** — every 15 min the agent silently checks if there's anything worth proactively surfacing
6. **Memory** — every conversation appends to a daily markdown journal; weekly profile regeneration

Out of scope for v1 (add later): calendar, iMessage, subscription monitor, followup tracker, weekly review, voice memos, wearables.

---

## Architecture

```
┌──────────────┐         ┌────────────────────────┐         ┌─────────────────┐
│   Telegram   │◄───────►│  FastAPI webhook       │         │   APScheduler   │
│   (you)      │         │  /webhook              │         │   (cron jobs)   │
└──────────────┘         └───────────┬────────────┘         └────────┬────────┘
                                     │                               │
                                     ▼                               ▼
                         ┌─────────────────────────────────────────────────┐
                         │             agent.py — tool-use loop            │
                         │  client.messages.create(model, tools, ...)      │
                         └─────────────────────┬───────────────────────────┘
                                               │
              ┌─────────┬──────────┬───────────┼───────────┬──────────┬─────────┐
              ▼         ▼          ▼           ▼           ▼          ▼         ▼
          ┌────────┐┌─────────┐┌───────┐ ┌─────────┐ ┌────────┐ ┌─────────┐ ┌────────┐
          │Telegram││ Todoist ││ Gmail │ │ Strava  │ │Obsidian│ │ SQLite  │ │  Web   │
          │ (send) ││(R/W)    ││(read) │ │ (read)  │ │ vault  │ │   DB    │ │ search │
          └────────┘└─────────┘└───────┘ └─────────┘ └────────┘ └─────────┘ └────────┘
                                                          │           │
                                                          ▼           ▼
                                                    ┌──────────┐  ┌──────────┐
                                                    │ Git repo │  │ /data/db │
                                                    │  (sync)  │  │  (vol)   │
                                                    └──────────┘  └──────────┘
                                                          │
                                                          ▼
                                                ┌─────────────────────┐
                                                │   Obsidian (Mac)    │
                                                │  auto-pulls via     │
                                                │  Obsidian-Git plugin│
                                                └─────────────────────┘
```

### Three trigger types

- **Message** — Telegram webhook → agent loop. Synchronous, replies within seconds.
- **Schedule** — cron entries fire capabilities at specific times (morning brief 7am, nightly extraction 11pm, weekly profile regen Sunday 6pm).
- **Heartbeat** — cron every 15 min, runs a cheap Haiku-powered check that asks "anything worth surfacing right now?" and only escalates if yes.

### Three model tiers (cost discipline)

- **Haiku 4.5** (`claude-haiku-4-5`) — heartbeat checks, intent routing, email classification. Cheapest.
- **Sonnet 4.6** (`claude-sonnet-4-6`) — default for chat replies, morning brief synthesis, most tool-use loops.
- **Opus 4.7** (`claude-opus-4-7`) — weekly profile regen, hard reasoning, anything where quality > speed.

Hard-code the model next to the prompt it was tuned for. Never put model strings in env vars (an accidental swap from Haiku to Opus on the heartbeat loop = 25x cost overnight).

---

## Tech stack

- **Language:** Python 3.12
- **Web framework:** FastAPI + uvicorn (for the Telegram webhook)
- **Scheduler:** APScheduler (in-process, simpler than external cron for v1)
- **LLM:** `anthropic` SDK (regular client, not the Agent SDK — we want custom tool definitions, not file/bash tools)
- **Storage:** SQLite (structured) + markdown files (unstructured), vault as a Git repo
- **Deployment:** Fly.io (recommended) or your Mac if always-on. Both supported.

---

## Project structure

```
cos-agent/
├── README.md                  # this file
├── pyproject.toml
├── .env.example
├── fly.toml                   # Fly.io deploy
├── Dockerfile
│
├── src/
│   ├── __init__.py
│   ├── main.py                # FastAPI app, Telegram webhook handler, scheduler startup
│   ├── agent.py               # Claude tool-use loop — the brain
│   ├── prompts.py             # System prompt, heartbeat prompt, morning brief prompt, etc.
│   ├── tool_schemas.py        # Claude tool-use JSON schemas (input definitions)
│   ├── tool_dispatch.py       # Maps tool_use name → tool function call
│   ├── db.py                  # SQLite connection + helpers + schema bootstrap
│   ├── vault.py               # Markdown vault read/write + git commit/pull
│   ├── scheduler.py           # APScheduler setup, registers cron jobs
│   ├── config.py              # pydantic-settings env var loading
│   │
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── telegram.py        # send_message
│   │   ├── todoist.py         # add, complete, find, completion_history
│   │   ├── gmail.py           # search, get_thread, list_recent
│   │   ├── strava.py          # recent_activities (filtered by type)
│   │   ├── obsidian.py        # append_journal, read_file, write_file, list_files
│   │   └── sqlite_tool.py     # query, execute (read/write to app DB)
│   │
│   └── capabilities/
│       ├── __init__.py
│       ├── morning_brief.py
│       ├── inbox_triage.py
│       ├── physio_check.py
│       ├── heartbeat.py
│       └── nightly_extraction.py
│
├── scripts/
│   ├── bootstrap_vault.py     # one-time: paste claude.ai memory dump → populate vault
│   ├── oauth_gmail.py         # one-time: get Gmail refresh token
│   └── oauth_strava.py        # one-time: get Strava refresh token
│
├── vault_template/            # initial vault structure, copied on first run
│   ├── adam.md                # the profile — injected into every prompt
│   ├── journal/.gitkeep
│   ├── people/.gitkeep
│   ├── projects/.gitkeep
│   └── decisions/.gitkeep
│
└── tests/                     # add as you go, not required for v1
```

---

## Data layers

### 1. Markdown vault (Git-backed)

Lives at `$VAULT_PATH` on the server, mirrored to a private GitHub repo. Auto-commit and push after every meaningful write. Your Mac clones the same repo and Obsidian-Git auto-pulls every 5 min.

Layout inside the vault:

```
vault/
├── adam.md                    # 1–2 page profile, regenerated weekly by Opus, INJECTED into every system prompt
├── journal/
│   └── 2026-05-18.md          # append-only daily log of every interaction
├── people/
│   ├── aliana.md
│   ├── parents.md
│   └── [colleague].md
├── projects/
│   ├── mba-prep.md
│   ├── knee-recovery.md
│   ├── otpp-positioning.md
│   └── ...
└── decisions/
    └── 2026-05-18-portfolio-rebalance.md
```

Rules:
- Journal entries are **append-only**. Never edited, never deleted.
- `adam.md` is regenerated weekly by the profile-regen job. Never edited live during conversation.
- People and project files are updated by the nightly extraction job, with proposed changes shown in the morning brief for approval in weeks 1–4.

### 2. SQLite (structured)

Lives at `/data/app.db` on the server. **Not** in the Git repo. Schema:

```sql
-- messages: every Telegram message in/out
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,                 -- ISO 8601
    direction TEXT NOT NULL,          -- 'in' or 'out'
    content TEXT NOT NULL,
    tool_calls_json TEXT,             -- JSON array of tool calls made
    tokens_input INTEGER,
    tokens_output INTEGER
);

-- heartbeat_log: every 15-min heartbeat fire
CREATE TABLE heartbeat_log (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    decision TEXT NOT NULL,           -- 'surface' or 'sleep'
    reasoning TEXT,
    action_taken TEXT
);

-- physio_log: union of Todoist completions + Strava strength activities
CREATE TABLE physio_log (
    date TEXT PRIMARY KEY,            -- YYYY-MM-DD
    sources_json TEXT NOT NULL,       -- {"todoist": [...], "strava": [...]}
    notes TEXT
);

-- email_triage: agent's classification decisions + your feedback
CREATE TABLE email_triage (
    gmail_msg_id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    sender TEXT,
    subject TEXT,
    category TEXT,                    -- action / fyi / receipt / reservation / newsletter / vip
    needs_reply INTEGER,              -- 0 or 1
    reasoning TEXT,
    user_feedback TEXT                -- 'good_catch' / 'missed' / 'wrong' / NULL
);

-- strava_activities: cache of recent activities for fast queries
CREATE TABLE strava_activities (
    id INTEGER PRIMARY KEY,           -- strava activity ID
    type TEXT NOT NULL,
    start_date TEXT NOT NULL,
    distance_m REAL,
    moving_time_s INTEGER,
    name TEXT,
    raw_json TEXT
);

-- token tracking — for cost monitoring
CREATE TABLE api_usage (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    capability TEXT NOT NULL,         -- 'heartbeat' / 'morning_brief' / 'chat' / etc.
    model TEXT NOT NULL,
    tokens_input INTEGER,
    tokens_output INTEGER,
    cost_usd REAL
);
```

---

## The agent loop (core pattern)

This is the single most important file. `src/agent.py` implements the standard Anthropic tool-use loop:

```python
def run_agent(user_message, system_prompt, model="claude-sonnet-4-6", max_iterations=10):
    messages = [{"role": "user", "content": user_message}]
    for _ in range(max_iterations):
        response = client.messages.create(
            model=model,
            max_tokens=2048,
            system=system_prompt,
            tools=ALL_TOOL_SCHEMAS,
            messages=messages,
        )
        if response.stop_reason == "end_turn":
            return response
        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})
            tool_results = [
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": dispatch_tool(block.name, block.input),
                }
                for block in response.content if block.type == "tool_use"
            ]
            messages.append({"role": "user", "content": tool_results})
            continue
        break
    return response
```

Every entry point (Telegram message, morning brief, heartbeat) calls this with a different system prompt and model.

---

## Build sequence (3 weekends)

### Weekend 1 — Plumbing + chat

1. Repo init, deps installed, `.env` filled with `ANTHROPIC_API_KEY` and `TELEGRAM_BOT_TOKEN`
2. Telegram bot created via @BotFather, webhook configured (use ngrok in dev: `ngrok http 8000`)
3. FastAPI `/webhook` endpoint receives messages, echoes back
4. Wire Anthropic SDK into `agent.py`, get the loop working with a single dummy tool
5. Add `telegram.send_message` and `obsidian.append_journal` as real tools
6. Build `vault.py` Git sync (commit after every journal append, push every 60 seconds via debounced timer)
7. SQLite schema bootstrap on startup
8. Telegram → agent → reply works end-to-end. Journal appends every message.
9. **Acceptance:** you text "what's the capital of France" and get a reply, journal file shows both messages.

### Weekend 2 — Todoist, Gmail, Strava

1. Todoist API token in `.env`, build `tools/todoist.py` with add/complete/find/completion_history
2. Add Todoist tools to agent schema. Test: "add a task to call mom Sunday" works.
3. Gmail OAuth — run `scripts/oauth_gmail.py` once locally, paste refresh token into `.env`
4. Build `tools/gmail.py` with search, get_thread, list_recent
5. Strava OAuth — run `scripts/oauth_strava.py`, paste refresh token
6. Build `tools/strava.py` with recent_activities
7. **Acceptance:** "add physio for tomorrow", "what's in my inbox from this week", "did I work out yesterday" all work.

### Weekend 3 — Scheduled jobs + heartbeat

1. APScheduler set up in `scheduler.py`
2. Implement `capabilities/morning_brief.py` — pulls Todoist + Gmail + Strava + physio_log, runs Sonnet to synthesize, sends via Telegram
3. Implement `capabilities/inbox_triage.py` — for each unread email since yesterday, Haiku classifies and writes to `email_triage` table
4. Implement `capabilities/physio_check.py` — joins Todoist completions and Strava strength activities, updates `physio_log`
5. Implement `capabilities/heartbeat.py` — Haiku-powered check, runs every 15 min, decides whether to surface anything
6. Implement `capabilities/nightly_extraction.py` — reads today's journal, proposes updates to people/projects files (writes to a `proposals/` folder for manual approval in week 1)
7. **Acceptance:** wake up at 7am to a morning brief in Telegram. Heartbeat fires silently every 15 min and logs to `heartbeat_log`. Physio streak tracked correctly.

### Post-v1 iteration

Add capabilities one at a time. Each new feature is: tool (if needed) + capability function + scheduler entry or chat trigger. No architecture changes required.

---

## Setup checklist

### Accounts and API keys

- [ ] Anthropic API key — https://console.anthropic.com
- [ ] Telegram bot — message @BotFather, run `/newbot`, save token; get your own `chat_id` by texting the bot once and visiting `https://api.telegram.org/bot<TOKEN>/getUpdates`
- [ ] Todoist API token — Settings → Integrations → Developer
- [ ] Gmail OAuth client — Google Cloud Console, OAuth 2.0 Client ID (Desktop type), enable Gmail API, scope `gmail.readonly`
- [ ] Strava API app — https://www.strava.com/settings/api, scope `activity:read`
- [ ] Private GitHub repo for the vault, plus a fine-grained PAT with contents:write on that repo only

### Environment variables (see `.env.example`)

### Bootstrap

1. `git clone <your repo>`
2. `python -m venv .venv && source .venv/bin/activate && pip install -e .`
3. Fill `.env`
4. `python scripts/oauth_gmail.py` → paste refresh token into `.env`
5. `python scripts/oauth_strava.py` → paste refresh token into `.env`
6. `python scripts/bootstrap_vault.py` → opens a prompt where you paste your claude.ai memory dump; this script asks Sonnet to organize it into `adam.md`, `people/*.md`, `projects/*.md`
7. `uvicorn src.main:app --reload` (local dev) or `fly deploy` (production)
8. Set Telegram webhook to your public URL: `https://api.telegram.org/bot<TOKEN>/setWebhook?url=<your-url>/webhook`

### The claude.ai memory dump (do this first)

Open a fresh chat in claude.ai. Type:

> Give me a complete dump of everything you remember about me. Organize it by category: work, personal, financial, fitness, travel, ongoing projects, relationships, and anything else. Be exhaustive. Format as markdown. This is going into another system's memory.

Save the output. `bootstrap_vault.py` ingests it and writes the initial vault.

---

## Deployment

### Option A — Fly.io (recommended)

- `fly launch` creates the app
- Add a 1GB persistent volume mounted at `/data` (for SQLite)
- `VAULT_PATH=/data/vault` in `fly.toml` env
- Set secrets via `fly secrets set ANTHROPIC_API_KEY=...` etc.
- Cost: ~$5–8/month for a shared-cpu-1x with 256MB and the volume
- API costs: ~$10–30/month depending on usage

### Option B — Your Mac

- Same code runs locally
- Use `launchd` or `pm2` to keep `uvicorn` alive after reboot
- Expose to internet via Cloudflare Tunnel (free, no port forwarding) — required because Telegram needs to POST to your webhook
- Tradeoff: free, but the agent only works when your Mac is on. Fine for now if you mostly use it from home.

---

## What this isn't

- Not an autonomous agent that sends emails on your behalf in v1. Drafts only. Add send-with-confirmation in v2 if you want.
- Not a calendar assistant. Out of scope.
- Not connected to OTPP systems. Personal only.
- Not a learning model — Claude doesn't fine-tune on your data. "Memory" is just the vault contents being injected into prompts.

---

## Operating notes

- **Cost monitoring:** check the `api_usage` table weekly. If heartbeat costs creep over $0.50/day, the heartbeat prompt is too verbose or it's escalating to Sonnet too often.
- **Vault drift:** after 30 days, manually review `adam.md` and prune anything stale or wrong. The agent will use whatever's in there.
- **Failures:** if a scheduled job fails, log it and skip — never retry aggressively. A missed morning brief is fine; a runaway loop is not.
- **Privacy:** the vault contains a lot of personal data. Repo private, server access locked down, no logging of vault contents to stdout in production.
