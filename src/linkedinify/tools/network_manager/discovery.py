"""Discover recruiters via search rotation, seeds, and sidebar harvest."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from linkedinify.config import AppConfig, scoring_weights, targets
from linkedinify.db import add_event, known_urls, lead_by_url, session, set_counter, start_run, finish_run, upsert_lead, get_counter
from linkedinify.logging_setup import log_event
from linkedinify.mcp_client import LinkedInMcp, McpError
from linkedinify.parsers import (
    _apply_identity,
    identity_from_lines,
    looks_like_person_name,
    looks_like_session_block,
    parse_search_people,
    profile_url,
    username_from_url,
)
from linkedinify.tools.network_manager.public_search import search_public_people
from linkedinify.tools.network_manager.query_builder import search_query_plan
from linkedinify.tools.network_manager.scorer import score_profile
from linkedinify.ui import progress

log = logging.getLogger(__name__)


def load_seeds(paths: list[Path]) -> list[dict[str, Any]]:
    companies: list[dict[str, Any]] = []
    for path in paths:
        if not path.is_file():
            continue
        data = json.loads(path.read_text())
        for company in data.get("companies") or []:
            company = dict(company)
            company["_seed_file"] = str(path)
            companies.append(company)
    return companies


def _apply_score(lead: dict[str, Any], cfg: AppConfig) -> dict[str, Any]:
    result = score_profile(lead, weights=scoring_weights(cfg), targets=targets(cfg))
    lead["scores"] = {**result.scores, "matched": result.matched}
    lead["tier"] = result.tier
    lead["rationale"] = result.rationale
    lead["company_type"] = result.company_type or lead.get("company_type")
    if result.skip:
        lead["status"] = "skipped"
        lead["rationale"] = result.skip_reason or result.rationale
    else:
        lead["status"] = "queued"
    return lead


def _dedup_url(url: str, seen: set[str]) -> bool:
    if url in seen:
        return True
    seen.add(url)
    return False


def _enrich(mcp: LinkedInMcp, lead: dict[str, Any], sections: str) -> dict[str, Any]:
    username = lead.get("username") or username_from_url(lead.get("linkedin_url") or "")
    if not username:
        return lead
    try:
        profile = mcp.get_person_profile(username, sections=sections)
    except Exception as exc:
        log.warning("enrich failed for %s: %s", username, exc)
        return lead
    _apply_identity(
        lead,
        {
            "name": profile.get("name") if looks_like_person_name(str(profile.get("name") or "")) else None,
            "title": profile.get("title"),
            "company": profile.get("company"),
            "location": profile.get("location"),
        },
    )
    if not lead.get("name"):
        parsed = identity_from_lines(str(profile.get("text") or "").splitlines())
        _apply_identity(lead, parsed)
    for key in ("skills", "experience", "text"):
        if profile.get(key):
            lead[key] = " ".join(filter(None, [lead.get(key) if key != "text" else None, profile.get(key)]))
    if profile.get("linkedin_url"):
        lead["linkedin_url"] = profile["linkedin_url"]
    lead["username"] = username
    return lead


def _persist_leads(
    cfg: AppConfig,
    leads: list[dict[str, Any]],
    *,
    run_kind: str,
    run_id: int | None = None,
    close_run: bool = True,
) -> dict[str, int]:
    discovered = 0
    queued = 0
    skipped = 0
    with session(cfg.db_path) as conn:
        if run_id is None:
            run_id = start_run(conn, run_kind)
        existing = known_urls(conn)
        for lead in leads:
            url = lead.get("linkedin_url")
            if not url:
                continue
            prior = lead_by_url(conn, url)
            if prior and prior.get("status") in {"sent", "pending", "connected", "accepted", "already_connected", "failed"}:
                skipped += 1
                continue
            if url in existing and prior and prior.get("status") == "queued":
                # Refresh score but keep queued
                pass
            lead_id = upsert_lead(conn, lead)
            add_event(
                conn,
                lead_id=lead_id,
                action="discovered" if not prior else "rescored",
                payload={
                    "source": lead.get("source"),
                    "source_detail": lead.get("source_detail"),
                    "tier": lead.get("tier"),
                    "status": lead.get("status"),
                    "rationale": lead.get("rationale"),
                },
            )
            discovered += 1
            if lead.get("status") == "queued":
                queued += 1
            elif lead.get("status") == "skipped":
                skipped += 1
        if close_run:
            finish_run(conn, run_id, discovered_count=discovered)
    return {"discovered": discovered, "queued": queued, "skipped": skipped, "run_id": run_id}


def _session_search(
    mcp: LinkedInMcp,
    query: str,
    *,
    location: str | None,
    network: list[str],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Return (leads, None) on success, (None, reason) when the session cannot search."""
    args: dict[str, Any] = {"keywords": query}
    if location:
        args["location"] = location
    if network:
        args["network"] = network
    try:
        payload = mcp.call("search_people", args)
    except McpError as exc:
        if looks_like_session_block(str(exc)):
            return None, str(exc)
        raise
    if looks_like_session_block(payload):
        return None, "linkedin session blocked"
    leads = parse_search_people(payload, source="search", source_detail=query)
    return leads, None


