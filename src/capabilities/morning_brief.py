"""
7am morning brief.

We pre-fetch every input (no LLM calls in the gathering step) and hand
Sonnet a single self-contained prompt. One Anthropic call, one Telegram
send, done.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from ..agent import run_agent
from ..config import settings
from ..db import compute_physio_streak, get_conn
from ..prompts import MORNING_BRIEF_PROMPT
from ..tools import strava as strava_tool
from ..tools import telegram as telegram_tool
from ..tools import todoist as todoist_tool

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")


def _fetch_weather() -> str:
    """Open-Meteo, no key. Today's high/low + main condition."""
    try:
        r = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": settings.weather_latitude,
                "longitude": settings.weather_longitude,
                "current": "temperature_2m,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "America/Toronto",
                "forecast_days": 1,
            },
            timeout=10.0,
        )
        r.raise_for_status()
        data = r.json()
        d = data["daily"]
        hi = d["temperature_2m_max"][0]
        lo = d["temperature_2m_min"][0]
        rain = d["precipitation_probability_max"][0]
        return f"{lo:.0f}–{hi:.0f}°C, {rain}% rain"
    except Exception as e:
        logger.warning(f"weather fetch failed: {e}")
        return "unavailable"


def _render_inbox_summary() -> tuple[str, int, int]:
    """Pull last 24h of triage decisions. Returns (summary, total, needs_reply)."""
    cutoff = (datetime.now(TORONTO) - timedelta(hours=24)).replace(
        hour=7, minute=0, second=0, microsecond=0
    ).isoformat()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT sender, subject, category, needs_reply, reasoning, vip_reason "
            "FROM email_triage WHERE ts >= ? "
            "ORDER BY (category='vip') DESC, needs_reply DESC, ts DESC",
            (cutoff,),
        ).fetchall()
    total = len(rows)
    needs_reply = sum(1 for r in rows if r["needs_reply"])

    lines: list[str] = []
    for r in rows:
        if not (r["needs_reply"] or r["category"] == "vip"):
            continue
        tag = r["vip_reason"] or r["category"]
        lines.append(f"- [{tag}] from {r['sender'][:40]} re {r['subject'][:60]}")
        if len(lines) >= 6:
            break
    summary = "\n".join(lines) if lines else "(nothing needing a reply)"
    return summary, total, needs_reply


def _render_tasks() -> str:
    try:
        tasks = todoist_tool.find_tasks(filter="today | overdue")
    except Exception as e:
        logger.warning(f"morning_brief todoist fetch failed: {e}")
        return "(could not fetch tasks)"
    if not tasks:
        return "(no tasks due today)"
    return "\n".join(
        f"- p{t['priority'] or 4} {t['content']}"
        + (f"  [{t['project_name']}]" if t.get("project_name") else "")
        for t in tasks[:10]
    )


def _render_strava_yesterday() -> str:
    try:
        acts = strava_tool.recent_activities(days_back=2)
    except Exception as e:
        logger.warning(f"morning_brief strava fetch failed: {e}")
        return "(strava unavailable)"
    yesterday = (datetime.now(TORONTO) - timedelta(days=1)).date().isoformat()
    yesterday_acts = [a for a in acts if a.get("start_date", "").startswith(yesterday)]
    if not yesterday_acts:
        return "rest day"
    parts = []
    for a in yesterday_acts:
        dist_km = (a.get("distance_m") or 0) / 1000
        mins = (a.get("moving_time_s") or 0) // 60
        parts.append(f"{a.get('type')} {dist_km:.1f}km / {mins}min — {a.get('name')}")
    return "; ".join(parts)


def _physio_status() -> tuple[int, str, str]:
    streak = compute_physio_streak()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, sources_json, notes FROM physio_log "
            "ORDER BY date DESC LIMIT 7"
        ).fetchall()
    yesterday = "(no entry)"
    week: list[str] = []
    if rows:
        last = rows[0]
        sources = json.loads(last["sources_json"])
        if sources.get("strava"):
            yesterday = f"strava: {sources['strava'][0].get('name', 'logged')}"
        elif sources.get("todoist"):
            yesterday = "todoist completion only"
        else:
            yesterday = "missed"
        for r in rows:
            s = json.loads(r["sources_json"])
            done = bool(s.get("strava") or s.get("todoist"))
            week.append("✓" if done else "·")
    week_adherence = "".join(reversed(week)) or "no data yet"
    return streak, yesterday, week_adherence


def run_morning_brief() -> None:
    now = datetime.now(TORONTO)
    today_iso = now.date().isoformat()
    today_dow = now.strftime("%A")

    weather = _fetch_weather()
    todays_tasks = _render_tasks()
    inbox_summary, email_count, needs_reply_count = _render_inbox_summary()
    streak, yesterday_physio, week_adherence = _physio_status()
    yesterday_strava = _render_strava_yesterday()

    prompt = MORNING_BRIEF_PROMPT.format(
        today_dow=today_dow,
        today_iso=today_iso,
        weather=weather,
        todays_tasks=todays_tasks,
        email_count=email_count,
        needs_reply_count=needs_reply_count,
        inbox_summary=inbox_summary,
        physio_streak=streak,
        yesterday_physio=yesterday_physio,
        week_adherence=week_adherence,
        yesterday_strava=yesterday_strava,
    )

    try:
        result = run_agent(
            user_message=prompt,
            system_prompt=(
                "Render Adam's morning brief per the format in the user prompt. "
                "Output only the brief, no preamble."
            ),
            tools=[],
            model="claude-sonnet-4-6",
            max_tokens=800,
            capability="morning_brief",
        )
        text = result.final_text.strip()
    except Exception as e:
        logger.exception(f"morning_brief agent call failed: {e}")
        text = (
            f"☀️ {today_dow} {today_iso}\n\n"
            f"(I couldn't synthesize a brief — error: {e})\n\n"
            f"Tasks:\n{todays_tasks}"
        )

    if text:
        telegram_tool.send(text)
