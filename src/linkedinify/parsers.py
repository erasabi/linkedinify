"""Parse loosely structured linkedin-mcp-server tool responses."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote, urlparse

PROFILE_URL_RE = re.compile(
    r"https?://(?:www\.)?linkedin\.com/in/([A-Za-z0-9_%\-]+)/?",
    re.IGNORECASE,
)
PATH_RE = re.compile(r"/in/([A-Za-z0-9_%\-]+)/?", re.IGNORECASE)
DEGREE_RE = re.compile(r"\b(1st|2nd|3rd|first|second|third)\b", re.IGNORECASE)


def username_from_url(url: str) -> str | None:
    match = PROFILE_URL_RE.search(url or "")
    if match:
        return unquote(match.group(1)).strip("/")
    path = PATH_RE.search(url or "")
    if path:
        return unquote(path.group(1)).strip("/")
    return None


def profile_url(username: str) -> str:
    clean = username.strip().strip("/")
    if clean.startswith("http"):
        user = username_from_url(clean)
        clean = user or clean
    return f"https://www.linkedin.com/in/{clean}/"


def _walk_strings(obj: Any) -> list[str]:
    found: list[str] = []
    if isinstance(obj, str):
        found.append(obj)
    elif isinstance(obj, dict):
        for value in obj.values():
            found.extend(_walk_strings(value))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(_walk_strings(value))
    return found


def extract_usernames(payload: Any) -> list[str]:
    users: list[str] = []
    seen: set[str] = set()
    for text in _walk_strings(payload):
        for match in PROFILE_URL_RE.finditer(text):
            user = unquote(match.group(1)).strip("/")
            if user and user not in seen:
                seen.add(user)
                users.append(user)
        for match in PATH_RE.finditer(text):
            user = unquote(match.group(1)).strip("/")
            if user and user not in seen:
                seen.add(user)
                users.append(user)
    return users


def _degree_token(text: str) -> str | None:
    match = DEGREE_RE.search(text)
    if not match:
        return None
    token = match.group(1).lower()
    return {"1st": "F", "first": "F", "2nd": "S", "second": "S", "3rd": "O", "third": "O"}.get(
        token, token
    )


_CARD_SEP_RE = re.compile(r"\s*[·•|]\s*")


def _card_lines(text: str) -> list[str]:
    """Flatten a LinkedIn search/profile card (newlines and middots) into lines."""
    lines: list[str] = []
    for raw in (text or "").replace("\r", "\n").split("\n"):
        piece = raw.strip()
        if not piece:
            continue
        if _CARD_SEP_RE.search(piece):
            lines.extend(bit.strip() for bit in _CARD_SEP_RE.split(piece) if bit.strip())
        else:
            lines.append(piece)
    return lines


def parse_search_people(payload: Any, *, source: str = "search", source_detail: str = "") -> list[dict[str, Any]]:
    """Turn search_people raw text + references into lead dicts."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = {"text": payload}

    users = extract_usernames(payload)
    sections = {}
    if isinstance(payload, dict):
        sections = payload.get("sections") or {}
    blob = "\n\n".join(_walk_strings(sections) or _walk_strings(payload))
    blocks = re.split(r"\n{2,}", blob)

    by_user: dict[str, dict[str, Any]] = {}
    for user in users:
        by_user[user] = {
            "username": user,
            "linkedin_url": profile_url(user),
            "source": source,
            "source_detail": source_detail,
        }

    leftover_blocks = []
    for block in blocks:
        user = None
        found = extract_usernames(block)
        if found:
            user = found[0]
        lines = _card_lines(block)
        if not lines:
            continue
        if user and user in by_user:
            lead = by_user[user]
            _apply_identity(lead, identity_from_lines(lines))
            deg = _degree_token(" ".join(lines))
            if deg:
                lead["degree"] = deg
        else:
            leftover_blocks.append(lines)

    # Text immediately before each profile URL is that person's search card.
    matches = list(PROFILE_URL_RE.finditer(blob))
    origin = 0
    for match in matches:
        user = unquote(match.group(1)).strip("/")
        chunk = blob[origin : match.end()]
        origin = match.end()
        if user in by_user:
            _apply_identity(by_user[user], identity_from_lines(_card_lines(chunk)))
            deg = _degree_token(chunk)
            if deg:
                by_user[user]["degree"] = deg

    unpaired = [u for u, lead in by_user.items() if not lead.get("name")]
    for lines, user in zip(leftover_blocks, unpaired):
        _apply_identity(by_user[user], identity_from_lines(lines))

    return list(by_user.values())


