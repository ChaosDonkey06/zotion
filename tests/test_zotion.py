"""Offline tests: fake Zotero + fake Notion, run the real commands end to end."""
import copy
import sys
import itertools
import types
from pathlib import Path

import zotion.cli as z

import pytest


@pytest.fixture(autouse=True)
def _no_real_zotero(monkeypatch):
    """Tests never talk to a Zotero app that happens to be running on this machine."""
    monkeypatch.setattr(z, "better_bibtex_keys", lambda keys, url: {})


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


def _notion_saves(rich):
    """Like the real Notion: text that is only invisible characters (a zero-width
    space) is not kept, links on it included."""
    out = []
    for seg in rich:
        if seg.get("type") == "text" and not seg["text"]["content"].replace("\u200b", ""):
            continue
        out.append(dict(seg, plain_text=seg["text"]["content"]) if seg.get("type") == "text" else seg)
    return out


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
                        b[t]["rich_text"] = _notion_saves(body[t]["rich_text"])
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
                c[t]["rich_text"] = _notion_saves(c[t]["rich_text"])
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


def zotion_entry(i, text, key, btype="paragraph"):
    """A References entry as zotion writes it: the text, then a hidden link to the paper."""
    segs = [{"type": "text", "text": {"content": text + " ", "link": None}, "plain_text": text + " "},
            {"type": "text", "text": {"content": "https://doi.org/x", "link": {"url": f"https://doi.org/x#zotero-ref-{key}"}},
             "plain_text": "https://doi.org/x"}]
    return {"id": i, "type": btype, "has_children": False, btype: {"rich_text": segs}}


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


def first_link(block):
    for seg in block[block["type"]]["rich_text"]:
        url = ((seg.get("text") or {}).get("link") or {}).get("url")
        if url:
            return url


def links(block):
    return [((x.get("text") or {}).get("link") or {}).get("url") for x in block[block["type"]]["rich_text"]
            if ((x.get("text") or {}).get("link") or {}).get("url")]


def texts(fn):
    return [z.plain(b[b["type"]].get("rich_text", [])) for b in fn.blocks[PAGE]]


def test_end_to_end(tmp_path):
    blocks = {PAGE: [
        para("b1", "Dengue tracks ENSO [@pascual2020; @anderson1991, p. 4]. Email me@nyu.edu."),
        para("b2", "As @anderson1991 showed, and [see -@pascual2020]. Unknown [@nobody2000]."),
        {"id": "h1", "type": "heading_2", "has_children": False,
         "heading_2": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}},
        zotion_entry("old", "Stale, S. (1900). No longer cited.", "ZZZZ9999"),
    ]}
    fn = run(tmp_path, blocks)
    t = texts(fn)
    assert t[0] == "Dengue tracks ENSO (Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4). Email me@nyu.edu."
    assert t[1] == "As Anderson (1991) showed, and (see 2020). Unknown [@nobody2000]."
    assert t[2] == "References"
    assert t[3].startswith("Anderson, R. (1991). Ecology.")        # sorted, stale zotion entry gone
    assert t[4].startswith("Pascual, M., & Cascante Vega, J. (2020)")
    assert len(t) == 5
    ital = [s for s in fn.blocks[PAGE][3]["numbered_list_item"]["rich_text"] if s.get("annotations", {}).get("italic")]
    assert z.plain(ital) == "Ecology"
    link = first_link(fn.blocks[PAGE][0])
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
        url = first_link(fn.blocks[PAGE][0])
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


def _run_watch(monkeypatch, cfg, fn, cycles, between=None, **kw):
    """Run the watch loop for a fixed number of fast cycles."""
    notes, n = [], [0]

    def fake_sleep(s):
        n[0] += 1
        if between:
            between(n[0])
        if n[0] >= cycles:
            raise KeyboardInterrupt

    monkeypatch.setattr(z, "Zotero", FakeZotero)
    monkeypatch.setattr(z, "Notion", lambda c: fn)
    monkeypatch.setattr(z, "notify", lambda t, m: notes.append(m))
    monkeypatch.setattr(z.time, "sleep", fake_sleep)
    args = dict(fast=3, quiet=0, interval=15, hot_minutes=15, lookback=720,
                warm_hours=12, warm_every=0, warm_max=10)
    args.update(kw)
    z.cmd_watch(cfg, types.SimpleNamespace(**args))
    return notes


def _watch_env(tmp_path, text):
    import time as _t
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t",
                   notion_database_id="d" * 32, cache_dir=tmp_path)
    meta = [
        {"id": PAGE, "last_edited_time": stamp(_t.time() - 60), "parent": {"type": "workspace"},
         "properties": {"title": {"type": "title", "title": [{"plain_text": "Manuscript"}]}}},
        {"id": "ref-page", "last_edited_time": stamp(_t.time()), "parent": {"database_id": "d" * 32},
         "properties": {}},
    ]
    return cfg, CountingNotion(cfg, {PAGE: [para("b1", text)]}, meta)


def test_watch_formats_within_two_cycles(tmp_path, monkeypatch):
    cfg, fn = _watch_env(tmp_path, "Cite [@pascual2020; @nobody2000] and [@anderson1991].")
    notes = _run_watch(monkeypatch, cfg, fn, cycles=2)
    t = texts(fn)
    # first look records the text, second look (3 s later, unchanged) formats it
    assert t[0] == "Cite [@pascual2020; @nobody2000] and (Anderson, 1991)."
    assert t[1] == "References" and len(t) == 3
    assert notes and "nobody2000" in notes[0]


def test_watch_waits_while_text_keeps_changing(tmp_path, monkeypatch):
    cfg, fn = _watch_env(tmp_path, "Typing [@anderson1991]")
    seen = []

    def between(i):
        seen.append(texts(fn)[0])
        if i <= 2:                                   # you keep typing for two cycles
            fn.blocks[PAGE][0] = para("b1", "Typing [@anderson1991]" + " more" * i)
    _run_watch(monkeypatch, cfg, fn, cycles=4, between=between)
    assert seen[:3] == ["Typing [@anderson1991]", "Typing [@anderson1991] more",
                        "Typing [@anderson1991] more more"]     # untouched while it changes
    assert texts(fn)[0] == "Typing (Anderson, 1991) more more"    # formatted once it settles


# ----------------------------------------------------------------- [?search] citations

EXTRA = {"key": "CCCC3333", "version": 9, "data": {
    "itemType": "journalArticle", "title": "Cholera dynamics and El Niño",
    "creators": [{"creatorType": "author", "firstName": "Mercedes", "lastName": "Pascual"}],
    "date": "2018", "publicationTitle": "Science"},
    "citation": "<span>(Pascual, 2018)</span>",
    "bib": '<div class="csl-entry">Pascual, M. (2018). Cholera dynamics and El Niño. <i>Science</i>.</div>'}


