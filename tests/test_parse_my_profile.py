from linkedinify.parsers import job_family_from_headline, metro_from_location, parse_person_profile
from linkedinify.tools.network_manager.priorities_setup import _guesses_from_payload


def test_metro_rejects_json_url_blob():
    blob = '{"url":"https://www.linkedin.com/in/olia-zayshlaya-27a46bb4/","location":"Atlanta, Georgia"}'
    assert metro_from_location(blob) == ""
    assert metro_from_location("Atlanta, Georgia, United States") == "Atlanta"
    assert metro_from_location("Greater Austin Area") == "Austin"


def test_job_family_from_headline():
    assert job_family_from_headline("Senior Software Engineer at Acme") == "Software Engineer"
    assert job_family_from_headline('{"url":"https://linkedin.com/in/x"}') == ""


def test_parse_get_my_profile_structured_fields():
    parsed = parse_person_profile(
        {
            "url": "https://www.linkedin.com/in/olia-zayshlaya-27a46bb4/",
            "name": "Olia Zayshlaya",
            "headline": "Senior Software Engineer at Example",
            "location": "Atlanta, Georgia, United States",
        }
    )
    assert parsed["name"] == "Olia Zayshlaya"
    assert "Software Engineer" in (parsed["title"] or "")
    assert parsed["location"].startswith("Atlanta")
    guess = _guesses_from_payload(
        {
            "url": "https://www.linkedin.com/in/olia-zayshlaya-27a46bb4/",
            "name": "Olia Zayshlaya",
            "headline": "Senior Software Engineer at Example",
            "location": "Atlanta, Georgia, United States",
        }
    )
    assert guess.metro == "Atlanta"
    assert guess.job_family == "Software Engineer"
    assert guess.name == "Olia Zayshlaya"


def test_guesses_ignore_url_only_payload():
    guess = _guesses_from_payload({"url": "https://www.linkedin.com/in/olia-zayshlaya-27a46bb4/"})
    assert guess.metro == ""
    assert guess.job_family == ""


def test_mcp_main_profile_section_shape():
    """get_my_profile returns {url, sections: {main_profile: text}}, not top-level location."""
    payload = {
        "url": "https://www.linkedin.com/in/example-user/",
        "sections": {
            "main_profile": (
                "Example User\n"
                "Senior Software Engineer at Example\n"
                "Atlanta, Georgia, United States\n"
                "500+ connections"
            )
        },
    }
    parsed = parse_person_profile(payload)
    assert parsed["location"]
    assert "Atlanta" in parsed["location"]
    guess = _guesses_from_payload(payload)
    assert guess.metro == "Atlanta"
    assert "Software Engineer" in guess.job_family
