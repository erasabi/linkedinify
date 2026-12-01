from __future__ import annotations

from linkedinify.db import session, upsert_lead
from linkedinify.tools.network_manager.scorer import apply_stored_name_factors, name_origin_factor, score_profile


def test_fixture_profiles_tier_and_skip(fixture_profiles):
    for profile in fixture_profiles:
        result = score_profile(profile)
        if profile.get("expected_skip"):
            assert result.skip, f"{profile['id']} should skip"
            continue
        assert not result.skip, f"{profile['id']} should score: {result.skip_reason}"
        assert result.tier == profile["expected_tier"], (
            f"{profile['id']} expected {profile['expected_tier']} got {result.tier} {result.scores}"
        )
        assert result.rationale
        assert "composite" in result.scores


def test_atlanta_outweighs_remote_generic():
    atlanta = score_profile(
        {
            "title": "Technical Recruiter",
            "company": "Motion Recruitment",
            "location": "Atlanta, GA",
            "extra": "React TypeScript PWA",
        }
    )
    remote = score_profile(
        {
            "title": "IT Recruiter",
            "company": "Staffing Inc",
            "location": "Remote, United States",
        }
    )
    assert not atlanta.skip and not remote.skip
    assert atlanta.scores["composite"] > remote.scores["composite"]
    assert atlanta.tier == "A"
    assert remote.tier == "B"


def test_rationale_mentions_tier_and_location():
    result = score_profile(
        {
            "title": "Technical Recruiter",
            "company": "Optomi",
            "location": "Atlanta, Georgia",
            "extra": "hiring React engineers",
        }
    )
    assert "tier A" in result.rationale
    assert "home metro" in result.rationale
    assert result.company_type == "agency"


def test_more_list_traits_score_higher():
    one = score_profile(
        {
            "title": "Technical Recruiter",
            "company": "Optomi",
            "location": "Dallas, TX",
        }
    )
    many = score_profile(
        {
            "title": "Technical Recruiter",
            "company": "Optomi",
            "location": "Atlanta, GA",
            "extra": "engineering manager government enterprise cybersecurity",
        }
    )
    assert not one.skip and not many.skip
    assert many.scores["composite"] > one.scores["composite"]
    assert many.tier == "A"


def _recruiter(name: str, **extra: object) -> dict:
    profile = {
        "name": name,
        "title": "Technical Recruiter",
        "company": "Motion Recruitment",
        "location": "Atlanta, GA",
        "extra": "React TypeScript",
        "search_section": "recruiters",
    }
    profile.update(extra)
    return profile


def test_recruiting_manager_and_search_query_are_not_skipped():
    titled = score_profile(
        {
            "title": "Recruiting Manager",
            "company": "Acme",
            "location": "Remote",
        }
    )
    from_search = score_profile(
        {
            "name": "May Elsayed",
            "title": None,
            "source_detail": '"recruiting manager" Remote',
            "search_section": "recruiters",
        }
    )
    engineer = score_profile(
        {
            "title": "Senior Software Engineer",
            "source_detail": "recruiter Remote",
            "search_section": "recruiters",
        }
    )
    assert not titled.skip
    assert titled.tier
    assert "composite" in titled.scores
    assert not from_search.skip
    assert from_search.scores.get("composite", 0) > 0
    assert engineer.skip


def test_rescore_stored_leads_queues_empty_title_search_hits(tmp_cfg):
    from linkedinify.tools.network_manager.scorer import rescore_stored_leads

    with session(tmp_cfg.db_path) as conn:
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/may-elsayed-104502b/",
                "username": "may-elsayed-104502b",
                "name": "May Elsayed",
                "title": None,
                "source": "search",
                "source_detail": "recruiter Remote",
                "status": "skipped",
                "scores": {"matched": {}},
                "rationale": "title is not recruiter/TA",
            },
        )
        counts = rescore_stored_leads(conn)
        row = conn.execute(
            "SELECT status, tier, scores_json, rationale FROM leads WHERE username = ?",
            ("may-elsayed-104502b",),
        ).fetchone()
    assert counts["queued"] == 1
    assert row["status"] == "queued"
    assert row["tier"]
    scores = __import__("json").loads(row["scores_json"])
    assert scores.get("composite", 0) > 0
    assert "title is not recruiter/TA" not in (row["rationale"] or "")


def test_name_origin_scales_recruiter_composite_only():
    anglo = score_profile(_recruiter("Jane Miller"))
    indian = score_profile(_recruiter("Priya Sharma"))
    arabic = score_profile(_recruiter("Omar Hassan"))
    israeli = score_profile(_recruiter("Yael Cohen"))
    sandoval = score_profile(_recruiter("Joey Sandoval"))
    leader = score_profile(
        _recruiter("Priya Sharma", title="Engineering Manager", search_section="others"),
        targets={"others_title_tokens": ["engineering manager"], "recruiter_title_tokens": ["recruiter"]},
    )
    assert anglo.scores["name_factor"] == 1
    assert indian.scores["name_factor"] == 0.25
    assert arabic.scores["name_factor"] == 0.25
    assert abs(indian.scores["composite"] - anglo.scores["composite"] * 0.25) < 0.01
    assert abs(arabic.scores["composite"] - anglo.scores["composite"] * 0.25) < 0.01
    assert israeli.scores["composite"] == anglo.scores["composite"]
    assert israeli.scores["name_factor"] == 1
    assert sandoval.scores["name_factor"] == 1
    assert not indian.skip and indian.tier == anglo.tier
    assert "Name-origin weight 0.25" in indian.rationale
    assert leader.scores["name_factor"] == 1
    assert name_origin_factor("Vaishnavi") == 1.0
    assert name_origin_factor("Vaishnavi Iyer") == 0.25
    assert name_origin_factor("Vaishnavi Katagi") == 0.25
    assert name_origin_factor("Devon Blake") == 1.0
    assert name_origin_factor("Dev Prasad") == 0.25
    assert name_origin_factor("Lior Benisty") == 1.0


def test_apply_stored_name_factors_is_idempotent(tmp_cfg):
    with session(tmp_cfg.db_path) as conn:
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/priya-sharma/",
                "username": "priya-sharma",
                "name": "Priya Sharma",
                "status": "queued",
                "tier": "A",
                "scores": {"composite": 80, "atlanta": 32},
                "rationale": "Score 80/100: recruiter; matches tier A.",
            },
        )
        upsert_lead(
            conn,
            {
                "linkedin_url": "https://www.linkedin.com/in/hiring-leader/",
                "username": "hiring-leader",
                "name": "Priya Sharma",
                "status": "queued",
                "tier": "A",
                "scores": {"composite": 80},
                "rationale": "Score 80/100: hiring leader; matches tier A.",
            },
        )
        first = apply_stored_name_factors(conn)
        row = conn.execute(
            "SELECT scores_json, rationale, status FROM leads WHERE username = ?",
            ("priya-sharma",),
        ).fetchone()
        leader = conn.execute(
            "SELECT scores_json FROM leads WHERE username = ?",
            ("hiring-leader",),
        ).fetchone()
        second = apply_stored_name_factors(conn)
    scores = __import__("json").loads(row["scores_json"])
    assert first["penalized"] == 1
    assert first["hiring_leaders"] == 1
    assert scores["composite"] == 20
    assert scores["name_factor"] == 0.25
    assert row["status"] == "queued"
    assert "Name-origin weight 0.25" in row["rationale"]
    assert __import__("json").loads(leader["scores_json"])["composite"] == 80
    assert second["penalized"] == 0
    assert second["already"] == 1
