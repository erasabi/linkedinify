# MCP session (linkedin-mcp-server)

The agent does **not** talk to LinkedIn with a password or cookie you paste into `.env`. It drives [stickerdaniel/linkedin-mcp-server](https://github.com/stickerdaniel/linkedin-mcp-server) (Apache-2.0), which keeps a Patchright Chromium profile under `~/.linkedin-mcp/`.

Package on PyPI: `mcp-server-linkedin`, **pinned to 4.28.0**. Interactive login: `uvx mcp-server-linkedin==4.28.0 --login`. The agent’s live calls go through [`scripts/mcp-linkedin.sh`](../../scripts/mcp-linkedin.sh), which:

- Installs `mcp-server-linkedin==4.28.0` with `uv tool install` when the installed tool is missing or a different version, and runs that binary directly (**not** `uvx` on the MCP stdio pipe). Sets `FASTMCP_SHOW_SERVER_BANNER=false` so FastMCP 4.2 does not print a Rich banner on stdout.
- Takes an exclusive lock on `~/.linkedin-mcp/stdio.lock` so send and discover never drive Chromium at once. The shell launcher uses `flock`. On Windows, `linkedinify init` points `mcp.command` at `scripts/mcp-linkedin.py`, which holds the same lock for the life of the server process.
- Sets `LOG_LEVEL=ERROR`, `--no-auto-import`, and uses `xvfb-run` when `DISPLAY` is unset.

Deploy runs `uv tool install mcp-server-linkedin==4.28.0 --force`, then `scripts/mcp-stdio-smoke.py`. Each MCP tool call is capped by `mcp.tool_timeout_seconds` in `config.yaml` (default 180s).

## One-time install

`uv` / `uvx` must be on your `PATH` (this repo’s README installs them if missing).

```bash
# Confirm the server CLI
uvx mcp-server-linkedin@latest --help
```

First run downloads Python deps and a Chromium revision into `~/.linkedin-mcp/patchright-browsers/`. Set `UV_HTTP_TIMEOUT=300` so a slow first download does not abort.

## Login (interactive — you must do this)

Login cannot be completed from this agent: LinkedIn may show captcha, 2FA, or a mobile confirmation. Run this **in your own terminal**:

```bash
# Option A: dedicated login window (most reliable)
uvx mcp-server-linkedin@latest --login

# Option B: reuse cookies from a Chromium-family browser already signed into LinkedIn
# Close that browser first. macOS may prompt once for Keychain.
uvx mcp-server-linkedin@latest --import-from-browser auto
```

Finish sign-in in the window that opens. The session is written to `~/.linkedin-mcp/profile/`. Do not copy that directory into this repo.

If login is already valid, the first MCP tool call that needs auth will reuse it. Early calls can return “setup/authentication in progress” until Chromium finishes installing.

## Cursor MCP config

Project file: [`.cursor/mcp.json`](../../.cursor/mcp.json)

```json
{
  "mcpServers": {
    "mcp-server-linkedin": {
      "command": "uvx",
      "args": ["mcp-server-linkedin@latest"],
      "env": { "UV_HTTP_TIMEOUT": "300" }
    }
  }
}
```

Reload MCP servers in Cursor after login. Useful debug tools: `search_people`, `get_person_profile`, `connect_with_person`, `get_sidebar_profiles`.

## Tools the agent calls

| Tool | Used for |
|---|---|
| `search_people` | Rotating Boolean discovery (`keywords`, `location`, `network`) |
| `get_person_profile` | Enrich before score (`sections=experience,skills`) |
| `get_sidebar_profiles` | PYMK / “More profiles for you” harvest |
| `connect_with_person` | Send (optional `note`). `connected` means the invite was submitted (we store **Request sent**). `already_connected` is already 1st-degree. Acceptance is detected later by `linkedinify reconcile`. |
| `get_my_profile` | Optional self-check |

The MCP server serializes tool calls so only one browser action runs at a time. The agent also holds a process-local lock and must never fan out browser work.

## Verify without sending

```bash
# After login, a dry-run discover should call search_people and write scored leads
cd /path/to/linkedinify
source .venv/bin/activate
linkedinify discover search --dry-run --limit 5
linkedinify status
```

`connect_with_person` is not used. Invites are manual; record them with `linkedinify queue apply --sent`. If `search_people` hits a login or rate-limit wall, discover falls back to public DuckDuckGo search (`--public` to force it).

## Move a session to another computer

The session directory is `~/.linkedin-mcp/` on the machine that runs `linkedinify`. Log in on the machine you use. Copying `cookies.json`, `source-state.json`, and `profile/` to another computer sometimes works and sometimes makes LinkedIn ask for a checkpoint. When that happens, run `--login` on the destination display. Do not copy `~/.linkedin-mcp/patchright-browsers/`.

Keep a single active LinkedIn session for one install.

## Session hygiene

| Path | Purpose |
|---|---|
| `~/.linkedin-mcp/profile/` | Logged-in browser profile (do not commit) |
| `~/.linkedin-mcp/patchright-browsers/` | Managed Chromium cache |

```bash
uvx mcp-server-linkedin@latest --logout   # clears the stored session
```
