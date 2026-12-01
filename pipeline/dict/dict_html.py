#!/usr/bin/env python3
"""Dictionary pages, step 4: render the TEI dictionary encoding as a readable, colour-coded page.

    GPURA_ITEM_DIR=items/<item> python3 pipeline/dict/dict_html.py

Reads tei/<item>.dict.tei.xml and writes docs/specimen/<item>/dictionary.html (and a copy of the TEI
beside it) showing every entry with its parts marked: headword, transliteration, etymology, part of
speech, sense numbers, English glosses, examples with their sources, usage labels, cross-references,
and derived words as nested entries.  Each entry links to its page in the explorer and to the reader,
where the entry is shown beside the scan with its lines.

The site stage (run.py build_site) calls write_page() and page_entries() too, so the standalone page and
the reader's per-page entry files (data/pNNN.entries.json) come from the same rendering.
"""
import html
import shutil
import sys
from pathlib import Path
from urllib.parse import quote

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import REPO, item_dir  # noqa: E402

NS = "{http://www.tei-c.org/ns/1.0}"
XID = "{http://www.w3.org/XML/1998/namespace}id"
CLS = {"orth": "orth", "pron": "pron", "etym": "etym", "pos": "pos", "lbl": "num", "def": "gloss", "quote": "ex",
       "bibl": "src", "usg": "usg", "xr": "xr", "note": "note", "fw": "fw"}


def text_of(el):
    return " ".join("".join(el.itertext()).split())


def render(el, anchor="id"):
    """An entry's parts as HTML spans. A nested (derived) entry with an xml:id carries it as `anchor`
    (id on the standalone page; data-eid in the reader, whose ids must not move the page on a link)."""
    out = []
    for c in el:
        tag = c.tag.replace(NS, "")
        if tag == "lb":
            continue
        if tag in ("form", "gramGrp", "cit"):
            out.append(f'<span class="{tag}">{render(c, anchor)}</span>')
        elif tag == "sense":
            out.append(f'<span class="sense">{render(c, anchor)}</span>')
        elif tag == "entry":
            a = f' {anchor}="{html.escape(c.get(XID))}"' if c.get(XID) else ""
            out.append(f'<div class="sub"{a}>{render(c, anchor)}</div>')
        elif tag in CLS:
            label = {"xr": ("= " if c.get("type") == "syn" else "→ ")}.get(tag, "")
            out.append(f'<span class="{CLS[tag]}" title="{tag}{" " + c.get("type") if c.get("type") else ""}">'
                       f'{label}{html.escape(text_of(c))}</span>')
    return " ".join(out)


def lines_of(el):
    """The printed lines an entry covers, in reading order: its <lb facs/> and those of its nested entries."""
    out = []
    for x in el.iter():
        if x is el or x.tag == f"{NS}lb":
            out += [r.lstrip("#") for r in (x.get("facs") or "").split()]
    return list(dict.fromkeys(out))


def top_level(body):
    """(page id, element) for each main entry, unlabelled entry and page head, in document order."""
    page = None
    for el in body.iter(f"{NS}pb", f"{NS}entry", f"{NS}entryFree", f"{NS}fw"):
        if el.tag == f"{NS}pb":
            page = (el.get("facs") or "").lstrip("#") or page
        elif any(a.tag in (f"{NS}entry", f"{NS}entryFree", f"{NS}fw") for a in el.iterancestors()):
            continue                                   # nested: rendered inside its entry
        else:
            yield page, el


def page_entries(tei_path):
    """{page id: [entry]} for the reader: each entry's HTML (rendered as on the standalone page), its kind and
    the line ids it covers. Page heads (fw) are kept as kind "fw" so every line of the page belongs to something."""
    body = etree.parse(str(tei_path)).find(f".//{NS}body")
    pages = {}
    for page, el in top_level(body):
        if el.tag == f"{NS}fw":
            rec = {"kind": "fw", "html": html.escape(text_of(el))}
        else:
            kind = "free" if el.tag == f"{NS}entryFree" else (el.get("type") or "entry")
            rec = {"id": el.get(XID), "kind": kind,
                   "html": html.escape(text_of(el)) if kind == "free" else render(el, "data-eid"),
                   **({"head": text_of(head)} if (head := el.find(f"{NS}form/{NS}orth")) is not None else {})}
        rec["lines"] = lines_of(el)
        if rec["lines"]:
            pages.setdefault(page, []).append(rec)
    return pages