def _search_env(tmp_path, monkeypatch, blocks):
    monkeypatch.setattr(sys.modules[__name__], "ITEMS", ITEMS + [EXTRA])
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = CountingNotion(cfg, blocks, [])
    zot = FakeZotero(cfg)
    lib = zot.library_index()
    go = lambda **kw: z.process_page(cfg, fn, zot, lib, {}, PAGE, **kw)
    return fn, go


def test_search_single_and_none(tmp_path, monkeypatch):
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [
        para("b1", "Classic [?anderson] and [?pascual dengue, p. 3]. Odd [?zebra stripes]."),
    ]})
    r = go()
    assert texts(fn)[0] == "Classic (Anderson, 1991) and (Pascual & Cascante Vega, 2020, p. 3). Odd [?zebra stripes]."
    assert r.no_match == {"zebra stripes"} and not r.choices
    assert texts(fn)[1] == "References" and len(texts(fn)) == 4


def test_search_accents_and_year(tmp_path, monkeypatch):
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [para("b1", "[?pascual nino] and [?pascual 2020]")]})
    go(bibliography=False)
    assert texts(fn)[0] == "(Pascual, 2018) and (Pascual & Cascante Vega, 2020)"


def test_search_pick_list(tmp_path, monkeypatch):
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [
        para("b1", "ENSO matters [?pascual]."),
        para("b2", "Next paragraph."),
    ]})
    r = go()
    t = texts(fn)
    assert r.choices == [("pascual", 2)]
    assert t[0] == "ENSO matters [?pascual]."                     # left as typed
    assert t[1].startswith("Which paper for [?pascual]? Tick one: (Pascual & Cascante Vega, 2020)")  # newest first
    assert t[2].startswith("(Pascual, 2018) Cholera dynamics")
    assert t[3] == "Next paragraph."
    assert [b["type"] for b in fn.blocks[PAGE][1:3]] == ["to_do", "to_do"]
    assert "References" not in t                                  # nothing cited yet

    before = fn.writes
    r = go()                                                      # waiting: no duplicate list, no writes
    assert len(texts(fn)) == 4 and fn.writes == before and not r.choices

    fn.blocks[PAGE][2]["to_do"]["checked"] = True                 # you tick the 2018 paper
    go()
    t = texts(fn)
    assert t[0] == "ENSO matters (Pascual, 2018)."
    assert t[1] == "Next paragraph."                              # list removed
    assert t[2] == "References" and t[3].startswith("Pascual, M. (2018)")
    link = first_link(fn.blocks[PAGE][0])
    assert link.endswith("#zotero-CCCC3333")


def test_search_list_removed_when_you_edit_query(tmp_path, monkeypatch):
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [para("b1", "See [?pascual].")]})
    go()
    assert len(texts(fn)) == 3
    fn.blocks[PAGE][0] = para("b1", "See [?pascual cholera].")   # you narrow the search yourself
    go()
    assert texts(fn)[:2] == ["See (Pascual, 2018).", "References"]
    assert not any(b["type"] == "to_do" for b in fn.blocks[PAGE])


def test_search_waits_while_typing(tmp_path, monkeypatch):
    now = 1_800_000_000.0
    b = para("b1", "Typing [?pascual]")
    b["last_edited_time"] = stamp(now - 5)
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [b]})
    r = go(settle=10, now=now)
    assert r.pending == 1 and not r.choices and texts(fn) == ["Typing [?pascual]"]
    r = go(settle=10, now=now + 90)
    assert r.choices == [("pascual", 2)]


def test_references_numbered_and_migrates(tmp_path):
    # a page whose References were written as plain paragraphs by an older version
    blocks = {PAGE: [
        para("b1", "Cite [@anderson1991] and [@pascual2020]."),
        {"id": "h1", "type": "heading_2", "has_children": False,
         "heading_2": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}},
        zotion_entry("old", "Anderson, R. (1991). Ecology.", "BBBB2222"),
    ]}
    fn = run(tmp_path, blocks)
    refs = fn.blocks[PAGE][2:]
    assert [b["type"] for b in refs] == ["numbered_list_item", "numbered_list_item"]
    assert texts(fn)[2].startswith("Anderson") and texts(fn)[3].startswith("Pascual")
    fn = run(tmp_path, None, fn)                          # stable on re-run
    assert [b["type"] for b in fn.blocks[PAGE][2:]] == ["numbered_list_item"] * 2


def test_references_plain_option():
    items = [ITEMS[1]]
    blk = z.bibliography_blocks(items, lambda i: "https://x.org#zotero-" + i["key"], "plain")
    assert blk[0]["type"] == "paragraph"
    blk = z.bibliography_blocks(items, lambda i: "https://x.org#zotero-" + i["key"], "bulleted")
    assert blk[0]["type"] == "bulleted_list_item"


# ----------------------------------------------------------------- speed

def _many(n):
    out = []
    for i in range(n):
        out.append({"key": f"R{i:07d}", "version": 1, "data": {
            "itemType": "journalArticle", "title": f"Paper {i}", "date": "2010",
            "creators": [{"creatorType": "author", "firstName": "A", "lastName": f"Author{i:02d}"}],
            "extra": f"Citation Key: a{i}"},
            "citation": f"<span>(Author{i:02d}, 2010)</span>",
            "bib": f'<div class="csl-entry">Author{i:02d}, A. (2010). Paper {i}.</div>'})
    return out


class Calls(FakeNotion):
    def __init__(self, *a):
        super().__init__(*a)
        self.log = []

    def call(self, method, path, body=None, **params):
        self.log.append(method)
        return super().call(method, path, body, **params)


def test_references_updated_in_place(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "ITEMS", _many(30))
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = Calls(cfg, {PAGE: [para(f"p{i}", f"T [@a{i}].") for i in range(0, 20, 2)]})   # a0,a2,…,a18
    zot = FakeZotero(cfg)
    lib = zot.library_index()
    go = lambda: z.process_page(cfg, fn, zot, lib, {}, PAGE)
    refs = lambda: [t.split(",")[0] for t in texts(fn)[texts(fn).index("References") + 1:]]
    go()
    assert refs() == [f"Author{i:02d}" for i in range(0, 20, 2)]

    fn.log.clear()                            # one new citation in the middle of the list
    fn.blocks[PAGE].insert(0, para("n1", "New [@a5]."))
    go()
    assert refs() == sorted([f"Author{i:02d}" for i in range(0, 20, 2)] + ["Author05"])
    assert fn.log.count("DELETE") == 0
    assert fn.log.count("PATCH") == 2         # format the sentence + insert one entry

    fn.log.clear()                            # remove a citation: only that entry goes
    fn.blocks[PAGE] = [b for b in fn.blocks[PAGE] if b["id"] != "p8"]
    go()
    assert "Author08" not in refs() and len(refs()) == 10
    assert fn.log.count("DELETE") == 1 and fn.log.count("PATCH") == 0

    fn.log.clear()                            # nothing changed: only reads
    go()
    assert set(fn.log) == {"GET"}