_UI_LINES = {
    "connect",
    "follow",
    "message",
    "pending",
    "more",
    "ignore",
    "accept",
    "invite",
    "search",
    "activity",
    "about",
    "experience",
    "education",
    "skills",
    "interests",
    "featured",
    "highlights",
    "posts",
    "analytics",
    "resources",
    "services",
    "newsletter",
    "events",
    "courses",
    "languages",
    "honors",
    "projects",
    "recommendations",
    "publications",
    "contact info",
    "offer creation",
    "open to work",
}
_RELATIVE_TIME_RE = re.compile(r"^\d+\s*(mo|mos|yr|yrs|w|d|h)\b", re.IGNORECASE)
_ROLE_WORDS = (
    "recruiter",
    "talent",
    "engineer",
    "hiring",
    "acquisition",
    "sourcer",
    "staffing",
    "recruiting",
)
_PRONOUN_RE = re.compile(
    r"^(she|he|they|him|her|them)([/\s](she|he|they|him|her|them))+$",
    re.IGNORECASE,
)
_DEGREE_LINE_RE = re.compile(r"^[·\s]*(1st|2nd|3rd|first|second|third)\b", re.IGNORECASE)


def _name_token(token: str) -> bool:
    raw = token.strip()
    if not raw or len(raw) > 40:
        return False
    if raw.endswith(".") and len(raw) == 2 and raw[0].isalpha() and raw[0].isupper():
        return True
    if not raw[0].isupper():
        return False
    return all(ch.isalpha() or ch in "'’-." for ch in raw)


def looks_like_person_name(value: str | None) -> bool:
    """True for a person name, false for buttons, headlines, and locations."""
    line = " ".join((value or "").replace("·", " ").split())
    if not line or len(line) > 60 or "|" in line:
        return False
    lowered = line.lower()
    if lowered in _UI_LINES or "mutual connection" in lowered or _RELATIVE_TIME_RE.match(line):
        return False
    if any(word in lowered for word in _ROLE_WORDS):
        return False
    if any(word in lowered for word in ("university", "college", "school", "followers", " llc", " inc")):
        return False
    if _looks_location(line) or _PRONOUN_RE.match(lowered) or _DEGREE_LINE_RE.match(line):
        return False
    parts = line.split()
    if not 2 <= len(parts) <= 4:
        return False
    return all(_name_token(part) for part in parts)


def useful_title(value: str | None) -> bool:
    line = (value or "").strip()
    if not line or len(line) > 180:
        return False
    core = line.strip("·•*|-\u2022 ").strip()
    if not core or _DEGREE_LINE_RE.match(core):
        return False
    lowered = core.lower()
    if "followers" in lowered or lowered in _UI_LINES or _RELATIVE_TIME_RE.match(core):
        return False
    if "mutual connection" in lowered:
        return False
    if _PRONOUN_RE.match(lowered.replace(" ", "")) or _DEGREE_LINE_RE.match(line):
        return False
    if _looks_location(line) and " at " not in lowered:
        return False
    return True


def name_from_username(username: str | None) -> str | None:
    """Hyphenated public ids only, e.g. kevin-anan-b5a47358 -> Kevin Anan."""
    if not username or "demo" in username:
        return None
    parts = [part for part in username.split("-") if part]
    if parts and (parts[-1].isdigit() or (len(parts[-1]) >= 6 and any(ch.isdigit() for ch in parts[-1]))):
        parts = parts[:-1]
    words = [part for part in parts if part.isalpha() and len(part) > 1]
    if len(words) < 2:
        return None
    return " ".join(word.capitalize() for word in words[:3])


def _title_from_line(line: str) -> tuple[str | None, str | None]:
    if " at " in line.lower():
        before, after = re.split(r"\s+at\s+", line, maxsplit=1, flags=re.IGNORECASE)
        return before.strip()[:200] or None, after.split("·")[0].strip()[:200] or None
    return line.strip()[:200] or None, None


def identity_from_lines(lines: list[str]) -> dict[str, str | None]:
    """Pick a person name and headline out of scraped LinkedIn lines."""
    cleaned = _card_lines("\n".join(ln.strip() for ln in lines if ln and ln.strip()))
    name = None
    name_idx = None
    for index, line in enumerate(cleaned):
        if looks_like_person_name(line):
            name = " ".join(line.split())
            name_idx = index
            break
    title = None
    company = None
    location = None
    start = (name_idx + 1) if name_idx is not None else 0
    window = cleaned[start : start + 12] or cleaned[:12]

    def _take_title(line: str) -> bool:
        nonlocal title, company
        if not useful_title(line) or looks_like_person_name(line):
            return False
        got_title, got_company = _title_from_line(line)
        if not got_title:
            return False
        title = got_title
        if got_company:
            company = got_company
        return True

    role_lines = [
        line
        for line in window
        if any(word in line.lower() for word in _ROLE_WORDS) and useful_title(line)
    ]
    for line in role_lines:
        if _take_title(line):
            break
    for line in window:
        if looks_like_person_name(line):
            continue
        if _looks_location(line) and location is None:
            location = line[:200]
            continue
        if title is None:
            _take_title(line)
    return {"name": name, "title": title, "company": company, "location": location}


