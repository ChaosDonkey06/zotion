# zotion: cite your Zotero library inside Notion

[![tests](https://github.com/ChaosDonkey06/zotion/actions/workflows/tests.yml/badge.svg)](https://github.com/ChaosDonkey06/zotion/actions/workflows/tests.yml)

Type `[@citekey]` while you write in Notion, run one command, and get formatted
in-text citations plus a sorted References list, the way the Zotero Word plugin
works. It can also mirror your library into a Notion database.

```
Dengue tracks ENSO [@pascual2020; @anderson1991, p. 4].
        ↓  zotion cite <page-url>
Dengue tracks ENSO (Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4).

## References
Anderson, R. (1991). Ecology. …
Pascual, M., & Cascante Vega, J. (2020). Climate drivers of dengue. PNAS. https://doi.org/…
```

## Install

Python 3.11 or newer:

```bash
pip install git+https://github.com/ChaosDonkey06/zotion
```

To keep it in its own conda environment:

```bash
conda create -n zotion python=3.12 -y && conda activate zotion
pip install git+https://github.com/ChaosDonkey06/zotion
```

## Setup (5 minutes)

1. **Zotero key**: go to https://www.zotero.org/settings/keys, create a private key
   (read-only is enough), and note your numeric *userID* on the same page.
   Your library must be syncing to zotero.org.
2. **Notion integration**: go to https://www.notion.so/my-integrations, make a new internal
   integration, and copy the secret. Then, on each page you want to cite in (or on a
   parent page, which covers all its children), open **••• → Connections** and add
   the integration.
3. **Config**: copy [`zotion.example.toml`](zotion.example.toml) to
   `~/.config/zotion/config.toml` (or `zotion.toml` in the folder you run from)
   and fill in the keys:
   ```bash
   mkdir -p ~/.config/zotion
   curl -L https://raw.githubusercontent.com/ChaosDonkey06/zotion/main/zotion.example.toml -o ~/.config/zotion/config.toml
   open -e ~/.config/zotion/config.toml
   ```
4. Check it works: `zotion find dengue` should list papers from your library.
5. Optional, for a references database:
   `zotion setup --parent <notion page url>`, then paste the printed id
   into `notion_database_id`.

## Use

| Command | What it does |
|---|---|
| `zotion find pascual dengue` | Search Zotero and print the `@citekey` to type |
| `zotion cite <page url>` | Format every citation on the page and rebuild **References** |
| `zotion cite <page url> --dry-run` | Preview the changes without writing anything |
| `zotion sync --collection "Thesis"` | Upsert a collection (or the whole library) into the database |
| `--style nature` (any command) | Switch CSL style for that run |

### Citation syntax (pandoc-style)

| You type | You get (APA) |
|---|---|
| `[@smith2020]` | (Smith, 2020) |
| `[@smith2020; @doe2021]` | (Smith, 2020; Doe, 2021) |
| `[@smith2020, p. 12]` | (Smith, 2020, p. 12) |
| `[see @smith2020]` | (see Smith, 2020) |
| `[-@smith2020]` | (2020) |
| `@smith2020` | Smith (2020) |

**Citekeys** can be any of: the Better BibTeX key, Zotero 7's *Citation Key*
field, a `Citation Key: …` line in *Extra*, or the 8-character Zotero item key.
A key that doesn't match anything is left exactly as typed and reported.

## How it behaves

- **Re-runs are safe.** Each formatted citation links to its source with a
  `#zotero-ITEMKEY` marker, so re-running finds existing citations, picks up new
  `[@…]` placeholders, and rebuilds the bibliography. Delete a citation from the
  text and it drops out of References on the next run.
- **Where citations link to:** the paper's page in your Notion references database
  if you've synced it; otherwise the DOI, then the URL, then the Zotero web library.
- **The References section** is the first top-level heading named "References"
  (configurable). Everything under it, up to the next heading of the same or
  higher level or a divider, is replaced. Don't write your own notes there.
  If the heading doesn't exist, it's added at the end of the page.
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

## Live mode: citations format themselves while you write

```bash
zotion watch                 # try it in a Terminal window first (Ctrl-C to stop)
zotion install-service       # then make it permanent: runs in the background, starts at login
zotion uninstall-service     # turn it off
tail -f ~/Library/Logs/zotion.log      # see what it's doing
```

Once it's running, type `[@key]` in any Notion page the integration is connected to.
About a minute after you stop typing in that paragraph, it turns into the
formatted citation and the References section updates. This works from any device,
including the Notion app on your phone, as long as your Mac is on.

- **Which pages:** by default, every page you've connected the integration to.
  To limit it, list page URLs under `watch_pages` in `zotion.toml`.
- **Why the ~1 minute delay:** the watcher won't touch a paragraph you might still
  be typing in, and Notion only records edit times to the minute.
- **Typos in keys:** if a key isn't in your library, it's left as typed and you get
  a macOS notification.
- **New papers:** items you add to Zotero can be cited within a minute or so, once
  Zotero has synced them to zotero.org.
- **Cost:** a few light API calls every 20 seconds, which Notion and Zotero allow.
  Change it with `--interval`.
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

## License

Apache License 2.0. See [LICENSE](LICENSE).
