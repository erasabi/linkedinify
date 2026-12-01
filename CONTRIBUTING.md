# Contributing

## Setup

Follow [docs/guide/getting-started.md](docs/guide/getting-started.md). For a code change, install the dev extra:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

## What belongs in a change

- Keep personal setup in `~/.config/linkedinify/`. Do not commit a home config, a LinkedIn session, a lead export, or a password.
- When behavior, paths, commands, flags, timers, or install steps change, update the matching page under [docs/guide/](docs/guide/) or [docs/operations/](docs/operations/) in the same change.
- Leave the send daemon disabled. Invites stay manual.

## Pull requests

Open a pull request against `main` with a short explanation of why the change is needed. The test command above should pass.
