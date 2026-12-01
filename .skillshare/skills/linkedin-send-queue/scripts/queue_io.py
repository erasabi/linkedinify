"""Queue list/apply adapter for a lead-queue app that keeps its leads in SQLite.

It expects the tables `leads` (id, tier, username, name, scores_json, status, updated_at),
`events`, and `counters`. Run with cwd = the app's folder on its host; `--db` names the
database file when it is not the default.

  python queue_io.py list
  python queue_io.py apply --sent 1,2 --already 3 --email 4
  python queue_io.py --db path/to/app.db list
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path


DEFAULT_DB = "data/linkedin_agent.db"


def ids(raw: str) -> list[int]:
    return [int(part) for part in raw.split(",") if part.strip()]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def cmd_list(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        """
        SELECT id, tier, username, name, scores_json FROM leads
        WHERE status = 'queued'
        ORDER BY
            CASE tier WHEN 'A' THEN 0 WHEN 'B' THEN 1 WHEN 'C' THEN 2 ELSE 3 END,
            json_extract(scores_json, '$.composite') DESC,
            id ASC
        """
    ).fetchall()
    print("id\ttier\tscore\tusername\tname")
    for row in rows:
        score = json.loads(row["scores_json"] or "{}").get("composite", "")
        print(f"{row['id']}\t{row['tier'] or ''}\t{score}\t{row['username'] or ''}\t{row['name'] or ''}")


def bump(conn: sqlite3.Connection, key: str, amount: int, now: str) -> None:
    row = conn.execute("SELECT value FROM counters WHERE key = ?", (key,)).fetchone()
    current = int(row["value"]) if row else 0
    conn.execute(
        """
        INSERT INTO counters (key, value, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, str(current + amount), now),
    )


def transition(conn: sqlite3.Connection, lead_ids: list[int], status: str, action: str, now: str) -> int:
    changed = 0
    payload = json.dumps({"status": status, "via": "browser", "note_sent": False})
    for lead_id in lead_ids:
        cur = conn.execute(
            "UPDATE leads SET status = ?, updated_at = ? WHERE id = ? AND status = 'queued'",
            (status, now, lead_id),
        )
        if cur.rowcount:
            conn.execute(
                """
                INSERT INTO events (lead_id, timestamp, action, payload_json, mcp_tool, mcp_response_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (lead_id, now, action, json.dumps({"via": "browser-session"}), "browser", payload),
            )
            changed += 1
    return changed


def cmd_apply(conn: sqlite3.Connection, sent: list[int], already: list[int], email: list[int]) -> None:
    now = utcnow()
    sent_n = transition(conn, sent, "pending", "sent", now)
    already_n = transition(conn, already, "already_connected", "already_connected", now)
    email_n = transition(conn, email, "skipped", "email_required", now)
    if sent_n:
        start = date.fromisoformat(conn.execute("SELECT value FROM counters WHERE key = 'program_start'").fetchone()["value"])
        today = datetime.now(timezone.utc).date()
        week = max(1, (today - start).days // 7 + 1)
        bump(conn, f"sent_day:{today.isoformat()}", sent_n, now)
        bump(conn, f"sent_week:{start.isoformat()}:w{week}", sent_n, now)
        bump(conn, "sent_total", sent_n, now)
    queued = conn.execute("SELECT COUNT(*) AS n FROM leads WHERE status = 'queued'").fetchone()["n"]
    print(f"sent={sent_n} already={already_n} email={email_n} queued={queued}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=DEFAULT_DB, help="SQLite database file, relative to the working folder")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    apply_p = sub.add_parser("apply")
    apply_p.add_argument("--sent", default="")
    apply_p.add_argument("--already", default="")
    apply_p.add_argument("--email", default="")
    args = parser.parse_args()
    conn = sqlite3.connect(Path(args.db))
    conn.row_factory = sqlite3.Row
    if args.cmd == "list":
        cmd_list(conn)
    else:
        cmd_apply(conn, ids(args.sent), ids(args.already), ids(args.email))
        conn.commit()
    conn.close()


if __name__ == "__main__":
    main()
