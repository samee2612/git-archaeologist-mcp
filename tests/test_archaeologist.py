"""Unit and end-to-end MCP stdio tests for git-archaeologist."""

from __future__ import annotations

from pathlib import Path
import sys

from mcp import Client, StdioServerParameters
import pytest

from git_archaeologist.analyzer import (
    compute_bus_factor,
    compute_coupled_files,
    compute_hotspots,
    search_commit_intent,
    trace_code_history,
)
from git_archaeologist.git_runner import GitArchaeologistError, validate_relative_path
from git_archaeologist.server import mcp


def test_hotspots_excludes_lockfiles_and_ranks_churn(sample_repo: Path) -> None:
    result = compute_hotspots(sample_repo, since_days=30, top_n=5)
    files = [item["file"] for item in result["hotspots"]]
    assert "package-lock.json" not in files
    assert files[0] == "src/auth/login.py"
    assert "src/auth/session.py" in files


def test_coupled_files_finds_partner_and_skips_bulk_sweep(sample_repo: Path) -> None:
    result = compute_coupled_files(
        sample_repo,
        target_file="src/auth/login.py",
        min_shared_commits=2,
        max_changeset_size=30,
    )
    assert result["skipped_large_commits"] == 1
    assert len(result["coupled"]) == 1
    partner = result["coupled"][0]
    assert partner["partner_file"] == "src/auth/session.py"
    assert partner["shared_commits"] == 4
    assert partner["co_change_pct"] == 80.0


def test_line_history_explains_specific_lines(sample_repo: Path) -> None:
    result = trace_code_history(
        sample_repo,
        file_path="src/billing/charge.py",
        start_line=5,
        end_line=7,
        max_commits=5,
    )
    subjects = [entry["subject"] for entry in result["history"]]
    assert any("Stripe webhook race condition" in s for s in subjects)


def test_bus_factor_flags_single_author_silo(sample_repo: Path) -> None:
    result = compute_bus_factor(sample_repo, since_days=365)
    by_area = {item["area"]: item for item in result["areas"]}
    assert by_area["src/auth/"]["bus_factor"] == 1
    assert by_area["src/auth/"]["silo_risk"] == "HIGH"
    assert by_area["src/auth/"]["primary_owner"] == "Alice"
    assert by_area["src/billing/"]["bus_factor"] >= 2


def test_pickaxe_finds_symbol_introduction_and_removal(sample_repo: Path) -> None:
    result = search_commit_intent(
        sample_repo,
        query="LEGACY_AUTH_V1",
        search_code_pickaxe=True,
    )
    assert result["matches_count"] == 2
    subjects = [m["subject"] for m in result["matches"]]
    assert "Remove deprecated v1 auth flag after mobile cutover" in subjects
    assert "Initial auth and billing setup" in subjects


def test_path_validation_blocks_traversal_and_flags() -> None:
    with pytest.raises(GitArchaeologistError):
        validate_relative_path("--output=/tmp/pwn")
    with pytest.raises(GitArchaeologistError):
        validate_relative_path("../../etc/passwd")


async def test_mcp_in_memory_tools_resources_prompts(sample_repo: Path) -> None:
    async with Client(mcp) as client:
        tools = await client.list_tools()
        tool_names = {t.name for t in tools.tools}
        assert tool_names == {
            "find_hotspots",
            "find_coupled_files",
            "explain_code_history",
            "analyze_bus_factor",
            "search_commit_intent",
        }

        resources = await client.list_resources()
        resource_uris = {str(r.uri) for r in resources.resources}
        assert "archaeology://default-repo/overview" in resource_uris

        prompts = await client.list_prompts()
        prompt_names = {p.name for p in prompts.prompts}
        assert "pre_change_risk_check" in prompt_names

        call_res = await client.call_tool(
            "find_coupled_files",
            {"repo_path": str(sample_repo), "target_file": "src/auth/login.py"},
        )
        text_out = call_res.content[0].text
        assert "src/auth/session.py" in text_out
        assert "80.0%" in text_out

        hist_res = await client.call_tool(
            "explain_code_history",
            {"repo_path": str(sample_repo), "file_path": "src/billing/charge.py", "start_line": 5, "end_line": 7},
        )
        assert "Stripe webhook" in hist_res.content[0].text

        bus_res = await client.call_tool("analyze_bus_factor", {"repo_path": str(sample_repo)})
        assert "Alice" in bus_res.content[0].text

        intent_res = await client.call_tool(
            "search_commit_intent",
            {"repo_path": str(sample_repo), "query": "LEGACY_AUTH_V1", "search_code_pickaxe": True},
        )
        assert "Remove deprecated v1 auth flag" in intent_res.content[0].text


async def test_mcp_real_stdio_subprocess_handshake(sample_repo: Path) -> None:
    """Spawn the server over real stdio pipes (exact Claude Desktop transport) and run a tool."""
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "git_archaeologist.server"],
        env={"DEFAULT_REPO_PATH": str(sample_repo)},
    )
    async with Client(params) as client:
        overview = await client.read_resource("archaeology://default-repo/overview")
        overview_text = overview.contents[0].text
        assert "src/auth/login.py" in overview_text

        hotspots = await client.call_tool("find_hotspots", {})
        assert "src/auth/login.py" in hotspots.content[0].text

        prompt_res = await client.get_prompt(
            "pre_change_risk_check",
            {"file_path": "src/auth/login.py"},
        )
        assert "Pre-Flight Refactor Checklist" in prompt_res.messages[0].content.text