def test_tree_fetch_keeps_document_order(tmp_path):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    tog = lambda i: {"id": i, "type": "toggle", "has_children": True,
                     "toggle": {"rich_text": [{"type": "text", "text": {"content": i}, "plain_text": i}]}}
    fn = FakeNotion(cfg, {PAGE: [para("a", "a"), tog("t1"), para("b", "b"), tog("t2")],
                          "t1": [para("t1a", "t1a"), tog("t3")], "t3": [para("t3a", "t3a")],
                          "t2": [para("t2a", "t2a")]})
    got = z.fetch_tree(fn, PAGE)
    assert [b["id"] for b in got] == ["a", "t1", "t1a", "t3", "t3a", "b", "t2", "t2a"]
    assert {b["id"]: b["_parent"] for b in got}["t3a"] == "t3"


def test_rate_limiter():
    t = [0.0]
    slept = []
    rl = z.RateLimiter(rate=3, burst=2, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    rl.wait(); rl.wait()                      # burst goes through
    assert slept == []
    rl.wait()                                 # then ~1/3 s per request
    assert abs(slept[0] - 1 / 3) < 1e-9
    t[0] += 10
    rl.wait()                                 # refilled after idling
    assert len(slept) == 1


def test_warm_page_goes_hot_without_search(tmp_path, monkeypatch):
    """A page edited hours ago is kept warm; editing it again is noticed by the cheap
    check, without waiting for Notion's search to report it."""
    import time as _t
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    meta = [{"id": PAGE, "last_edited_time": stamp(_t.time() - 7200), "parent": {"type": "workspace"},
             "properties": {"title": {"type": "title", "title": [{"plain_text": "Manuscript"}]}}}]
    fn = CountingNotion(cfg, {PAGE: [para("b1", "Draft text.")]}, meta)
    seen = []

    def between(i):
        seen.append(texts(fn)[0])
        if i == 1:                                   # you come back and add a citation
            fn.blocks[PAGE][0] = para("b1", "Draft text [@anderson1991].")
    _run_watch(monkeypatch, cfg, fn, cycles=3, between=between)
    assert texts(fn)[0] == "Draft text (Anderson, 1991)."


def test_find_uses_local_library(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys.modules[__name__], "ITEMS", ITEMS + [EXTRA])
    monkeypatch.setattr(z, "Zotero", FakeZotero)
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", cache_dir=tmp_path)
    z.cmd_find(cfg, types.SimpleNamespace(query=["pascual", "nino"]))
    out = capsys.readouterr().out
    assert "(Pascual, 2018)" in out and "dengue" not in out
    z.cmd_find(cfg, types.SimpleNamespace(query=["zebra"]))
    assert "No paper matches" in capsys.readouterr().out


# ----------------------------------------------------------------- Better BibTeX keys

def test_better_bibtex_keys_used_and_kept(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(z, "Zotero", FakeZotero)
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    monkeypatch.setattr(z, "better_bibtex_keys",
                        lambda keys, url: {"AAAA1111": "pascualClimateDriversDengue2020"})
    z.cmd_find(cfg, types.SimpleNamespace(query=["dengue"]))
    out = capsys.readouterr().out
    assert "@pascualClimateDriversDengue2020" in out            # Better BibTeX key shown

    lib = FakeZotero(cfg).library_index()
    assert lib.resolve("pascualClimateDriversDengue2020")["key"] == "AAAA1111"
    assert lib.resolve("pascual2020")["key"] == "AAAA1111"       # the pinned key still works too

    monkeypatch.setattr(z, "better_bibtex_keys", lambda keys, url: {})   # Zotero closed now
    lib = FakeZotero(cfg).library_index()
    assert lib.resolve("pascualClimateDriversDengue2020")["key"] == "AAAA1111"   # remembered

    fn = run(tmp_path, {PAGE: [para("b1", "See [@pascualClimateDriversDengue2020].")]})
    assert texts(fn)[0] == "See (Pascual & Cascante Vega, 2020)."


def test_better_bibtex_rpc_parsing(monkeypatch):
    sent = []

    class Resp:
        def __init__(self, data):
            self.data = data

        def json(self):
            return self.data

    def fake_post(self, url, **kw):
        sent.append(kw["json"])
        keys = kw["json"]["params"][0]
        return Resp({"jsonrpc": "2.0", "result": {("1:" + k if i % 2 else k): f"key{k}" for i, k in enumerate(keys)}})

    monkeypatch.setattr(z.requests.Session, "post", fake_post)
    monkeypatch.undo()                                          # use the real function here
    monkeypatch.setattr(z.requests.Session, "post", fake_post)
    keys = [f"K{i:07d}" for i in range(1203)]
    got = z.better_bibtex_keys(keys, "http://127.0.0.1:23119/better-bibtex/json-rpc")
    assert len(got) == 1203 and got["K0000001"] == "keyK0000001"
    assert [len(b["params"][0]) for b in sent] == [500, 500, 203]
    assert sent[0]["method"] == "item.citationkey"


def test_better_bibtex_zotero_closed(monkeypatch):
    monkeypatch.undo()
    def refuse(self, url, **kw):
        raise z.requests.ConnectionError("refused")
    monkeypatch.setattr(z.requests.Session, "post", refuse)
    assert z.better_bibtex_keys(["AAAA1111"], "http://127.0.0.1:23119/better-bibtex/json-rpc") == {}


# ----------------------------------------------------------------- instant citations (hotkey)

def _lib(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "ITEMS", ITEMS + [EXTRA])
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", cache_dir=tmp_path)
    zot = FakeZotero(cfg)
    return zot, zot.library_index()


def test_citation_html(tmp_path, monkeypatch):
    zot, lib = _lib(tmp_path, monkeypatch)
    link = lambda it: f"https://doi.org/x#zotero-{it['key']}"
    h = z.citation_html("[@pascual2020; @anderson1991, p. 4]", lib, link)
    assert h == ('(<a href="https://doi.org/x#zotero-AAAA1111">Pascual &amp; Cascante Vega, 2020</a>; '
                 '<a href="https://doi.org/x#zotero-BBBB2222">Anderson, 1991</a>, p. 4)')
    assert z.citation_html("[see -@CCCC3333]", lib, link) == \
        '(see <a href="https://doi.org/x#zotero-CCCC3333">2018</a>)'
    assert z.citation_html("[@nobody]", lib, link) is None
    assert z.citation_html("no citation", lib, link) is None


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_local_server(tmp_path, monkeypatch):
    import threading, urllib.request, urllib.parse, urllib.error
    zot, lib = _lib(tmp_path, monkeypatch)
    port, poke = _free_port(), threading.Event()
    assert z.start_local_server(port, {"lib": lib, "refs": {}}, zot, poke)
    get = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5)
    assert get("/ping").read() == b"zotion"
    body = get("/cite.html?cite=" + urllib.parse.quote("[@pascual2020]")).read().decode()
    assert body.startswith('(<a href="') and "#zotero-AAAA1111" in body
    assert body.endswith("Pascual &amp; Cascante Vega, 2020</a>)")
    try:
        get("/cite.html?cite=" + urllib.parse.quote("[@nobody]"))
        assert False, "expected 404"
    except urllib.error.HTTPError as e:
        assert e.code == 404
    get("/poke")
    assert poke.wait(2)


def _fake_cayw(picked, front_file=None):
    """A stand-in for Better BibTeX's Cite-as-you-Write endpoint. While you pick,
    Zotero comes to the front (written to front_file, like the real thing)."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse
    calls = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            calls.append(q)
            body = b"ready" if "probe" in q else picked.encode()
            if "probe" not in q and front_file is not None:
                front_file.write_text("org.zotero.zotero")
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    port = _free_port()
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{port}/better-bibtex/cayw", calls


def _run_script(tmp_path, cayw, zotion_url, keystrokes_allowed=True, focus_returns=True,
                clipboard_works=True, front_unknown=None):
    """Runs the real zotion-cite script with stand-ins for the macOS tools.
    front_unknown: None (macOS always says which app is in front), "start" (it can't
    tell at first, as seen from Shortcuts) or "always"."""
    import subprocess, os
    from importlib.resources import files
    script = tmp_path / "zotion-cite"
    script.write_text(files("zotion").joinpath("zotion-cite.sh").read_text(encoding="utf-8"), encoding="utf-8")
    script.chmod(0o755)
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    log, front = tmp_path / "osa.log", tmp_path / "front.txt"
    front.write_text("notion.id")                      # you're typing in Notion
    unknown = tmp_path / "front_unknown"
    if front_unknown == "start":
        unknown.write_text("once")
    elif front_unknown == "always":
        unknown.write_text("always")
    # what the front-app question answers
    # osascript and lsappinfo both stay silent while the flag exists; "once" is
    # cleared by the last question a single frontapp() asks (lsappinfo info)
    ask_front = 'if [ -f "{u}" ]; then exit 0; fi; cat "{f}"'.format(u=unknown, f=front)
    deny = "" if keystrokes_allowed else (
        'case "$2" in *keystroke*) echo "execution error: osascript is not allowed to send keystrokes. (1002)" >&2; exit 1;; esac\n')
    clip_fails = 'exit 1\n' if not clipboard_works else ''
    restore = 'echo notion.id > "' + str(front) + '"\n' if focus_returns else ''
    (bin_ / "osascript").write_text(
        '#!/bin/bash\n'
        'if [ "$1" = "-l" ]; then\n'
        '  case "$4" in\n'
        '    *frontmostApplication*) ' + ask_front + '; exit 0;;\n'
        '    *NSRunningApplication*) printf "HIDE ZOTERO\\n---\\n" >> "' + str(log) + '"; ' + restore.strip() + '\n exit 0;;\n'
        '    *NSPasteboardTypeHTML*) ' + clip_fails +
        '      printf "CLIPBOARD html=%s\\nCLIPBOARD text=%s\\n---\\n" "$5" "$6" >> "' + str(log) + '"; echo ok; exit 0;;\n'
        '    *) exit 9;;\n'
        '  esac\n'
        'fi\n'
        'printf "%s\\n---\\n" "$2" >> "' + str(log) + '"\n' + deny)
    (bin_ / "lsappinfo").write_text(
        '#!/bin/bash\n'
        'if [ -f "' + str(unknown) + '" ]; then\n'
        '  [ "$1" = info ] && grep -q once "' + str(unknown) + '" && rm -f "' + str(unknown) + '"\n'
        '  exit 0\n'
        'fi\n'
        'if [ "$1" = front ]; then echo "ASN:0x0-0x1:"; '
        'else echo "\\"CFBundleIdentifier\\"=\\"$(cat ' + str(front) + ')\\""; fi\n')
    (bin_ / "open").write_text('#!/bin/bash\nprintf "open %s\\n---\\n" "$*" >> "' + str(log) + '"\n' + restore)
    (bin_ / "pbcopy").write_text('#!/bin/bash\ncat > "' + str(tmp_path / "pbcopy.txt") + '"\n')
    for f in ("osascript", "lsappinfo", "open", "pbcopy"):
        (bin_ / f).chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", ZOTION_CAYW=cayw, ZOTION_URL=zotion_url,
               ZOTION_CITE_LOG=str(tmp_path / "cite.log"))
    env.pop("http_proxy", None); env.pop("HTTP_PROXY", None)
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    r = subprocess.run([str(script)], env=env, capture_output=True, text=True, timeout=30)
    return r, (log.read_text(encoding="utf-8") if log.exists() else "")


def test_hotkey_script_end_to_end(tmp_path, monkeypatch):
    import threading
    zot, lib = _lib(tmp_path, monkeypatch)
    port, poke = _free_port(), threading.Event()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, poke)
    cayw, calls = _fake_cayw("[@pascual2020; @anderson1991, p. 4]", tmp_path / "front.txt")
    r, log = _run_script(tmp_path, cayw, f"http://127.0.0.1:{port}")
    assert r.returncode == 0, r.stderr
    assert calls[1]["format"] == ["pandoc"] and calls[1]["brackets"] == ["1"]
    steps = log.split("\n---\n")
    clip = next(s for s in steps if s.startswith("CLIPBOARD html="))
    html = clip.split("\n")[0].removeprefix("CLIPBOARD html=")
    text = clip.split("\n")[1].removeprefix("CLIPBOARD text=")
    assert html.startswith('(<a href="https://doi.org/10.1000/xyz#zotero-AAAA1111">Pascual &amp; Cascante Vega, 2020</a>')
    assert html.endswith('Anderson, 1991</a>, p. 4)')
    assert text == "(Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4)"        # plain copy too
    assert "open -b notion.id" in steps                                          # back to Notion
    assert steps.index("open -b notion.id") < next(i for i, x in enumerate(steps) if "keystroke" in x)
    assert "pasted into notion.id" in (tmp_path / "cite.log").read_text(encoding="utf-8")
    assert any('keystroke "v" using command down' in s for s in steps)            # pasted
    assert poke.wait(3)                                                           # References nudged


def test_hotkey_script_without_service(tmp_path):
    cayw, _ = _fake_cayw("[@pascual2020]")
    r, log = _run_script(tmp_path, cayw, f"http://127.0.0.1:{_free_port()}")      # nothing listening
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "pbcopy.txt").read_text(encoding="utf-8") == "[@pascual2020]"             # zotion formats it later
    assert 'keystroke "v"' in log


def test_hotkey_script_zotero_closed(tmp_path):
    r, log = _run_script(tmp_path, f"http://127.0.0.1:{_free_port()}/better-bibtex/cayw",
                         f"http://127.0.0.1:{_free_port()}")
    assert r.returncode == 1 and "Open Zotero" in log and "keystroke" not in log


def test_install_cite_script(tmp_path, monkeypatch):
    monkeypatch.setattr(z, "CITE_SCRIPT", tmp_path / "bin" / "zotion-cite")
    p = z.install_cite_script()
    assert p.exists() and p.stat().st_mode & 0o111 and p.read_text(encoding="utf-8").startswith("#!/bin/bash")


def test_hotkey_script_without_keystroke_permission(tmp_path, monkeypatch):
    import threading
    zot, lib = _lib(tmp_path, monkeypatch)
    port, poke = _free_port(), threading.Event()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, poke)
    cayw, _ = _fake_cayw("[@pascual2020]")
    r, log = _run_script(tmp_path, cayw, f"http://127.0.0.1:{port}", keystrokes_allowed=False)
    assert r.returncode == 0 and "not allowed" not in r.stderr        # no scary error
    assert "CLIPBOARD text=(Pascual & Cascante Vega, 2020)" in log    # citation is on the clipboard
    assert "Citation copied: press Command-V" in log                  # and you're told what to do


def test_hotkey_script_when_notion_cannot_be_refocused(tmp_path, monkeypatch):
    import threading
    zot, lib = _lib(tmp_path, monkeypatch)
    port, poke = _free_port(), threading.Event()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, poke)
    cayw, _ = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")   # Zotero takes focus and keeps it
    r, log = _run_script(tmp_path, cayw, f"http://127.0.0.1:{port}", focus_returns=False)
    assert r.returncode == 0
    assert "keystroke" not in log                      # never paste into the wrong app
    assert "click where it goes and press Command-V" in log


def test_hotkey_script_clipboard_fallback(tmp_path, monkeypatch):
    """If the formatted copy fails, the plain citation is still copied."""
    import threading
    zot, lib = _lib(tmp_path, monkeypatch)
    port, poke = _free_port(), threading.Event()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, poke)
    cayw, _ = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")
    r, log = _run_script(tmp_path, cayw, f"http://127.0.0.1:{port}", clipboard_works=False)
    assert r.returncode == 0
    assert (tmp_path / "pbcopy.txt").read_text(encoding="utf-8") == "(Pascual & Cascante Vega, 2020)"
    assert 'keystroke "v"' in log


def test_local_server_plain_text(tmp_path, monkeypatch):
    import threading, urllib.request, urllib.parse
    zot, lib = _lib(tmp_path, monkeypatch)
    port = _free_port()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, threading.Event())
    url = f"http://127.0.0.1:{port}/cite.txt?cite=" + urllib.parse.quote("[@pascual2020; @anderson1991, p. 4]")
    assert urllib.request.urlopen(url, timeout=5).read().decode() == "(Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4)"


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS's real clipboard")
def test_clipboard_code_on_real_macos():
    """Runs the script's own clipboard code through the real osascript, then reads
    the clipboard back: plain text with pbpaste, formatted text as HTML."""
    import re as _re, subprocess
    from importlib.resources import files
    sh = files("zotion").joinpath("zotion-cite.sh").read_text(encoding="utf-8")
    js = _re.search(r"CLIPJS='(.*?)'\n", sh, _re.S).group(1)
    html = '(<a href="https://doi.org/x#zotero-AAAA1111">García-Carreras et al., 2022</a>)'
    text = "(García-Carreras et al., 2022)"
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", js, html, text], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert subprocess.run(["pbpaste"], capture_output=True, text=True).stdout == text
    back = subprocess.run(["osascript", "-l", "JavaScript", "-e",
                           'ObjC.import("AppKit"); ObjC.unwrap($.NSPasteboard.generalPasteboard.stringForType($.NSPasteboardTypeHTML))'],
                          capture_output=True, text=True)
    assert back.stdout.strip() == html


def _service(tmp_path, monkeypatch):
    import threading
    zot, lib = _lib(tmp_path, monkeypatch)
    port = _free_port()
    z.start_local_server(port, {"lib": lib, "refs": {}}, zot, threading.Event())
    return f"http://127.0.0.1:{port}"


def test_hotkey_front_app_unknown_at_start(tmp_path, monkeypatch):
    """What the log showed from Shortcuts: the front app is unknown when the script
    starts. Hiding Zotero brings Notion back, and the citation is pasted there."""
    url = _service(tmp_path, monkeypatch)
    cayw, _ = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")
    r, log = _run_script(tmp_path, cayw, url, front_unknown="start")
    assert r.returncode == 0, r.stderr
    steps = log.split("\n---\n")
    assert "HIDE ZOTERO" in steps and "open -b" not in log
    assert steps.index("HIDE ZOTERO") < next(i for i, x in enumerate(steps) if "keystroke" in x)
    assert "pasted into notion.id" in (tmp_path / "cite.log").read_text(encoding="utf-8")


def test_hotkey_front_app_never_known(tmp_path, monkeypatch):
    url = _service(tmp_path, monkeypatch)
    cayw, _ = _fake_cayw("[@pascual2020]")
    r, log = _run_script(tmp_path, cayw, url, front_unknown="always")
    assert r.returncode == 0, r.stderr
    assert "HIDE ZOTERO" in log and 'keystroke "v"' in log        # Zotero out of the way, then paste
    assert "pasting into whatever is in front" in (tmp_path / "cite.log").read_text(encoding="utf-8")


@pytest.mark.skipif(sys.platform != "darwin", reason="needs macOS")
def test_front_app_and_hide_code_on_real_macos():
    """The script's front-app question and its hide-Zotero call both run cleanly
    through the real osascript (Zotero isn't running there: hiding does nothing)."""
    import re as _re, subprocess
    from importlib.resources import files
    sh = files("zotion").joinpath("zotion-cite.sh").read_text(encoding="utf-8")
    snippets = _re.findall(r"-l JavaScript -e '(.*?)'", sh, _re.S)
    front_js = next(j for j in snippets if "frontmostApplication" in j)
    hide_js = next(j for j in snippets if "NSRunningApplication" in j)
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", front_js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", hide_js], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "hidden", r.stderr


def test_hotkey_double_trigger_opens_picker_once(tmp_path, monkeypatch):
    """Shortcuts fired twice for one key press: the second run must not reopen the picker."""
    url = _service(tmp_path, monkeypatch)
    cayw, calls = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")
    r1, _ = _run_script(tmp_path, cayw, url)
    r2, _ = _run_script(tmp_path, cayw, url)             # right after the first
    assert r1.returncode == 0 and r2.returncode == 0
    picks = [q for q in calls if "probe" not in q]
    assert len(picks) == 1                               # Zotero's search opened once
    log = (tmp_path / "cite.log").read_text(encoding="utf-8")
    assert "ignored: repeated trigger" in log and log.count("pasted into") == 1


def test_hotkey_second_citation_later_still_works(tmp_path, monkeypatch):
    import time as _t
    url = _service(tmp_path, monkeypatch)
    cayw, calls = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")
    _run_script(tmp_path, cayw, url)
    (tmp_path / "zotion-cite.last").write_text(str(int(_t.time()) - 5))   # 5 s later
    _run_script(tmp_path, cayw, url)
    assert len([q for q in calls if "probe" not in q]) == 2


def test_hotkey_concurrent_run_ignored(tmp_path, monkeypatch):
    url = _service(tmp_path, monkeypatch)
    cayw, calls = _fake_cayw("[@pascual2020]", tmp_path / "front.txt")
    (tmp_path / "zotion-cite.lock").mkdir()              # a citation is in progress
    r, _ = _run_script(tmp_path, cayw, url)
    assert r.returncode == 0 and not [q for q in calls if "probe" not in q]
    assert "another citation is in progress" in (tmp_path / "cite.log").read_text(encoding="utf-8")


# ----------------------------------------------------------------- never delete your content

def _page_with_refs(extra):
    head = {"id": "h1", "type": "heading_2", "has_children": False,
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}}
    return {PAGE: [para("b1", "Cite [@anderson1991]."), head,
                   zotion_entry("r1", "Old, O. (1999). Gone.", "ZZZZ9999", "numbered_list_item")] + extra}


