# Features

## One person per install

Name, metro, headline keywords, search priorities, and the staffing-company list live in `~/.config/linkedinify/`. The repository ships examples and product defaults only. A profile draft, if you keep one, is `~/.config/linkedinify/profile-copy.md` and is not committed.

## Network manager

The tool in `src/linkedinify/tools/network_manager/` discovers people, scores them, and keeps the invite queue. The shared runtime holds config, the database, the MCP client, messages, catch-up, and the dashboard shell. The CLI commands stay top-level (`linkedinify discover`, `linkedinify queue`, and the rest).

## Discover

Each people search is one short title plus an optional location. Priorities are a `recruiters:` or `others:` role line plus numbered traits. Matching any trait can queue a person. More matches score higher. Company seeds are optional searches built from `staffing_companies.json`.

Session search runs first. Login and rate-limit walls fall back to public `site:linkedin.com/in` search.

## Scoring

| Tier | Signal |
|---|---|
| **A** | Home-metro recruiter or hiring lead, or remote plus a strong title match |
| **B** | Other remote, other cities, government, stable employers, or leadership outside the home metro |
| **C** | Role match only |
| Skip | Not a recruiter (and not on the **others** list for that search), already 1st-degree, invite already pending, or a prior hard failure |

The queue is ordered A, then B, then C, highest composite first. `linkedinify explain <id>` prints the rationale.

## Dashboard

One local web app. The Network page is the page this tool fills. Later tools get their own page on the same app. Default bind is `127.0.0.1:8766`.

## Timers

| Schedule | What it runs |
|---|---|
| Daily discover | `discover search`, then `discover seeds` |
| Daily reconcile | Checks **Request sent** profiles and marks 1st-degree as accepted |
| Catch-up | Discover and reconcile when the machine is awake and the last discover is stale |
| Send daemon | Installed unit only. Leave it disabled. Invites are manual |

Linux uses systemd user units. macOS uses LaunchAgents for the dashboard and catch-up. Windows uses Task Scheduler for the dashboard, hourly catch-up, and the two daily jobs.

## Caps

Defaults are conservative for a free LinkedIn account: 8 invites a day, 70 a week, a 48-hour pause after a limit modal or three consecutive send failures. Blank invites are the default. Details and the risks: [limits-and-risk.md](limits-and-risk.md).

## Environment

| Variable | Purpose |
|---|---|
| `LINKEDINIFY_CONFIG` | Config file. Default `~/.config/linkedinify/config.yaml` |
| `LINKEDINIFY_DB` | SQLite path |
| `LINKEDINIFY_DRY_RUN` | `1` forces fixture MCP payloads for discover |
| `LINKEDINIFY_LOG_LEVEL` | `INFO` or `DEBUG` |
| `MCP_COMMAND` / `MCP_ARGS` | Override the MCP server command |
| `UV_HTTP_TIMEOUT` | First-run download timeout. Use `300` |
| `DASHBOARD_HOST` / `DASHBOARD_PORT` | Dashboard bind |

See [`.env.example`](../../.env.example). Do not store a LinkedIn password there.

## Tests

```bash
source .venv/bin/activate
pytest
```
