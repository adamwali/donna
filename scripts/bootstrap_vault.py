"""
One-time vault bootstrap. Run after filling .env.

Reads a claude.ai memory dump from a file path (or stdin), asks Opus to
organize it into adam.md + people/*.md + projects/*.md, writes them into
the vault, commits, and pushes.

Usage:
    python scripts/bootstrap_vault.py path/to/dump.txt
  or:
    cat dump.txt | python scripts/bootstrap_vault.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from anthropic import Anthropic

from src.config import settings
from src.vault import VaultManager

INSTRUCTION = """You are organizing a memory dump from claude.ai into a structured vault.

Read the dump below. Produce a JSON object with these keys:
- "adam_md": the contents of adam.md (1-2 pages, dense, current state). Follow the
  section structure: Identity / What he's working on right now / Recent context /
  How he wants to be treated / Constraints + commitments / Things to never forget.
- "people": object of {filename: content}, e.g. {"aliana.md": "...", "parents.md": "..."}
- "projects": object of {filename: content}, e.g. {"mba-prep.md": "...", "knee-recovery.md": "..."}

Be exhaustive — every meaningful person and project gets its own file. Filenames are
lowercase-kebab-case with .md extension.

Dump:

{dump}

Output JSON only, no preamble, no code fence."""


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return text


def main() -> int:
    if len(sys.argv) > 1:
        dump = Path(sys.argv[1]).read_text()
    else:
        print("Paste the memory dump, then press Ctrl-D:", file=sys.stderr)
        dump = sys.stdin.read()

    if not dump.strip():
        print("Empty dump, nothing to do.", file=sys.stderr)
        return 1

    print(f"Sending {len(dump)} chars to Opus for organization...", file=sys.stderr)
    client = Anthropic()
    resp = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=16000,
        messages=[{"role": "user", "content": INSTRUCTION.format(dump=dump)}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text")

    try:
        data = json.loads(_strip_fences(text))
    except json.JSONDecodeError as e:
        print(f"Opus did not return clean JSON: {e}", file=sys.stderr)
        print(text[:2000], file=sys.stderr)
        return 2

    vault = VaultManager(settings.vault_path)
    vault.ensure_initialized()

    vault.write_file("adam.md", data["adam_md"])
    for fname, content in (data.get("people") or {}).items():
        safe = re.sub(r"[^a-z0-9._-]", "-", fname.lower())
        vault.write_file(f"people/{safe}", content)
    for fname, content in (data.get("projects") or {}).items():
        safe = re.sub(r"[^a-z0-9._-]", "-", fname.lower())
        vault.write_file(f"projects/{safe}", content)

    vault.commit_and_push_if_dirty()
    print(
        f"Bootstrap complete — wrote adam.md, "
        f"{len(data.get('people') or {})} people, "
        f"{len(data.get('projects') or {})} projects.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
