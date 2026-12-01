from linkedinify.parsers import parse_person_profile, parse_search_people


def test_parse_search_people_reads_middot_cards():
    payload = {
        "url": "https://www.linkedin.com/search/results/people/",
        "sections": {
            "results": (
                "May Elsayed · Recruiting Manager at Acme · United States\n"
                "https://www.linkedin.com/in/may-elsayed-104502b/\n"
                "Scott Gemmill\nTalent Acquisition Partner\nRemote\n"
                "https://www.linkedin.com/in/scottgemmill/"
            )
        },
    }
    leads = {lead["username"]: lead for lead in parse_search_people(payload, source_detail="recruiter Remote")}
    assert leads["may-elsayed-104502b"]["name"] == "May Elsayed"
    assert "Recruiting Manager" in (leads["may-elsayed-104502b"]["title"] or "")
    assert leads["scottgemmill"]["title"] == "Talent Acquisition Partner"


def test_parse_person_profile_uses_experience_when_headline_missing():
    parsed = parse_person_profile(
        {
            "url": "https://www.linkedin.com/in/tess-haber-ab899663/",
            "sections": {
                "main_profile": "Tess Haber\nUnited States",
                "experience": "Recruiting Manager at Optomi · Full-time\nAtlanta, Georgia, United States",
            },
        },
        username="tess-haber-ab899663",
    )
    assert parsed["name"] == "Tess Haber"
    assert parsed["title"] == "Recruiting Manager"
    assert "Optomi" in (parsed["company"] or "")
