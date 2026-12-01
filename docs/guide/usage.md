# Usage

Commands below assume `linkedinify` is on `PATH` (`~/.local/bin` after init, or `.venv/bin/linkedinify`).

## See the queue

```bash
linkedinify status
linkedinify leads --status queued
linkedinify queue list
linkedinify explain 1
linkedinify tail -n 50
```

`explain` prints why one lead scored the way it did. `tail` prints recent events.

The dashboard is the same queue in a browser:

```bash
linkedinify dashboard
```

Default address: `http://127.0.0.1:8766`. The Network page shows the queue, scores, send budget, and session history. **Export send queue** downloads a snapshot. **Import send results** applies a results file. **Edit search priorities** changes the live priorities file.

## Discover

Preview the searches, then run them:

```bash
linkedinify discover plan
linkedinify discover search --limit 15
linkedinify discover seeds --limit 10
linkedinify discover sidebars --from-url https://www.linkedin.com/in/example/
```

`--dry-run` uses fixture payloads and does not touch LinkedIn. `--public` forces public web search when you have no session. A live search falls back to that public path on its own when LinkedIn shows a login or rate-limit wall.

`discover search` runs several short queries per run (`discovery.queries_per_run`, default 4): home metro first, then remote, then the rest.

## Record invites you sent

This app does not send invites by itself. The send daemon stays off. After you invite someone on LinkedIn:

```bash
linkedinify queue apply --sent 12,15
linkedinify queue apply --already 16 --email 17
linkedinify queue apply --accepted 12
```

`--sent` marks **Request sent** and counts toward the weekly cap. `--already` means they were already a connection. `--email` means LinkedIn asked for an email address, so the lead is skipped. `--accepted` marks a sent invite that is now 1st-degree.

To hand the queue to another tool, export a snapshot and later import the results:

```bash
linkedinify export --queue
linkedinify import ./queue-snapshot.results.json
```

The network-manager skill [`.skillshare/skills/linkedin-send-queue/SKILL.md`](../../.skillshare/skills/linkedin-send-queue/SKILL.md) sends the queued leads from a signed-in browser and writes the outcomes back. Its committed default talks to `linkedinify` on `PATH`.

## Reports and catch-up

```bash
linkedinify report
linkedinify catch-up
linkedinify rescore
```

`report` writes a markdown file under the reports directory. `catch-up` discovers and reconciles when this machine is awake, online, and due. `rescore` reapplies the current rules to stored leads.

Timers installed by init run discover, reconcile, and catch-up without a terminal. Details: [../operations/maintenance.md](../operations/maintenance.md).
