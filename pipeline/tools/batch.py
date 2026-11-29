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


def save_status(status):
    tmp = STATUS.with_suffix(".json.part")      # atomic: a run killed mid-write leaves the old file intact
    tmp.write_text(json.dumps(status, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, STATUS)


def encode(b, status, n, total):
    """Encode one book; any error is recorded as a failed book, never lost in the thread pool."""
    slug, t0 = b["slug"], time.time()
    try:
        state, err = encode_book(b, n, total)
    except Exception as e:  # noqa: BLE001
        state, err = "failed", f"{type(e).__name__}: {e}"[:200]
    secs = round(time.time() - t0)
    with LOCK:
        status[slug] = {"state": state, "error": err, "pages": len(b["pages"]), "seconds": secs,
                        "per_page": round(secs / max(1, len(b["pages"])), 1), "when": time.strftime("%Y-%m-%d %H:%M")}
        save_status(status)
        done = sum(1 for v in status.values() if v["state"] == "done")
        print(f"    {state}: {slug} in {secs // 60} min {secs % 60} s ({status[slug]['per_page']} s/page)"
              f"{' — ' + err if err else ''}  [{done} done]", flush=True)


def encode_book(b, n, total):
    py, slug = sys.executable, b["slug"]
    if not b["pages"]:
        return "failed", "no pages chosen"
    f = REPO / "items" / slug / "item.json"
    if f.exists():   # never re-encode an item this run did not create (curated, hand-tuned items)
        m = json.loads(f.read_text(encoding="utf-8"))
        if not (m.get("showcase_run") or m.get("site_mode") == "light"):
            return "skipped", "curated item already in the repository"
    else:            # claim it before the first fetch, so a fetch that fails half-way is resumed next time
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"showcase_run": True}, indent=2) + "\n", encoding="utf-8", newline="\n")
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
            meta.update({"site_mode": "light", "showcase_run": True, "kind": b["kind"], "period": b["period"],
                         "language_group": b["language_group"], "whole_book": b["whole_book"],
                         "page_profile": b["page_profile"]})
            f.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
            if run([py, REPO / "run.py", REPO / "items" / slug]):
                tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
                state, err = "failed", (tail[0][:200] if tail else "pipeline")
    return state, err


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # "→" and "—" on a Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("list", nargs="?", default=str(REPO / "data" / "showcase-books.json"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", help="comma list of slugs")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redo", action="store_true", help="run books already marked done again")
    ap.add_argument("--no-finish", action="store_true", help="skip packaging and indexing at the end")
    ap.add_argument("--unchecked", action="store_true",
                    help="also encode books that probe_books.py has not found reliable (default: refuse them)")
    a = ap.parse_args()
    books = json.loads(Path(a.list).read_text(encoding="utf-8"))
    if a.only:
        want = set(a.only.split(","))
        books = [b for b in books if b["slug"] in want]
    check_f = REPO / "data" / "gpura-text-check.json"
    check = json.loads(check_f.read_text(encoding="utf-8")) if check_f.exists() else {}
    unchecked = [b["slug"] for b in books if check.get(b["slug"], {}).get("verdict") not in ("reliable", "no evidence")]
    if unchecked and not a.unchecked:
        sys.exit(f"{len(unchecked)} books have not passed the text check ({', '.join(unchecked[:5])}…): "
                 f"run python pipeline/tools/probe_books.py --reselect first (or pass --unchecked)")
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
        futures = [ex.submit(encode, b, status, n, len(todo)) for n, b in enumerate(todo, 1)]
        for f in futures:
            f.result()        # encode() records its own errors; this surfaces anything unexpected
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
