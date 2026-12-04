"""MCP Server entry point for Git Code Archaeologist."""

from __future__ import annotations

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from git_archaeologist import __version__
from git_archaeologist.analyzer import (
    compute_bus_factor,
    compute_coupled_files,
    compute_hotspots,
    get_repo_overview,
    search_commit_intent as query_commit_intent,
    trace_code_history,
)
from git_archaeologist.git_runner import GitArchaeologistError, resolve_repo_path

READONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

mcp = MCPServer(
    name="git-archaeologist",
    title="Git Code Archaeologist",
    version=__version__,
    instructions=(
        "Read-only Git history archaeologist. Uncover churn hotspots, coupled files, "
        "line-level code history, bus-factor silos, and symbol history without raw git log spam."
    ),
)


@mcp.tool(title="Find Churn Hotspots", annotations=READONLY)
def find_hotspots(
    repo_path: str = "",
    since_days: int = 90,
    top_n: int = 10,
    path_prefix: str = "",
    include_lockfiles: bool = False,
) -> str:
    """Rank files rewritten most frequently (high bug & churn risk). Leave repo_path empty to use DEFAULT_REPO_PATH."""
    try:
        data = compute_hotspots(
            resolve_repo_path(repo_path),
            since_days=since_days,
            top_n=top_n,
            path_prefix=path_prefix,
            include_lockfiles=include_lockfiles,
        )
    except GitArchaeologistError as exc:
        return f"Error: {exc}"

    header = (
        f"### Churn Hotspots — `{data['repo']}`\n"
        f"- **Window:** last {data['since_days']} days | **Scope:** `{data['path_prefix']}` | "
        f"**Commits scanned:** {data['commits_scanned']}\n"
    )
    if not data["hotspots"]:
        return header + "\nNo matching file changes found."

    lines = [
        header,
        "| Rank | File | Score | Commits | +Lines / -Lines | Authors | Primary Author | Last Touched |",
        "| ---: | :--- | ----: | ------: | --------------: | ------: | :------------- | :----------- |",
    ]
    for idx, item in enumerate(data["hotspots"], start=1):
        lines.append(
            f"| {idx} | `{item['file']}` | {item['hotspot_score']} | {item['commits']} | "
            f"+{item['lines_added']} / -{item['lines_deleted']} | {item['distinct_authors']} | "
            f"{item['top_author']} | {item['last_modified']} |"
        )
    return "\n".join(lines)


@mcp.tool(title="Find Coupled Files", annotations=READONLY)
def find_coupled_files(
    repo_path: str = "",
    target_file: str = "",
    min_shared_commits: int = 2,
    since_days: int = 180,
    top_n: int = 10,
) -> str:
    """Find files that repeatedly change together in the same commit. Pass target_file to check one file, or leave empty for repo-wide pairs."""
    try:
        data = compute_coupled_files(
            resolve_repo_path(repo_path),
            target_file=target_file,
            min_shared_commits=min_shared_commits,
            since_days=since_days,
            top_n=top_n,
        )
    except GitArchaeologistError as exc:
        return f"Error: {exc}"

    coupled = data["coupled"]
    meta = (
        f"- **Window:** last {data['since_days']} days | "
        f"**Commits analyzed:** {data['analyzed_commits']} "
        f"(skipped {data['skipped_large_commits']} bulk sweep commits)\n"
    )

    if data["target_file"]:
        title = f"### Files Coupled with `{data['target_file']}` — `{data['repo']}`\n" + meta
        if not coupled:
            return title + f"\nNo files co-changed with `{data['target_file']}` >= {min_shared_commits} times."
        lines = [
            title,
            "| Partner File | Co-Changed % | Shared Commits | Partner Commits | Jaccard % |",
            "| :----------- | -----------: | -------------: | --------------: | --------: |",
        ]
        for row in coupled:
            lines.append(
                f"| `{row['partner_file']}` | **{row['co_change_pct']}%** | "
                f"{row['shared_commits']} / {row['target_commits']} | "
                f"{row['partner_commits']} | {row['jaccard_pct']}% |"
            )
        return "\n".join(lines)

    title = f"### Top Co-Changing File Pairs — `{data['repo']}`\n" + meta
    if not coupled:
        return title + f"\nNo file pairs co-changed >= {min_shared_commits} times."
    lines = [
        title,
        "| File A | File B | Shared Commits | Jaccard % |",
        "| :----- | :----- | -------------: | --------: |",
    ]
    for row in coupled:
        lines.append(f"| `{row['file_a']}` | `{row['file_b']}` | {row['shared_commits']} | {row['jaccard_pct']}% |")
    return "\n".join(lines)


@mcp.tool(title="Explain Code History", annotations=READONLY)
def explain_code_history(
    file_path: str,
    repo_path: str = "",
    start_line: int | None = None,
    end_line: int | None = None,
    max_commits: int = 8,
) -> str:
    """Trace why a file or specific line range (start_line..end_line) exists across commits."""
    try:
        data = trace_code_history(
            resolve_repo_path(repo_path),
            file_path=file_path,
            start_line=start_line,
            end_line=end_line,
            max_commits=max_commits,
        )
    except GitArchaeologistError as exc:
        return f"Error: {exc}"

    header = (
        f"### Code Evolution: `{data['file']}` ({data['mode']})\n"
        f"- **Repo:** `{data['repo']}` | **Commits shown:** {data['commits_returned']}\n"
    )
    if not data["history"]:
        return header + "\nNo commit history found."

    blocks = [header]
    for entry in data["history"]:
        blocks.append(
            f"#### `{entry['commit']}` — {entry['date']} — **{entry['author']}**\n"
            f"**Message:** {entry['subject']}"
        )
        if entry["diff_excerpt"]:
            blocks.append(f"```diff\n{entry['diff_excerpt']}\n```")
    return "\n\n".join(blocks)


