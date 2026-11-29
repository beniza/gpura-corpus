#!/usr/bin/env python3
"""Probe whether Gpura's text matches the scans, before a long batch run.

    python3 pipeline/tools/probe_books.py [data/showcase-books.json] [--workers 3] [--pages 3] [--reselect]

With --reselect: after each round, books found unreliable are deleted from items/, select_books.py picks
replacements, and the new books are probed, until every chosen book is reliable (at most 6 rounds).

Gpura's text is machine-made (mostly Gemini 2.0 Flash), and on some pages the model invented text that is not on
the page. For each book this fetches and aligns a few typical text pages (prose, verse or table, spread through
the chosen pages) and measures, from the aligner's output:

  placed   share of Gpura's text lines that were placed on a detected line of the scan
  gpura    share of the detected lines that carry Gpura's text (the rest fall back to Tesseract)

A page's score is the higher of the two (on a contents page one printed row may hold several of Gpura's lines, so
"placed" alone is low there although the text is right). A book is "unreliable" when its median page scores
below 0.5. Results are added to
data/gpura-text-check.json (kept for Gpura: which items' text does not match their scans), which
select_books.py reads to leave those books out. The probe pages stay in items/<slug>/ and are reused by batch.py.
"""
import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHECK = REPO / "data" / "gpura-text-check.json"
MIN_SIM = 35          # the aligner's own threshold for pairing a detected line with a source line (auto_lines.py)
LOCK = threading.Lock()


def probe_pages(b, n):
    typed = [p for p in b["pages"] if b["page_profile"].get(str(p)) in ("prose", "verse", "table")] or b["pages"]
    if len(typed) <= n:
        return typed
    return sorted({typed[int(len(typed) * (k + 1) / (n + 1))] for k in range(n)})


def measure(slug, pages):
    out = []
    for p in pages:
        f = REPO / "items" / slug / "ocr" / f"p{p:03d}.lines.json"
        if not f.exists():
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        lines = [l for r in d["regions"] for l in r.get("lines", [])]
        # a line counts only if its Gpura text was paired on similarity (the aligner also pairs lines by order and
        # count between anchors; those forced pairs keep their low similarity and must not certify the text)
        g = sum(1 for l in lines if (l.get("source") or ("gpura" if "match" in l else "tesseract")) == "gpura"
                and (l.get("match") or 0) >= MIN_SIM)
        unplaced = len(d.get("unplaced", []))
        if g + unplaced == 0 and not lines:
            continue          # nothing on the page and no text: not evidence either way
        out.append({"page": p, "lines": len(lines), "gpura_lines": g, "unplaced": unplaced,
                    "placed": round(g / (g + unplaced), 2) if g + unplaced else 0.0,
                    "gpura": round(g / len(lines), 2) if lines else 0.0,
                    "score": round(max(g / (g + unplaced) if g + unplaced else 0, g / len(lines) if lines else 0), 2),
                    "detector": "surya" if (REPO / "items" / slug / "ocr" / f"p{p:03d}.surya.json").exists() else "ours"})
    return out


def curated(slug):
    """An item folder this run did not create, or one with files tracked in git: never touched or deleted."""
    item = REPO / "items" / slug
    if not item.exists():
        return False
    f = item / "item.json"
    m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    tracked = subprocess.run(["git", "ls-files", "--", f"items/{slug}"], cwd=REPO, capture_output=True, text=True).stdout
    return bool(tracked.strip()) or not (m.get("showcase_run") or m.get("site_mode") == "light")


def remove(slug):
    """Delete a book this run fetched and then dropped: its item folder and any site pages built for it."""
    if curated(slug):
        print(f"  kept {slug}: it has tracked or curated files", flush=True)
        return
    shutil.rmtree(REPO / "items" / slug, ignore_errors=True)
    site = REPO / "docs" / "specimen" / slug
    tracked = subprocess.run(["git", "ls-files", "--", f"docs/specimen/{slug}"], cwd=REPO, capture_output=True,
                             text=True).stdout
    if site.exists() and not tracked.strip():
        shutil.rmtree(site, ignore_errors=True)


def write_json(f, value):
    """item.json written atomically: a run stopped mid-write must not leave a file every resume fails on."""
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, f)


def claim(slug):
    """Mark a new item folder as this run's before anything is fetched into it."""
    f = REPO / "items" / slug / "item.json"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        write_json(f, {"showcase_run": True})


def tag(slug):
    f = REPO / "items" / slug / "item.json"
    if f.exists():
        m = json.loads(f.read_text(encoding="utf-8"))
        if not m.get("showcase_run"):
            m["showcase_run"] = True
            write_json(f, m)


