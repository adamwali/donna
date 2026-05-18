# Build notes — for Claude Code

Files in this repo that are **complete** (use as-is, don't rewrite):

- `README.md` — architecture spec
- `pyproject.toml` — deps
- `.env.example` — secrets template
- `fly.toml`, `Dockerfile` — deployment
- `src/prompts.py` — all prompts, tuned for Adam
- `src/tool_schemas.py` — Claude tool-use JSON schemas
- `src/agent.py` — the tool-use loop (the core pattern)
- `src/db.py` — SQLite schema and helpers
- `src/config.py` — pydantic-settings config
- `src/main.py` — FastAPI + Telegram webhook
- `src/scheduler.py` — APScheduler with cron jobs
- `src/tool_dispatch.py` — tool name → function mapping

Files that need **implementation** (stubs/TODOs below):

- `src/vault.py` — markdown vault read/write + Git sync
- `src/tools/telegram.py` — send a Telegram message
- `src/tools/todoist.py` — add / complete / find / completion_history
- `src/tools/gmail.py` — search / get_thread
- `src/tools/strava.py` — recent_activities (with OAuth refresh)
- `src/tools/obsidian.py` — append_journal / read_file / write_file / list_dir
- `src/tools/sqlite_tool.py` — query / execute (read-write to app DB)
- `src/capabilities/morning_brief.py`
- `src/capabilities/inbox_triage.py`
- `src/capabilities/physio_check.py`
- `src/capabilities/heartbeat.py`
- `src/capabilities/nightly_extraction.py`
- `scripts/oauth_gmail.py` — one-time OAuth flow → prints refresh token
- `scripts/oauth_strava.py` — same for Strava
- `scripts/bootstrap_vault.py` — ingest claude.ai memory dump → populate vault

## Implementation guidance

### `src/vault.py`

A `VaultManager` class with these methods:
- `ensure_initialized()` — if `vault_path` doesn't exist, copy `vault_template/` into it and `git init`
- `ensure_remote(remote_url)` — set up git remote and pull on startup (gracefully handle first push)
- `append_journal(content: str)` — append timestamped block to `journal/YYYY-MM-DD.md`, create file if missing. Format: `\n## HH:MM\n\n{content}\n`
- `read_file(rel_path: str) -> str` — read file relative to vault root, reject paths with `..`
- `write_file(rel_path: str, content: str)` — write/overwrite
- `list_dir(rel_path: str) -> list[str]` — list filenames in subdir
- `commit_and_push_if_dirty()` — `git add -A`, if dirty `git commit -m "auto: {iso ts}"` and push. Swallow push errors and log (don't crash the scheduler).

Use GitPython (`from git import Repo`).

### `src/tools/telegram.py`

```python
import httpx
from ..config import settings

def send(text: str) -> dict:
    """Send a Telegram message. Returns Telegram's response."""
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload = {
        "chat_id": settings.telegram_chat_id,
        "text": text[:4000],  # Telegram limit
        "parse_mode": "Markdown",
    }
    r = httpx.post(url, json=payload, timeout=10.0)
    r.raise_for_status()
    return {"ok": True, "message_id": r.json().get("result", {}).get("message_id")}
```

### `src/tools/todoist.py`

Use the `todoist-api-python` SDK. Functions return JSON-serializable dicts.

```python
from todoist_api_python.api import TodoistAPI
from ..config import settings

_api = TodoistAPI(settings.todoist_api_token)

def add_task(content, due_string=None, priority=None, project_name=None,
             labels=None, description=None) -> dict:
    # If project_name given, resolve to project_id by fetching all projects once and caching
    # Return {"id": str, "url": str, "content": str}

def complete_task(task_id: str) -> dict: ...
def find_tasks(filter=None, query=None) -> list[dict]: ...
def completion_history(since: str, until=None, project_name=None) -> list[dict]: ...
```

Cache the projects list in-process for 5 min — `find_tasks` will be called often.

### `src/tools/gmail.py`

Use `google-api-python-client`. Build credentials from refresh token (no on-disk token.json on the server):

```python
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from ..config import settings

def _service():
    creds = Credentials(
        token=None,
        refresh_token=settings.gmail_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.gmail_client_id,
        client_secret=settings.gmail_client_secret,
        scopes=["https://www.googleapis.com/auth/gmail.readonly"],
    )
    return build("gmail", "v1", credentials=creds, cache_discovery=False)

def search(query: str, max_results: int = 20) -> list[dict]:
    svc = _service()
    res = svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    out = []
    for m in res.get("messages", []):
        msg = svc.users().messages().get(userId="me", id=m["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]).execute()
        headers = {h["name"]: h["value"] for h in msg["payload"]["headers"]}
        out.append({
            "id": msg["id"], "threadId": msg["threadId"],
            "from": headers.get("From"), "subject": headers.get("Subject"),
            "date": headers.get("Date"), "snippet": msg.get("snippet"),
        })
    return out

def get_thread(message_id: str) -> dict:
    # Get full thread, decode base64url body parts, return list of {from, date, body}
    ...
```

Body decoding: walk `payload.parts`, find `text/plain` (fallback to `text/html` + strip tags), base64url-decode `body.data`.

### `src/tools/strava.py`

Strava uses OAuth refresh tokens that expire. Refresh on every call (or cache the access token in SQLite for 5h):

```python
import httpx, time
from ..config import settings

_token_cache = {"access_token": None, "expires_at": 0}

def _get_access_token() -> str:
    now = time.time()
    if _token_cache["access_token"] and _token_cache["expires_at"] > now + 60:
        return _token_cache["access_token"]
    r = httpx.post("https://www.strava.com/api/v3/oauth/token", data={
        "client_id": settings.strava_client_id,
        "client_secret": settings.strava_client_secret,
        "refresh_token": settings.strava_refresh_token,
        "grant_type": "refresh_token",
    })
    r.raise_for_status()
    data = r.json()
    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = data["expires_at"]
    return data["access_token"]

def recent_activities(days_back: int = 7, type_filter: str | None = None) -> list[dict]:
    after = int(time.time()) - days_back * 86400
    r = httpx.get(
        "https://www.strava.com/api/v3/athlete/activities",
        headers={"Authorization": f"Bearer {_get_access_token()}"},
        params={"after": after, "per_page": 100},
    )
    r.raise_for_status()
    activities = r.json()
    if type_filter:
        activities = [a for a in activities if a.get("type") == type_filter]
    return [
        {"id": a["id"], "type": a["type"], "name": a["name"],
         "start_date": a["start_date_local"],
         "distance_m": a["distance"], "moving_time_s": a["moving_time"]}
        for a in activities
    ]
```

### `src/tools/obsidian.py`

Thin wrappers over `VaultManager` from `src/vault.py`:

```python
from ..config import settings
from ..vault import VaultManager
_vault = VaultManager(settings.vault_path)

def append_journal(content: str) -> dict:
    _vault.append_journal(content)
    return {"ok": True}

def read_file(path: str) -> str:
    return _vault.read_file(path)

def write_file(path: str, content: str) -> dict:
    _vault.write_file(path, content)
    return {"ok": True}

def list_dir(directory: str) -> list[str]:
    return _vault.list_dir(directory)
```

### `src/tools/sqlite_tool.py`

Two functions: `query(sql, params=None)` returns list of row dicts; `execute(sql, params=None)` returns rowcount. **Both reject statements outside their lane** (query rejects anything not starting with SELECT after normalization; execute rejects SELECT).

### `src/capabilities/heartbeat.py`

The simplest capability to implement first. Pattern:

```python
import json
from datetime import datetime, timezone
from ..agent import run_agent
from ..prompts import HEARTBEAT_PROMPT
from ..tool_schemas import HEARTBEAT_TOOLS
from ..db import log_heartbeat, get_conn
from ..tools.telegram import send as telegram_send

def run_heartbeat() -> None:
    # Gather minimal context (cheap calls, no LLM yet)
    now = datetime.now(timezone.utc)
    # ... pull pending tasks, unread count, last physio, last strava ...

    prompt = HEARTBEAT_PROMPT.format(
        now=now.isoformat(),
        dow=now.strftime("%A"),
        last_interaction="<query messages table>",
        pending_tasks="<list>",
        unread_count="<int>",
        last_physio="<date>",
        last_strava="<one-line>",
    )

    result = run_agent(
        user_message=prompt,
        system_prompt="You are a JSON-emitting decision function. Output only valid JSON.",
        tools=[],  # No tools — pure decision call
        model="claude-haiku-4-5",
        max_tokens=300,
        capability="heartbeat",
    )

    try:
        decision = json.loads(result.final_text)
    except json.JSONDecodeError:
        log_heartbeat(decision="sleep", reasoning="parse_error", action_taken=None)
        return

    if decision["decision"] == "surface" and decision.get("message"):
        telegram_send(decision["message"])
        log_heartbeat("surface", decision["reasoning"], decision["message"])
    else:
        log_heartbeat("sleep", decision.get("reasoning"), None)
```

Note: heartbeat does NOT use the full agent — it's a single LLM call that emits JSON. Cheaper and safer.

### `src/capabilities/morning_brief.py`

This one DOES use the full agent with tools, because synthesis is hard. But we pre-fetch all the inputs and pass them in the prompt so the agent doesn't have to make 8 tool calls itself.

```python
def run_morning_brief() -> None:
    # Pre-fetch all inputs (regular Python, no LLM yet)
    weather = fetch_weather()
    todoist_tasks = todoist.find_tasks(filter="today | overdue")
    inbox_summary = render_triaged_emails_since_yesterday()
    physio_streak = db.compute_physio_streak()
    yesterday_strava = strava.recent_activities(days_back=1)

    prompt = MORNING_BRIEF_PROMPT.format(
        today_dow=..., today_iso=..., weather=...,
        todays_tasks=..., email_count=..., inbox_summary=...,
        physio_streak=..., yesterday_physio=..., week_adherence=...,
        yesterday_strava=...,
    )

    result = run_agent(
        user_message=prompt,
        system_prompt="Render Adam's morning brief per the format in the user prompt. Output only the brief, no preamble.",
        tools=[],  # Pre-fetched everything; no tool calls needed
        model="claude-sonnet-4-6",
        max_tokens=800,
        capability="morning_brief",
    )
    telegram_send(result.final_text)
```

### `scripts/bootstrap_vault.py`

```python
"""
One-time vault bootstrap.

Run after filling .env. Reads a claude.ai memory dump from stdin (or
a file path arg), asks Sonnet to organize it into adam.md plus people/
and projects/ files, writes them to the vault, commits and pushes.
"""

import sys, json
from pathlib import Path
from anthropic import Anthropic
from src.config import settings
from src.vault import VaultManager

INSTRUCTION = """You are organizing a memory dump from claude.ai into a structured vault.

Read the dump below. Produce a JSON object with these keys:
- "adam_md": the contents of adam.md (1-2 pages, dense, current state)
- "people": dict of {filename: content}, e.g. {"aliana.md": "...", "parents.md": "..."}
- "projects": dict of {filename: content}, e.g. {"mba-prep.md": "...", "knee-recovery.md": "..."}

Be exhaustive. Every meaningful person and project gets its own file.

Dump:

{dump}

Output JSON only, no preamble.
"""

dump = sys.stdin.read() if len(sys.argv) < 2 else Path(sys.argv[1]).read_text()
client = Anthropic()
resp = client.messages.create(
    model="claude-opus-4-7",
    max_tokens=16000,
    messages=[{"role": "user", "content": INSTRUCTION.format(dump=dump)}],
)
data = json.loads(resp.content[0].text)

vault = VaultManager(settings.vault_path)
vault.ensure_initialized()
vault.write_file("adam.md", data["adam_md"])
for name, content in data["people"].items():
    vault.write_file(f"people/{name}", content)
for name, content in data["projects"].items():
    vault.write_file(f"projects/{name}", content)
vault.commit_and_push_if_dirty()
print("Bootstrap complete.")
```

### `scripts/oauth_gmail.py`

Use `google-auth-oauthlib` `InstalledAppFlow.run_local_server()`. After consent, print `creds.refresh_token` and exit. Run locally (not on Fly), paste into `.env`.

### `scripts/oauth_strava.py`

Manual flow:
1. Print authorization URL: `https://www.strava.com/oauth/authorize?client_id={cid}&redirect_uri=http://localhost&response_type=code&scope=activity:read&approval_prompt=force`
2. User pastes the `code` from the redirected URL
3. POST to token endpoint with `grant_type=authorization_code`, print `refresh_token`

## Build order (mirror the README)

Weekend 1 in this order:
1. `vault.py` (no Git first, just file ops)
2. `tools/telegram.py`
3. `tools/obsidian.py`
4. Get the webhook → agent → reply loop working end-to-end
5. Add Git sync to vault

Weekend 2:
6. `tools/todoist.py`
7. `scripts/oauth_gmail.py` + `tools/gmail.py`
8. `scripts/oauth_strava.py` + `tools/strava.py`

Weekend 3:
9. `capabilities/heartbeat.py`
10. `capabilities/inbox_triage.py`
11. `capabilities/physio_check.py`
12. `capabilities/morning_brief.py`
13. `capabilities/nightly_extraction.py`

Bootstrap (anytime after weekend 1):
14. `scripts/bootstrap_vault.py` — feed in your claude.ai memory dump

## Testing recommendations

- Don't write extensive unit tests for v1. Write integration smoke tests that hit each tool end-to-end against the real services (in a separate Telegram chat / Todoist project / Gmail label).
- Manual acceptance tests are documented in the README per weekend.
- One thing to test thoroughly: the agent loop's tool dispatch. Mock the Anthropic client, run a fake `tool_use` response through `run_agent`, assert the tool got called with the right args and the result got fed back.