@mcp.tool(title="Analyze Bus Factor", annotations=READONLY)
def analyze_bus_factor(
    repo_path: str = "",
    path_prefix: str = "",
    since_days: int = 365,
    top_n: int = 12,
) -> str:
    """Identify single-author knowledge silos ('bus factor = 1') and primary owners across folders/files."""
    try:
        data = compute_bus_factor(
            resolve_repo_path(repo_path),
            path_prefix=path_prefix,
            since_days=since_days,
            top_n=top_n,
        )
    except GitArchaeologistError as exc:
        return f"Error: {exc}"

    header = (
        f"### Ownership & Bus Factor — `{data['repo']}`\n"
        f"- **Scope:** `{data['path_prefix']}` | **Window:** last {data['since_days']} days | "
        f"**Distinct authors:** {data['total_distinct_authors']}\n"
    )
    if not data["areas"]:
        return header + "\nNo active file ownership records found."

    lines = [
        header,
        "| Area / Module | Silo Risk | Bus Factor | Commits | Primary Owner | Top Contributors |",
        "| :------------ | :-------- | ---------: | ------: | :------------ | :--------------- |",
    ]
    for area in data["areas"]:
        lines.append(
            f"| `{area['area']}` | **{area['silo_risk']}** | {area['bus_factor']} | "
            f"{area['total_commits']} | {area['primary_owner']} ({area['primary_owner_share_pct']}%) | "
            f"{', '.join(area['top_contributors'])} |"
        )
    return "\n".join(lines)


@mcp.tool(title="Search Commit Intent", annotations=READONLY)
def search_commit_intent(
    query: str,
    repo_path: str = "",
    search_code_pickaxe: bool = False,
    max_results: int = 10,
) -> str:
    """Search commit messages (--grep) or set search_code_pickaxe=True (-S) to find commits adding/removing a code symbol."""
    try:
        data = query_commit_intent(
            resolve_repo_path(repo_path),
            query=query,
            search_code_pickaxe=search_code_pickaxe,
            max_results=max_results,
        )
    except GitArchaeologistError as exc:
        return f"Error: {exc}"

    header = (
        f"### Commit Intent Search: `{data['query']}`\n"
        f"- **Repo:** `{data['repo']}` | **Mode:** {data['mode']} | **Matches:** {data['matches_count']}\n"
    )
    if not data["matches"]:
        return header + "\nNo matching commits found."

    blocks = [header]
    for m in data["matches"]:
        item = f"- **`{m['commit']}`** ({m['date']}) by **{m['author']}** — {m['subject']}"
        if m["files_summary"]:
            indented = "\n".join(f"  `{ln}`" for ln in m["files_summary"].splitlines()[:6])
            item += f"\n{indented}"
        blocks.append(item)
    return "\n".join(blocks)


@mcp.resource(
    "archaeology://default-repo/overview",
    name="default_repo_overview",
    title="Default Repository Overview",
    description="Branch, contributor, hotspot, and coupling snapshot for DEFAULT_REPO_PATH.",
    mime_type="text/markdown",
)
def default_repo_overview() -> str:
    """Return an instant vitals & risk overview for DEFAULT_REPO_PATH."""
    try:
        info = get_repo_overview(resolve_repo_path(None))
    except GitArchaeologistError as exc:
        return f"# Overview Unavailable\n\n{exc}"

    lines = [
        f"# Repository Overview — `{info['repo']}`",
        f"- **Branch:** `{info['branch']}` | **Commits:** {info['total_commits']} | **Contributors:** {info['contributors_count']}",
        f"- **Latest:** {info['latest_commit'] or 'N/A'}",
        "\n## Top 90-Day Hotspots",
    ]
    lines.extend(
        f"- `{h['file']}` — score **{h['hotspot_score']}** ({h['commits']} commits)"
        for h in info["top_hotspots_90d"]
    )
    return "\n".join(lines)


@mcp.prompt(
    title="Pre-Change Risk Check",
    description="Check coupled files, commit history, and ownership before editing a file.",
)
def pre_change_risk_check(file_path: str, repo_path: str = "") -> str:
    """Prompt Claude to run coupling, history, and bus-factor checks before refactoring."""
    repo_note = f" in `{repo_path}`" if repo_path else ""
    return (
        f"Before I modify `{file_path}`{repo_note}, run:\n"
        f"1. `find_coupled_files` (`target_file='{file_path}'`)\n"
        f"2. `explain_code_history` (`file_path='{file_path}'`)\n"
        f"3. `analyze_bus_factor` (`path_prefix='{file_path}'`)\n\n"
        "Summarize the results into a short **Pre-Flight Refactor Checklist**."
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
