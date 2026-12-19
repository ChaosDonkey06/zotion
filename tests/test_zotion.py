"""Offline tests: fake Zotero + fake Notion, run the real commands end to end."""
import copy
import itertools
import types
from pathlib import Path

import zotion.cli as z

ITEMS = [
    {"key": "AAAA1111", "version": 5, "data": {
        "itemType": "journalArticle", "title": "Climate drivers of dengue",
        "creators": [{"creatorType": "author", "firstName": "Mercedes", "lastName": "Pascual"},
                     {"creatorType": "author", "firstName": "Jaime", "lastName": "Cascante Vega"}],
        "date": "2020-03", "DOI": "10.1000/xyz", "extra": "Citation Key: pascual2020",
        "publicationTitle": "PNAS", "tags": [{"tag": "dengue"}], "abstractNote": "Abs."},
     "citation": "<span>(Pascual &amp; Cascante Vega, 2020)</span>",
     "bib": '<div class="csl-bib-body"><div class="csl-entry">Pascual, M., &amp; Cascante Vega, J. (2020). Climate drivers of dengue. <i>PNAS</i>. https://doi.org/10.1000/xyz</div></div>'},
    {"key": "BBBB2222", "version": 7, "data": {
        "itemType": "book", "title": "Ecology", "citationKey": "anderson1991",
        "creators": [{"creatorType": "author", "firstName": "Roy", "lastName": "Anderson"}],
        "date": "1991", "url": "https://example.org/book"},
     "citation": "<span>(Anderson, 1991)</span>",
     "bib": '<div class="csl-entry">Anderson, R. (1991). <i>Ecology</i>.</div>'},
    {"key": "NOTE0000", "version": 1, "data": {"itemType": "note"}},
]


class FakeZotero(z.Zotero):
    def _paged(self, path, **params):
        return copy.deepcopy(ITEMS), 10


class FakeNotion(z.Notion):
    def __init__(self, cfg, blocks):
        self.blocks = blocks           # parent id -> list of block dicts
        self.pages = []
        self.ids = (f"{i:08d}-0000-0000-0000-000000000000" for i in itertools.count(100))

    def call(self, method, path, body=None, **params):
        parts = path.strip("/").split("/")
        if method == "GET" and parts[0] == "blocks":
            return {"results": copy.deepcopy(self.blocks.get(parts[1], [])), "has_more": False}
        if method == "PATCH" and parts[0] == "blocks" and len(parts) == 2:
            for lst in self.blocks.values():
                for b in lst:
                    if b["id"] == parts[1]:
                        t = b["type"]
                        b[t]["rich_text"] = [dict(s, plain_text=s["text"]["content"]) if s["type"] == "text" else s
                                             for s in body[t]["rich_text"]]
            return {}
        if method == "DELETE":
            for lst in self.blocks.values():
                lst[:] = [b for b in lst if b["id"] != parts[1]]
            return {}
        if method == "PATCH" and parts[-1] == "children":
            lst = self.blocks.setdefault(parts[1], [])
            new = []
            for c in body["children"]:
                c = copy.deepcopy(c)
                c["id"] = next(self.ids)
                c["has_children"] = False
                t = c["type"]
                c[t]["rich_text"] = [dict(s, plain_text=s["text"]["content"]) for s in c[t]["rich_text"]]
                new.append(c)
            pos = len(lst) if "after" not in body else [b["id"] for b in lst].index(body["after"]) + 1
            lst[pos:pos] = new
            return {"results": new}
        if method == "POST" and path.endswith("/query"):
            return {"results": self.pages, "has_more": False}
        if method == "POST" and path == "/pages":
            self.pages.append({"id": next(self.ids), "properties": {
                "Zotero Key": {"rich_text": [dict(t, plain_text=t["text"]["content"])
                                             for t in body["properties"]["Zotero Key"]["rich_text"]]},
                "Zotero Version": body["properties"]["Zotero Version"]}})
            return {}
        if method == "PATCH" and parts[0] == "pages":
            return {}
        raise AssertionError((method, path))


