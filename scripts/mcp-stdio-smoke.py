#!/usr/bin/env python3
"""Fail if the pinned MCP server writes a non-JSON banner onto stdout.

linkedinify discover treats a broken MCP pipe as an empty search
(discovered=0). mcp-server-linkedin 4.30.0 prints a FastMCP Rich banner on
stdout; 4.28.0 keeps that banner on stderr. Deploy runs this after install.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = os.environ.get("MCP_SERVER_VERSION", "4.28.0")


def installed_version() -> str:
    listed = subprocess.run(
        ["uv", "tool", "list"],
        check=False,
        capture_output=True,
        text=True,
    )
    for line in listed.stdout.splitlines():
        if line.startswith("mcp-server-linkedin v"):
            return line.split()[1].removeprefix("v")
    return ""


def stdout_is_clean() -> bool:
    env = os.environ.copy()
    env["PATH"] = f"{Path.home() / '.local' / 'bin'}:{env.get('PATH', '')}"
    env.setdefault("LOG_LEVEL", "ERROR")
    proc = subprocess.Popen(
        [str(ROOT / "scripts" / "mcp-linkedin.sh")],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=4)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
    text = out.decode("utf-8", errors="replace")
    if "╭" in text or "FastMCP" in text:
        print("mcp stdout is not JSON-only:\n" + text[:400], file=sys.stderr)
        return False
    return True


def main() -> int:
    got = installed_version()
    if got != PIN:
        print(f"mcp-server-linkedin is {got or 'missing'}; want {PIN}", file=sys.stderr)
        return 1
    if not stdout_is_clean():
        return 1
    print(f"mcp stdio smoke ok ({PIN})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
