"""
Strava activity feed.

OAuth refresh tokens are long-lived but the access tokens we get back
expire in ~6h. We cache them in-process and refresh when within 60s of
expiry. No on-disk cache — refresh is one round trip.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

_TOKEN_CACHE = {"access_token": None, "expires_at": 0.0}


def _access_token() -> str:
    now = time.time()
    if (
        _TOKEN_CACHE["access_token"]
        and _TOKEN_CACHE["expires_at"] > now + 60
    ):
        return _TOKEN_CACHE["access_token"]

    r = httpx.post(
        "https://www.strava.com/api/v3/oauth/token",
        data={
            "client_id": settings.strava_client_id,
            "client_secret": settings.strava_client_secret,
            "refresh_token": settings.strava_refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=15.0,
    )
    r.raise_for_status()
    data = r.json()
    _TOKEN_CACHE["access_token"] = data["access_token"]
    _TOKEN_CACHE["expires_at"] = data["expires_at"]
    return data["access_token"]


def recent_activities(
    days_back: int = 7, type_filter: Optional[str] = None
) -> list[dict]:
    """Return Strava activities from the last N days. Optionally filter by type."""
    days = max(1, min(int(days_back), 90))
    after = int(time.time()) - days * 86400
    r = httpx.get(
        "https://www.strava.com/api/v3/athlete/activities",
        headers={"Authorization": f"Bearer {_access_token()}"},
        params={"after": after, "per_page": 100},
        timeout=20.0,
    )
    r.raise_for_status()
    activities = r.json()
    if type_filter:
        activities = [a for a in activities if a.get("type") == type_filter]
    return [
        {
            "id": a["id"],
            "type": a.get("type"),
            "sport_type": a.get("sport_type"),
            "name": a.get("name"),
            "start_date": a.get("start_date_local"),
            "distance_m": a.get("distance"),
            "moving_time_s": a.get("moving_time"),
            "elevation_gain_m": a.get("total_elevation_gain"),
        }
        for a in activities
    ]
