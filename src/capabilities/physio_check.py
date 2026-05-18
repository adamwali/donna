"""
Daily physio adherence.

Strava is the primary signal (Adam logs every physio session there). We
also include any Todoist physio completion as a tiebreaker / extra
confidence.

Each run upserts the physio_log row for yesterday so the morning brief
has clean data.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..db import upsert_physio
from ..tools import strava as strava_tool
from ..tools import todoist as todoist_tool

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")

PHYSIO_KEYWORDS = ("physio", "knee", "rehab", "stretch", "mobility")
STRAVA_PHYSIO_TYPES = {"WeightTraining", "Crossfit", "Yoga", "Workout"}


def _strava_physio_for(day_iso: str) -> list[dict]:
    activities = strava_tool.recent_activities(days_back=2)
    out: list[dict] = []
    for a in activities:
        if not a.get("start_date", "").startswith(day_iso):
            continue
        name = (a.get("name") or "").lower()
        sport = a.get("sport_type") or a.get("type")
        if sport in STRAVA_PHYSIO_TYPES or any(k in name for k in PHYSIO_KEYWORDS):
            out.append(
                {
                    "id": a["id"],
                    "type": sport,
                    "name": a["name"],
                    "start_date": a["start_date"],
                }
            )
    return out


def _todoist_physio_for(day_iso: str) -> list[dict]:
    try:
        completed = todoist_tool.completion_history(since=day_iso, until=day_iso)
    except Exception as e:
        logger.warning(f"physio todoist fetch failed: {e}")
        return []
    return [
        {"id": c["id"], "content": c["content"], "completed_at": c["completed_at"]}
        for c in completed
        if any(k in (c.get("content") or "").lower() for k in PHYSIO_KEYWORDS)
    ]


def run_physio_check() -> None:
    """Record yesterday's physio adherence."""
    yesterday = (datetime.now(TORONTO) - timedelta(days=1)).date().isoformat()

    strava_hits = _strava_physio_for(yesterday)
    todoist_hits = _todoist_physio_for(yesterday)

    sources = {"strava": strava_hits, "todoist": todoist_hits}
    if strava_hits:
        notes = f"strava: {len(strava_hits)} activity(s)"
    elif todoist_hits:
        notes = "todoist only — no strava activity logged"
    else:
        notes = "missed"

    upsert_physio(yesterday, sources, notes=notes)
    logger.info(f"physio_check {yesterday}: {notes}")