def para(i, text, link=None):
    seg = {"type": "text", "text": {"content": text, "link": link}, "plain_text": text,
           "annotations": {"bold": False, "italic": False}}
    return {"id": i, "type": "paragraph", "has_children": False, "paragraph": {"rich_text": [seg]}}


PAGE = "11111111-2222-3333-4444-555555555555"


def run(tmp_path, blocks, fake_notion=None):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = fake_notion or FakeNotion(cfg, blocks)
    orig_z, orig_n = z.Zotero, z.Notion
    z.Zotero, z.Notion = FakeZotero, lambda c: fn
    try:
        z.cmd_cite(cfg, types.SimpleNamespace(page=PAGE, dry_run=False, no_bibliography=False))
    finally:
        z.Zotero, z.Notion = orig_z, orig_n
    return fn


def texts(fn):
    return [z.plain(b[b["type"]]["rich_text"]) for b in fn.blocks[PAGE]]


def test_end_to_end(tmp_path):
    blocks = {PAGE: [
        para("b1", "Dengue tracks ENSO [@pascual2020; @anderson1991, p. 4]. Email me@nyu.edu."),
        para("b2", "As @anderson1991 showed, and [see -@pascual2020]. Unknown [@nobody2000]."),
        {"id": "h1", "type": "heading_2", "has_children": False,
         "heading_2": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}},
        para("old", "stale entry"),
    ]}
    fn = run(tmp_path, blocks)
    t = texts(fn)
    assert t[0] == "Dengue tracks ENSO (Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4)\u200b. Email me@nyu.edu."
    assert t[1] == "As Anderson (1991) showed, and (see 2020). Unknown [@nobody2000]."
    assert t[2] == "References"
    assert t[3].startswith("Anderson, R. (1991). Ecology.")        # sorted, stale entry gone
    assert t[4].startswith("Pascual, M., & Cascante Vega, J. (2020)")
    assert len(t) == 5
    ital = [s for s in fn.blocks[PAGE][3]["paragraph"]["rich_text"] if s.get("annotations", {}).get("italic")]
    assert z.plain(ital) == "Ecology"
    link = fn.blocks[PAGE][0]["paragraph"]["rich_text"][1]["text"]["link"]["url"]
    assert link == "https://doi.org/10.1000/xyz#zotero-AAAA1111"

    # re-run: idempotent, and removing a citation drops it from the bibliography
    fn = run(tmp_path, None, fn)
    assert texts(fn)[:2] == t[:2] and len(texts(fn)) == 5
    fn.blocks[PAGE][1] = para("b2", "No citations here anymore.")
    fn.blocks[PAGE][0] = para("b1", "Only [@anderson1991].")
    fn = run(tmp_path, None, fn)
    assert texts(fn)[2:] == ["References", texts(fn)[3]] and texts(fn)[3].startswith("Anderson")


def test_new_references_section_and_sync(tmp_path):
    fn = run(tmp_path, {PAGE: [para("b1", "See [@AAAA1111].")]})
    assert texts(fn) == ["See (Pascual & Cascante Vega, 2020).", "References", texts(fn)[2]]

    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t",
                   notion_database_id="a" * 32, cache_dir=tmp_path)
    orig_z, orig_n = z.Zotero, z.Notion
    z.Zotero, z.Notion = FakeZotero, lambda c: fn
    try:
        args = types.SimpleNamespace(collection=None, force=False)
        z.cmd_sync(cfg, args)
        assert len(fn.pages) == 2                                     # note skipped
        z.cmd_sync(cfg, args)
        assert len(fn.pages) == 2                                     # upsert, no dupes
        # once synced, citations link to the Notion reference page
        fn.blocks[PAGE] = [para("b9", "Again [@anderson1991].")]
        cfg2 = cfg
        z.cmd_cite(cfg2, types.SimpleNamespace(page=PAGE, dry_run=False, no_bibliography=True))
        url = fn.blocks[PAGE][0]["paragraph"]["rich_text"][1]["text"]["link"]["url"]
        assert url.startswith("https://www.notion.so/") and url.endswith("#zotero-BBBB2222")
    finally:
        z.Zotero, z.Notion = orig_z, orig_n


