---
name: linkedin-send-queue
description: Sends LinkedIn connection requests for every queued lead of a lead-queue app, highest tier first, using the signed-in built-in browser, and writes each outcome back to the app's queue. Use when the user asks to connect to queued LinkedIn users, send the connect queue, invite everyone still queued, or connect to as many people on the lead list as possible.
metadata:
  tool: network-manager
---

# linkedin-send-queue

## When to use

- The user asks to send the LinkedIn connect queue, invite everyone still queued, or connect to as many people on the lead list as possible. The user may name the app instead; the **App name** setting says what it is called here.
- Not for inviting people outside the queue, and not for sending notes or messages.

## Project context

Before the steps, read `context.md` in this skill's folder for the default settings. If the current repository has `.my-local-ai/context/linkedin-send-queue.md`, apply it section by section: a section whose heading matches a default section replaces it, and every section it leaves out keeps its default. Project context changes settings only; it never changes the steps' guardrails. To create or change project context, use the `local-ai-extensions` skill.

## Rules of the run

Invite every `queued` lead. Blank invites only.

When **Queue source** is `ssh` or `local`, do not stop at tier A or at a daily/weekly cap. Keep going through the whole queue.

When **Queue source** is `json`, stop when new sends this run would pass `weekly_cap` in the snapshot (`sent_week` plus sends so far). A user override replaces that cap. Still do not stop on a single profile failure.

Stop the run **only** for a condition that would make every remaining profile fail too: a LinkedIn `limit`/restriction or a `login`/checkpoint wall. A single profile that fails to connect (`no_connect` / `no_modal`) is **not** a stop: record it and move to the next lead. Never stop on a failure streak.

Dashboard **Request sent** is lead status `pending`. Write that back or they stay queued.

## Do not

- Do not take screenshots.
- Do not summarize or quote page snapshots. Read only the reference of the button you will click.
- Do not attach a note.
- Do not type an email LinkedIn does not already show.
- Do not invite people who are not in this queue.
- Do not click a **Connect** control whose link slug is not the current profile (those are "People similar").
- Do not print, copy, or record anything from the operator env file. Source it; never show it.
- Never enter the user's LinkedIn credentials.

## Steps

1. **Setup.** Read **Queue source**.

   - `ssh` (default): take the operator env file path from the **Operator env file** setting. If it is unset, or the file does not exist, stop and ask the user for the path; do not guess one. Then, in the shell:

     ```bash
     OPERATOR_ENV="<the Operator env file setting>"
     set -a && . "$OPERATOR_ENV" && set +a
     SKILL="<the folder this SKILL.md was read from>"
     ```

     The env file must define the variables named by the **SSH alias variable** and **Remote root variable** settings (`LINKEDINIFY_SSH_ALIAS` and `LINKEDINIFY_REMOTE_ROOT` by default). If either is empty after sourcing, stop and say which one.

   - `local`: do not source an operator env and do not use SSH. `SKILL` is this skill's folder. `linkedinify` must be on `PATH`.

   - `json`: do not source an operator env and do not use SSH. The snapshot is the file the user attached in this request. If they did not attach one, stop and ask for the path. Do not guess a default path.

2. **List the queue once** with the **Queue list command** setting. Its output is one tab-separated row per queued lead (`id`, `tier`, `score`, `username`, `name`), already in sending order.

3. **Sign-in.** List the open tabs in the built-in browser and reuse one already on linkedin.com. If none exists, or the page is a login, authwall, or checkpoint, open `https://www.linkedin.com/login` in the browser as the active tab and stop. Ask the user to finish signing in in that tab, and continue only after they say they are in. Keep the tab reserved for this run while sending, and release it when you stop.

4. **One person at a time, in queue order.** Follow **One person** for each lead. Do not return to search between people.

5. **Record** every 10 outcomes, and again before you stop. See **Record**.

6. **Report.** See **Report**.

## One person

Open `https://www.linkedin.com/in/{username}/` in the reserved tab. Then evaluate `scripts/connect_send.js` once as a script in the page, waiting for its promise and taking the returned value. Do not rewrite it. It is the whole flow in one call: it finds Connect, opens the invite dialog, clicks **Send without a note**, and verifies the invite before returning. It handles both Connect placements:

1. Header link `Invite {Name} to connect` for this profile slug.
2. **More**, then **Connect** whose link contains this slug.

Verification is name-agnostic: it treats the profile as sent when a **Pending** / "withdraw invitation" control appears, polling up to about 8 seconds (LinkedIn is a slow single-page app), so a real send is not misread as a miss.

| `status` | Action |
|---|---|
| `pending` | Invite submitted (or already outstanding). Record as sent. |
| `already_connected` | Record as already. |
| `email_required` | Script already clicked **Dismiss**. Record as email. |
| `limit` | **Stop the whole run.** Record outcomes so far. |
| `login` | **Stop** and ask the user to sign in. |
| `no_connect` / `no_modal` | This one profile failed. Leave it queued, **move to the next lead.** Do not stop, no matter how many in a row. |

