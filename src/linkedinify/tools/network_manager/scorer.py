"""A/B/C scoring for recruiter leads. The home-metro match is stored as scores['atlanta']."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Mapping

DEFAULT_WEIGHTS: dict[str, Any] = {
    "atlanta_weight": 32,
    "remote_weight": 22,
    "coastal_weight": 12,
    "southeast_weight": 8,
    "frontend_per_hit": 4,
    "frontend_cap": 8,
    "fullstack_per_hit": 4,
    "fullstack_cap": 8,
    "tech_leadership_per_hit": 10,
    "tech_leadership_cap": 24,
    "government_bonus": 12,
    "enterprise_bonus": 10,
    "cyber_per_hit": 12,
    "cyber_cap": 24,
    "ai_tools_bonus": 10,
    "community_bonus": 8,
    "startup_penalty": 12,
    "broad_senior_recruiter": 8,
    "generic_recruiter": 6,
    "agency_bonus": 6,
    "trait_bonus": 6,
    "frontend_tier_threshold": 12,
    "fullstack_tier_threshold": 10,
    "tech_leadership_tier_threshold": 8,
    "name_origin_factor": 0.25,
}

DEFAULT_TARGETS: dict[str, Any] = {
    "recruiter_title_tokens": [
        "recruiter",
        "talent acquisition",
        "talent partner",
        "sourcer",
        "recruiting manager",
        "recruitment manager",
        "recruitment",
        "recruiting",
        "executive recruiter",
        "lead recruiter",
        "senior recruiter",
        "technical recruiter",
        "corporate recruiter",
        "staffing",
        "talent scout",
        "head of talent",
        "director of talent",
        "vp of talent",
        "ta partner",
        "talent specialist",
        "talent sourcer",
        "recruiting coordinator",
        "technical recruiting",
    ],
    "frontend_keywords": [
        "react",
        "typescript",
        "pwa",
        "frontend",
        "front-end",
        "front end",
        "ui engineer",
    ],
    "fullstack_cloud_keywords": [
        "aws",
        "gcp",
        "google cloud",
        "fullstack",
        "full-stack",
        "full stack",
        "cloud",
        "microservices",
        "platform",
    ],
    "senior_keywords": ["senior", "staff", "principal", "software engineer", "swe"],
    "tech_leadership_keywords": [
        "software engineer",
        "engineering manager",
        "tech manager",
        "director",
        "sales engineer",
        "technical leadership",
        "hiring manager",
    ],
    "atlanta_keywords": ["atlanta", "georgia", "metro atlanta", "atl,", "ga,", "ga "],
    "remote_keywords": ["remote", "work from home", "wfh", "distributed"],
    "coastal_keywords": [
        "new york",
        "nyc",
        "miami",
        "los angeles",
        "la,",
    ],
    "government_keywords": ["government", "federal", "public sector", "clearance", "cleared"],
    "enterprise_keywords": [
        "fortune 500",
        "fortune 100",
        "enterprise",
        "best places to work",
        "public company",
    ],
    "startup_keywords": ["startup", "start-up", "series a", "seed round", "seed-stage"],
    "cybersecurity_keywords": [
        "cybersecurity",
        "ciso",
        "information security",
        "security engineer",
        "ai security",
        "ai cybersecurity",
    ],
    "ai_tool_keywords": ["cursor", "claude", "anthropic", "claude code"],
    "community_keywords": ["jewish", "hillel", "jewish federation"],
    "southeast_keywords": [
        "tennessee",
        "north carolina",
        "south carolina",
        "alabama",
        "florida",
        "nashville",
        "charlotte",
        "raleigh",
    ],
    "agency_tokens": [
        "staffing",
        "motion recruitment",
        "tek systems",
        "teksystems",
        "optomi",
        "insight global",
        "robert half",
        "kforce",
        "aerotek",
        "brooksource",
        "apex systems",
        "randstad",
        "cybercoders",
        "jobot",
        "eliassen",
        "vaco",
        "mondo",
        "beacon hill",
        "addison group",
        "experis",
        "akkodis",
        "hays",
        "riviera",
        "true search",
        "hunt club",
    ],
}

CONNECTED_DEGREES = {"f", "1", "1st", "first", "1st degree", "already_connected"}
PENDING_DEGREES = {"pending", "invitation pending"}
SKIP_STATUSES = {"connected", "pending", "accepted", "already_connected", "sent", "failed", "skipped"}


@dataclass
class ScoreResult:
    skip: bool
    skip_reason: str | None = None
    tier: str | None = None
    company_type: str = "unknown"
    scores: dict[str, float] = field(default_factory=dict)
    rationale: str = ""
    matched: dict[str, list[str]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "skip": self.skip,
            "skip_reason": self.skip_reason,
            "tier": self.tier,
            "company_type": self.company_type,
            "scores": self.scores,
            "rationale": self.rationale,
            "matched": self.matched,
        }


def _blob(profile: Mapping[str, Any]) -> str:
    parts = [
        profile.get("name"),
        profile.get("title"),
        profile.get("headline"),
        profile.get("company"),
        profile.get("location"),
        profile.get("about"),
        profile.get("skills"),
        profile.get("posts"),
        profile.get("experience"),
        profile.get("headline_extra"),
        profile.get("extra"),
        profile.get("text"),
        profile.get("source_detail"),
    ]
    return " ".join(str(p) for p in parts if p).lower()


_NOT_RECRUITER_TITLE = (
    "software engineer",
    "full stack engineer",
    "frontend engineer",
    "backend engineer",
    "data scientist",
    "account executive",
    "registered nurse",
    "graphic designer",
    "attorney",
    "professor",
)


def _title_says_not_recruiter(title: str) -> bool:
    lowered = (title or "").lower()
    if not lowered.strip():
        return False
    if any(word in lowered for word in ("recruit", "talent", "sourcer", "staffing", "headhunter")):
        return False
    return any(needle in lowered for needle in _NOT_RECRUITER_TITLE)


def _hits(text: str, tokens: list[str]) -> list[str]:
    found: list[str] = []
    for token in tokens:
        token_l = token.lower()
        if token_l.endswith(" ") or token_l.endswith(","):
            if token_l in text:
                found.append(token.strip())
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(token_l)}(?![a-z0-9])", text):
            found.append(token)
    return found


def _is_recruiter(title: str, blob: str, tokens: list[str]) -> bool:
    hay = f"{title} {blob}".lower()
    return bool(_hits(hay, tokens))


def _normalize_degree(value: str | None) -> str:
    return (value or "").strip().lower()


# Whole-token only. Israeli/Hebrew tokens cancel the penalty. Short English
# words and East/Southeast Asian names are intentionally absent.
_ISRAELI_TOKENS = frozenset({
    "avi", "aviva", "avraham", "avram", "chaim", "cohen", "cohn", "dov",
    "eitan", "eytan", "goldberg", "goldstein", "greenberg", "horowitz",
    "itzik", "levi", "levin", "levine", "levy", "lior", "michal", "moshe",
    "noam", "oren", "rivka", "shai", "shapiro", "shlomo", "tamar", "yael",
    "yarden", "yitzhak", "yossi", "yuval",
})
_PENALTY_TOKENS = frozenset({
    "abdul", "abdullah", "abdulrahman", "abhi", "abhishek", "adel", "adithya", "adnan",
    "agarwal", "ajithkumar", "altamash", "amarnath",
    "aggarwal", "ahmad", "ahmadi", "ahmed", "ahmet", "akbari", "aksoy", "alizadeh",
    "amiri", "anil", "ananya", "anwar", "ardalan", "arjun", "arpita", "arslan", "asadi", "aslan",
    "aydin", "ayse", "aziz", "babak", "bagheri", "bajpai", "bakshi", "banerjee",
    "bavabhai", "bhayana", "bhatt",
    "bhatia", "bhosale", "bilal", "burak", "celik", "chakraborty", "chatterjee",
    "choudhary", "choudhury", "chopra", "dadhich", "dandyala", "deepak", "demir",
    "desai", "deshmukh", "dev", "dodiya", "dongre", "donadri",
    "deshpande", "diksha", "dogan", "dubey", "dwivedi", "ebrahimi", "elif",
    "emre", "erdogan", "esfahani", "farhadi", "farhan", "farooq", "farooqi", "fatma",
    "gaikwad", "ganguly", "gholami", "ghosh", "gulati", "gunjan", "gupta", "hakan", "hamdan",
    "hassan", "hassoun", "hatice", "heidari", "heydari", "hossein", "hussain",
    "hussein", "ibrahim", "iqbal", "ishaan", "ismail", "iyengar", "iyer", "jadhav", "jafari",
    "jain", "johal", "joshi", "jyoti", "kapoor", "karbasyoun", "karimi", "karthik",
    "karthikeyan", "katagi", "kaya",
    "kazemi", "kemal", "khaled", "khalid", "khan", "khanna", "khatib", "khoury",
    "krishnan", "kulkarni", "kumar", "kunduru", "lakshmi", "langalia", "madhavi",
    "mahmod", "mahmoud", "mahmud", "malhotra", "malik", "maninder", "manisha", "mansi",
    "mansour", "mansur", "mehmet", "mehta", "menon", "merve", "mishra", "mittapelli", "mohd",
    "mohamed", "mohammad", "mohammadi", "mohammed", "moradi", "mostafa",
    "mousavi", "muhammad", "mukherjee", "murat", "mustafa", "nadeem", "nair",
    "najjar", "narayan", "narayanan", "nasser", "naveen", "nazari", "neelam", "neha",
    "ozturk", "pal", "pandey", "pandya", "parsa", "patel", "patil", "pathak", "pillai",
    "pooja", "prasad", "prashanth", "priya", "priyanka", "prudhvi", "pulivarthi",
    "puravankara", "qureshi", "rahimi", "rahman", "rajesh", "rakshitha", "ramesh",
    "rana", "rao", "rawal",
    "reddy", "reza", "rohit", "sachin", "sadeghi", "sahin", "saleh", "salehi", "saravana", "saxena",
    "shaik", "shah", "shaikh", "sharifi", "sharma", "sheikh", "shirazi", "shoukat",
    "shreya", "shukla", "siva", "sonawane", "sowjanya", "subramanya", "sunanda", "surthi",
    "siddiqui", "sinha", "singh", "srinivas", "srivastava", "subramanian",
    "suresh", "tehrani", "thakur", "tiwari", "tripathi", "trivedi", "venkat",
    "venkatesh", "verma", "vijay", "vikram", "yadav", "yilmaz", "yildiz",
    "youssef", "zeynep",
})


def name_tokens(name: str | None) -> set[str]:
    return {token.lower() for token in re.findall(r"[A-Za-z]{3,}", name or "")}


def name_origin_factor(name: str | None, *, factor: float = 0.25) -> float:
    """Return ``factor`` for Indian or Middle Eastern recruiter names.

    Israeli/Hebrew tokens cancel the penalty. Matching is whole tokens only.
    """
    tokens = name_tokens(name)
    if not tokens or tokens & _ISRAELI_TOKENS:
        return 1.0
    if tokens & _PENALTY_TOKENS:
        return float(factor)
    return 1.0


def apply_stored_name_factors(conn: sqlite3.Connection, *, factor: float = 0.25) -> dict[str, int]:
    """Scale stored recruiter composites once. Hiring-leader rows are left alone."""
    penalized = 0
    marked_full = 0
    hiring_leaders = 0
    already = 0
    rows = conn.execute("SELECT id, name, rationale, scores_json FROM leads").fetchall()
    for row in rows:
        rationale = str(row["rationale"] or "")
        if "hiring leader" in rationale.lower():
            hiring_leaders += 1
            continue
        try:
            scores = json.loads(row["scores_json"] or "{}")
        except json.JSONDecodeError:
            scores = {}
        if not isinstance(scores, dict) or "composite" not in scores:
            continue
        stored = scores.get("name_factor")
        weight = name_origin_factor(str(row["name"] or ""), factor=factor)
        base = float(scores.get("composite") or 0)
        if isinstance(stored, (int, float)) and float(stored) not in (0.0, 1.0):
            base = base / float(stored)
        new_composite = round(base * weight, 2)
        if stored == weight and abs(new_composite - float(scores.get("composite") or 0)) < 0.05:
            already += 1
            continue
        scores["name_factor"] = weight
        scores["composite"] = new_composite
        if weight < 1:
            note = f"Name-origin weight {weight:g}."
            if note not in rationale:
                rationale = rationale.rstrip() + " " + note
            penalized += 1
        else:
            marked_full += 1
        conn.execute(
            "UPDATE leads SET scores_json = ?, rationale = ? WHERE id = ?",
            (json.dumps(scores), rationale, row["id"]),
        )
    return {
        "penalized": penalized,
        "marked_full": marked_full,
        "hiring_leaders": hiring_leaders,
        "already": already,
    }


def rescore_stored_leads(
    conn: sqlite3.Connection,
    *,
    weights: Mapping[str, Any] | None = None,
    targets: Mapping[str, Any] | None = None,
) -> dict[str, int]:
    """Re-score skipped/queued/discovered rows with the current scorer."""
    now_queued = 0
    now_skipped = 0
    unchanged = 0
    protected = 0
    rows = conn.execute("SELECT * FROM leads").fetchall()
    locked = {"sent", "pending", "connected", "accepted", "already_connected", "failed"}
    for row in rows:
        status = str(row["status"] or "")
        if status in locked:
            protected += 1
            continue
        profile = dict(row)
        profile.pop("status", None)
        result = score_profile(profile, weights=weights, targets=targets)
        new_status = "skipped" if result.skip else "queued"
        scores = {**result.scores, "matched": result.matched}
        rationale = result.skip_reason or result.rationale
        scores_json = json.dumps(scores)
        if (
            new_status == status
            and (row["scores_json"] or "") == scores_json
            and (row["tier"] or None) == result.tier
            and (row["rationale"] or "") == (rationale or "")
        ):
            unchanged += 1
            continue
        conn.execute(
            """
            UPDATE leads
            SET scores_json = ?, tier = ?, rationale = ?, status = ?, company_type = ?
            WHERE id = ?
            """,
            (
                scores_json,
                result.tier,
                rationale,
                new_status,
                result.company_type or row["company_type"],
                row["id"],
            ),
        )
        if new_status == "queued":
            now_queued += 1
        else:
            now_skipped += 1
    return {
        "queued": now_queued,
        "skipped": now_skipped,
        "unchanged": unchanged,
        "protected": protected,
    }


def score_profile(
    profile: Mapping[str, Any],
    *,
    weights: Mapping[str, Any] | None = None,
    targets: Mapping[str, Any] | None = None,
) -> ScoreResult:
    """Score a recruiter-shaped profile. Hard-skips non-recruiters and 1st/pending."""
    w = {**DEFAULT_WEIGHTS, **dict(weights or {})}
    t = {**DEFAULT_TARGETS, **dict(targets or {})}

    status = str(profile.get("status") or "").lower()
    degree = _normalize_degree(profile.get("degree"))
    title = str(profile.get("title") or profile.get("headline") or "")
    blob = _blob(profile)
    search_section = str(profile.get("search_section") or "recruiters").lower()

    if status in SKIP_STATUSES and status != "discovered":
        return ScoreResult(skip=True, skip_reason=f"status is {status}")
    if degree in CONNECTED_DEGREES:
        return ScoreResult(skip=True, skip_reason="already 1st-degree / connected")
    if degree in PENDING_DEGREES:
        return ScoreResult(skip=True, skip_reason="invitation already pending")

    others_tokens = list(t.get("others_title_tokens") or [])
    recruiter_hits: list[str] = []
    if search_section == "others":
        other_hits = _hits(f"{title.lower()} {blob}", others_tokens)
        if not other_hits:
            return ScoreResult(skip=True, skip_reason="title does not match others search list")
        recruiter_hits = other_hits
    else:
        role_tokens = list(t["recruiter_title_tokens"])
        recruiter_hits = _hits(f"{title.lower()} {blob}", role_tokens)
        if not recruiter_hits and not _is_recruiter(title, blob, role_tokens):
            return ScoreResult(skip=True, skip_reason="title is not recruiter/TA")
        if title.strip() and _title_says_not_recruiter(title) and not _hits(title.lower(), role_tokens):
            return ScoreResult(skip=True, skip_reason="title is not recruiter/TA")

    atlanta = _hits(blob, list(t.get("atlanta_keywords") or []))
    remote = _hits(blob, list(t.get("remote_keywords") or []))
    coastal = _hits(blob, list(t.get("coastal_keywords") or []))
    southeast = _hits(blob, list(t.get("southeast_keywords") or []))
    frontend = _hits(blob, list(t.get("frontend_keywords") or []))
    cloud = _hits(blob, list(t.get("fullstack_cloud_keywords") or []))
    senior = _hits(blob, list(t.get("senior_keywords") or []))
    agency = _hits(blob, list(t.get("agency_tokens") or []))
    leadership = _hits(blob, list(t.get("tech_leadership_keywords") or []))
    government = _hits(blob, list(t.get("government_keywords") or []))
    enterprise = _hits(blob, list(t.get("enterprise_keywords") or []))
    startup = _hits(blob, list(t.get("startup_keywords") or []))
    cyber = _hits(blob, list(t.get("cybersecurity_keywords") or []))
    ai_tools = _hits(blob, list(t.get("ai_tool_keywords") or []))
    community = _hits(blob, list(t.get("community_keywords") or []))

    if atlanta:
        location_score = float(w["atlanta_weight"])
    elif remote:
        location_score = float(w["remote_weight"])
    elif coastal:
        location_score = float(w["coastal_weight"])
    elif southeast:
        location_score = float(w["southeast_weight"])
    else:
        location_score = 0.0
    frontend_score = min(float(w["frontend_cap"]), float(w["frontend_per_hit"]) * len(frontend))
    fullstack_score = min(float(w["fullstack_cap"]), float(w["fullstack_per_hit"]) * len(cloud))
    leadership_score = min(
        float(w["tech_leadership_cap"]),
        float(w["tech_leadership_per_hit"]) * len(leadership),
    )
    if senior:
        broad = float(w["broad_senior_recruiter"])
    else:
        broad = float(w["generic_recruiter"])
    agency_bonus = float(w["agency_bonus"]) if agency else 0.0
    government_bonus = float(w["government_bonus"]) if government else 0.0
    enterprise_bonus = float(w["enterprise_bonus"]) if enterprise else 0.0
    cyber_score = min(float(w["cyber_cap"]), float(w["cyber_per_hit"]) * len(cyber))
    ai_bonus = float(w["ai_tools_bonus"]) if ai_tools else 0.0
    community_bonus = float(w["community_bonus"]) if community else 0.0
    startup_penalty = float(w["startup_penalty"]) if (startup and search_section == "others") else 0.0
    trait_groups = [
        atlanta,
        remote,
        coastal,
        leadership,
        government,
        enterprise,
        cyber,
        ai_tools,
        community,
    ]
    extra_traits = sum(1 for group in trait_groups if group)
    trait_bonus = float(w.get("trait_bonus") or 0) * max(0, extra_traits - 1)
    composite = (
        location_score
        + frontend_score
        + fullstack_score
        + leadership_score
        + broad
        + agency_bonus
        + government_bonus
        + enterprise_bonus
        + cyber_score
        + ai_bonus
        + community_bonus
        + trait_bonus
        - startup_penalty
    )
    name_factor = 1.0
    if search_section != "others":
        name_factor = name_origin_factor(
            str(profile.get("name") or ""),
            factor=float(w.get("name_origin_factor") or 0.25),
        )
        composite *= name_factor

    title_l = title.lower()
    tech_title = any(
        token in title_l
        for token in ("technical recruiter", "engineering recruiter", "talent partner", "technical sourcer")
    )
    local_or_remote = bool(atlanta or remote)
    if atlanta or (remote and (tech_title or leadership or cyber or government or enterprise)):
        tier = "A"
    elif local_or_remote or coastal or government or enterprise or cyber or leadership:
        tier = "B"
    else:
        tier = "C"

    company_type = "agency" if agency else "inhouse" if "talent acquisition" in blob or "talent partner" in blob else "unknown"
    if profile.get("company_type") in {"agency", "inhouse"}:
        company_type = str(profile["company_type"])

    if atlanta:
        loc_bit = "home metro"
    elif remote:
        loc_bit = "remote hiring"
    elif coastal:
        loc_bit = "NYC/Miami/LA"
    elif southeast:
        loc_bit = "SE US"
    else:
        loc_bit = "non-local"
    role_label = "hiring leader" if search_section == "others" else "recruiter"
    keyword_bit = ""
    if leadership:
        keyword_bit = f"keywords {', '.join(leadership[:4])}"
    elif cyber:
        keyword_bit = f"keywords {', '.join(cyber[:4])}"
    elif government:
        keyword_bit = f"keywords {', '.join(government[:4])}"
    elif enterprise:
        keyword_bit = f"keywords {', '.join(enterprise[:4])}"
    elif cloud:
        keyword_bit = f"keywords {', '.join(cloud[:4])}"
    elif frontend:
        keyword_bit = f"keywords {', '.join(frontend[:4])}"
    else:
        keyword_bit = f"{extra_traits} list traits" if extra_traits else (
            "generic IT/staffing recruiter" if search_section != "others" else "general engineering leadership"
        )

    rationale = (
        f"Score {int(round(composite))}/100: Title \"{title or 'unknown'}\" "
        f"({', '.join(recruiter_hits[:3]) or role_label}); "
        f"company {profile.get('company') or 'unknown'} ({company_type}); "
        f"{loc_bit}; {keyword_bit}; matches tier {tier}."
    )
    if name_factor < 1:
        rationale += f" Name-origin weight {name_factor:g}."

    return ScoreResult(
        skip=False,
        tier=tier,
        company_type=company_type,
        scores={
            "atlanta": location_score if atlanta else 0.0,
            "remote": location_score if remote and not atlanta else 0.0,
            "coastal": location_score if coastal and not atlanta and not remote else 0.0,
            "location": location_score,
            "frontend": frontend_score,
            "fullstack_cloud": fullstack_score,
            "tech_leadership": leadership_score,
            "broad_senior": broad,
            "agency": agency_bonus,
            "government": government_bonus,
            "enterprise": enterprise_bonus,
            "cyber": cyber_score,
            "ai_tools": ai_bonus,
            "community": community_bonus,
            "trait_bonus": trait_bonus,
            "startup_penalty": startup_penalty,
            "name_factor": name_factor,
            "composite": composite,
        },
        rationale=rationale,
        matched={
            "recruiter": recruiter_hits,
            "atlanta": atlanta,
            "remote": remote,
            "coastal": coastal,
            "southeast": southeast,
            "frontend": frontend,
            "fullstack_cloud": cloud,
            "tech_leadership": leadership,
            "senior": senior,
            "agency": agency,
            "government": government,
            "enterprise": enterprise,
            "startup": startup,
            "cyber": cyber,
            "ai_tools": ai_tools,
            "community": community,
        },
    )