def test_subpage_under_references_is_never_deleted(tmp_path):
    """The reported bug: a new subpage lands under References (Notion adds it at the
    bottom of the page) and zotion moved it to Trash."""
    sub = {"id": "sub1", "type": "child_page", "has_children": False, "child_page": {"title": "SM"}}
    db = {"id": "db1", "type": "child_database", "has_children": False, "child_database": {"title": "Data"}}
    mine = para("mine", "My own note under References.")
    fn = Calls(z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path),
               _page_with_refs([sub, mine, db]))
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    zot = FakeZotero(cfg)
    z.process_page(cfg, fn, zot, zot.library_index(), {}, PAGE)
    ids = [b["id"] for b in fn.blocks[PAGE]]
    assert "sub1" in ids and "db1" in ids and "mine" in ids    # your subpage, database and text stay
    assert not any(t.startswith("Old, O.") for t in texts(fn))  # zotion's own stale entry is replaced
    refs = [t for t in texts(fn) if t.startswith("Anderson, R. (1991)")]
    assert len(refs) == 1
    for _ in range(2):                                          # and nothing changes on later runs
        fn.log.clear()
        z.process_page(cfg, fn, zot, zot.library_index(), {}, PAGE)
        assert "DELETE" not in fn.log and [b["id"] for b in fn.blocks[PAGE] if b["id"] in ("sub1", "db1", "mine")] == ["sub1", "mine", "db1"]


