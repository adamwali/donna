"""
Donna homepage at /. Single server-rendered HTML page showing live state:
today's tasks, recent chat, heartbeat log, email triage, physio streak,
API costs, vault contents, scheduled jobs.

Locked behind HTTP Basic auth using telegram_webhook_secret as the
password (username 'donna'). It's not bank-grade auth, but it keeps the
journal contents off public eyes — that's the threat model.
"""

from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime
from pathlib import Path
from typing import Annotated

import markdown as md
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from zoneinfo import ZoneInfo

from .config import settings
from .db import compute_physio_streak, get_conn, utc_ago_iso
from .vault import VaultManager
from .verify import run_all as run_verify

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

security = HTTPBasic()
router = APIRouter()


def _auth(credentials: Annotated[HTTPBasicCredentials, Depends(security)]) -> str:
    """Constant-time check against the webhook secret."""
    correct_user = secrets.compare_digest(credentials.username, "donna")
    correct_pass = secrets.compare_digest(
        credentials.password, settings.telegram_webhook_secret
    )
    if not (correct_user and correct_pass):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )
    return credentials.username


# ----------------------------------------------------------------------
# Data gathering — every call hits SQLite + the vault. No LLM calls.
# ----------------------------------------------------------------------


def _recent_messages(limit: int = 12) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT ts, direction, content FROM messages "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "ts": r["ts"],
            "direction": r["direction"],
            "content": (r["content"] or "")[:600],
        }
        for r in reversed(rows)
    ]


def _heartbeats(hours: int = 24) -> list[dict]:
    cutoff = utc_ago_iso(hours=hours)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT ts, decision, reasoning, action_taken FROM heartbeat_log "
            "WHERE ts >= ? ORDER BY id DESC",
            (cutoff,),
        ).fetchall()
    return [dict(r) for r in rows]


def _triage_buckets(hours: int = 24) -> dict:
    cutoff = utc_ago_iso(hours=hours)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT category, needs_reply, sender, subject, vip_reason "
            "FROM email_triage WHERE ts >= ? ORDER BY ts DESC",
            (cutoff,),
        ).fetchall()
    buckets: dict[str, list[dict]] = {}
    needs_reply: list[dict] = []
    for r in rows:
        d = dict(r)
        buckets.setdefault(d["category"] or "fyi", []).append(d)
        if d["needs_reply"]:
            needs_reply.append(d)
    return {"by_category": buckets, "needs_reply": needs_reply, "total": len(rows)}


def _physio_panel() -> dict:
    streak = compute_physio_streak()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, sources_json, notes FROM physio_log "
            "ORDER BY date DESC LIMIT 14"
        ).fetchall()
    days = []
    for r in rows:
        sources = json.loads(r["sources_json"])
        done = bool(sources.get("strava") or sources.get("todoist"))
        days.append(
            {
                "date": r["date"],
                "done": done,
                "notes": r["notes"],
                "strava": sources.get("strava") or [],
            }
        )
    return {"streak": streak, "days": list(reversed(days))}


def _cost_panel(days: int = 7) -> dict:
    cutoff = utc_ago_iso(days=days)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT capability, SUM(cost_usd) AS cost, COUNT(*) AS calls "
            "FROM api_usage WHERE ts >= ? GROUP BY capability "
            "ORDER BY cost DESC",
            (cutoff,),
        ).fetchall()
        total = conn.execute(
            "SELECT SUM(cost_usd) AS total FROM api_usage WHERE ts >= ?",
            (cutoff,),
        ).fetchone()
    return {
        "by_capability": [dict(r) for r in rows],
        "total": (total["total"] or 0.0) if total else 0.0,
        "days": days,
    }


def _vault_panel() -> dict:
    vault = VaultManager(settings.vault_path)
    out = {}
    for sub in ("people", "projects", "decisions"):
        items = []
        for name in vault.list_dir(sub):
            mt = vault.file_mtime(f"{sub}/{name}")
            items.append(
                {
                    "name": name,
                    "modified": mt.isoformat() if mt else "",
                    "path": f"{sub}/{name}",
                }
            )
        out[sub] = sorted(items, key=lambda x: x["modified"], reverse=True)

    journal_files = vault.list_dir("journal")
    journal_recent = []
    for name in sorted(journal_files, reverse=True)[:5]:
        mt = vault.file_mtime(f"journal/{name}")
        journal_recent.append(
            {
                "name": name,
                "modified": mt.isoformat() if mt else "",
                "path": f"journal/{name}",
            }
        )
    out["journal"] = journal_recent
    return out


