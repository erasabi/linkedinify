# Maintenance

| Task | Command |
|------|---------|
| Status | `linkedinify status` |
| Why a lead | `… explain <id>` |
| Logs | `… tail -n 80` or `journalctl --user -u linkedinify -f` |
| Weekly report | `… report` |
| Update this install | `git pull` in the clone, then `.venv/bin/pip install -e .` and `linkedinify init` |
| Record a manual invite | `linkedinify queue apply --sent <id>` |
| List leads | `linkedinify leads --status queued` |
| Queue snapshot (send handoff) | `linkedinify export --queue` |
| Full snapshot (backup / cutover) | `linkedinify export --full` |
| Import send results | `linkedinify import path/to/file.results.json` |
| Catch-up (laptop) | `linkedinify catch-up` |
| Re-score stored leads | `linkedinify rescore` (skipped/queued; uses current title rules and the search query when the title is missing) |
| Apply recruiter name-origin weight to stored scores | `linkedinify rescore-names` (once; hiring-leader rows are skipped; safe to repeat) |
| Refresh inbound-message chart | `linkedinify messages sync` (host LinkedIn profile). Or `linkedinify messages import threads.json` with `{id, started_on}` rows |
| Record a batch of outcomes | `linkedinify queue apply-batch batch.json` |
| Sync a browser batch log | `linkedinify queue apply-batch batch-connect-log.json` |
| Re-queue failed/skipped recruiters | `linkedinify queue restore` (tiered leads only; not pending/already connected) |
| Public search (no session) | `linkedinify discover search --public --limit 15` |
| Dashboard (browser) | `linkedinify dashboard` (or restart `linkedinify-dashboard` on a host). The title row shows this LinkedIn login's display name (`profile.name` in config). **Export send queue** downloads `linkedinify-queue.json` for `linkedin-send-queue`. **Import send results** applies the sibling `.results.json` from that skill (same as `linkedinify import`). A full snapshot still uses `linkedinify import --full`. **Edit search priorities** changes the live priorities file (titles and numbered traits). **New connections** chart = LinkedIn 1st-degree adds since `program_start` (live connections list snapshot in `linkedin_growth_days`), not already-connected-at-invite rows. **Inbound messages** chart = threads the other person started (`message_inbound_days`), toggle months / weeks / days. Metric chips hide leads that score 0 on any selected metric and sort by those metrics, then composite. Click a row for rationale, score bars, note preview, and the MCP event timeline. Auto-refresh is 15s. |

Discover timer: `linkedinify-discover.timer` (10:15 local, ±15m jitter). Each search run executes `queries_per_run` short title+location queries (default 4) then seeds. Target: **~100 new valid queued leads/week**. The discover unit has a **90 minute** `RuntimeMaxSec` so a hung browser cannot block the timer for days. Cap profile enrich with `max_enrich_per_run`.

Invite check: `linkedinify-reconcile.timer` (~18:30 local) re-reads **Request sent** profiles (pending only; junk-name queued rows do not consume the cap) and flips them to **Accepted** when LinkedIn shows 1st-degree. Manual run: `linkedinify reconcile --force`. After a live connections-list pass: `linkedinify queue apply --accepted id,id`.

Manual or skill-driven invites: `linkedinify queue list` (tier A, then B, then C, by composite) then `linkedinify queue apply --sent id,id --already id,id --email id,id`. `--sent` sets **Request sent** (`pending`) and counts toward `weekly_hard_stop`. `--already` sets **Already connected**. `--email` sets **Skipped** when LinkedIn requires their email. The `linkedin-send-queue` skill in `.skillshare/skills/` sends the remaining queue in the agent's browser and applies those outcomes with `linkedinify` on `PATH`.

### Cut over an identity

Stop discover and catch-up on the install you are leaving. `linkedinify export --full` there. On the destination, `linkedinify import --full --force` that file, then complete MCP login on that machine. `linkedinify export --queue` when a send handoff needs a file. Do not leave two installs discovering for the same login.

After init, confirm Linux timers with `systemctl --user list-timers 'linkedinify-*'` (NEXT should not be `-`) and that `linkedinify.service` is disabled. MCP should be the pinned tool, not `@latest`: `uv tool list` shows `mcp-server-linkedin v4.28.0`. `scripts/mcp-stdio-smoke.py` fails if a banner leaks onto stdout.

Live `linkedinify discover search` prints each query, result count, and each profile enrich to the terminal so a quiet wait is not a hang. Each scored person is written to the database immediately, so the dashboard (auto-refresh 15s) fills during the run. Chromium opening and closing for every MCP call is expected. People found by a recruiter people-search are scored even when LinkedIn omitted the headline. `linkedinify rescore` reapplies that to rows already stored. If live search hits a login or rate-limit wall, it falls back to public DuckDuckGo search automatically. Force that path with `--public`.
