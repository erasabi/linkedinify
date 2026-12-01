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

## Start here

| | |
|---|---|
| First install | [docs/getting-started.md](docs/getting-started.md) |
| Day-to-day commands | [docs/usage.md](docs/usage.md) |
| What the app does | [docs/features.md](docs/features.md) |

An agent in this repo can run that first install by following [`.skillshare/skills/linkedinify-setup/SKILL.md`](.skillshare/skills/linkedinify-setup/SKILL.md). You still complete LinkedIn login yourself. Captcha and 2FA need a person.

## More detail

| Topic | Doc |
|---|---|
| Session login | [docs/mcp-session.md](docs/mcp-session.md) |
| Caps and account risk | [docs/limits-and-risk.md](docs/limits-and-risk.md) |
| Services, paths, timers, failures | [00_docs/README.md](00_docs/README.md) |