def _public_leads(query: str, location: str | None, limit: int) -> list[dict[str, Any]]:
    try:
        return search_public_people(query, location=location, limit=limit)
    except Exception as exc:
        log.warning("public search failed: %s", exc)
        log_event(log, "discover.public_empty", query=query, error=str(exc))
        return []


def discover_search(
    cfg: AppConfig,
    mcp: LinkedInMcp,
    *,
    limit: int | None = None,
    public: bool = False,
) -> dict[str, int]:
    disc = cfg.section("discovery")
    plan = search_query_plan(cfg)
    if not plan:
        raise RuntimeError("No search queries in priorities file or legacy query file")

    queries_per_run = max(1, int(disc.get("queries_per_run") or 4))
    queries_per_run = min(queries_per_run, len(plan))
    with session(cfg.db_path) as conn:
        index = int(get_counter(conn, "query_index", "0") or 0)
        batch = [plan[(index + offset) % len(plan)] for offset in range(queries_per_run)]
        set_counter(conn, "query_index", str((index + queries_per_run) % len(plan)))

    network = list(disc.get("search_network") or ["S", "O"])
    sections = disc.get("enrich_sections") or "experience,skills"
    max_results = limit or int(disc.get("max_search_results_per_query") or 15)
    enrich_budget = int(disc.get("max_enrich_per_run") or 25)

    with session(cfg.db_path) as conn:
        seen = known_urls(conn)

    prepared: list[dict[str, Any]] = []
    vias: list[str] = []
    last_query = batch[0].boolean
    session_ok = not public
    totals = {"discovered": 0, "queued": 0, "skipped": 0}
    with session(cfg.db_path) as conn:
        run_id = start_run(conn, "discover.search")
    progress(
        f"Discover: {queries_per_run} people-search(es). "
        "Chrome may flash open and close for each search and each profile — that is normal. "
        "Leads are saved as each person is scored so the dashboard can refresh mid-run."
    )

    for step, chosen in enumerate(batch, start=1):
        query = chosen.boolean
        last_query = query
        search_section = chosen.section
        location = chosen.location
        source = "search"
        via = "session"
        loc = location or "any/remote"
        progress(
            f"[{step}/{queries_per_run}] Searching LinkedIn  {query!r}  @ {loc}  ({search_section})"
        )
        if public or not session_ok:
            log_event(
                log,
                "discover.search",
                query=query,
                location=location,
                search_section=search_section,
                phrase=chosen.phrase,
                via="public",
            )
            raw_leads = _public_leads(query, location, max_results)
            source = "public_search"
            via = "public"
        else:
            log_event(
                log,
                "discover.search",
                query=query,
                location=location,
                search_section=search_section,
                phrase=chosen.phrase,
                stack=chosen.stack_label,
            )
            raw_leads, block_reason = _session_search(mcp, query, location=location, network=network)
            if raw_leads is None:
                session_ok = False
                log_event(log, "discover.session_blocked", reason=block_reason, fallback="public")
                progress(f"  Session blocked ({block_reason}); falling back to public search.")
                raw_leads = _public_leads(query, location, max_results)
                source = "public_search"
                via = "public"
            else:
                raw_leads = raw_leads[:max_results]
        vias.append(via)

        if source == "public_search" and not raw_leads:
            log_event(
                log,
                "discover.public_empty",
                query=query,
                note="no LinkedIn profile links (search engine may have blocked this host)",
            )

        n_hits = len(raw_leads or [])
        progress(f"  Found {n_hits} result(s) via {via}.")
        new_this_query = 0
        for lead in raw_leads:
            url = lead.get("linkedin_url") or (profile_url(lead["username"]) if lead.get("username") else None)
            if not url or _dedup_url(url, seen):
                continue
            lead["linkedin_url"] = url
            lead["source"] = source
            lead["source_detail"] = query
            lead["search_section"] = search_section
            if location and not lead.get("location"):
                lead["location"] = location
            if source != "public_search" and enrich_budget > 0:
                who = lead.get("username") or url
                progress(f"  Opening profile {who}  ({enrich_budget} enrich left)", dim=True)
                lead = _enrich(mcp, lead, sections)
                enrich_budget -= 1
            scored = _apply_score(lead, cfg)
            prepared.append(scored)
            saved = _persist_leads(
                cfg,
                [scored],
                run_kind="discover.search",
                run_id=run_id,
                close_run=False,
            )
            for key in ("discovered", "queued", "skipped"):
                totals[key] += int(saved.get(key) or 0)
            new_this_query += 1
            progress(
                f"  → {scored.get('status')}  {scored.get('tier') or '-'}  "
                f"{scored.get('name') or scored.get('username') or 'unknown'}",
                dim=True,
            )
        progress(
            f"  Saved {new_this_query} lead(s) from this query "
            f"(run total {totals['discovered']}: {totals['queued']} queued, {totals['skipped']} skipped)."
        )

    unique_vias = list(dict.fromkeys(vias))
    via = unique_vias[0] if len(unique_vias) == 1 else "mixed"
    with session(cfg.db_path) as conn:
        finish_run(conn, run_id, discovered_count=totals["discovered"])
    stats = {**totals, "query": last_query, "via": via, "queries": queries_per_run}
    return stats


