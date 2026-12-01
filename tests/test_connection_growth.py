from __future__ import annotations

from datetime import date

from linkedinify.db import (
    add_event,
    connections_since_program_start,
    network_growth,
    session,
    set_counter,
    set_linkedin_growth,
    upsert_lead,
)


def test_connection_growth_cumulative_since_program_start(tmp_cfg):
    program_start = date(2026, 9, 25)
    with session(tmp_cfg.db_path) as conn:
        set_counter(conn, "program_start", program_start.isoformat())
        lead_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/growth-one/",
                "username": "growth-one",
                "status": "pending",
            },
        )
        add_event(
            conn,
            lead_id=lead_id,
            action="accepted",
            payload={},
        )
        conn.execute(
            "UPDATE events SET timestamp = ? WHERE lead_id = ? AND action = 'accepted'",
            ("2026-10-01T12:00:00+00:00", lead_id),
        )
        conn.execute(
            "UPDATE leads SET status = 'accepted', updated_at = ? WHERE id = ?",
            ("2026-10-01T12:00:00+00:00", lead_id),
        )
        total = connections_since_program_start(conn, program_start)
        series = network_growth(conn, program_start, days=365)
    assert total == 1
    oct1 = next(p for p in series if p["day"] == "2026-10-01")
    assert oct1["accepted"] == 1
    assert oct1["new"] == 1


def test_linkedin_growth_snapshot_overrides_invite_events(tmp_cfg):
    program_start = date(2026, 9, 25)
    with session(tmp_cfg.db_path) as conn:
        set_counter(conn, "program_start", program_start.isoformat())
        lead_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/growth-two/",
                "username": "growth-two",
                "status": "accepted",
            },
        )
        add_event(conn, lead_id=lead_id, action="accepted", payload={})
        total = set_linkedin_growth(conn, {"2026-09-25": 4, "2026-10-19": 14, "2026-11-16": 3})
        counted = connections_since_program_start(conn, program_start)
        series = network_growth(conn, program_start, days=365)
    assert total == 21
    assert counted == 21
    sept = next(p for p in series if p["day"] == "2026-09-25")
    oct19 = next(p for p in series if p["day"] == "2026-10-19")
    nov16 = next(p for p in series if p["day"] == "2026-11-16")
    assert sept["new"] == 4
    assert sept["accepted"] == 4
    assert oct19["new"] == 14
    assert oct19["accepted"] == 18
    assert nov16["accepted"] == 21
