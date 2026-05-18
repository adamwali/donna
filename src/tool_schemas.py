"""
Claude tool-use JSON schemas. These are the contracts the agent sees.

Each schema's `name` must match a function registered in tool_dispatch.py.
Keep descriptions tight — they consume tokens on every call.

Format reference: https://docs.claude.com/en/docs/agents-and-tools/tool-use
"""

# ============================================================================
# Telegram
# ============================================================================

TELEGRAM_SEND = {
    "name": "telegram_send",
    "description": "Send a Telegram message to Adam. Use for proactive surfaces from scheduled jobs and the heartbeat. Do NOT use as the final step of a chat reply — chat replies are returned via end_turn and sent by the webhook handler.",
    "input_schema": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Message body. Plain text or basic markdown. Keep under 4000 chars."},
        },
        "required": ["text"],
    },
}

# ============================================================================
# Todoist
# ============================================================================

TODOIST_ADD_TASK = {
    "name": "todoist_add_task",
    "description": "Add a new task to Todoist. Infer project and priority from context. Default project is Inbox if unclear.",
    "input_schema": {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "Task title."},
            "due_string": {"type": "string", "description": "Natural language due date, e.g. 'tomorrow at 3pm', 'every monday', 'next friday'. Optional."},
            "priority": {"type": "integer", "enum": [1, 2, 3, 4], "description": "1=P4 (lowest) through 4=P1 (highest). Note Todoist's inverted convention."},
            "project_name": {"type": "string", "description": "Project name to add to. Optional; defaults to Inbox."},
            "labels": {"type": "array", "items": {"type": "string"}, "description": "Optional labels."},
            "description": {"type": "string", "description": "Optional longer description / notes."},
        },
        "required": ["content"],
    },
}

TODOIST_COMPLETE_TASK = {
    "name": "todoist_complete_task",
    "description": "Mark a task complete by ID. Use this AFTER finding the task with todoist_find_tasks.",
    "input_schema": {
        "type": "object",
        "properties": {
            "task_id": {"type": "string"},
        },
        "required": ["task_id"],
    },
}

TODOIST_FIND_TASKS = {
    "name": "todoist_find_tasks",
    "description": "Search Todoist tasks by filter (Todoist filter syntax) or free text. Returns up to 20 matches.",
    "input_schema": {
        "type": "object",
        "properties": {
            "filter": {"type": "string", "description": "Todoist filter, e.g. 'today', 'overdue', '@knee-recovery', 'p1 & today'."},
            "query": {"type": "string", "description": "Free-text search; matches task content. Optional, applied after filter."},
        },
    },
}

TODOIST_COMPLETION_HISTORY = {
    "name": "todoist_completion_history",
    "description": "Get list of tasks completed within a date range. Use for physio adherence and weekly review.",
    "input_schema": {
        "type": "object",
        "properties": {
            "since": {"type": "string", "description": "ISO date, e.g. '2026-05-11'."},
            "until": {"type": "string", "description": "ISO date, inclusive. Optional; defaults to today."},
            "project_name": {"type": "string", "description": "Optional project filter."},
        },
        "required": ["since"],
    },
}

# ============================================================================
# Gmail (READ ONLY in v1 — no send, no delete)
# ============================================================================

GMAIL_SEARCH = {
    "name": "gmail_search",
    "description": "Search Adam's personal Gmail with Gmail query syntax. Returns up to 20 matches with id, sender, subject, date, snippet.",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Gmail search query, e.g. 'from:aliana newer_than:7d', 'subject:invoice', 'label:travel'."},
            "max_results": {"type": "integer", "description": "Default 20, max 50."},
        },
        "required": ["query"],
    },
}

GMAIL_GET_THREAD = {
    "name": "gmail_get_thread",
    "description": "Get the full thread of an email by message ID. Returns all messages in the thread, with sender, date, and full body.",
    "input_schema": {
        "type": "object",
        "properties": {
            "message_id": {"type": "string"},
        },
        "required": ["message_id"],
    },
}

# ============================================================================
# Strava
# ============================================================================

STRAVA_RECENT_ACTIVITIES = {
    "name": "strava_recent_activities",
    "description": "Get Adam's recent Strava activities. Use to check workouts, physio (WeightTraining), and ride volume.",
    "input_schema": {
        "type": "object",
        "properties": {
            "days_back": {"type": "integer", "description": "How many days of history. Default 7, max 90."},
            "type_filter": {"type": "string", "description": "Optional activity type, e.g. 'Ride', 'Run', 'WeightTraining'."},
        },
    },
}

