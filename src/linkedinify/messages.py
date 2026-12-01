"""Inbound LinkedIn thread starts for the dashboard chart.

Reads the host LinkedIn browser profile and counts a thread once, on the day
the other person created it. Repeating a sync does not double-count.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

QUERY_ID = "messengerConversations.cee0648f17e09c88a360194008a806c5"
CATEGORIES = ("PRIMARY_INBOX", "SECONDARY_INBOX", "ARCHIVE")
PROFILE_ROOT = Path.home() / ".linkedin-mcp" / "profile"


class MessageSyncError(RuntimeError):
    """The host LinkedIn session could not be read."""


def inbound_from_elements(
    elements: list[dict[str, Any]],
    self_id: str,
    *,
    not_before: date,
) -> list[dict[str, str]]:
    """Threads whose creator is not the signed-in member."""
    found: list[dict[str, str]] = []
    floor = not_before.isoformat()
    for element in elements:
        creator = str((element.get("creator") or {}).get("hostIdentityUrn") or "")
        thread_id = str(element.get("backendUrn") or element.get("entityUrn") or "")
        created = element.get("createdAt")
        if not thread_id or not creator or not created or creator.endswith(self_id):
            continue
        started = datetime.fromtimestamp(int(created) / 1000, timezone.utc).date().isoformat()
        if started < floor:
            continue
        found.append({"id": thread_id, "started_on": started})
    return found


def _cookie_db() -> Path | None:
    for relative in ("Default/Network/Cookies", "Default/Cookies"):
        path = PROFILE_ROOT / relative
        if path.is_file():
            return path
    return None


def _linux_key() -> bytes:
    return hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, dklen=16)


def dpapi_payload_from_local_state(document: dict[str, Any]) -> bytes:
    """Bytes after the DPAPI prefix in Chromium's os_crypt.encrypted_key."""
    try:
        encoded = document["os_crypt"]["encrypted_key"]
    except (KeyError, TypeError) as exc:
        raise MessageSyncError("Local State is missing os_crypt.encrypted_key") from exc
    raw = base64.b64decode(encoded)
    if raw.startswith(b"DPAPI"):
        return raw[5:]
    raise MessageSyncError("Local State os_crypt.encrypted_key is missing the DPAPI prefix")


def chrome_cookie_parts(encrypted: bytes) -> tuple[str, bytes, bytes]:
    """Prefix, 12-byte nonce, and ciphertext (including the GCM tag)."""
    prefix = encrypted[:3]
    if prefix not in (b"v10", b"v11", b"v20"):
        raise MessageSyncError("unrecognized Chromium cookie prefix")
    if len(encrypted) < 3 + 12 + 16:
        raise MessageSyncError("Chromium cookie blob is too short")
    return prefix.decode("ascii"), encrypted[3:15], encrypted[15:]


def _dpapi_unprotect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    blob_out = DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        raise MessageSyncError("could not decrypt the LinkedIn browser cookie")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _windows_key() -> bytes:
    path = PROFILE_ROOT / "Local State"
    if not path.is_file():
        raise MessageSyncError("no Chromium Local State under ~/.linkedin-mcp/profile")
    document = json.loads(path.read_text(encoding="utf-8"))
    return _dpapi_unprotect(dpapi_payload_from_local_state(document))


def _windows_cookie_plain(encrypted: bytes, key: bytes) -> str:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise MessageSyncError("cryptography is required to read Windows Chromium cookies") from exc
    if encrypted[:3] not in (b"v10", b"v11", b"v20"):
        return _dpapi_unprotect(encrypted).decode("utf-8", "replace")
    _prefix, nonce, ciphertext = chrome_cookie_parts(encrypted)
    try:
        plain = AESGCM(key).decrypt(nonce, ciphertext, None)
    except Exception as exc:
        raise MessageSyncError("could not decrypt the LinkedIn browser cookie") from exc
    return plain.decode("utf-8", "replace")


