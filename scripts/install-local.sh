#!/usr/bin/env bash
# Create a venv, install the package, then run linkedinify init.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

py=""
for candidate in python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    py="$candidate"
    break
  fi
done
if [ -z "$py" ]; then
  echo "Python 3.11+ is required." >&2
  echo "macOS: brew install python@3.12" >&2
  echo "Ubuntu: sudo apt install python3.12 python3.12-venv" >&2
  exit 1
fi
ver="$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
major="${ver%%.*}"
minor="${ver#*.}"
if [ "$major" -lt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -lt 11 ]; }; then
  echo "Python $ver is too old; need 3.11+." >&2
  exit 1
fi
if ! "$py" -c 'import venv' >/dev/null 2>&1; then
  echo "python3-venv is missing. Ubuntu: sudo apt install python3-venv" >&2
  exit 1
fi

"$py" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install -e "$ROOT"
"$ROOT/.venv/bin/linkedinify" init
echo "Installed. Add \$HOME/.local/bin to PATH if needed."
echo "Next: UV_HTTP_TIMEOUT=300 uvx mcp-server-linkedin@latest --login"
echo "Then: linkedinify priorities init"
