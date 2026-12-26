"""
zotion — cite your Zotero library inside Notion.

Commands
  setup  --parent <notion page>     create a "References" database in Notion
  sync   [--collection <name|key>]  push Zotero items into that database (upsert)
  find   <query>                    search Zotero, print citekeys you can type
  cite   <notion page>              turn [@citekey] placeholders into formatted
                                    citations and rebuild the References section

Citation syntax inside a Notion page (pandoc-style):
  [@smith2020]                 -> (Smith, 2020)
  [@smith2020; @doe2021]       -> (Smith, 2020; Doe, 2021)
  [@smith2020, p. 12]          -> (Smith, 2020, p. 12)
  [see @smith2020]             -> (see Smith, 2020)
  [-@smith2020]                -> (2020)           author suppressed
  @smith2020                   -> Smith (2020)     narrative (bare, must resolve)
  [?pascual dengue]            -> search your library; one match is cited,
                                  several give a checklist to tick in the page

A citekey is the Better BibTeX key, Zotero 7's Citation Key field, a
"Citation Key:" line in Extra, or the 8-character Zotero item key.

Only needs `requests`. Python 3.11+.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import requests

NOTION_VERSION = "2022-06-28"
SKIP_TYPES = {"note", "attachment", "annotation"}
RICH_TEXT_BLOCKS = {
    "paragraph", "bulleted_list_item", "numbered_list_item", "heading_1",
    "heading_2", "heading_3", "quote", "callout", "to_do", "toggle",
}
HEADINGS = {"heading_1": 1, "heading_2": 2, "heading_3": 3}
KEY_MARK = re.compile(r"#zotero-([A-Z0-9]{8})\b")          # an in-text citation's link
REF_MARK = re.compile(r"#zotero-ref-([A-Z0-9]{8})\b")      # a References entry zotion wrote
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"]+")
ITEM_KEY = re.compile(r"^[A-Z0-9]{8}$")


# --------------------------------------------------------------------------- config

@dataclass
class Config:
    zotero_api_key: str
    zotero_library_id: str
    zotero_library_type: str = "user"          # "user" or "group"
    notion_token: str = ""
    notion_database_id: str = ""
    style: str = "apa"
    locale: str = "en-US"
    references_heading: str = "References"
    references_list: str = "numbered"                 # "numbered", "bulleted" or "plain"
    better_bibtex: bool = True                        # read Better BibTeX keys from the Zotero app
    better_bibtex_url: str = "http://127.0.0.1:23119/better-bibtex/json-rpc"
    local_port: int = 23120                           # instant-citation hotkey talks to zotion here
    watch_pages: list = field(default_factory=list)   # empty = every page shared with the integration
    cache_dir: Path = field(default_factory=lambda: Path.home() / ".cache" / "zotion")
    source_path: Path | None = None

    @classmethod
    def load(cls, path: str | None) -> "Config":
        data: dict = {}
        candidates = [path] if path else ["zotion.toml", str(Path.home() / ".config/zotion/config.toml")]
        for p in candidates:
            if p and Path(p).expanduser().exists():
                data = tomllib.loads(Path(p).expanduser().read_text())
                data["source_path"] = Path(p).expanduser().resolve()
                break
        env = {
            "zotero_api_key": "ZOTERO_API_KEY",
            "zotero_library_id": "ZOTERO_LIBRARY_ID",
            "zotero_library_type": "ZOTERO_LIBRARY_TYPE",
            "notion_token": "NOTION_TOKEN",
            "notion_database_id": "NOTION_DATABASE_ID",
            "style": "CITATION_STYLE",
        }
        for k, var in env.items():
            if os.environ.get(var):
                data[k] = os.environ[var]
        missing = [k for k in ("zotero_api_key", "zotero_library_id") if not data.get(k)]
        if missing:
            sys.exit(f"Missing config: {', '.join(missing)} (see zotion.example.toml)")
        if "cache_dir" in data:
            data["cache_dir"] = Path(data["cache_dir"]).expanduser()
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# --------------------------------------------------------------------------- HTTP

def _request(session: requests.Session, method: str, url: str, **kw) -> requests.Response:
    for attempt in range(6):
        r = session.request(method, url, timeout=60, **kw)
        if r.status_code in (429, 500, 502, 503, 504):
            wait = float(r.headers.get("Retry-After") or r.headers.get("Backoff") or 2 ** attempt)
            time.sleep(min(wait, 30))
            continue
        if r.status_code >= 400:
            raise SystemExit(f"{method} {url} -> {r.status_code}: {r.text[:500]}")
        return r
    raise SystemExit(f"{method} {url}: gave up after retries")


class Zotero:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        kind = "groups" if cfg.zotero_library_type.startswith("group") else "users"
        self.base = f"https://api.zotero.org/{kind}/{cfg.zotero_library_id}"
        self.web = f"https://www.zotero.org/{kind}/{cfg.zotero_library_id}/items"
        self.s = requests.Session()
        self.s.headers.update({"Zotero-API-Key": cfg.zotero_api_key, "Zotero-API-Version": "3"})

    def _params(self, **extra) -> dict:
        p = {"format": "json", "include": "data,citation,bib",
             "style": self.cfg.style, "locale": self.cfg.locale, "limit": 100}
        p.update(extra)
        return p

    def _paged(self, path: str, **params) -> tuple[list[dict], int]:
        out, start, version = [], 0, 0
        while True:
            r = _request(self.s, "GET", self.base + path, params=self._params(start=start, **params))
            version = int(r.headers.get("Last-Modified-Version", version))
            batch = r.json()
            out += batch
            total = int(r.headers.get("Total-Results", len(out)))
            start += len(batch)
            if not batch or start >= total:
                return out, version

    def collection_key(self, name_or_key: str) -> str:
        if ITEM_KEY.match(name_or_key):
            return name_or_key
        cols, start = [], 0
        while True:
            r = _request(self.s, "GET", self.base + "/collections", params={"limit": 100, "start": start})
            batch = r.json()
            cols += batch
            start += len(batch)
            if not batch or start >= int(r.headers.get("Total-Results", 0)):
                break
        for c in cols:
            if c["data"]["name"].lower() == name_or_key.lower():
                return c["key"]
        sys.exit(f"No Zotero collection named {name_or_key!r}")

    def items(self, collection: str | None = None) -> list[dict]:
        path = f"/collections/{collection}/items/top" if collection else "/items/top"
        items, _ = self._paged(path)
        return [i for i in items if i["data"]["itemType"] not in SKIP_TYPES]

    def search(self, q: str) -> list[dict]:
        items, _ = self._paged("/items/top", q=q, qmode="titleCreatorYear", limit=25)
        return [i for i in items if i["data"]["itemType"] not in SKIP_TYPES][:25]

    def library_index(self) -> "Library":
        """Whole library, cached on disk and refreshed incrementally with ?since=."""
        cache = self.cfg.cache_dir / f"{self.cfg.zotero_library_type}-{self.cfg.zotero_library_id}-{self.cfg.style}.json"
        state = {"version": 0, "items": {}}
        if cache.exists():
            state = json.loads(cache.read_text())
        changed, version = self._paged("/items/top", since=state["version"])
        for it in changed:
            state["items"][it["key"]] = {k: it.get(k) for k in ("key", "version", "data", "citation", "bib")}
        state["version"] = max(version, state["version"])
        if self.cfg.better_bibtex and not self.cfg.zotero_library_type.startswith("group"):
            fresh = better_bibtex_keys(list(state["items"]), self.cfg.better_bibtex_url)
            if fresh:                              # Zotero closed? keep the keys we saw last time
                state["bbt"] = fresh
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(state))
        bbt = state.get("bbt", {})
        items = []
        for v in state["items"].values():
            if v["data"]["itemType"] in SKIP_TYPES:
                continue
            if v["key"] in bbt:
                v["bbt"] = bbt[v["key"]]
            items.append(v)
        lib = Library(items)
        lib.better_bibtex = bool(bbt)
        return lib


def better_bibtex_keys(item_keys: list[str], url: str) -> dict[str, str]:
    """Ask Better BibTeX, running inside the Zotero app on this computer, for its
    citation keys. Its keys only live in the app (they never reach zotero.org
    unless pinned), so this is the only way to see them. {} if Zotero is closed."""
    s = requests.Session()
    s.trust_env = False                        # localhost: never through a proxy
    out: dict[str, str] = {}
    try:
        for i in range(0, len(item_keys), 500):
            r = s.post(url, timeout=5, headers={"Accept": "application/json"},
                       json={"jsonrpc": "2.0", "id": 1, "method": "item.citationkey",
                             "params": [item_keys[i:i + 500]]})
            result = r.json().get("result") or {}
            for k, v in result.items():        # keys come back as "ITEMKEY" or "1:ITEMKEY"
                if isinstance(v, str) and v:
                    out[k.split(":")[-1]] = v
    except (requests.RequestException, ValueError, AttributeError):
        return {}
    return out


# --------------------------------------------------------------------------- items

def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("\u200b", "")).strip().rstrip("↗").strip()


def _fold(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^\w]+", " ", s).strip()


def citekeys(item: dict) -> list[str]:
    """Every citation key an item goes by: Better BibTeX's (from the Zotero app),
    Zotero's own Citation Key field, and a pinned key in Extra."""
    d, keys = item["data"], []
    if item.get("bbt"):
        keys.append(item["bbt"])
    if d.get("citationKey"):
        keys.append(d["citationKey"])
    m = re.search(r"^\s*Citation Key:\s*(\S+)", d.get("extra", ""), re.M)
    if m:
        keys.append(m.group(1))
    return list(dict.fromkeys(keys))


