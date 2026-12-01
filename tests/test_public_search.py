from __future__ import annotations

from linkedinify.tools.network_manager.discovery import discover_search
from linkedinify.mcp_client import McpError
from linkedinify.parsers import looks_like_session_block
from linkedinify.tools.network_manager.public_search import parse_ddg_html, public_query


DDG_HTML = """
<html><body>
<div class="result">
<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.linkedin.com%2Fin%2Falex-rivera-demo%2F">Alex Rivera - Technical Recruiter at Motion Recruitment | LinkedIn</a>
<a class="result__snippet">Atlanta, GA · Hiring React engineers</a>
</div>
<div class="result">
<a class="result__a" href="https://www.linkedin.com/in/sam-patel-demo/">Sam Patel | LinkedIn</a>
<div class="result__snippet">Talent Partner in Georgia</div>
</div>
<div class="result">
<a class="result__a" href="https://www.linkedin.com/company/optomi/">Optomi | LinkedIn</a>
</div>
</body></html>
"""


def test_parse_ddg_html_extracts_profiles():
    leads = parse_ddg_html(DDG_HTML, source_detail="q")
    users = [l["username"] for l in leads]
    assert "alex-rivera-demo" in users
    assert "sam-patel-demo" in users
    assert all(l["source"] == "public_search" for l in leads)
    assert "optomi" not in users


def test_public_query_adds_location():
    q = public_query('"technical recruiter" AND Remote', "Atlanta")
    assert "site:linkedin.com/in" in q
    assert "Atlanta" in q


def test_session_block_markers():
    assert looks_like_session_block("linkedin login in progress")
    assert looks_like_session_block("HTTP 429 too many requests")
    assert looks_like_session_block({"status": "login_in_progress"})
    assert not looks_like_session_block({"results": "Technical Recruiter Atlanta"})


def test_session_block_falls_back_to_public(tmp_cfg, monkeypatch):
    def fake_public(keywords, location=None, limit=25, fetch=None):
        return [
            {
                "username": "public-demo",
                "linkedin_url": "https://www.linkedin.com/in/public-demo/",
                "source": "public_search",
                "title": "Technical Recruiter",
                "location": "Atlanta, GA",
                "text": "Technical Recruiter React Atlanta",
            }
        ]

    monkeypatch.setattr("linkedinify.tools.network_manager.discovery.search_public_people", fake_public)

    class Blocked:
        dry_run = False

        def call(self, tool, arguments=None):
            raise McpError("linkedin login in progress")

    stats = discover_search(tmp_cfg, Blocked(), limit=3)
    assert stats["via"] == "public"
    assert stats["discovered"] >= 1


def test_public_flag_skips_session(tmp_cfg, monkeypatch):
    def fake_public(keywords, location=None, limit=25, fetch=None):
        return [
            {
                "username": "forced-public",
                "linkedin_url": "https://www.linkedin.com/in/forced-public/",
                "source": "public_search",
                "title": "Technical Recruiter",
                "location": "Atlanta, GA",
            }
        ]

    monkeypatch.setattr("linkedinify.tools.network_manager.discovery.search_public_people", fake_public)

    class FailIfCalled:
        dry_run = False

        def call(self, tool, arguments=None):
            raise AssertionError("session search should not run")

    stats = discover_search(tmp_cfg, FailIfCalled(), limit=2, public=True)
    assert stats["via"] == "public"
    assert stats["discovered"] >= 1
