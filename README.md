# zotion: cite your Zotero library inside Notion

[![works with Zotero 7](https://img.shields.io/badge/works%20with-Zotero%207-CC2936)](https://www.zotero.org)
[![works with Notion](https://img.shields.io/badge/works%20with-Notion-000000)](https://www.notion.so)
[![tests](https://github.com/ChaosDonkey06/zotion/actions/workflows/tests.yml/badge.svg)](https://github.com/ChaosDonkey06/zotion/actions/workflows/tests.yml)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4-EA4AAA?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/ChaosDonkey06)

Type `[@citekey]` while you write in Notion, run one command, and get formatted
in-text citations plus a sorted References list, the way the Zotero Word plugin
works. It can also mirror your library into a Notion database.

```
Climate influences health [@pascual2020; @shaman2022, p. 4]. (texting)
        ↓  zotion cite <page-url>
Climate influences health (Pascual & King, 2020; Shaman & Pei, 2022, p. 4). (rendered text)

## References
Pascual, R. (2020). Theoretical Ecology. …
Shanan, J., &  Pei, S. (2022). Climate drivers of health. Epidemiology. https://doi.org/…
```

## Install on a Mac (easiest)

1. Download the `.dmg` from the latest release:
   https://github.com/ChaosDonkey06/zotion/releases/latest
2. Open it and double-click **Install zotion**. The first time, macOS may say it can't
   check the app (it isn't signed with a paid Apple developer ID): go to **System
   Settings → Privacy & Security**, scroll down and click **Open Anyway**.
3. Enter your Zotero key, Zotero userID and Notion secret when asked (where to find
   them is in step 2 below). zotion checks them, starts live mode and installs the
   citation-shortcut script; the last dialog shows how to add the shortcut.

No conda or pip needed: the app carries its own Python. Open a newer installer to
update (your settings are kept), or **Uninstall zotion** to remove it. Run
`zotion check` in Terminal any time to see whether everything is connected.
Apple silicon Macs only; on other systems, install with pip as below.

## Install with pip (step by step)

**1. Install the package**

```bash
conda create -n zotion python=3.12 -y
conda activate zotion
pip install git+https://github.com/ChaosDonkey06/zotion
```

No conda? Any Python 3.11+ works: `pip install git+https://github.com/ChaosDonkey06/zotion`.
If the repository is private, pip asks for your GitHub login; with SSH keys set up,
use `pip install git+ssh://git@github.com/ChaosDonkey06/zotion` instead.

**2. Get your keys**

- **Zotero:** go to https://www.zotero.org/settings/keys and click
  *Create new private key* (read-only is enough). Note your numeric **userID**
  on the same page. Your library must be syncing to zotero.org.
- **Notion:** go to https://www.notion.so/my-integrations, create a new internal
  integration, and copy its secret. Then open the top-level page that holds your
  writing, click **••• → Connections**, and add the integration. Every page inside
  it is covered, including pages you create later.

**3. Create the config file**

```bash
mkdir -p ~/.config/zotion
open -e ~/.config/zotion/config.toml
```

Paste this into the file, fill in your own values, and save
(all options are in [`zotion.example.toml`](zotion.example.toml)):

```toml
zotero_api_key      = "your-zotero-key"
zotero_library_id   = "your-userID"
zotero_library_type = "user"
notion_token        = "your-notion-secret"
style               = "apa"
```

A `zotion.toml` in the folder you run from also works and takes priority.

**4. Check it works**

```bash
zotion find pascual
```

Use any word in your library: an author, a title word. If papers come back,
each with the `@citekey` to type, the Zotero connection works. Use the same
command later whenever you need a paper's citekey.

**5. Turn on live mode**

```bash
zotion install-service
```

From then on, type `[@citekey]` in any connected Notion page. A couple of seconds
after you stop typing in that paragraph, it becomes a formatted citation and the
References section at the bottom updates. The service starts by itself whenever
you log in.

**If something goes wrong:** `tail -f ~/Library/Logs/zotion.log` shows what the
service is doing, and `zotion uninstall-service` turns it off.

**Optional, a references database:** `zotion setup --parent <notion page url>`
creates one; paste the printed id into `notion_database_id` and run `zotion sync`.

## Use

| Command | What it does |
|---|---|
| `zotion find WHO Dengue` | Search your library (instantly, from a local copy) and print the `@citekey` to type |
| `zotion word <page url>` | Export the page to Word with live Zotero citations |
| `zotion cite <page url>` | Format every citation on the page and rebuild **References** |
| `zotion cite <page url> --dry-run` | Preview the changes without writing anything |
| `zotion sync --collection "Thesis"` | Upsert a collection (or the whole library) into the database |
| `--style nature` (any command) | Switch CSL style for that run |

### Citation syntax (pandoc-style)

| You type | You get (APA) |
|---|---|
| `[@specth2021]` | (Specht, 2020) |
| `[@specth2020; @Bedford2021]` | (Specht, 2020; Nicholson, 2021) |
| `[@Nicholson2020, p. 12]` | (Nicholson, 2020, p. 12) |
| `[see @Nicholson2020]` | (see Nicholson, 2020) |
| `[-@Nicholson2020]` | (2020) |
| `@Nicholson2020` | Nicholson (2020) |
| `[?pascual dengue]` | searches your library: (Pascual & Cascante Vega, 2027) |
| `[?pascual 2018, p. 3]` | (Pascual, 2018, p. 3) |

### Don't know the key? Search with `[?words]`

Type a few words instead of a key: an author, a title word, the year.

- **One paper matches:** it becomes the citation, exactly like `[@key]`.
- **Several match:** a checklist appears right under your sentence, newest
  first. Tick the right paper and on the next run it replaces `[?words]` and the
  list disappears. To narrow it instead, edit the words (add the year, say).
  The old list goes away by itself.
- **Nothing matches:** the text stays as typed, and live mode sends a Mac
  notification.

Words are matched against authors, title, year, citekey, journal and tags,
ignoring case and accents (`nino` finds "Niño"). A number must match the year
exactly. A locator goes after a comma: `[?pascual cholera, p. 3]`.

**Citekeys** can be any of: your **Better BibTeX** key, Zotero's own *Citation Key*
field, a `Citation Key: …` line in *Extra*, or the 8-character Zotero item key.
A key that doesn't match anything is left exactly as typed and reported.

**Better BibTeX keys work automatically.** They live only inside the Zotero app
(they never reach zotero.org unless pinned), so zotion asks the app for them
whenever Zotero is open on your Mac, and remembers them for when it's closed.
`zotion find` then shows those keys, and `[@key]` accepts them. With Better
BibTeX's quick copy set up, select papers in Zotero, press **⌘⇧C**, and paste
`[@key]` straight into Notion:

1. Zotero → **Settings → Export → Quick Copy → Item Format**:
   *Better BibTeX Citation Key Quick Copy*.
2. Zotero → **Settings → Better BibTeX → Export → Quick-Copy**: format *Pandoc*,
   and turn on *Surround Pandoc citations with brackets*.

A key you've just added in Zotero is picked up within ~20 s in live mode. To
switch this off, set `better_bibtex = false` in the config.

## How it behaves

- **Re-runs are safe.** Each formatted citation links to its source with a
  `#zotero-ITEMKEY` marker, so re-running finds existing citations, picks up new
  `[@…]` placeholders, and rebuilds the bibliography. Delete a citation from the
  text and it drops out of References on the next run.
- **Where citations link to:** the paper's page in your Notion references database
  if you've synced it; otherwise the DOI, then the URL, then the Zotero web library.
- **The References section** is the first top-level heading named "References"
  (configurable). zotion only edits the entries it wrote there itself; subpages,
  databases and text you add under the heading are left alone. If the heading
  doesn't exist, it's added at the end of the page.
- **The list is numbered** (1. 2. 3.) and sorted alphabetically. Set
  `references_list = "bulleted"` or `"plain"` in the config for bullets or plain paragraphs.
- **Formatting comes from Zotero's citation server**, so italics and the chosen
  CSL style are applied exactly as Zotero would.
- **The library is cached** in `~/.cache/zotion/` and refreshed incrementally,
  so large libraries are only downloaded in full once.
- **Sync** creates one Notion page per item (title, authors, year, type,
  publication, DOI, URL, Zotero link, tags, citation, full bibliography entry, and
  the abstract in the page body). Items unchanged since the last sync are skipped.

## Limits

- **Numeric styles** (Nature, IEEE, Vancouver) format, but numbers come per item
  from Zotero and aren't renumbered by order of appearance. Use author-date
  styles for in-text citations.
- Citations split across differently formatted text (say, half bold) aren't detected.
- Synced blocks and sub-pages aren't scanned. Toggles, columns and callouts are.
- Notion allows ~3 requests/second, so a long page with many citations takes a few seconds.

## Instant citations: a keyboard shortcut, like the Word plugin

Press a shortcut in Notion (or any app), pick papers in Zotero's citation search
bar, press Enter, and the formatted citation appears at your cursor immediately:
**(García-Carreras et al., 2022)**, linked to the paper. The References section
updates a second or two later. Nothing waits on Notion, and the shortcut itself is
a small shell script (curl + AppleScript), not Python.

```bash
zotion install-hotkey
```

It prints four one-time steps: in the **Shortcuts** app, make a shortcut that runs
the installed script, and give it a keyboard shortcut such as ⌃⌥C. To let it paste
for you, add `/usr/bin/osascript` under System Settings → Privacy & Security →
Accessibility (click +, press ⌘⇧G, type the path). Without that permission the
citation is still copied, and a notification tells you to press ⌘V. If a
citation ever doesn't appear, `~/Library/Logs/zotion-cite.log` says which step
stopped.

Needs Zotero open with Better BibTeX, and the zotion service running
(`zotion install-service`). If the service isn't running, the shortcut pastes
`[@key]` instead and zotion formats it later. The shortcut uses the clipboard to
paste, so it replaces whatever you had copied.

## Export to Word, with live Zotero citations

```bash
zotion word "https://www.notion.so/your-page-url"
```

writes `<page title>.docx` next to you. Every citation in it is a real Zotero
citation, as if you had cited from Word: in Word's Zotero tab, click **Document
Preferences → OK** once, then **Refresh**, and **Add/Edit Bibliography** where the
references go (zotion's own References list is left out so Zotero makes its own).
Headings, lists, bold/italic, equations and tables come along.

Needs [pandoc](https://pandoc.org) 2.16.2 or newer (`conda install -c conda-forge pandoc`
or `brew install pandoc`) and Zotero open with Better BibTeX: zotion turns each
formatted citation back into `[@citekey]`, and Better BibTeX's
[pandoc filter](https://retorque.re/zotero-better-bibtex/exporting/pandoc/) makes the
Zotero citations. `--reference-doc template.docx` copies a template's fonts and
margins; `--markdown` writes the intermediate file instead, for checking.

## Live mode: citations format themselves while you write

```bash
zotion watch                 # try it in a Terminal window first (Ctrl-C to stop)
zotion install-service       # then make it permanent: runs in the background, starts at login
zotion uninstall-service     # turn it off
tail -f ~/Library/Logs/zotion.log      # see what it's doing
```

Once it's running, type `[@key]` in any Notion page the integration is connected to.
About 2–3 seconds after you stop typing in that paragraph, it turns into the
formatted citation and the References section updates. This works from any device,
including the Notion app on your phone, as long as your Mac is on.

- **Which pages:** by default, every page you've connected the integration to.
  To limit it, list page URLs under `watch_pages` in `zotion.toml`.
- **How it stays fast:** pages you're editing are re-read every second (nested
  blocks in parallel), and a paragraph is formatted once its text has stayed the
  same for 2 seconds. The References list is edited in place, so adding a paper
  inserts one entry instead of rewriting the list. A page stays "active" for 15
  minutes after its last change.
- **Pages you worked on today are always close at hand.** Any page edited in the
  last 12 hours gets a cheap check every few seconds, so coming back to it is
  noticed within ~5 s. Only a page you haven't touched in 12 hours waits on
  Notion's search, which can lag 5–20 s, for its first citation. Pages listed under `watch_pages` are always active, with no lag.
- **Tuning:** `--quiet` (seconds without typing before formatting, default 2) and
  `--fast` (seconds between re-reads, default 1). Give them to `install-service`,
  for example `zotion install-service --quiet 5`. If zotion ever formats a
  paragraph while you're mid-sentence, raise `--quiet`.
- **Typos in keys:** if a key isn't in your library, it's left as typed and you get
  a macOS notification.
- **New papers:** items you add to Zotero can be cited about 30 seconds after
  Zotero has synced them to zotero.org.
- **Cost:** about one Notion API call per second for each page you're actively
  editing (plus one per toggle or column on it). A built-in limiter keeps zotion
  under Notion's limit of about 3 per second. Idle pages cost nothing.
- **Run it from the conda env you'll keep:** the service uses whichever Python
  runs `install-service`, so run it with `conda activate zotion` first.
- **Linux:** run `zotion watch` from a systemd user unit (`install-service` is macOS only).

## Development

```bash
git clone https://github.com/ChaosDonkey06/zotion && cd zotion
pip install -e ".[test]"
pytest
```

The tests run against simulated Zotero and Notion APIs, so they need no keys or network.

## Related

[Notero](https://github.com/dvanoni/notero) is a Zotero plugin that syncs items into a
Notion database. zotion adds in-text citations and a bibliography inside your pages,
and can also sync to a database.

## Support

zotion is free. If it saves you time, you can support its development by
[sponsoring on GitHub](https://github.com/sponsors/ChaosDonkey06).

zotion is an independent project, not made by or affiliated with Zotero or Notion.

## Releasing a new version

Add the changes to `CHANGELOG.md` and push. Then on GitHub: **Releases → Draft a new
release**, type the new tag (e.g. `v0.8.2`) and **Publish**. A Mac builds the .dmg with
that version number, tests it and attaches it to the release about five minutes later.
(Bump `version` in `pyproject.toml` and `src/zotion/__init__.py` too, so pip installs
report the same number.)

## Changes

See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## License

Apache License 2.0. See [LICENSE](LICENSE).
