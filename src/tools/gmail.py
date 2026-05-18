"""
Gmail read-only client.

Credentials are reconstructed every call from the refresh token in env.
For v1 we do not store an on-disk token cache — refresh adds <300ms and
keeps the server stateless.

We use format=metadata for list (cheap) and format=full only when the
agent asks for a thread (rare).
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Optional

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from ..config import settings

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _service():
    creds = Credentials(
        token=None,
        refresh_token=settings.gmail_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.gmail_client_id,
        client_secret=settings.gmail_client_secret,
        scopes=SCOPES,
    )
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def search(query: str, max_results: int = 20) -> list[dict]:
    """List messages matching a Gmail query."""
    svc = _service()
    res = (
        svc.users()
        .messages()
        .list(userId="me", q=query, maxResults=min(max_results, 50))
        .execute()
    )
    out: list[dict] = []
    for m in res.get("messages", []):
        msg = (
            svc.users()
            .messages()
            .get(
                userId="me",
                id=m["id"],
                format="metadata",
                metadataHeaders=["From", "Subject", "Date", "To"],
            )
            .execute()
        )
        headers = {
            h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])
        }
        out.append(
            {
                "id": msg["id"],
                "threadId": msg.get("threadId"),
                "from": headers.get("From"),
                "to": headers.get("To"),
                "subject": headers.get("Subject"),
                "date": headers.get("Date"),
                "snippet": msg.get("snippet"),
                "labelIds": msg.get("labelIds", []),
            }
        )
    return out


def get_thread(message_id: str) -> dict:
    """Return the full thread containing `message_id`, with decoded bodies."""
    svc = _service()
    msg = (
        svc.users()
        .messages()
        .get(userId="me", id=message_id, format="full")
        .execute()
    )
    thread_id = msg["threadId"]
    thread = (
        svc.users()
        .threads()
        .get(userId="me", id=thread_id, format="full")
        .execute()
    )

    messages = []
    for m in thread.get("messages", []):
        headers = {
            h["name"]: h["value"] for h in m.get("payload", {}).get("headers", [])
        }
        body = _extract_body(m.get("payload", {}))
        messages.append(
            {
                "id": m["id"],
                "from": headers.get("From"),
                "to": headers.get("To"),
                "date": headers.get("Date"),
                "subject": headers.get("Subject"),
                "body": body[:8000],  # safety cap
            }
        )
    return {"thread_id": thread_id, "messages": messages}


# ----------------------------------------------------------------------
# Body extraction
# ----------------------------------------------------------------------

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _extract_body(payload: dict) -> str:
    """Walk MIME parts, prefer text/plain, fall back to stripped text/html."""
    plain = _find_part(payload, "text/plain")
    if plain:
        return _decode(plain)
    html = _find_part(payload, "text/html")
    if html:
        return _HTML_TAG_RE.sub("", _decode(html))
    return ""


def _find_part(part: dict, mime: str) -> Optional[dict]:
    if part.get("mimeType") == mime and (part.get("body") or {}).get("data"):
        return part
    for sub in part.get("parts", []) or []:
        found = _find_part(sub, mime)
        if found:
            return found
    return None


def _decode(part: dict) -> str:
    data = part.get("body", {}).get("data", "")
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
    except Exception as e:
        logger.warning(f"gmail body decode failed: {e}")
        return ""


def list_unread_since(after_iso: str, max_results: int = 50) -> list[dict]:
    """Helper for inbox_triage — unread mail since the given ISO timestamp.

    Gmail's `after:` operator takes Unix timestamp or YYYY/MM/DD.
    """
    from datetime import datetime

    try:
        dt = datetime.fromisoformat(after_iso.replace("Z", "+00:00"))
        after = int(dt.timestamp())
    except ValueError:
        after = int(datetime.fromisoformat(after_iso).timestamp())
    return search(f"is:unread after:{after}", max_results=max_results)
