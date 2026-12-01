"""Rate-limited send worker: run-once or daemon, with circuit breaker."""

from __future__ import annotations

import json
import logging
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from linkedinify.config import AppConfig, limits as limits_section
from linkedinify.db import (
    add_event,
    finish_run,
    get_counter,
    queued_leads,
    session,
    set_counter,
    start_run,
    upsert_lead,
)
from linkedinify.logging_setup import log_event
from linkedinify.mcp_client import LinkedInMcp
from linkedinify.parsers import (
    _apply_identity,
    lead_status_from_connect,
    looks_like_limit,
    looks_like_person_name,
    relationship_from_profile_text,
    username_from_url,
)
from linkedinify.tools.network_manager.queueing import (
    SendBudget,
    daily_cap_for_week,
    parse_iso_date,
    plan_sends,
    utc_today,
    week_number,
)

log = logging.getLogger(__name__)

FAILURE_STATUSES = {
    "send_failed",
    "unavailable",
    "connect_unavailable",
    "follow_only",
    "outcome_unknown",
    "unknown",
}
SUCCESS_STATUSES = {"pending", "connected", "accepted", "already_connected", "dry_run"}
INVITE_OUTSTANDING = {"pending", "connected"}


def _today_key() -> str:
    return utc_today().isoformat()


def _week_key(program_start) -> str:
    week = week_number(program_start, utc_today())
    return f"{program_start.isoformat()}:w{week}"


def _month_key() -> str:
    today = utc_today()
    return f"{today.year:04d}-{today.month:02d}"


def ensure_program_start(cfg: AppConfig) -> Any:
    with session(cfg.db_path) as conn:
        raw = get_counter(conn, "program_start")
        parsed = parse_iso_date(raw)
        if parsed:
            return parsed
        start = utc_today()
        set_counter(conn, "program_start", start.isoformat())
        return start


def current_budget(cfg: AppConfig) -> SendBudget:
    lim = limits_section(cfg)
    program_start = ensure_program_start(cfg)
    week = week_number(program_start, utc_today())
    with session(cfg.db_path) as conn:
        sent_today = int(get_counter(conn, f"sent_day:{_today_key()}", "0") or 0)
        sent_week = int(get_counter(conn, f"sent_week:{_week_key(program_start)}", "0") or 0)
        notes_used = int(get_counter(conn, f"notes_month:{_month_key()}", "0") or 0)
        accepted = int(get_counter(conn, "accepted_total", "0") or 0)
        sent_total = int(get_counter(conn, "sent_total", "0") or 0)
        circuit_until = get_counter(conn, "circuit_until")
        circuit_reason = get_counter(conn, "circuit_reason")

    acceptance = (accepted / sent_total) if sent_total else None
    daily = daily_cap_for_week(week, lim, acceptance)
    notes_remaining = max(0, int(lim.get("notes_per_month", 3)) - notes_used)

    circuit_open = False
    if circuit_until:
        try:
            until = datetime.fromisoformat(circuit_until)
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            circuit_open = until > datetime.now(timezone.utc)
        except ValueError:
            circuit_open = False

    return SendBudget(
        daily_cap=daily,
        weekly_cap=int(lim.get("weekly_hard_stop", 70)),
        already_sent_today=sent_today,
        already_sent_this_week=sent_week,
        notes_remaining=notes_remaining,
        note_score_threshold=float(cfg.section("scoring").get("note_score_threshold", 70)),
        circuit_open=circuit_open,
        circuit_reason=circuit_reason or None,
    )


def open_circuit(cfg: AppConfig, reason: str) -> None:
    hours = int(limits_section(cfg).get("circuit_breaker_hours", 48))
    until = datetime.now(timezone.utc) + timedelta(hours=hours)
    with session(cfg.db_path) as conn:
        set_counter(conn, "circuit_until", until.isoformat())
        set_counter(conn, "circuit_reason", reason)
        add_event(conn, action="circuit_open", payload={"reason": reason, "until": until.isoformat()})
    log_event(log, "circuit.open", reason=reason, until=until.isoformat())


def bump_counter(cfg: AppConfig, key: str, amount: int = 1) -> int:
    with session(cfg.db_path) as conn:
        current = int(get_counter(conn, key, "0") or 0) + amount
        set_counter(conn, key, str(current))
        return current


def _record_send_counters(cfg: AppConfig, *, note: bool) -> None:
    program_start = ensure_program_start(cfg)
    bump_counter(cfg, f"sent_day:{_today_key()}")
    bump_counter(cfg, f"sent_week:{_week_key(program_start)}")
    bump_counter(cfg, "sent_total")
    if note:
        bump_counter(cfg, f"notes_month:{_month_key()}")


def _map_status(mcp_status: str) -> str:
    return lead_status_from_connect({"status": mcp_status})


MANUAL_INVITES = (
    "Connection requests are manual. List candidates with `linkedinify queue list`, "
    "then record invites with `linkedinify queue apply --sent <ids>` "
    "(--already / --email as needed)."
)


def send_run_once(cfg: AppConfig, mcp: LinkedInMcp, *, dry_run: bool = False) -> dict[str, Any]:
    """Invites are manual — this never calls LinkedIn."""
    del mcp
    log_event(log, "send.disabled", dry_run=dry_run)
    return {
        "sent": 0,
        "planned": 0,
        "disabled": True,
        "stop_reason": MANUAL_INVITES,
        "dry_run": dry_run,
    }


