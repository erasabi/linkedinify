from datetime import date

from linkedinify.db import record_inbound_threads, session
from linkedinify.messages import inbound_from_elements


def test_inbound_from_elements_skips_self_and_old_threads():
    elements = [
        {
            "backendUrn": "urn:li:messagingThread:inbound",
            "createdAt": 1794249790108,
            "creator": {"hostIdentityUrn": "urn:li:fsd_profile:OTHER"},
        },
        {
            "backendUrn": "urn:li:messagingThread:self",
            "createdAt": 1794249790108,
            "creator": {"hostIdentityUrn": "urn:li:fsd_profile:SELF"},
        },
        {
            "backendUrn": "urn:li:messagingThread:old",
            "createdAt": 1600000000000,
            "creator": {"hostIdentityUrn": "urn:li:fsd_profile:OTHER"},
        },
    ]
    found = inbound_from_elements(elements, "SELF", not_before=date(2026, 1, 1))
    assert found == [{"id": "urn:li:messagingThread:inbound", "started_on": "2026-11-09"}]


def test_record_inbound_threads_counts_each_id_once(tmp_cfg):
    threads = [
        {"id": "t1", "started_on": "2026-11-09"},
        {"id": "t2", "started_on": "2026-11-09"},
        {"id": "t1", "started_on": "2026-11-11"},
    ]
    with session(tmp_cfg.db_path) as conn:
        first = record_inbound_threads(conn, threads)
        second = record_inbound_threads(conn, threads)
        from linkedinify.db import message_inbound_days

        days = message_inbound_days(conn)
    assert first["added"] == 2
    assert first["messages"] == 2
    assert second["added"] == 0
    assert days == {"2026-11-09": 2}
