"""
Nightly extraction at 11pm.

Reads today's journal, runs Opus, writes proposed updates to people/ and
projects/ files into a `proposals/<date>.json` file. We don't apply
updates directly in v1 — Adam reviews them in tomorrow's morning brief
and approves via chat.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from ..agent import run_agent
from ..config import settings
from ..prompts import NIGHTLY_EXTRACTION_PROMPT
from ..tools import obsidian as obsidian_tool
from ..vault import VaultManager

logger = logging.getLogger(__name__)
TORONTO = ZoneInfo("America/Toronto")


def _current_files_summary(vault: VaultManager) -> str:
    out: list[str] = []
    for sub in ("people", "projects"):
        names = vault.list_dir(sub)
        if names:
            out.append(f"{sub}/: {', '.join(names)}")
    return "\n".join(out) or "(empty)"


def run_nightly_extraction() -> None:
    now = datetime.now(TORONTO)
    today_iso = now.date().isoformat()
    vault = VaultManager(settings.vault_path)

    try:
        journal = vault.read_file(f"journal/{today_iso}.md")
    except FileNotFoundError:
        logger.info(f"nightly_extraction: no journal for {today_iso}, skipping")
        return

    prompt = NIGHTLY_EXTRACTION_PROMPT.format(
        journal_today=journal,
        current_files_summary=_current_files_summary(vault),
    )

    try:
        result = run_agent(
            user_message=prompt,
            system_prompt=(
                "You are extracting structured updates from a daily journal. "
                "Output valid JSON only, no preamble."
            ),
            tools=[],
            model="claude-opus-4-7",
            max_tokens=4000,
            capability="nightly_extraction",
        )
        data = json.loads(_strip_fences(result.final_text))
    except Exception as e:
        logger.exception(f"nightly_extraction failed: {e}")
        return

    # Write proposals/<date>.json for manual review
    obsidian_tool.write_file(
        f"proposals/{today_iso}.json",
        json.dumps(data, indent=2),
    )
    logger.info(
        f"nightly_extraction proposed: "
        f"{len(data.get('profile_additions', []))} profile, "
        f"{len(data.get('people_updates', []))} people, "
        f"{len(data.get('project_updates', []))} project, "
        f"{len(data.get('new_files', []))} new"
    )


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        # Drop leading ```json or ``` and trailing ```
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text
