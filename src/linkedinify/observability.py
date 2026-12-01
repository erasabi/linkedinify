"""status / explain / tail / weekly markdown report."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from linkedinify.config import AppConfig
from linkedinify.db import (
    count_by_status,
    events_for_lead,
    get_counter,
    get_lead,
    recent_events,
    session,
)
from linkedinify.tools.network_manager.queueing import parse_iso_date, utc_today, week_number
from linkedinify.tools.network_manager.worker import current_budget, ensure_program_start, normalize_stored_invites

console = Console()


def print_status(cfg: AppConfig) -> None:
    budget = current_budget(cfg)
    with session(cfg.db_path) as conn:
        normalize_stored_invites(conn)
        counts = count_by_status(conn)
        last_error = conn.execute(
            """
            SELECT timestamp, action, payload_json, mcp_response_json
            FROM events
            WHERE action IN ('limit_modal', 'circuit_open', 'send')
               OR mcp_response_json LIKE '%send_failed%'
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
        last_run = conn.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT 1"
        ).fetchone()

    table = Table(title="linkedinify status")
    table.add_column("Field")
    table.add_column("Value")
    table.add_row("Queue depth", str(counts.get("queued", 0)))
    table.add_row("Discovered / skipped", f"{counts.get('discovered', 0)} / {counts.get('skipped', 0)}")
    table.add_row("Sent / request sent / accepted", f"{counts.get('sent', 0)} / {counts.get('pending', 0) + counts.get('connected', 0)} / {counts.get('accepted', 0)}")
    table.add_row("Failed", str(counts.get("failed", 0)))
    table.add_row("Sent today", f"{budget.already_sent_today} / {budget.daily_cap}")
    table.add_row("Sent this week", f"{budget.already_sent_this_week} / {budget.weekly_cap}")
    table.add_row("Notes remaining (month)", str(budget.notes_remaining))
    table.add_row("Circuit breaker", "OPEN: " + (budget.circuit_reason or "") if budget.circuit_open else "closed")
    if last_run:
        table.add_row("Last run", f"{last_run['kind']} {last_run['started_at']} stop={last_run['stop_reason']}")
    if last_error:
        table.add_row("Last event", f"{last_error['timestamp']} {last_error['action']}")
    from linkedinify.catchup import _last_discover, catch_up_due

    last = _last_discover(cfg)
    if last is None:
        table.add_row("Last discover", "never")
    else:
        hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        table.add_row("Last discover", f"{hours:.1f}h ago")
    table.add_row("Catch-up", "due" if catch_up_due(cfg) else "not due")
    from linkedinify.config import looks_like_live_priorities, priorities_file

    p = priorities_file(cfg)
    if p.is_file() and looks_like_live_priorities(p):
        pri_state = "ok"
    else:
        pri_state = "missing — run: linkedinify priorities init"
    table.add_row("Search priorities", f"{p} ({pri_state})")
    console.print(table)


def print_explain(cfg: AppConfig, lead_id: int) -> None:
    with session(cfg.db_path) as conn:
        lead = get_lead(conn, lead_id)
        events = events_for_lead(conn, lead_id) if lead else []
    if not lead:
        console.print(f"[red]No lead {lead_id}[/red]")
        return

    scores = lead.get("scores_json") or "{}"
    try:
        scores_obj = json.loads(scores)
    except json.JSONDecodeError:
        scores_obj = scores

    table = Table(title=f"Lead {lead_id}")
    table.add_column("Field")
    table.add_column("Value")
    for key in (
        "name",
        "title",
        "company",
        "location",
        "degree",
        "source",
        "source_detail",
        "company_type",
        "tier",
        "status",
        "linkedin_url",
        "rationale",
    ):
        table.add_row(key, str(lead.get(key) or ""))
    table.add_row("scores", json.dumps(scores_obj, indent=2))
    console.print(table)

    ev = Table(title="Event timeline")
    ev.add_column("When")
    ev.add_column("Action")
    ev.add_column("Tool")
    ev.add_column("Payload")
    for event in events:
        ev.add_row(
            str(event.get("timestamp")),
            str(event.get("action")),
            str(event.get("mcp_tool") or ""),
            (event.get("payload_json") or "")[:180],
        )
    console.print(ev)