def test_safe_delete_refuses_pages_and_nested_blocks(tmp_path):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = Calls(cfg, {PAGE: []})
    assert not z.safe_delete(fn, {"id": "p", "type": "child_page", "child_page": {}}, "test")
    assert not z.safe_delete(fn, {"id": "d", "type": "child_database", "child_database": {}}, "test")
    assert not z.safe_delete(fn, {"id": "t", "type": "toggle", "has_children": True, "toggle": {}}, "test")
    assert fn.log == []                                         # no API call was made


def test_is_reference_entry():
    assert z.is_reference_entry(zotion_entry("a", "X (2020).", "AAAA1111", "numbered_list_item"))
    assert not z.is_reference_entry(para("p", "My notes about Anderson 1991"))
    assert not z.is_reference_entry({"id": "s", "type": "child_page", "child_page": {"title": "x"}})
    nested = zotion_entry("n", "X (2020).", "AAAA1111")
    nested["has_children"] = True
    assert not z.is_reference_entry(nested)


def test_pick_list_item_with_your_notes_inside_is_kept(tmp_path, monkeypatch):
    fn, go = _search_env(tmp_path, monkeypatch, {PAGE: [para("b1", "ENSO [?pascual].")]})
    go()
    todo = next(b for b in fn.blocks[PAGE] if b["type"] == "to_do")
    todo["has_children"] = True                                  # you nested something under an option
    fn.blocks[PAGE][0] = para("b1", "ENSO [?pascual cholera].")  # then edited the search
    go()
    assert todo["id"] in [b["id"] for b in fn.blocks[PAGE]]      # that option is kept


