"""Pure Git history analysis algorithms (offline & read-only)."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
import math
from pathlib import Path
from typing import Any

from git_archaeologist.git_runner import (
    GitArchaeologistError,
    run_git,
    validate_relative_path,
)

COMMIT_MARKER = "__COMMIT__|"

NOISE_FILENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "uv.lock",
        "poetry.lock",
        "Pipfile.lock",
        "Cargo.lock",
        "Gemfile.lock",
        "composer.lock",
        "go.sum",
        "Podfile.lock",
    }
)
NOISE_SUFFIXES = (".min.js", ".min.css", ".map", ".snap", ".lock")


def is_noise_file(file_path: str) -> bool:
    """Return True if file_path is a lockfile or minified bundle."""
    name = Path(file_path).name
    return name in NOISE_FILENAMES or name.lower().endswith(NOISE_SUFFIXES)


def compute_hotspots(
    repo_root: Path,
    since_days: int = 90,
    top_n: int = 10,
    path_prefix: str = "",
    include_lockfiles: bool = False,
) -> dict[str, Any]:
    """Rank files by commit frequency weighted by log-scaled line churn."""
    since_days = max(1, min(since_days, 3650))
    top_n = max(1, min(top_n, 50))
    rel_prefix = validate_relative_path(path_prefix)

    args = [
        "log",
        f"--since={since_days}.days",
        "--no-renames",
        "--numstat",
        "--date=short",
        f"--format={COMMIT_MARKER}%H|%ad|%an",
    ]
    if rel_prefix:
        args.extend(["--", rel_prefix])

    raw = run_git(repo_root, args)

    commits_per_file: Counter[str] = Counter()
    added_per_file: Counter[str] = Counter()
    deleted_per_file: Counter[str] = Counter()
    last_modified: dict[str, str] = {}
    authors_per_file: dict[str, Counter[str]] = defaultdict(Counter)

    current_date = ""
    current_author = ""
    seen_in_commit: set[str] = set()
    commits_scanned = 0

    for line in raw.splitlines():
        if line.startswith(COMMIT_MARKER):
            parts = line[len(COMMIT_MARKER) :].split("|", 2)
            if len(parts) == 3:
                _, current_date, current_author = parts
                commits_scanned += 1
                seen_in_commit = set()
            continue

        if "\t" not in line:
            continue
        cols = line.split("\t", 2)
        if len(cols) != 3:
            continue

        add_str, del_str, file_path = cols
        if not include_lockfiles and is_noise_file(file_path):
            continue
        if not (repo_root / file_path).exists():
            continue

        added = int(add_str) if add_str.isdigit() else 0
        deleted = int(del_str) if del_str.isdigit() else 0

        if file_path not in seen_in_commit:
            commits_per_file[file_path] += 1
            authors_per_file[file_path][current_author] += 1
            seen_in_commit.add(file_path)

        added_per_file[file_path] += added
        deleted_per_file[file_path] += deleted
        last_modified.setdefault(file_path, current_date)

    results = []
    for file_path, count in commits_per_file.items():
        churn = added_per_file[file_path] + deleted_per_file[file_path]
        score = round(count * math.log1p(max(1, churn)), 2)
        author_counts = authors_per_file[file_path]
        top_author, top_count = author_counts.most_common(1)[0]
        results.append(
            {
                "file": file_path,
                "hotspot_score": score,
                "commits": count,
                "lines_added": added_per_file[file_path],
                "lines_deleted": deleted_per_file[file_path],
                "distinct_authors": len(author_counts),
                "top_author": f"{top_author} ({top_count})",
                "last_modified": last_modified.get(file_path, ""),
            }
        )

    results.sort(key=lambda r: (r["hotspot_score"], r["commits"]), reverse=True)
    return {
        "repo": str(repo_root),
        "since_days": since_days,
        "path_prefix": rel_prefix or "(entire repo)",
        "commits_scanned": commits_scanned,
        "hotspots": results[:top_n],
    }


def compute_coupled_files(
    repo_root: Path,
    target_file: str = "",
    min_shared_commits: int = 2,
    max_changeset_size: int = 30,
    since_days: int = 180,
    top_n: int = 10,
) -> dict[str, Any]:
    """Find files that frequently change together in the same commit."""
    since_days = max(1, min(since_days, 3650))
    min_shared_commits = max(1, min_shared_commits)
    top_n = max(1, min(top_n, 50))
    norm_target = validate_relative_path(target_file)

    raw = run_git(
        repo_root,
        ["log", f"--since={since_days}.days", "--no-renames", "--name-only", f"--format={COMMIT_MARKER}%H"],
    )

    commits: list[list[str]] = []
    current: set[str] = set()
    started = False
    for line in raw.splitlines():
        if line.startswith(COMMIT_MARKER):
            if started and current:
                commits.append(sorted(current))
            current = set()
            started = True
        elif line.strip() and not is_noise_file(line.strip()):
            current.add(line.strip())
    if started and current:
        commits.append(sorted(current))

    file_commits: Counter[str] = Counter()
    pair_commits: Counter[tuple[str, str]] = Counter()
    skipped_large_commits = 0
    analyzed_commits = 0

    for files in commits:
        if len(files) > max_changeset_size:
            skipped_large_commits += 1
            continue
        analyzed_commits += 1
        for f in files:
            file_commits[f] += 1
        if len(files) < 2:
            continue

        if norm_target:
            if norm_target in files:
                for other in files:
                    if other != norm_target:
                        pair_commits[(norm_target, other)] += 1
        else:
            for a, b in combinations(files, 2):
                pair_commits[(a, b)] += 1

    coupled = []
    for (file_a, file_b), shared in pair_commits.items():
        if shared < min_shared_commits:
            continue
        total_a, total_b = file_commits[file_a], file_commits[file_b]
        union = total_a + total_b - shared
        jaccard_pct = round((shared / union) * 100, 1) if union else 0.0
        if norm_target:
            coupled.append(
                {
                    "partner_file": file_b,
                    "shared_commits": shared,
                    "target_commits": total_a,
                    "partner_commits": total_b,
                    "co_change_pct": round((shared / total_a) * 100, 1) if total_a else 0.0,
                    "jaccard_pct": jaccard_pct,
                }
            )
        else:
            coupled.append(
                {
                    "file_a": file_a,
                    "file_b": file_b,
                    "shared_commits": shared,
                    "jaccard_pct": jaccard_pct,
                }
            )

    sort_key = (
        (lambda x: (x["co_change_pct"], x["shared_commits"]))
        if norm_target
        else (lambda x: (x["shared_commits"], x["jaccard_pct"]))
    )
    coupled.sort(key=sort_key, reverse=True)

    return {
        "repo": str(repo_root),
        "target_file": norm_target or None,
        "since_days": since_days,
        "analyzed_commits": analyzed_commits,
        "skipped_large_commits": skipped_large_commits,
        "coupled": coupled[:top_n],
    }


def trace_code_history(
    repo_root: Path,
    file_path: str,
    start_line: int | None = None,
    end_line: int | None = None,
    max_commits: int = 8,
    max_diff_lines: int = 35,
) -> dict[str, Any]:
    """Reconstruct commit and diff evolution for a file or exact line range."""
    rel_file = validate_relative_path(file_path)
    if not rel_file:
        raise GitArchaeologistError("file_path is required.")
    max_commits = max(1, min(max_commits, 25))

    if start_line is not None:
        resolved_end = end_line if end_line is not None else start_line
        if start_line < 1 or resolved_end < start_line:
            raise GitArchaeologistError("Invalid line range: ensure 1 <= start_line <= end_line.")
        if not (repo_root / rel_file).is_file():
            raise GitArchaeologistError(f"File not found on HEAD: '{rel_file}'.")
        mode = f"lines {start_line}-{resolved_end}"
        args = ["log", f"-L{start_line},{resolved_end}:{rel_file}", f"-n{max_commits}"]
    else:
        mode = "full file (--follow)"
        args = ["log", "--follow", "-p", f"-n{max_commits}", "--", rel_file]

    # Place format options before any '--' pathspec
    fmt = ["--date=short", f"--format={COMMIT_MARKER}%h|%ad|%an|%s"]
    if "--" in args:
        idx = args.index("--")
        args = [*args[:idx], *fmt, *args[idx:]]
    else:
        args.extend(fmt)

    raw = run_git(repo_root, args)
    entries = []
    for commit, body in _iter_commit_blocks(raw):
        diff_lines = [
            ln
            for ln in body
            if ln.startswith(("@@", "+", "-", "rename from", "rename to"))
            and not ln.startswith(("+++", "---"))
        ]
        if len(diff_lines) > max_diff_lines:
            extra = len(diff_lines) - max_diff_lines
            diff_lines = [*diff_lines[:max_diff_lines], f"... [{extra} more diff lines omitted]"]
        commit["diff_excerpt"] = "\n".join(diff_lines)
        entries.append(commit)

    return {
        "repo": str(repo_root),
        "file": rel_file,
        "mode": mode,
        "commits_returned": len(entries),
        "history": entries,
    }


def compute_bus_factor(
    repo_root: Path,
    path_prefix: str = "",
    since_days: int = 365,
    top_n: int = 12,
) -> dict[str, Any]:
    """Analyze ownership concentration and single-author ('bus factor = 1') silos."""
    since_days = max(1, min(since_days, 3650))
    top_n = max(1, min(top_n, 50))
    rel_prefix = validate_relative_path(path_prefix)

    args = ["log", f"--since={since_days}.days", "--no-renames", "--name-only", f"--format={COMMIT_MARKER}%an"]
    if rel_prefix:
        args.extend(["--", rel_prefix])

    raw = run_git(repo_root, args)
    target_is_file = bool(rel_prefix and (repo_root / rel_prefix).is_file())

    scope_authors: dict[str, Counter[str]] = defaultdict(Counter)
    overall_authors: set[str] = set()
    current_author = ""
    seen_scopes: set[str] = set()

    for line in raw.splitlines():
        if line.startswith(COMMIT_MARKER):
            current_author = line[len(COMMIT_MARKER) :].strip() or "Unknown"
            overall_authors.add(current_author)
            seen_scopes = set()
            continue

        fp = line.strip()
        if not fp or is_noise_file(fp) or not (repo_root / fp).exists():
            continue

        scope = fp if target_is_file else _derive_scope(fp, rel_prefix)
        if scope not in seen_scopes:
            scope_authors[scope][current_author] += 1
            seen_scopes.add(scope)

    areas = []
    for scope, counts in scope_authors.items():
        total = sum(counts.values())
        ranked = counts.most_common()
        cumulative = 0
        bus_factor = 0
        for _, cnt in ranked:
            cumulative += cnt
            bus_factor += 1
            if cumulative / total >= 0.70:
                break

        owner, owner_cnt = ranked[0]
        share = round((owner_cnt / total) * 100, 1)
        risk = "HIGH" if (bus_factor == 1 and share >= 80.0 and total >= 3) else ("MEDIUM" if bus_factor == 1 else "LOW")
        areas.append(
            {
                "area": scope,
                "total_commits": total,
                "bus_factor": bus_factor,
                "silo_risk": risk,
                "primary_owner": owner,
                "primary_owner_share_pct": share,
                "top_contributors": [f"{n} ({round((c / total) * 100)}%)" for n, c in ranked[:3]],
            }
        )

    risk_order = {"HIGH": 2, "MEDIUM": 1, "LOW": 0}
    areas.sort(key=lambda a: (risk_order[a["silo_risk"]], a["total_commits"]), reverse=True)

    return {
        "repo": str(repo_root),
        "path_prefix": rel_prefix or "(entire repo)",
        "since_days": since_days,
        "total_distinct_authors": len(overall_authors),
        "areas": areas[:top_n],
    }


def search_commit_intent(
    repo_root: Path,
    query: str,
    search_code_pickaxe: bool = False,
    max_results: int = 10,
) -> dict[str, Any]:
    """Search commit messages (--grep) or code additions/removals (-S pickaxe)."""
    cleaned = query.strip()
    if not cleaned:
        raise GitArchaeologistError("query must not be empty.")
    max_results = max(1, min(max_results, 30))

    args = ["log", f"-n{max_results}", "--date=short", "--stat", f"--format={COMMIT_MARKER}%h|%ad|%an|%s"]
    if search_code_pickaxe:
        mode = "code_pickaxe (-S)"
        args.append(f"-S{cleaned}")
    else:
        mode = "commit_message (--grep)"
        args.extend(["-F", "-i", f"--grep={cleaned}"])

    raw = run_git(repo_root, args)
    matches = []
    for commit, body in _iter_commit_blocks(raw):
        commit["files_summary"] = "\n".join(ln.strip() for ln in body if ln.strip())
        matches.append(commit)

    return {
        "repo": str(repo_root),
        "query": cleaned,
        "mode": mode,
        "matches_count": len(matches),
        "matches": matches,
    }


def get_repo_overview(repo_root: Path) -> dict[str, Any]:
    """Return repository vitals, top hotspots, and top coupled file pairs."""
    branch = run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    total_commits = int(run_git(repo_root, ["rev-list", "--count", "HEAD"]).strip() or "0")
    latest = run_git(repo_root, ["log", "-1", "--date=short", "--format=%h (%ad) by %an: %s"]).strip()
    contributors = [ln.strip() for ln in run_git(repo_root, ["shortlog", "-sn", "HEAD"]).splitlines() if ln.strip()]

    return {
        "repo": str(repo_root),
        "branch": branch,
        "total_commits": total_commits,
        "contributors_count": len(contributors),
        "latest_commit": latest,
        "top_hotspots_90d": compute_hotspots(repo_root, since_days=90, top_n=5)["hotspots"],
        "top_coupled_pairs_180d": compute_coupled_files(repo_root, since_days=180, top_n=5)["coupled"],
    }


def _iter_commit_blocks(raw_output: str) -> list[tuple[dict[str, Any], list[str]]]:
    """Split COMMIT_MARKER-formatted git log output into (metadata, body_lines) pairs."""
    blocks: list[tuple[dict[str, Any], list[str]]] = []
    current: dict[str, Any] | None = None
    lines: list[str] = []

    for line in raw_output.splitlines():
        if line.startswith(COMMIT_MARKER):
            if current is not None:
                blocks.append((current, lines))
            parts = line[len(COMMIT_MARKER) :].split("|", 3)
            current = (
                {"commit": parts[0], "date": parts[1], "author": parts[2], "subject": parts[3]}
                if len(parts) == 4
                else None
            )
            lines = []
        elif current is not None:
            lines.append(line)

    if current is not None:
        blocks.append((current, lines))
    return blocks


def _derive_scope(file_path: str, prefix: str) -> str:
    """Bucket a file path into a readable module/directory scope."""
    parts = Path(file_path).parts
    if prefix:
        prefix_parts = Path(prefix).parts
        rem = parts[len(prefix_parts) :]
        return file_path if len(rem) <= 1 else "/".join((*prefix_parts, rem[0])) + "/"
    if len(parts) == 1:
        return parts[0]
    if parts[0] in {"src", "lib", "app", "packages", "apps"} and len(parts) >= 3:
        return f"{parts[0]}/{parts[1]}/"
    return f"{parts[0]}/"
