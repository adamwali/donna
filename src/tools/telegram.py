"""
Telegram message sending.

We talk to the Bot API directly with httpx — no SDK needed for a single
endpoint. parse_mode is Markdown; the agent occasionally produces text
Telegram can't parse, so we fall back to plain on 400.
"""

from __future__ import annotations

import logging

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

MAX_LEN = 4000  # Telegram's hard limit is 4096; leave headroom


def send(text: str) -> dict:
    """Send a Telegram message to Adam. Returns {"ok": bool, "message_id": int|None}."""
    if not text:
        return {"ok": False, "error": "empty_text"}

    body = text[:MAX_LEN]
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"

    # First attempt with Markdown
    payload = {
        "chat_id": settings.telegram_chat_id,
        "text": body,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }
    try:
        r = httpx.post(url, json=payload, timeout=10.0)
        if r.status_code == 400:
            # Likely a Markdown parse error — retry plain
            logger.warning(f"telegram 400, retrying plain: {r.text[:200]}")
            payload.pop("parse_mode", None)
            r = httpx.post(url, json=payload, timeout=10.0)
        r.raise_for_status()
        data = r.json()
        return {"ok": True, "message_id": data.get("result", {}).get("message_id")}
    except httpx.HTTPError as e:
        logger.exception(f"telegram send failed: {e}")
        return {"ok": False, "error": str(e)}
