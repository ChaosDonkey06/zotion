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
LOG="${ZOTION_CITE_LOG:-$HOME/Library/Logs/zotion-cite.log}"

mkdir -p "$(dirname "$LOG")" 2>/dev/null
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG" 2>/dev/null; }
say() { "$OSASCRIPT" -e "display notification \"$1\" with title \"zotion\"" >/dev/null 2>&1; }

# Puts a citation on the clipboard twice: formatted with links, and as plain text.
CLIPJS='ObjC.import("AppKit");
function run(argv) {
  var pb = $.NSPasteboard.generalPasteboard;
  pb.clearContents;
  pb.setStringForType($(argv[0]), $.NSPasteboardTypeHTML);
  pb.setStringForType($(argv[1]), $.NSPasteboardTypeString);
  return "ok";
}'

ZOTERO_ID="org.zotero.zotero"

# Which app is in front, by bundle id. NSWorkspace answers from anywhere, Shortcuts
# included, with no permission; lsappinfo is the fallback.
frontapp() {
  b=$("$OSASCRIPT" -l JavaScript -e 'ObjC.import("AppKit");
var a = $.NSWorkspace.sharedWorkspace.frontmostApplication;
a.isNil() ? "" : ObjC.unwrap(a.bundleIdentifier)' 2>/dev/null)
  if [ -z "$b" ]; then
    b=$(lsappinfo info -only bundleid "$(lsappinfo front 2>/dev/null)" 2>/dev/null |
        sed -n 's/.*"CFBundleIdentifier" *= *"\([^"]*\)".*/\1/p')
  fi
  printf '%s' "$b"
}

# Hide Zotero: macOS then brings back the app you were using before it.
hide_zotero() {
  "$OSASCRIPT" -l JavaScript -e 'ObjC.import("AppKit");
var apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier("org.zotero.zotero");
for (var i = 0; i < apps.count; i++) { apps.objectAtIndex(i).hide; }
"hidden"' >/dev/null 2>&1
}

# Get back to the app you were typing in, and make sure it's in front before pasting.
back() {
  if [ -n "$front" ] && [ "$front" != "$ZOTERO_ID" ]; then
    open -b "$front" 2>/dev/null
  else
    hide_zotero
  fi
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    now=$(frontapp)
    if [ -n "$front" ] && [ "$now" = "$front" ]; then return 0; fi
    if [ -z "$front" ] && [ -n "$now" ] && [ "$now" != "$ZOTERO_ID" ]; then front=$now; return 0; fi
    sleep 0.1
  done
  if [ -z "$(frontapp)" ]; then          # macOS won't say which app is in front: Zotero is hidden, paste anyway
    log "front app unknown; Zotero hidden, pasting into whatever is in front"
    front="(unknown)"
    return 0
  fi
  log "could not get back to ${front:-your app} (in front now: $(frontapp))"
  return 1
}

# One citation per key press. Shortcuts sometimes runs a shortcut twice for one
# press (the second run starts as the first finishes): ignore a run that starts
# while another is going, or within a second of the last paste.
STATE="$(dirname "$LOG")"
LOCK="$STATE/zotion-cite.lock"
LAST="$STATE/zotion-cite.last"
if [ -d "$LOCK" ] && [ -n "$(find "$LOCK" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
  rmdir "$LOCK" 2>/dev/null           # left over from a run that crashed
fi
if ! mkdir "$LOCK" 2>/dev/null; then
  log "ignored: another citation is in progress"
  exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
if [ -f "$LAST" ] && [ $(( $(date +%s) - $(cat "$LAST" 2>/dev/null || echo 0) )) -le 1 ]; then
  log "ignored: repeated trigger right after the last citation"
  exit 0
fi

front=$(frontapp)
log "start: in front is '${front:-unknown}'"

if [ "$(curl -s -m 2 "$CAYW?probe=1")" != "ready" ]; then
  log "Zotero / Better BibTeX not answering at $CAYW"
  say "Open Zotero (with Better BibTeX) to insert citations."
  exit 1
fi

picked=$(curl -s "$CAYW?format=pandoc&brackets=1&minimize=1")
log "picked: '${picked}'"
if [ -z "$picked" ]; then        # picker closed without choosing anything
  date +%s > "$LAST" 2>/dev/null
  back
  exit 0
fi

html=$(curl -s -f -m 2 --get --data-urlencode "cite=$picked" "$ZOTION/cite.html")
text=$(curl -s -f -m 2 --get --data-urlencode "cite=$picked" "$ZOTION/cite.txt")
if [ -n "$html" ] && [ -n "$text" ]; then
  # Put both kinds on the clipboard: formatted with links (Notion, Docs, Mail) and
  # plain text (everything else). AppKit through osascript's JavaScript; no Python.
  if out=$("$OSASCRIPT" -l JavaScript -e "$CLIPJS" "$html" "$text" 2>&1); then
    log "clipboard: $text"
  else
    printf '%s' "$text" | pbcopy
    log "clipboard: formatted copy failed ($out), copied plain text $text"
  fi
else
  printf '%s' "$picked" | pbcopy  # zotion not running: paste [@key] and let it format later
  log "clipboard: zotion service not answering at $ZOTION, pasting $picked as text"
fi

if back; then
  sleep 0.1
  if "$OSASCRIPT" -e 'tell application "System Events" to keystroke "v" using command down' >/dev/null 2>>"$LOG"; then
    log "pasted into $front"
  else
    # macOS hasn't allowed this script to press keys: the citation is on the clipboard anyway
    log "paste blocked by macOS (Accessibility permission for osascript)"
    say "Citation copied: press Command-V. To paste automatically, allow osascript in System Settings > Privacy & Security > Accessibility."
  fi
else
  say "Citation copied: click where it goes and press Command-V."
fi
date +%s > "$LAST" 2>/dev/null
curl -s -m 1 "$ZOTION/poke" >/dev/null 2>&1 &
exit 0
