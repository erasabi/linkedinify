"""Queue snapshots (send handoff) and full snapshots (backup / cutover)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from linkedinify.config import AppConfig
from linkedinify.db import (
    apply_accepted,
    apply_browser_queue,
    get_counter,
    queued_leads,
    session,
)
from linkedinify.tools.network_manager.worker import current_budget, ensure_program_start

FORMAT = "linkedinify-snapshot/v1"
_LOCKED = frozenset({"pending", "accepted", "already_connected"})
_TABLES = ("leads", "events", "runs", "counters", "network_daily")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _budget_meta(cfg: AppConfig) -> dict[str, Any]:
    budget = current_budget(cfg)
    return {
        "exported_at": _now(),
        "program_start": ensure_program_start(cfg).isoformat(),
        "sent_today": budget.already_sent_today,
        "sent_week": budget.already_sent_this_week,
        "daily_cap": budget.daily_cap,
        "weekly_cap": budget.weekly_cap,
    }


def _queue_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    for row in queued_leads(conn):
        scores = json.loads(row.get("scores_json") or "{}")
        rows.append(
            {
                "id": row["id"],
                "tier": row.get("tier") or "",
                "score": scores.get("composite", ""),
                "username": row.get("username") or "",
                "name": row.get("name") or "",
            }
        )
    return rows


def empty_outcomes() -> dict[str, list[int]]:
    return {"sent": [], "already": [], "email": [], "accepted": []}


def export_queue(cfg: AppConfig) -> dict[str, Any]:
    with session(cfg.db_path) as conn:
        queued = _queue_rows(conn)
    return {
        "format": FORMAT,
        "kind": "queue",
        "meta": _budget_meta(cfg),
        "queue": {"queued": queued, "outcomes": empty_outcomes()},
    }


def export_full(cfg: AppConfig) -> dict[str, Any]:
    doc = export_queue(cfg)
    doc["kind"] = "full"
    tables: dict[str, list[dict[str, Any]]] = {}
    with session(cfg.db_path) as conn:
        for name in _TABLES:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (name,),
            ).fetchone()
            if not exists:
                continue
            rows = conn.execute(f"SELECT * FROM {name}").fetchall()
            tables[name] = [dict(row) for row in rows]
    doc["tables"] = tables
    return doc


def write_doc(doc: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, default=str) + "\n")


def parse_doc(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("snapshot must be a JSON object")
    if data.get("format") != FORMAT:
        raise ValueError(f"unsupported snapshot format: {data.get('format')}")
    return data


def load_doc(path: Path) -> dict[str, Any]:
    return parse_doc(json.loads(path.read_text()))


def outcomes_of(doc: dict[str, Any]) -> dict[str, list[int]]:
    raw = (doc.get("queue") or {}).get("outcomes") or {}
    out = empty_outcomes()
    for key in out:
        out[key] = [int(x) for x in raw.get(key) or []]
    return out


def apply_outcomes(cfg: AppConfig, doc: dict[str, Any]) -> dict[str, int]:
    from linkedinify.tools.network_manager.worker import _record_send_counters

    outcomes = outcomes_of(doc)
    with session(cfg.db_path) as conn:
        counts = apply_browser_queue(
            conn,
            sent_ids=outcomes["sent"],
            already_ids=outcomes["already"],
            email_ids=outcomes["email"],
        )
        counts["accepted"] = apply_accepted(conn, outcomes["accepted"])
    for _ in range(counts["sent"]):
        _record_send_counters(cfg, note=False)
    return counts


def _lead_count(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COUNT(*) AS n FROM leads").fetchone()["n"])


def _program_start(conn: sqlite3.Connection) -> str | None:
    return get_counter(conn, "program_start")


def import_full(cfg: AppConfig, doc: dict[str, Any], *, force: bool) -> dict[str, Any]:
    if doc.get("kind") != "full":
        raise ValueError("import --full requires a full snapshot")
    tables = doc.get("tables") or {}
    incoming_start = str((doc.get("meta") or {}).get("program_start") or "")
    with session(cfg.db_path) as conn:
        existing = _lead_count(conn)
        current_start = _program_start(conn) or ""
        mismatch = bool(current_start and incoming_start and current_start != incoming_start)
        if (existing or mismatch) and not force:
            raise ValueError(
                "target instance already has leads or a different program start; pass --force to cut over"
            )
        if force and existing:
            _merge_tables(conn, tables)
        else:
            _replace_tables(conn, tables)
    counts = apply_outcomes(cfg, doc)
    return {"mode": "merge" if force and existing else "replace", **counts}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})")]


def _replace_tables(conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]) -> None:
    for name in ("events", "network_daily", "runs", "leads", "counters"):
        if name not in tables:
            continue
        conn.execute(f"DELETE FROM {name}")
        _insert_rows(conn, name, tables[name])


def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]]) -> None:
    cols = _columns(conn, table)
    for row in rows:
        present = [c for c in cols if c in row]
        if not present:
            continue
        placeholders = ",".join("?" * len(present))
        names = ",".join(present)
        conn.execute(
            f"INSERT OR REPLACE INTO {table} ({names}) VALUES ({placeholders})",
            [row[c] for c in present],
        )


def _merge_tables(conn: sqlite3.Connection, tables: dict[str, list[dict[str, Any]]]) -> None:
    by_id = {
        int(row["id"]): row
        for row in conn.execute("SELECT id, username, status FROM leads").fetchall()
    }
    by_user = {
        str(row["username"]): int(row["id"])
        for row in conn.execute(
            "SELECT id, username FROM leads WHERE username IS NOT NULL AND username != ''"
        ).fetchall()
    }
    for incoming in tables.get("leads") or []:
        status = str(incoming.get("status") or "")
        lead_id = int(incoming["id"]) if incoming.get("id") is not None else None
        username = str(incoming.get("username") or "")
        target_id = None
        if lead_id is not None and lead_id in by_id:
            target_id = lead_id
        elif username and username in by_user:
            target_id = by_user[username]
        if target_id is not None:
            current = str(by_id.get(target_id, {}).get("status") or "")
            if current in _LOCKED and status == "queued":
                continue
            incoming = dict(incoming)
            incoming["id"] = target_id
            _insert_rows(conn, "leads", [incoming])
        else:
            _insert_rows(conn, "leads", [incoming])
    for name in ("events", "runs", "counters", "network_daily"):
        if name in tables:
            _insert_rows(conn, name, tables[name])