def citekey(item: dict) -> str | None:
    keys = citekeys(item)
    return keys[0] if keys else None


class Library:
    def __init__(self, items: list[dict]):
        self.by_key = {i["key"]: i for i in items}
        self.by_cite = {}
        self.better_bibtex = False
        for i in items:
            for ck in citekeys(i):
                self.by_cite[ck] = i
                self.by_cite.setdefault(ck.lower(), i)

    def labels(self) -> dict[str, dict]:
        """'Pascual & Cascante Vega, 2020' -> item, to read back citations that older
        versions formatted (their extra papers' links were dropped by Notion)."""
        if not hasattr(self, "_labels"):
            self._labels = {}
            for it in self.by_key.values():
                a, y = _split_citation(it.get("citation") or "")
                if a and y:
                    self._labels.setdefault(f"{a}, {y}", it)
        return self._labels

    def bib_texts(self) -> set[str]:
        """Every item's References text, to recognise entries older versions wrote."""
        if not hasattr(self, "_bib_texts"):
            self._bib_texts = {_norm_ws(strip_html(it.get("bib"))) for it in self.by_key.values() if it.get("bib")}
        return self._bib_texts

    def resolve(self, key: str) -> dict | None:
        return self.by_key.get(key) or self.by_cite.get(key) or self.by_cite.get(key.lower())

    def search(self, query: str) -> list[dict]:
        """Every word must appear in the authors, title, year, citekey, publication
        or tags (case and accents ignored). Newest first."""
        words = _fold(query).split()
        if not words:
            return []
        exact = self.resolve(query.strip().lstrip("@"))
        if exact and len(words) == 1:
            return [exact]
        hits = []
        for it in self.by_key.values():
            if "_hay" not in it:
                d = it["data"]
                names = " ".join(c.get("lastName") or c.get("name", "") for c in d.get("creators", []))
                it["_hay"] = _fold(" ".join([names, d.get("title", ""), str(year(it) or ""),
                                             " ".join(citekeys(it)), it["key"],
                                             d.get("publicationTitle", ""), d.get("shortTitle", ""),
                                             " ".join(t["tag"] for t in d.get("tags", []))]))
            hay = it["_hay"]
            if all((w in hay.split()) if w.isdigit() else (w in hay) for w in words):
                hits.append(it)
        hits.sort(key=lambda i: (-(year(i) or 0), i["data"].get("title", "")))
        return hits


