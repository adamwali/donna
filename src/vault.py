"""
Markdown vault read/write + Git sync.

The vault lives at settings.vault_path. On first run we copy vault_template
into that directory and `git init`. Every meaningful write happens through
this class; commit_and_push_if_dirty() runs on a 60s schedule (see
scheduler.py) so a flurry of writes coalesces into one push.

Paths are always relative to the vault root. Anything containing `..` is
rejected to prevent escape via tool input.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from git import GitCommandError, Repo

from .config import settings

logger = logging.getLogger(__name__)

TORONTO = ZoneInfo("America/Toronto")
TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "vault_template"


class VaultManager:
    def __init__(self, vault_path: Path | str):
        self.path = Path(vault_path).resolve()

    # ------------------------------------------------------------------
    # Init / git
    # ------------------------------------------------------------------

    def ensure_initialized(self) -> None:
        """Copy template into vault_path if missing, then init Git."""
        if not self.path.exists():
            logger.info(f"Initializing vault at {self.path} from template")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(TEMPLATE_DIR, self.path)

        # Idempotent git init
        if not (self.path / ".git").exists():
            repo = Repo.init(self.path)
            with repo.config_writer() as cw:
                cw.set_value("user", "name", settings.vault_git_user_name)
                cw.set_value("user", "email", settings.vault_git_user_email)
            try:
                repo.git.checkout("-B", "main")
            except GitCommandError:
                pass
            repo.git.add(A=True)
            if repo.is_dirty(untracked_files=True):
                repo.index.commit("initial vault")

    def ensure_remote(self, remote_url: str) -> None:
        """Configure 'origin' remote and try to pull. Swallow errors on first push."""
        if not remote_url:
            return
        repo = Repo(self.path)
        try:
            origin = repo.remote("origin")
            if origin.url != remote_url:
                origin.set_url(remote_url)
        except ValueError:
            repo.create_remote("origin", remote_url)

        try:
            repo.git.fetch("origin", "main")
            repo.git.pull("--rebase", "origin", "main")
            logger.info("Vault pulled from origin/main")
        except GitCommandError as e:
            # Empty remote, or first time — that's fine
            logger.info(f"Vault pull skipped: {e}")

    # ------------------------------------------------------------------
    # File ops
    # ------------------------------------------------------------------

    def _resolve(self, rel_path: str) -> Path:
        if ".." in Path(rel_path).parts:
            raise ValueError(f"Refusing path traversal: {rel_path}")
        target = (self.path / rel_path).resolve()
        if not str(target).startswith(str(self.path)):
            raise ValueError(f"Path escapes vault: {rel_path}")
        return target

    def append_journal(self, content: str) -> Path:
        """Append a timestamped block to today's journal file (Toronto time)."""
        now = datetime.now(TORONTO)
        fname = f"journal/{now.date().isoformat()}.md"
        target = self._resolve(fname)
        target.parent.mkdir(parents=True, exist_ok=True)

        block = f"\n## {now.strftime('%H:%M')}\n\n{content.strip()}\n"
        if not target.exists():
            header = f"# Journal — {now.date().isoformat()}\n"
            target.write_text(header + block)
        else:
            with target.open("a") as f:
                f.write(block)
        return target

    def read_file(self, rel_path: str) -> str:
        target = self._resolve(rel_path)
        if not target.exists():
            raise FileNotFoundError(rel_path)
        return target.read_text()

    def write_file(self, rel_path: str, content: str) -> Path:
        target = self._resolve(rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        return target

    def list_dir(self, rel_path: str) -> list[str]:
        target = self._resolve(rel_path) if rel_path else self.path
        if not target.exists() or not target.is_dir():
            return []
        return sorted(p.name for p in target.iterdir() if not p.name.startswith("."))

    def file_mtime(self, rel_path: str) -> datetime | None:
        target = self._resolve(rel_path)
        if not target.exists():
            return None
        return datetime.fromtimestamp(target.stat().st_mtime, tz=TORONTO)

    # ------------------------------------------------------------------
    # Git sync
    # ------------------------------------------------------------------

    def commit_and_push_if_dirty(self) -> None:
        """Stage everything; commit + push if there are changes. Best effort."""
        try:
            repo = Repo(self.path)
        except Exception as e:
            logger.warning(f"vault git open failed: {e}")
            return

        try:
            repo.git.add(A=True)
            if not repo.is_dirty(untracked_files=True):
                return
            ts = datetime.now(TORONTO).isoformat(timespec="seconds")
            repo.index.commit(f"auto: {ts}")
            logger.info(f"vault committed at {ts}")
        except Exception as e:
            logger.exception(f"vault commit failed: {e}")
            return

        if not settings.vault_git_remote:
            return
        try:
            repo.git.push("origin", "main")
            logger.info("vault pushed to origin/main")
        except GitCommandError as e:
            logger.warning(f"vault push failed (will retry next tick): {e}")
