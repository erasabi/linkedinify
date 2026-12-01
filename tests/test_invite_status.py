from linkedinify.tools.network_manager.worker import pending_reconcile_targets
from linkedinify.parsers import (
    identity_from_lines,
    lead_status_from_connect,
    looks_like_person_name,
    relationship_from_profile_text,
)


def test_mcp_connected_is_request_sent_not_accepted():
    assert lead_status_from_connect({"status": "connected", "message": "Connection request sent"}) == "pending"
    assert lead_status_from_connect({"status": "pending"}) == "pending"
    assert lead_status_from_connect({"status": "already_connected"}) == "already_connected"
    assert lead_status_from_connect({"status": "accepted"}) == "accepted"


def test_person_name_rejects_search_card_chrome():
    assert looks_like_person_name("April J.")
    assert looks_like_person_name("Tammy S.")
    assert not looks_like_person_name("Connect")
    assert not looks_like_person_name("Atlanta, Georgia, United States")
    assert not looks_like_person_name("Luke Scanlon is a mutual connection")
    assert not looks_like_person_name("Principal Technical Recruiter | Dog Lover")
    identity = identity_from_lines(
        [
            "Connect",
            "Atlanta, Georgia, United States",
            "April J.",
            "She/Her",
            "Technical Recruiter at Motion Recruitment",
            "· 2nd",
        ]
    )
    assert identity["name"] == "April J."
    assert identity["title"] == "Technical Recruiter"
    assert identity["company"] == "Motion Recruitment"


def test_profile_text_distinguishes_pending_and_first_degree():
    assert relationship_from_profile_text("Jane Doe\nRecruiter\nAtlanta\n1st") == "accepted"
    assert relationship_from_profile_text("Pending, click to withdraw invitation") == "pending"
    assert relationship_from_profile_text("Jane Doe\n2nd\nAtlanta") == "unknown"
    assert relationship_from_profile_text("1st\nPending") == "pending"


def test_reconcile_targets_are_pending_not_bad_name_queue():
    rows = [
        {"id": 1, "status": "queued", "name": "Connect", "title": "Atlanta, Georgia, United States"},
        {"id": 2, "status": "pending", "name": "Jane Doe", "title": "Technical Recruiter"},
        {"id": 3, "status": "skipped", "name": "Connect", "title": None},
        {"id": 4, "status": "pending", "name": "Sam Lee", "title": "Recruiter"},
    ]
    targets = pending_reconcile_targets(rows, cap=30)
    assert [row["id"] for row in targets] == [2, 4]
    assert pending_reconcile_targets(rows, cap=1)[0]["id"] == 2
