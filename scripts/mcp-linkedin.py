#!/usr/bin/env python3
"""Drive mcp-server-linkedin on stdio and hold the session lock.

Windows has no flock. This process keeps the lock until the server exits.
Install noise goes to stderr so the stdio pipe stays JSON-RPC.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

MCP_PACKAGE = os.environ.get("MCP_SERVER_PACKAGE", "mcp-server-linkedin")
MCP_VERSION = os.environ.get("MCP_SERVER_VERSION", "4.28.0")
LOCK_WAIT = float(os.environ.get("MCP_LOCK_WAIT_SECONDS", "900"))


def _import_lock():
    try:
        from linkedinify.session_lock import acquire, session_lock_path
    except ImportError:
        root = Path(__file__).resolve().parents[1] / "src"
        sys.path.insert(0, str(root))
        from linkedinify.session_lock import acquire, session_lock_path
    return acquire, session_lock_path


def _prepend_local_bin() -> None:
    local_bin = str(Path.home() / ".local" / "bin")
    os.environ["PATH"] = local_bin + os.pathsep + os.environ.get("PATH", "")


def _tool_bin() -> str:
    name = "mcp-server-linkedin.exe" if sys.platform == "win32" else "mcp-server-linkedin"
    found = shutil.which(name) or shutil.which("mcp-server-linkedin")
    if found:
        return found
    candidate = local_bin / name
    if candidate.is_file():
        return str(candidate)
    print(
        f"linkedin-mcp: uv not found and {MCP_PACKAGE} is not installed",
        file=sys.stderr,
    )
    raise SystemExit(1)


def _ensure_server() -> str:
    _prepend_local_bin()
    uv = shutil.which("uv")
    if uv is None:
        return _tool_bin()
    listed = subprocess.run([uv, "tool", "list"], capture_output=True, text=True, check=False)
    installed = ""
    for line in (listed.stdout or "").splitlines():
        if line.startswith("mcp-server-linkedin v"):
            parts = line.split()
            if len(parts) > 1:
                installed = parts[1].lstrip("v")
            break
    if installed != MCP_VERSION:
        subprocess.run(
            [uv, "tool", "install", f"{MCP_PACKAGE}=={MCP_VERSION}", "--force"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=sys.stderr,
        )
    return _tool_bin()


def main() -> int:
    acquire, session_lock_path = _import_lock()
    try:
        acquire(session_lock_path(), LOCK_WAIT)
    except TimeoutError:
        print(
            f"linkedin-mcp: timed out waiting for browser session lock ({int(LOCK_WAIT)}s)",
            file=sys.stderr,
        )
        return 2
    binary = _ensure_server()
    args = [binary, "--no-auto-import", "--log-level", os.environ.get("LOG_LEVEL", "ERROR"), *sys.argv[1:]]
    proc = subprocess.Popen(args)
    return proc.wait()


if __name__ == "__main__":
    raise SystemExit(main())