def strip_html(s: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def authors(item: dict) -> str:
    cs = item["data"].get("creators", [])
    main = [c for c in cs if c.get("creatorType") == "author"] or cs
    names = []
    for c in main:
        if c.get("name"):
            names.append(c["name"])
        else:
            initials = " ".join(p[0] + "." for p in c.get("firstName", "").replace("-", " ").split() if p)
            names.append(f"{c.get('lastName', '')}, {initials}".strip(", "))
    return "; ".join(names)


def year(item: dict) -> int | None:
    m = re.search(r"\b(1[5-9]\d\d|20\d\d|21\d\d)\b", item["data"].get("date", ""))
    return int(m.group(1)) if m else None


# --------------------------------------------------------------------------- HTML -> Notion rich text

class _Rich(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.italic = self.bold = 0
        self.href: list[str | None] = []
        self.segs: list[list] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("i", "em"):
            self.italic += 1
        elif tag in ("b", "strong"):
            self.bold += 1
        elif tag == "a":
            self.href.append(a.get("href"))
        elif tag == "span" and "italic" in (a.get("style") or ""):
            self.italic += 1
            self.href.append("__ital_span__")

    def handle_endtag(self, tag):
        if tag in ("i", "em"):
            self.italic = max(0, self.italic - 1)
        elif tag in ("b", "strong"):
            self.bold = max(0, self.bold - 1)
        elif tag == "a" and self.href:
            self.href.pop()
        elif tag == "span" and self.href and self.href[-1] == "__ital_span__":
            self.href.pop()
            self.italic = max(0, self.italic - 1)

    def handle_data(self, data):
        if not data:
            return
        link = next((h for h in reversed(self.href) if h and h != "__ital_span__"), None)
        style = (bool(self.italic), bool(self.bold), link)
        if self.segs and tuple(self.segs[-1][1:]) == style:
            self.segs[-1][0] += data
        else:
            self.segs.append([data, *style])


def html_to_rich_text(fragment: str) -> list[dict]:
    p = _Rich()
    p.feed(fragment or "")
    out = []
    for i, (text, it, bd, link) in enumerate(p.segs):
        text = re.sub(r"\s+", " ", text)
        if i == 0:
            text = text.lstrip()
        if i == len(p.segs) - 1:
            text = text.rstrip()
        if text:
            out += rt(text, italic=it, bold=bd, link=link)
    return out


def rt(text: str, italic=False, bold=False, link: str | None = None) -> list[dict]:
    """Notion text objects, split at the 2000-character limit."""
    out = []
    for i in range(0, max(len(text), 1), 2000):
        obj = {"type": "text", "text": {"content": text[i:i + 2000]}}
        if link and link.startswith(("http://", "https://")):
            obj["text"]["link"] = {"url": link}
        if italic or bold:
            obj["annotations"] = {"italic": italic, "bold": bold}
        out.append(obj)
    return out


def plain(rich: list[dict]) -> str:
    return "".join(r.get("plain_text") or r.get("text", {}).get("content", "") for r in rich)


# --------------------------------------------------------------------------- citation formatting

CITE_KEY = r"[A-Za-z0-9_][A-Za-z0-9_:.\-/]*[A-Za-z0-9_]|[A-Za-z0-9_]"
BRACKET = re.compile(r"\[([^\[\]]*-?@(?:" + CITE_KEY + r")[^\[\]]*)\]")
BARE = re.compile(r"(?<![\w@\[\-])@(" + CITE_KEY + r")")
SEARCH = re.compile(r"\[\?\s*([^\[\]]+?)\s*\]")
PART = re.compile(r"^\s*(?P<prefix>.*?)\s*(?P<sup>-)?@(?P<key>" + CITE_KEY + r")\s*(?:,\s*(?P<loc>.*?))?\s*$")


def _split_citation(citation_html: str) -> tuple[str, str]:
    """'(Smith & Doe, 2020)' -> ('Smith & Doe', '2020')."""
    inner = strip_html(citation_html)
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1]
    if ", " in inner:
        a, y = inner.rsplit(", ", 1)
        return a, y
    return inner, ""


def citation_segments(parts: list[tuple[str, bool, dict, str | None]]) -> list[tuple[str, dict | None]]:
    """'(A, 2020; see B, 2021, p. 4)' as pieces: each author-year is its own piece, tied
    to its paper, so every paper gets a visible link of its own."""
    segs: list[tuple[str, dict | None]] = [("(", None)]
    for n, (prefix, sup, item, loc) in enumerate(parts):
        if n:
            segs.append(("; ", None))
        a, y = _split_citation(item.get("citation") or "")
        if prefix:
            segs.append((prefix + " ", None))
        segs.append(((y if sup else (f"{a}, {y}" if y else a)), item))
        if loc:
            segs.append((", " + loc, None))
    segs.append((")", None))
    return segs


def format_parenthetical(parts: list[tuple[str, bool, dict, str | None]]) -> str:
    """parts: (prefix, suppress_author, item, locator)."""
    pieces = []
    for prefix, sup, item, loc in parts:
        a, y = _split_citation(item.get("citation") or "")
        body = y if sup else (f"{a}, {y}" if y else a)
        if prefix:
            body = f"{prefix} {body}"
        if loc:
            body = f"{body}, {loc}"
        pieces.append(body)
    return "(" + "; ".join(pieces) + ")"


def format_narrative(item: dict) -> str:
    a, y = _split_citation(item.get("citation") or "")
    return f"{a.replace(' & ', ' and ')} ({y})" if y else a


def parse_bracket(content: str, lib: Library) -> tuple[list, list[str]] | None:
    parts, missing = [], []
    for chunk in content.split(";"):
        m = PART.match(chunk)
        if not m:
            return None                 # not a citation, e.g. "[email me @ x]"
        item = lib.resolve(m["key"])
        if not item:
            missing.append(m["key"])
            continue
        parts.append((m["prefix"], bool(m["sup"]), item, m["loc"] or None))
    return parts, missing


def cite_link(item: dict, notion_pages: dict[str, str], zot: Zotero) -> str:
    """Where a citation points. The #zotero-KEY fragment lets re-runs find it."""
    key = item["key"]
    if key in notion_pages:
        base = "https://www.notion.so/" + notion_pages[key].replace("-", "")
    elif item["data"].get("DOI"):
        base = "https://doi.org/" + item["data"]["DOI"]
    elif item["data"].get("url", "").startswith("http"):
        base = item["data"]["url"].split("#")[0]
    else:
        base = f"{zot.web}/{key}"
    return f"{base}#zotero-{key}"


def split_search(raw: str) -> tuple[str, str | None]:
    """'pascual dengue, p. 4' -> ('pascual dengue', 'p. 4')."""
    if "," in raw:
        q, loc = raw.split(",", 1)
        return q.strip(), loc.strip() or None
    return raw.strip(), None


def citation_html(raw: str, lib: Library, link_for) -> str | None:
    """'[@a; @b, p. 4]' -> '(<a href=…>A, 2020</a>; <a href=…>B, 2021</a>, p. 4)'.
    Each author-year piece links to its paper (with the #zotero-KEY marker), so the
    References section picks it up. None if any key is unknown."""
    m = BRACKET.fullmatch(raw.strip())
    parsed = parse_bracket(m.group(1), lib) if m else None
    if not parsed:
        return None
    parts, missing = parsed
    if missing or not parts:
        return None
    pieces = []
    for prefix, sup, item, loc in parts:
        a, y = _split_citation(item.get("citation") or "")
        label = y if sup else (f"{a}, {y}" if y else a)
        piece = f'<a href="{html.escape(link_for(item), quote=True)}">{html.escape(label)}</a>'
        if prefix:
            piece = f"{html.escape(prefix)} {piece}"
        if loc:
            piece += f", {html.escape(loc)}"
        pieces.append(piece)
    return "(" + "; ".join(pieces) + ")"


def start_local_server(port: int, shared: dict, zot: "Zotero", poke) -> bool:
    """A tiny server on this Mac only (127.0.0.1) for the instant-citation hotkey:
      /cite.html?cite=[@key]  formatted, linked citation from the library in memory
      /cite.txt?cite=[@key]   the same as plain text
      /poke                   check recently edited pages right away
      /ping                   is zotion running?"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/cite.html", "/cite.txt"):
                link_for = lambda item: cite_link(item, shared["refs"], zot)
                out = citation_html(q.get("cite", [""])[0], shared["lib"], link_for)
                if not out:
                    self._send(404, b"unknown key")
                elif u.path == "/cite.html":
                    self._send(200, out.encode(), "text/html; charset=utf-8")
                else:                                  # same citation, without the links
                    self._send(200, html.unescape(re.sub(r"<[^>]+>", "", out)).encode())
            elif u.path == "/poke":
                poke.set()
                self._send(204)
            elif u.path == "/ping":
                self._send(200, b"zotion")
            else:
                self._send(404)

        def log_message(self, *a):
            pass

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        log(f"instant-citation server not started on port {port}: {e}")
        return False
    threading.Thread(target=srv.serve_forever, daemon=True, name="zotion-local").start()
    return True


def rewrite_rich_text(rich: list[dict], lib: Library, link_for, picked: dict | None = None,
                      searches: dict | None = None) -> tuple[list[dict], list[str], list[str], bool]:
    """Replace citation placeholders inside text segments.
    picked: {search text: item} chosen from a pick list.
    searches: filled with {search text: matches} for [?…] that didn't resolve to one paper.
    Returns (new_rich_text, cited_keys_in_order, unresolved_keys, changed)."""
    picked = picked or {}
    searches = searches if searches is not None else {}
    new, cited, unresolved, changed = [], [], [], False
    for seg in rich:
        href = (seg.get("text") or {}).get("link") or {}
        m = KEY_MARK.search(href.get("url", "") if isinstance(href, dict) else "")
        if seg.get("type") == "text" and m:
            cited.append(m.group(1))          # an existing, already formatted citation
            label = seg["text"].get("content", "")
            if ";" in label:                  # older versions linked "(A; B)" to A only
                for lbl, it in lib.labels().items():
                    if lbl in label and it["key"] != m.group(1):
                        cited.append(it["key"])
        if seg.get("type") != "text":
            new.append(_clean(seg))
            continue
        text = seg["text"]["content"]
        out, pos, touched = [], 0, False
        events = []
        for bm in BRACKET.finditer(text):
            parsed = parse_bracket(bm.group(1), lib)
            if parsed is None:
                continue
            parts, missing = parsed
            unresolved += missing
            if parts and not missing:
                events.append((bm.start(), bm.end(), citation_segments(parts), [p[2] for p in parts]))
        for sm in SEARCH.finditer(text):
            raw = sm.group(1)
            q, loc = split_search(raw)
            item = picked.get(raw)
            if item is None:
                matches = lib.search(q)
                if len(matches) != 1:
                    searches[raw] = matches
                    continue
                item = matches[0]
            events.append((sm.start(), sm.end(), citation_segments([("", False, item, loc)]), [item]))
        taken = [(s, e) for s, e, *_ in events]
        for nm in BARE.finditer(text):
            if any(s <= nm.start() < e for s, e in taken):
                continue
            key = nm.group(1).rstrip(".:")
            item = lib.resolve(key)
            if item:                          # unresolved bare @words are left alone (emails, handles)
                end = nm.start() + 1 + len(key)
                events.append((nm.start(), end, [(format_narrative(item), item)], [item]))
        for start, end, pieces, items in sorted(events, key=lambda e: e[0]):
            touched = True
            if start > pos:
                out.append(_with_text(seg, text[pos:start]))
            for piece, item in pieces:                 # each paper links to itself
                out.append(_with_text(seg, piece, link_for(item) if item else None, plain_piece=item is None))
            cited += [i["key"] for i in items]
            pos = end
        if touched:
            changed = True
            if pos < len(text):
                out.append(_with_text(seg, text[pos:]))
            new += out
        else:
            new.append(_clean(seg))
    return new, cited, unresolved, changed


def _clean(seg: dict) -> dict:
    """Strip read-only fields so a segment can be sent back to Notion."""
    t = seg["type"]
    out = {"type": t, t: seg[t]}
    if seg.get("annotations"):
        out["annotations"] = seg["annotations"]
    return out


def _with_text(seg: dict, content: str, link: str | None = None, plain_piece: bool = False) -> dict:
    s = _clean(seg)
    s["text"] = {"content": content}
    old = (seg.get("text") or {}).get("link")
    if link:
        s["text"]["link"] = {"url": link}
    elif old and not plain_piece:
        s["text"]["link"] = old
    return s


# --------------------------------------------------------------------------- Notion

def notion_id(ref: str) -> str:
    m = re.search(r"([0-9a-f]{32})(?:[?#].*)?$", ref.replace("-", ""))
    if not m:
        sys.exit(f"Can't read a Notion id from {ref!r}")
    h = m.group(1)
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


class RateLimiter:
    """Token bucket: Notion allows ~3 requests/second on average, with short bursts."""

    def __init__(self, rate: float = 3.0, burst: int = 8, clock=time.monotonic, sleep=time.sleep):
        import threading
        self.rate, self.burst, self.clock, self.sleep = rate, burst, clock, sleep
        self.tokens, self.last = float(burst), clock()
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = self.clock()
            self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens < 1:
                pause = (1 - self.tokens) / self.rate
                self.sleep(pause)
                self.last = self.clock()
                self.tokens = 0.0
            else:
                self.tokens -= 1


class Notion:
    def __init__(self, cfg: Config):
        if not cfg.notion_token:
            sys.exit("Missing notion_token")
        self.limit = RateLimiter()
        self.s = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=8)
        self.s.mount("https://", adapter)
        self.s.headers.update({"Authorization": f"Bearer {cfg.notion_token}",
                               "Notion-Version": NOTION_VERSION,
                               "Content-Type": "application/json"})

    def call(self, method: str, path: str, body: dict | None = None, **params) -> dict:
        self.limit.wait()
        r = _request(self.s, method, "https://api.notion.com/v1" + path,
                     json=body if body is not None else None, params=params or None)
        return r.json()

    def children(self, block_id: str) -> list[dict]:
        out, cursor = [], None
        while True:
            params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            r = self.call("GET", f"/blocks/{block_id}/children", **params)
            out += r["results"]
            if not r.get("has_more"):
                return out
            cursor = r["next_cursor"]

    def query_all(self, db: str) -> list[dict]:
        out, cursor = [], None
        while True:
            body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            r = self.call("POST", f"/databases/{db}/query", body)
            out += r["results"]
            if not r.get("has_more"):
                return out
            cursor = r["next_cursor"]

    def reference_pages(self, db: str | None) -> dict[str, str]:
        if not db:
            return {}
        pages = {}
        for p in self.query_all(notion_id(db)):
            prop = p["properties"].get("Zotero Key", {}).get("rich_text", [])
            if prop:
                pages[plain(prop)] = p["id"]
        return pages


SCHEMA = {
    "Title": {"title": {}},
    "Authors": {"rich_text": {}},
    "Year": {"number": {}},
    "Item Type": {"select": {}},
    "Publication": {"rich_text": {}},
    "Citation": {"rich_text": {}},
    "Bibliography": {"rich_text": {}},
    "Citation Key": {"rich_text": {}},
    "Zotero Key": {"rich_text": {}},
    "Zotero Version": {"number": {}},
    "DOI": {"url": {}},
    "URL": {"url": {}},
    "Zotero": {"url": {}},
    "Tags": {"multi_select": {}},
}


def page_properties(item: dict, zot: Zotero) -> dict:
    d = item["data"]
    pub = d.get("publicationTitle") or d.get("bookTitle") or d.get("proceedingsTitle") \
        or d.get("websiteTitle") or d.get("publisher") or ""
    props = {
        "Title": {"title": rt(d.get("title") or "(untitled)")[:1]},
        "Authors": {"rich_text": rt(authors(item))[:1]},
        "Year": {"number": year(item)},
        "Item Type": {"select": {"name": d["itemType"]}},
        "Publication": {"rich_text": rt(pub)[:1]},
        "Citation": {"rich_text": rt(strip_html(item.get("citation")))[:1]},
        "Bibliography": {"rich_text": html_to_rich_text(item.get("bib") or "")[:100]},
        "Citation Key": {"rich_text": rt(citekey(item) or item["key"])[:1]},
        "Zotero Key": {"rich_text": rt(item["key"])},
        "Zotero Version": {"number": item.get("version")},
        "DOI": {"url": f"https://doi.org/{d['DOI']}" if d.get("DOI") else None},
        "URL": {"url": d.get("url") or None},
        "Zotero": {"url": f"{zot.web}/{item['key']}"},
        "Tags": {"multi_select": [{"name": t["tag"][:100].replace(",", " ")} for t in d.get("tags", [])][:100]},
    }
    return props


# --------------------------------------------------------------------------- commands

def cmd_setup(cfg: Config, args):
    notion = Notion(cfg)
    body = {
        "parent": {"type": "page_id", "page_id": notion_id(args.parent)},
        "title": rt(args.title),
        "properties": SCHEMA,
    }
    db = notion.call("POST", "/databases", body)
    print(f"Created database {db['id']}\n  {db.get('url', '')}")
    print(f'\nAdd to zotion.toml:\nnotion_database_id = "{db["id"]}"')


def cmd_sync(cfg: Config, args):
    if not cfg.notion_database_id:
        sys.exit("Set notion_database_id first (run `zotion setup`).")
    zot, notion = Zotero(cfg), Notion(cfg)
    db = notion_id(cfg.notion_database_id)
    col = zot.collection_key(args.collection) if args.collection else None
    items = zot.items(col)
    existing = {}
    for p in notion.query_all(db):
        key = plain(p["properties"].get("Zotero Key", {}).get("rich_text", []))
        if key:
            ver = p["properties"].get("Zotero Version", {}).get("number")
            existing[key] = (p["id"], ver)
    created = updated = skipped = 0
    for it in items:
        props = page_properties(it, zot)
        if it["key"] in existing:
            pid, ver = existing[it["key"]]
            if ver == it.get("version") and not args.force:
                skipped += 1
                continue
            notion.call("PATCH", f"/pages/{pid}", {"properties": props})
            updated += 1
        else:
            body = {"parent": {"database_id": db}, "properties": props}
            abstract = it["data"].get("abstractNote")
            if abstract:
                body["children"] = [
                    {"object": "block", "type": "heading_3", "heading_3": {"rich_text": rt("Abstract")}},
                    {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rt(abstract)[:100]}},
                ]
            notion.call("POST", "/pages", body)
            created += 1
        print(f"  {it['key']}  {(it['data'].get('title') or '')[:70]}")
    print(f"Done: {created} created, {updated} updated, {skipped} unchanged.")


def cmd_find(cfg: Config, args):
    """Searches the local copy of your library: instant after the first run."""
    lib = Zotero(cfg).library_index()
    hits = lib.search(" ".join(args.query))
    for it in hits[:25]:
        print(f"@{citekey(it) or it['key']:<28} {strip_html(it.get('citation')):<30} {(it['data'].get('title') or '')[:70]}")
    if len(hits) > 25:
        print(f"…and {len(hits) - 25} more. Add a word or the year to narrow it.")
    if not hits:
        print("No paper matches. Try fewer or different words.")
    elif not any(citekeys(it) for it in hits):
        print("\nThese are Zotero item keys (they work in [@…] too). To see your Better BibTeX keys,\n"
              "open Zotero once with Better BibTeX installed and run this again.")


_POOL = None


def fetch_tree(notion: "Notion", page: str) -> list[dict]:
    """Every block on the page in document order, each with b["_parent"].
    Nested children (toggles, columns, callouts…) are fetched in parallel, level by level."""
    global _POOL
    from concurrent.futures import ThreadPoolExecutor
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="zotion")
    kids = {page: notion.children(page)}
    level = [page]
    while level:
        nxt = [b["id"] for pid in level for b in kids[pid]
               if b.get("has_children") and b["type"] not in ("child_page", "child_database", "synced_block")]
        for bid, res in zip(nxt, _POOL.map(notion.children, nxt)):
            kids[bid] = res
        level = nxt
    out = []

    def dfs(pid):
        for b in kids.get(pid, []):
            b["_parent"] = pid
            out.append(b)
            dfs(b["id"])
    dfs(page)
    return out


def _walk(notion: Notion, block_id: str, children: list[dict] | None = None):
    for b in children if children is not None else notion.children(block_id):
        b["_parent"] = block_id
        yield b
        if b.get("has_children") and b["type"] not in ("child_page", "child_database", "synced_block"):
            yield from _walk(notion, b["id"])


@dataclass
class PageResult:
    edits: int = 0
    pending: int = 0                 # blocks with citations left alone because they were just edited
    references: int = 0
    unresolved: set = field(default_factory=set)
    no_match: set = field(default_factory=set)       # [?…] searches that matched nothing
    choices: list = field(default_factory=list)      # (search, n matches) pick lists created
    bibliography_changed: bool = False


def _parse_time(s: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


PICK_MARK = re.compile(r"#zotion-pick:([0-9a-z]+):([A-Z0-9]{8}|MORE):(.*)$")
MAX_CHOICES = 8


def _pick_marker(block: dict) -> tuple[str, str, str] | None:
    """(source block id, item key or MORE, search text) for a pick-list entry."""
    if block["type"] != "to_do":
        return None
    from urllib.parse import unquote
    for seg in block["to_do"].get("rich_text", []):
        url = (((seg.get("text") or {}).get("link")) or {}).get("url", "")
        m = PICK_MARK.search(url)
        if m:
            return m.group(1), m.group(2), unquote(m.group(3))
    return None


def pick_list_blocks(src_id: str, raw: str, matches: list[dict], zot: "Zotero") -> list[dict]:
    from urllib.parse import quote
    src = src_id.replace("-", "")
    mark = lambda key: f"#zotion-pick:{src}:{key}:{quote(raw, safe='')}"
    out = []
    for it in matches[:MAX_CHOICES]:
        d = it["data"]
        pub = d.get("publicationTitle") or d.get("bookTitle") or ""
        label = f"{strip_html(it.get('citation'))} {d.get('title') or '(untitled)'}" + (f". {pub}" if pub else "")
        out.append(rt(label[:1900], link=f"{zot.web}/{it['key']}{mark(it['key'])}"))
    if len(matches) > MAX_CHOICES:
        out.append(rt(f"…and {len(matches) - MAX_CHOICES} more for “{raw}”. Add a word or the year to narrow it.",
                      link=f"https://www.zotero.org/{mark('MORE')}"))
    out[0] = rt(f"Which paper for [?{raw}]? Tick one: ", italic=True) + out[0]
    return [{"object": "block", "type": "to_do", "to_do": {"rich_text": r, "checked": False}} for r in out]


def process_page(cfg: Config, notion: "Notion", zot: "Zotero", lib: Library, ref_pages: dict,
                 page: str, dry_run=False, bibliography=True, settle: float | None = None,
                 now: float | None = None, ready=None) -> PageResult:
    """Format citations on one page, handle [?search] pick lists, and refresh References.
    settle: leave blocks alone if edited less than this many seconds ago
    (Notion timestamps are rounded down to the minute, so 60 s is added)."""
    link_for = lambda item: cite_link(item, ref_pages, zot)
    res = PageResult()
    cited: list[str] = []
    heading = cfg.references_heading.strip().lower()
    blocks = fetch_tree(notion, page)
    top = [b for b in blocks if b["_parent"] == page]
    known = lib.bib_texts()
    skip = {b["id"] for b in references_section(top, heading, known)[1]}
    now = now if now is not None else time.time()

    # pick lists already on the page: {(source block, search text): {"ids": [...], "item": chosen}}
    groups: dict[tuple[str, str], dict] = {}
    for b in blocks:
        mk = _pick_marker(b)
        if mk:
            g = groups.setdefault((mk[0], mk[2]), {"ids": [], "blocks": [], "item": None})
            g["ids"].append(b["id"])
            g["blocks"].append(b)
            if b["to_do"].get("checked") and mk[1] != "MORE" and mk[1] in lib.by_key:
                g["item"] = lib.by_key[mk[1]]
    pick_ids = {i for g in groups.values() for i in g["ids"]}
    keep_groups: set = set()

    for b in blocks:
        t = b["type"]
        if b["id"] in pick_ids:
            if ready is not None:
                ready(b)                     # a tick counts as activity on the page
            continue
        if t not in RICH_TEXT_BLOCKS or b["id"] in skip:
            continue
        rich = b[t].get("rich_text", [])
        if t in HEADINGS and plain(rich).strip().lower() == heading:
            continue
        src = b["id"].replace("-", "")
        picked = {raw: g["item"] for (s_, raw), g in groups.items() if s_ == src and g["item"]}
        searches: dict = {}
        new, keys, missing, changed = rewrite_rich_text(rich, lib, link_for, picked, searches)
        cited += keys
        res.unresolved |= set(missing)
        if ready is not None:
            fresh = not ready(b)             # live mode: text unchanged for a few seconds?
        else:
            fresh = settle is not None and bool(b.get("last_edited_time")) and \
                now - _parse_time(b["last_edited_time"]) < settle + 60
        if fresh:
            # you may still be typing here: change nothing, keep its pick lists
            keep_groups |= {k for k in groups if k[0] == src}
            res.pending += bool(changed or searches)
            continue
        if changed:
            if dry_run:
                print(f"  would edit: {plain(rich)[:80]!r} -> {plain(new)[:80]!r}")
            else:
                notion.call("PATCH", f"/blocks/{b['id']}", {t: {"rich_text": new}})
            res.edits += 1
        for raw, matches in searches.items():
            if (src, raw) in groups:
                keep_groups.add((src, raw))   # list already shown, waiting for your tick
            elif not matches:
                res.no_match.add(raw)
            elif dry_run:
                print(f"  would list {len(matches)} matches for [?{raw}]")
            else:
                notion.call("PATCH", f"/blocks/{b['_parent']}/children",
                            {"children": pick_list_blocks(b["id"], raw, matches, zot), "after": b["id"]})
                res.choices.append((raw, len(matches)))

    # lists whose citation was picked, or whose [?…] you edited away, are removed
    for k, g in groups.items():
        if k in keep_groups or dry_run:
            continue
        for blk in g["blocks"]:
            safe_delete(notion, blk, "pick list no longer needed")
        res.edits += 1

    order = list(dict.fromkeys(k for k in cited if k in lib.by_key))
    res.references = len(order)
    if bibliography and not dry_run:
        res.bibliography_changed = write_bibliography(
            notion, page, [lib.by_key[k] for k in order], cfg, link_for,
            quiet=settle is not None or ready is not None, top=top, known=known)
    return res


def cmd_cite(cfg: Config, args):
    zot, notion = Zotero(cfg), Notion(cfg)
    print("Loading Zotero library…")
    lib = zot.library_index()
    ref_pages = notion.reference_pages(cfg.notion_database_id)
    r = process_page(cfg, notion, zot, lib, ref_pages, notion_id(args.page),
                     dry_run=args.dry_run, bibliography=not args.no_bibliography)
    print(f"{r.edits} block(s) {'to edit' if args.dry_run else 'edited'}, {r.references} distinct reference(s).")
    if r.unresolved:
        print("Not found in Zotero (left as typed): " + ", ".join(sorted(r.unresolved)))
    for raw, n in r.choices:
        print(f"[?{raw}]: {n} matches, listed under the sentence. Tick one and run cite again.")
    if r.no_match:
        print("No paper matches: " + ", ".join(f"[?{q}]" for q in sorted(r.no_match)))


# --------------------------------------------------------------------------- live watcher

def notify(title: str, message: str):
    """macOS notification; silently does nothing elsewhere."""
    if sys.platform != "darwin":
        return
    import subprocess
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osascript", "-e", f'display notification "{esc(message)}" with title "{esc(title)}"'],
                   capture_output=True)


def log(msg: str):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def changed_pages(notion: "Notion", cfg: Config, since: float) -> list[tuple[str, float, str]]:
    """(page id, last edited, title) for pages edited after `since`."""
    out = []
    if cfg.watch_pages:
        for ref in cfg.watch_pages:
            p = notion.call("GET", f"/pages/{notion_id(ref)}")
            out.append(p)
    else:
        cursor = None
        while True:
            body = {"filter": {"property": "object", "value": "page"},
                    "sort": {"direction": "descending", "timestamp": "last_edited_time"},
                    "page_size": 50, **({"start_cursor": cursor} if cursor else {})}
            r = notion.call("POST", "/search", body)
            fresh = [p for p in r["results"] if _parse_time(p["last_edited_time"]) >= since]
            out += fresh
            if len(fresh) < len(r["results"]) or not r.get("has_more"):
                break
            cursor = r["next_cursor"]
    refs_db = notion_id(cfg.notion_database_id).replace("-", "") if cfg.notion_database_id else None
    result = []
    for p in out:
        if p.get("archived") or p.get("in_trash"):
            continue
        parent = p.get("parent", {})
        if refs_db and (parent.get("database_id") or "").replace("-", "") == refs_db:
            continue                          # the synced reference pages themselves
        title = next((plain(v["title"]) for v in p.get("properties", {}).values() if v.get("type") == "title"), "")
        result.append((p["id"], _parse_time(p["last_edited_time"]), title or "(untitled)"))
    return [r for r in result if r[1] >= since]


def cmd_watch(cfg: Config, args):
    """Two speeds. Every `interval` s, ask Notion which pages were edited recently and
    mark them hot. Every `fast` s, re-read each hot page; a paragraph is formatted once
    its text has stayed the same for `quiet` s, so you are done typing it."""
    zot, notion = Zotero(cfg), Notion(cfg)
    fast, quiet, interval = args.fast, args.quiet, args.interval
    hot_for = args.hot_minutes * 60
    log(f"Watching {'pages: ' + ', '.join(cfg.watch_pages) if cfg.watch_pages else 'all pages shared with the integration'}: "
        f"active pages every {fast:g}s, formatting after {quiet:g}s without typing (style: {cfg.style})")
    hot: dict[str, dict] = {}                 # page id -> {"until": t, "title": str}
    # Pages edited in the last few hours. Each gets one cheap read every few seconds,
    # so the moment you touch one again it goes hot, without waiting on Notion's
    # search index (which can lag by 10–20 s).
    warm: dict[str, dict] = {}                # page id -> {"sig", "next", "seen", "title"}
    warm_keep = args.warm_hours * 3600
    stable: dict[tuple, tuple] = {}           # (page, block) -> (text signature, unchanged since)

    def make_warm(pid, title, seen):
        if pid not in warm:
            warm[pid] = {"sig": None, "next": 0.0, "title": title, "seen": seen}
        warm[pid]["seen"] = max(warm[pid]["seen"], seen)
        if len(warm) > args.warm_max:         # keep only the most recently edited pages
            for old_pid in sorted(warm, key=lambda k: warm[k]["seen"])[:len(warm) - args.warm_max]:
                warm.pop(old_pid, None)
    told: set[tuple[str, str]] = set()
    since = time.time() - args.lookback * 60
    last_discover = 0.0

    # The Zotero library and the references database are refreshed in a background
    # thread, so checking pages never waits on them.
    import threading
    shared = {"lib": zot.library_index(), "refs": notion.reference_pages(cfg.notion_database_id)}
    stop = threading.Event()

    def refresher():
        last_refs = time.time()
        while not stop.wait(20):
            try:
                shared["lib"] = zot.library_index()
                if time.time() - last_refs > 120:
                    shared["refs"] = notion.reference_pages(cfg.notion_database_id)
                    last_refs = time.time()
            except (requests.RequestException, SystemExit) as e:
                log(f"library refresh failed (will retry): {e}")
    threading.Thread(target=refresher, daemon=True, name="zotion-refresh").start()
    poke = threading.Event()
    if start_local_server(cfg.local_port, shared, zot, poke):
        log(f"instant citations: listening on 127.0.0.1:{cfg.local_port}")

    while True:
        started = time.time()
        lib, ref_pages = shared["lib"], shared["refs"]
        try:
            now = time.time()
            if now - last_discover >= interval:
                check_from, since = since - 120, now     # overlap: Notion times are per-minute
                for pid, edited, title in changed_pages(notion, cfg, check_from):
                    if now - edited < hot_for or pid in hot:
                        hot.setdefault(pid, {"title": title})["until"] = now + hot_for
                        hot[pid]["title"] = title or hot[pid].get("title", "")
                    elif now - edited < warm_keep:
                        make_warm(pid, title, edited)
                for ref in cfg.watch_pages:              # listed pages are always hot
                    hot.setdefault(notion_id(ref), {"title": ""})["until"] = now + hot_for
                last_discover = now

            if poke.is_set():                            # a citation was just pasted somewhere
                poke.clear()
                for w in warm.values():
                    w["next"] = 0.0

            # warm pages: one read of the top-level blocks; any change makes the page hot
            spacing = args.warm_every * max(1.0, len(warm) / 5)    # stays under ~1 call/s
            for pid in list(warm):
                w = warm[pid]
                if pid in hot or time.time() < w["next"]:
                    continue
                if time.time() - w["seen"] > warm_keep:
                    warm.pop(pid)
                    continue
                w["next"] = time.time() + spacing
                try:
                    sig = tuple(_signature(b) for b in notion.children(pid))
                except SystemExit:
                    warm.pop(pid)
                    continue
                if w["sig"] is not None and sig != w["sig"]:
                    hot[pid] = {"title": w["title"], "until": time.time() + hot_for}
                    w["seen"] = time.time()
                w["sig"] = sig

            for pid in list(hot):
                info, activity = hot[pid], [0]

                def ready(b, pid=pid, activity=activity):
                    t = b["type"]
                    sig = (t, plain(b[t].get("rich_text", [])), bool(b[t].get("checked")))
                    prev = stable.get((pid, b["id"]))
                    if prev is None or prev[0] != sig:
                        stable[(pid, b["id"])] = (sig, time.time())
                        activity[0] += prev is not None   # a real edit, not a first sighting
                        return False
                    return time.time() - prev[1] >= quiet

                try:
                    r = process_page(cfg, notion, zot, lib, ref_pages, pid, ready=ready)
                except SystemExit as e:                  # page deleted or no longer shared
                    log(f"skip {info.get('title') or pid}: {e}")
                    hot.pop(pid, None)
                    continue
                title = info.get("title") or pid
                if activity[0] or r.pending or r.edits:
                    info["until"] = time.time() + hot_for  # still being worked on
                elif time.time() > info["until"]:
                    hot.pop(pid, None)            # quiet for a while: back to warm
                    for k in [k for k in stable if k[0] == pid]:
                        del stable[k]
                    make_warm(pid, info.get("title", ""), time.time())
                    warm[pid]["sig"] = None
                    continue
                if r.edits or r.bibliography_changed:
                    log(f"{title}: {r.edits} change(s), {r.references} reference(s)"
                        f"{', bibliography updated' if r.bibliography_changed else ''}")
                for raw, n in r.choices:
                    log(f"{title}: [?{raw}] matches {n} papers, pick list added")
                for raw in r.no_match:
                    if (pid, "?" + raw) not in told:
                        told.add((pid, "?" + raw))
                        log(f"{title}: no paper matches [?{raw}]")
                        notify("zotion", f"No paper in your Zotero library matches “{raw}”")
                for key in r.unresolved:
                    if (pid, key) not in told:
                        told.add((pid, key))
                        log(f"{title}: @{key} not found in Zotero")
                        notify("zotion", f"@{key} isn't in your Zotero library ({title})")
        except (requests.RequestException, SystemExit) as e:
            log(f"error (will retry): {e}")
        except KeyboardInterrupt:
            stop.set()
            log("stopped")
            return
        try:
            # check again `fast` seconds after the last check started (no extra wait if it was slow)
            time.sleep(max(0.05, fast - (time.time() - started)))
        except KeyboardInterrupt:
            stop.set()
            log("stopped")
            return


CITE_SCRIPT = Path.home() / ".local" / "bin" / "zotion-cite"


def install_cite_script() -> Path:
    """Copy the instant-citation shell script to ~/.local/bin/zotion-cite."""
    from importlib.resources import files
    CITE_SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    CITE_SCRIPT.write_text(files("zotion").joinpath("zotion-cite.sh").read_text(encoding="utf-8"),
                           encoding="utf-8")
    CITE_SCRIPT.chmod(0o755)
    return CITE_SCRIPT


def cmd_install_hotkey(cfg: Config, args):
    path = install_cite_script()
    try:
        s = requests.Session()
        s.trust_env = False
        ok = s.get(f"http://127.0.0.1:{cfg.local_port}/cite.txt?cite=", timeout=2).status_code == 404
    except requests.RequestException:
        ok = False
    if not ok:
        print("! The zotion service isn't running this version yet, so citations would come out as [@key].\n"
              "  Run:  zotion uninstall-service && zotion install-service\n")
    print(f"""Installed {path}

Give it a keyboard shortcut (one time, about a minute):
  1. Open the Shortcuts app and click + to make a new shortcut. Name it "Insert citation".
  2. Search the actions for "Run Shell Script" and add it. Replace its text with:
         "{path}"
  3. Click the (i) Details button, then "Add Keyboard Shortcut", and press e.g. Control-Option-C.
  4. Let it paste for you: System Settings → Privacy & Security → Accessibility → +,
     press Cmd-Shift-G, type /usr/bin/osascript, Open, and switch it on.
     (Without this, the citation is copied and you press Cmd-V yourself.)

Then, in Notion: put the cursor where the citation goes, press the shortcut, type a
few words in Zotero's search bar, press Enter. The citation appears right away.
Keep `zotion install-service` running so citations are formatted and linked.""")


ZOTERO_LUA = "https://retorque.re/zotero-better-bibtex/exporting/zotero.lua"


def cmd_word(cfg: Config, args):
    """Export a Notion page to Word, with live Zotero citations."""
    import shutil
    import subprocess
    import tempfile
    from zotion.word import page_to_markdown

    notion, zot = Notion(cfg), Zotero(cfg)
    page = notion_id(args.page)
    meta = notion.call("GET", f"/pages/{page}")
    title = next((plain(v["title"]) for v in meta.get("properties", {}).values() if v.get("type") == "title"), "") or "Untitled"
    print(f"Reading “{title}” from Notion…")
    lib = zot.library_index()
    md, missing = page_to_markdown(fetch_tree(notion, page), page, title, lib,
                                   cfg.references_heading.strip().lower(), cfg.style)
    out = Path(args.output) if args.output else Path(re.sub(r'[\\/:*?"<>|]+', "-", title).strip() + ".docx")
    if missing:
        print("! No citation key for: " + ", ".join(sorted(missing)) + " (those stay as plain text). "
              "Is Zotero open with Better BibTeX?")
    if args.markdown:
        out = out.with_suffix(".md")
        out.write_text(md, encoding="utf-8")
        print(f"Wrote {out}")
        return

    pandoc = shutil.which("pandoc")
    if not pandoc:
        sys.exit("Needs pandoc: install it with  conda install -c conda-forge pandoc  (or  brew install pandoc), then run this again.")
    ver = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", subprocess.run([pandoc, "--version"], capture_output=True, text=True).stdout)
    if ver and tuple(int(x or 0) for x in ver.groups()) < (2, 16, 2):
        sys.exit("Needs pandoc 2.16.2 or newer: update it (conda update pandoc, or brew upgrade pandoc).")
    local = requests.Session()
    local.trust_env = False
    try:
        local.post(cfg.better_bibtex_url, timeout=3, json={"jsonrpc": "2.0", "id": 1, "method": "api.ready"}).raise_for_status()
    except requests.RequestException:
        sys.exit("Open Zotero (with Better BibTeX) first: it turns each citation into a live Zotero citation.")
    lua = cfg.cache_dir / "zotero.lua"
    if not lua.exists() or time.time() - lua.stat().st_mtime > 7 * 86400:
        try:
            r = requests.get(ZOTERO_LUA, timeout=30)
            r.raise_for_status()
            lua.parent.mkdir(parents=True, exist_ok=True)
            lua.write_bytes(r.content)
        except requests.RequestException as e:
            if not lua.exists():
                sys.exit(f"Couldn't download Better BibTeX's pandoc filter ({ZOTERO_LUA}): {e}")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "page.md"
        src.write_text(md, encoding="utf-8")
        cmd = [pandoc, "-s", str(src), "-f", "markdown", "-o", str(out.resolve()), f"--lua-filter={lua}"]
        if args.reference_doc:
            cmd.append(f"--reference-doc={Path(args.reference_doc).expanduser()}")
        r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit("pandoc failed:\n" + (r.stderr or r.stdout))
    n = len(re.findall(r"@[\w:.\-/]+", md))
    print(f"Wrote {out} with {n} live Zotero citation(s).\n"
          "In Word: Zotero tab → Document Preferences → OK (once), then Refresh.\n"
          "Then Add/Edit Bibliography where the references should go.")


def cmd_check(cfg: Config, args):
    """Check each connection zotion needs, in plain words. Exit code 1 if a required one fails."""
    ok = True

    def line(good: bool, text: str, required: bool = True):
        nonlocal ok
        print(("  ✓ " if good else ("  ✗ " if required else "  – ")) + text)
        if required and not good:
            ok = False

    s = requests.Session()
    zot = Zotero(cfg)
    try:
        r = zot.s.get(f"https://api.zotero.org/keys/{cfg.zotero_api_key}", timeout=15)
        good = r.status_code == 200
        line(good, "Zotero key works" if good else f"Zotero key rejected (HTTP {r.status_code}): check zotero_api_key")
        if good:
            r2 = zot.s.get(zot.base + "/items/top", params={"limit": 1, "format": "keys"}, timeout=15)
            line(r2.status_code == 200, "Zotero library found" if r2.status_code == 200 else
                 f"Zotero library {cfg.zotero_library_id} not reachable (HTTP {r2.status_code}): check zotero_library_id")
    except requests.RequestException as e:
        line(False, f"Can't reach zotero.org: {e}")
    if cfg.notion_token:
        try:
            r = s.get("https://api.notion.com/v1/users/me", timeout=15,
                      headers={"Authorization": f"Bearer {cfg.notion_token}", "Notion-Version": NOTION_VERSION})
            line(r.status_code == 200, "Notion token works" if r.status_code == 200 else
                 f"Notion token rejected (HTTP {r.status_code}): check notion_token")
        except requests.RequestException as e:
            line(False, f"Can't reach Notion: {e}")
    else:
        line(False, "No notion_token in the config")
    local = requests.Session()
    local.trust_env = False
    try:
        r = local.post(cfg.better_bibtex_url, timeout=3, json={"jsonrpc": "2.0", "id": 1, "method": "api.ready"})
        line(r.status_code == 200, "Better BibTeX answers (Zotero is open)" if r.status_code == 200 else
             "Zotero is open but Better BibTeX isn't installed", required=False)
    except requests.RequestException:
        line(False, "Zotero isn't open (needed for Better BibTeX keys and the citation shortcut)", required=False)
    try:
        good = local.get(f"http://127.0.0.1:{cfg.local_port}/ping", timeout=2).text == "zotion"
    except requests.RequestException:
        good = False
    line(good, "Live mode is running" if good else "Live mode isn't running (zotion install-service)", required=False)
    sys.exit(0 if ok else 1)


LABEL = "com.zotion.watch"


def cmd_install_service(cfg: Config, args):
    if sys.platform != "darwin":
        sys.exit("install-service is for macOS. On Linux, run `zotion watch` from a systemd user unit.")
    import plistlib
    import subprocess
    if not cfg.source_path:
        sys.exit("Put your settings in zotion.toml first, so the service can find them.")
    install_cite_script()                     # keep the hotkey script in step with this version
    plist = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    logf = Path.home() / "Library/Logs/zotion.log"
    # the bundled Mac app is its own program; a pip install runs through Python
    run = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "zotion"]
    prog = [*run, "--config", str(cfg.source_path),
            "watch", "--interval", str(args.interval), "--fast", str(args.fast), "--quiet", str(args.quiet)]
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": prog, "RunAtLoad": True, "KeepAlive": True,
        "WorkingDirectory": str(cfg.source_path.parent),
        "StandardOutPath": str(logf), "StandardErrorPath": str(logf),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
        "ThrottleInterval": 30,
    }))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain, str(plist)], capture_output=True)
    r = subprocess.run(["launchctl", "bootstrap", domain, str(plist)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"launchctl failed: {r.stderr.strip()}")
    print(f"Installed and started. It runs in the background and at every login.\n"
          f"  log:       tail -f {logf}\n  stop:      zotion uninstall-service")


def cmd_uninstall_service(cfg: Config, args):
    import subprocess
    plist = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(plist)], capture_output=True)
    if plist.exists():
        plist.unlink()
    print("Stopped and removed the background service.")


LIST_TYPES = {"numbered": "numbered_list_item", "bulleted": "bulleted_list_item", "plain": "paragraph"}


def bibliography_blocks(items: list[dict], link_for, kind: str = "numbered") -> list[dict]:
    btype = LIST_TYPES.get(kind, "numbered_list_item")
    entries = sorted(items, key=lambda i: strip_html(i.get("bib")).lower())
    blocks = []
    for it in entries:
        rich = html_to_rich_text(it.get("bib") or "") or rt(strip_html(it.get("citation")))
        rich = mark_entry(rich, it, link_for)
        blocks.append({"object": "block", "type": btype, btype: {"rich_text": rich[:100]}})
    return blocks


def ref_link(url: str, key: str) -> str:
    return url.split("#")[0] + f"#zotero-ref-{key}"


def mark_entry(rich: list[dict], item: dict, link_for) -> list[dict]:
    """Tie a References entry to its paper with a link on visible text (Notion drops
    links on invisible characters): the entry's own DOI or URL, which then opens that
    same address, or else a small ↗ at the end. The #zotero-ref- marker is how zotion
    knows the entry is one it wrote."""
    key = item["key"]
    for i in range(len(rich) - 1, -1, -1):
        seg = rich[i]
        text = seg["text"]["content"]
        if seg["text"].get("link"):
            seg["text"]["link"] = {"url": ref_link(seg["text"]["link"]["url"], key)}
            return rich
        found = list(URL_IN_TEXT.finditer(text))
        if found:
            m = found[-1]
            url = m.group(0).rstrip(".,;:)")
            a, b = m.start(), m.start() + len(url)
            ann = {"annotations": seg["annotations"]} if seg.get("annotations") else {}
            pieces = []
            if text[:a]:
                pieces.append({"type": "text", "text": {"content": text[:a]}, **ann})
            pieces.append({"type": "text", "text": {"content": url, "link": {"url": ref_link(url, key)}}, **ann})
            if text[b:]:
                pieces.append({"type": "text", "text": {"content": text[b:]}, **ann})
            return rich[:i] + pieces + rich[i + 1:]
    return rich + rt(" ↗", link=ref_link(link_for(item), key))


def is_reference_entry(block: dict, known: set[str] | None = None) -> bool:
    """True only for a References entry zotion wrote itself: a list item or paragraph,
    with nothing nested in it, carrying zotion's #zotero-ref- link (or, for entries
    older versions wrote, whose text is exactly one of your library's references).
    Anything else (your text, subpages, databases, images…) is never edited or removed."""
    t = block.get("type")
    if t not in LIST_TYPES.values() or block.get("has_children"):
        return False
    rich = block.get(t, {}).get("rich_text", [])
    for seg in rich:
        url = (((seg.get("text") or {}).get("link")) or {}).get("url", "")
        if REF_MARK.search(url):
            return True
    return bool(known) and _norm_ws(plain(rich)) in known


def references_section(top: list[dict], heading: str, known: set[str] | None = None) -> tuple[dict | None, list[dict]]:
    """The References heading among top-level blocks, and the entries zotion wrote
    under it (up to the next heading of the same or higher level, or a divider).
    Blocks you add there yourself, such as a new subpage, are left out, so they are
    never touched."""
    for i, b in enumerate(top):
        if b["type"] in HEADINGS and plain(b[b["type"]]["rich_text"]).strip().lower() == heading:
            level, body = HEADINGS[b["type"]], []
            for nb in top[i + 1:]:
                if (nb["type"] in HEADINGS and HEADINGS[nb["type"]] <= level) or nb["type"] == "divider":
                    break
                if is_reference_entry(nb, known):
                    body.append(nb)
            return b, body
    return None, []


NEVER_DELETE = {"child_page", "child_database", "synced_block", "link_to_page", "table", "column_list"}


def safe_delete(notion: "Notion", block: dict, why: str) -> bool:
    """Delete one block zotion created. Refuses pages, databases and anything with
    content nested inside, whatever the caller thinks, and logs every deletion."""
    if block.get("type") in NEVER_DELETE or block.get("has_children"):
        log(f"refused to delete a {block.get('type')} block ({block.get('id')}): {why}")
        return False
    notion.call("DELETE", f"/blocks/{block['id']}")
    log(f"deleted {block.get('type')} {block.get('id')}: {why}")
    return True


def _signature(block: dict) -> tuple:
    t = block["type"]
    rich = block.get(t, {}).get("rich_text", [])
    links = tuple(((s.get("text") or {}).get("link") or {}).get("url") for s in rich)
    return t, plain(rich), links


def write_bibliography(notion: Notion, page: str, items: list[dict], cfg: Config, link_for,
                       quiet: bool = False, top: list[dict] | None = None,
                       known: set[str] | None = None) -> bool:
    """Bring the References section up to date with as few API calls as possible:
    entries that are already right stay, changed ones are edited in place, new ones
    are inserted where they belong. Returns True if the page was changed."""
    from difflib import SequenceMatcher
    say = (lambda *_: None) if quiet else print
    if top is None:
        top = notion.children(page)
    h, old = references_section(top, cfg.references_heading.strip().lower(), known)
    blocks = bibliography_blocks(items, link_for, cfg.references_list)
    n = len(blocks)
    if h is None:
        if not blocks:
            return False
        notion.call("PATCH", f"/blocks/{page}/children", {"children": [
            {"object": "block", "type": "heading_2", "heading_2": {"rich_text": rt(cfg.references_heading)}},
            *blocks]})
        say(f"Added a {cfg.references_heading} section with {n} entr{'y' if n == 1 else 'ies'}.")
        return True
    a_sig, b_sig = [_signature(x) for x in old], [_signature(x) for x in blocks]
    if a_sig == b_sig:
        say(f"{cfg.references_heading} already up to date.")
        return False                          # untouched, so the watcher doesn't wake itself up

    prev = h["id"]                            # new blocks go right after this one

    def insert(new_blocks):
        nonlocal prev
        for i in range(0, len(new_blocks), 100):
            r = notion.call("PATCH", f"/blocks/{page}/children",
                            {"children": new_blocks[i:i + 100], "after": prev})
            prev = r["results"][-1]["id"]

    for op, i1, i2, j1, j2 in SequenceMatcher(None, a_sig, b_sig, autojunk=False).get_opcodes():
        if op == "equal":
            prev = old[i2 - 1]["id"]
            continue
        pairs = list(zip(range(i1, i2), range(j1, j2))) if op == "replace" else []
        for i, j in pairs:
            if old[i]["type"] == blocks[j]["type"]:       # same kind of block: edit its text
                t = old[i]["type"]
                notion.call("PATCH", f"/blocks/{old[i]['id']}", {t: {"rich_text": blocks[j][t]["rich_text"]}})
                prev = old[i]["id"]
            else:
                safe_delete(notion, old[i], "outdated References entry")
                insert([blocks[j]])
        for i in range(i1 + len(pairs), i2):
            safe_delete(notion, old[i], "reference no longer cited")
        if j1 + len(pairs) < j2:
            insert(blocks[j1 + len(pairs):j2])
    say(f"Updated {cfg.references_heading}: {n} entr{'y' if n == 1 else 'ies'}.")
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(prog="zotion", description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", help="path to zotion.toml")
    ap.add_argument("--style", help="CSL style id, e.g. apa, nature, chicago-author-date")
    from zotion import __version__
    ap.add_argument("--version", action="version", version=f"zotion {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("check", help="check that zotion can reach Zotero, Notion and Better BibTeX")
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("word", help="export a Notion page to Word (.docx) with live Zotero citations")
    s.add_argument("page", help="Notion page URL or id")
    s.add_argument("-o", "--output", help="file to write (default: the page title + .docx)")
    s.add_argument("--reference-doc", help="a .docx whose styles (fonts, margins) the output copies")
    s.add_argument("--markdown", action="store_true", help="only write the pandoc markdown, for checking")
    s.set_defaults(fn=cmd_word)

    s = sub.add_parser("setup", help="create the References database in Notion")
    s.add_argument("--parent", required=True, help="Notion page URL or id to hold the database")
    s.add_argument("--title", default="References")
    s.set_defaults(fn=cmd_setup)

    s = sub.add_parser("sync", help="push Zotero items into the Notion database")
    s.add_argument("--collection", help="Zotero collection name or key (default: whole library)")
    s.add_argument("--force", action="store_true", help="rewrite pages even if unchanged")
    s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("find", help="search Zotero and print citekeys")
    s.add_argument("query", nargs="+")
    s.set_defaults(fn=cmd_find)

    s = sub.add_parser("cite", help="format [@key] citations on a Notion page")
    s.add_argument("page", help="Notion page URL or id")
    s.add_argument("--dry-run", action="store_true", help="show what would change, write nothing")
    s.add_argument("--no-bibliography", action="store_true")
    s.set_defaults(fn=cmd_cite)

    s = sub.add_parser("watch", help="keep running and format citations as you write")
    s.add_argument("--fast", type=float, default=1, help="seconds between re-reads of pages you're editing (default 1)")
    s.add_argument("--quiet", type=float, default=2,
                   help="format a paragraph once its text has been unchanged this long (default 2 s)")
    s.add_argument("--interval", type=float, default=5, help="seconds between looks for newly edited pages (default 5)")
    s.add_argument("--hot-minutes", type=float, default=15,
                   help="keep re-reading a page this many minutes after its last change (default 15)")
    s.add_argument("--lookback", type=float, default=720,
                   help="on start, pick up pages edited in the last N minutes (default 720 = 12 h)")
    s.add_argument("--warm-hours", type=float, default=12,
                   help="keep an eye on pages edited in the last N hours (default 12)")
    s.add_argument("--warm-every", type=float, default=4,
                   help="seconds between cheap checks of those pages (default 4)")
    s.add_argument("--warm-max", type=int, default=10, help="most pages to keep an eye on (default 10)")
    s.set_defaults(fn=cmd_watch)

    s = sub.add_parser("install-service", help="macOS: run `watch` in the background, starting at login")
    s.add_argument("--interval", type=float, default=5)
    s.add_argument("--fast", type=float, default=1)
    s.add_argument("--quiet", type=float, default=2)
    s.set_defaults(fn=cmd_install_service)

    s = sub.add_parser("install-hotkey", help="macOS: instant citations from Zotero's picker with a keyboard shortcut")
    s.set_defaults(fn=cmd_install_hotkey)

    s = sub.add_parser("uninstall-service", help="macOS: stop and remove the background service")
    s.set_defaults(fn=cmd_uninstall_service)

    args = ap.parse_args(argv)
    cfg = Config.load(args.config)
    if args.style:
        cfg.style = args.style
    args.fn(cfg, args)


if __name__ == "__main__":
    main()