def tail_logs(cfg: AppConfig, *, follow: bool = False, lines: int = 40) -> None:
    path = cfg.log_path
    if not path.exists():
        console.print(f"[yellow]No log file yet at {path}[/yellow]")
        return
    text = path.read_text().splitlines()
    for line in text[-lines:]:
        console.print(line)
    if not follow:
        return
    with path.open() as fh:
        fh.seek(0, 2)
        try:
            while True:
                line = fh.readline()
                if line:
                    console.print(line.rstrip())
                else:
                    import time

                    time.sleep(0.4)
        except KeyboardInterrupt:
            return


def generate_weekly_report(cfg: AppConfig, *, as_of: datetime | None = None) -> Path:
    as_of = as_of or datetime.now(timezone.utc)
    start = as_of - timedelta(days=7)
    program_start = ensure_program_start(cfg)
    week = week_number(program_start, as_of.date())

    with session(cfg.db_path) as conn:
        leads = [dict(r) for r in conn.execute("SELECT * FROM leads").fetchall()]
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM events WHERE timestamp >= ?", (start.isoformat(),)
            ).fetchall()
        ]
        sent_week = int(get_counter(conn, f"sent_week:{program_start.isoformat()}:w{week}", "0") or 0)
        accepted = int(get_counter(conn, "accepted_total", "0") or 0)
        sent_total = int(get_counter(conn, "sent_total", "0") or 0)

    sources = Counter(str(l.get("source") or "unknown") for l in leads)
    tiers = Counter(str(l.get("tier") or "?") for l in leads if l.get("status") == "queued")
    statuses = Counter(str(l.get("status") or "?") for l in leads)
    send_events = [e for e in events if e.get("action") in {"send", "send.dry_run"}]
    acceptance = (accepted / sent_total * 100) if sent_total else 0.0

    atlanta_share = 0.0
    scored = [l for l in leads if l.get("scores_json")]
    if scored:
        atlanta_hits = 0
        for lead in scored:
            try:
                scores = json.loads(lead["scores_json"] or "{}")
            except json.JSONDecodeError:
                continue
            if float(scores.get("atlanta") or 0) > 0 or float(scores.get("remote") or 0) > 0:
                atlanta_hits += 1
        atlanta_share = atlanta_hits / len(scored) * 100

    ab = sum(tiers.get(t, 0) for t in ("A", "B"))
    queued = sum(tiers.values()) or 1
    ab_share = ab / queued * 100

    tweaks = []
    if acceptance and acceptance < 25:
        tweaks.append("Acceptance below 25% — tighten to your home metro and tier A, and stay at the daily cap.")
    if atlanta_share < 60:
        tweaks.append("Home-metro and remote share of scored leads is under 60% — raise trait 1 in search_priorities.txt.")
    if ab_share < 50:
        tweaks.append(
            "Fewer than half of queued leads are A/B — tighten traits or roles in queries/search_priorities.txt."
        )
    if not tweaks:
        tweaks.append(
            "Keep current mix; tune queries/search_priorities.txt only after a clean week with no limit modals."
        )

    day = as_of.date().isoformat()
    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.reports_dir / f"{day}.md"
    body = f"""# Weekly report {day}

Program week **{week}** (since {program_start.isoformat()}). Window: last 7 days.

## Volume

| Metric | Value |
|---|---|
| Sends this program week | {sent_week} |
| Send/dry-run events (7d) | {len(send_events)} |
| Lifetime sent | {sent_total} |
| Lifetime accepted / connected | {accepted} |
| Acceptance rate | {acceptance:.1f}% |

## Funnel

| Status | Count |
|---|---|
"""
    for status, n in sorted(statuses.items()):
        body += f"| {status} | {n} |\n"

    body += "\n## Queue mix\n\n| Tier | Queued |\n|---|---|\n"
    for tier in ("A", "B", "C"):
        body += f"| {tier} | {tiers.get(tier, 0)} |\n"
    body += f"\nA/B share of queue: **{ab_share:.0f}%**. Home-metro or remote scored leads: **{atlanta_share:.0f}%**.\n"

    body += "\n## Sources\n\n| Source | Leads |\n|---|---|\n"
    for source, n in sources.most_common():
        body += f"| {source} | {n} |\n"

    body += "\n## Recommended query tweaks\n\n"
    for item in tweaks:
        body += f"- {item}\n"

    path.write_text(body)
    return path
