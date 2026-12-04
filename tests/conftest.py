"""Pytest fixtures creating a deterministic synthetic Git repository."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest


def _git(repo: Path, args: list[str], author_name: str = "Alice", author_email: str = "alice@example.com") -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": author_name,
        "GIT_AUTHOR_EMAIL": author_email,
        "GIT_COMMITTER_NAME": author_name,
        "GIT_COMMITTER_EMAIL": author_email,
        "GIT_TERMINAL_PROMPT": "0",
    }
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


@pytest.fixture()
def sample_repo(tmp_path: Path) -> Path:
    """Create a realistic multi-author Git repo with hotspots, coupled files, lockfiles, and pickaxe targets."""
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    _git(repo, ["init", "-b", "main"])

    # Commit 1: Initial auth + billing + huge noisy lockfile
    (repo / "src" / "auth").mkdir(parents=True)
    (repo / "src" / "billing").mkdir(parents=True)
    (repo / "src" / "auth" / "login.py").write_text(
        "LEGACY_AUTH_V1 = True\ndef login(user):\n    return bool(user)\n"
    )
    (repo / "src" / "auth" / "session.py").write_text(
        "def create_session(user):\n    return {'user': user}\n"
    )
    (repo / "src" / "billing" / "charge.py").write_text(
        "def charge_card(amount):\n    if amount <= 0:\n        raise ValueError('bad amount')\n    return True\n"
    )
    (repo / "package-lock.json").write_text("\n".join(f'"dep_{i}": "1.0.0",' for i in range(400)))
    _git(repo, ["add", "."])
    _git(repo, ["commit", "-m", "Initial auth and billing setup"], author_name="Alice")

    # Commits 2, 3, 4: Alice repeatedly edits login.py + session.py together (coupled + hotspot + silo)
    for idx in range(1, 4):
        (repo / "src" / "auth" / "login.py").write_text(
            f"LEGACY_AUTH_V1 = True\ndef login(user):\n    # Harden token check v{idx}\n    return bool(user and len(user) > {idx})\n"
        )
        (repo / "src" / "auth" / "session.py").write_text(
            f"def create_session(user):\n    # Sync session schema v{idx}\n    return {{'user': user, 'version': {idx}}}\n"
        )
        (repo / "package-lock.json").write_text(
            "\n".join(f'"dep_{i}": "1.0.{idx}",' for i in range(400))
        )
        _git(repo, ["add", "."])
        _git(repo, ["commit", "-m", f"Tighten auth token validation round {idx}"], author_name="Alice")

    # Commit 5: Alice removes LEGACY_AUTH_V1 (great target for git pickaxe -S)
    (repo / "src" / "auth" / "login.py").write_text(
        "def login(user):\n    # Dropped v1 flag after migration\n    return bool(user and len(user) > 3)\n"
    )
    _git(repo, ["add", "."])
    _git(repo, ["commit", "-m", "Remove deprecated v1 auth flag after mobile cutover"], author_name="Alice")

    # Commits 6 & 7: Bob and Carol collaborate on billing/charge.py (bus_factor = 2, line history target)
    (repo / "src" / "billing" / "charge.py").write_text(
        "import time\n\ndef charge_card(amount):\n    if amount <= 0:\n        raise ValueError('bad amount')\n    time.sleep(0.05)  # Wait for Stripe webhook race condition\n    return True\n"
    )
    _git(repo, ["add", "."])
    _git(
        repo,
        ["commit", "-m", "Add 50ms backoff to fix Stripe webhook race condition"],
        author_name="Bob",
        author_email="bob@example.com",
    )

    (repo / "src" / "billing" / "charge.py").write_text(
        "import time\n\ndef charge_card(amount, currency='USD'):\n    if amount <= 0:\n        raise ValueError('bad amount')\n    time.sleep(0.05)  # Wait for Stripe webhook race condition\n    return {'ok': True, 'currency': currency}\n"
    )
    _git(repo, ["add", "."])
    _git(
        repo,
        ["commit", "-m", "Support multi-currency response in charge_card"],
        author_name="Carol",
        author_email="carol@example.com",
    )

    # Commit 8: Mega bulk commit (>30 files) that should be skipped by coupling detector
    bulk_dir = repo / "bulk"
    bulk_dir.mkdir()
    for i in range(35):
        (bulk_dir / f"gen_{i:02d}.py").write_text(f"VAL = {i}\n")
    _git(repo, ["add", "."])
    _git(repo, ["commit", "-m", "Codegen bulk sweep of 35 files"], author_name="Bot")

    return repo
