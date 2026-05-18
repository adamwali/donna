"""
Tool-level wrappers over the vault. Thin by design — the heavy lifting
lives in VaultManager.
"""

from __future__ import annotations

from functools import lru_cache

from ..config import settings
from ..vault import VaultManager


@lru_cache(maxsize=1)
def _vault() -> VaultManager:
    return VaultManager(settings.vault_path)


def append_journal(content: str) -> dict:
    path = _vault().append_journal(content)
    return {"ok": True, "path": str(path.relative_to(_vault().path))}


def read_file(path: str) -> str:
    return _vault().read_file(path)


def write_file(path: str, content: str) -> dict:
    p = _vault().write_file(path, content)
    return {"ok": True, "path": str(p.relative_to(_vault().path))}


def list_dir(directory: str) -> list[str]:
    return _vault().list_dir(directory)
