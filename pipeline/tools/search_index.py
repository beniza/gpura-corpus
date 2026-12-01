#!/usr/bin/env python3
"""Build the static full-text search index of the site: docs/search/data/.

    python pipeline/tools/search_index.py          # every book in docs/specimen/

run.py's book_index() calls build() after it writes docs/specimen/index.json, so every site build (one book with
run.py, or a batch with batch.py) refreshes the index. Reads only the site's own files: docs/specimen/index.json
(the books), docs/specimen/<item>/book.json (page order, Malayalam author) and docs/specimen/<item>/data/pNNN.json
(every line's text and id). Nothing is normalised here: the browser normalises (docs/search/find.js), so the index
keeps the text exactly as the reader shows it and the matching rules live in one place.

Format (version 1). All files are UTF-8 JSON without spaces; GitHub Pages serves them gzip-compressed.

docs/search/data/index.json, the manifest (loaded for every search; small):
    {"format": 1,
     "books": [{"b": "<item>",            the book's folder under docs/specimen/ and the reader's ?b=
                "t": "<title>", "te": "<English title>", "a": "<author>", "am": "<author in Malayalam>",
                "y": "<date as printed in the record>",
                "c": "<cover image URL, absolute or relative to docs/>",
                "f": "<item>.json",        its shard, next to this file
                "n": 1234,                 lines with text
                "p": 120,                  pages with text
                "s": 56789}, ...]}         shard size in bytes (uncompressed), for progress
    Keys with no value are left out.

docs/search/data/<item>.json, one shard per book (loaded only when that book is searched):
    {"format": 1, "b": "<item>",
     "p": [["p156", "146", [["r02_l001", "<line text>"], ...]], ...]}
    One entry per page that has text, in reading order: page id, printed page number (or null), and its lines in
    order. A line's full id, which the reader takes as #<id>, is "<page id>_<line suffix>" (p156_r02_l001).

Shards of books no longer on the site are deleted; files are rewritten only when their content changes.
"""
import json, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FORMAT = 1


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"


def _write(path, text):
    """Write only when the content changed (keeps git diffs and mtimes quiet)."""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    return True


def shard(folder, item):
    """The pages with text of one book, as the shard's "p" list."""
    pages = _load(folder / "book.json").get("pages") or []
    out = []
    for p in pages:
        f = folder / "data" / f"{p['id']}.json"
        if not f.exists():
            continue
        d = _load(f)
        lines = []
        for r in d.get("regions") or []:
            for l in r.get("lines") or []:
                t = (l.get("text") or "").strip()
                lid = l.get("id") or ""
                if not t or not lid.startswith(p["id"] + "_"):
                    continue
                lines.append([lid[len(p["id"]) + 1:], t])
        if lines:
            out.append([p["id"], p.get("printed") or d.get("printed") or None, lines])
    return out


def build(repo=REPO, quiet=False):
    spec = repo / "docs" / "specimen"
    out = repo / "docs" / "search" / "data"
    out.mkdir(parents=True, exist_ok=True)
    books, keep, changed = [], {"index.json"}, 0
    for m in _load(spec / "index.json"):
        item = m["item"]
        folder = spec / item
        if not (folder / "book.json").exists():
            continue
        pages = shard(folder, item)
        if not pages:
            continue
        text = _dump({"format": FORMAT, "b": item, "p": pages})
        fname = f"{item}.json"
        changed += _write(out / fname, text)
        keep.add(fname)
        bj = _load(folder / "book.json")
        cover = m.get("cover_url") or (f"specimen/{item}/{m['cover']}.jpg" if m.get("cover") else None)
        rec = {"b": item, "t": m.get("title"), "te": m.get("title_en"), "a": m.get("author"),
               "am": bj.get("author_ml"), "y": m.get("date"), "c": cover, "f": fname,
               "n": sum(len(p[2]) for p in pages), "p": len(pages), "s": len(text.encode("utf-8"))}
        books.append({k: v for k, v in rec.items() if v not in (None, "")})
    changed += _write(out / "index.json", _dump({"format": FORMAT, "books": books}))
    for f in out.glob("*.json"):
        if f.name not in keep:
            f.unlink()
            changed += 1
    if not quiet:
        size = sum(f.stat().st_size for f in out.glob("*.json"))
        print(f"  search index → {out.relative_to(repo).as_posix()}/ ({len(books)} books, "
              f"{sum(b['n'] for b in books):,} lines, {size / 1e6:.1f} MB; {changed} files changed)")
    return books


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else REPO)