# ----------------------------------------------------------------- duplicated References (2026-12-21)

def _refs_env(tmp_path, blocks):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = Calls(cfg, blocks)
    zot = FakeZotero(cfg)
    lib = zot.library_index()
    return fn, (lambda: z.process_page(cfg, fn, zot, lib, {}, PAGE)), lib


def test_references_never_duplicate(tmp_path):
    fn, go, _ = _refs_env(tmp_path, {PAGE: [para("b1", "Cite [@pascual2020] and [@anderson1991].")]})
    for _ in range(5):
        go()
    refs = [t for t in texts(fn)[texts(fn).index("References") + 1:]]
    assert len(refs) == 2
    fn.log.clear()
    go()
    assert fn.log == ["GET"]                     # settled: one read, no writes at all


def test_duplicated_list_from_older_version_is_cleaned(tmp_path):
    """The state the bug left behind: each reference repeated many times, without
    any marker (Notion dropped it), plus your own note and a subpage."""
    lib_texts = {}
    for it in ITEMS[:2]:
        lib_texts[it["key"]] = z._norm_ws(z.strip_html(it["bib"]))
    head = {"id": "h1", "type": "heading_1", "has_children": False,
            "heading_1": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}}
    dupes = []
    for n in range(140):
        for key, txt in lib_texts.items():
            b = para(f"d{n}{key}", txt)
            b["type"], b["numbered_list_item"] = "numbered_list_item", b.pop("paragraph")
            dupes.append(b)
    mine = para("mine", "Note to self: add the 2023 update.")
    sub = {"id": "sub1", "type": "child_page", "has_children": False, "child_page": {"title": "SM"}}
    fn, go, _ = _refs_env(tmp_path, {PAGE: [para("b1", "Cite [@pascual2020] and [@anderson1991]."), head] + dupes + [mine, sub]})
    go()
    t = texts(fn)
    refs = [x for x in t[t.index("References") + 1:] if x.startswith(("Anderson", "Pascual"))]
    assert len(refs) == 2                                        # 280 copies back to 2
    ids = [b["id"] for b in fn.blocks[PAGE]]
    assert "mine" in ids and "sub1" in ids                       # yours untouched
    fn.log.clear()
    go()
    assert "DELETE" not in fn.log and "PATCH" not in fn.log      # and it stays that way


