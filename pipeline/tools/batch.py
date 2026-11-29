#!/usr/bin/env python3
"""Encode a list of books (resumable, several at a time): fetch, align, PAGE, ALTO, TEI, reading view, checks, site.

    python3 pipeline/tools/batch.py [data/showcase-books.json] [--workers 4] [--only slug,...] [--limit N] [--redo]

For each book in the list (from select_books.py): fetches the chosen pages, marks the item "light" (the site
shows Gpura's scans and reads the corpus files from the repository), runs run.py, and records the outcome and
timing in dist/batch-status.json; each book's output goes to dist/logs/<slug>.log. A book already done is skipped,
so the run can be stopped and started again. Books run in parallel (--workers; Tesseract is CPU-bound); Surya,
used on complex pages, takes a GPU lock so only one Surya process uses the GPU at a time. When all books are done,
the download ZIPs (package.py) and the site's book index are built once.
"""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DIST = REPO / "dist"
STATUS = DIST / "batch-status.json"
LOCK = threading.Lock()


def ranges(pages):
    out, start = [], None
    for i, p in enumerate(pages):
        if start is None:
            start = p
        if i == len(pages) - 1 or pages[i + 1] != p + 1:
            out.append(f"{start}-{p}" if p > start else str(p)); start = None
    return ",".join(out)


def encode(b, status, n, total):
    py, slug, t0 = sys.executable, b["slug"], time.time()
    log = DIST / "logs" / f"{slug}.log"
    with LOCK:
        print(f"[{n}/{total}] start {slug}: {len(b['pages'])} pages ({b['kind']}, {b['period']}, {b['language_group']})",
              flush=True)
    state, err = "done", ""
    env = {**os.environ, "PYTHONUTF8": "1", "GPURA_BATCH": "1"}
    with open(log, "w", encoding="utf-8") as lf:
        def run(args):
            return subprocess.run([str(x) for x in args], cwd=REPO, stdout=lf, stderr=subprocess.STDOUT, env=env).returncode
        if run([py, REPO / "pipeline/fetch/gpura.py", slug, "--pages", ranges(b["pages"]), "--items-dir", REPO / "items"]):
            state, err = "failed", "fetch"
        else:
            f = REPO / "items" / slug / "item.json"
            meta = json.loads(f.read_text(encoding="utf-8"))
            meta.update({"site_mode": "light", "kind": b["kind"], "period": b["period"],
                         "language_group": b["language_group"], "whole_book": b["whole_book"],
                         "page_profile": b["page_profile"]})
            f.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            if run([py, REPO / "run.py", REPO / "items" / slug]):
                tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
                state, err = "failed", (tail[0][:200] if tail else "pipeline")
    secs = round(time.time() - t0)
    with LOCK:
        status[slug] = {"state": state, "error": err, "pages": len(b["pages"]), "seconds": secs,
                        "per_page": round(secs / max(1, len(b["pages"])), 1), "when": time.strftime("%Y-%m-%d %H:%M")}
        STATUS.write_text(json.dumps(status, indent=1) + "\n", encoding="utf-8", newline="\n")
        done = sum(1 for v in status.values() if v["state"] == "done")
        print(f"    {state}: {slug} in {secs // 60} min {secs % 60} s ({status[slug]['per_page']} s/page)"
              f"{' — ' + err if err else ''}  [{done} done]", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("list", nargs="?", default=str(REPO / "data" / "showcase-books.json"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", help="comma list of slugs")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redo", action="store_true", help="run books already marked done again")
    ap.add_argument("--no-finish", action="store_true", help="skip packaging and indexing at the end")
    a = ap.parse_args()
    books = json.loads(Path(a.list).read_text(encoding="utf-8"))
    if a.only:
        want = set(a.only.split(","))
        books = [b for b in books if b["slug"] in want]
    (DIST / "logs").mkdir(parents=True, exist_ok=True)
    status = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {}
    todo = [b for b in books if a.redo or status.get(b["slug"], {}).get("state") != "done"]
    if a.limit:
        todo = todo[:a.limit]
    todo.sort(key=lambda b: -len(b["pages"]))          # long books first, so they do not finish last alone
    t0 = time.time()
    print(f"{len(todo)} books to encode ({sum(len(b['pages']) for b in todo)} pages) with {a.workers} workers; "
          f"{sum(1 for b in books if status.get(b['slug'], {}).get('state') == 'done')} already done", flush=True)
    with ThreadPoolExecutor(a.workers) as ex:
        for n, b in enumerate(todo, 1):
            ex.submit(encode, b, status, n, len(todo))
    done = [k for k, v in status.items() if v["state"] == "done" and any(b["slug"] == k for b in books)]
    failed = [k for k, v in status.items() if v["state"] != "done"]
    mins = round((time.time() - t0) / 60)
    print(f"\n{len(done)} books done ({sum(status[k]['pages'] for k in done)} pages) in {mins} min; failed: {failed or 'none'}",
          flush=True)
    if done and not a.no_finish:
        print("packaging downloads and rebuilding the site index…", flush=True)
        subprocess.run([sys.executable, str(REPO / "pipeline" / "tools" / "package.py"), *done], cwd=REPO, check=True)
        spec = importlib.util.spec_from_file_location("run", REPO / "run.py")
        run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)
        run.book_index()
        print("done. Next: python pipeline/tools/release.py (uploads the ZIPs), then commit and push.")


if __name__ == "__main__":
    main()
