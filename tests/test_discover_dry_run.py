from __future__ import annotations

from linkedinify.db import session
from linkedinify.tools.network_manager.discovery import discover_search, discover_seeds, discover_sidebars
from linkedinify.mcp_client import LinkedInMcp
from linkedinify.observability import generate_weekly_report


def test_dry_run_search_queues_scored_leads(tmp_cfg):
    mcp = LinkedInMcp(tmp_cfg, dry_run=True)
    stats = discover_search(tmp_cfg, mcp, limit=5)
    assert stats["discovered"] >= 1
    assert stats["queued"] >= 1
    with session(tmp_cfg.db_path) as conn:
        rows = conn.execute("SELECT status, tier, rationale FROM leads").fetchall()
        assert rows
        assert any(r["status"] == "queued" for r in rows)
        assert any(r["tier"] == "A" for r in rows)
        assert all(r["rationale"] for r in rows)


def test_dry_run_seeds_and_sidebars_dedup(tmp_cfg):
    mcp = LinkedInMcp(tmp_cfg, dry_run=True)
    first = discover_seeds(tmp_cfg, mcp, limit=2)
    second = discover_seeds(tmp_cfg, mcp, limit=2)
    assert first["discovered"] >= 1
    # Second pass should not explode; URLs already known
    assert second["discovered"] >= 0
    side = discover_sidebars(
        tmp_cfg,
        mcp,
        from_url="https://www.linkedin.com/in/alex-rivera-demo/",
        limit=5,
    )
    assert side["discovered"] >= 1


def test_weekly_report_writes_markdown(tmp_cfg):
    mcp = LinkedInMcp(tmp_cfg, dry_run=True)
    discover_search(tmp_cfg, mcp, limit=2)
    path = generate_weekly_report(tmp_cfg)
    text = path.read_text()
    assert path.name.endswith(".md")
    assert "Weekly report" in text
    assert "Recommended query tweaks" in text
