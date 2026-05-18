"""
Integration health check. Tries one small call against each external
service so you can tell at a glance which credential is wrong after a
deploy.

Each probe returns {ok: bool, detail: str}. None of these mutate state.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from anthropic import Anthropic

from .config import settings

logger = logging.getLogger(__name__)


def _probe(name: str, fn) -> dict:
    try:
        detail = fn()
        return {"name": name, "ok": True, "detail": detail}
    except Exception as e:
        return {"name": name, "ok": False, "detail": f"{type(e).__name__}: {e}"}


def check_anthropic() -> str:
    client = Anthropic()
    resp = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=10,
        messages=[{"role": "user", "content": "Reply with the single word: pong"}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return f"haiku replied: {text!r}"


def check_telegram() -> str:
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/getMe"
    r = httpx.get(url, timeout=10.0)
    r.raise_for_status()
    data = r.json().get("result", {})
    return f"bot @{data.get('username')} (id={data.get('id')})"


def check_todoist() -> str:
    from .tools import todoist as t

    projects = t._projects()
    return f"{len(projects)} projects (cache primed)"


def check_gmail() -> str:
    from .tools import gmail as g

    msgs = g.search("newer_than:30d", max_results=1)
    return f"{len(msgs)} message(s) returned from search"


def check_strava() -> str:
    from .tools import strava as s

    token = s._access_token()
    return f"access token refreshed ({len(token)} chars)"


def check_vault() -> str:
    from pathlib import Path

    p = Path(settings.vault_path)
    if not p.exists():
        return "vault path does not exist yet (will be initialized on first run)"
    files = sum(1 for _ in p.rglob("*.md"))
    return f"vault at {p} contains {files} markdown files"


def check_db() -> str:
    from .db import get_conn

    with get_conn() as conn:
        msg_count = conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"]
        usage_count = conn.execute(
            "SELECT COUNT(*) AS n FROM api_usage"
        ).fetchone()["n"]
    return f"{msg_count} messages logged, {usage_count} API usage rows"


CHECKS = [
    ("anthropic", check_anthropic),
    ("telegram", check_telegram),
    ("todoist", check_todoist),
    ("gmail", check_gmail),
    ("strava", check_strava),
    ("vault", check_vault),
    ("database", check_db),
]


def run_all() -> list[dict[str, Any]]:
    """Run every probe and return a list of results."""
    return [_probe(name, fn) for name, fn in CHECKS]
