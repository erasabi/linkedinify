"""Build rotating LinkedIn Boolean queries from prioritized search lists."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from linkedinify.config import AppConfig

log = logging.getLogger(__name__)

SectionName = Literal["recruiters", "others"]

_SECTION_LINE = re.compile(r"^(recruiters|others)\s*:\s*(.*)$", re.I)
_NUMBERED_LINE = re.compile(r"^(\d+)\s*[.)]?\s*(.*)$")
_BULLET_LINE = re.compile(r"^[-*]\s+(.*)$")


@dataclass(frozen=True)
class PriorityPhrase:
    priority: int
    phrase: str


@dataclass
class PrioritySection:
    roles: list[str] = field(default_factory=list)
    characteristics: list[PriorityPhrase] = field(default_factory=list)


@dataclass(frozen=True)
class BuiltQuery:
    boolean: str
    section: SectionName
    phrase: str
    stack_label: str
    sort_key: tuple[int, int, int]
    location: str | None = None


def _split_csv(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _parse_simple_list(text: str) -> dict[str, PrioritySection]:
    sections: dict[str, PrioritySection] = {
        "recruiters": PrioritySection(),
        "others": PrioritySection(),
    }
    current: SectionName | None = None
    last_item: PriorityPhrase | None = None

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        section_match = _SECTION_LINE.match(stripped)
        if section_match:
            name = section_match.group(1).lower()
            current = "recruiters" if name == "recruiters" else "others"
            sections[current].roles = _split_csv(section_match.group(2))
            last_item = None
            continue
        if current is None:
            continue
        numbered = _NUMBERED_LINE.match(stripped)
        if numbered:
            priority = int(numbered.group(1))
            phrase = numbered.group(2).strip()
            last_item = PriorityPhrase(priority=priority, phrase=phrase)
            sections[current].characteristics.append(last_item)
            continue
        if last_item is None:
            continue
        bullet = _BULLET_LINE.match(stripped)
        extra = bullet.group(1).strip() if bullet else stripped
        combined = f"{last_item.phrase}\n- {extra}" if extra else last_item.phrase
        updated = PriorityPhrase(priority=last_item.priority, phrase=combined)
        sections[current].characteristics[-1] = updated
        last_item = updated

    for key in sections:
        sections[key].characteristics.sort(key=lambda p: (p.priority, p.phrase.lower()))
    return sections


def load_priorities(path: Path) -> dict[str, PrioritySection]:
    return _parse_simple_list(path.read_text())


def dump_priorities(sections: dict[str, PrioritySection]) -> str:
    """Write the simple priorities format. Trait order in each section is the search order."""
    lines = [
        "# Edited in the linkedinify dashboard.",
        "# Lower number = higher priority (searched first).",
        "",
    ]
    for name in ("recruiters", "others"):
        block = sections.get(name) or PrioritySection()
        roles = [role.strip() for role in block.roles if role.strip()]
        traits = [item for item in block.characteristics if item.phrase.strip()]
        if name == "others" and not roles and not traits:
            continue
        lines.append(f"{name}: {', '.join(roles)}")
        lines.append("")
        for index, item in enumerate(traits, start=1):
            parts = [part.strip() for part in item.phrase.splitlines() if part.strip()]
            if not parts:
                continue
            lines.append(f"{index} {parts[0]}")
            for extra in parts[1:]:
                if extra.startswith("-"):
                    lines.append(extra)
                else:
                    lines.append(f"- {extra.lstrip('-').strip()}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def section_roles(priorities: dict[str, PrioritySection], section: SectionName) -> list[str]:
    block = priorities.get(section)
    return list(block.roles) if block else []


def _quote_term(term: str) -> str:
    term = term.strip()
    if not term:
        return term
    if " " in term or "/" in term:
        return f'"{term}"'
    return term


def _or_group(terms: list[str]) -> str:
    cleaned = [_quote_term(t) for t in terms if str(t).strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    return "(" + " OR ".join(cleaned) + ")"


def _and_join(*parts: str) -> str:
    return " AND ".join(p for p in parts if p)


def _generic_role(role: str) -> bool:
    return role.strip().lower() in {"recruiter", "staffing"}


def _take(roles: list[str], n: int) -> list[str]:
    return [r for r in roles if r.strip()][:n]


def _role_only(roles: list[str], *, location: str | None, label: str) -> list[tuple[str, str | None, str]]:
    """One LinkedIn keyword (the title) plus an optional location facet."""
    return [(_quote_term(role), location, label) for role in roles]


def _role_plus(roles: list[str], extra: str, *, location: str | None, label: str) -> list[tuple[str, str | None, str]]:
    extra_q = _quote_term(extra) if " " in extra.strip() else extra.strip()
    return [(f"{_quote_term(role)} {extra_q}".strip(), location, label) for role in roles]


def _split_bullets(phrase: str) -> list[str]:
    lines = [ln.strip() for ln in phrase.splitlines() if ln.strip()]
    if not lines:
        return []
    bullets = [_BULLET_LINE.match(ln) for ln in lines]
    if not any(bullets):
        return [phrase.strip()]
    intro = lines[0]
    if _BULLET_LINE.match(intro):
        intro = ""
    chunks: list[str] = []
    for line in lines[1:] if intro else lines:
        match = _BULLET_LINE.match(line)
        body = match.group(1).strip() if match else line
        chunks.append(f"{intro} {body}".strip() if intro else body)
    return chunks or [phrase.strip()]


def _metro_slug(metro: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", metro.lower()).strip("-")
    return slug or "home"


def _title_place(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw).strip(" .;:()")
    cleaned = re.sub(r"^(jobs?\s+in\s+)", "", cleaned, flags=re.I)
    return cleaned


_PLACE_SKIP = {
    "remote",
    "jobs",
    "job",
    "roles",
    "role",
    "the",
    "mentioned",
    "only",
    "those",
    "who",
    "hire",
    "hiring",
    "for",
}


def places_in_chunk(chunk: str, metro: str = "") -> list[str]:
    """City names from a trait line (after in/from), plus home metro if named."""
    found: list[str] = []
    lowered = chunk.lower()
    if metro and metro.lower() in lowered:
        found.append(metro)
    match = re.search(
        r"\b(?:jobs?\s+in|employed\s+in|located(?:\s+or\s+hiring\s+for\s+jobs)?\s+in|(?:recruiters|candidates|people)\s+from)\s+(.+)$",
        chunk,
        flags=re.I,
    )
    if match:
        rest = re.split(r"\bor\s+remote\b", match.group(1), flags=re.I)[0]
        rest = re.sub(r"\(.*$", "", rest).strip()
        parts = re.split(r"\s*,\s*|\s+or\s+", rest, flags=re.I)
        for part in parts:
            place = _title_place(re.sub(r"^or\s+", "", part.strip(), flags=re.I))
            if not place or len(place) > 40:
                continue
            tokens = place.lower().split()
            if all(t in _PLACE_SKIP for t in tokens):
                continue
            if place.lower() in _PLACE_SKIP:
                continue
            found.append(place)
    deduped: list[str] = []
    seen: set[str] = set()
    for place in found:
        key = place.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(place)
    return deduped


def _compile_recruiter_chunk(
    roles: list[str], chunk: str, metro: str
) -> list[tuple[str, str | None, str]]:
    """Short LinkedIn keywords: one title, optional extra word, optional location facet."""
    text = chunk.lower()
    mentioned = [r for r in roles if not _generic_role(r)] or roles
    home = metro.strip()
    home_hit = bool(home and home.lower() in text)
    if home_hit and "remote" in text:
        slug = _metro_slug(home)
        return _role_only(roles, location=home, label=slug) + _role_plus(
            _take(roles, 5), "Remote", location=None, label="remote"
        )
    extra_cities = [p for p in places_in_chunk(chunk, home) if not home or p.lower() != home.lower()]
    if extra_cities and re.search(r"\b(?:recruiters|candidates|people)\s+from\b", text):
        out: list[tuple[str, str | None, str]] = []
        for city in extra_cities:
            out.extend(_role_only(_take(mentioned, 4), location=city, label="city"))
        return out
    if "boost" in text or "reach to other" in text:
        return [
            ('"head of talent"', home or None, "network-amplifiers"),
            ('"director of recruiting"', None, "network-amplifiers"),
            ('"VP of talent"', None, "network-amplifiers"),
        ]
    if "government" in text:
        return _role_plus(_take(mentioned, 2), "government", location=None, label="government") + [
            ("recruiter federal", None, "government")
        ]
    if "stable" in text or "reputation" in text or "taking care" in text:
        return _role_plus(_take(mentioned, 2), "enterprise", location=None, label="stable-employers")
    if "real jobs" in text or "regularly post" in text:
        return _role_plus(_take(roles, 2), "hiring", location=home or None, label="active-hiring")
    if "leadership" in text or "sales engineer" in text or "tech manager" in text:
        tech_roles = [
            r
            for r in roles
            if any(token in r.lower() for token in ("technical", "engineering", "it recruiter"))
        ] or _take(mentioned, 3)
        return _role_only(tech_roles, location=home or None, label="tech-hiring")
    if "hire for" in text or "hiring for" in text:
        return _role_only(_take(mentioned, 5) or roles, location=home or None, label="role-hiring")
    if "senior" in text or "mid level" in text or "mid-level" in text or "midlevel" in text:
        return _role_plus(_take(mentioned, 4) or roles, "senior", location=home or None, label="seniority")
    if home_hit:
        return _role_only(roles, location=home, label=_metro_slug(home))
    return []


def _compile_others_chunk(
    roles: list[str], chunk: str, metro: str
) -> list[tuple[str, str | None, str]]:
    text = chunk.lower()
    home = metro.strip()
    if "jewish" in text:
        return _role_only(_take(roles, 2), location=home or None, label="community")
    if "cursor" in text or "claude" in text:
        return [
            (f"{_quote_term(roles[0])} Cursor", None, "cursor-claude"),
            (f"{_quote_term(roles[0])} Claude", None, "cursor-claude"),
        ]
    if "ai" in text and "cyber" in text:
        return _role_plus(_take(roles, 1), "AI security", location=None, label="ai-cyber")
    if "cybersecurity" in text:
        return _role_plus(_take(roles, 3), "cybersecurity", location=None, label="cyber-influence")
    if "startup" in text or "small companies" in text:
        return _role_plus(_take(roles, 3), "enterprise", location=home or None, label="not-startup")
    if home and home.lower() in text:
        return _role_only(roles, location=home, label=f"{_metro_slug(home)}-employed")
    places = places_in_chunk(chunk, home)
    if places:
        return _role_only(roles, location=places[0], label="city-employed")
    return []


def compile_characteristic(
    section: SectionName,
    roles: list[str],
    entry: PriorityPhrase,
    metro: str = "",
) -> list[tuple[str, str | None, str]]:
    compiled: list[tuple[str, str | None, str]] = []
    for chunk in _split_bullets(entry.phrase):
        if section == "recruiters":
            compiled.extend(_compile_recruiter_chunk(roles, chunk, metro))
        else:
            compiled.extend(_compile_others_chunk(roles, chunk, metro))
    if compiled:
        return compiled
    log.warning("unmapped search trait (%s): %s", section, entry.phrase.splitlines()[0][:80])
    fallback = _quote_term(roles[0]) if roles else "recruiter"
    return [(fallback, metro or None if section == "recruiters" else None, "unmapped")]


def build_search_queries(cfg: AppConfig, *, priorities_path: Path | None = None) -> list[BuiltQuery]:
    disc = cfg.section("discovery")
    if priorities_path is None:
        from linkedinify.config import priorities_file

        path = priorities_file(cfg)
    else:
        path = priorities_path
    priorities = load_priorities(path)

    section_order_raw = disc.get("section_order") or ["recruiters", "others"]
    section_order: list[SectionName] = []
    for name in section_order_raw:
        if name in {"recruiters", "others"} and name not in section_order:
            section_order.append(name)  # type: ignore[arg-type]
    if not section_order:
        section_order = ["recruiters", "others"]

    from linkedinify.config import home_metro

    metro = home_metro(cfg)
    built: list[BuiltQuery] = []
    for section_index, section in enumerate(section_order):
        block = priorities.get(section)
        if not block or not block.roles or not block.characteristics:
            continue
        for entry in block.characteristics:
            for sub_index, (boolean, location, label) in enumerate(
                compile_characteristic(section, block.roles, entry, metro)
            ):
                built.append(
                    BuiltQuery(
                        boolean=boolean,
                        section=section,
                        phrase=label,
                        stack_label=label,
                        sort_key=(section_index, entry.priority, sub_index),
                        location=location,
                    )
                )

    built.sort(key=lambda q: q.sort_key)
    if not built:
        raise RuntimeError(f"No queries built from {path} — need roles after ':' and numbered characteristics")
    return built


def legacy_load_queries(path: Path) -> list[BuiltQuery]:
    """One full Boolean string per non-comment line (pre-priorities format)."""
    queries: list[BuiltQuery] = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _SECTION_LINE.match(stripped) or _NUMBERED_LINE.match(stripped):
            continue
        queries.append(
            BuiltQuery(
                boolean=stripped,
                section="recruiters",
                phrase="legacy",
                stack_label="legacy",
                sort_key=(0, len(queries), 0),
                location=None,
            )
        )
    return queries


def search_query_plan(cfg: AppConfig) -> list[BuiltQuery]:
    disc = cfg.section("discovery")
    from linkedinify.config import looks_like_live_priorities, priorities_file

    priorities_path = priorities_file(cfg)
    if priorities_path.is_file() and looks_like_live_priorities(priorities_path):
        try:
            plan = build_search_queries(cfg, priorities_path=priorities_path)
            if plan:
                return plan
        except RuntimeError:
            pass
    legacy_raw = str(disc.get("query_file") or "").strip()
    legacy_path = cfg.resolve_path(legacy_raw) if legacy_raw else Path()
    if legacy_raw and legacy_path.is_file():
        legacy = legacy_load_queries(legacy_path)
        if legacy:
            return legacy
    raise RuntimeError(
        f"No search queries: run `linkedinify priorities init` (live file {priorities_path}) "
        f"or add legacy lines in {legacy_path}"
    )