def _apply_identity(lead: dict[str, Any], identity: dict[str, str | None]) -> None:
    if identity.get("name"):
        lead["name"] = identity["name"]
    elif not looks_like_person_name(str(lead.get("name") or "")):
        fallback = name_from_username(str(lead.get("username") or ""))
        if fallback:
            lead["name"] = fallback
    if identity.get("title"):
        lead["title"] = identity["title"]
    elif not useful_title(str(lead.get("title") or "")):
        lead["title"] = None
    if identity.get("company"):
        lead["company"] = identity["company"]
    if identity.get("location"):
        lead["location"] = identity["location"]


def _looks_location(line: str) -> bool:
    text = (line or "").strip()
    if not text or text[0] in "{[" or text.lower().startswith("http"):
        return False
    if "linkedin.com" in text.lower() or '"url"' in text.lower():
        return False
    if len(text) > 80:
        return False
    lowered = text.lower()
    if re.search(r",\s*([A-Z]{2}|[A-Z][a-z]+)(\s|,|$)", text):
        return True
    return any(
        token in lowered
        for token in (
            "united states",
            "greater",
            "metro",
            "remote",
            " area",
        )
    )


def metro_from_location(raw: str) -> str:
    """First city token from a LinkedIn location line. Never a URL or JSON blob."""
    text = (raw or "").strip()
    if not text or text[0] in "{[" or "linkedin.com/" in text.lower() or '"url"' in text.lower():
        return ""
    if len(text) > 200:
        return ""
    greater = re.search(r"Greater\s+(.+?)\s+Area", text, flags=re.I)
    if greater:
        return greater.group(1).strip()
    city = text.split(",")[0].strip()
    city = re.sub(r"\s+(Metropolitan\s+)?Area$", "", city, flags=re.I)
    if len(city) < 2 or len(city) > 40:
        return ""
    if city.lower() in {"united states", "remote", "worldwide"}:
        return ""
    return city


def job_family_from_headline(raw: str) -> str:
    text = (raw or "").strip()
    if not text or text[0] in "{[" or "linkedin.com/" in text.lower() or '"url"' in text.lower():
        return ""
    for sep in (" at ", " | ", " · ", " • ", " - "):
        if sep in text:
            text = text.split(sep, 1)[0].strip()
            break
    text = re.sub(r"^(senior|staff|principal|lead|jr\.?|junior)\s+", "", text, flags=re.I)
    if len(text) < 3 or len(text) > 80:
        return ""
    return text