def test_each_paper_in_a_citation_gets_its_own_link(tmp_path):
    fn, go, _ = _refs_env(tmp_path, {PAGE: [para("b1", "ENSO [@pascual2020; @anderson1991].")]})
    go()
    ls = links(fn.blocks[PAGE][0])
    assert any(u.endswith("#zotero-AAAA1111") for u in ls) and any(u.endswith("#zotero-BBBB2222") for u in ls)
    for _ in range(2):                                           # both stay listed on later runs
        go()
    t = texts(fn)
    assert len(t[t.index("References") + 1:]) == 2


def test_citation_formatted_by_older_version_keeps_both_papers(tmp_path):
    """Older versions linked "(A; B)" to A only; the link for B was invisible and Notion
    dropped it. Both papers stay in References."""
    old = para("b1", "x")
    old["paragraph"]["rich_text"] = [
        {"type": "text", "text": {"content": "ENSO "}, "plain_text": "ENSO "},
        {"type": "text", "text": {"content": "(Pascual & Cascante Vega, 2020; Anderson, 1991)",
                                  "link": {"url": "https://doi.org/10.1000/xyz#zotero-AAAA1111"}},
         "plain_text": "(Pascual & Cascante Vega, 2020; Anderson, 1991)"}]
    fn, go, _ = _refs_env(tmp_path, {PAGE: [old]})
    go()
    t = texts(fn)
    refs = t[t.index("References") + 1:]
    assert len(refs) == 2 and refs[0].startswith("Anderson") and refs[1].startswith("Pascual")


def test_reference_entries_have_a_visible_marker():
    link_for = lambda it: f"https://doi.org/10.1000/xyz#zotero-{it['key']}"
    with_url = dict(ITEMS[0], bib='<div class="csl-entry">Pascual, M. (2020). Title. <i>PNAS</i>. https://doi.org/10.1000/xyz</div>')
    blk = z.bibliography_blocks([with_url], link_for)[0]
    segs = blk["numbered_list_item"]["rich_text"]
    linked = [x for x in segs if x["text"].get("link")]
    assert len(linked) == 1 and linked[0]["text"]["content"] == "https://doi.org/10.1000/xyz"
    assert linked[0]["text"]["link"]["url"] == "https://doi.org/10.1000/xyz#zotero-ref-AAAA1111"
    assert z.plain(segs) == "Pascual, M. (2020). Title. PNAS. https://doi.org/10.1000/xyz"   # text unchanged
    blk = z.bibliography_blocks([ITEMS[1]], link_for)[0]                                     # no URL in it
    segs = blk["numbered_list_item"]["rich_text"]
    assert segs[-1]["text"]["content"] == " ↗" and "#zotero-ref-BBBB2222" in segs[-1]["text"]["link"]["url"]
    assert all(x["text"]["content"].replace("\u200b", "") for x in segs)                    # nothing invisible


def test_your_note_with_a_citation_under_references_is_kept(tmp_path):
    """A note of yours under References that contains a formatted citation is not
    mistaken for a References entry."""
    head = {"id": "h1", "type": "heading_2", "has_children": False,
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "References"}, "plain_text": "References"}]}}
    fn, go, _ = _refs_env(tmp_path, {PAGE: [para("b1", "Cite [@pascual2020]."), head,
                                            para("note", "Also compare [@anderson1991] here.")]})
    go(); go()
    assert "note" in [b["id"] for b in fn.blocks[PAGE]]


# ----------------------------------------------------------------- zotion check

def _fake_http(monkeypatch, zotero_ok=True, notion_ok=True, bbt=True, live=True):
    class R:
        def __init__(self, code, text=""):
            self.status_code, self.text = code, text

    def get(self, url, **kw):
        if "api.zotero.org/keys/" in url:
            return R(200 if zotero_ok else 403)
        if "api.zotero.org" in url:
            return R(200)
        if "api.notion.com" in url:
            return R(200 if notion_ok else 401)
        if url.endswith("/ping"):
            if not live:
                raise z.requests.ConnectionError("refused")
            return R(200, "zotion")
        raise AssertionError(url)

    def post(self, url, **kw):
        if not bbt:
            raise z.requests.ConnectionError("refused")
        return R(200)
    monkeypatch.setattr(z.requests.Session, "get", get)
    monkeypatch.setattr(z.requests.Session, "post", post)


def _check(tmp_path, capsys):
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="ntn_x", cache_dir=tmp_path)
    with pytest.raises(SystemExit) as e:
        z.cmd_check(cfg, types.SimpleNamespace())
    return e.value.code, capsys.readouterr().out


def test_check_all_good(tmp_path, monkeypatch, capsys):
    _fake_http(monkeypatch)
    code, out = _check(tmp_path, capsys)
    assert code == 0 and out.count("✓") == 5


def test_check_bad_key_fails_but_zotero_closed_does_not(tmp_path, monkeypatch, capsys):
    _fake_http(monkeypatch, zotero_ok=False, bbt=False, live=False)
    code, out = _check(tmp_path, capsys)
    assert code == 1 and "Zotero key rejected (HTTP 403)" in out
    _fake_http(monkeypatch, bbt=False, live=False)
    code, out = _check(tmp_path, capsys)
    assert code == 0 and "Zotero isn't open" in out          # optional things don't fail the check


# ----------------------------------------------------------------- zotion word (Word export)

