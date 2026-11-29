#!/usr/bin/env python3
"""Choose books for a showcase run, and the pages to encode in each, from Gpura's own text.

    python3 pipeline/tools/select_books.py [--books 100] [--full 5] [--pages 25] [--seed 1]
        → data/showcase-books.json

Reads data/gpura-survey.csv (which items have Gpura text; survey of 28 Nov 2026). Only items with Gpura text on
at least 90% of their pages are considered, so no OCR or AI is needed. Steps:
  1. Tag each candidate with a period, a language group and a kind (from its title and slug).
  2. Draw a pool spread over period x language x kind and download each pool book's text (one request per book:
     the full-text file, split at its page markers; per-page files when that is missing or does not match).
  3. Profile every page from its text: empty, sparse (title or picture page), contents (rows ending in page
     numbers), table (many figures), verse (short lines), prose.
  4. Pick books greedily so that every period, language, kind and page type is covered, then the rest at random.
  5. In each book pick up to --pages pages: the title page, contents, tables, verse, sparse pages, the last text
     page, and evenly spaced prose; not the run of blank or library pages at the start.
--full books (60 to 220 pages, of different kinds) are encoded whole.
"""
import argparse, csv, json, random, re, subprocess, sys, unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline" / "fetch"))
from gpura import clean_gpura_text   # noqa: E402

KINDS = [  # first match wins; tested on slug + titles
    ("periodical", r"\bvol\b|volume|issue|lakkam|\bmasika|magazine|weekly|monthly|deepika|patrika|journal|bulletin|"
                   r"souvenir|smaranika|visheshal|annual|\d{4}-\d{2}-[a-z]{3}-\d{2}|varthamana|dootan|nasrani"),
    ("dictionary", r"nighantu|kosham|kosam|dictionary|sabdatharavali|vocabulary|glossary|lexicon"),
    ("verse", r"pattu|paattu|keerthan|kavitha|kavya|songs|hymn|ganang|slokam|sloka|thullal|attakatha|kilippattu|"
              r"vanchippattu|poem|poetry|sathakam|mahakavyam|khandakavyam"),
    ("drama", r"natakam|nadakam|drama|play\b"),
    ("textbook", r"padavali|reader|textbook|text-book|standard|\bclass\b|primer|ganitham|arithmetic|algebra|geometry|"
                 r"grammar|vyakaranam|lessons|paadam|padam|exercise|copy-book|geography|bhoomisasthram"),
    ("report", r"report|commission|census|gazette|administration|budget|manual|\bact\b|rules|proceedings|"
               r"statistics|accounts|directory|catalogue|calendar|almanac|panchangam"),
    ("religious", r"bible|vedapusthakam|prarthana|liturgy|kurbana|catechism|bhagavatham|ramayanam|gita|sermon|"
                  r"suvisesham|sabha|church|temple|kshethram|mahatmyam|devotion|novena"),
    ("fiction", r"novel|kathakal|katha\b|stories|story|charithram-novel"),
    ("biography", r"jeevacharithram|charithram|biography|life of|memoir|ormakal|athmakatha|autobiography"),
]
PERIODS = [(0, 1874, "before 1875"), (1875, 1899, "1875-1899"), (1900, 1924, "1900-1924"), (1925, 1949, "1925-1949"),
           (1950, 1974, "1950-1974"), (1975, 1999, "1975-1999"), (2000, 9999, "2000 on")]
MARK = re.compile(r"\n?-{2,}\s*-+\s*Page No\s*(\d+)\s*-+\s*-{2,}\n")


def is_curated(item):
    """An item folder this showcase run did not create (probe_books.py / batch.py tag theirs)."""
    f = item / "item.json"
    if not f.exists():
        return False
    m = json.loads(f.read_text(encoding="utf-8"))
    return not (m.get("showcase_run") or m.get("site_mode") == "light")


def kind_of(r):
    s = " ".join((r["slug"], r["alternate_title"], r["types"])).lower()
    for k, rx in KINDS:
        if re.search(rx, s):
            return k
    return "general"