def write_page(root, out, meta):
    """docs/specimen/<item>/dictionary.html and a copy of the dictionary TEI beside it."""
    src = root / "tei" / f"{root.name}.dict.tei.xml"
    t = etree.parse(str(src))
    body = t.find(f".//{NS}body")
    pid = t.find(f".//{NS}pb").get("facs").lstrip("#")
    reader = f"../../read/?b={quote(root.name)}"
    cards = []
    for page, e in top_level(body):
        if e.tag == f"{NS}fw":
            continue                                   # page heads: not entries
        kind = "free" if e.tag.endswith("entryFree") else e.get("type", "")
        inner = html.escape(text_of(e)) if kind == "free" else render(e)
        eid = e.get(XID)
        cards.append(f'<article class="entry {kind}" id="{eid}"><a class="loc" href="index.html#{page or pid}" '
                     f'title="Open the page with its lines">{eid}</a>{inner}'
                     f'<a class="on-scan" href="{reader}#{eid}" title="This entry beside the scan, its lines marked">'
                     f'On the scan</a></article>')
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, out / src.name)
    title = html.escape(meta.get("title_en") or meta.get("title", ""))
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dictionary entries · {title} · Gpura Corpus</title>
<meta name="description" content="Entries of a dictionary page encoded in TEI, with headword, etymology, senses, glosses, examples and cross-references marked.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@400&family=Noto+Sans+Malayalam:wght@400&family=Noto+Serif+Malayalam:wght@400;700&display=swap">
<link rel="stylesheet" href="../../site.css">
<script src="../../nav.js"></script>
<style>
/* site.css gives the page its theme (light by default, dark when chosen), its fonts and the entry styles
   (.dict-entries, shared with the reader); these are the page's layout */
.wrap{{max-width:var(--container-max);margin:0 auto;padding:40px var(--gutter) 24px;display:flex;flex-direction:column;gap:22px}}
h1{{font-size:var(--text-1);margin:0;line-height:1.3}}
p{{margin:0;max-width:74ch}}
.lede{{color:var(--muted-foreground)}}
.legend{{display:flex;flex-wrap:wrap;gap:8px 14px;font-size:.85rem}}
.entries{{columns:2 420px;column-gap:24px}}
.entries .entry{{break-inside:avoid;margin:0 0 12px}}
.loc{{float:right;margin:0 0 4px 10px;font-size:.75rem;color:var(--muted-foreground);text-decoration:none;font-family:var(--font-sans)}}
.on-scan{{display:block;text-align:right;margin-top:6px;font-size:.75rem;font-family:var(--font-sans)}}
.legend .orth,.legend .ex{{font-family:var(--font-reading)}}
</style></head><body>
<main class="wrap">
  <header style="display:flex;flex-direction:column;gap:10px">
    <nav aria-label="Breadcrumb" class="breadcrumbs"><ol><li><a href="../../">Home</a></li><li aria-hidden="true">/</li><li><a href="../../showcase/">Showcase</a></li><li aria-hidden="true">/</li><li aria-current="page">Dictionary entries</li></ol></nav>
    <h1>{title}: the entries of one page</h1>
    <p class="lede">Scan page {int(pid[1:])}. Entries were found from the layout (first line flush, the rest indented); their parts were labelled by an AI model and checked to be exact, in-order pieces of the printed text. The page's text is Sarvam Vision's; the small type has many OCR errors. Derived words are shown as nested entries. Nothing here has been reviewed by a person.</p>
    <p><a href="{reader}#{pid}">Read the entries beside the scan</a> · <a href="index.html#{pid}">Open the page with its lines</a> · <a href="{src.name}">Download the TEI (dictionaries module)</a></p>
    <div class="legend dict-entries"><span class="orth">headword</span><span class="pron">transliteration</span><span class="etym">etymology</span>
      <span class="pos">part of speech</span><span class="num">1.</span><span>sense</span><span class="gloss">English gloss</span><span class="ex">example</span>
      <span class="src">source</span><span class="usg">usage</span><span class="xr">→ cross-reference</span></div>
  </header>
  <section class="entries reading dict-entries" lang="ml">{"".join(cards)}</section>
</main></body></html>
"""
    (out / "dictionary.html").write_text(page, encoding="utf-8", newline="\n")
    return len(cards)


def main():
    from common import ITEM
    root = item_dir()
    n = write_page(root, REPO / "docs" / "specimen" / root.name, ITEM)
    print(f"  {n} entries -> docs/specimen/{root.name}/dictionary.html")


if __name__ == "__main__":
    main()
