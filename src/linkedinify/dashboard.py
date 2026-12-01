"""Dashboard for the recruiter queue, this instance's identity, and search priorities."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response

from linkedinify.config import AppConfig, limits as limits_section, looks_like_live_priorities, priorities_file
from linkedinify.db import (
    count_by_status,
    connections_since_program_start,
    events_for_lead,
    get_counter,
    get_lead,
    message_inbound_days,
    network_growth,
    queued_leads,
    recent_events,
    session,
)
from linkedinify.tools.network_manager.queueing import (
    composite_of,
    default_note,
    plan_sends,
    utc_today,
    week_number,
)
from linkedinify.tools.network_manager.worker import current_budget, ensure_program_start, normalize_stored_invites

log = logging.getLogger("linkedinify.dashboard")

STATIC_DIR = Path(__file__).resolve().parent / "static"
PAGE = STATIC_DIR / "dashboard.html"

FIXTURE_MARKERS = ("-demo/", "alex-rivera-demo", "sam-patel-demo", "jamie-chen-demo", "morgan-lee-demo")
SCORE_KEYS = ("atlanta", "frontend", "fullstack_cloud", "broad_senior", "agency", "composite")


def _parse_json(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _is_fixture(lead: dict[str, Any]) -> bool:
    blob = " ".join(
        str(lead.get(k) or "")
        for k in ("linkedin_url", "username", "name")
    ).lower()
    return any(marker in blob for marker in FIXTURE_MARKERS)


def _split_scores(raw: Any) -> tuple[dict[str, float], dict[str, list[str]]]:
    scores = raw if isinstance(raw, dict) else {}
    numeric: dict[str, float] = {}
    matched: dict[str, list[str]] = {}
    nested = scores.get("matched")
    if isinstance(nested, dict):
        matched = {str(k): [str(x) for x in (v or [])] for k, v in nested.items()}
    for key, value in scores.items():
        if key == "matched":
            continue
        if isinstance(value, (int, float)):
            numeric[str(key)] = float(value)
    return numeric, matched


def _note_plan(lead: dict[str, Any], budget: Any) -> dict[str, Any]:
    composite = composite_of(lead)
    queued = (lead.get("status") or "") == "queued"
    would = bool(
        queued
        and not budget.circuit_open
        and budget.notes_remaining > 0
        and composite >= budget.note_score_threshold
    )
    preview = default_note(lead) if would or lead.get("note_sent") else None
    return {
        "would_attach_note": would,
        "note_preview": preview,
        "note_threshold": budget.note_score_threshold,
    }


def _serialize_lead(
    lead: dict[str, Any],
    last_event: dict[str, Any] | None = None,
    budget: Any | None = None,
) -> dict[str, Any]:
    raw_scores = _parse_json(lead.get("scores_json")) or {}
    numeric, matched = _split_scores(raw_scores)
    last = _serialize_event(last_event, lead.get("name")) if last_event else None
    payload = {
        "id": lead.get("id"),
        "linkedin_url": lead.get("linkedin_url"),
        "username": lead.get("username"),
        "name": lead.get("name"),
        "title": lead.get("title"),
        "company": lead.get("company"),
        "location": lead.get("location"),
        "degree": lead.get("degree"),
        "source": lead.get("source"),
        "source_detail": lead.get("source_detail"),
        "company_type": lead.get("company_type"),
        "scores": numeric,
        "matched": matched,
        "composite": composite_of(lead),
        "tier": lead.get("tier"),
        "rationale": lead.get("rationale"),
        "status": lead.get("status"),
        "note_sent": bool(lead.get("note_sent")),
        "created_at": lead.get("created_at"),
        "updated_at": lead.get("updated_at"),
        "fixture": _is_fixture(lead),
        "last_event": last,
        "would_attach_note": False,
        "note_preview": None,
        "note_threshold": None,
    }
    if budget is not None:
        try:
            payload.update(_note_plan(lead, budget))
        except Exception:
            log.exception("note plan failed for lead %s", lead.get("id"))
    return payload


def _serialize_event(event: dict[str, Any] | None, lead_name: str | None = None) -> dict[str, Any]:
    if not event:
        return {}
    payload = _parse_json(event.get("payload_json"))
    return {
        "id": event.get("id"),
        "lead_id": event.get("lead_id"),
        "lead_name": lead_name,
        "timestamp": event.get("timestamp"),
        "action": event.get("action"),
        "payload": payload,
        "mcp_tool": event.get("mcp_tool"),
        "mcp_response": _parse_json(event.get("mcp_response_json")),
        "screenshot_path": event.get("screenshot_path"),
    }


def _row(value: Any) -> dict[str, Any] | None:
    return dict(value) if value else None


def _identity(cfg: AppConfig) -> dict[str, Any]:
    return {"name": str(cfg.section("profile").get("name") or "").strip()}


def _priority_payload(path: Path) -> dict[str, Any]:
    from linkedinify.tools.network_manager.query_builder import PrioritySection, load_priorities

    sections = load_priorities(path) if path.is_file() else {
        "recruiters": PrioritySection(),
        "others": PrioritySection(),
    }

    def block(name: str) -> dict[str, Any]:
        item = sections.get(name) or PrioritySection()
        return {
            "roles": list(item.roles),
            "traits": [phrase.phrase for phrase in item.characteristics],
        }

    return {
        "path": str(path),
        "ok": path.is_file() and looks_like_live_priorities(path),
        "recruiters": block("recruiters"),
        "others": block("others"),
    }


def _sections_from_body(body: dict[str, Any]):
    from linkedinify.tools.network_manager.query_builder import PriorityPhrase, PrioritySection

    def clean_list(value: Any, *, limit: int, item_limit: int) -> list[str]:
        if not isinstance(value, list):
            raise HTTPException(400, "roles and traits must be lists")
        cleaned: list[str] = []
        for item in value[:limit]:
            text = str(item or "").strip()
            if text:
                cleaned.append(text[:item_limit])
        return cleaned

    sections: dict[str, PrioritySection] = {}
    for name in ("recruiters", "others"):
        raw = body.get(name) or {}
        if not isinstance(raw, dict):
            raise HTTPException(400, f"{name} must be an object")
        roles = clean_list(raw.get("roles") or [], limit=40, item_limit=80)
        traits = clean_list(raw.get("traits") or [], limit=40, item_limit=2000)
        sections[name] = PrioritySection(
            roles=roles,
            characteristics=[PriorityPhrase(priority=index, phrase=trait) for index, trait in enumerate(traits, start=1)],
        )
    recruiters = sections["recruiters"]
    if not recruiters.roles or not recruiters.characteristics:
        raise HTTPException(400, "Recruiters need at least one title and one trait")
    return sections


def create_app(cfg: AppConfig) -> FastAPI:
    app = FastAPI(title="linkedinify", docs_url=None, redoc_url=None)

    @app.get("/", response_class=HTMLResponse)
    def index() -> FileResponse:
        if not PAGE.is_file():
            raise HTTPException(500, "dashboard.html missing from package")
        return FileResponse(PAGE)

    @app.get("/api/overview")
    def overview() -> dict[str, Any]:
        budget = current_budget(cfg)
        program_start = ensure_program_start(cfg)
        week = week_number(program_start, utc_today())
        lim = limits_section(cfg)
        with session(cfg.db_path) as conn:
            normalize_stored_invites(conn)
            counts = count_by_status(conn)
            last_run = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            runs = [dict(r) for r in conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 8").fetchall()]
            last_send = conn.execute(
                "SELECT timestamp, action, lead_id FROM events "
                "WHERE action IN ('send', 'limit_modal', 'circuit_open') "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
            last_discover = conn.execute(
                "SELECT * FROM runs WHERE kind LIKE 'discover%' ORDER BY id DESC LIMIT 1"
            ).fetchone()
            sent_total = int(get_counter(conn, "sent_total", "0") or 0)
            notes_used = int(get_counter(conn, f"notes_month:{utc_today().year:04d}-{utc_today().month:02d}", "0") or 0)
            queue = queued_leads(conn)
            growth = network_growth(conn, program_start)
            accepted_total = connections_since_program_start(conn, program_start)
            invite_accepted = int(counts.get("accepted", 0) or 0)
            inbound = message_inbound_days(conn)
        planned = plan_sends(queue, budget)[:8]
        remaining_today = max(0, budget.daily_cap - budget.already_sent_today)
        remaining_week = max(0, budget.weekly_cap - budget.already_sent_this_week)
        notes_cap = int(lim.get("notes_per_month", 3))
        return {
            "dry_run": cfg.dry_run_default,
            "circuit_open": budget.circuit_open,
            "circuit_reason": budget.circuit_reason,
            "sent_today": budget.already_sent_today,
            "daily_cap": budget.daily_cap,
            "remaining_today": remaining_today,
            "sent_week": budget.already_sent_this_week,
            "weekly_cap": budget.weekly_cap,
            "remaining_week": remaining_week,
            "notes_remaining": budget.notes_remaining,
            "notes_used": notes_used,
            "notes_cap": notes_cap,
            "note_score_threshold": budget.note_score_threshold,
            "sent_total": sent_total,
            "accepted_total": accepted_total,
            "acceptance_rate": (invite_accepted / sent_total) if sent_total else None,
            "program_start": program_start.isoformat(),
            "connections_since_start": accepted_total,
            "week_number": week,
            "today": utc_today().isoformat(),
            "counts": counts,
            "queued": counts.get("queued", 0),
            "network_growth": growth,
            "message_inbound": inbound,
            "last_run": _row(last_run),
            "last_send": _row(last_send),
            "last_discover": _row(last_discover),
            "recent_runs": runs,
            "next_sends": [
                {
                    "lead_id": item.lead_id,
                    "linkedin_url": item.linkedin_url,
                    "username": item.username,
                    "composite": item.composite,
                    "tier": item.tier,
                    "attach_note": item.attach_note,
                    "note": item.note,
                    "skip_reason": item.skip_reason,
                }
                for item in planned
            ],
            "score_keys": list(SCORE_KEYS),
            "identity": _identity(cfg),
        }

    @app.get("/api/leads")
    def api_leads() -> list[dict[str, Any]]:
        budget = current_budget(cfg)
        with session(cfg.db_path) as conn:
            leads = [dict(r) for r in conn.execute("SELECT * FROM leads ORDER BY id DESC").fetchall()]
            last_by_lead: dict[int, dict[str, Any]] = {}
            for event in recent_events(conn, limit=400):
                lead_id = event.get("lead_id")
                if lead_id is None or lead_id in last_by_lead:
                    continue
                last_by_lead[int(lead_id)] = event
        return [
            _serialize_lead(lead, last_by_lead.get(int(lead["id"])), budget)
            for lead in leads
        ]

    @app.get("/api/leads/{lead_id}")
    def api_lead(lead_id: int) -> dict[str, Any]:
        budget = current_budget(cfg)
        with session(cfg.db_path) as conn:
            lead = get_lead(conn, lead_id)
            if not lead:
                raise HTTPException(404, f"No lead {lead_id}")
            events = events_for_lead(conn, lead_id)
        last = events[-1] if events else None
        payload = _serialize_lead(lead, last, budget)
        payload["events"] = [_serialize_event(event, lead.get("name")) for event in events]
        return payload

    @app.get("/api/events")
    def api_events(limit: int = 80) -> list[dict[str, Any]]:
        with session(cfg.db_path) as conn:
            events = recent_events(conn, limit=min(limit, 200))
            names = {
                int(row["id"]): row["name"]
                for row in conn.execute("SELECT id, name FROM leads").fetchall()
            }
        return [
            _serialize_event(
                event,
                names.get(int(event["lead_id"])) if event.get("lead_id") is not None else None,
            )
            for event in events
        ]

    @app.get("/api/runs")
    def api_runs(limit: int = 20) -> list[dict[str, Any]]:
        with session(cfg.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?",
                (min(limit, 50),),
            ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/api/export/queue")
    def api_export_queue() -> Response:
        from linkedinify.tools.network_manager.snapshot import export_queue

        payload = json.dumps(export_queue(cfg), indent=2, default=str) + "\n"
        return Response(
            content=payload,
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="linkedinify-queue.json"'},
        )

    @app.post("/api/import")
    def api_import(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        from linkedinify.tools.network_manager.snapshot import apply_outcomes, parse_doc

        try:
            doc = parse_doc(body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if doc.get("kind") == "full":
            raise HTTPException(
                400,
                "Dashboard import applies send results only. Use linkedinify import --full for a cutover.",
            )
        try:
            counts = apply_outcomes(cfg, doc)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "counts": counts}

    @app.get("/api/priorities")
    def api_priorities() -> dict[str, Any]:
        return _priority_payload(priorities_file(cfg))

    @app.put("/api/priorities")
    def api_save_priorities(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        from linkedinify.tools.network_manager.query_builder import dump_priorities

        path = priorities_file(cfg)
        text = dump_priorities(_sections_from_body(body))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return _priority_payload(path)

    return app


def serve(cfg: AppConfig) -> None:
    import uvicorn

    dash = cfg.section("dashboard")
    app = create_app(cfg)
    uvicorn.run(app, host=str(dash.get("host") or "127.0.0.1"), port=int(dash.get("port") or 8766))
