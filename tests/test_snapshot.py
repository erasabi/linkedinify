import json

import pytest

from linkedinify.db import session, utcnow
from linkedinify.tools.network_manager.snapshot import apply_outcomes, export_full, export_queue, import_full, load_doc, write_doc


def _lead(conn, *, status="queued", username="ada", lead_id=None):
    now = utcnow()
    scores = json.dumps({"composite": 10})
    if lead_id is None:
        conn.execute(
            """
            INSERT INTO leads (linkedin_url, username, name, scores_json, tier, status, created_at, updated_at)
            VALUES (?, ?, 'Ada', ?, 'A', ?, ?, ?)
            """,
            (f"https://www.linkedin.com/in/{username}/", username, scores, status, now, now),
        )
    else:
        conn.execute(
            """
            INSERT INTO leads (id, linkedin_url, username, name, scores_json, tier, status, created_at, updated_at)
            VALUES (?, ?, ?, 'Ada', ?, 'A', ?, ?, ?)
            """,
            (lead_id, f"https://www.linkedin.com/in/{username}/", username, scores, status, now, now),
        )


def test_export_queue_shape(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        _lead(conn)
    doc = export_queue(tmp_cfg)
    assert doc["format"] == "linkedinify-snapshot/v1"
    assert doc["kind"] == "queue"
    assert doc["queue"]["queued"][0]["username"] == "ada"
    assert doc["queue"]["outcomes"]["sent"] == []
    assert "weekly_cap" in doc["meta"]


def test_import_results_marks_pending(tmp_cfg, tmp_path):
    with session(tmp_cfg.db_path) as conn:
        _lead(conn, lead_id=7)
    doc = export_queue(tmp_cfg)
    doc["kind"] = "results"
    doc["queue"]["outcomes"]["sent"] = [7]
    path = tmp_path / "snap.results.json"
    write_doc(doc, path)
    counts = apply_outcomes(tmp_cfg, load_doc(path))
    assert counts["sent"] == 1
    with session(tmp_cfg.db_path) as conn:
        status = conn.execute("SELECT status FROM leads WHERE id = 7").fetchone()["status"]
    assert status == "pending"
    again = apply_outcomes(tmp_cfg, load_doc(path))
    assert again["sent"] == 0


def test_full_import_refuses_nonempty_without_force(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        _lead(conn)
    doc = export_full(tmp_cfg)
    with pytest.raises(ValueError, match="--force"):
        import_full(tmp_cfg, doc, force=False)
