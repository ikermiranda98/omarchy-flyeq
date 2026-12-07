#!/usr/bin/env bash
# Install or update FlyEQ for Omarchy and add its app-launcher entry.
# Safe to run again: a git-managed plugin is updated, the .desktop file and
# icon are rewritten, and the bar widget is enabled when needed.
set -euo pipefail

REPO_URL="${FLYEQ_REPO:-https://github.com/ikermiranda98/omarchy-flyeq.git}"
PLUGIN_ID="iker.flyeq"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
TARGET="$CONFIG_HOME/omarchy/plugins/$PLUGIN_ID"

say() { printf '  %s\n' "$*"; }
fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

command -v omarchy >/dev/null 2>&1 ||
  fail "Omarchy is required (the omarchy command was not found)."
command -v jq >/dev/null 2>&1 || fail "jq is required."
command -v python3 >/dev/null 2>&1 || fail "python3 is required."

is_flyeq() {
  [[ -f "$1/manifest.json" ]] &&
    jq -e --arg id "$PLUGIN_ID" '.id == $id' "$1/manifest.json" >/dev/null 2>&1
}

if is_flyeq "$TARGET"; then
  if [[ -d "$TARGET/.git" ]]; then
    say "Updating $PLUGIN_ID from $REPO_URL"
    if ! omarchy plugin update "$PLUGIN_ID" --yes; then
      say "warning: could not update (local changes?); keeping the installed copy"
    fi
  else
    say "Using the existing copy at $TARGET (not a git checkout, so not updating)"
  fi
else
  if [[ -e "$TARGET" ]]; then
    fail "$TARGET exists but is not the FlyEQ plugin; move it away first."
  fi
  say "Installing $PLUGIN_ID from $REPO_URL"
  omarchy plugin add "$REPO_URL" --enable --yes
fi

# `plugin add --enable` usually enables it; this also fixes an existing install
# that was disabled, or a plugin that was added without --enable.
if ! omarchy plugin list --json | jq -e --arg id "$PLUGIN_ID" \
  'any(.[]; .id == $id and .enabled == true)' >/dev/null 2>&1; then
  say "Enabling $PLUGIN_ID"
  omarchy plugin enable "$PLUGIN_ID" --section right
fi

# The launcher entry is only a shortcut: it sends the same IPC call the bar
# widget already exposes. FlyEQ itself stays a bar widget, not a second process.
install -d "$DATA_HOME/applications" "$DATA_HOME/icons/hicolor/scalable/apps"
install -m 0644 "$TARGET/packaging/$PLUGIN_ID.desktop" \
  "$DATA_HOME/applications/$PLUGIN_ID.desktop"
install -m 0644 "$TARGET/packaging/$PLUGIN_ID.svg" \
  "$DATA_HOME/icons/hicolor/scalable/apps/$PLUGIN_ID.svg"

command -v update-desktop-database >/dev/null 2>&1 &&
  update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 &&
  gtk-update-icon-cache -q -t -f "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true

say "Installed. Look for FlyEQ in the app launcher, or run:"
say "  omarchy-shell $PLUGIN_ID toggle"
