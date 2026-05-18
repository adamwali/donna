"""
Nightly inbox triage.

Walks unread mail since yesterday 7am, runs Haiku to classify each into
action / fyi / receipt / reservation / newsletter / vip / spam, and
upserts the decision into email_triage. The morning brief reads this
table — no LLM runs in the brief path.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from anthropic import Anthropic

from ..db import get_conn, log_api_usage, upsert_email_triage
from ..prompts import INBOX_TRIAGE_PROMPT
from ..tools import gmail as gmail_tool

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")

PRICING = {"claude-haiku-4-5": (1.0 / 1_000_000, 5.0 / 1_000_000)}


def _already_triaged(msg_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM email_triage WHERE gmail_msg_id = ?", (msg_id,)
        ).fetchone()
        return row is not None


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    return json.loads(text)


def _classify_one(client: Anthropic, msg: dict, body: str) -> dict | None:
    prompt = INBOX_TRIAGE_PROMPT.format(
        sender=msg.get("from") or "",
        subject=msg.get("subject") or "",
        date=msg.get("date") or "",
        body=(body or msg.get("snippet") or "")[:1500],
    )
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        cost = (
            resp.usage.input_tokens * PRICING["claude-haiku-4-5"][0]
            + resp.usage.output_tokens * PRICING["claude-haiku-4-5"][1]
        )
        log_api_usage(
            capability="inbox_triage",
            model="claude-haiku-4-5",
            tokens_input=resp.usage.input_tokens,
            tokens_output=resp.usage.output_tokens,
            cost_usd=cost,
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        return _extract_json(text)
    except Exception as e:
        logger.warning(f"triage classify failed for {msg.get('id')}: {e}")
        return None


def run_inbox_triage() -> None:
    """Classify all unread mail since yesterday 7am Toronto."""
    cutoff = (datetime.now(TORONTO) - timedelta(hours=24)).replace(
        hour=7, minute=0, second=0, microsecond=0
    )
    try:
        msgs = gmail_tool.list_unread_since(
            cutoff.isoformat(), max_results=50
        )
    except Exception as e:
        logger.exception(f"inbox_triage gmail fetch failed: {e}")
        return

    if not msgs:
        logger.info("inbox_triage: no new mail")
        return

    client = Anthropic()
    classified = 0
    for msg in msgs:
        if _already_triaged(msg["id"]):
            continue

        # Fetch body only if the snippet looks insufficient
        body = msg.get("snippet") or ""
        if len(body) < 200:
            try:
                thread = gmail_tool.get_thread(msg["id"])
                for m in thread.get("messages", []):
                    if m["id"] == msg["id"]:
                        body = m.get("body") or body
                        break
            except Exception:
                pass

        decision = _classify_one(client, msg, body)
        if not decision:
            continue
        upsert_email_triage(
            msg_id=msg["id"],
            sender=msg.get("from") or "",
            subject=msg.get("subject") or "",
            category=decision.get("category", "fyi"),
            needs_reply=bool(decision.get("needs_reply")),
            reasoning=decision.get("reasoning", ""),
            vip_reason=decision.get("vip_reason"),
        )
        classified += 1
    logger.info(f"inbox_triage classified {classified} of {len(msgs)}")
