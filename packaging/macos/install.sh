#!/bin/bash
# Installs zotion from the bundled app into your home folder. No admin password needed.
# "Install zotion.app" runs this; it also works from Terminal:
#   ZOTERO_API_KEY=... ZOTERO_LIBRARY_ID=... NOTION_TOKEN=... ./install.sh <folder with the zotion program>
#
# Exit codes: 0 done, 3 no settings yet and no keys given, 4 installed but a check failed.
set -euo pipefail

SRC="${1:?usage: install.sh <folder with the zotion program>}"
DEST="${ZOTION_HOME:-$HOME/Library/Application Support/zotion}"
BIN="$HOME/.local/bin"
CONF="$HOME/.config/zotion/config.toml"
LOG="$HOME/Library/Logs/zotion-install.log"
mkdir -p "$(dirname "$LOG")"
exec 3>>"$LOG"
say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >&3; echo "$*"; }
fail() { say "$*"; echo "$*" >&2; }

say "Installing zotion into $DEST"

# stop the service of an earlier install before its files are replaced
if [ -z "${ZOTION_SKIP_SERVICE:-}" ] && [ -x "$DEST/zotion" ]; then
  "$DEST/zotion" uninstall-service >&3 2>&1 || true
fi
rm -rf "$DEST.new"
mkdir -p "$(dirname "$DEST")"
cp -R "$SRC" "$DEST.new"
xattr -dr com.apple.quarantine "$DEST.new" 2>/dev/null || true
rm -rf "$DEST"
mv "$DEST.new" "$DEST"
mkdir -p "$BIN"
ln -sf "$DEST/zotion" "$BIN/zotion"

# make `zotion` available in Terminal
if ! grep -qs 'zotion: ~/.local/bin' "$HOME/.zprofile"; then
  printf '\n# zotion: ~/.local/bin on PATH\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$HOME/.zprofile"
  say "Added ~/.local/bin to your PATH in ~/.zprofile"
fi

toml() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
if [ -f "$CONF" ]; then
  say "Keeping your settings in $CONF"
elif [ -n "${ZOTERO_API_KEY:-}" ] && [ -n "${ZOTERO_LIBRARY_ID:-}" ]; then
  mkdir -p "$(dirname "$CONF")"
  ( umask 077
    cat > "$CONF" <<TOML
# zotion settings: all options are in zotion.example.toml on GitHub
zotero_api_key      = "$(toml "$ZOTERO_API_KEY")"
zotero_library_id   = "$(toml "$ZOTERO_LIBRARY_ID")"
zotero_library_type = "user"
notion_token        = "$(toml "${NOTION_TOKEN:-}")"
style               = "apa"
references_list     = "numbered"
better_bibtex       = true
watch_pages         = []
TOML
  )
  chmod 600 "$CONF"
  say "Saved your keys in $CONF (readable only by you)"
else
  fail "No settings yet: give ZOTERO_API_KEY, ZOTERO_LIBRARY_ID and NOTION_TOKEN."
  exit 3
fi

if [ -z "${ZOTION_SKIP_CHECK:-}" ]; then
  if ! out=$("$DEST/zotion" check 2>&1); then
    echo "$out" >&3
    fail "$out"
    exit 4
  fi
  say "$out"
fi

if [ -z "${ZOTION_SKIP_SERVICE:-}" ]; then
  "$DEST/zotion" install-service >&3 2>&1
  say "Live mode is running (starts at every login)"
fi
"$DEST/zotion" install-hotkey >&3 2>&1 || true
say "Citation shortcut script: ~/.local/bin/zotion-cite"
say "Done."
