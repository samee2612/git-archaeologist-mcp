# Git Code Archaeologist — MCP Server

A fast, read-only **Model Context Protocol (MCP)** server that gives Claude historical context from any local `.git` repository — without flooding the context window with raw `git log` output. Runs 100% offline with zero API keys.

## Tools Included

| Tool | What it answers |
| :--- | :--- |
| `find_hotspots` | Which files get rewritten the most (likely bug & churn zones)? |
| `find_coupled_files` | If I edit File A, which other files usually change in the same commit? |
| `explain_code_history` | Why do these exact lines (`start_line`–`end_line`) or this file exist? |
| `analyze_bus_factor` | Which folders depend on a single author (`bus_factor = 1`)? |
| `search_commit_intent` | Which commit added or deleted a specific symbol (`-S` pickaxe) or topic? |

Also exposes a live `archaeology://default-repo/overview` resource and a `pre_change_risk_check` prompt.

---

## Quick Start

**Prerequisites:** Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and `git`.

### 1. Clone & install
```bash
git clone https://github.com/samee2612/git-archaeologist-mcp.git
cd git-archaeologist-mcp
uv sync
```

### 2. Add to Claude Desktop
Open your Claude Desktop config:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Add `"git-archaeologist"` under `"mcpServers"` (replace with your actual absolute paths):

```json
{
  "mcpServers": {
    "git-archaeologist": {
      "command": "/ABSOLUTE/PATH/TO/git-archaeologist-mcp/.venv/bin/git-archaeologist",
      "args": [],
      "env": {
        "DEFAULT_REPO_PATH": "/ABSOLUTE/PATH/TO/ANY/GIT/REPO",
        "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
      }
    }
  }
}
```

Fully quit (`Cmd + Q`) and reopen Claude Desktop.

### 3. Try in Claude
- *"What are the top 5 churn hotspots in my default repo over the last year?"*
- *"If I edit `src/app.py`, what other files usually change with it?"*
- *"Explain the commit history of lines 50 to 80 in `src/auth.py`."*
- *"Check the bus factor across this repo — where are the single-owner silos?"*

---

## Run Tests
```bash
uv run pytest -v
```
