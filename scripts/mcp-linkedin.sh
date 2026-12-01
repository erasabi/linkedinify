#!/usr/bin/env bash
# Drive linkedin-mcp-server. On a display-less host, wrap Chromium in Xvfb
# so headed "foreign runtime" / login-bridge launches still work.
#
# MCP speaks JSON-RPC on stdout — never run `uvx` here (install noise breaks the client).
# One process at a time: send and discover share the same browser profile.
set -euo pipefail
export PATH="${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin:${PATH}"
export AUTO_IMPORT_FROM_BROWSER="${AUTO_IMPORT_FROM_BROWSER:-false}"
export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-300}"
export UV_NO_PROGRESS="${UV_NO_PROGRESS:-1}"
export HEADLESS="${HEADLESS:-true}"
export LOG_LEVEL="${LOG_LEVEL:-ERROR}"
export LINKEDIN_EXPERIMENTAL_PERSIST_DERIVED_SESSION="${LINKEDIN_EXPERIMENTAL_PERSIST_DERIVED_SESSION:-true}"
# FastMCP 4.2 prints its Rich banner on stdout unless this is set. That
# banner is not JSON-RPC, so discover records an empty search.
export FASTMCP_SHOW_SERVER_BANNER="${FASTMCP_SHOW_SERVER_BANNER:-false}"
export FASTMCP_LOG_LEVEL="${FASTMCP_LOG_LEVEL:-ERROR}"

# 4.30.0 prints a FastMCP Rich banner on stdout and breaks JSON-RPC
# (discover then records discovered=0). 4.28.0 keeps the banner on stderr.
MCP_PACKAGE="${MCP_SERVER_PACKAGE:-mcp-server-linkedin}"
MCP_VERSION="${MCP_SERVER_VERSION:-4.28.0}"
LOCK_DIR="${HOME}/.linkedin-mcp"
LOCK_FILE="${LOCK_DIR}/stdio.lock"
LOCK_WAIT="${MCP_LOCK_WAIT_SECONDS:-900}"

mkdir -p "${LOCK_DIR}"
exec 200>"${LOCK_FILE}"
if ! flock -w "${LOCK_WAIT}" 200; then
  echo "linkedin-mcp: timed out waiting for browser session lock (${LOCK_WAIT}s)" >&2
  exit 2
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "linkedin-mcp: uv not found; install uv or preinstall ${MCP_PACKAGE}==${MCP_VERSION}" >&2
  exit 1
fi
installed="$(uv tool list 2>/dev/null | awk '/^mcp-server-linkedin v/ { sub(/^v/, "", $2); print $2; exit }')"
if [[ "${installed}" != "${MCP_VERSION}" ]]; then
  # Install logs must not go to stdout (MCP JSON-RPC).
  uv tool install "${MCP_PACKAGE}==${MCP_VERSION}" --force >&2
fi

MCP_BIN="$(command -v mcp-server-linkedin)"
# INFO lines from FastMCP are Rich text on stdout and break JSON-RPC.
MCP_ARGS=(--no-auto-import --log-level "${LOG_LEVEL:-ERROR}" "$@")

if [[ -z "${DISPLAY:-}" ]] && command -v xvfb-run >/dev/null 2>&1; then
  exec xvfb-run -a -s "-screen 0 1280x720x24" "${MCP_BIN}" "${MCP_ARGS[@]}"
fi
exec "${MCP_BIN}" "${MCP_ARGS[@]}"
