"""One browser session at a time. POSIX uses flock; Windows uses msvcrt."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path


def session_lock_path() -> Path:
    return Path.home() / ".linkedin-mcp" / "stdio.lock"


def lock_is_held(path: Path | None = None) -> bool:
    """True when another process already holds the session lock."""
    target = path or session_lock_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=True)
    fd = os.open(target, os.O_RDWR)
    try:
        try:
            lock_nb(fd)
        except BlockingIOError:
            return True
        unlock(fd)
        return False
    finally:
        os.close(fd)


def acquire(path: Path, wait_seconds: float) -> int:
    """Block until the exclusive lock is held. Returns the fd; the caller keeps it open."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            lock_nb(fd)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise TimeoutError(path)
            time.sleep(0.25)


def lock_nb(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BlockingIOError(exc.errno or 0, "session lock busy") from exc
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)
