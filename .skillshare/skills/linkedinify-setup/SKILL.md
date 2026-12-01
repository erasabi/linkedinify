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

2. **Install the package** when `.venv/bin/linkedinify` is missing or the user asked for a fresh install.

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -e ".[dev]"
   ```

   Python must be 3.11 or newer. If `uvx` is missing, point the user at the uv install instructions in the getting-started doc and stop until it is on `PATH`.

3. **Run init** with the venv binary: `.venv/bin/linkedinify init`. It keeps an existing `~/.config/linkedinify/config.yaml`. On macOS, `Boot-out failed: 3: No such process` means that LaunchAgent was not already loaded. A following `loaded` line means success. If a line says `written, not loaded`, show the user that line and stop.

4. **Login stays with the user.** If `~/.linkedin-mcp/profile` is missing, tell them to run this in their own terminal and finish the browser window. Do not type a password, cookie, or 2FA code. Do not run `--login` yourself.

   ```bash
   UV_HTTP_TIMEOUT=300 uvx mcp-server-linkedin@latest --login
   ```

   When that directory already exists, say the session is already present and continue.

5. **Priorities.** If `~/.config/linkedinify/queries/search_priorities.txt` is missing, tell the user to run `linkedinify priorities init` in their terminal. That interview asks them to confirm metro and headline. Do not invent those answers. Do not write a priorities file by guessing a city or job.

6. **Check.** Run:

   ```bash
   .venv/bin/linkedinify discover search --dry-run --limit 3
   .venv/bin/linkedinify status
   ```

   Dry-run must not contact LinkedIn. Report the command result in a sentence. Give them `http://127.0.0.1:8766` for the dashboard and [docs/guide/usage.md](../../../docs/guide/usage.md) for everyday commands.

## Do not

- Do not commit `~/.config/linkedinify/`, `.env`, `ops/`, session files, or lead exports.
- Do not store or ask them to paste a LinkedIn password.
- Do not enable `linkedinify.service` (the send daemon). Invites are manual.
- Do not add a deploy manifest, host name, or operator env file to the repo.

## Telemetry

This skill records how its runs go, so slow or failing spots can be found later. Recording is off unless `toolkit telemetry status linkedinify-setup` says it is enabled; while it is off every command below is a silent no-op, so always run them.

- When starting, run in the shell `RUN=$(toolkit telemetry start linkedinify-setup --activation <command|description|rule:<rule-name>> [key=value ...])`. The activation says what brought the skill in: the user typed `/linkedinify-setup`, its description matched, or a rule named it.
- At each meaningful boundary, `toolkit telemetry event "$RUN" <event> [key=value ...]`, with the shared event names: `step_started` and `step_finished` (`step=`, `status=done|blocked|failed|skipped`, `unit=` when the work has units), `delegated`, `asked_user`, `blocked` (`reason=` from the list below), `side_effect` (`kind=commit|push|comment|pr|issue|label|review`, `count=`), `verified` (`pass=`, `fail=`, `untested=`).
- **Event points for this skill.** `step_started` and `step_finished` with `step=install`, `init`, `login`, `priorities`, or `verify`; `asked_user` when the user must log in or confirm priorities; `blocked reason=sign-in-required` when login is still required and `blocked reason=not-ready` when Python, uv, or the clone is missing; `verified pass=<dry-run commands that succeeded> fail=<dry-run commands that failed>` before finishing. Record counts and statuses only. Never record a home path, metro, headline, host, or session detail.
- Before the final report, `toolkit telemetry finish "$RUN" --status done|blocked|failed|skipped|cancelled [--reason <reason>]`. Reasons: `sign-in-required`, `human-decision`, `permission`, `auth`, `merge-conflict`, `ci-timeout`, `bot-timeout`, `tool-error`, `not-ready`, `cancelled`, `other`.
- Record facts about the run only: names, counts, statuses, durations, identifiers such as an issue number or commit SHA. Never record prompts, message or comment bodies, command output, file contents, credentials, tokens, browser or session data, or personal data. The command rejects keys that name such content.
- **Run journal.** `toolkit observability status linkedinify-setup` shows the effective level: `disabled` (nothing is written), `metrics` (the compact events above), `journal` (metrics plus a local run journal with a start manifest, the event stream, per-step reports, an artifact index, and a finish record), or `evidence` (journal plus redacted evidence files). The same `start`, `event`, and `finish` commands feed every level, so nothing here changes with the level. At `journal` and above, also run `toolkit telemetry step-report "$RUN" step=<step> status=<done|blocked|failed|skipped> [unit=<unit>] [summary=<one or two sentences>] [active_s=<n>] [wait_s=<n>] [wait_kind=<ci|bot|human|deploy>] [reason=<reason>] [retries=<n>] [side_effects=<kind=count ...>] [pass=<n>] [fail=<n>] [untested=<n>] [evidence=<references>] [artifacts=<names>]` for each step report (a subagent's or a step's structured results), `toolkit telemetry artifact "$RUN" --kind <screenshot|log|report|table|diff|other> --path <file> [step=<step>] [unit=<unit>]` for each artifact (a reference only; a copy is made only with `--evidence --redacted` at the `evidence` level), and `--parent "$RUN"` on a child run's `telemetry start` for a delegated agent or step that records its own run. Pass `--pr <number> --pr-head <sha>` to `start` or `finish` when a pull request applies; leave them out otherwise, never invent one. A rule that brought this item in is recorded as the activation (`--activation rule:<rule-name>`); rules record nothing themselves.
