from linkedinify.tools.network_manager.scorer import score_profile


def test_others_section_accepts_hiring_manager():
    result = score_profile(
        {
            "title": "Engineering Manager — React platform",
            "location": "Atlanta, GA",
            "search_section": "others",
        },
        targets={
            "recruiter_title_tokens": ["recruiter"],
            "others_title_tokens": ["engineering manager", "hiring manager"],
            "frontend_keywords": ["react"],
            "fullstack_cloud_keywords": ["aws"],
            "atlanta_keywords": ["atlanta"],
            "southeast_keywords": [],
            "senior_keywords": [],
            "agency_tokens": [],
        },
    )
    assert not result.skip
    assert result.tier == "A"


def test_others_section_skips_recruiter_titles():
    result = score_profile(
        {
            "title": "Technical Recruiter",
            "location": "Atlanta, GA",
            "search_section": "others",
        },
        targets={
            "recruiter_title_tokens": ["recruiter"],
            "others_title_tokens": ["engineering manager"],
            "frontend_keywords": ["react"],
            "fullstack_cloud_keywords": [],
            "atlanta_keywords": ["atlanta"],
            "southeast_keywords": [],
            "senior_keywords": [],
            "agency_tokens": [],
        },
    )
    assert result.skip