# ============================================================================
# Obsidian vault (markdown files, Git-synced)
# ============================================================================

OBSIDIAN_APPEND_JOURNAL = {
    "name": "obsidian_append_journal",
    "description": "Append a timestamped entry to today's journal file. Use for meaningful interactions, decisions, new facts about Adam.",
    "input_schema": {
        "type": "object",
        "properties": {
            "content": {"type": "string", "description": "Markdown content to append. A timestamp header will be added automatically."},
        },
        "required": ["content"],
    },
}

OBSIDIAN_READ = {
    "name": "obsidian_read",
    "description": "Read the contents of a file in the vault. Paths are relative to the vault root, e.g. 'people/aliana.md' or 'projects/mba-prep.md'.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
        },
        "required": ["path"],
    },
}

OBSIDIAN_WRITE = {
    "name": "obsidian_write",
    "description": "Write or overwrite a file in the vault. Use for updating people/project files. NOT for the journal — use obsidian_append_journal. NOT for adam.md unless this is the weekly profile regen job.",
    "input_schema": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
}

OBSIDIAN_LIST = {
    "name": "obsidian_list",
    "description": "List files in a vault directory. Use to discover what people/projects files exist.",
    "input_schema": {
        "type": "object",
        "properties": {
            "directory": {"type": "string", "description": "e.g. 'people', 'projects', 'journal'. Empty string for vault root."},
        },
        "required": ["directory"],
    },
}

# ============================================================================
# SQLite (app database)
# ============================================================================

SQLITE_QUERY = {
    "name": "sqlite_query",
    "description": "Run a SELECT query against the app database. Tables: messages, heartbeat_log, physio_log, email_triage, strava_activities, api_usage. See schema in db.py.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "SELECT statement. Read-only — INSERT/UPDATE/DELETE will be rejected."},
            "params": {"type": "array", "items": {"type": "string"}, "description": "Bound parameters in order, as strings."},
        },
        "required": ["sql"],
    },
}

SQLITE_EXECUTE = {
    "name": "sqlite_execute",
    "description": "Run an INSERT, UPDATE, or DELETE against the app database. Use sparingly — most writes happen in capability code, not via the agent.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string"},
            "params": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["sql"],
    },
}

# ============================================================================
# Web search (uses Anthropic's web_search tool — set in agent.py)
# ============================================================================
# Not defined here — added at agent.py level via:
#   tools = [..., {"type": "web_search_20250305", "name": "web_search"}]

# ============================================================================
# Registries
# ============================================================================

# Chat tools — what the agent sees when replying to a Telegram message.
# TELEGRAM_SEND is intentionally absent: the reply is already returned via
# end_turn and sent by the webhook handler. Letting the agent also call
# telegram_send mid-loop would cause duplicate sends.
ALL_CUSTOM_TOOLS = [
    TODOIST_ADD_TASK,
    TODOIST_COMPLETE_TASK,
    TODOIST_FIND_TASKS,
    TODOIST_COMPLETION_HISTORY,
    GMAIL_SEARCH,
    GMAIL_GET_THREAD,
    STRAVA_RECENT_ACTIVITIES,
    OBSIDIAN_APPEND_JOURNAL,
    OBSIDIAN_READ,
    OBSIDIAN_WRITE,
    OBSIDIAN_LIST,
    SQLITE_QUERY,
    SQLITE_EXECUTE,
]

# Tools restricted by capability — heartbeat is a JSON decision call with
# no tools at all in v1. Defined here for future use.
HEARTBEAT_TOOLS = [
    TODOIST_FIND_TASKS,
    GMAIL_SEARCH,
    STRAVA_RECENT_ACTIVITIES,
    SQLITE_QUERY,
]

# Read-only tools for safe exploration
READ_ONLY_TOOLS = [
    TODOIST_FIND_TASKS,
    TODOIST_COMPLETION_HISTORY,
    GMAIL_SEARCH,
    GMAIL_GET_THREAD,
    STRAVA_RECENT_ACTIVITIES,
    OBSIDIAN_READ,
    OBSIDIAN_LIST,
    SQLITE_QUERY,
]
