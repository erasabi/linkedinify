# Getting started

One machine, one LinkedIn person. `linkedinify init` writes that person's config and installs the dashboard and timers. It does not ask you to pick a mode.

## What you need

- Python 3.11+ with `venv`
- [uv](https://docs.astral.sh/uv/) so `uvx` can run the LinkedIn MCP server
- A display for LinkedIn login. A display-less session cannot finish captcha or 2FA

On a display-less Linux session, install `xvfb`. `scripts/mcp-linkedin.sh` uses it so Chromium has a virtual display.

## Install

From a clone of this repo:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/linkedinify init
```

`scripts/install-local.sh` does those three steps.

On Windows, use PowerShell. An agent follows the Windows steps in [the setup skill](../../.skillshare/skills/linkedinify-setup/SKILL.md). Do not run the bash script and do not move the checkout into WSL.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\linkedinify.exe init
```

`powershell -ExecutionPolicy Bypass -File scripts\install-local.ps1` does the same steps. If `py -3.12` is missing, try `py -3.11`, then `py -3`, then `python`.

`linkedinify init` does four things:

1. Creates the home config when that file is missing. An existing file is left as it is. POSIX uses `~/.config/linkedinify/config.yaml`. Windows uses `%APPDATA%\linkedinify\config.yaml`.
2. Copies the empty staffing-company example into that config folder's `seeds/staffing_companies.json` when that file is missing.
3. Installs a `linkedinify` wrapper that loads the env file. POSIX writes `~/.local/bin/linkedinify`. Windows writes `%USERPROFILE%\.local\bin\linkedinify.cmd`.
4. Installs the local services. Linux gets user systemd units for the dashboard, daily discover, daily reconcile, and hourly catch-up. macOS gets LaunchAgents for the dashboard and hourly catch-up. Windows gets current-user Task Scheduler jobs for the dashboard at logon, hourly catch-up, daily discover, and daily reconcile.

On macOS, `Boot-out failed: 3: No such process` during init means that agent was not already loaded. The following line `loaded` means the new agent is in place. The dashboard then listens on `http://127.0.0.1:8766`.

Add `~/.local/bin` to `PATH` if the wrapper is not found. On Windows that directory is `%USERPROFILE%\.local\bin`.

The database is created on the first CLI command. After init it lives under `~/.local/share/linkedinify/` (Windows: `%LOCALAPPDATA%\linkedinify\`).

Do not put a LinkedIn password in config, `.env`, or git. The session lives only in `~/.linkedin-mcp/profile/`.

## Log in

Run this in your own terminal and finish the browser window:

```bash
UV_HTTP_TIMEOUT=300 uvx mcp-server-linkedin@latest --login
```

Windows, in your own PowerShell window:

```powershell
$env:UV_HTTP_TIMEOUT=300; uvx mcp-server-linkedin@latest --login
```

A Chromium-family browser that is already signed in can seed the session. Quit that browser first. macOS may ask for Keychain.

```bash
uvx mcp-server-linkedin@latest --import-from-browser auto
```

Full session notes: [mcp-session.md](mcp-session.md).

## Tell it who you are

```bash
linkedinify priorities init
```

This writes `~/.config/linkedinify/queries/search_priorities.txt`. The interview can read your logged-in profile for a metro and headline guess. You confirm those fields. The repo does not ship your city, job, or company list.

Optional company seeds go in `~/.config/linkedinify/seeds/staffing_companies.json`. The committed example has an empty `companies` array. Format notes are in [queries/search_priorities.template.txt](../../queries/search_priorities.template.txt).

## Check that it runs

```bash
linkedinify discover search --dry-run --limit 3
linkedinify status
```

Dry-run uses fixture profiles and does not call LinkedIn. `status` should print without an error. Open `http://127.0.0.1:8766` for the Network page.

Next: [usage.md](usage.md). Deeper service notes: [../operations/setup.md](../operations/setup.md).
