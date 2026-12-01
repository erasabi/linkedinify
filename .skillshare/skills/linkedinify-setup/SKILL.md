---
name: linkedinify-setup
description: Sets up a linkedinify checkout on this machine. Use when the user asks to install linkedinify, initialize it, run first-time setup, or get the CLI and dashboard running.
metadata:
  tool: suite
---

# linkedinify-setup

## When to use

- The user asks to install, initialize, or do first-time setup of linkedinify.
- The user asks an agent to get the CLI, dashboard, or timers running on this machine.

Read [docs/guide/getting-started.md](../../../docs/guide/getting-started.md) and follow it. This skill is the same procedure, with the stops an agent must not skip.

## Steps

1. **Find the clone.** The working directory must be the linkedinify repo (`pyproject.toml` name `linkedinify`). Stop and ask for the path if it is not.

2. **Detect the OS before any install command.**

   - **Windows** means native Windows (`sys.platform` `win32`, PowerShell `$IsWindows`, or paths with `\`). Do not move the checkout into WSL to “make the bash steps work.”
   - **POSIX** means macOS, Linux, or a shell that is already WSL.

   If `uvx` is missing, point the user at the uv install for that OS and stop until `uvx` works in the same shell. Python must be 3.11 or newer. If it is missing, stop. Do not continue a half install.

3. **Install the package** when the venv CLI is missing or the user asked for a fresh install.

   Windows (PowerShell):

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```

   If `py -3.12` is missing, try `py -3.11`, then `py -3`, then `python`. Do not assume `python3` exists. A one-shot alternative is `powershell -ExecutionPolicy Bypass -File scripts\install-local.ps1`. Prefer the two commands above when you are already installing the venv yourself.

   POSIX:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   ```

4. **Run init** with the venv binary.

   Windows: `.\.venv\Scripts\linkedinify.exe init`

   POSIX: `.venv/bin/linkedinify init`

   Init keeps an existing config file. On Windows that file is `%APPDATA%\linkedinify\config.yaml` (`%LOCALAPPDATA%\linkedinify` holds the database). On POSIX it is `~/.config/linkedinify/config.yaml`.

   On macOS, `Boot-out failed: 3: No such process` means that LaunchAgent was not already loaded. A following `loaded` line means success. If a line says `written, not loaded` (LaunchAgent or Task Scheduler), show the user that line and stop.

5. **Login stays with the user.** Do not type a password, cookie, or 2FA code. Do not run `--login` yourself. The agent shell has no captcha window.

   Windows session dir: `%USERPROFILE%\.linkedin-mcp\profile`

   POSIX session dir: `~/.linkedin-mcp/profile`

   If that directory is missing, tell them to run this in their own interactive terminal and finish the browser window.

   Windows:

   ```powershell
   $env:UV_HTTP_TIMEOUT=300; uvx mcp-server-linkedin@latest --login
   ```

   POSIX:

   ```bash
   UV_HTTP_TIMEOUT=300 uvx mcp-server-linkedin@latest --login
   ```

   When that directory already exists, say the session is already present and continue.

6. **Priorities.** If the priorities file is missing, tell the user to run `linkedinify priorities init` in their terminal. That interview asks them to confirm metro and headline. Do not invent those answers. Do not write a priorities file by guessing a city or job.

   Windows: `%APPDATA%\linkedinify\queries\search_priorities.txt`

   POSIX: `~/.config/linkedinify/queries/search_priorities.txt`

7. **Check.** Run the venv binary, not a guessed path.

   Windows:

   ```powershell
   .\.venv\Scripts\linkedinify.exe discover search --dry-run --limit 3
   .\.venv\Scripts\linkedinify.exe status
   ```

   POSIX:

   ```bash
   .venv/bin/linkedinify discover search --dry-run --limit 3
   .venv/bin/linkedinify status
   ```

   Dry-run must not contact LinkedIn. Report the command result in a sentence. Give them `http://127.0.0.1:8766` for the dashboard and [docs/guide/usage.md](../../../docs/guide/usage.md) for everyday commands.

## Do not

- Do not commit the home config (`~/.config/linkedinify/` or `%APPDATA%\linkedinify`), `.env`, `ops/`, session files, or lead exports.
- Do not store or ask them to paste a LinkedIn password.
- Do not enable `linkedinify.service` or any Windows send task. Invites are manual.
- Do not add a deploy manifest, host name, or operator env file to the repo.
- On Windows, do not run `scripts/install-local.sh`, `flock`, or `chmod`, and do not switch the repo into WSL.

## Telemetry

This skill records how its runs go, so slow or failing spots can be found later. Recording is off unless `toolkit telemetry status linkedinify-setup` says it is enabled; while it is off every command below is a silent no-op, so always run them when `toolkit` is on PATH. When it is not, skip them.

- When starting, run in the shell `RUN=$(toolkit telemetry start linkedinify-setup --activation <command|description|rule:<rule-name>> [key=value ...])`. The activation says what brought the skill in: the user typed `/linkedinify-setup`, its description matched, or a rule named it.
- At each meaningful boundary, `toolkit telemetry event "$RUN" <event> [key=value ...]`, with the shared event names: `step_started` and `step_finished` (`step=`, `status=done|blocked|failed|skipped`, `unit=` when the work has units), `delegated`, `asked_user`, `blocked` (`reason=` from the list below), `side_effect` (`kind=commit|push|comment|pr|issue|label|review`, `count=`), `verified` (`pass=`, `fail=`, `untested=`).
- **Event points for this skill.** `step_started` and `step_finished` with `step=install`, `init`, `login`, `priorities`, or `verify`; `asked_user` when the user must log in or confirm priorities; `blocked reason=sign-in-required` when login is still required and `blocked reason=not-ready` when Python, uv, or the clone is missing; `verified pass=<dry-run commands that succeeded> fail=<dry-run commands that failed>` before finishing. Record counts and statuses only. Never record a home path, metro, headline, host, or session detail.
- Before the final report, `toolkit telemetry finish "$RUN" --status done|blocked|failed|skipped|cancelled [--reason <reason>]`. Reasons: `sign-in-required`, `human-decision`, `permission`, `auth`, `merge-conflict`, `ci-timeout`, `bot-timeout`, `tool-error`, `not-ready`, `cancelled`, `other`.
- Record facts about the run only: names, counts, statuses, durations, identifiers such as an issue number or commit SHA. Never record prompts, message or comment bodies, command output, file contents, credentials, tokens, browser or session data, or personal data. The command rejects keys that name such content.
- **Run journal.** `toolkit observability status linkedinify-setup` shows the effective level: `disabled` (nothing is written), `metrics` (the compact events above), `journal` (metrics plus a local run journal with a start manifest, the event stream, per-step reports, an artifact index, and a finish record), or `evidence` (journal plus redacted evidence files). The same `start`, `event`, and `finish` commands feed every level, so nothing here changes with the level. At `journal` and above, also run `toolkit telemetry step-report "$RUN" step=<step> status=<done|blocked|failed|skipped> [unit=<unit>] [summary=<one or two sentences>] [active_s=<n>] [wait_s=<n>] [wait_kind=<ci|bot|human|deploy>] [reason=<reason>] [retries=<n>] [side_effects=<kind=count ...>] [pass=<n>] [fail=<n>] [untested=<n>] [evidence=<references>] [artifacts=<names>]` for each step report (a subagent's or a step's structured results), `toolkit telemetry artifact "$RUN" --kind <screenshot|log|report|table|diff|other> --path <file> [step=<step>] [unit=<unit>]` for each artifact (a reference only; a copy is made only with `--evidence --redacted` at the `evidence` level), and `--parent "$RUN"` on a child run's `telemetry start` for a delegated agent or step that records its own run. Pass `--pr <number> --pr-head <sha>` to `start` or `finish` when a pull request applies; leave them out otherwise, never invent one. A rule that brought this item in is recorded as the activation (`--activation rule:<rule-name>`); rules record nothing themselves.