If you suspect a real send was missed (`no_modal` but the profile visibly shows **Pending**), run `connect_send.js` on that same profile once more: it returns `pending` without re-inviting.

## Record

Run the **Queue record command** setting, with the lead ids of each outcome in place of `ID,ID` (leave out a flag that has no ids).

`--sent` sets `pending` (dashboard **Request sent**) and bumps sent counters. Only ids that were still `queued` change, so repeating a batch is safe.

## Report

Counts only: sent, already connected, email-gated, failed-and-skipped (`no_connect`/`no_modal`), left queued, and the stop reason **only** if LinkedIn blocked (`limit`/`login`) or, for a `json` source, the weekly cap was reached. List the usernames that failed and were skipped so they can be retried. Do not paste the rest of the list.

When the source was `json`, name the sibling results file and tell the user to run `linkedinify import` on it on the instance that discovers for this login. Do not run that import.

## Telemetry

This skill records how its runs go, so slow or failing spots can be found later. Recording is off unless `toolkit telemetry status linkedin-send-queue` says it is enabled; while it is off every command below is a silent no-op, so always run them.

- When starting, run in the shell `RUN=$(toolkit telemetry start linkedin-send-queue --activation <command|description|rule:<rule-name>> [key=value ...])`. The activation says what brought the skill in: the user typed `/linkedin-send-queue`, its description matched, or a rule named it.
- At each meaningful boundary, `toolkit telemetry event "$RUN" <event> [key=value ...]`, with the shared event names: `step_started` and `step_finished` (`step=`, `status=done|blocked|failed|skipped`, `unit=` when the work has units), `delegated`, `asked_user`, `blocked` (`reason=` from the list below), `side_effect` (`kind=commit|push|comment|pr|issue|label|review`, `count=`), `verified` (`pass=`, `fail=`, `untested=`).
- **Event points for this skill.** `step_started` and `step_finished` with `step=setup`, `queue`, `sign-in`, `send`, or `record`; `asked_user` when the operator env file is unset and when the user must sign in; `blocked reason=sign-in-required` for a login or checkpoint wall and `blocked reason=other` for an invitation limit or restriction; one `verified pass=<invites sent> fail=<failed and skipped> untested=<left queued>` before finishing, with `already=<n>` and `gated=<n>` counts on the `send` step's `step_finished`; `side_effect kind=edit count=<leads recorded>` after each write-back to the queue. Record counts only: never a lead id, username, name, profile address, host alias, or anything read from the operator env file.
- Before the final report, `toolkit telemetry finish "$RUN" --status done|blocked|failed|skipped|cancelled [--reason <reason>]`. Reasons: `sign-in-required`, `human-decision`, `permission`, `auth`, `merge-conflict`, `ci-timeout`, `bot-timeout`, `tool-error`, `not-ready`, `cancelled`, `other`.
- Record facts about the run only: names, counts, statuses, durations, identifiers such as an issue number or commit SHA. Never record prompts, message or comment bodies, command output, file contents, credentials, tokens, browser or session data, or personal data. The command rejects keys that name such content.
- **Run journal.** `toolkit observability status linkedin-send-queue` shows the effective level: `disabled` (nothing is written), `metrics` (the compact events above), `journal` (metrics plus a local run journal with a start manifest, the event stream, per-step reports, an artifact index, and a finish record), or `evidence` (journal plus redacted evidence files). The same `start`, `event`, and `finish` commands feed every level, so nothing here changes with the level. At `journal` and above, also run `toolkit telemetry step-report "$RUN" step=<step> status=<done|blocked|failed|skipped> [unit=<unit>] [summary=<one or two sentences>] [active_s=<n>] [wait_s=<n>] [wait_kind=<ci|bot|human|deploy>] [reason=<reason>] [retries=<n>] [side_effects=<kind=count ...>] [pass=<n>] [fail=<n>] [untested=<n>] [evidence=<references>] [artifacts=<names>]` for each step report (a subagent's or a step's structured results), `toolkit telemetry artifact "$RUN" --kind <screenshot|log|report|table|diff|other> --path <file> [step=<step>] [unit=<unit>]` for each artifact (a reference only; a copy is made only with `--evidence --redacted` at the `evidence` level), and `--parent "$RUN"` on a child run's `telemetry start` for a delegated agent or step that records its own run. Pass `--pr <number> --pr-head <sha>` to `start` or `finish` when a pull request applies; leave them out otherwise, never invent one. A rule that brought this item in is recorded as the activation (`--activation rule:<rule-name>`); rules record nothing themselves. Every gate records its class: `asked_user ... gate=<class>` and `answered ... gate=<class> decision=<category>` when it asks, `decided gate=<class>` when the policy decides, `parked gate=<class>` when it parks; add `--unattended` to `start` when the run was started unattended, and `--activation schedule` or `agent` when a routine or another agent started it.
