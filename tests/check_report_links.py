#!/usr/bin/env python3
"""Check every link and image on a generated page of the site (default: docs/sarvam-requirements/index.html).

    python tests/check_report_links.py                 # links inside the site and the repository, offline
    python tests/check_report_links.py --online        # also fetch every outside URL once (curl), expect HTTP 200

What is checked, for every href and src on the page (each distinct URL once):
  #id                      an element with that id is on the page
  ../read/?b=B#id          book B is on the site (docs/specimen/B/book.json); id is one of its pages (pNNN), or a line
                           of that page in the reader's data (docs/specimen/B/data/pNNN.json): the line the reader
                           selects
  ../search/?q=Q&exact=1&b=B1,B2
                           every book is in the search index; the search finds at least one line, unless the count it
                           is attached to is 0 (title "...: 0 lines"); the tooltip's line count is what the search finds
  ../book/?b=B             book B is on the site
  other relative URLs      the file exists under docs/ (a folder needs its index.html)
  github.com/beniza/gpura-corpus/blob/main/PATH#Ln
                           PATH is in git at origin/main (or HEAD) and has at least n lines
  anything else            with --online: curl gets HTTP 200
"""
import argparse
import html
import json
import re
import subprocess
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlparse

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs"
BLOB = "https://github.com/beniza/gpura-corpus/blob/main/"


class Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls, self.ids, self.titles = [], set(), {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(a["id"])
        for k in ("href", "src"):
            if a.get(k) and tag not in ("link", "script"):
                self.urls.append((tag, a[k]))
                if a.get("title"):
                    self.titles.setdefault(a[k], a["title"])
            elif a.get(k) and tag in ("link", "script") and not a[k].startswith("http"):
                self.urls.append((tag, a[k]))


_json = {}


def load(p):
    if p not in _json:
        _json[p] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    return _json[p]


def reader_ids(book, page):
    d = load(DOCS / "specimen" / book / "data" / f"{page}.json")
    if d is None:
        return None
    return {l.get("id") for r in d.get("regions") or [] for l in r.get("lines") or []}


def check_read(q, frag):
    b = q.get("b", [""])[0]
    book = load(DOCS / "specimen" / b / "book.json")
    if not book:
        return f"book {b} not on the site"
    pages = {p["id"] for p in book.get("pages") or []}
    if not frag:
        return None
    page = frag.split("_")[0]
    if page not in pages:
        return f"{b}: page {page} not in book.json"
    if "_" in frag:
        ids = reader_ids(b, page)
        if ids is None:
            return f"{b}: no data for {page}"
        if frag not in ids:
            return f"{b}: line {frag} not in data/{page}.json"
    return None


def search_lines(q, books):
    terms = [unicodedata.normalize("NFC", t) for t in q.split()]
    n = 0
    for b in books:
        d = load(DOCS / "search" / "data" / f"{b}.json")
        for p in (d or {}).get("p", []):
            for _, t in p[2]:
                t = unicodedata.normalize("NFC", t)
                if all(x in t for x in terms):
                    n += 1
    return n


def check_search(q, title):
    qs, books = q.get("q", [""])[0], [x for x in q.get("b", [""])[0].split(",") if x]
    if not qs.strip():
        return "empty query"
    if q.get("exact", [""])[0] != "1":
        return "not an exact-spelling search"
    index = {b["b"] for b in load(DOCS / "search" / "data" / "index.json")["books"]}
    bad = [b for b in books if b not in index]
    if bad:
        return f"books not in the search index: {bad}"
    n = search_lines(qs, books)
    m = re.search(r": ([\d,]+) lines", title or "")
    if m and int(m.group(1).replace(",", "")) != n:
        return f"tooltip says {m.group(1)} lines, the search finds {n}"
    return None


_git = {}


def git_lines(path):
    if path not in _git:
        r = None
        for ref in ("origin/main", "HEAD"):
            p = subprocess.run(["git", "-C", str(REPO), "show", f"{ref}:{path}"], capture_output=True)
            if p.returncode == 0:
                r = p.stdout.decode("utf-8").replace("\r\n", "\n").split("\n")
                break
        _git[path] = r
    return _git[path]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?", default=str(DOCS / "sarvam-requirements" / "index.html"))
    ap.add_argument("--online", action="store_true")
    a = ap.parse_args()
    page = Path(a.page).resolve()
    base = "file:///" + page.relative_to(DOCS).as_posix()
    P = Links()
    P.feed(page.read_text(encoding="utf-8"))
    seen, problems, kinds, outside = set(), [], {}, []
    total = len(P.urls)
    for tag, u in P.urls:
        if u in seen:
            continue
        seen.add(u)
        kind, err = "other", None
        if u.startswith("#"):
            kind = "anchor"
            if unquote(u[1:]) not in P.ids:
                err = "no such id on the page"
        elif u.startswith(BLOB):
            kind = "github"
            path, _, frag = u[len(BLOB):].partition("#")
            lines = git_lines(unquote(path))
            if lines is None:
                err = "not in git"
            elif frag:
                n = int(frag[1:])
                if n > len(lines) or not lines[n - 1].strip():
                    err = f"line {n} missing or empty"
            outside.append(u.split("#")[0])
        elif re.match(r"https?://", u):
            kind = "outside"
            outside.append(u)
        else:
            full = urlparse(urljoin(base, u))
            q, rel = parse_qs(full.query), full.path.lstrip("/")
            if rel.startswith("read/"):
                kind, err = "reader", check_read(q, unquote(full.fragment))
            elif rel.startswith("search/") and "q" in q:
                kind, err = "search", check_search(q, P.titles.get(u))
            elif rel.startswith("book/"):
                kind = "book"
                b = q.get("b", [""])[0]
                if not (DOCS / "specimen" / b / "book.json").exists():
                    err = f"book {b} not on the site"
            else:
                kind = "file"
                f = DOCS / unquote(rel)
                if rel.endswith("/") or f.is_dir():
                    f = f / "index.html"
                if not f.exists():
                    err = f"{f.relative_to(DOCS)} missing"
        kinds[kind] = kinds.get(kind, 0) + 1
        if err:
            problems.append(f"{kind}: {u[:140]}: {err}")
    if a.online:
        for u in sorted(set(outside)):
            r = subprocess.run(["curl", "-s", "-o", "/dev/null" if sys.platform != "win32" else "NUL", "-w", "%{http_code}",
                                "-L", "--max-time", "60", u], capture_output=True, text=True)   # curl's own user agent: Gpura refuses others
            if r.stdout.strip() != "200":
                problems.append(f"online: {u}: HTTP {r.stdout.strip() or r.returncode}")
        kinds["fetched online"] = len(set(outside))
    print(f"{page.relative_to(REPO)}: {total} links and images, {len(seen)} distinct: "
          + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    for p in problems:
        print("  PROBLEM", p)
    print(f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
