# Changelog

All notable changes to zotion. Versions follow [semantic versioning](https://semver.org/);
the format is based on [Keep a Changelog](https://keepachangelog.com/).

To update: `pip install --upgrade git+https://github.com/ChaosDonkey06/zotion`, then
`zotion uninstall-service && zotion install-service` and `zotion install-hotkey`.

## [0.9.0] - 2026-12-25

### Added
- **`zotion word <page>`: export a Notion page to Word with live Zotero citations.**
  Formatted citations are turned back into `[@citekey]` (several papers, page numbers,
  prefixes, author left out, narrative "Smith (2020)", and citations formatted by older
  versions), zotion's References list is left out, and pandoc with Better BibTeX's
  zotero.lua filter writes a .docx whose citations Zotero's Word plugin can refresh and
  build a bibliography from. Headings, lists, formatting, equations and tables come
  along. Needs pandoc and Zotero open with Better BibTeX.

## [0.8.1] - 2026-12-24

### Changed
- The .dmg is built when a release is published on GitHub and attached to it a few
  minutes later; its version number comes from the release tag.
- README: "works with Zotero 7" badge, Sponsor button and how to release a new version.

## [0.8.0] - 2026-12-22

### Added
- **Mac installer (.dmg).** Open it and double-click "Install zotion": it installs zotion
  with its own Python (no conda or pip needed), asks for your Zotero key, Zotero userID
  and Notion secret, checks them, starts live mode and installs the citation-shortcut
  script. Running a newer installer updates zotion and keeps your settings. "Uninstall
  zotion" removes it (your settings stay in `~/.config/zotion`). Each release on GitHub
  carries the .dmg, built and tested automatically on a Mac. Apple silicon Macs.
- `zotion check`: checks that zotion can reach Zotero, Notion and Better BibTeX, and
  whether live mode is running, in plain words.
- `zotion --version`.

## [0.7.7] - 2026-12-21

### Fixed
- **References were duplicated on every check (introduced in 0.7.6).** zotion marked its
  entries with a link on an invisible character, and Notion doesn't keep those, so zotion
  stopped recognising its own entries and added the list again each time. Entries are now
  marked with a link on visible text: the entry's own DOI or URL (which still opens that
  address), or a small ↗ at the end. Existing duplicated lists are cleaned up on the next
  run, by recognising entries whose text is exactly one of your library's references;
  your own notes and subpages are still never touched.
- Citations with several papers, like (A, 2020; B, 2021), now link each paper separately.
  Before, the extra papers relied on the same invisible links and could drop out of
  References. Citations formatted by older versions are read back from their text, so
  both papers stay listed.
- The References list no longer gets rewritten on every check when nothing changed.

### Tests
- The simulated Notion now drops invisible-only text like the real one, so this kind of
  bug is caught before release.

## [0.7.6] - 2026-12-21

### Fixed
- **zotion could move pages to Trash.** A new subpage added at the bottom of a page lands
  under the References heading, and zotion removed anything there that wasn't a reference
  entry, which for a subpage means sending it to Trash. Text you typed below References
  was removed the same way. Now zotion only edits or removes the References entries it
  wrote itself (each carries a hidden link to its paper); your subpages, databases and
  text are never touched.
- As a second guard, zotion refuses to delete any page, database, synced block, table,
  column layout, or block with content nested inside it.

### Added
- Every block zotion deletes is logged in `~/Library/Logs/zotion.log`.

## [0.7.5] - 2026-12-19

### Fixed
- The citation shortcut opens Zotero's search only once per key press. A second trigger
  that arrives while a citation is in progress, or within a second of the last one, is
  ignored (Shortcuts can fire a shortcut twice for one press).

## [0.7.4] - 2026-12-19

### Fixed
- Citations from the shortcut now land in Notion when it's run from Shortcuts. The app
  you were in is found through macOS's NSWorkspace, which works there without extra
  permissions. If it still can't be found, Zotero is hidden after the pick so macOS
  returns to your app before pasting.

## [0.7.3] - 2026-12-19

### Fixed
- The citation is copied both formatted with its link (for Notion) and as plain text
  (for `pbpaste`, Terminal and other apps). Before, plain-text apps saw an empty clipboard.

### Added
- `zotion install-hotkey` warns if the background service isn't running the current version.
- Tests that run the clipboard code on real macOS.

## [0.7.2] - 2026-12-19

### Fixed
- After the Zotero picker closes, the shortcut returns to the app you were in and waits
  until it's in front before pasting, so the paste can't land in Zotero.

### Added
- Every step of the shortcut is logged in `~/Library/Logs/zotion-cite.log`.

## [0.7.1] - 2026-12-19

### Changed
- If macOS doesn't allow automatic pasting, the citation stays on the clipboard and a
  notification says to press ⌘V, instead of an error.
- Setup instructions name the permission that's needed: `/usr/bin/osascript` under
  Privacy & Security → Accessibility.

## [0.7.0] - 2026-12-19

### Added
- **Instant citations with a keyboard shortcut**, like Zotero's Word plugin: press the
  shortcut in Notion, pick papers in Zotero's citation search bar, press Enter, and the
  formatted, linked citation is pasted at your cursor. References update a second or two
  later. Set up with `zotion install-hotkey` and the Shortcuts app.
- The shortcut is a shell script (curl and AppleScript) using Better BibTeX's
  Cite-as-you-Write picker; the running service formats citations from the library it
  holds in memory, through a local address on your Mac only (127.0.0.1:23120).

### Fixed
- The shortcut script is plain ASCII and always copied as UTF-8, so it isn't mangled on
  Macs whose default text encoding isn't UTF-8.

## [0.6.0] - 2026-12-19

### Added
- **Better BibTeX keys.** They live only in the Zotero app, so zotion reads them from it
  while Zotero is open and remembers them for when it's closed. `zotion find` shows them
  and `[@key]` accepts them, so Better BibTeX's ⌘⇧C quick copy can be pasted straight
  into Notion. Pinned keys, Zotero's Citation Key field and item keys still work.
- `better_bibtex` setting to turn this off.

## [0.5.0] - 2026-12-19

### Changed
- Pages edited in the last 12 hours get a quick check every few seconds, so returning to
  one is noticed within about 5 seconds instead of waiting on Notion's search (5-20 s).
- `zotion find` searches the local copy of your library: instant, and it matches the same
  way as `[?words]`, ignoring accents.

## [0.4.0] - 2026-12-19

### Changed
- Much faster live mode. Adding a citation went from about 29 Notion calls (around 15 s)
  to about 8 (around 2 s):
  - The References section is edited in place: adding a paper inserts one entry instead
    of rewriting the list.
  - Nested blocks (toggles, columns, callouts) are read in parallel.
  - A rate limiter replaces the fixed pause between Notion calls.
  - The Zotero library refreshes in the background.
- Pages you're editing are checked every second, and a paragraph is formatted after 2
  seconds without typing.

## [0.3.0] - 2026-12-19

### Changed
- Live mode formats a citation within seconds instead of about a minute: pages you're
  editing are re-read often, and a paragraph is formatted once its text stops changing.
- `--fast`, `--quiet`, `--interval` and `--hot-minutes` settings for `watch`;
  `install-service` passes on `--fast` and `--quiet`.

## [0.2.1] - 2026-12-19

### Changed
- The References section is a numbered list (1. 2. 3.). Set
  `references_list = "bulleted"` or `"plain"` to change it. Existing sections switch on
  the next run.

## [0.2.0] - 2026-12-19

### Added
- **Search citations with `[?words]`.** One match becomes the citation; several matches
  give a checklist under the sentence to tick; no match leaves the text as typed and sends
  a notification. Page numbers go after a comma: `[?pascual cholera, p. 3]`.

## [0.1.0] - 2026-12-19

### Added
- `zotion cite <page>`: turns `[@citekey]` placeholders in a Notion page into formatted
  citations (any CSL style, APA by default) and builds a References section.
  Pandoc-style syntax: several keys, page numbers, prefixes, author suppressed, narrative.
- `zotion watch` and `zotion install-service`: live mode as a macOS background service.
- `zotion setup` and `zotion sync`: mirror Zotero items into a Notion database.
- `zotion find`: look up citekeys.
- Offline test suite and GitHub Actions on macOS and Linux, Python 3.11-3.13.

[0.9.0]: https://github.com/ChaosDonkey06/zotion/releases/tag/v0.9.0
[0.8.1]: https://github.com/ChaosDonkey06/zotion/releases/tag/v0.8.1
[0.8.0]: https://github.com/ChaosDonkey06/zotion/releases/tag/v0.8.0
[0.7.7]: https://github.com/ChaosDonkey06/zotion/commit/7b57835
[0.7.6]: https://github.com/ChaosDonkey06/zotion/commit/1105c7f
[0.7.5]: https://github.com/ChaosDonkey06/zotion/commit/6dce2b0
[0.7.4]: https://github.com/ChaosDonkey06/zotion/commit/d5db73c
[0.7.3]: https://github.com/ChaosDonkey06/zotion/commit/c03b640
[0.7.2]: https://github.com/ChaosDonkey06/zotion/commit/7ec09ea
[0.7.1]: https://github.com/ChaosDonkey06/zotion/commit/39d089c
[0.7.0]: https://github.com/ChaosDonkey06/zotion/commit/7e99469
[0.6.0]: https://github.com/ChaosDonkey06/zotion/commit/10f1c71
[0.5.0]: https://github.com/ChaosDonkey06/zotion/commit/2b5d409
[0.4.0]: https://github.com/ChaosDonkey06/zotion/commit/9eb6408
[0.3.0]: https://github.com/ChaosDonkey06/zotion/commit/1b81dec
[0.2.1]: https://github.com/ChaosDonkey06/zotion/commit/677a95f
[0.2.0]: https://github.com/ChaosDonkey06/zotion/commit/0305d13
[0.1.0]: https://github.com/ChaosDonkey06/zotion/commit/fb5c132
