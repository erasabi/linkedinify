"""Pure send-queue selection (caps, notes, skips) for dry-run and tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable


TIER_RANK = {"A": 0, "B": 1, "C": 2}


@dataclass
class SendBudget:
    daily_cap: int
    weekly_cap: int
    already_sent_today: int
    already_sent_this_week: int
    notes_remaining: int
    note_score_threshold: float
    circuit_open: bool = False
    circuit_reason: str | None = None


@dataclass
class PlannedSend:
    lead_id: int | None
    linkedin_url: str
    username: str | None
    composite: float
    tier: str | None
    attach_note: bool
    note: str | None
    skip_reason: str | None = None


def composite_of(lead: dict[str, Any]) -> float:
    raw = lead.get("scores") or lead.get("scores_json") or {}
    if isinstance(raw, str):
        raw = json.loads(raw or "{}")
    if isinstance(raw, dict):
        return float(raw.get("composite") or 0)
    return 0.0


def sort_queue(leads: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        leads,
        key=lambda lead: (
            TIER_RANK.get(str(lead.get("tier") or ""), 9),
            -composite_of(lead),
            int(lead.get("id") or 0),
        ),
    )


def week_number(program_start: date, today: date | None = None) -> int:
    today = today or date.today()
    delta = (today - program_start).days
    return max(1, delta // 7 + 1)


def daily_cap_for_week(week: int, limits: dict[str, Any], acceptance_rate: float | None) -> int:
    week1 = int(limits.get("week_1_daily_cap", 8))
    ramp = int(limits.get("ramp_daily_cap", 8))
    min_rate = float(limits.get("min_acceptance_rate_to_ramp", 0.25))
    if week <= 1:
        return week1
    if acceptance_rate is not None and acceptance_rate < min_rate:
        return week1
    return ramp


def remaining_slots(budget: SendBudget) -> int:
    return max(
        0,
        min(
            budget.daily_cap - budget.already_sent_today,
            budget.weekly_cap - budget.already_sent_this_week,
        ),
    )


def default_note(lead: dict[str, Any]) -> str:
    raw = lead.get("name")
    parts = raw.split() if isinstance(raw, str) else []
    name = parts[0] if parts else ""
    greeting = f"Hey {name}! " if name else "Hey! "
    return (
        f"{greeting}I'm a senior SWE looking to expand my network. "
        "Care to connect in case we can help eachother down the road?"
    )[:300]


def plan_sends(
    leads: Iterable[dict[str, Any]],
    budget: SendBudget,
    *,
    skip_statuses: set[str] | None = None,
) -> list[PlannedSend]:
    """Choose who would be sent this run. No I/O."""
    blocked = skip_statuses or {"connected", "pending", "accepted", "already_connected", "sent", "failed", "skipped"}
    if budget.circuit_open:
        return []

    slots = remaining_slots(budget)
    notes_left = budget.notes_remaining
    planned: list[PlannedSend] = []

    for lead in sort_queue(leads):
        if len(planned) >= slots:
            break
        status = str(lead.get("status") or "").lower()
        degree = str(lead.get("degree") or "").lower()
        url = str(lead.get("linkedin_url") or "")
        if not url:
            continue
        if status in blocked and status != "queued":
            continue
        if degree in {"f", "1st", "first", "pending"}:
            continue

        score = composite_of(lead)
        attach = notes_left > 0 and score >= budget.note_score_threshold
        note = default_note(lead) if attach else None
        if attach:
            notes_left -= 1

        planned.append(
            PlannedSend(
                lead_id=lead.get("id"),
                linkedin_url=url,
                username=lead.get("username"),
                composite=score,
                tier=lead.get("tier"),
                attach_note=attach,
                note=note,
            )
        )
    return planned


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None


def utc_today() -> date:
    return datetime.now(timezone.utc).date()
