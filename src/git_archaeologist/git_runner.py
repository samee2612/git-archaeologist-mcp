"""Read-only, lock-free Git subprocess runner."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess


class GitArchaeologistError(Exception):
    """Raised when repository validation or a read-only git command fails."""


GIT_READONLY_ENV = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
    "LC_ALL": "C.UTF-8",
}


def run_git(repo_path: Path, args: list[str], timeout: float = 15.0) -> str:
    """Run a read-only git command inside repo_path and return stdout."""
    cmd = ["git", "--no-pager", "-C", str(repo_path), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env={**os.environ, **GIT_READONLY_ENV},
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise GitArchaeologistError(f"Git command timed out after {timeout}s") from exc
    except OSError as exc:
        raise GitArchaeologistError(f"Failed to execute git: {exc}") from exc

    if proc.returncode != 0:
        raise GitArchaeologistError(proc.stderr.strip() or f"git exited with code {proc.returncode}")

    return proc.stdout


def resolve_repo_path(repo_path: str | None = None) -> Path:
    """Resolve and validate a local Git repository root directory."""
    raw = (repo_path or "").strip() or os.environ.get("DEFAULT_REPO_PATH", "").strip()
    if not raw:
        raise GitArchaeologistError(
            "No repo_path provided and DEFAULT_REPO_PATH is not set."
        )

    candidate = Path(raw).expanduser().resolve()
    if not candidate.exists():
        raise GitArchaeologistError(f"Path does not exist: {candidate}")
    if candidate.is_file():
        candidate = candidate.parent

    toplevel = run_git(candidate, ["rev-parse", "--show-toplevel"]).strip()
    return Path(toplevel).resolve()


def validate_relative_path(path_value: str) -> str:
    """Normalize a repo-relative path and reject flag injection or '..' traversal."""
    cleaned = path_value.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.strip("/")
    if not cleaned:
        return ""
    if cleaned.startswith("-"):
        raise GitArchaeologistError(f"Invalid path '{path_value}': must not start with '-'.")
    if ".." in Path(cleaned).parts:
        raise GitArchaeologistError(f"Invalid path '{path_value}': '..' traversal is not allowed.")
    return cleaned