def _scalar_text(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        if not text or text[0] in "{[":
            return ""
        return text
    if isinstance(value, dict):
        for key in ("text", "name", "headline", "location", "title", "formatted"):
            inner = value.get(key)
            if isinstance(inner, str) and inner.strip() and inner.strip()[0] not in "{[":
                return inner.strip()
    return ""


def parse_person_profile(payload: Any, *, username: str | None = None) -> dict[str, Any]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = {"text": payload}

    url = ""
    sections: dict[str, Any] = {}
    structured_name = ""
    structured_headline = ""
    structured_location = ""
    if isinstance(payload, dict):
        url = str(payload.get("url") or payload.get("linkedin_url") or "")
        nested = payload.get("profile") if isinstance(payload.get("profile"), dict) else payload
        sections = nested.get("sections") or payload.get("sections") or {}
        if not isinstance(sections, dict):
            sections = {}
        structured_name = _scalar_text(nested.get("name") or nested.get("fullName") or nested.get("full_name"))
        structured_headline = _scalar_text(
            nested.get("headline") or nested.get("occupation") or nested.get("title")
        )
        structured_location = _scalar_text(
            nested.get("location")
            or nested.get("geo")
            or nested.get("geoLocationName")
            or nested.get("locality")
        )

    user = username or username_from_url(url)
    main = ""
    if isinstance(sections, dict):
        for key in ("main_profile", "main", "profile", "about"):
            block = sections.get(key)
            text = block.strip() if isinstance(block, str) else _scalar_text(block)
            if text and not text.startswith("{"):
                main = text
                break
    if not main:
        main = "\n".join(
            s
            for s in _walk_strings(payload)
            if isinstance(s, str)
            and s.strip()
            and not s.strip().startswith("{")
            and "linkedin.com/in/" not in s[:96]
        )

    lines = _card_lines(main)
    identity = identity_from_lines(lines)
    name = structured_name or identity["name"] or name_from_username(user)
    title = structured_headline or identity["title"]
    company = identity["company"]
    location = structured_location or identity["location"]

    skills = ""
    experience = ""
    if isinstance(sections, dict):
        skills = str(sections.get("skills") or "")
        experience = str(sections.get("experience") or "")
    if (not title or not company) and experience:
        from_exp = identity_from_lines(_card_lines(experience))
        title = title or from_exp.get("title")
        company = company or from_exp.get("company")
        location = location or from_exp.get("location")

    return {
        "username": user,
        "linkedin_url": profile_url(user) if user else url,
        "name": name,
        "title": title,
        "company": company,
        "location": location,
        "skills": skills,
        "experience": experience,
        "text": main,
    }


def parse_sidebar_profiles(payload: Any) -> list[str]:
    users = extract_usernames(payload)
    if users:
        return users
    if isinstance(payload, dict):
        sidebar = payload.get("sidebar_profiles") or {}
        collected: list[str] = []
        if isinstance(sidebar, dict):
            for value in sidebar.values():
                collected.extend(extract_usernames(value))
        return collected
    return []


def connect_status(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            status = "login_in_progress" if looks_like_login_pending(payload) else "unknown"
            return {"status": status, "message": payload, "raw": payload}
    if not isinstance(payload, dict):
        return {"status": "unknown", "raw": payload}
    status = payload.get("status") or "unknown"
    message = payload.get("message")
    if looks_like_login_pending(payload):
        status = "login_in_progress"
    return {
        "status": status,
        "message": message,
        "note_sent": payload.get("note_sent"),
        "retry_safe": payload.get("retry_safe"),
        "raw": payload,
    }


LIMIT_MARKERS = (
    "weekly invitation limit",
    "you've reached the weekly",
    "you’ve reached the weekly",
    "temporarily restricted",
    "can't send invitations",
    "cannot send invitations",
    "we want to protect",
    "limit reached",
    "invitation limit",
)


LOGIN_PENDING_MARKERS = (
    "login is still in progress",
    "login window is open",
    "complete the sign-in",
    "linkedin login in progress",
    "linkedin login already in progress",
)


def looks_like_login_pending(payload: Any) -> bool:
    text = json.dumps(payload, default=str).lower() if not isinstance(payload, str) else payload.lower()
    return any(marker in text for marker in LOGIN_PENDING_MARKERS)


def lead_status_from_connect(result: dict[str, Any]) -> str:
    """Map connect_with_person onto our lead statuses.

    MCP ``connected`` means the invite was submitted, not that the person
    accepted. ``already_connected`` means they were already 1st-degree.
    ``accepted`` means this call accepted an incoming invitation.
    """
    status = str(result.get("status") or "unknown")
    return {
        "pending": "pending",
        "connected": "pending",
        "already_connected": "already_connected",
        "accepted": "accepted",
        "dry_run": "queued",
        "login_in_progress": "queued",
        "custom_note_limit_reached": "queued",
        "note_not_supported": "queued",
        "outcome_unknown": "failed",
        "send_failed": "failed",
        "unavailable": "failed",
        "connect_unavailable": "skipped",
        "follow_only": "skipped",
    }.get(status, "failed")


_PENDING_RE = re.compile(r"\bpending\b", re.IGNORECASE)
_FIRST_RE = re.compile(r"\b1st\b|\bfirst[-\s]?degree\b", re.IGNORECASE)


def relationship_from_profile_text(text: str) -> str:
    """Classify a profile scrape as still pending or accepted.

    Prefer Pending when both signals appear: LinkedIn keeps a withdraw
    control on outstanding invites. Unknown leaves the stored status alone.
    """
    blob = text or ""
    pending = bool(_PENDING_RE.search(blob))
    first = bool(_FIRST_RE.search(blob))
    if pending and not first:
        return "pending"
    if first and not pending:
        return "accepted"
    if pending:
        return "pending"
    return "unknown"


def looks_like_limit(payload: Any) -> bool:
    text = json.dumps(payload, default=str).lower() if not isinstance(payload, str) else payload.lower()
    return any(marker in text for marker in LIMIT_MARKERS)


SESSION_BLOCK_MARKERS = LOGIN_PENDING_MARKERS + LIMIT_MARKERS + (
    "too many requests",
    "rate limit",
    "ratelimit",
    "http 429",
    "status 429",
    "authwall",
    "checkpoint",
    "please sign in",
    "please log in",
    "session expired",
    "logged out",
    "join linkedin",
    "login_in_progress",
)


def looks_like_session_block(payload: Any) -> bool:
    """True when the LinkedIn session cannot search (logout, checkpoint, rate limit)."""
    if looks_like_login_pending(payload) or looks_like_limit(payload):
        return True
    text = json.dumps(payload, default=str).lower() if not isinstance(payload, str) else payload.lower()
    if " 429" in f" {text}" or text.strip().startswith("429"):
        return True
    return any(marker in text for marker in SESSION_BLOCK_MARKERS)
