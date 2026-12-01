"""Unauthenticated people search via DuckDuckGo (site:linkedin.com/in)."""

from __future__ import annotations

import html as html_lib
import logging
import re
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote_plus, unquote, urlparse
from urllib.request import Request, urlopen

from linkedinify.parsers import (
    PROFILE_URL_RE,
    _apply_identity,
    identity_from_lines,
    profile_url,
    username_from_url,
)

log = logging.getLogger(__name__)

DDG_HTML = "https://html.duckduckgo.com/html/"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)
SKIP_SLUGS = {
    "pub",
    "dir",
    "company",
    "school",
    "jobs",
    "posts",
    "pulse",
    "learning",
    "sales",
    "talent",
}

HREF_RE = re.compile(r'href="([^"]+)"', re.I)
TITLE_RE = re.compile(
    r'class="(?:result__a|result-link)"[^>]*>(.*?)</a>',
    re.I | re.S,
)
SNIPPET_RE = re.compile(
    r'class="(?:result__snippet|result-snippet)"[^>]*>(.*?)</(?:a|td|div)>',
    re.I | re.S,
)
TAG_RE = re.compile(r"<[^>]+>")


def public_query(keywords: str, location: str | None = None) -> str:
    parts = ["site:linkedin.com/in", keywords.strip()]
    if location and location.strip():
        loc = location.strip()
        if loc.lower() not in keywords.lower():
            parts.append(loc)
    return " ".join(p for p in parts if p)


def _strip_tags(raw: str) -> str:
    return TAG_RE.sub(" ", html_lib.unescape(raw)).replace("\xa0", " ")
    # collapse later


def _clean_text(raw: str) -> str:
    return re.sub(r"\s+", " ", _strip_tags(raw)).strip()


def _linkedin_username(href: str) -> str | None:
    url = html_lib.unescape(href)
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    if "uddg" in qs:
        url = unquote(qs["uddg"][0])
    user = username_from_url(url)
    if not user:
        match = PROFILE_URL_RE.search(unquote(url))
        user = unquote(match.group(1)).strip("/") if match else None
    if not user:
        return None
    slug = user.split("/")[0].split("?")[0].lower()
    if slug in SKIP_SLUGS or len(slug) < 3:
        return None
    return user.split("/")[0].split("?")[0]


def parse_ddg_html(html: str, *, source_detail: str = "") -> list[dict[str, Any]]:
    """Extract LinkedIn /in/ hits and snippet identity from DuckDuckGo HTML."""
    decoded = html_lib.unescape(unquote(html))
    leads: list[dict[str, Any]] = []
    seen: set[str] = set()
    chunks = re.split(r'class="result(?:\s|")', decoded)
    if len(chunks) < 2:
        chunks = [decoded]
    for chunk in chunks:
        users = []
        for href in HREF_RE.findall(chunk):
            user = _linkedin_username(href)
            if user and user not in users:
                users.append(user)
        if not users:
            continue
        title_match = TITLE_RE.search(chunk)
        snippet_match = SNIPPET_RE.search(chunk)
        title_text = _clean_text(title_match.group(1)) if title_match else ""
        snippet_text = _clean_text(snippet_match.group(1)) if snippet_match else ""
        blob = "\n".join(p for p in (title_text.replace(" | LinkedIn", ""), snippet_text) if p)
        for user in users:
            if user in seen:
                continue
            seen.add(user)
            lead: dict[str, Any] = {
                "username": user,
                "linkedin_url": profile_url(user),
                "source": "public_search",
                "source_detail": source_detail,
                "text": blob,
            }
            if blob:
                _apply_identity(lead, identity_from_lines(blob.splitlines()))
            leads.append(lead)
    if not leads:
        for match in PROFILE_URL_RE.finditer(decoded):
            user = unquote(match.group(1)).strip("/")
            slug = user.split("/")[0].split("?")[0]
            if not slug or slug.lower() in SKIP_SLUGS or slug in seen:
                continue
            seen.add(slug)
            leads.append(
                {
                    "username": slug,
                    "linkedin_url": profile_url(slug),
                    "source": "public_search",
                    "source_detail": source_detail,
                }
            )
    return leads


def _fetch_url(url: str, *, data: bytes | None = None) -> str:
    req = Request(
        url,
        data=data,
        method="POST" if data else "GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
            "Content-Type": "application/x-www-form-urlencoded" if data else "text/html",
        },
    )
    with urlopen(req, timeout=25) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _default_fetch(query: str) -> str:
    encoded = quote_plus(query)
    attempts = [
        (f"{DDG_HTML}?q={encoded}", None),
        (DDG_HTML, f"q={encoded}".encode()),
        (f"https://www.bing.com/search?q={encoded}", None),
    ]
    last_html = ""
    last_err: Exception | None = None
    for url, data in attempts:
        try:
            html = _fetch_url(url, data=data)
        except HTTPError as exc:
            last_err = exc
            log.warning("public search HTTP %s from %s", exc.code, url)
            continue
        except URLError as exc:
            last_err = exc
            log.warning("public search failed from %s: %s", url, exc.reason)
            continue
        last_html = html
        if PROFILE_URL_RE.search(html_lib.unescape(unquote(html))):
            return html
    if last_html:
        return last_html
    if last_err:
        raise RuntimeError(f"public search failed: {last_err}") from last_err
    return ""


def search_public_people(
    keywords: str,
    *,
    location: str | None = None,
    limit: int = 25,
    fetch: Callable[[str], str] | None = None,
) -> list[dict[str, Any]]:
    query = public_query(keywords, location)
    log.info("public search: %s", query)
    fetcher = fetch or _default_fetch
    html = fetcher(query)
    leads = parse_ddg_html(html, source_detail=query)
    return leads[:limit]
