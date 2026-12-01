# Folder layout

| Path | Purpose |
|------|---------|
| `src/linkedinify/` | Shared runtime: CLI, config, database, messages, catch-up, dashboard shell |
| `src/linkedinify/tools/network_manager/` | Discover, score, queue, and connect |
| `src/linkedinify/static/dashboard.html` | Dashboard. The Network page is the current tool page |
| `config.example.yaml` | Product defaults. `linkedinify init` copies it into the home config |
| `queries/search_priorities.template.txt` | Priorities file format |
| `seeds/staffing_companies.example.json` | Empty staffing-company list |
| `systemd/` | Unit templates. `@BIN@` is filled in by `linkedinify init` |
| `scripts/install-local.sh` | Venv, editable install, then `linkedinify init` |
| `scripts/mcp-linkedin.sh` | MCP launcher |
| `.skillshare/skills/linkedin-send-queue/` | Network-manager workflow for any agent tool skillshare syncs |
| `.skillshare/skills/linkedinify-setup/` | Agent workflow for first install |
| `docs/guide/` | Person-facing guide: install, usage, features, session, limits |
| `docs/operations/` | Operator topics: services, architecture, paths, timers, failures |
| `LICENSE` | MIT license |
| `CONTRIBUTING.md` | How to test and open a change |
| `SECURITY.md` | How to report a vulnerability |

This machine, outside git:

| Path | Purpose |
|------|---------|
| `~/.config/linkedinify/config.yaml` | Live config for this person |
| `~/.config/linkedinify/queries/search_priorities.txt` | Live search priorities |
| `~/.config/linkedinify/seeds/staffing_companies.json` | Live staffing-company list |
| `~/.config/linkedinify/profile-copy.md` | Optional profile draft |
| `~/.config/linkedinify/env` | `LINKEDINIFY_CONFIG` and `LINKEDINIFY_DB` for the wrapper |
| `~/.local/share/linkedinify/` | Database, logs, and reports after init |
| `~/.local/bin/linkedinify` | Wrapper that loads the env file |
| `~/.linkedin-mcp/profile/` | Logged-in browser profile |
