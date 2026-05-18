"""
Hourly heartbeat. Cheap Haiku call that decides whether to ping Adam.

Default is sleep. We bias hard toward silence — the goal is to catch
genuinely urgent things, not be chatty.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..agent import run_agent
from ..db import get_conn, log_heartbeat
from ..prompts import HEARTBEAT_PROMPT
from ..tools import strava as strava_tool
from ..tools import telegram as telegram_tool
from ..tools import todoist as todoist_tool

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")


def _last_interaction() -> str:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT ts FROM messages ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row["ts"] if row else "never"


def _gather_context() -> dict:
    """Pull a cheap context blob the heartbeat prompt needs."""
    now = datetime.now(TORONTO)
    ctx: dict = {
        "now": now.isoformat(),
        "dow": now.strftime("%A"),
        "last_interaction": _last_interaction(),
        "pending_tasks": "[]",
        "unread_count": 0,
        "last_physio": "unknown",
        "last_strava": "none",
    }

    try:
        tasks = todoist_tool.find_tasks(filter="today | overdue")
        ctx["pending_tasks"] = json.dumps(
            [
                {"content": t["content"], "due": t.get("due"), "priority": t.get("priority")}
                for t in tasks
            ]
        )
    except Exception as e:
        logger.warning(f"heartbeat todoist fetch failed: {e}")

    try:
        # Strava is the primary physio signal
        recent = strava_tool.recent_activities(days_back=7)
        ctx["last_strava"] = (
            f"{recent[0]['type']} '{recent[0]['name']}' on {recent[0]['start_date'][:10]}"
            if recent
            else "none in last 7 days"
        )
        physio = [a for a in recent if a.get("type") == "WeightTraining"]
        ctx["last_physio"] = physio[0]["start_date"][:10] if physio else "none in 7d"
    except Exception as e:
        logger.warning(f"heartbeat strava fetch failed: {e}")

    return ctx


def _already_surfaced_today() -> bool:
    """Check if heartbeat has surfaced anything in the last 12h."""
    cutoff = (datetime.now(TORONTO) - timedelta(hours=12)).isoformat()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM heartbeat_log "
            "WHERE decision = 'surface' AND ts >= ?",
            (cutoff,),
        ).fetchone()
        return row["n"] > 0


def _extract_json(text: str) -> dict:
    """Best-effort JSON extraction — Haiku occasionally wraps output."""
    text = text.strip()
    if text.startswith("```"):
        # Strip code fence
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    return json.loads(text)


def run_heartbeat() -> None:
    """Decide whether to ping Adam. Called by APScheduler every hour."""
    ctx = _gather_context()

    if _already_surfaced_today():
        logger.info("heartbeat: already surfaced in last 12h, skipping")
        log_heartbeat(
            decision="sleep",
            reasoning="already surfaced in last 12h",
            action_taken=None,
        )
        return

    prompt = HEARTBEAT_PROMPT.format(**ctx)
    try:
        result = run_agent(
            user_message=prompt,
            system_prompt="You are a JSON-emitting decision function. Output only valid JSON.",
            tools=[],
            model="claude-haiku-4-5",
            max_tokens=300,
            capability="heartbeat",
        )
    except Exception as e:
        logger.exception(f"heartbeat agent call failed: {e}")
        log_heartbeat(decision="sleep", reasoning=f"agent error: {e}", action_taken=None)
        return

    try:
        decision = _extract_json(result.final_text)
    except json.JSONDecodeError:
        logger.warning(f"heartbeat returned non-JSON: {result.final_text[:200]}")
        log_heartbeat(decision="sleep", reasoning="parse_error", action_taken=None)
        return

    if decision.get("decision") == "surface" and decision.get("message"):
        telegram_tool.send(decision["message"])
        log_heartbeat(
            decision="surface",
            reasoning=decision.get("reasoning"),
            action_taken=decision["message"],
        )
    else:
        log_heartbeat(
            decision="sleep",
            reasoning=decision.get("reasoning", "no_reason"),
            action_taken=None,
        )
