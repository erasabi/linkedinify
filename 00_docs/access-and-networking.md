# Access and networking

The dashboard listens on loopback. The default is `127.0.0.1:8766` (`dashboard.host` and `dashboard.port` in the home config).

| Role | Binding |
|------|---------|
| CLI | The same OS user that owns `~/.linkedin-mcp/` |
| Dashboard | Loopback only, unless you set `DASHBOARD_HOST` for a trusted network. Do not publish it on the public internet. |
| LinkedIn | Outbound HTTPS from the machine that runs the CLI |

Login needs a display so Chromium can show captcha and 2FA. Do not expose the MCP browser on a public port.
