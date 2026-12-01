# linkedinify

linkedinify discovers recruiting contacts on free LinkedIn, scores them, and queues them so you can send connection requests yourself. One install serves one LinkedIn person. The tool shipped today is **network-manager**. Later tools plug into the same CLI and dashboard.

Browser and session work goes through [stickerdaniel/linkedin-mcp-server](https://github.com/stickerdaniel/linkedin-mcp-server). Scoring, the queue, and the SQLite audit trail stay in this app. When LinkedIn rate-limits or logs the session out, discover falls back to public web search.

```
priorities + seeds          discover (session search, else public search)
        ↓
   scorer A/B/C + home metro
        ↓
   SQLite leads (queued)
        ↓
   you invite on LinkedIn → queue apply --sent
```

## Guide

| | |
|---|---|
| First install | [docs/guide/getting-started.md](docs/guide/getting-started.md) |
| Day-to-day commands | [docs/guide/usage.md](docs/guide/usage.md) |
| What the app does | [docs/guide/features.md](docs/guide/features.md) |
| Session login | [docs/guide/mcp-session.md](docs/guide/mcp-session.md) |
| Caps and account risk | [docs/guide/limits-and-risk.md](docs/guide/limits-and-risk.md) |

An agent in this repo can run that first install by following [`.skillshare/skills/linkedinify-setup/SKILL.md`](.skillshare/skills/linkedinify-setup/SKILL.md). You still complete LinkedIn login yourself. Captcha and 2FA need a person.

## Operations

Services, paths, timers, and failures: [docs/operations/README.md](docs/operations/README.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues through the process in [SECURITY.md](SECURITY.md). Do not open a public issue for a vulnerability, and do not include a LinkedIn session or password.

## License

[MIT](LICENSE). Copyright (c) 2026 Elan Rasabi.
