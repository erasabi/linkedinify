"""Discover and reconcile when the machine is awake, not on a timer that assumes always-on."""

from __future__ import annotations

import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from linkedinify.config import AppConfig
from linkedinify.db import finish_run, session, start_run
from linkedinify.session_lock import lock_is_held
from linkedinify.tools.network_manager.discovery import discover_search, discover_seeds
from linkedinify.mcp_client import LinkedInMcp
from linkedinify.tools.network_manager.worker import reconcile_invites


def battery_from_ac_line(status: int) -> bool | None:
    """Map a Windows ACLineStatus byte. 0 is battery, 1 is AC, anything else is unknown."""
    if status == 0:
        return True
    if status == 1:
        return False
    return None


def on_battery() -> bool | None:
    """True/False when the OS can tell. None means unknown (proceed)."""
    if sys.platform == "win32":
        return _windows_on_battery()
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(["pmset", "-g", "batt"], text=True, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.CalledProcessError):
            return None
        if "Battery Power" in out:
            return True
        if "AC Power" in out:
            return False
        return None
    root = Path("/sys/class/power_supply")
    if not root.is_dir():
        return None
    saw = False
    for status in root.glob("*/status"):
        try:
            text = status.read_text().strip().lower()
        except OSError:
            continue
        saw = True
        if text == "discharging":
            return True
    return False if saw else None


def network_ok() -> bool:
    try:
        with urllib.request.urlopen("https://www.linkedin.com", timeout=8) as resp:
            return int(getattr(resp, "status", 200)) < 500
    except OSError:
        return False


def _windows_on_battery() -> bool | None:
    import ctypes

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = SYSTEM_POWER_STATUS()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    return battery_from_ac_line(int(status.ACLineStatus))


def mcp_lock_held() -> bool:
    return lock_is_held()


def _last_discover(cfg: AppConfig) -> datetime | None:
    with session(cfg.db_path) as conn:
        row = conn.execute(
            """
            SELECT ended_at, started_at FROM runs
            WHERE kind LIKE 'discover%' AND (stop_reason IS NULL OR stop_reason NOT LIKE 'skip:%')
            ORDER BY id DESC LIMIT 1
            """
        ).fetchone()
    if not row:
        return None
    raw = row["ended_at"] or row["started_at"]
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def catch_up_due(cfg: AppConfig) -> bool:
    hours = float(cfg.section("discovery").get("catch_up_hours", 12))
    last = _last_discover(cfg)
    if last is None:
        return True
    age = datetime.now(timezone.utc) - last
    return age.total_seconds() >= hours * 3600


def run_catch_up(cfg: AppConfig) -> dict[str, str]:
    reason = None
    if on_battery() is True:
        reason = "skip:battery"
    elif not network_ok():
        reason = "skip:offline"
    elif mcp_lock_held():
        reason = "skip:mcp-lock"
    elif not catch_up_due(cfg):
        reason = "skip:recent"
    with session(cfg.db_path) as conn:
        run_id = start_run(conn, "catch-up")
    if reason:
        with session(cfg.db_path) as conn:
            finish_run(conn, run_id, stop_reason=reason)
        return {"status": "skipped", "reason": reason}

    mcp = LinkedInMcp(cfg, dry_run=cfg.dry_run_default)
    search = discover_search(cfg, mcp)
    seeds = discover_seeds(cfg, mcp)
    reconciled = None
    with session(cfg.db_path) as conn:
        pending = conn.execute(
            "SELECT COUNT(*) AS n FROM leads WHERE status = 'pending'"
        ).fetchone()["n"]
    if pending and not cfg.dry_run_default:
        reconciled = reconcile_invites(cfg, LinkedInMcp(cfg, dry_run=False), force=False)
    with session(cfg.db_path) as conn:
        finish_run(conn, run_id, stop_reason=None, discovered_count=int((search or {}).get("queued", 0) or 0))
    return {
        "status": "ran",
        "search": str(search),
        "seeds": str(seeds),
        "reconcile": str(reconciled),
    }
