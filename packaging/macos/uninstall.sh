#!/bin/bash
# Removes zotion's program, background service and shortcut script.
# Your settings (~/.config/zotion) are kept; delete that folder to remove your keys too.
DEST="${ZOTION_HOME:-$HOME/Library/Application Support/zotion}"
if [ -x "$DEST/zotion" ] && [ -z "${ZOTION_SKIP_SERVICE:-}" ]; then
  "$DEST/zotion" uninstall-service >/dev/null 2>&1 || true
fi
rm -rf "$DEST"
rm -f "$HOME/.local/bin/zotion" "$HOME/.local/bin/zotion-cite"
echo "zotion was removed. Your settings are still in ~/.config/zotion."