def period_of(r):
    y = int(r["year"]) if r["year"] else 0
    return next((p for a, b, p in PERIODS if a <= y <= b), "undated") if y else "undated"


def lang_of(r):
    l = set(r["languages"].split("+")) - {""}
    if l == {"ml"}: return "Malayalam"
    if l == {"en"}: return "English"
    if l == {"en", "ml"}: return "Malayalam+English"
    if l & {"sa", "hi", "ta", "kn", "te", "la", "syr", "ar"}: return "other languages"
    return "other" if l else "unrecorded"


def curl(url):
    """Text of url; None if it does not exist (404/410). Any other failure raises, so it is never cached."""
    for k in range(3):
        p = subprocess.run(["curl", "-s", "-L", "--max-time", "120", "-w", "\n%{http_code}", url], capture_output=True)
        body, _, code = p.stdout.rpartition(b"\n")
        code = code.strip()
        if p.returncode == 0 and code == b"200":
            return body.decode("utf-8", "replace")
        if code in (b"404", b"410"):
            return None
        __import__("time").sleep(3 * (k + 1))
    raise RuntimeError(f"download failed: {url} (curl exit {p.returncode}, HTTP {code.decode() or '-'})")


CACHE = REPO / ".cache" / "select-text"


def page_texts(r):
    """{canvas: cleaned text} for every canvas of the book (cached in .cache/select-text/)."""
    s, n = r["slug"], int(r["canvases"])
    cf = CACHE / f"{s}.json"
    if cf.exists():
        return {int(k): v for k, v in json.loads(cf.read_text(encoding="utf-8")).items()}
    full = curl(f"https://artifacts.gpura.org/public/{s}/text/{s}-full.txt") if r["full_text_file"] == "1" else None
    pages = {}
    if full:
        parts = MARK.split(full)
        for i in range(1, len(parts) - 1, 2):
            pages[int(parts[i])] = parts[i + 1]
    if len(pages) != n:   # no full-text file, or its markers do not match the canvases
        with ThreadPoolExecutor(8) as ex:
            got = list(ex.map(lambda k: curl(f"https://artifacts.gpura.org/public/{s}/text/{k:04d}.txt"), range(1, n + 1)))
        pages = {k: t for k, t in zip(range(1, n + 1), got) if t is not None}
    out = {k: clean_gpura_text(t)[0] for k, t in pages.items()}
    if len(out) >= 0.9 * n:          # cache only a complete download: a network failure must not stick
        CACHE.mkdir(parents=True, exist_ok=True)
        cf.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def profile(t):
    """Page type from its text alone."""
    t = unicodedata.normalize("NFC", t or "")
    lines = [l.strip() for l in t.splitlines() if l.strip()]
    chars = sum(len(l) for l in lines)
    if chars < 15:
        return "empty"
    if chars < 160 or len(lines) <= 3:
        return "sparse"
    num_end = sum(bool(re.search(r"(\d+|\.{3,})\s*$", l)) for l in lines)
    digits = sum(c.isdigit() for c in t) / max(1, chars)
    if digits >= 0.15 or t.count("|") >= 8:              # figures: tables, accounts, statistics
        return "table"
    if len(lines) >= 5 and (num_end / len(lines) >= 0.45 or t.count("....") >= 4):
        return "contents"                                  # rows ending in a page number (contents, index, lists)
    med = sorted(len(l) for l in lines)[len(lines) // 2]
    if len(lines) >= 8 and med <= 28:
        return "verse"                                     # short lines: verse, songs, lists, narrow columns
    return "prose"


def pick_pages(prof, want):
    """Up to `want` canvases showing the book's variety; leading blank/library pages skipped."""
    order = sorted(prof)
    text = [k for k in order if prof[k] != "empty"]
    if len(text) <= want:
        return text
    n = len(order)
    chosen = []
    def add(ks, m):
        for k in ks:
            if len([c for c in chosen if c in ks]) >= m or len(chosen) >= want:
                break
            if k not in chosen:
                chosen.append(k)
    first_dense = next((k for k in text if prof[k] in ("prose", "verse", "contents", "table")), text[0])
    add([k for k in text if k <= first_dense and prof[k] == "sparse"][-2:], 2)     # title page(s) just before the text
    add([k for k in text if prof[k] == "contents"], 2)
    add([k for k in text if prof[k] == "table"][::3] or [], 3)
    add([k for k in text if prof[k] == "verse"][::4] or [], 3)
    add([k for k in text if prof[k] == "sparse" and k > first_dense][:: 5] or [], 2)  # pictures, section titles
    add([text[-1]], 1)
    rest = [k for k in text if k not in chosen and k >= first_dense]
    need = want - len(chosen)
    if need > 0 and rest:
        step = len(rest) / need
        chosen += [rest[int(i * step)] for i in range(need)]
    return sorted(set(chosen))[:want]


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # "→" and "—" on a Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("--books", type=int, default=100)
    ap.add_argument("--full", type=int, default=5)
    ap.add_argument("--pages", type=int, default=25)
    ap.add_argument("--pool", type=int, default=320)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(REPO / "data" / "showcase-books.json"))
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    rows = list(csv.DictReader(open(REPO / "data" / "gpura-survey.csv", encoding="utf-8")))
    cand = [r for r in rows if r["manifest"] == "200" and r["canvases"] and int(r["canvases"]) >= 8
            and int(r["text_canvases"] or 0) >= 0.9 * int(r["canvases"])]
    for r in cand:
        r["kind"], r["period"], r["lang"] = kind_of(r), period_of(r), lang_of(r)
        r["manuscript"] = bool(re.search(r"manuscript|palm", r["formats"], re.I) or re.search(r"-ms$|manuscript", r["slug"]))
    # books whose Gpura text was found not to match the scans (probe_books.py) are left out; books already
    # checked and found reliable are kept, with their pages, so a re-run only replaces the unreliable ones
    check = json.loads((REPO / "data" / "gpura-text-check.json").read_text(encoding="utf-8"))         if (REPO / "data" / "gpura-text-check.json").exists() else {}
    bad = {k for k, v in check.items() if v["verdict"] == "unreliable"}
    prev = {b["slug"]: b for b in json.loads(Path(a.out).read_text(encoding="utf-8"))} if Path(a.out).exists() else {}
    keep = {k for k in prev if check.get(k, {}).get("verdict") in ("reliable", "no evidence")}
    # books already in the repository that this run did not make (curated items such as the reviewed specimen or
    # the Gundert dictionary page) must not be re-encoded, made light, or deleted by the probe
    existing = {f.parent.name for f in (REPO / "items").glob("*/item.json") if is_curated(f.parent)}
    cand = [r for r in cand if r["slug"] not in bad and r["slug"] not in existing]
    print(f"{len(cand)} candidates with Gpura text on 90%+ of pages ({len(bad)} left out: text does not match "
          f"the scans; {len(keep)} kept from the last selection)", flush=True)
    for f in ("kind", "period", "lang"):
        print(" ", f, dict(Counter(r[f] for r in cand).most_common()), flush=True)

    # 2. pool: round-robin over strata so rare cells are drawn first
    cells = {}
    for r in cand:
        cells.setdefault((r["period"], r["lang"], r["kind"]), []).append(r)
    for v in cells.values():
        rnd.shuffle(v)
    pool = [r for r in cand if r["slug"] in keep]
    for v in cells.values():
        v[:] = [r for r in v if r["slug"] not in keep]
    while len(pool) < a.pool and any(cells.values()):
        for key in sorted(cells, key=lambda k: len(cells[k])):
            if cells[key] and len(pool) < a.pool:
                pool.append(cells[key].pop())
    print(f"pool of {len(pool)}; downloading their text…", flush=True)

    def prof_book(r):
        try:
            texts = page_texts(r)
        except Exception as e:  # noqa: BLE001
            print("  skip", r["slug"], e, flush=True); return None
        r["profile"] = {k: profile(t) for k, t in texts.items()}
        return r
    with ThreadPoolExecutor(4) as ex:
        pool = [r for r in ex.map(prof_book, pool) if r and r["profile"]]
    for r in pool:
        c = Counter(r["profile"].values())
        r["page_types"] = dict(c)
        r["complexity"] = sorted(t for t in ("contents", "table", "verse") if c[t])

    # 4. greedy coverage of attribute values, then random fill
    def feats(r):
        f = {("kind", r["kind"]), ("period", r["period"]), ("lang", r["lang"])}
        f |= {("page", t) for t in r["complexity"]}
        n = int(r["canvases"])
        f.add(("size", "short" if n < 60 else "medium" if n < 250 else "long"))
        return f
    chosen, seen = [r for r in pool if r["slug"] in keep], Counter()
    for r in chosen:
        seen.update(feats(r))
    left = [r for r in pool if r["slug"] not in keep]
    if sum(r["manuscript"] for r in chosen) >= 2:        # the cap holds for kept books too
        left = [r for r in left if not r["manuscript"]]
    while left and len(chosen) < a.books:
        best = max(left, key=lambda r: (sum(1 / (1 + seen[f]) for f in feats(r)), rnd.random()))
        chosen.append(best); left.remove(best)
        seen.update(feats(best))
        if best["manuscript"] and sum(c["manuscript"] for c in chosen) >= 2:   # handwriting: two test cases are enough
            left = [r for r in left if not r["manuscript"]]

    # whole books: different kinds, 60-220 pages, with at least two page types beyond prose
    def whole_ok(r):
        n = int(r["canvases"])
        return (not r["manuscript"] and 60 <= n <= 220 and r["page_types"].get("empty", 0) <= 0.12 * n
                and len(r["profile"]) == n)                 # every page's text present, so the book is truly whole
    full = [r for r in chosen if prev.get(r["slug"], {}).get("whole_book") and whole_ok(r)][:a.full]
    kinds = {r["kind"] for r in full}
    ranked = sorted((r for r in chosen if whole_ok(r)), key=lambda r: (-len(r["complexity"]), rnd.random()))
    for ml_only in (True, False):          # at least three Malayalam books, then any language
        for r in ranked:
            if len(full) >= a.full or (ml_only and sum(f["lang"] == "Malayalam" for f in full) >= 3):
                break
            if r not in full and r["kind"] not in kinds and (r["lang"] == "Malayalam" or not ml_only):
                full.append(r); kinds.add(r["kind"])
    out = []
    for r in chosen:
        if not any(t != "empty" for t in r["profile"].values()):
            continue                                     # nothing to encode
        whole = r in full
        pages = sorted(r["profile"]) if whole else pick_pages(r["profile"], a.pages)
        if r["slug"] in keep and prev[r["slug"]]["whole_book"] == whole:
            pages = prev[r["slug"]]["pages"]
        out.append({"slug": r["slug"], "title": r["title"], "title_en": r["alternate_title"], "year": r["year"],
                    "languages": r["languages"], "kind": r["kind"], "period": r["period"], "language_group": r["lang"],
                    "canvases": int(r["canvases"]), "page_types": r["page_types"], "whole_book": whole,
                    "pages": pages, "page_profile": {str(k): r["profile"][k] for k in pages}})
    out.sort(key=lambda b: (not b["whole_book"], b["period"], b["slug"]))
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"\n{len(out)} books, {sum(len(b['pages']) for b in out)} pages "
          f"({sum(len(b['pages']) for b in out if b['whole_book'])} in {len(full)} whole books) → {a.out}")
    for f in ("kind", "period", "language_group"):
        print(" ", f, dict(Counter(b[f] for b in out).most_common()))
    print("  page types", dict(sum((Counter(b["page_profile"].values()) for b in out), Counter())))
    print("  whole books:", [(b["slug"], b["canvases"], b["kind"]) for b in out if b["whole_book"]])


if __name__ == "__main__":
    main()
