from linkedinify.tools.network_manager.priorities_setup import _guesses_from_payload, payload_needs_login


def test_expired_session_is_not_a_job_family_guess():
    payload = (
        "Session expired. A login browser window has been opened. "
        "Sign in with your LinkedIn credentials there, then retry this tool."
    )
    assert payload_needs_login(payload)
    guess = _guesses_from_payload(payload)
    assert guess.metro == ""
    assert guess.job_family == ""