def normalize_stored_invites(conn: Any) -> int:
    """Rewrite legacy ``connected`` rows using the last send result.

    Older builds stored MCP ``connected`` (invite submitted) and
    ``already_connected`` (already 1st-degree) as the same lead status.
    """
    rows = conn.execute("SELECT id FROM leads WHERE status = 'connected'").fetchall()
    changed = 0
    now = datetime.now(timezone.utc).isoformat()
    for row in rows:
        lead_id = int(row["id"])
        event = conn.execute(
            """
            SELECT mcp_response_json FROM events
            WHERE lead_id = ? AND action = 'send'
            ORDER BY id DESC LIMIT 1
            """,
            (lead_id,),
        ).fetchone()
        status = "pending"
        if event and event["mcp_response_json"]:
            try:
                payload = json.loads(event["mcp_response_json"])
            except json.JSONDecodeError:
                payload = {}
            if isinstance(payload, dict) and payload.get("status") == "already_connected":
                status = "already_connected"
        conn.execute(
            "UPDATE leads SET status = ?, updated_at = ? WHERE id = ?",
            (status, now, lead_id),
        )
        changed += 1
    accepted = conn.execute(
        "SELECT COUNT(*) AS n FROM leads WHERE status = 'accepted'"
    ).fetchone()
    set_counter(conn, "accepted_total", str(int(accepted["n"] if accepted else 0)))
    return changed


def pending_reconcile_targets(rows: list[dict[str, Any]], cap: int) -> list[dict[str, Any]]:
    """Outstanding Request sent rows only (oldest first). Bad-name queued rows do not consume the cap."""
    pending = [lead for lead in rows if lead.get("status") == "pending"]
    if cap <= 0:
        return []
    return pending[:cap]


def reconcile_invites(
    cfg: AppConfig,
    mcp: LinkedInMcp,
    *,
    limit: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Re-read outstanding invites and mark profiles that are now 1st-degree."""
    section = cfg.section("reconcile")
    min_hours = float(section.get("min_hours_between_runs", 12))
    cap = limit if limit is not None else int(section.get("max_profiles_per_run", 8))
    with session(cfg.db_path) as conn:
        normalize_stored_invites(conn)
        if not force and not _due_inside(conn, min_hours):
            return {"checked": 0, "accepted": 0, "skipped": "not due"}
        rows = [dict(row) for row in conn.execute("SELECT * FROM leads ORDER BY updated_at ASC").fetchall()]
        leads = pending_reconcile_targets(rows, cap)

    checked = 0
    accepted = 0
    still_pending = 0
    for lead in leads:
        username = lead.get("username") or username_from_url(str(lead.get("linkedin_url") or ""))
        if not username:
            continue
        checked += 1
        try:
            profile = mcp.get_person_profile(username)
        except Exception as exc:
            log.warning("reconcile failed for %s: %s", username, exc)
            continue
        kind = relationship_from_profile_text(str(profile.get("text") or ""))
        degree = "1st" if kind == "accepted" else ("pending" if kind == "pending" else lead.get("degree"))
        with session(cfg.db_path) as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead["id"],)).fetchone()
            if not row:
                continue
            current = dict(row)
            current["degree"] = degree
            _apply_identity(
                current,
                {
                    "name": profile.get("name") if looks_like_person_name(str(profile.get("name") or "")) else None,
                    "title": profile.get("title"),
                    "company": profile.get("company"),
                    "location": profile.get("location"),
                },
            )
            outstanding = current.get("status") == "pending"
            if kind == "accepted" and outstanding:
                current["status"] = "accepted"
                upsert_lead(conn, current)
                add_event(
                    conn,
                    lead_id=lead["id"],
                    action="accepted",
                    payload={"username": username, "degree": "1st"},
                    mcp_tool="get_person_profile",
                )
                accepted += 1
            else:
                upsert_lead(conn, current)
                if outstanding:
                    still_pending += 1

    with session(cfg.db_path) as conn:
        accepted_n = conn.execute(
            "SELECT COUNT(*) AS n FROM leads WHERE status = 'accepted'"
        ).fetchone()
        set_counter(conn, "accepted_total", str(int(accepted_n["n"] if accepted_n else 0)))
        set_counter(conn, "last_reconcile_at", datetime.now(timezone.utc).isoformat())
    log_event(
        log,
        "reconcile.done",
        checked=checked,
        accepted=accepted,
        still_pending=still_pending,
    )
    return {"checked": checked, "accepted": accepted, "still_pending": still_pending}


def _due_inside(conn: Any, min_hours: float) -> bool:
    raw = get_counter(conn, "last_reconcile_at")
    if not raw:
        return True
    try:
        last = datetime.fromisoformat(raw)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - last >= timedelta(hours=min_hours)


def send_daemon(cfg: AppConfig, mcp: LinkedInMcp, *, dry_run: bool = False, once_delay: int | None = None) -> dict[str, Any]:
    """Do not loop or call LinkedIn. Invites are recorded with queue apply."""
    del once_delay
    return send_run_once(cfg, mcp, dry_run=dry_run)
