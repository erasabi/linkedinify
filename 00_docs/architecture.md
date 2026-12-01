# Architecture

```
search priorities + staffing seeds → discover (session search, else public search)
                         → scorer
                         → SQLite queued leads
                         → manual invite → queue apply --sent
```

The install is one runtime for one LinkedIn person. The CLI, the dashboard, and the timers are that runtime. `network-manager` is the tool that owns discover, score, queue, and connect. Messages and catch-up stay in the shared runtime. The dashboard is one app; the Network page is the page this tool fills. Later tools add a page each.

| Piece | What it is |
|-------|------------|
| `linkedinify` CLI | Same command names as before, plus `linkedinify init` |
| `scripts/mcp-linkedin.sh` | `uvx mcp-server-linkedin`, plus Xvfb when `DISPLAY` is empty |
| SQLite | Lead and event audit trail |
| Timers | Discover, reconcile, and catch-up. The send daemon stays off |

`discover search` runs several short queries per run (`queries_per_run`). Session search runs first. Login and rate-limit walls fall back to public `site:linkedin.com/in` search. `linkedinify discover plan` prints the queries. The dashboard on `127.0.0.1:8766` shows the queue for this login.
