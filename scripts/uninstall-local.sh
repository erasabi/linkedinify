#!/usr/bin/env bash
# Remove the laptop install (wrapper, XDG config, local DB). Keeps the git
# clone and ~/.linkedin-mcp login so priorities init can guess from profile.
set -eu

XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF_DIR="$XDG_CONFIG_HOME/linkedinify"
DATA_DIR="$XDG_DATA_HOME/linkedinify"
BIN="$HOME/.local/bin/linkedinify"
if [ "$(uname -s)" = "Darwin" ]; then
  for label in com.linkedinify.catchup com.linkedinify.dashboard; do
    launchctl bootout "gui/$(id -u)/$label" >/dev/null 2>&1 || true
    rm -f "$HOME/Library/LaunchAgents/$label.plist"
  done
fi

rm -f "$BIN"
rm -rf "$CONF_DIR" "$DATA_DIR"
echo "Removed $BIN, $CONF_DIR, $DATA_DIR"
echo "LinkedIn session (~/.linkedin-mcp) was left in place."
echo "Reinstall: scripts/install-local.sh then linkedinify priorities init"
