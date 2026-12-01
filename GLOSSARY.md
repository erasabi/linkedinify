# linkedinify

Discover and score recruiter leads on one LinkedIn login, then hand a queue to a person who sends blank invites.

## Language

**Identity**:
One LinkedIn login. At most one **Instance** discovers for an **Identity** at a time.
_Avoid_: account, profile, agent

**Instance**:
One copy of the queue database, its config, and its browser session for an **Identity**.
_Avoid_: agent, install, host

**Queue snapshot**:
A file of who is still queued, plus the weekly invite budget, for a send handoff. It is not the whole **Instance**.
_Avoid_: export, dump

**Full snapshot**:
A file that can rebuild an **Instance** (backup or cutover). It is not the file a send handoff uses.
_Avoid_: backup, database dump

**Catch-up**:
A discover (and, when invites are outstanding, a reconcile) that runs only while the machine is awake.
_Avoid_: timer, daemon, cron

**Request sent**:
An invite that was submitted and is not yet accepted. Stored as pending.
_Avoid_: connected, sent
