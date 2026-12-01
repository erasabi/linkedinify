# Setup

The short path is [../guide/getting-started.md](../guide/getting-started.md). An agent follows [../../.skillshare/skills/linkedinify-setup/SKILL.md](../../.skillshare/skills/linkedinify-setup/SKILL.md). This page is the service detail behind that path.

## Prerequisites

- Python 3.11+ and `python3-venv`
- `uv` / `uvx` to run the LinkedIn MCP server
- A display for LinkedIn login (captcha and 2FA). A display-less session cannot finish login.
- Chromium libraries for the MCP browser. On a display-less Linux session, `xvfb` lets `scripts/mcp-linkedin.sh` open a virtual display.

## Base install

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/linkedinify init
```

`scripts/install-local.sh` does the same steps. On Windows, `powershell -ExecutionPolicy Bypass -File scripts\install-local.ps1` creates `.venv\Scripts\linkedinify.exe` and runs init. `linkedinify init` writes the home config and installs the dashboard and timers for this operating system. It does not ask which mode to run. Linux gets user systemd units. macOS gets LaunchAgents for the dashboard and hourly catch-up. Windows gets current-user Task Scheduler jobs (no administrator prompt): dashboard at logon, hourly catch-up, daily discover, and daily reconcile. A line that says `written, not loaded` means the job file was written and `schtasks` refused it; fix that before relying on the timers.

The home config holds the person's name, metro, headline keywords, search priorities, and staffing-company list. The repository example leaves those fields empty.

```bash
UV_HTTP_TIMEOUT=300 uvx mcp-server-linkedin==4.28.0 --login
linkedinify priorities init
linkedinify discover search --dry-run --limit 3
linkedinify status
```

## Services

After init:

| Unit | Role |
|------|------|
| `linkedinify-dashboard.service` | Loopback dashboard |
| `linkedinify-discover.timer` | Daily search and seeds |
| `linkedinify-reconcile.timer` | Daily check of outstanding invites |
| `linkedinify-catchup.timer` | Hourly discover when the session is up and the last run is stale |
| `linkedinify.service` | Send daemon. Leave it disabled. Invites are manual. |

On macOS, LaunchAgents cover the dashboard and catch-up. Daily discover and reconcile are the Linux timers; catch-up covers a machine that sleeps. On Windows, Task Scheduler runs all four: `linkedinify-dashboard`, `linkedinify-catchup`, `linkedinify-discover`, and `linkedinify-reconcile`. The send daemon stays off.

Do not store LinkedIn passwords in config or `.env`.
