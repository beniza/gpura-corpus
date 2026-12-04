#!/usr/bin/env python3
"""Corpus package: one downloadable ZIP per book with all its digitised representations.

    python3 pipeline/tools/package.py [item ...]        # default: every item that has a site page
    python3 pipeline/tools/package.py --all-only        # just the all-books ZIP and index, from the existing ZIPs

Writes docs/downloads/<item>.zip and docs/downloads/index.json (sizes, page counts, download address). Light books
(item.json "site_mode": "light") and the all-books ZIP go to dist/downloads/ instead (not in git) and are published
as assets of the GitHub release RELEASE_TAG by pipeline/tools/release.py. Each ZIP contains:
  README.txt          what is inside, how it was made, provenance of the text, licence, citation, feedback
  item.json           catalogue metadata (from Gpura's catalogue record)
  tei/                the TEI P5 edition (and the dictionary encoding, where there is one)
  page/pNNN.page.xml  PAGE-XML 2019 layout for every page (the master format)
  alto/pNNN.alto.xml  ALTO 4.4 for every page
  text/<item>.txt     plain text in reading order, one printed line per line, with page markers
  images.txt          IIIF links to Gpura's page images (not copied: they stay with Gpura)
  NOTICE.txt          where the files come from, the basis of publication, and Gpura's licence statements
"""
import io
import json
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline"))
from common import NOTICE_URL, SOURCE_LABEL, spelling, stated_licence  # noqa: E402

OUT = REPO / "docs" / "downloads"
DIST = REPO / "dist" / "downloads"
RELEASE_TAG = "corpus-sample"
RELEASE_URL = f"https://github.com/beniza/gpura-corpus/releases/download/{RELEASE_TAG}/"
SITE = "https://beniza.github.io/gpura-corpus"
FEEDBACK = "https://github.com/beniza/gpura-corpus/issues/new?template=corpus-feedback.md"


def plain_text(item, pages):
    out = []
    for p in pages:
        d = json.loads((item / "ocr" / f"{p}.lines.json").read_text(encoding="utf-8"))
        out.append(f"=== page {d.get('canvas')}" + (f" (printed {d['printed_page']})" if d.get("printed_page") else "") + " ===")
        regions = sorted(d["regions"], key=lambda r: (r.get("reading_order") is None, r.get("reading_order") or 0))
        for r in regions:
            for l in r.get("lines", []):
                if l.get("text"):
                    out.append(l["text"])
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def sources(item, pages):
    n = {}
    for p in pages:
        d = json.loads((item / "ocr" / f"{p}.lines.json").read_text(encoding="utf-8"))
        for r in d["regions"]:
            for l in r.get("lines", []):
                s = l.get("source") or ("gpura" if "match" in l else "reviewed" if not d.get("automatic") else "tesseract")
                n[s] = n.get(s, 0) + 1
    return n


def ranges(ns):
    """[1, 2, 3, 7] -> "1-3, 7"."""
    out = []
    for n in sorted(ns):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}-{b}" if b > a else f"{a}" for a, b in out)


def text_by_page(item, pages, meta):
    """For books whose main text is Sarvam's (item.json "text_source": "sarvam"): which viewer pages carry which
    text, where Sarvam's text came from, how it is spelled, and where the second reading is. "" for other books."""
    if meta.get("text_source") != "sarvam":
        return ""
    main, alt = {}, {}
    for p in pages:
        d = json.loads((item / "ocr" / f"{p}.lines.json").read_text(encoding="utf-8"))
        n, a = {}, set()
        for r in d["regions"]:
            for l in r.get("lines", []):
                s = l.get("source") or ("gpura" if "match" in l else None)
                if s in SOURCE_LABEL:
                    n[s] = n.get(s, 0) + 1
                if l.get("alt"):
                    a.add(l["alt"]["source"])
        if n:
            main.setdefault(max(n, key=n.get), []).append(d["canvas"])
        for s in a:
            alt.setdefault(s, []).append(d["canvas"])
    exp = meta.get("sarvam_export") or {}
    out = ["TEXT BY PAGE (viewer page numbers)"]
    out += [f"  {SOURCE_LABEL[s]}: {ranges(v)}" for s, v in main.items()]
    out += [f"  Second reading in PAGE-XML, {SOURCE_LABEL[s]}: {ranges(v)}" for s, v in alt.items()]
    if exp:
        out.append(f"Sarvam's text comes from an export of Sarvam Vision's reading of this book ({exp['name']}, made "
                   f"{exp['created']}), converted without changing its text.")
    if spelling(meta) == "source":
        out.append("Spelling: the text is the source's exact string (for example ൻറെ, ൻ്റെ and ന്റെ as the source "
                   "wrote them). PAGE-XML also gives each line's normalised form (ന്റെ), and TEI marks each such word "
                   "<choice><orig>…</orig><reg>…</reg></choice>.")
    return "\n".join(out) + "\n"


