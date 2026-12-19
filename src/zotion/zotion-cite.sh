#!/bin/bash
# zotion-cite: insert a formatted citation at the cursor, instantly, in any app.
#
# Opens Zotero's citation picker (Better BibTeX "Cite as you Write"), then pastes
# the formatted citation, e.g. (Garcia-Carreras et al., 2022), as a link. The link
# carries the paper's Zotero key, so zotion adds it to the page's References.
# No Python here: bash, curl and AppleScript. Bind it to a keyboard shortcut
# (see the README, "Instant citations").
#
# If the zotion service isn't running, it pastes [@key] instead, which zotion
# formats the next time it runs.

CAYW="${ZOTION_CAYW:-http://127.0.0.1:23119/better-bibtex/cayw}"
ZOTION="${ZOTION_URL:-http://127.0.0.1:23120}"
OSASCRIPT="${ZOTION_OSASCRIPT:-osascript}"

say() { "$OSASCRIPT" -e "display notification \"$1\" with title \"zotion\"" >/dev/null 2>&1; }

# the app you're typing in, so we can return to it after the picker
front=$("$OSASCRIPT" -e 'tell application "System Events" to get bundle identifier of first application process whose frontmost is true' 2>/dev/null)
back() { [ -n "$front" ] && "$OSASCRIPT" -e "tell application id \"$front\" to activate" >/dev/null 2>&1; }

if [ "$(curl -s -m 2 "$CAYW?probe=1")" != "ready" ]; then
  say "Open Zotero (with Better BibTeX) to insert citations."
  exit 1
fi

picked=$(curl -s "$CAYW?format=pandoc&brackets=1&minimize=1")
if [ -z "$picked" ]; then        # picker closed without choosing anything
  back
  exit 0
fi

html=$(curl -s -f -m 2 --get --data-urlencode "cite=$picked" "$ZOTION/cite.html")
if [ -n "$html" ]; then
  hex=$(printf '%s' "<meta charset=\"utf-8\">$html" | od -An -v -tx1 | tr -d ' \n')
  lq=$(printf '\302\253'); rq=$(printf '\302\273')   # AppleScript's chevrons, kept out of this file
  "$OSASCRIPT" -e "set the clipboard to ${lq}data HTML$hex${rq}" >/dev/null
else
  printf '%s' "$picked" | pbcopy  # zotion not running: paste [@key] and let it format later
fi

back
sleep 0.15
if ! "$OSASCRIPT" -e 'tell application "System Events" to keystroke "v" using command down' >/dev/null 2>&1; then
  # macOS hasn't allowed this script to press keys: the citation is on the clipboard anyway
  say "Citation copied: press Command-V. To paste automatically, allow osascript in System Settings > Privacy & Security > Accessibility."
fi
curl -s -m 1 "$ZOTION/poke" >/dev/null 2>&1 &
exit 0
