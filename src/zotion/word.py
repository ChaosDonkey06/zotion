"""Export a Notion page to Word with live Zotero citations.

The page's formatted citations, e.g. "(García-Carreras et al., 2022)", still carry a
link with the paper's Zotero key. They are turned back into pandoc citations
("[@garcia_carreras_periodic_2022]") and pandoc, with Better BibTeX's zotero.lua
filter, writes a .docx whose citations are real Zotero citations: in Word, Zotero's
Refresh and Add/Edit Bibliography work on them as if you had cited from Word.
"""
from __future__ import annotations

import re

from zotion.cli import (HEADINGS, KEY_MARK, Library, citekey, plain, references_section,
                        _pick_marker)

CITE = re.compile(r"«C:([A-Z0-9]{8})\|([^»]*)»")
YEAR_ONLY = re.compile(r"^\d{4}[a-z]?$")
NARRATIVE = re.compile(r"\(\d{4}[a-z]?\)$")
MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#$~^|@])")


def _esc(text: str) -> str:
    return MD_SPECIAL.sub(r"\\\1", text)


def _wrap(text: str, mark: str) -> str:
    """Emphasis must hug the words: keep surrounding spaces outside the marks."""
    core = text.strip()
    if not core:
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()):]
    return f"{lead}{mark}{core}{mark}{trail}"


def inline(rich: list[dict]) -> str:
    """Notion rich text -> pandoc markdown. Citations become «C:KEY|label» for now."""
    out = []
    for seg in rich:
        kind = seg.get("type")
        if kind == "equation":
            out.append(f"${seg['equation']['expression']}$")
            continue
        if kind != "text":
            out.append(_esc(seg.get("plain_text", "")))
            continue
        text = seg["text"]["content"].replace("\u200b", "")
        if not text:
            continue
        url = ((seg["text"].get("link")) or {}).get("url", "")
        m = KEY_MARK.search(url)
        if m:                                           # a citation zotion formatted
            out.append(f"«C:{m.group(1)}|{text}»")
            continue
        a = seg.get("annotations") or {}
        t = _esc(text)
        if a.get("code"):
            t = _wrap(text, "`")
        if a.get("bold"):
            t = _wrap(t, "**")
        if a.get("italic"):
            t = _wrap(t, "*")
        if a.get("strikethrough"):
            t = _wrap(t, "~~")
        if url:
            t = f"[{t}]({url})"
        out.append(t)
    return "".join(out)


def _key_for(item_key: str, lib: Library) -> str | None:
    item = lib.by_key.get(item_key)
    return citekey(item) if item else None


def citations_to_pandoc(text: str, lib: Library, missing: set) -> str:
    """Turn the «C:…» marks back into pandoc citations:
    (A, 2020; see B, 2021, p. 4) -> [@a; see @b, p. 4], Smith (2020) -> @smith,
    (2020) -> [-@a]."""

    def ck(key):
        c = _key_for(key, lib)
        if not c:
            missing.add(key)
        return c

    # older zotion linked a whole "(A, 2020; B, 2021, p. 4)" to its first paper only
    def whole(m):
        key, label = m.group(1), m.group(2).strip()
        if not (label.startswith("(") and label.endswith(")")):
            return m.group(0)
        labels = lib.labels()
        cites = []
        for n, part in enumerate(label[1:-1].split(";")):
            part = part.strip()
            match = next((l for l in sorted(labels, key=len, reverse=True) if part.startswith(l)), None)
            k = key if n == 0 else (labels[match]["key"] if match else None)
            c = ck(k) if k else None
            if not c:
                return m.group(0)
            loc = part[len(match):].strip().lstrip(",").strip() if match else ""
            cites.append(f"@{c}" + (f", {loc}" if loc else ""))
        return "[" + "; ".join(cites) + "]"
    text = CITE.sub(whole, text)

    # narrative citations: "Smith (2020)" -> @smith
    def narrative(m):
        key, label = m.group(1), m.group(2)
        if NARRATIVE.search(label) and (c := ck(key)):
            return f"@{c}"
        return m.group(0)
    text = CITE.sub(narrative, text)

    def group(m):
        inner = m.group(1)
        pieces = re.split(r";\s*(?![^«]*»)", inner)        # split on ; outside marks
        cites = []
        for piece in pieces:
            cm = CITE.search(piece)
            if not cm:
                return m.group(0)                          # not just citations: leave as is
            prefix = piece[:cm.start()].strip()
            loc = piece[cm.end():].strip().lstrip(",").strip()
            key, label = cm.group(1), cm.group(2)
            keys = [key]
            if ";" in label:                               # older zotion: "(A; B)" linked to A only
                labels = lib.labels()
                keys += [labels[p.strip()]["key"] for p in label.split(";")[1:] if p.strip() in labels]
            for n, k in enumerate(keys):
                c = ck(k)
                if not c:
                    return m.group(0)
                cite = ("-@" if YEAR_ONLY.match(label.strip()) else "@") + c
                if n == 0 and prefix:
                    cite = f"{prefix} {cite}"
                if n == len(keys) - 1 and loc:
                    cite = f"{cite}, {loc}"
                cites.append(cite)
        return "[" + "; ".join(cites) + "]"
    text = re.sub(r"\(((?:[^()«]|«[^»]*»)*«C:[^»]*»(?:[^()«]|«[^»]*»)*)\)", group, text)

    # anything left (a citation outside brackets): cite it on its own, or keep its text
    def leftover(m):
        c = ck(m.group(1))
        return f"[@{c}]" if c else _esc(m.group(2))
    return CITE.sub(leftover, text)