def licence_text(meta):
    lic = stated_licence(meta)
    first = (f"Licence stated by Gpura for this item: {lic}." if lic else
             "Licence: not stated by Gpura for this item.")
    return f"""{first}
These files are derived from the item at Granthappura (gpura.org, Indic Digital Archive Foundation)
and are published with Gpura's agreement for the Gpura Corpus project. Before reusing them, check
the work's copyright status: Gpura's copyright notice says that a work's availability on Granthappura
does not by itself make it public domain or free to republish.
  {NOTICE_URL}
NOTICE.txt quotes Gpura's general statements. The page images are Gpura's and stay on its IIIF
server. This is an independent project, not a Gpura publication."""


def readme(meta, item, pages, src):
    names = {"gpura": "Gpura's text (machine-made)", "sarvam": "Sarvam's text (machine-made, Sarvam Vision)" if meta.get("text_source") == "sarvam"
             else "Sarvam Vision (Sarvam AI Document AI), where Gpura has no text",
             "ai": "an AI model reading the line image (Claude)", "tesseract": "Tesseract OCR only (marked uncertain)",
             "reviewed": "checked line by line by an AI model (Claude); not verified by a person"}
    lines = "\n".join(f"  {v:6} lines  {names.get(k, k)}" for k, v in sorted(src.items(), key=lambda kv: -kv[1]))
    dict_note = ("\n  tei/*.dict.tei.xml   dictionary entries (TEI dictionaries module): headword, etymology,\n"
                 "                       senses, glosses, examples, cross-references\n") if any((item / "tei").glob("*.dict.tei.xml")) else ""
    how = ("Line boxes, regions, reading order and text were\nchecked line by line against the scan by an AI model (Claude)." if "reviewed" in src else
           "Line boxes, regions and reading order were\ndetected automatically.")
    return f"""GPURA CORPUS: SAMPLE PACKAGE
{meta.get('title', '')}
{meta.get('title_en', '')}{' · ' + meta['author'] if meta.get('author') else ''}{' · ' + meta['date'] if meta.get('date') else ''}

Source: {meta.get('gpura_item', '')}
Pages in this package: {len(pages)} of {meta.get('pages_total', '?')} (viewer pages {', '.join(str(int(p[1:])) for p in pages[:3])}{'…' if len(pages) > 3 else ''})
Packaged: {date.today().isoformat()} · {SITE}

WHAT THIS IS
A structured, machine-readable companion to Gpura's scans of this item: for every page, the text
(what the page says), the structure (where it says it: regions, lines, reading order, positions on
the scan) and the metadata (what the item is). Region and line identifiers are the same in every file.

FILES
  item.json            catalogue metadata (from Gpura's catalogue record)
  tei/<item>.tei.xml   TEI P5 edition: running text with headings, paragraphs, page breaks, page
                       numbers and running heads; every printed line points to its zone on the scan;
                       uncertain readings marked with <unclear> and their source{dict_note}
  page/pNNN.page.xml   PAGE-XML 2019 (master layout): regions, lines, baselines, reading order, and
                       each line's readings with their provenance and confidence
  alto/pNNN.alto.xml   ALTO 4.4, generated from PAGE-XML
  text/<item>.txt      plain text in reading order, one printed line per line, page markers
  images.txt           IIIF links to each page image at Gpura (coordinates in the XML refer to these)

WHERE THE TEXT COMES FROM
{lines}
{text_by_page(item, pages, meta)}Nothing in this package has been checked by a person. {how}
All files validate against the official PAGE 2019, ALTO 4.4 and TEI P5 (tei_all) schemas.

LICENCE AND PUBLICATION
{licence_text(meta)}

FEEDBACK
This is a sample shared for comment. Please tell us what works, what is missing and what is wrong:
  {FEEDBACK}
(or open an issue at https://github.com/beniza/gpura-corpus/issues). Useful: the file and line id
(e.g. p016_r02_l005), what you expected, and what you found.
"""


# The blanket claims older versions of the pipeline wrote (fetch's "rights" fallback; the TEI builders' publication
# statements). Only these exact phrases count: a licence Gpura states, CC0 included, or "CC0" in a book's text is fine.
OLD_RIGHTS_VALUE = "public domain (per gpura)"
OLD_TEI_CLAIMS = re.compile(r"The source is in the public domain \(per Gpura\)|This encoding is released under CC0 1\.0|"
                            r"Gpura corpus pipeline; CC0 1\.0|in the public domain according to its Gpura item record")


def publication_stmt(f):
    """The TEI header's <publicationStmt> as text ("" if none): where the builders write rights statements."""
    m = re.search(r"<publicationStmt\b.*?</publicationStmt>", f.read_text(encoding="utf-8"), re.S)
    return m.group(0) if m else ""


def check_rights(item, meta):
    """Refuse to package an item whose metadata or TEI still carries the old blanket rights claims: the files are
    copied as they are, and the README must not contradict them."""
    stale = (["item.json"] if str(meta.get("rights") or "").strip().lower() == OLD_RIGHTS_VALUE else []) + \
        [f"tei/{f.name}" for f in sorted((item / "tei").glob("*.xml")) if OLD_TEI_CLAIMS.search(publication_stmt(f))]
    if stale:
        raise SystemExit(f"{item.name}: old rights claims in {', '.join(stale)}. Set item.json \"rights\" to Gpura's "
                         f"licence or \"not stated by Gpura\" and rebuild the TEI (run.py {item.as_posix()} --stages "
                         f"tei,html,check,site; a dictionary encoding with pipeline/dict/make_dict_tei.py) before "
                         f"packaging.")


