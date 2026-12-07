#!/usr/bin/env bash
# Install, update or remove FlyEQ for Omarchy and its app-launcher entries.
#
#   ./install.sh              install/update and add the launcher entries
#   ./install.sh --uninstall  remove the plugin, entries and icons
#   ./install.sh --yes        do not ask before uninstalling
#
# Safe to run again: a git-managed plugin is updated, the .desktop files and
# icon are rewritten, and the bar widget is enabled when needed.
set -euo pipefail

REPO_URL="${FLYEQ_REPO:-https://github.com/ikermiranda98/omarchy-flyeq.git}"
PLUGIN_ID="iker.flyeq"
CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
TARGET="$CONFIG_HOME/omarchy/plugins/$PLUGIN_ID"
UNINSTALL=0
ASSUME_YES=0

for arg in "$@"; do
  case "$arg" in
    --uninstall|remove) UNINSTALL=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --help|-h)
      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) printf 'install.sh: unknown option %s\n' "$arg" >&2; exit 2 ;;
  esac
done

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

remove_entry() {
  rm -f "$DATA_HOME/applications/$PLUGIN_ID.desktop" \
        "$DATA_HOME/applications/$PLUGIN_ID.demo.desktop" \
        "$DATA_HOME/icons/hicolor/scalable/apps/$PLUGIN_ID.svg"
}

refresh_desktop() {
  command -v update-desktop-database >/dev/null 2>&1 &&
    update-desktop-database "$DATA_HOME/applications" >/dev/null 2>&1 || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 &&
    gtk-update-icon-cache -q -t -f "$DATA_HOME/icons/hicolor" >/dev/null 2>&1 || true
}

if (( UNINSTALL )); then
  if (( ! ASSUME_YES )); then
    printf 'Remove FlyEQ, its launcher entries and its icon? [y/N] '
    read -r answer || answer=""
    [[ "$answer" =~ ^[Yy]$ ]] || { say "Cancelled."; exit 0; }
  fi
  if omarchy plugin list --json | jq -e --arg id "$PLUGIN_ID" \
    'any(.[]; .id == $id)' >/dev/null 2>&1; then
    say "Removing $PLUGIN_ID"
    omarchy plugin remove "$PLUGIN_ID" --yes || true
  fi
  remove_entry
  refresh_desktop
  say "Removed. Your profiles in $CONFIG_HOME/flyeq were kept."
  exit 0
fi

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

# The launcher entries are only shortcuts: they send the same IPC calls the bar
# widget already exposes. FlyEQ itself stays a bar widget, not a second process.
install -d "$DATA_HOME/applications" "$DATA_HOME/icons/hicolor/scalable/apps"
install -m 0644 "$TARGET/packaging/$PLUGIN_ID.desktop" \
  "$DATA_HOME/applications/$PLUGIN_ID.desktop"
install -m 0644 "$TARGET/packaging/$PLUGIN_ID.demo.desktop" \
  "$DATA_HOME/applications/$PLUGIN_ID.demo.desktop"
install -m 0644 "$TARGET/packaging/$PLUGIN_ID.svg" \
  "$DATA_HOME/icons/hicolor/scalable/apps/$PLUGIN_ID.svg"
refresh_desktop

VERSION=$(jq -r '.version // "unknown"' "$TARGET/manifest.json")
say "Installed FlyEQ $VERSION. Look for FlyEQ in the app launcher, or run:"
say "  omarchy-shell $PLUGIN_ID toggle"
say "  omarchy-shell $PLUGIN_ID demo     # fake data, no Bluetooth"