def _scheduled_jobs() -> list[dict]:
    from .scheduler import _scheduler

    if not _scheduler:
        return []
    return [
        {
            "id": j.id,
            "next_run": j.next_run_time.isoformat() if j.next_run_time else None,
            "trigger": str(j.trigger),
        }
        for j in _scheduler.get_jobs()
    ]


def _today_tasks() -> list[dict]:
    """Best-effort Todoist fetch — empty if creds missing."""
    try:
        from .tools import todoist as todoist_tool

        return todoist_tool.find_tasks(filter="today | overdue")[:10]
    except Exception as e:
        logger.warning(f"dashboard todoist fetch failed: {e}")
        return []


def _last_heartbeat() -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT ts, decision FROM heartbeat_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def homepage(request: Request, _user: Annotated[str, Depends(_auth)]):
    now = datetime.now(TORONTO)
    ctx = {
        "now": now,
        "now_iso": now.isoformat(timespec="seconds"),
        "today_iso": now.date().isoformat(),
        "today_dow": now.strftime("%A"),
        "tasks": _today_tasks(),
        "messages": _recent_messages(),
        "heartbeats": _heartbeats(),
        "last_heartbeat": _last_heartbeat(),
        "triage": _triage_buckets(),
        "physio": _physio_panel(),
        "costs": _cost_panel(),
        "vault": _vault_panel(),
        "jobs": _scheduled_jobs(),
    }
    return templates.TemplateResponse(request, "dashboard.html", ctx)


@router.get("/file/{path:path}", response_class=HTMLResponse)
def view_vault_file(
    path: str, request: Request, _user: Annotated[str, Depends(_auth)]
):
    """Render a single vault file as HTML."""
    vault = VaultManager(settings.vault_path)
    try:
        content = vault.read_file(path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="not found")
    html = md.markdown(content, extensions=["fenced_code", "tables"])
    return templates.TemplateResponse(
        request,
        "file.html",
        {"path": path, "content_html": html, "raw": content},
    )


# ----------------------------------------------------------------------
# /verify — integration health check
# ----------------------------------------------------------------------


@router.get("/verify", response_class=HTMLResponse)
def verify_integrations(
    request: Request, _user: Annotated[str, Depends(_auth)]
):
    """Probe each external integration and report status."""
    results = run_verify()
    return templates.TemplateResponse(
        request,
        "verify.html",
        {"results": results, "all_ok": all(r["ok"] for r in results)},
    )


# ----------------------------------------------------------------------
# /run/{capability} — manual trigger from the dashboard
# ----------------------------------------------------------------------

_CAPABILITY_RUNNERS = {
    "heartbeat": "src.capabilities.heartbeat:run_heartbeat",
    "morning_brief": "src.capabilities.morning_brief:run_morning_brief",
    "inbox_triage": "src.capabilities.inbox_triage:run_inbox_triage",
    "physio_check": "src.capabilities.physio_check:run_physio_check",
    "nightly_extraction": (
        "src.capabilities.nightly_extraction:run_nightly_extraction"
    ),
}


def _resolve_runner(name: str):
    if name not in _CAPABILITY_RUNNERS:
        raise HTTPException(status_code=404, detail=f"unknown capability: {name}")
    module_path, fn_name = _CAPABILITY_RUNNERS[name].split(":")
    import importlib

    return getattr(importlib.import_module(module_path), fn_name)


@router.post("/run/{name}")
def run_capability(
    name: str,
    background: BackgroundTasks,
    _user: Annotated[str, Depends(_auth)],
):
    """Trigger a capability in the background. Returns immediately."""
    runner = _resolve_runner(name)
    background.add_task(runner)
    logger.info(f"manual trigger: {name}")
    return RedirectResponse(url="/", status_code=303)