def probe(b, n, results):
    slug = b["slug"]
    pages = probe_pages(b, n)
    if curated(slug):      # e.g. a hand-tuned item already in the repository: not part of this run
        with LOCK:
            results[slug] = {"slug": slug, "title": b.get("title"), "verdict": "curated", "pages": []}
            print(f"  curated     {slug}: already in the repository, left alone", flush=True)
        return
    log = REPO / "dist" / "logs" / f"probe-{slug}.log"
    env = {**os.environ, "PYTHONUTF8": "1", "GPURA_BATCH": "1"}
    claim(slug)       # before the first fetch, so a fetch that fails half-way is resumed, not taken for curated
    py = sys.executable
    with open(log, "w", encoding="utf-8") as lf:
        ok = not subprocess.run([py, str(REPO / "pipeline/fetch/gpura.py"), slug, "--pages", ",".join(map(str, pages)),
                                 "--items-dir", str(REPO / "items")], cwd=REPO, stdout=lf, stderr=subprocess.STDOUT,
                                env=env).returncode
        if ok:
            tag(slug)
        ok = ok and not subprocess.run([py, str(REPO / "run.py"), str(REPO / "items" / slug), "--stages", "align"],
                                       cwd=REPO, stdout=lf, stderr=subprocess.STDOUT, env=env).returncode
    pg = measure(slug, pages) if ok else []
    med = statistics.median([x["score"] for x in pg]) if pg else None
    verdict = "error" if not ok else "no evidence" if med is None else "reliable" if med >= 0.5 else "unreliable"
    rec = {"slug": slug, "title": b.get("title"), "year": b.get("year"), "kind": b.get("kind"),
           "verdict": verdict, "median_score": med, "pages": pg}
    with LOCK:
        results[slug] = rec
        tmp = CHECK.with_suffix(".json.part")
        tmp.write_text(json.dumps(dict(sorted(results.items())), ensure_ascii=False, indent=1) + "\n",
                       encoding="utf-8", newline="\n")
        os.replace(tmp, CHECK)
        print(f"  {verdict:11} {slug[:60]:60} score {med}  " +
              " ".join(f"p{x['page']}:{x['score']}/{x['detector'][0]}" for x in pg), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("list", nargs="?", default=str(REPO / "data" / "showcase-books.json"))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--clean", action="store_true", help="delete items/<slug>/ of books found unreliable")
    ap.add_argument("--reselect", action="store_true", help="replace unreliable books and probe again until none")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    rounds = 6 if a.reselect else 1
    for rnd in range(rounds):
        bad = probe_round(a)
        if not (a.reselect and bad):
            break
        for s in bad:
            remove(s)
        if rnd == rounds - 1:
            print(f"\nstill {len(bad)} unreliable books after {rounds} rounds: see data/gpura-text-check.json", flush=True)
            break
        print(f"\nround {rnd + 1}: replacing {len(bad)} books…", flush=True)
        subprocess.run([sys.executable, str(REPO / "pipeline/tools/select_books.py"), "--out", a.list],
                       cwd=REPO, check=True, env={**os.environ, "PYTHONUTF8": "1"})
    books = json.loads(Path(a.list).read_text(encoding="utf-8"))
    results = json.loads(CHECK.read_text(encoding="utf-8")) if CHECK.exists() else {}
    unchecked = [b["slug"] for b in books if results.get(b["slug"], {}).get("verdict") not in ("reliable", "no evidence")]
    if unchecked:     # errors (e.g. a failed download) or books left unprobed: the batch must not run on them yet
        sys.exit(f"{len(unchecked)} books not yet checked ({', '.join(unchecked[:5])}): run the probe again; "
                 f"see dist/logs/probe-<slug>.log")


def probe_round(a):
    books = json.loads(Path(a.list).read_text(encoding="utf-8"))
    results = json.loads(CHECK.read_text(encoding="utf-8")) if CHECK.exists() else {}
    todo = [b for b in books if results.get(b["slug"], {}).get("verdict") not in ("reliable", "unreliable", "curated")]
    (REPO / "dist" / "logs").mkdir(parents=True, exist_ok=True)
    print(f"probing {len(todo)} books ({len(books) - len(todo)} already probed)", flush=True)
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(lambda b: probe(b, a.pages, results), todo))
    v = [results[b["slug"]]["verdict"] for b in books if b["slug"] in results]
    bad = [b["slug"] for b in books if results.get(b["slug"], {}).get("verdict") in ("unreliable", "curated")]
    print(f"\n{v.count('reliable')} reliable, {len(bad)} unreliable, {v.count('no evidence')} no evidence, "
          f"{v.count('error')} errors")
    if a.clean:
        for s in bad:
            remove(s)
    if bad and not a.reselect:
        print("re-run select_books.py: it leaves the unreliable books out and picks others; then probe again.")
    return bad


if __name__ == "__main__":
    main()
