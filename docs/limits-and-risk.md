# Limits and risk

This agent automates LinkedIn connection requests on a **free** account. That is useful and it is also against LinkedIn’s User Agreement. Treat every send as account-risk, not a growth hack.

## What we assume

| Constraint | How the agent behaves |
|---|---|
| Weekly invitation cap is unpublished | Hard stop at **70/week** until metrics justify more |
| Free personalized notes are scarce | Budget **3 notes/month**; default invite is blank. Notes (score ≥ 70) use: `Hey <first name>! I'm a senior SWE looking to expand my network. Care to connect in case we can help eachother down the road?` |
| Human-like pacing | Daemon: **8 connection requests/day** (`week_1_daily_cap` and `ramp_daily_cap`). A manual browser pass requested by the operator continues through every queued tier until LinkedIn blocks the next invite, and still increments these counters. |
| Automation can trigger restrictions | **Daemon** pauses on a limit modal, 3 consecutive failures, or restriction text. A **manual browser pass** (the `linkedin-send-queue` skill) stops only on a LinkedIn `limit`/restriction or `login`/checkpoint wall — a single profile that fails to connect is left queued and skipped, never a run-ending streak. |
| Browser session is fragile | **Never parallelize** MCP/browser actions |
| Passwords must not live in this repo | Session stays in `~/.linkedin-mcp/profile/` only |

LinkedIn Help documents invitation restrictions here: [Types of restrictions for sending invitations](https://www.linkedin.com/help/linkedin/answer/a551012/types-of-restrictions-for-sending-invitations).

## Circuit breaker

The send worker pauses automatically when any of these fire:

1. MCP/`connect_with_person` response mentions a weekly limit, restriction, or “can’t send invitations” modal.
2. Status `custom_note_limit_reached` — notes are disabled for the rest of the month; blank invites may continue unless a broader limit is also present.
3. **3 consecutive** send failures (`send_failed`, `unavailable`, `connect_unavailable`, transport errors).
4. Status `outcome_unknown` — treated as a failure and **not** retried immediately (repeat could double-invite).

Pause duration defaults to **48 hours** (`limits.circuit_breaker_hours` in `config.yaml`). Clear it only after you have inspected `linkedinify explain <id>` and `linkedinify tail`.

## Request sent vs accepted

`connect_with_person` status `connected` means the invitation was **submitted**. The dashboard shows that as **Request sent** (`pending`). It does not mean the person accepted.

A daily reconcile (`linkedinify reconcile`, timer `linkedinify-reconcile.timer` around 18:30) re-opens **Request sent** profiles. When the profile reads as 1st-degree, the lead becomes **Accepted**. People who were already 1st-degree stay **Already connected**. Dashboard **New connections** is LinkedIn 1st-degree adds since program start, not only those accepted rows. Recruiter leads whose names match the Indian or Middle Eastern token list (Israeli/Hebrew tokens cancel it) keep their tier and stay queued, with composite multiplied by `scoring.name_origin_factor` (0.25). Hiring-leader (`others`) profiles are not scaled. The send daemon is disabled. Record invites with `linkedinify queue apply --sent` and later `--accepted`.

## What we are not doing

- Sales Navigator / Recruiter Lite
- Unattended InMail
- Scraping outside your logged-in session
- Storing LinkedIn passwords or cookies in git
- Parallel browser tabs or concurrent MCP tool calls

## If a restriction appears

1. Stop the daemon.
2. Do **not** raise caps.
3. Pause outbound for at least a week.
4. Tighten targeting (more of your metro, higher tiers) before sending again.
