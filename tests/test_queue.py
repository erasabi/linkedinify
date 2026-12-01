from __future__ import annotations

from datetime import date

from linkedinify.db import (
    apply_accepted,
    apply_browser_queue,
    queued_leads,
    restore_failed_skipped_to_queue,
    session,
    upsert_lead,
)
from linkedinify.mcp_client import LinkedInMcp
from linkedinify.tools.network_manager.queueing import SendBudget, daily_cap_for_week, default_note, plan_sends, week_number
from linkedinify.tools.network_manager.worker import send_run_once


def _lead(i: int, *, tier: str, composite: float, status: str = "queued", degree: str = "S") -> dict:
    return {
        "id": i,
        "linkedin_url": f"https://www.linkedin.com/in/lead-{i}/",
        "username": f"lead-{i}",
        "name": f"Lead {i}",
        "title": "Technical Recruiter",
        "tier": tier,
        "status": status,
        "degree": degree,
        "scores": {
            "atlanta": 30 if tier == "A" else 0,
            "frontend": 24 if tier == "A" else 0,
            "fullstack_cloud": 20 if tier == "B" else 0,
            "broad_senior": 10,
            "composite": composite,
        },
    }


def test_default_note_handles_blank_name():
    note = default_note({"name": "   "})
    assert note.startswith("Hey! ")


def test_plan_respects_daily_and_weekly_caps():
    leads = [_lead(i, tier="A", composite=90 - i) for i in range(20)]
    budget = SendBudget(
        daily_cap=12,
        weekly_cap=70,
        already_sent_today=10,
        already_sent_this_week=68,
        notes_remaining=3,
        note_score_threshold=70,
    )
    planned = plan_sends(leads, budget)
    assert len(planned) == 2  # min(12-10, 70-68)


def test_notes_only_for_top_scores_and_budget():
    leads = [
        _lead(1, tier="A", composite=88),
        _lead(2, tier="A", composite=80),
        _lead(3, tier="B", composite=60),
        _lead(4, tier="C", composite=40),
    ]
    budget = SendBudget(
        daily_cap=12,
        weekly_cap=70,
        already_sent_today=0,
        already_sent_this_week=0,
        notes_remaining=1,
        note_score_threshold=70,
    )
    planned = plan_sends(leads, budget)
    assert [p.lead_id for p in planned] == [1, 2, 3, 4]
    assert planned[0].attach_note is True
    assert planned[0].note == (
        "Hey Lead! I'm a senior SWE looking to expand my network. "
        "Care to connect in case we can help eachother down the road?"
    )
    assert planned[1].attach_note is False
    assert planned[2].attach_note is False


def test_skips_first_degree_and_non_queued():
    leads = [
        _lead(1, tier="A", composite=90, degree="F"),
        _lead(2, tier="A", composite=85, status="pending"),
        _lead(3, tier="B", composite=70),
    ]
    budget = SendBudget(
        daily_cap=12,
        weekly_cap=70,
        already_sent_today=0,
        already_sent_this_week=0,
        notes_remaining=3,
        note_score_threshold=70,
    )
    planned = plan_sends(leads, budget)
    assert [p.lead_id for p in planned] == [3]


def test_circuit_open_sends_nothing():
    leads = [_lead(1, tier="A", composite=90)]
    budget = SendBudget(
        daily_cap=12,
        weekly_cap=70,
        already_sent_today=0,
        already_sent_this_week=0,
        notes_remaining=3,
        note_score_threshold=70,
        circuit_open=True,
        circuit_reason="limit modal",
    )
    assert plan_sends(leads, budget) == []


def test_week1_cap_and_ramp():
    limits = {"week_1_daily_cap": 12, "ramp_daily_cap": 18, "min_acceptance_rate_to_ramp": 0.25}
    assert week_number(date(2026, 9, 25), date(2026, 9, 26)) == 1
    assert week_number(date(2026, 9, 25), date(2026, 10, 3)) == 2
    assert daily_cap_for_week(1, limits, None) == 12
    assert daily_cap_for_week(2, limits, 0.10) == 12
    assert daily_cap_for_week(2, limits, 0.40) == 18


def test_send_run_once_refuses_without_connecting(tmp_cfg):
    mcp = LinkedInMcp(tmp_cfg, dry_run=True)
    result = send_run_once(tmp_cfg, mcp, dry_run=True)
    assert result["sent"] == 0
    assert result["disabled"] is True
    assert "queue apply" in result["stop_reason"]