def test_properties():
    zot = z.Zotero(z.Config(zotero_api_key="k", zotero_library_id="1"))
    p = z.page_properties(ITEMS[0], zot)
    assert z.plain(p["Authors"]["rich_text"]) == "Pascual, M.; Cascante Vega, J."
    assert p["Year"]["number"] == 2020 and p["DOI"]["url"] == "https://doi.org/10.1000/xyz"
    assert z.plain(p["Citation Key"]["rich_text"]) == "pascual2020"
    assert z.notion_id("https://www.notion.so/My-Page-0123456789abcdef0123456789abcdef?pvs=4") \
        == "01234567-89ab-cdef-0123-456789abcdef"


# ----------------------------------------------------------------- live watcher

class CountingNotion(FakeNotion):
    def __init__(self, cfg, blocks, pages_meta):
        super().__init__(cfg, blocks)
        self.meta = pages_meta
        self.writes = 0

    def call(self, method, path, body=None, **params):
        if method == "POST" and path == "/search":
            return {"results": copy.deepcopy(self.meta), "has_more": False}
        if method == "GET" and path.startswith("/pages/"):
            return copy.deepcopy(next(p for p in self.meta if p["id"] == path.split("/")[2]))
        if method in ("PATCH", "DELETE") and not path.startswith("/pages/"):
            self.writes += 1
        return super().call(method, path, body, **params)


def stamp(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:00.000Z")


def test_settle_and_no_self_wakeup(tmp_path):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    now = 1_800_000_000.0
    b = para("b1", "Typing [@anderson1991] now")
    b["last_edited_time"] = stamp(now - 5)                 # just edited
    fn = CountingNotion(cfg, {PAGE: [b]}, [])
    zot = FakeZotero(cfg)
    lib = zot.library_index()
    r = z.process_page(cfg, fn, zot, lib, {}, PAGE, settle=10, now=now)
    assert r.pending == 1 and r.edits == 0
    assert texts(fn)[0] == "Typing [@anderson1991] now"   # left alone while you type
    assert texts(fn)[1] == "References"                    # bibliography still kept current
    r = z.process_page(cfg, fn, zot, lib, {}, PAGE, settle=10, now=now + 90)
    assert r.edits == 1 and texts(fn)[0] == "Typing (Anderson, 1991) now"
    before = fn.writes
    r = z.process_page(cfg, fn, zot, lib, {}, PAGE, settle=10, now=now + 200)
    assert fn.writes == before and not r.bibliography_changed   # nothing to do -> zero writes


def test_watch_loop_one_cycle(tmp_path, monkeypatch):
    import time as _t
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t",
                   notion_database_id="d" * 32, cache_dir=tmp_path)
    old = _t.time() - 600
    b = para("b1", "Cite [@pascual2020; @nobody2000] and [@anderson1991].")
    b["last_edited_time"] = stamp(old)
    meta = [
        {"id": PAGE, "last_edited_time": stamp(_t.time() - 60), "parent": {"type": "workspace"},
         "properties": {"title": {"type": "title", "title": [{"plain_text": "Manuscript"}]}}},
        {"id": "ref-page", "last_edited_time": stamp(_t.time()), "parent": {"database_id": "d" * 32},
         "properties": {}},
    ]
    fn = CountingNotion(cfg, {PAGE: [b]}, meta)
    notes = []
    monkeypatch.setattr(z, "Zotero", FakeZotero)
    monkeypatch.setattr(z, "Notion", lambda c: fn)
    monkeypatch.setattr(z, "notify", lambda t, m: notes.append(m))
    monkeypatch.setattr(z.time, "sleep", lambda s: (_ for _ in ()).throw(KeyboardInterrupt))
    z.cmd_watch(cfg, types.SimpleNamespace(interval=20, settle=10, lookback=60))
    t = texts(fn)
    # the bracket with an unknown key is left as typed; the other is formatted
    assert t[0] == "Cite [@pascual2020; @nobody2000] and (Anderson, 1991)."
    assert t[1] == "References" and len(t) == 3            # only the formatted citation is listed
    assert notes and "nobody2000" in notes[0]
