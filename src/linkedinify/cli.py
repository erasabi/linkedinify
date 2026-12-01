"""linkedinify CLI."""

from __future__ import annotations

import json
from pathlib import Path

import click

from linkedinify import __version__
from linkedinify.config import load_config, scoring_weights, targets
from linkedinify.db import (
    apply_accepted,
    apply_browser_queue,
    queued_leads,
    record_inbound_threads,
    restore_failed_skipped_to_queue,
    session,
)
from linkedinify.tools.network_manager.discovery import discover_search, discover_seeds, discover_sidebars
from linkedinify.logging_setup import setup_logging
from linkedinify.mcp_client import LinkedInMcp
from linkedinify.messages import MessageSyncError, fetch_inbound_threads
from linkedinify.observability import generate_weekly_report, print_explain, print_status, tail_logs
from linkedinify.tools.network_manager.scorer import apply_stored_name_factors, rescore_stored_leads
from linkedinify.tools.network_manager.worker import (
    _record_send_counters,
    normalize_stored_invites,
    reconcile_invites,
    send_daemon,
    send_run_once,
)


def _ctx_config(ctx: click.Context):
    cfg = load_config(ctx.obj.get("config") if ctx.obj else None)
    setup_logging(cfg.log_path)
    with session(cfg.db_path) as conn:  # ensure schema
        conn.execute("SELECT 1")
    return cfg


def _mcp(cfg, dry_run: bool) -> LinkedInMcp:
    return LinkedInMcp(cfg, dry_run=dry_run)


def _print_counts(title: str, counts: object) -> None:
    from linkedinify.ui import print_kv_table

    if isinstance(counts, dict):
        print_kv_table(title, counts)
    else:
        _print_counts("Result", counts)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__)