def test_apply_browser_queue_marks_request_sent_once(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        sent_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/sent-one/",
                "username": "sent-one",
                "name": "Sent One",
                "tier": "A",
                "status": "queued",
                "scores": {"composite": 80},
            },
        )
        already_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/already-one/",
                "username": "already-one",
                "name": "Already One",
                "tier": "B",
                "status": "queued",
                "scores": {"composite": 50},
            },
        )
        first = apply_browser_queue(conn, sent_ids=[sent_id], already_ids=[already_id], email_ids=[])
        second = apply_browser_queue(conn, sent_ids=[sent_id], already_ids=[already_id], email_ids=[])
        sent = conn.execute("SELECT status FROM leads WHERE id = ?", (sent_id,)).fetchone()
        already = conn.execute("SELECT status FROM leads WHERE id = ?", (already_id,)).fetchone()
    assert first == {"sent": 1, "already": 1, "email": 0, "accepted": 0}
    assert second == {"sent": 0, "already": 0, "email": 0, "accepted": 0}
    assert sent["status"] == "pending"
    assert already["status"] == "already_connected"


def test_apply_accepted_flips_pending_only(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        pending_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/now-first/",
                "username": "now-first",
                "name": "Now First",
                "status": "pending",
            },
        )
        queued_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/still-queued/",
                "username": "still-queued",
                "status": "queued",
            },
        )
        changed = apply_accepted(conn, [pending_id, queued_id], timestamps={pending_id: "2026-11-12"})
        pending = conn.execute("SELECT status, degree FROM leads WHERE id = ?", (pending_id,)).fetchone()
        queued = conn.execute("SELECT status FROM leads WHERE id = ?", (queued_id,)).fetchone()
        event = conn.execute(
            "SELECT action, timestamp FROM events WHERE lead_id = ? AND action = 'accepted'",
            (pending_id,),
        ).fetchone()
    assert changed == 1
    assert pending["status"] == "accepted"
    assert pending["degree"] == "1st"
    assert queued["status"] == "queued"
    assert event["timestamp"].startswith("2026-11-12")


def test_restore_failed_skipped_to_queue(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        failed_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/failed-restore/",
                "username": "failed-restore",
                "tier": "A",
                "status": "failed",
                "scores": {"composite": 90},
                "rationale": "Score 90/100: recruiter",
            },
        )
        skipped_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/skipped-restore/",
                "username": "skipped-restore",
                "tier": "B",
                "status": "skipped",
                "scores": {"composite": 50},
                "rationale": "Score 50/100: recruiter",
            },
        )
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/fixture-skip/",
                "username": "fixture-skip",
                "tier": "A",
                "status": "skipped",
                "scores": {"composite": 94},
                "rationale": "fixture dry-run lead; not a real recruiter",
            },
        )
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/not-recruiter/",
                "username": "not-recruiter",
                "tier": None,
                "status": "skipped",
                "rationale": "title is not recruiter/TA",
            },
        )
        counts = restore_failed_skipped_to_queue(conn)
        failed = conn.execute("SELECT status FROM leads WHERE id = ?", (failed_id,)).fetchone()
        skipped = conn.execute("SELECT status FROM leads WHERE id = ?", (skipped_id,)).fetchone()
        fixture = conn.execute(
            "SELECT status FROM leads WHERE linkedin_url = ?",
            ("https://www.linkedin.com/in/fixture-skip/",),
        ).fetchone()
        junk = conn.execute(
            "SELECT status FROM leads WHERE linkedin_url = ?",
            ("https://www.linkedin.com/in/not-recruiter/",),
        ).fetchone()
    assert counts == {"restored_failed": 1, "restored_skipped": 1, "restored_total": 2}
    assert failed["status"] == "queued"
    assert skipped["status"] == "queued"
    assert fixture["status"] == "skipped"
    assert junk["status"] == "skipped"


def test_apply_browser_queue_from_skipped_status(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        lead_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/skipped-apply/",
                "username": "skipped-apply",
                "tier": "B",
                "status": "skipped",
                "scores": {"composite": 50},
            },
        )
        counts = apply_browser_queue(conn, sent_ids=[lead_id], already_ids=[], email_ids=[])
        row = conn.execute("SELECT status FROM leads WHERE id = ?", (lead_id,)).fetchone()
    assert counts == {"sent": 1, "already": 0, "email": 0, "accepted": 0}
    assert row["status"] == "pending"
