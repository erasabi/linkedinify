"""SQLite schema, migrations, and lead/event/run helpers."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 2

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE IF NOT EXISTS schema_version (
        version INTEGER PRIMARY KEY
    );

    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        linkedin_url TEXT NOT NULL UNIQUE,
        username TEXT,
        name TEXT,
        title TEXT,
        company TEXT,
        location TEXT,
        degree TEXT,
        source TEXT,
        source_detail TEXT,
        company_type TEXT,
        scores_json TEXT,
        tier TEXT,
        rationale TEXT,
        status TEXT NOT NULL DEFAULT 'discovered',
        note_sent INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
    CREATE INDEX IF NOT EXISTS idx_leads_tier ON leads(tier);
    CREATE INDEX IF NOT EXISTS idx_leads_composite ON leads(status);

    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER,
        timestamp TEXT NOT NULL,
        action TEXT NOT NULL,
        payload_json TEXT,
        mcp_tool TEXT,
        mcp_response_json TEXT,
        screenshot_path TEXT,
        FOREIGN KEY (lead_id) REFERENCES leads(id)
    );

    CREATE INDEX IF NOT EXISTS idx_events_lead ON events(lead_id);
    CREATE INDEX IF NOT EXISTS idx_events_ts ON events(timestamp);

    CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        kind TEXT NOT NULL,
        sent_count INTEGER NOT NULL DEFAULT 0,
        discovered_count INTEGER NOT NULL DEFAULT 0,
        stop_reason TEXT,
        paused INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS counters (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    2: """
    CREATE TABLE IF NOT EXISTS network_daily (
        day TEXT PRIMARY KEY,
        accepted INTEGER NOT NULL,
        pending INTEGER NOT NULL,
        sent_total INTEGER NOT NULL,
        recorded_at TEXT NOT NULL
    );
    """,
}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)"
    )
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    current = int(row["v"] or 0)
    for version in sorted(MIGRATIONS):
        if version > current:
            conn.executescript(MIGRATIONS[version])
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
    conn.commit()


@contextmanager
def session(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        migrate(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_counter(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM counters WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_counter(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO counters (key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, utcnow()),
    )


def upsert_lead(conn: sqlite3.Connection, lead: dict[str, Any]) -> int:
    existing = conn.execute(
        "SELECT id FROM leads WHERE linkedin_url = ?", (lead["linkedin_url"],)
    ).fetchone()
    now = utcnow()
    scores = lead.get("scores")
    scores_json = json.dumps(scores) if isinstance(scores, dict) else lead.get("scores_json")
    fields = {
        "linkedin_url": lead["linkedin_url"],
        "username": lead.get("username"),
        "name": lead.get("name"),
        "title": lead.get("title"),
        "company": lead.get("company"),
        "location": lead.get("location"),
        "degree": lead.get("degree"),
        "source": lead.get("source"),
        "source_detail": lead.get("source_detail"),
        "company_type": lead.get("company_type"),
        "scores_json": scores_json,
        "tier": lead.get("tier"),
        "rationale": lead.get("rationale"),
        "status": lead.get("status", "discovered"),
        "note_sent": int(lead.get("note_sent") or 0),
        "updated_at": now,
    }
    if existing:
        assignments = ", ".join(f"{k} = ?" for k in fields if k != "linkedin_url")
        values = [fields[k] for k in fields if k != "linkedin_url"]
        conn.execute(
            f"UPDATE leads SET {assignments} WHERE linkedin_url = ?",
            [*values, lead["linkedin_url"]],
        )
        return int(existing["id"])
    conn.execute(
        """
        INSERT INTO leads (
            linkedin_url, username, name, title, company, location, degree,
            source, source_detail, company_type, scores_json, tier, rationale,
            status, note_sent, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fields["linkedin_url"],
            fields["username"],
            fields["name"],
            fields["title"],
            fields["company"],
            fields["location"],
            fields["degree"],
            fields["source"],
            fields["source_detail"],
            fields["company_type"],
            fields["scores_json"],
            fields["tier"],
            fields["rationale"],
            fields["status"],
            fields["note_sent"],
            now,
            now,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def get_lead(conn: sqlite3.Connection, lead_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    return dict(row) if row else None


def lead_by_url(conn: sqlite3.Connection, url: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM leads WHERE linkedin_url = ?", (url,)).fetchone()
    return dict(row) if row else None


def add_event(
    conn: sqlite3.Connection,
    *,
    action: str,
    lead_id: int | None = None,
    payload: Any = None,
    mcp_tool: str | None = None,
    mcp_response: Any = None,
    screenshot_path: str | None = None,
    timestamp: str | None = None,
) -> int:
    conn.execute(
        """
        INSERT INTO events (lead_id, timestamp, action, payload_json, mcp_tool, mcp_response_json, screenshot_path)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            lead_id,
            timestamp or utcnow(),
            action,
            json.dumps(payload, default=str) if payload is not None else None,
            mcp_tool,
            json.dumps(mcp_response, default=str) if mcp_response is not None else None,
            screenshot_path,
        ),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def start_run(conn: sqlite3.Connection, kind: str) -> int:
    conn.execute(
        "INSERT INTO runs (started_at, kind) VALUES (?, ?)",
        (utcnow(), kind),
    )
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    sent_count: int = 0,
    discovered_count: int = 0,
    stop_reason: str | None = None,
    paused: bool = False,
) -> None:
    conn.execute(
        """
        UPDATE runs SET ended_at = ?, sent_count = ?, discovered_count = ?,
            stop_reason = ?, paused = ? WHERE id = ?
        """,
        (utcnow(), sent_count, discovered_count, stop_reason, int(paused), run_id),
    )


_APPLY_ELIGIBLE = ("queued", "skipped", "failed", "discovered")
_APPLY_LOCKED = frozenset({"pending", "accepted", "already_connected"})


def apply_browser_queue(
    conn: sqlite3.Connection,
    *,
    sent_ids: list[int],
    already_ids: list[int],
    email_ids: list[int],
) -> dict[str, int]:
    """Record a manual browser invite pass.

    Updates leads still in a pre-invite status (``queued``, ``skipped``, etc.).
    ``sent`` becomes ``pending`` (dashboard: Request sent). Rows already
    ``pending`` / ``accepted`` / ``already_connected`` are left unchanged.
    """
    now = utcnow()
    placeholders = ",".join("?" * len(_APPLY_ELIGIBLE))

    def transition(ids: list[int], status: str, action: str, payload: dict[str, Any]) -> int:
        changed = 0
        for lead_id in ids:
            row = conn.execute("SELECT status FROM leads WHERE id = ?", (lead_id,)).fetchone()
            if not row:
                continue
            current = str(row["status"] or "")
            if current in _APPLY_LOCKED:
                continue
            cur = conn.execute(
                f"""
                UPDATE leads SET status = ?, updated_at = ?
                WHERE id = ? AND status IN ({placeholders})
                """,
                (status, now, lead_id, *_APPLY_ELIGIBLE),
            )
            if cur.rowcount:
                add_event(
                    conn,
                    lead_id=lead_id,
                    action=action,
                    payload={"via": "browser-session"},
                    mcp_tool="browser",
                    mcp_response=payload,
                )
                changed += 1
        return changed

    return {
        "sent": transition(sent_ids, "pending", "sent", {"status": "pending", "note_sent": False}),
        "already": transition(
            already_ids,
            "already_connected",
            "already_connected",
            {"status": "already_connected"},
        ),
        "email": transition(
            email_ids,
            "skipped",
            "email_required",
            {"status": "email_required", "message": "LinkedIn required their email"},
        ),
        "accepted": 0,
    }


def _event_timestamp(raw: str | None) -> str:
    if not raw:
        return utcnow()
    text = raw.strip()
    if len(text) == 10:
        return f"{text}T12:00:00+00:00"
    return text


def apply_accepted(
    conn: sqlite3.Connection,
    accepted_ids: list[int],
    *,
    timestamps: dict[int, str] | None = None,
) -> int:
    """Flip Request sent (``pending``) to Accepted when LinkedIn shows 1st-degree."""
    changed = 0
    stamps = timestamps or {}
    for lead_id in accepted_ids:
        row = conn.execute("SELECT status FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not row or str(row["status"] or "") != "pending":
            continue
        ts = _event_timestamp(stamps.get(lead_id))
        cur = conn.execute(
            """
            UPDATE leads SET status = ?, degree = ?, updated_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            ("accepted", "1st", ts, lead_id),
        )
        if not cur.rowcount:
            continue
        add_event(
            conn,
            lead_id=lead_id,
            action="accepted",
            payload={"via": "linkedin-connections", "degree": "1st"},
            mcp_tool="browser",
            timestamp=ts,
        )
        changed += 1
    accepted_n = conn.execute(
        "SELECT COUNT(*) AS n FROM leads WHERE status = 'accepted'"
    ).fetchone()
    set_counter(conn, "accepted_total", str(int(accepted_n["n"] if accepted_n else 0)))
    return changed


def set_linkedin_growth(conn: sqlite3.Connection, daily: dict[str, int]) -> int:
    """Store LinkedIn 1st-degree adds by UTC day (source of dashboard New connections)."""
    clean = {str(day): int(count) for day, count in daily.items() if int(count) > 0}
    total = sum(clean.values())
    set_counter(conn, "linkedin_growth_days", json.dumps(clean, sort_keys=True))
    set_counter(conn, "linkedin_connections_since_start", str(total))
    return total


def restore_failed_skipped_to_queue(conn: sqlite3.Connection) -> dict[str, int]:
    """Move scored failed/skipped leads back to ``queued`` for manual invites.

    Only rows with a tier are restored (scored connect candidates). Test fixtures
    and leads already in a post-invite status are unchanged.
    """
    now = utcnow()
    rows = conn.execute(
        """
        SELECT id, status FROM leads
        WHERE status IN ('failed', 'skipped')
          AND tier IS NOT NULL AND trim(tier) != ''
          AND (rationale IS NULL OR rationale NOT LIKE '%fixture dry-run%')
        """
    ).fetchall()
    restored_failed = 0
    restored_skipped = 0
    for row in rows:
        lead_id = int(row["id"])
        prior = str(row["status"])
        cur = conn.execute(
            "UPDATE leads SET status = 'queued', updated_at = ? WHERE id = ? AND status = ?",
            (now, lead_id, prior),
        )
        if not cur.rowcount:
            continue
        add_event(
            conn,
            lead_id=lead_id,
            action="requeued",
            payload={"from_status": prior, "via": "queue-restore"},
        )
        if prior == "failed":
            restored_failed += 1
        else:
            restored_skipped += 1
    return {
        "restored_failed": restored_failed,
        "restored_skipped": restored_skipped,
        "restored_total": restored_failed + restored_skipped,
    }


def queued_leads(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM leads
        WHERE status = 'queued'
        ORDER BY
            CASE tier WHEN 'A' THEN 0 WHEN 'B' THEN 1 WHEN 'C' THEN 2 ELSE 3 END,
            json_extract(scores_json, '$.composite') DESC,
            id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def count_by_status(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT status, COUNT(*) AS n FROM leads GROUP BY status"
    ).fetchall()
    return {str(r["status"]): int(r["n"]) for r in rows}


def events_for_lead(conn: sqlite3.Connection, lead_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM events WHERE lead_id = ? ORDER BY id ASC", (lead_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def recent_events(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def known_urls(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT linkedin_url FROM leads").fetchall()
    return {str(r["linkedin_url"]) for r in rows}


def _linkedin_growth_days(conn: sqlite3.Connection, program_start: date) -> dict[str, int] | None:
    raw = get_counter(conn, "linkedin_growth_days")
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    start = program_start.isoformat()
    return {str(day): int(count) for day, count in parsed.items() if str(day) >= start}


def _accepted_per_day_since(
    conn: sqlite3.Connection, program_start: date
) -> dict[str, int]:
    """UTC date -> count of new LinkedIn 1st-degree adds since program start."""
    linkedin = _linkedin_growth_days(conn, program_start)
    if linkedin is not None:
        return linkedin
    start = program_start.isoformat()
    daily: dict[str, int] = {}

    for row in conn.execute(
        """
        SELECT substr(timestamp, 1, 10) AS day, COUNT(*) AS n
        FROM events
        WHERE action = 'accepted' AND substr(timestamp, 1, 10) >= ?
        GROUP BY day
        """,
        (start,),
    ).fetchall():
        daily[str(row["day"])] = int(row["n"])

    for row in conn.execute(
        """
        SELECT substr(updated_at, 1, 10) AS day
        FROM leads
        WHERE status = 'accepted'
          AND substr(updated_at, 1, 10) >= ?
          AND id NOT IN (
            SELECT lead_id FROM events
            WHERE action = 'accepted' AND lead_id IS NOT NULL
          )
        """,
        (start,),
    ).fetchall():
        day = str(row["day"])
        daily[day] = daily.get(day, 0) + 1

    return daily


def connections_since_program_start(conn: sqlite3.Connection, program_start: date) -> int:
    return sum(_accepted_per_day_since(conn, program_start).values())


def record_network_snapshot(conn: sqlite3.Connection, program_start: date) -> dict[str, int]:
    """Store today's cumulative new-connection total (accepts since program start)."""
    day = datetime.now(timezone.utc).date().isoformat()
    accepted = connections_since_program_start(conn, program_start)
    pending = int(
        conn.execute("SELECT COUNT(*) AS n FROM leads WHERE status = 'pending'").fetchone()["n"]
    )
    sent_total = int(get_counter(conn, "sent_total", "0") or 0)
    conn.execute(
        """
        INSERT INTO network_daily (day, accepted, pending, sent_total, recorded_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(day) DO UPDATE SET
            accepted = excluded.accepted,
            pending = excluded.pending,
            sent_total = excluded.sent_total,
            recorded_at = excluded.recorded_at
        """,
        (day, accepted, pending, sent_total, utcnow()),
    )
    set_counter(conn, "accepted_total", str(accepted))
    return {"day": day, "accepted": accepted, "pending": pending, "sent_total": sent_total}


def network_growth(
    conn: sqlite3.Connection,
    program_start: date,
    *,
    days: int = 60,
) -> list[dict[str, Any]]:
    """Cumulative new connections since program start (one per accepted invite)."""
    record_network_snapshot(conn, program_start)
    daily = _accepted_per_day_since(conn, program_start)
    if not daily and program_start > datetime.now(timezone.utc).date():
        return []
    today = datetime.now(timezone.utc).date()
    window_start = today.fromordinal(today.toordinal() - max(days - 1, 0))
    chart_start = program_start if program_start > window_start else window_start
    pre_chart = chart_start.fromordinal(chart_start.toordinal() - 1)
    cumulative = sum(
        daily.get(d.isoformat(), 0) for d in _date_range(program_start, pre_chart)
    )
    series: list[dict[str, Any]] = []
    for cursor in _date_range(chart_start, today):
        key = cursor.isoformat()
        new_today = daily.get(key, 0)
        cumulative += new_today
        series.append({"day": key, "accepted": cumulative, "new": new_today})
    return series


def _date_range(start: date, end: date) -> list[date]:
    if end < start:
        return []
    out: list[date] = []
    cursor = start
    while cursor <= end:
        out.append(cursor)
        cursor = cursor.fromordinal(cursor.toordinal() + 1)
    return out


def message_inbound_days(conn: sqlite3.Connection) -> dict[str, int]:
    raw = get_counter(conn, "message_inbound_days")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    return {str(day): int(count) for day, count in parsed.items()}


def record_inbound_threads(
    conn: sqlite3.Connection,
    threads: list[dict[str, Any]],
) -> dict[str, int]:
    """Count each inbound thread once, on the day the other person started it."""
    seen_raw = get_counter(conn, "message_inbound_seen")
    try:
        seen = set(json.loads(seen_raw)) if seen_raw else set()
    except json.JSONDecodeError:
        seen = set()
    daily = message_inbound_days(conn)
    added = 0
    for thread in threads:
        thread_id = str(thread.get("id") or "").strip()
        day = str(thread.get("started_on") or "")[:10]
        if not thread_id or len(day) != 10 or thread_id in seen:
            continue
        daily[day] = daily.get(day, 0) + 1
        seen.add(thread_id)
        added += 1
    set_counter(conn, "message_inbound_days", json.dumps(daily, sort_keys=True))
    set_counter(conn, "message_inbound_seen", json.dumps(sorted(seen)))
    return {"added": added, "total_threads": len(seen), "messages": sum(daily.values())}


def composite_of(lead: dict[str, Any]) -> float:
    raw = lead.get("scores_json") or lead.get("scores") or {}
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    if not isinstance(raw, dict):
        return 0.0
    return float(raw.get("composite") or 0)
