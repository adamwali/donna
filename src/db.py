"""
SQLite setup and helpers.

Database lives at settings.database_path (default: /data/app.db on Fly,
./data/app.db locally). The schema is created on startup if missing —
no migrations needed for v1.
"""

from __future__ import annotations
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional
from zoneinfo import ZoneInfo

from .config import settings

TORONTO = ZoneInfo("America/Toronto")


SCHEMA = """
-- Every Telegram message in and out
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    direction TEXT NOT NULL CHECK(direction IN ('in', 'out')),
    content TEXT NOT NULL,
    tool_calls_json TEXT,
    tokens_input INTEGER,
    tokens_output INTEGER
);

-- Every hourly heartbeat fire and decision
CREATE TABLE IF NOT EXISTS heartbeat_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('sleep', 'surface')),
    reasoning TEXT,
    action_taken TEXT
);

-- Daily physio adherence (union of Todoist + Strava strength signals)
CREATE TABLE IF NOT EXISTS physio_log (
    date TEXT PRIMARY KEY,
    sources_json TEXT NOT NULL,
    notes TEXT
);

-- Agent's email classifications + (later) user feedback for learning
CREATE TABLE IF NOT EXISTS email_triage (
    gmail_msg_id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    sender TEXT,
    subject TEXT,
    category TEXT,
    needs_reply INTEGER,
    reasoning TEXT,
    vip_reason TEXT,
    user_feedback TEXT
);

-- Strava activity cache (avoid re-fetching the same data)
CREATE TABLE IF NOT EXISTS strava_activities (
    id INTEGER PRIMARY KEY,
    type TEXT NOT NULL,
    start_date TEXT NOT NULL,
    distance_m REAL,
    moving_time_s INTEGER,
    name TEXT,
    raw_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_strava_start_date ON strava_activities(start_date);
CREATE INDEX IF NOT EXISTS idx_strava_type ON strava_activities(type);

-- API cost tracking — review weekly
CREATE TABLE IF NOT EXISTS api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    capability TEXT NOT NULL,
    model TEXT NOT NULL,
    tokens_input INTEGER,
    tokens_output INTEGER,
    cost_usd REAL
);
CREATE INDEX IF NOT EXISTS idx_api_usage_ts ON api_usage(ts);
"""


def init_db() -> None:
    """Create tables if they don't exist. Idempotent. Call once on startup."""
    db_path = Path(settings.database_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Connection context manager with row factory and FK enforcement."""
    conn = sqlite3.connect(settings.database_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def now_iso() -> str:
    """UTC ISO timestamp — the canonical form for all `ts` columns."""
    return datetime.now(timezone.utc).isoformat()


def utc_ago_iso(*, hours: int = 0, days: int = 0) -> str:
    """Cutoff string for `WHERE ts >= ?` queries — always UTC so it sorts
    lexicographically against `now_iso()` writes."""
    return (
        datetime.now(timezone.utc) - timedelta(hours=hours, days=days)
    ).isoformat()


# ---------- Typed convenience writers ----------

def log_message(direction: str, content: str,
                tool_calls: Optional[list] = None,
                tokens_in: int = 0, tokens_out: int = 0) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO messages (ts, direction, content, tool_calls_json, "
            "tokens_input, tokens_output) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso(), direction, content,
             json.dumps(tool_calls) if tool_calls else None,
             tokens_in, tokens_out),
        )


def log_heartbeat(decision: str, reasoning: Optional[str],
                  action_taken: Optional[str]) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO heartbeat_log (ts, decision, reasoning, action_taken) "
            "VALUES (?, ?, ?, ?)",
            (now_iso(), decision, reasoning, action_taken),
        )


def log_api_usage(capability: str, model: str,
                  tokens_input: int, tokens_output: int,
                  cost_usd: float) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO api_usage (ts, capability, model, tokens_input, "
            "tokens_output, cost_usd) VALUES (?, ?, ?, ?, ?, ?)",
            (now_iso(), capability, model, tokens_input, tokens_output, cost_usd),
        )


def upsert_email_triage(msg_id: str, sender: str, subject: str,
                        category: str, needs_reply: bool,
                        reasoning: str, vip_reason: Optional[str] = None) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO email_triage
                (gmail_msg_id, ts, sender, subject, category, needs_reply,
                 reasoning, vip_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(gmail_msg_id) DO UPDATE SET
                category=excluded.category,
                needs_reply=excluded.needs_reply,
                reasoning=excluded.reasoning,
                vip_reason=excluded.vip_reason
            """,
            (msg_id, now_iso(), sender, subject, category,
             1 if needs_reply else 0, reasoning, vip_reason),
        )


def get_physio_for_date(date_iso: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM physio_log WHERE date = ?", (date_iso,)
        ).fetchone()
        return dict(row) if row else None


def upsert_physio(date_iso: str, sources: dict, notes: str = "") -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO physio_log (date, sources_json, notes)
            VALUES (?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
                sources_json=excluded.sources_json,
                notes=excluded.notes
            """,
            (date_iso, json.dumps(sources), notes),
        )


def compute_physio_streak() -> int:
    """Consecutive days with a logged physio source, ending at the most
    recent day we've written (typically yesterday, since `physio_check`
    runs at 6:30am and records the previous day).

    Uses Toronto's calendar date — server time may be UTC.
    """
    streak = 0
    # Start at yesterday (Toronto) — today's row won't exist until tomorrow's job
    cursor = (datetime.now(TORONTO) - timedelta(days=1)).date()
    with get_conn() as conn:
        while True:
            row = conn.execute(
                "SELECT sources_json FROM physio_log WHERE date = ?",
                (cursor.isoformat(),),
            ).fetchone()
            if not row:
                break
            sources = json.loads(row["sources_json"])
            if not any(sources.get(k) for k in ("todoist", "strava")):
                break
            streak += 1
            cursor -= timedelta(days=1)
    return streak