def discover_seeds(
    cfg: AppConfig,
    mcp: LinkedInMcp,
    *,
    limit: int | None = None,
    public: bool = False,
) -> dict[str, int]:
    disc = cfg.section("discovery")
    seed_paths = [cfg.resolve_path(p) for p in disc.get("seed_files") or []]
    companies = load_seeds(seed_paths)
    sections = disc.get("enrich_sections") or "experience,skills"
    from linkedinify.config import home_metro

    location = disc.get("search_location") or home_metro(cfg) or None
    network = list(disc.get("search_network") or ["S", "O"])
    max_per = limit or int(disc.get("max_search_results_per_query") or 25)

    with session(cfg.db_path) as conn:
        seen = known_urls(conn)

    prepared: list[dict[str, Any]] = []
    for company in companies:
        template = company.get("search_template")
        if not template:
            continue
        log_event(log, "discover.seeds", company=company.get("name"), query=template)
        source = "seed"
        if public:
            raw_leads = _public_leads(template, location, max_per)
            source = "public_search"
        else:
            raw_leads, block_reason = _session_search(
                mcp, template, location=location, network=network
            )
            if raw_leads is None:
                log_event(log, "discover.session_blocked", reason=block_reason, fallback="public")
                raw_leads = _public_leads(template, location, max_per)
                source = "public_search"
            else:
                raw_leads = raw_leads[:max_per]
        for lead in raw_leads:
            url = lead.get("linkedin_url")
            if not url or _dedup_url(url, seen):
                continue
            lead["source"] = source
            lead["source_detail"] = company.get("name")
            lead["company_type"] = company.get("type")
            if not lead.get("company"):
                lead["company"] = company.get("name")
            if source != "public_search":
                lead = _enrich(mcp, lead, sections)
            prepared.append(_apply_score(lead, cfg))

    return _persist_leads(cfg, prepared, run_kind="discover.seeds")


def discover_sidebars(
    cfg: AppConfig,
    mcp: LinkedInMcp,
    *,
    from_url: str,
    limit: int | None = None,
) -> dict[str, int]:
    disc = cfg.section("discovery")
    sections = disc.get("enrich_sections") or "experience,skills"
    max_profiles = limit or int(disc.get("sidebar_max_profiles") or 20)
    username = username_from_url(from_url) or from_url.strip().strip("/")
    log_event(log, "discover.sidebars", from_url=from_url, username=username)
    users = mcp.get_sidebar_profiles(username)[:max_profiles]

    with session(cfg.db_path) as conn:
        seen = known_urls(conn)

    prepared: list[dict[str, Any]] = []
    for user in users:
        url = profile_url(user)
        if _dedup_url(url, seen):
            continue
        lead: dict[str, Any] = {
            "username": user,
            "linkedin_url": url,
            "source": "sidebar",
            "source_detail": from_url,
        }
        lead = _enrich(mcp, lead, sections)
        prepared.append(_apply_score(lead, cfg))

    return _persist_leads(cfg, prepared, run_kind="discover.sidebars")