def package(item):
    meta = json.loads((item / "item.json").read_text(encoding="utf-8"))
    check_rights(item, meta)
    pages = sorted((f.name.split(".")[0] for f in (item / "ocr").glob("p*.lines.json")), key=lambda p: int(p[1:]))
    buf = io.BytesIO()
    root = item.name
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f"{root}/README.txt", readme(meta, item, pages, sources(item, pages)))
        z.writestr(f"{root}/item.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        for f in sorted((item / "tei").glob("*.xml")):
            z.write(f, f"{root}/tei/{f.name}")
        for p in pages:
            for kind, folder in (("page", "page"), ("alto", "alto")):
                f = item / "page" / f"{p}.{kind}.xml"
                if f.exists():
                    z.write(f, f"{root}/{folder}/{f.name}")
        z.writestr(f"{root}/text/{root}.txt", plain_text(item, pages))
        base = meta.get("iiif_image_base", "")
        z.writestr(f"{root}/images.txt", "".join(f"{p}\t{base}{int(p[1:]):04d}.jpg/full/max/0/default.jpg\n" for p in pages))
        by_page = text_by_page(item, pages, meta)
        notice = (REPO / "NOTICE-data").read_text(encoding="utf-8")
        z.writestr(f"{root}/NOTICE.txt", notice + (f"\nText of this item\n{by_page}" if by_page else ""))
    off_site = meta.get("site_mode") == "light"
    folder = DIST if off_site else OUT
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{root}.zip").write_bytes(buf.getvalue())
    return {"item": root, "pages": len(pages), "bytes": len(buf.getvalue()),
            "url": (RELEASE_URL if off_site else "downloads/") + f"{root}.zip"}


def zip_path(r):
    return (DIST if r.get("url", "").startswith("http") else OUT) / f"{r['item']}.zip"


def main():
    args = sys.argv[1:]
    all_only = "--all-only" in args             # only rebuild the all-books ZIP and the index from existing ZIPs
    args = [x for x in args if x != "--all-only"]
    names = [] if all_only else (args or sorted(p.name for p in (REPO / "docs" / "specimen").iterdir()
                                              if (p / "pages.json").exists()))
    res = []
    for n in names:
        r = package(REPO / "items" / n)
        res.append(r)
        print(f"  {n}: {r['pages']} pages, {r['bytes'] / 1e6:.1f} MB")
    idx = OUT / "index.json"
    old = {r["item"]: r for r in json.loads(idx.read_text(encoding="utf-8")) if r["item"] != "*"} if idx.exists() else {}
    old = {k: r for k, r in old.items() if (REPO / "docs" / "specimen" / k / "pages.json").exists()}  # books still on the site
    old.update({r["item"]: r for r in res})
    # the whole sample corpus in one ZIP: every book's package, side by side
    DIST.mkdir(parents=True, exist_ok=True)
    missing = [r["item"] for r in old.values() if not zip_path(r).exists()]
    if missing:   # e.g. a fresh checkout: light books' ZIPs are not in git; a partial ZIP must never reach the release
        raise SystemExit(f"missing ZIPs for {len(missing)} books ({', '.join(missing[:5])}…): "
                         f"run python pipeline/tools/package.py {' '.join(missing[:3])} … first")
    old_zips = []                 # ZIPs made before the licence change carry LICENSE.txt (CC0) instead of NOTICE.txt
    for r in old.values():
        with zipfile.ZipFile(zip_path(r)) as one:
            if f"{r['item']}/NOTICE.txt" not in one.namelist():
                old_zips.append(r["item"])
    if old_zips:
        raise SystemExit(f"{len(old_zips)} book ZIPs predate the licence notice ({', '.join(old_zips[:5])}…): "
                         f"run python pipeline/tools/package.py {' '.join(old_zips[:3])} … first")
    allz = DIST / "gpura-corpus-sample.zip"
    with zipfile.ZipFile(allz, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for r in sorted(old.values(), key=lambda r: r["item"]):
            with zipfile.ZipFile(zip_path(r)) as one:
                for info in one.infolist():
                    z.writestr(f"gpura-corpus-sample/{info.filename}", one.read(info))
        z.write(REPO / "NOTICE-data", "gpura-corpus-sample/NOTICE.txt")
    (OUT / allz.name).unlink(missing_ok=True)     # the old in-repo copy
    old["*"] = {"item": "*", "file": allz.name, "books": len(old), "bytes": allz.stat().st_size,
                "url": RELEASE_URL + allz.name}
    print(f"  all: {allz.name}, {allz.stat().st_size / 1e6:.1f} MB")
    idx.write_text(json.dumps(sorted(old.values(), key=lambda r: r["item"]), indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
