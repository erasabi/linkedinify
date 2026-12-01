"""Windows path, lock, cookie, and task helpers. No Windows host required."""

from __future__ import annotations

import base64
import os
from pathlib import Path

from linkedinify.catchup import battery_from_ac_line
from linkedinify.config import config_home, data_home
from linkedinify.messages import chrome_cookie_parts, dpapi_payload_from_local_state
from linkedinify.session_lock import acquire, lock_is_held, unlock
from linkedinify.setup_machine import service_load_note, task_xml, windows_mcp_launch


def test_windows_homes_use_appdata(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert config_home("win32") == tmp_path / "Roaming"
    assert data_home("win32") == tmp_path / "Local"


def test_xdg_override_wins_on_windows(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert config_home("win32") == tmp_path / "xdg-config"
    assert data_home("win32") == tmp_path / "xdg-data"


def test_posix_homes_stay_dotdirs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    assert config_home("darwin") == tmp_path / ".config"
    assert data_home("linux") == tmp_path / ".local" / "share"


def test_windows_mcp_launch_replaces_shell_script() -> None:
    launch = windows_mcp_launch("scripts/mcp-linkedin.sh", "win32", r"C:\py.exe", r"C:\mcp.py")
    assert launch == (r"C:\py.exe", [r"C:\mcp.py"])
    assert windows_mcp_launch("uvx", "win32", "py", "script") is None
    assert windows_mcp_launch("scripts/mcp-linkedin.sh", "darwin", "py", "script") is None


def test_session_lock_blocks_a_second_holder(tmp_path: Path) -> None:
    path = tmp_path / "stdio.lock"
    held = acquire(path, 1)
    assert lock_is_held(path) is True
    unlock(held)
    os.close(held)
    assert lock_is_held(path) is False


def test_dpapi_prefix_and_cookie_layout() -> None:
    payload = b"secret-key-material"
    document = {"os_crypt": {"encrypted_key": base64.b64encode(b"DPAPI" + payload).decode()}}
    assert dpapi_payload_from_local_state(document) == payload
    prefix, nonce, ciphertext = chrome_cookie_parts(b"v10" + b"n" * 12 + b"cipher-and-tag!!")
    assert prefix == "v10"
    assert nonce == b"n" * 12
    assert ciphertext.startswith(b"cipher")


def test_task_notes_and_dashboard_restart(tmp_path: Path) -> None:
    assert service_load_note("linkedinify-dashboard", 0, "") == "linkedinify-dashboard: loaded"
    assert "written, not loaded" in service_load_note("linkedinify-catchup", 1, "Access is denied")
    xml = task_xml(tmp_path / "linkedinify.cmd", "dashboard", "logon")
    assert "LogonTrigger" in xml
    assert "RestartOnFailure" in xml
    assert "dashboard" in xml
    hourly = task_xml(tmp_path / "linkedinify.cmd", "catch-up", "hourly")
    assert "PT1H" in hourly
    assert "DisallowStartIfOnBatteries>false" in hourly


def test_battery_ac_line() -> None:
    assert battery_from_ac_line(0) is True
    assert battery_from_ac_line(1) is False
    assert battery_from_ac_line(255) is None
