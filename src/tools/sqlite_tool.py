"""
SELECT / EXECUTE wrappers around the app database. Hard-gated so the
agent can't blow up tables with a stray SQL string.

`query()` runs SELECT (and pragma SELECTs) and returns row dicts.
`execute()` runs INSERT / UPDATE / DELETE and returns rowcount.
"""

from __future__ import annotations

import re
from typing import Optional

from ..db import get_conn

_SELECT_RE = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)
_WRITE_RE = re.compile(r"^\s*(INSERT|UPDATE|DELETE)\b", re.IGNORECASE)


def query(sql: str, params: Optional[list] = None) -> list[dict]:
    """Run a read-only SELECT. Anything else is rejected."""
    if not _SELECT_RE.match(sql):
        raise ValueError("query() only accepts SELECT / WITH statements")
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params or [])).fetchall()
        return [dict(r) for r in rows]


def execute(sql: str, params: Optional[list] = None) -> dict:
    """Run a write statement. Returns {"rowcount": n, "lastrowid": id}."""
    if not _WRITE_RE.match(sql):
        raise ValueError("execute() only accepts INSERT / UPDATE / DELETE statements")
    with get_conn() as conn:
        cur = conn.execute(sql, tuple(params or []))
        return {"rowcount": cur.rowcount, "lastrowid": cur.lastrowid}