def _aes_cbc_decrypt(blob: bytes, key: bytes) -> bytes:
    if blob.startswith(b"v10") or blob.startswith(b"v11"):
        blob = blob[3:]
    iv = b" " * 16
    proc = subprocess.run(
        ["openssl", "enc", "-d", "-aes-128-cbc", "-K", key.hex(), "-iv", iv.hex(), "-nopad"],
        input=blob,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise MessageSyncError("could not decrypt the LinkedIn browser cookie")
    return proc.stdout.rstrip(b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a\x0b\x0c\x0d\x0e\x0f\x10")


def _host_key() -> bytes:
    if sys.platform == "win32":
        return _windows_key()
    return _linux_key()


def _decrypt_cookie(value: str, encrypted: bytes, key: bytes) -> str:
    if value:
        return value
    if not encrypted:
        return ""
    blob = bytes(encrypted)
    if sys.platform == "win32":
        return _windows_cookie_plain(blob, key)
    return _aes_cbc_decrypt(blob, key).decode("utf-8", "replace")


def linkedin_cookies() -> dict[str, str]:
    """li_at and JSESSIONID from the host mcp-server-linkedin profile."""
    db_path = _cookie_db()
    if db_path is None:
        raise MessageSyncError("no LinkedIn browser profile under ~/.linkedin-mcp/profile")
    key = _host_key()
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "Cookies"
        shutil.copy(db_path, copy)
        conn = sqlite3.connect(copy)
        try:
            rows = conn.execute(
                """
                SELECT name, value, encrypted_value FROM cookies
                WHERE host_key LIKE '%linkedin.com%' AND name IN ('li_at', 'JSESSIONID')
                """
            ).fetchall()
        finally:
            conn.close()
    cookies = {name: _decrypt_cookie(value or "", encrypted or b"", key) for name, value, encrypted in rows}
    if "li_at" not in cookies or "JSESSIONID" not in cookies:
        raise MessageSyncError("LinkedIn session cookies are missing from the host profile")
    return cookies


def _request(url: str, cookies: dict[str, str]) -> dict[str, Any]:
    csrf = cookies["JSESSIONID"].strip('"')
    header = "; ".join(f"{name}={value}" for name, value in cookies.items())
    req = urllib.request.Request(
        url,
        headers={
            "accept": "application/vnd.linkedin.normalized+json+2.1",
            "csrf-token": csrf,
            "x-restli-protocol-version": "2.0.0",
            "cookie": header,
            "user-agent": "Mozilla/5.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        raise MessageSyncError(f"LinkedIn messaging HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise MessageSyncError(f"LinkedIn messaging request failed: {exc.reason}") from exc


def _self_id(payload: dict[str, Any]) -> str:
    for item in payload.get("included") or []:
        urn = str(item.get("dashEntityUrn") or "")
        if "fsd_profile:" in urn:
            return urn.rsplit(":", 1)[-1]
    mini = str((payload.get("data") or {}).get("*miniProfile") or "")
    if mini:
        return mini.rsplit(":", 1)[-1]
    raise MessageSyncError("LinkedIn profile id was not in /voyager/api/me")


def _page(cookies: dict[str, str], self_id: str, category: str, before_ms: int) -> list[dict[str, Any]]:
    variables = (
        "(query:(predicateUnions:List((conversationCategoryPredicate:(category:"
        f"{category})))),count:20,mailboxUrn:urn%3Ali%3Afsd_profile%3A{self_id},lastUpdatedBefore:{before_ms})"
    )
    url = (
        "https://www.linkedin.com/voyager/api/voyagerMessagingGraphQL/graphql"
        f"?queryId={QUERY_ID}&variables={variables}"
    )
    payload = _request(url, cookies)
    box = (payload.get("data") or {}).get("messengerConversationsByCategoryQuery") or {}
    elements = box.get("elements") or []
    return elements if isinstance(elements, list) else []


def fetch_inbound_threads(*, not_before: date | None = None) -> list[dict[str, str]]:
    """Page the signed-in inbox for threads the other person started."""
    floor = not_before or (datetime.now(timezone.utc).date() - timedelta(days=400))
    floor_ms = int(datetime(floor.year, floor.month, floor.day, tzinfo=timezone.utc).timestamp() * 1000)
    cookies = linkedin_cookies()
    self_id = _self_id(_request("https://www.linkedin.com/voyager/api/me", cookies))
    found: dict[str, dict[str, str]] = {}
    for category in CATEGORIES:
        before = int(datetime.now(timezone.utc).timestamp() * 1000)
        seen_ids: set[str] = set()
        for _ in range(25):
            elements = _page(cookies, self_id, category, before)
            if not elements:
                break
            fresh = False
            oldest = before
            for element in elements:
                thread_id = str(element.get("backendUrn") or element.get("entityUrn") or "")
                activity = int(element.get("lastActivityAt") or element.get("createdAt") or 0)
                if activity and activity < oldest:
                    oldest = activity
                if thread_id and thread_id not in seen_ids:
                    seen_ids.add(thread_id)
                    fresh = True
            for thread in inbound_from_elements(elements, self_id, not_before=floor):
                found[thread["id"]] = thread
            if not fresh or oldest < floor_ms or oldest >= before:
                break
            before = oldest - 1
    return list(found.values())