def _formatted_page(tmp_path, monkeypatch):
    """A page as it looks in Notion after zotion formatted it."""
    monkeypatch.setattr(z, "better_bibtex_keys", lambda keys, url: {"AAAA1111": "pascual_climate_2020",
                                                                     "CCCC3333": "pascual_cholera_2018"})
    monkeypatch.setattr(sys.modules[__name__], "ITEMS", ITEMS + [EXTRA])
    h = lambda i, n, t: {"id": i, "type": f"heading_{n}", "has_children": False,
                         f"heading_{n}": {"rich_text": [{"type": "text", "text": {"content": t}, "plain_text": t}]}}
    rich = lambda *segs: [dict(x, plain_text=x.get("text", {}).get("content", "")) for x in segs]
    eq_para = {"id": "eq", "type": "paragraph", "has_children": False, "paragraph": {"rich_text": rich(
        {"type": "text", "text": {"content": "Incidence "}},
        {"type": "equation", "equation": {"expression": "I_t = \\beta S I"}, "plain_text": "I_t = β S I"},
        {"type": "text", "text": {"content": " grows "}, "annotations": {"bold": True}},
        {"type": "text", "text": {"content": "fast"}, "annotations": {"italic": True}},
        {"type": "text", "text": {"content": " [not a cite] 5$."}})}}
    blocks = {PAGE: [
        h("h1", 1, "Introduction"),
        para("p1", "Dengue tracks ENSO [@pascual2020; @anderson1991, p. 4]."),
        para("p2", "As @anderson1991 showed, and [see -@CCCC3333]."),
        eq_para,
        para("p3", "Mixed [?pascual cholera]."),
        h("h2", 2, "Methods"),
        {"id": "n1", "type": "numbered_list_item", "has_children": False,
         "numbered_list_item": {"rich_text": rich({"type": "text", "text": {"content": "First step"}})}},
        {"id": "n2", "type": "numbered_list_item", "has_children": False,
         "numbered_list_item": {"rich_text": rich({"type": "text", "text": {"content": "Second step"}})}},
    ]}
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    fn = FakeNotion(cfg, blocks)
    zot = FakeZotero(cfg)
    lib = zot.library_index()
    z.process_page(cfg, fn, zot, lib, {}, PAGE)          # format citations + References, as live mode does
    return fn, lib


def test_word_markdown_rebuilds_citations(tmp_path, monkeypatch):
    from zotion.word import page_to_markdown
    fn, lib = _formatted_page(tmp_path, monkeypatch)
    assert "References" in texts(fn) and texts(fn)[1].startswith("Dengue tracks ENSO (Pascual")
    md, missing = page_to_markdown(z.fetch_tree(fn, PAGE), PAGE, "Paper draft", lib)
    assert not missing
    assert "Dengue tracks ENSO [@pascual_climate_2020; @anderson1991, p. 4]." in md   # BBT key, multi-cite, locator
    assert "As @anderson1991 showed, and [see -@pascual_cholera_2018]." in md         # narrative, prefix, no author
    assert "Mixed [@pascual_cholera_2018]." in md                                                 # a [?search] that was resolved
    assert "$I_t = \\beta S I$" in md and "**grows**" in md and "*fast*" in md
    assert "\\[not a cite\\] 5\\$." in md                                            # literal text stays literal
    assert "# Introduction" in md and "## Methods" in md and "1. First step" in md and "2. Second step" in md
    assert "References" not in md and "Ecology." not in md                           # Zotero makes its own list
    assert md.startswith('---\ntitle: "Paper draft"\nzotero:\n  csl-style: apa\n---')


def test_word_older_multi_citation_is_rebuilt(tmp_path, monkeypatch):
    from zotion.word import citations_to_pandoc
    _, lib = _formatted_page(tmp_path, monkeypatch)
    out = citations_to_pandoc("ENSO «C:AAAA1111|(Pascual & Cascante Vega, 2020; Anderson, 1991, p. 4)».", lib, set())
    # the whole label was linked, brackets included
    assert out == "ENSO [@pascual_climate_2020; @anderson1991, p. 4]."


def test_word_pandoc_sees_real_citations(tmp_path, monkeypatch):
    """Pandoc reads the exported markdown as citations (the input Better BibTeX's
    zotero.lua turns into live Zotero fields) and writes a valid .docx."""
    import json, shutil, subprocess, zipfile
    if not shutil.which("pandoc"):
        pytest.skip("pandoc not installed")
    from zotion.word import page_to_markdown
    fn, lib = _formatted_page(tmp_path, monkeypatch)
    md, _ = page_to_markdown(z.fetch_tree(fn, PAGE), PAGE, "Paper draft", lib)
    src = tmp_path / "p.md"
    src.write_text(md, encoding="utf-8")
    ast = json.loads(subprocess.run(["pandoc", str(src), "-f", "markdown", "-t", "json"],
                                    capture_output=True, text=True, check=True).stdout)
    cites = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("t") == "Cite":
                cites.append(x["c"][0])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(ast)
    ids = [[c["citationId"] for c in group] for group in cites]
    assert ["pascual_climate_2020", "anderson1991"] in ids
    assert ["anderson1991"] in ids and ["pascual_cholera_2018"] in ids
    first = next(g for g in cites if g[0]["citationId"] == "pascual_climate_2020")
    assert any(s.get("c") == "4" or "4" in json.dumps(first[1]["citationSuffix"]) for s in first[1]["citationSuffix"])
    sup = next(g for g in cites if g[0]["citationId"] == "pascual_cholera_2018" and g[0]["citationMode"]["t"] == "SuppressAuthor")
    assert "see" in json.dumps(sup[0]["citationPrefix"])
    out = tmp_path / "p.docx"
    subprocess.run(["pandoc", "-s", str(src), "-o", str(out)], check=True)
    assert "word/document.xml" in zipfile.ZipFile(out).namelist()


def test_word_command_writes_markdown(tmp_path, monkeypatch, capsys):
    fn, lib = _formatted_page(tmp_path, monkeypatch)
    meta = {"id": PAGE, "properties": {"title": {"type": "title", "title": [{"plain_text": "Paper: draft"}]}}}
    orig = fn.call
    fn.call = lambda m, p, body=None, **kw: meta if (m == "GET" and p.startswith("/pages/")) else orig(m, p, body, **kw)
    monkeypatch.setattr(z, "Notion", lambda c: fn)
    monkeypatch.setattr(z, "Zotero", FakeZotero)
    monkeypatch.chdir(tmp_path)
    cfg = z.Config(zotero_api_key="k", zotero_library_id="1", notion_token="t", cache_dir=tmp_path)
    z.cmd_word(cfg, types.SimpleNamespace(page=PAGE, output=None, reference_doc=None, markdown=True))
    out = tmp_path / "Paper- draft.md"
    assert out.exists() and "[@pascual_climate_2020; @anderson1991, p. 4]" in out.read_text(encoding="utf-8")