@click.option("--config", type=click.Path(exists=False), default=None, help="Path to config.yaml")
@click.pass_context
def main(ctx: click.Context, config: str | None) -> None:
    """Discover and score LinkedIn recruiter leads. Invites are sent manually."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = config


@main.group()
def discover() -> None:
    """Find and score recruiter leads."""


@discover.command("search")
@click.option("--priorities-file", type=click.Path(), default=None, help="Override queries/search_priorities.txt")
@click.option("--query-file", type=click.Path(), default=None, help="Legacy: one Boolean query per line")
@click.option("--dry-run", is_flag=True, help="Use fixture MCP payloads; no live LinkedIn")
@click.option("--public", is_flag=True, help="Search via DuckDuckGo (no LinkedIn session)")
@click.option("--limit", type=int, default=None, help="Max people to keep from this query")
@click.pass_context
def discover_search_cmd(
    ctx: click.Context,
    priorities_file: str | None,
    query_file: str | None,
    dry_run: bool,
    public: bool,
    limit: int | None,
) -> None:
    cfg = _ctx_config(ctx)
    disc = cfg.raw.setdefault("discovery", {})
    if priorities_file:
        disc["priorities_file"] = priorities_file
    if query_file:
        disc["query_file"] = query_file
    stats = discover_search(
        cfg,
        _mcp(cfg, dry_run or cfg.dry_run_default),
        limit=limit,
        public=public,
    )
    _print_counts("Discover search", stats)


@main.group()
def priorities() -> None:
    """Per-instance search priorities (not the git clone defaults)."""


@priorities.command("init")
@click.option(
    "--from",
    "from_path",
    type=click.Path(exists=True, dir_okay=False),
    default=None,
    help="Copy an existing search_priorities.txt (e.g. from a remote fleet checkout)",
)
@click.option("--force", is_flag=True, help="Replace an existing instance priorities file")
@click.pass_context
def priorities_init_cmd(ctx: click.Context, from_path: str | None, force: bool) -> None:
    """Interview (or --from) to write ~/.config/linkedinify/queries/search_priorities.txt."""
    from linkedinify.config import looks_like_live_priorities, xdg_priorities_path
    from linkedinify.tools.network_manager.priorities_setup import (
        init_instance_priorities,
        print_discover_plan,
        print_next_steps,
        print_saved_file,
    )

    cfg = _ctx_config(ctx)
    dest = xdg_priorities_path()
    already = dest.is_file() and looks_like_live_priorities(dest) and not force and from_path is None
    dest = init_instance_priorities(cfg, from_path=Path(from_path) if from_path else None, force=force)
    print_saved_file(dest)
    print_discover_plan(cfg)
    print_next_steps(already_existed=already)


@priorities.command("path")
@click.pass_context
def priorities_path_cmd(ctx: click.Context) -> None:
    """Print the configured priorities file path and whether it exists."""
    from linkedinify.config import priorities_file

    cfg = _ctx_config(ctx)
    path = priorities_file(cfg)
    click.echo(f"{path}\t{'ok' if path.is_file() else 'missing'}")


@discover.command("plan")
@click.option("--priorities-file", type=click.Path(), default=None)
@click.pass_context
def discover_plan_cmd(ctx: click.Context, priorities_file: str | None) -> None:
    """Print Boolean queries built from numbered priority lists (for review/tuning)."""
    from linkedinify.tools.network_manager.priorities_setup import print_discover_plan

    cfg = _ctx_config(ctx)
    if priorities_file:
        cfg.raw.setdefault("discovery", {})["priorities_file"] = priorities_file
    print_discover_plan(cfg)


@discover.command("seeds")
@click.option("--dry-run", is_flag=True)
@click.option("--public", is_flag=True, help="Search via DuckDuckGo (no LinkedIn session)")
@click.option("--limit", type=int, default=None, help="Max people per seed company")
@click.pass_context
def discover_seeds_cmd(ctx: click.Context, dry_run: bool, public: bool, limit: int | None) -> None:
    cfg = _ctx_config(ctx)
    stats = discover_seeds(
        cfg,
        _mcp(cfg, dry_run or cfg.dry_run_default),
        limit=limit,
        public=public,
    )
    _print_counts("Discover", stats)


@discover.command("sidebars")
@click.option("--from-url", required=True, help="Recruiter profile URL or username to harvest from")
@click.option("--dry-run", is_flag=True)
@click.option("--limit", type=int, default=None)
@click.pass_context
def discover_sidebars_cmd(ctx: click.Context, from_url: str, dry_run: bool, limit: int | None) -> None:
    cfg = _ctx_config(ctx)
    stats = discover_sidebars(cfg, _mcp(cfg, dry_run or cfg.dry_run_default), from_url=from_url, limit=limit)
    _print_counts("Discover", stats)


@main.group()
def send() -> None:
    """Disabled: connection requests are manual (queue apply)."""


@send.command("run-once")
@click.option("--dry-run", is_flag=True, help="Ignored — automated sends are disabled")
@click.pass_context
def send_once_cmd(ctx: click.Context, dry_run: bool) -> None:
    cfg = _ctx_config(ctx)
    result = send_run_once(cfg, _mcp(cfg, True), dry_run=dry_run or cfg.dry_run_default)
    click.echo(result["stop_reason"])


@send.command("daemon")
@click.option("--dry-run", is_flag=True, help="Ignored — automated sends are disabled")
@click.pass_context
def send_daemon_cmd(ctx: click.Context, dry_run: bool) -> None:
    cfg = _ctx_config(ctx)
    result = send_daemon(cfg, _mcp(cfg, True), dry_run=dry_run or cfg.dry_run_default)
    click.echo(result["stop_reason"])


@main.command("reconcile")
@click.option("--dry-run", is_flag=True, help="Do not open LinkedIn; only relabel legacy connected rows")
@click.option("--force", is_flag=True, help="Ignore the minimum hours between checks")
@click.option("--limit", type=int, default=None, help="Max outstanding invites to re-read")
@click.pass_context
def reconcile_cmd(ctx: click.Context, dry_run: bool, force: bool, limit: int | None) -> None:
    """Re-check outstanding invites and mark ones that are now 1st-degree."""
    cfg = _ctx_config(ctx)
    live_dry = dry_run or cfg.dry_run_default
    if live_dry:
        with session(cfg.db_path) as conn:
            relabeled = normalize_stored_invites(conn)
        click.echo({"relabeled": relabeled, "dry_run": True})
        return
    result = reconcile_invites(cfg, _mcp(cfg, False), limit=limit, force=force)
    click.echo(result)


def _id_list(raw: str) -> list[int]:
    if not raw.strip():
        return []
    return [int(part) for part in raw.split(",") if part.strip()]


@main.group()
def queue() -> None:
    """List the send queue and record browser invite outcomes."""


@queue.command("list")
@click.pass_context
def queue_list_cmd(ctx: click.Context) -> None:
    """Print queued leads as TSV: id, tier, score, username, name."""
    cfg = _ctx_config(ctx)
    import json

    with session(cfg.db_path) as conn:
        rows = queued_leads(conn)
    click.echo("id\ttier\tscore\tusername\tname")
    for row in rows:
        scores = json.loads(row.get("scores_json") or "{}")
        username = row.get("username") or ""
        click.echo(
            f"{row['id']}\t{row.get('tier') or ''}\t{scores.get('composite', '')}\t{username}\t{row.get('name') or ''}"
        )


@queue.command("apply")
@click.option("--sent", default="", help="Comma-separated lead ids whose invite you submitted")
@click.option("--already", default="", help="Comma-separated lead ids already 1st-degree")
@click.option("--email", default="", help="Comma-separated lead ids LinkedIn gated on an email")
@click.option("--accepted", default="", help="Comma-separated pending ids that are now 1st-degree")
@click.pass_context
def queue_apply_cmd(ctx: click.Context, sent: str, already: str, email: str, accepted: str) -> None:
    """Record a manual invite. --sent becomes pending (dashboard: Request sent)."""
    cfg = _ctx_config(ctx)
    with session(cfg.db_path) as conn:
        counts = apply_browser_queue(
            conn,
            sent_ids=_id_list(sent),
            already_ids=_id_list(already),
            email_ids=_id_list(email),
        )
        counts["accepted"] = apply_accepted(conn, _id_list(accepted))
    for _ in range(counts["sent"]):
        _record_send_counters(cfg, note=False)
    _print_counts("Result", counts)


@queue.command("apply-batch")
@click.argument(
    "path",
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
)
@click.pass_context
def queue_apply_batch_cmd(ctx: click.Context, path: Path) -> None:
    """Apply sent/already/email ids from a JSON file (e.g. batch-connect-log.json)."""
    cfg = _ctx_config(ctx)
    data = json.loads(path.read_text())
    sent = [int(x) for x in data.get("sent") or []]
    already = [int(x) for x in data.get("already") or []]
    email = [int(x) for x in data.get("email") or []]
    accepted = [int(x) for x in data.get("accepted") or []]
    with session(cfg.db_path) as conn:
        counts = apply_browser_queue(
            conn,
            sent_ids=sent,
            already_ids=already,
            email_ids=email,
        )
        counts["accepted"] = apply_accepted(conn, accepted)
    for _ in range(counts["sent"]):
        _record_send_counters(cfg, note=False)
    _print_counts("Result", counts)


@queue.command("restore")
@click.pass_context
def queue_restore_cmd(ctx: click.Context) -> None:
    """Re-queue tiered leads in failed/skipped (not yet request-sent)."""
    cfg = _ctx_config(ctx)
    with session(cfg.db_path) as conn:
        counts = restore_failed_skipped_to_queue(conn)
    _print_counts("Result", counts)


@main.group()
def messages() -> None:
    """Record inbound LinkedIn threads for the dashboard chart."""


@messages.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def messages_import_cmd(ctx: click.Context, path: Path) -> None:
    """Import [{id, started_on}] JSON. Known thread ids are skipped."""
    data = json.loads(path.read_text())
    threads = data.get("threads") if isinstance(data, dict) else data
    cfg = _ctx_config(ctx)
    with session(cfg.db_path) as conn:
        click.echo(record_inbound_threads(conn, list(threads or [])))


@messages.command("sync")
@click.pass_context
def messages_sync_cmd(ctx: click.Context) -> None:
    """Read the host LinkedIn session and record new inbound thread starts."""
    cfg = _ctx_config(ctx)
    try:
        threads = fetch_inbound_threads()
    except MessageSyncError as exc:
        raise click.ClickException(str(exc)) from exc
    with session(cfg.db_path) as conn:
        counts = record_inbound_threads(conn, threads)
    counts["fetched"] = len(threads)
    _print_counts("Result", counts)


@main.command("rescore")
@click.pass_context
def rescore_cmd(ctx: click.Context) -> None:
    """Re-score skipped/queued leads (empty titles, recruiting manager, current tokens)."""
    cfg = _ctx_config(ctx)
    with session(cfg.db_path) as conn:
        counts = rescore_stored_leads(conn, weights=scoring_weights(cfg), targets=targets(cfg))
    _print_counts("Rescore", counts)


@main.command("rescore-names")
@click.pass_context
def rescore_names_cmd(ctx: click.Context) -> None:
    """Apply the recruiter name-origin weight to stored composites once."""
    cfg = _ctx_config(ctx)
    factor = float(cfg.section("scoring").get("name_origin_factor", 0.25))
    with session(cfg.db_path) as conn:
        counts = apply_stored_name_factors(conn, factor=factor)
    _print_counts("Result", counts)


@main.command("status")
@click.pass_context
def status_cmd(ctx: click.Context) -> None:
    print_status(_ctx_config(ctx))


@main.command("explain")
@click.argument("lead_id", type=int)
@click.pass_context
def explain_cmd(ctx: click.Context, lead_id: int) -> None:
    print_explain(_ctx_config(ctx), lead_id)


@main.command("tail")
@click.option("--follow", "-f", is_flag=True)
@click.option("--lines", "-n", type=int, default=40)
@click.pass_context
def tail_cmd(ctx: click.Context, follow: bool, lines: int) -> None:
    tail_logs(_ctx_config(ctx), follow=follow, lines=lines)


@main.command("report")
@click.pass_context
def report_cmd(ctx: click.Context) -> None:
    path = generate_weekly_report(_ctx_config(ctx))
    click.echo(f"Wrote {path}")


@main.command("leads")
@click.option("--status", "status_filter", default=None, help="Filter by lead status")
@click.option("--tier", default=None, help="Filter by tier A, B, or C")
@click.option("--json", "as_json", is_flag=True, help="Print JSON instead of TSV")
@click.pass_context
def leads_cmd(ctx: click.Context, status_filter: str | None, tier: str | None, as_json: bool) -> None:
    """List leads (tier, then composite), the same order as the dashboard table."""
    cfg = _ctx_config(ctx)
    clauses = ["1=1"]
    params: list[object] = []
    if status_filter:
        clauses.append("status = ?")
        params.append(status_filter)
    if tier:
        clauses.append("tier = ?")
        params.append(tier)
    where = " AND ".join(clauses)
    with session(cfg.db_path) as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                f"""
                SELECT id, tier, username, name, status, scores_json FROM leads
                WHERE {where}
                ORDER BY
                    CASE tier WHEN 'A' THEN 0 WHEN 'B' THEN 1 WHEN 'C' THEN 2 ELSE 3 END,
                    json_extract(scores_json, '$.composite') DESC,
                    id ASC
                """,
                params,
            )
        ]
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    click.echo("id\ttier\tstatus\tscore\tusername\tname")
    for row in rows:
        scores = json.loads(row.get("scores_json") or "{}")
        click.echo(
            f"{row['id']}\t{row.get('tier') or ''}\t{row.get('status') or ''}\t"
            f"{scores.get('composite', '')}\t{row.get('username') or ''}\t{row.get('name') or ''}"
        )


@main.command("export")
@click.option("--queue", "kind_queue", is_flag=True, help="Queue snapshot for a send handoff")
@click.option("--full", "kind_full", is_flag=True, help="Full snapshot for backup or cutover")
@click.argument("path", type=click.Path(path_type=Path), required=False)
@click.pass_context
def export_cmd(ctx: click.Context, kind_queue: bool, kind_full: bool, path: Path | None) -> None:
    """Write a queue snapshot or a full snapshot. Pass exactly one of --queue or --full."""
    if kind_queue == kind_full:
        raise click.UsageError("pass exactly one of --queue or --full")
    cfg = _ctx_config(ctx)
    from linkedinify.tools.network_manager.snapshot import export_full, export_queue, write_doc

    if path is None:
        path = cfg.db_path.parent / ("queue-snapshot.json" if kind_queue else "full-snapshot.json")
    doc = export_queue(cfg) if kind_queue else export_full(cfg)
    write_doc(doc, path)
    click.echo(path)


@main.command("import")
@click.argument("path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--full", "as_full", is_flag=True, help="Restore or cut over from a full snapshot")
@click.option("--force", is_flag=True, help="Allow --full onto an instance that already has leads")
@click.pass_context
def import_cmd(ctx: click.Context, path: Path, as_full: bool, force: bool) -> None:
    """Apply a results file or snapshot. --full restores a full snapshot (needs --force if the DB is not empty)."""
    cfg = _ctx_config(ctx)
    from linkedinify.tools.network_manager.snapshot import apply_outcomes, import_full, load_doc

    doc = load_doc(path)
    try:
        if as_full:
            counts = import_full(cfg, doc, force=force)
        else:
            counts = apply_outcomes(cfg, doc)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    _print_counts("Result", counts)


@main.command("catch-up")
@click.pass_context
def catch_up_cmd(ctx: click.Context) -> None:
    """Discover (and reconcile pending) if the machine is awake, online, and due."""
    from linkedinify.catchup import run_catch_up

    click.echo(run_catch_up(_ctx_config(ctx)))


@main.command("init")
def init_cmd() -> None:
    """Write ~/.config/linkedinify and install the dashboard and timers."""
    from linkedinify.setup_machine import init_machine

    for note in init_machine():
        click.echo(note)
    click.echo("Next: uvx mcp-server-linkedin@latest --login")
    click.echo("Then: linkedinify priorities init")


@main.command("dashboard")
@click.pass_context
def dashboard_cmd(ctx: click.Context) -> None:
    from linkedinify.dashboard import serve

    cfg = _ctx_config(ctx)
    dash = cfg.section("dashboard")
    host = str(dash.get("host") or "127.0.0.1")
    port = int(dash.get("port") or 8766)
    click.echo(f"http://{host}:{port}")
    serve(cfg)
