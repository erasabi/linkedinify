from __future__ import annotations

from pathlib import Path

from linkedinify.config import load_config
from linkedinify.tools.network_manager.query_builder import (
    _parse_simple_list,
    build_search_queries,
    load_priorities,
    places_in_chunk,
    search_query_plan,
)

FIXTURE = Path(__file__).parent / "fixtures" / "search_priorities_sample.txt"


def _cfg_with_fixture():
    cfg = load_config()
    cfg.raw.setdefault("profile", {})["home_metro"] = "Atlanta"
    cfg.raw.setdefault("discovery", {})["priorities_file"] = str(FIXTURE)
    return cfg


def test_section_roles_and_numbered_characteristics():
    parsed = _parse_simple_list(
        """
recruiters: technical recruiter, sourcer
1 located or hiring for jobs in Atlanta or remote
2 those who hire for technical or technical leadership roles

others: engineering manager, hiring manager
1 employed in Atlanta
"""
    )
    assert parsed["recruiters"].roles == ["technical recruiter", "sourcer"]
    assert "Atlanta or remote" in parsed["recruiters"].characteristics[0].phrase
    assert parsed["recruiters"].characteristics[0].priority == 1
    assert parsed["others"].roles[0] == "engineering manager"

    data = load_priorities(FIXTURE)
    assert data["recruiters"].roles[0] == "technical recruiter"
    assert "Atlanta" in data["recruiters"].characteristics[0].phrase
    assert data["others"].roles[0] == "engineering manager"


def test_bullets_attach_to_numbered_item():
    parsed = _parse_simple_list(
        """
recruiters: recruiter
3 recruiters for the mentioned roles:
- for government jobs
- for stable companies
"""
    )
    phrase = parsed["recruiters"].characteristics[0].phrase
    assert parsed["recruiters"].characteristics[0].priority == 3
    assert "government jobs" in phrase
    assert "stable companies" in phrase


def test_build_queries_from_filled_priorities():
    cfg = _cfg_with_fixture()
    plan = build_search_queries(cfg, priorities_path=FIXTURE)
    labels = [q.phrase for q in plan]
    assert "atlanta" in labels
    assert "remote" in labels
    assert "tech-hiring" in labels
    assert "government" in labels
    assert "stable-employers" in labels
    assert "city" in labels
    assert "cursor-claude" in labels
    assert "community" in labels
    first = plan[0]
    assert first.section == "recruiters"
    assert first.phrase == "atlanta"
    assert first.boolean == '"technical recruiter"'
    assert first.location == "Atlanta"
    assert " OR " not in first.boolean
    extra_city = next(q for q in plan if q.phrase == "city")
    assert extra_city.location in {"New York", "Miami", "Los Angeles"}
    assert " OR " not in extra_city.boolean


def test_queries_stay_short_for_linkedin_people_search():
    cfg = _cfg_with_fixture()
    plan = build_search_queries(cfg, priorities_path=FIXTURE)
    atlanta = [q for q in plan if q.phrase == "atlanta"]
    assert len(atlanta) >= 8
    for query in plan:
        assert len(query.boolean) <= 64, query.boolean
        assert " OR " not in query.boolean, query.boolean


def test_search_query_plan_uses_priorities_file():
    cfg = _cfg_with_fixture()
    plan = search_query_plan(cfg)
    assert plan
    assert plan[0].section in {"recruiters", "others"}


def test_places_in_chunk_is_metro_generic():
    assert "Austin" in places_in_chunk("located or hiring for jobs in Austin or remote", "Austin")
    cities = places_in_chunk("recruiters from Denver, Seattle, or Chicago (only roles mentioned)", "")
    assert "Denver" in cities and "Seattle" in cities and "Chicago" in cities


def test_compile_uses_home_metro_not_hardcoded_city(tmp_path, monkeypatch):
    from linkedinify.config import AppConfig
    import yaml

    pri = tmp_path / "p.txt"
    pri.write_text(
        "recruiters: recruiter\n\n1 located or hiring for jobs in Austin or remote\n",
        encoding="utf-8",
    )
    repo = Path(__file__).resolve().parents[1]
    raw = yaml.safe_load((repo / "config.example.yaml").read_text())
    raw.setdefault("profile", {})["home_metro"] = "Austin"
    raw.setdefault("discovery", {})["priorities_file"] = str(pri)
    cfg = AppConfig(
        raw=raw,
        root=repo,
        config_path=tmp_path / "config.yaml",
        db_path=tmp_path / "db.sqlite",
        log_path=tmp_path / "log.jsonl",
        reports_dir=tmp_path / "reports",
        dry_run_default=True,
    )
    plan = build_search_queries(cfg, priorities_path=pri)
    assert any(q.location == "Austin" for q in plan)
    assert any(q.phrase == "remote" for q in plan)