def page_to_markdown(blocks: list[dict], page: str, title: str, lib: Library,
                     references_heading: str = "references", style: str = "apa") -> tuple[str, set]:
    """Blocks in document order (each with b["_parent"]) -> pandoc markdown."""
    top = [b for b in blocks if b["_parent"] == page]
    head, entries = references_section(top, references_heading, lib.bib_texts())
    skip = {b["id"] for b in entries} | ({head["id"]} if head else set())
    skip |= {b["id"] for b in blocks if _pick_marker(b)}      # [?…] checklists
    by_id = {b["id"]: b for b in blocks}
    missing: set = set()
    lines: list[str] = []
    numbering: dict[str, int] = {}

    def depth(b):
        d, p = 0, by_id.get(b["_parent"])
        while p is not None:
            if p["type"] in ("bulleted_list_item", "numbered_list_item", "to_do", "toggle"):
                d += 1
            p = by_id.get(p["_parent"])
        return d

    def text_of(b):
        return citations_to_pandoc(inline(b[b["type"]].get("rich_text", [])), lib, missing)

    skipped_parents = set()
    for b in blocks:
        t = b["type"]
        if b["id"] in skip or b["_parent"] in skipped_parents:
            skipped_parents.add(b["id"])
            continue
        ind = "    " * depth(b)
        if t != "numbered_list_item":
            numbering.pop(b["_parent"], None)             # a numbered list restarts after anything else
        if t in HEADINGS:
            lines += [f"{'#' * HEADINGS[t]} {text_of(b)}", ""]
        elif t == "paragraph":
            lines += [ind + text_of(b), ""]
        elif t == "bulleted_list_item":
            lines += [f"{ind}- {text_of(b)}", ""]
        elif t == "numbered_list_item":
            n = numbering.get(b["_parent"], 0) + 1
            numbering[b["_parent"]] = n
            lines += [f"{ind}{n}. {text_of(b)}", ""]
        elif t == "to_do":
            box = "x" if b["to_do"].get("checked") else " "
            lines += [f"{ind}- [{box}] {text_of(b)}", ""]
        elif t in ("quote", "callout"):
            lines += ["> " + text_of(b), ""]
        elif t == "toggle":
            lines += [ind + text_of(b), ""]
        elif t == "equation":
            lines += ["$$", b["equation"]["expression"], "$$", ""]
        elif t == "code":
            lang = b["code"].get("language", "")
            lines += [f"```{'' if lang == 'plain text' else lang}", plain(b["code"].get("rich_text", [])), "```", ""]
        elif t == "divider":
            lines += ["* * *", ""]
        elif t == "image":
            img = b["image"]
            url = (img.get("file") or img.get("external") or {}).get("url")
            if url:
                lines += [f"![{_esc(plain(img.get('caption', [])))}]({url})", ""]
        elif t == "table":
            rows = [r for r in blocks if r["_parent"] == b["id"] and r["type"] == "table_row"]
            if rows:
                cells = [[citations_to_pandoc(inline(c), lib, missing).replace("\n", " ") for c in r["table_row"]["cells"]]
                         for r in rows]
                width = max(len(r) for r in cells)
                cells = [r + [""] * (width - len(r)) for r in cells]
                lines += ["| " + " | ".join(cells[0]) + " |", "|" + "---|" * width]
                lines += ["| " + " | ".join(r) + " |" for r in cells[1:]]
                lines.append("")
            skipped_parents.add(b["id"])
        # child pages, databases, embeds and the like are left out of the document
    safe_title = title.replace('"', '\\"')
    header = f'---\ntitle: "{safe_title}"\nzotero:\n  csl-style: {style}\n---\n\n'
    return header + "\n".join(lines).rstrip() + "\n", missing
