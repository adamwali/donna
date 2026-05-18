"""
Todoist REST + Sync API client.

We use httpx against the public REST v2 endpoints (and the Sync API for
completed-item history). The official todoist-api-python SDK is fine but
its surface changes across minor versions; calling REST directly is more
stable.

Functions return plain JSON-serializable dicts so they can drop straight
into a Claude tool_result.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import httpx

from ..config import settings

logger = logging.getLogger(__name__)

REST = "https://api.todoist.com/rest/v2"
SYNC = "https://api.todoist.com/sync/v9"

# Cache the project list — find_tasks runs often and we don't need
# a network roundtrip every time to resolve "MBA prep" -> id.
_PROJECT_CACHE: dict = {"projects": [], "expires_at": 0.0}
_CACHE_TTL = 300  # 5 min


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.todoist_api_token}"}


def _projects() -> list[dict]:
    now = time.time()
    if _PROJECT_CACHE["projects"] and _PROJECT_CACHE["expires_at"] > now:
        return _PROJECT_CACHE["projects"]
    r = httpx.get(f"{REST}/projects", headers=_headers(), timeout=15.0)
    r.raise_for_status()
    projects = r.json()
    _PROJECT_CACHE["projects"] = projects
    _PROJECT_CACHE["expires_at"] = now + _CACHE_TTL
    return projects


def _resolve_project(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    target = name.strip().lower()
    for p in _projects():
        if p["name"].lower() == target:
            return p["id"]
    # Soft match — first project containing the substring
    for p in _projects():
        if target in p["name"].lower():
            return p["id"]
    return None


def _project_name(project_id: str) -> str:
    for p in _projects():
        if str(p["id"]) == str(project_id):
            return p["name"]
    return ""


def _trim_task(task: dict) -> dict:
    """Shape a Todoist task for the agent — drop fields it doesn't need."""
    return {
        "id": task.get("id"),
        "content": task.get("content"),
        "description": task.get("description") or "",
        "project_id": task.get("project_id"),
        "project_name": _project_name(task.get("project_id")) if task.get("project_id") else "",
        "labels": task.get("labels") or [],
        "priority": task.get("priority"),
        "due": (task.get("due") or {}).get("string"),
        "due_date": (task.get("due") or {}).get("date"),
        "is_completed": task.get("is_completed", False),
        "url": task.get("url"),
    }


# ----------------------------------------------------------------------
# Public tool surface
# ----------------------------------------------------------------------


def add_task(
    content: str,
    due_string: Optional[str] = None,
    priority: Optional[int] = None,
    project_name: Optional[str] = None,
    labels: Optional[list[str]] = None,
    description: Optional[str] = None,
) -> dict:
    """Create a task. Returns the created task as a dict."""
    body: dict = {"content": content}
    if due_string:
        body["due_string"] = due_string
    if priority:
        body["priority"] = int(priority)
    if labels:
        body["labels"] = labels
    if description:
        body["description"] = description
    if project_name:
        pid = _resolve_project(project_name)
        if pid:
            body["project_id"] = pid

    r = httpx.post(f"{REST}/tasks", headers=_headers(), json=body, timeout=15.0)
    r.raise_for_status()
    return _trim_task(r.json())


def complete_task(task_id: str) -> dict:
    """Close a task by ID."""
    r = httpx.post(
        f"{REST}/tasks/{task_id}/close", headers=_headers(), timeout=15.0
    )
    r.raise_for_status()
    return {"ok": True, "id": task_id}


def find_tasks(
    filter: Optional[str] = None,
    query: Optional[str] = None,
) -> list[dict]:
    """Search active tasks. Returns up to 20 trimmed tasks."""
    params = {}
    if filter:
        params["filter"] = filter
    r = httpx.get(
        f"{REST}/tasks", headers=_headers(), params=params, timeout=15.0
    )
    r.raise_for_status()
    tasks = r.json()
    if query:
        q = query.lower()
        tasks = [t for t in tasks if q in (t.get("content") or "").lower()]
    return [_trim_task(t) for t in tasks[:20]]


def completion_history(
    since: str,
    until: Optional[str] = None,
    project_name: Optional[str] = None,
) -> list[dict]:
    """Tasks completed between `since` and `until` (ISO date strings)."""
    params = {"since": f"{since}T00:00:00", "limit": 200}
    if until:
        params["until"] = f"{until}T23:59:59"
    if project_name:
        pid = _resolve_project(project_name)
        if pid:
            params["project_id"] = pid

    r = httpx.get(
        f"{SYNC}/completed/get_all",
        headers=_headers(),
        params=params,
        timeout=20.0,
    )
    r.raise_for_status()
    items = r.json().get("items", [])
    return [
        {
            "id": it.get("task_id"),
            "content": it.get("content"),
            "completed_at": it.get("completed_at"),
            "project_id": it.get("project_id"),
            "project_name": _project_name(it.get("project_id")),
        }
        for it in items
    ]
