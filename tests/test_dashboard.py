from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from linkedinify.dashboard import PAGE, create_app
from linkedinify.db import add_event, session, start_run, upsert_lead
from linkedinify.tools.network_manager.query_builder import load_priorities


def _seed(cfg) -> None:
    with session(cfg.db_path) as conn:
        lead_id = upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/april-demo-recruiter/",
                "username": "april-demo-recruiter",
                "name": "April Johnson",
                "title": "Senior Technical Recruiter — React / TypeScript",
                "company": "Georgia talent shop",
                "location": "Atlanta, GA",
                "source": "search",
                "source_detail": "atlanta react recruiter",
                "company_type": "agency",
                "scores": {
                    "atlanta": 30,
                    "frontend": 24,
                    "fullstack_cloud": 0,
                    "broad_senior": 10,
                    "agency": 4,
                    "composite": 82,
                    "matched": {"frontend": ["react", "typescript"], "atlanta": ["atlanta"]},
                },
                "tier": "A",
                "rationale": "Score 82/100: Atlanta frontend recruiter.",
                "status": "queued",
            },
        )
        add_event(conn, action="discovered", lead_id=lead_id, payload={"source": "search"})
        start_run(conn, "discover-search")


def test_dashboard_page_and_apis(tmp_cfg):
    _seed(tmp_cfg)
    client = TestClient(create_app(tmp_cfg))

    page = client.get("/")
    assert page.status_code == 200
    assert "linkedinify" in page.text
    assert "/api/overview" in page.text

    overview = client.get("/api/overview").json()
    assert overview["queued"] == 1
    assert overview["daily_cap"] >= 1
    assert overview["recent_runs"]
    assert overview["next_sends"]
    assert overview["next_sends"][0]["tier"] == "A"

    leads = client.get("/api/leads").json()
    assert len(leads) == 1
    lead = leads[0]
    assert lead["name"] == "April Johnson"
    assert lead["composite"] == 82
    assert lead["scores"]["atlanta"] == 30
    assert lead["matched"]["frontend"] == ["react", "typescript"]
    assert lead["last_event"]["action"] == "discovered"
    assert lead["would_attach_note"] is True
    assert "Hey April!" in (lead["note_preview"] or "")

    detail = client.get(f"/api/leads/{lead['id']}").json()
    assert len(detail["events"]) == 1
    assert detail["rationale"].startswith("Score 82")

    events = client.get("/api/events").json()
    assert events[0]["action"] == "discovered"
    assert events[0]["lead_name"] == "April Johnson"


def test_dashboard_script_parses():
    html = Path(PAGE).read_text()
    match = re.search(r"<script>(.*)</script>", html, re.S)
    assert match, "dashboard.html has no script"
    script = match.group(1)
    node = shutil.which("node")
    assert node, "node is required to syntax-check dashboard.html"
    result = subprocess.run([node, "--check"], input=script, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr


def test_blank_name_does_not_break_leads_api(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/blank-name/",
                "username": "blank-name",
                "name": "   ",
                "title": "Recruiter",
                "status": "queued",
                "tier": "A",
                "scores": {"composite": 90},
            },
        )
    client = TestClient(create_app(tmp_cfg))
    leads = client.get("/api/leads")
    assert leads.status_code == 200
    preview = leads.json()[0]["note_preview"] or ""
    assert preview.startswith("Hey!")


def test_dashboard_identity_export_and_priorities(tmp_cfg, tmp_path):
    _seed(tmp_cfg)
    src = Path(tmp_cfg.raw["discovery"]["priorities_file"])
    dest = tmp_path / "search_priorities.txt"
    dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    tmp_cfg.raw["discovery"]["priorities_file"] = str(dest)
    tmp_cfg.raw.setdefault("profile", {})["name"] = "April Johnson"
    client = TestClient(create_app(tmp_cfg))

    page = client.get("/")
    assert 'id="who"' in page.text
    assert "Export send queue" in page.text
    assert "Import send results" in page.text
    assert "Edit search priorities" in page.text

    identity = client.get("/api/overview").json()["identity"]
    assert identity == {"name": "April Johnson"}

    exported = client.get("/api/export/queue")
    assert exported.status_code == 200
    assert "linkedinify-queue.json" in exported.headers["content-disposition"]
    doc = exported.json()
    assert doc["format"] == "linkedinify-snapshot/v1"
    assert doc["kind"] == "queue"
    assert doc["queue"]["queued"][0]["username"] == "april-demo-recruiter"
    assert "weekly_cap" in doc["meta"]

    lead_id = doc["queue"]["queued"][0]["id"]
    imported = client.post("/api/import", json={
        "format": "linkedinify-snapshot/v1",
        "kind": "results",
        "queue": {"outcomes": {"sent": [lead_id], "already": [], "email": [], "accepted": []}},
    })
    assert imported.status_code == 200
    assert imported.json()["counts"]["sent"] == 1
    assert client.get("/api/leads").json()[0]["status"] == "pending"

    refused = client.post("/api/import", json={"format": "nope", "kind": "results"})
    assert refused.status_code == 400
    full_refused = client.post("/api/import", json={"format": "linkedinify-snapshot/v1", "kind": "full"})
    assert full_refused.status_code == 400

    current = client.get("/api/priorities").json()
    assert current["recruiters"]["roles"]
    assert current["recruiters"]["traits"]
    current["recruiters"]["traits"][0] = "located or hiring for jobs in Austin or remote"
    current["others"]["traits"] = ["employed in Austin"]
    saved = client.put("/api/priorities", json={
        "recruiters": current["recruiters"],
        "others": current["others"],
    })
    assert saved.status_code == 200
    loaded = load_priorities(dest)
    assert loaded["recruiters"].characteristics[0].phrase.startswith("located or hiring for jobs in Austin")
    assert loaded["others"].characteristics[0].phrase == "employed in Austin"

    rejected = client.put("/api/priorities", json={"recruiters": {"roles": [], "traits": []}, "others": {}})
    assert rejected.status_code == 400
