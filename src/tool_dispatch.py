"""
Maps a Claude tool_use block (name + input dict) to the actual Python
function call. Single dispatch point for all tools.

Claude Code: implement each tool module in src/tools/ and import its
functions here. The dispatch table is intentionally explicit — no
auto-discovery magic.
"""

from __future__ import annotations
import logging
from typing import Any

logger = logging.getLogger(__name__)


def dispatch_tool(name: str, inputs: dict) -> Any:
    """Execute a tool call. Returns the raw result; agent.py serializes."""
    handler = _DISPATCH.get(name)
    if handler is None:
        raise ValueError(f"Unknown tool: {name}")
    return handler(**inputs)


# ============================================================================
# Tool implementations — each module is a thin wrapper around an external API
# ============================================================================

# Telegram
from .tools.telegram import send as telegram_send

# Todoist
from .tools.todoist import (
    add_task as todoist_add_task,
    complete_task as todoist_complete_task,
    find_tasks as todoist_find_tasks,
    completion_history as todoist_completion_history,
)

# Gmail
from .tools.gmail import (
    search as gmail_search,
    get_thread as gmail_get_thread,
)

# Strava
from .tools.strava import recent_activities as strava_recent_activities

# Obsidian vault
from .tools.obsidian import (
    append_journal as obsidian_append_journal,
    read_file as obsidian_read,
    write_file as obsidian_write,
    list_dir as obsidian_list,
)

# SQLite
from .tools.sqlite_tool import (
    query as sqlite_query,
    execute as sqlite_execute,
)


_DISPATCH: dict[str, callable] = {
    "telegram_send": telegram_send,
    "todoist_add_task": todoist_add_task,
    "todoist_complete_task": todoist_complete_task,
    "todoist_find_tasks": todoist_find_tasks,
    "todoist_completion_history": todoist_completion_history,
    "gmail_search": gmail_search,
    "gmail_get_thread": gmail_get_thread,
    "strava_recent_activities": strava_recent_activities,
    "obsidian_append_journal": obsidian_append_journal,
    "obsidian_read": obsidian_read,
    "obsidian_write": obsidian_write,
    "obsidian_list": obsidian_list,
    "sqlite_query": sqlite_query,
    "sqlite_execute": sqlite_execute,
}
