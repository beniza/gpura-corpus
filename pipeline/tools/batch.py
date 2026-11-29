#!/usr/bin/env python3
"""Encode a list of books (resumable, several at a time): fetch, align, PAGE, ALTO, TEI, reading view, checks, site.

    python3 pipeline/tools/batch.py [data/showcase-books.json] [--workers 6] [--only slug,...] [--limit N] [--redo]

For each book in the list (from select_books.py): fetches the chosen pages, marks the item "light" (the site
shows Gpura's scans and reads the corpus files from the repository), runs run.py, and records the outcome and
timing in dist/batch-status.json; each book's output goes to dist/logs/<slug>.log. A book already done is skipped,
so the run can be stopped and started again. Books run in parallel (--workers; Tesseract is CPU-bound, one core
per worker; memory is the limit: ~0.25-0.6 GB per worker plus ~2.6 GB for the shared Surya server); Surya, used on
complex pages, takes a GPU lock so only one Surya process uses the GPU at a time. When all books are done, the
download ZIPs (package.py) and the site's book index are built once.

Every file written in one run carries the same timestamp (SOURCE_DATE_EPOCH, kept in dist/batch-run.json), so a
book resumed after a stop comes out byte-identical to its first pass. A progress line with an estimate of the time
left is printed after each book and every minute.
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
RUN = DIST / "batch-run.json"
LOCK = threading.Lock()
PROBE_RATE = 18.0     # worker-seconds per page measured by the probe (368 pages, 4 workers): the estimate until books finish


def ranges(pages):
    out, start = [], None
    for i, p in enumerate(pages):
        if start is None:
            start = p
        if i == len(pages) - 1 or pages[i + 1] != p + 1:
            out.append(f"{start}-{p}" if p > start else str(p)); start = None
    return ",".join(out)


def write_json(path, value):
    """Atomic: a run killed mid-write leaves the old file intact, never a truncated one."""
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def save_status(status):
    write_json(STATUS, status)


def run_epoch():
    """One timestamp for every file this run writes; kept on disk so a resumed run reuses it."""
    rec = json.loads(RUN.read_text(encoding="utf-8")) if RUN.exists() else {}
    given = os.environ.get("SOURCE_DATE_EPOCH")
    if given or not rec.get("source_date_epoch"):   # one given explicitly is kept too, so a resume without it matches
        rec["source_date_epoch"] = given or str(int(time.time()))
        RUN.parent.mkdir(parents=True, exist_ok=True)
        write_json(RUN, rec)
    return rec["source_date_epoch"]


def hm(secs):
    secs = max(0, int(secs))
    return f"{secs // 3600}h{secs % 3600 // 60:02d}m" if secs >= 3600 else f"{secs // 60}m{secs % 60:02d}s"


class Progress:
    """Pages done / total and an estimate of the time left, from the rate of the books finished in this run."""

    def __init__(self, books, status, todo, workers):
        self.workers = workers
        self.total_pages = sum(len(b["pages"]) for b in books)
        self.total_books = len(books)
        todo_slugs = {b["slug"] for b in todo}
        before = [b for b in books if b["slug"] not in todo_slugs and status.get(b["slug"], {}).get("state") == "done"]
        self.done_pages = sum(len(b["pages"]) for b in before)
        self.done_books = len(before)
        self.failed = 0
        self.left_pages = sum(len(b["pages"]) for b in todo)
        self.pending = {b["slug"]: len(b["pages"]) for b in todo}   # not yet started
        self.run_secs = 0.0          # worker-seconds of books finished in this run
        self.run_pages = 0
        self.run_books = 0
        self.inflight = {}           # slug -> (start time, pages)
        self.t0 = time.time()
        self.stop = threading.Event()

    def start(self, slug, pages):
        with LOCK:
            self.pending.pop(slug, None)
            self.inflight[slug] = (time.time(), pages)

    def finish(self, slug, pages, secs, ok):
        with LOCK:
            self.inflight.pop(slug, None)
            self.left_pages -= pages
            if ok:
                self.done_pages += pages
                self.done_books += 1
                self.run_secs += secs
                self.run_pages += pages
                self.run_books += 1
            else:
                self.failed += 1

    def line(self):
        now = time.time()
        rate = self.run_secs / self.run_pages if self.run_books >= 3 and self.run_pages else PROBE_RATE
        # work left per book: in flight = its pages x rate minus time spent; pending = its pages x rate
        left = [max(0.0, n * rate - (now - t)) for t, n in self.inflight.values()] + \
               [n * rate for n in self.pending.values()]
        busy = min(self.workers, len(left)) or 1          # fewer books than workers: not every worker is busy
        eta = max(sum(left) / busy, max(left, default=0.0))   # never less than the longest single book left
        frac = self.done_pages / self.total_pages if self.total_pages else 1.0
        bar = "#" * int(20 * frac) + "-" * (20 - int(20 * frac))
        end = time.strftime("%H:%M", time.localtime(now + eta))
        est = "" if self.run_books >= 3 else " (early estimate)"
        return (f"[{bar}] {frac:4.0%} | {self.done_pages:,}/{self.total_pages:,} pages | "
                f"{self.done_books}/{self.total_books} books | {self.failed} failed | "
                f"elapsed {hm(now - self.t0)} | ETA {hm(eta)} (finishes ~{end}){est}")

    def tick(self, every=60):
        while not self.stop.wait(every):
            with LOCK:
                text = self.line()
            print(text, flush=True)


def encode(b, status, n, total, epoch, progress):
    """Encode one book; any error is recorded as a failed book, never lost in the thread pool."""
    slug, t0 = b["slug"], time.time()
    progress.start(slug, len(b["pages"]))
    try:
        state, err = encode_book(b, n, total, epoch)
    except Exception as e:  # noqa: BLE001
        state, err = "failed", f"{type(e).__name__}: {e}"[:200]
    secs = round(time.time() - t0)
    progress.finish(slug, len(b["pages"]), secs, state == "done")
    with LOCK:
        status[slug] = {"state": state, "error": err, "pages": len(b["pages"]), "seconds": secs,
                        "per_page": round(secs / max(1, len(b["pages"])), 1), "when": time.strftime("%Y-%m-%d %H:%M")}
        save_status(status)
        print(f"    {state}: {slug} in {secs // 60} min {secs % 60} s ({status[slug]['per_page']} s/page)"
              f"{' - ' + err if err else ''}", flush=True)
        print(progress.line(), flush=True)


def encode_book(b, n, total, epoch):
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
        write_json(f, {"showcase_run": True})
    log = DIST / "logs" / f"{slug}.log"
    with LOCK:
        print(f"[{n}/{total}] start {slug}: {len(b['pages'])} pages ({b['kind']}, {b['period']}, {b['language_group']})",
              flush=True)
    state, err = "done", ""
    env = {**os.environ, "PYTHONUTF8": "1", "GPURA_BATCH": "1", "SOURCE_DATE_EPOCH": epoch}
    with open(log, "w", encoding="utf-8") as lf:
        def run(args):
            return subprocess.run([str(x) for x in args], cwd=REPO, stdout=lf, stderr=subprocess.STDOUT, env=env).returncode
        if run([py, REPO / "pipeline/fetch/gpura.py", slug, "--pages", ranges(b["pages"]), "--items-dir", REPO / "items"]):
            state, err = "failed", "fetch"
        else:
            meta = json.loads(f.read_text(encoding="utf-8"))
            meta.update({"site_mode": "light", "showcase_run": True, "kind": b["kind"], "period": b["period"],
                         "language_group": b["language_group"], "whole_book": b["whole_book"],
                         "page_profile": b["page_profile"]})
            write_json(f, meta)
            if run([py, REPO / "run.py", REPO / "items" / slug]):
                tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
                state, err = "failed", (tail[0][:200] if tail else "pipeline")
    return state, err


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # "→" and "—" on a Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("list", nargs="?", default=str(REPO / "data" / "showcase-books.json"))
    ap.add_argument("--workers", type=int, default=6,
                    help="books in parallel (default 6: one core each; ~0.6 GB each plus ~2.6 GB for Surya)")
    ap.add_argument("--only", help="comma list of slugs")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--redo", action="store_true", help="run books already marked done again")
    ap.add_argument("--no-finish", action="store_true", help="skip packaging and indexing at the end")
    ap.add_argument("--unchecked", action="store_true",
                    help="also encode books that probe_books.py has not found reliable (default: refuse them)")
    ap.add_argument("--tick", type=int, default=60, help="seconds between progress lines (default 60)")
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
    epoch = run_epoch()
    t0 = time.time()
    print(f"{len(todo)} books to encode ({sum(len(b['pages']) for b in todo)} pages) with {a.workers} workers; "
          f"{sum(1 for b in books if status.get(b['slug'], {}).get('state') == 'done')} already done; "
          f"timestamp {time.strftime('%Y-%m-%d %H:%M', time.gmtime(int(epoch)))} UTC", flush=True)
    progress = Progress(books, status, todo, a.workers)
    print(progress.line(), flush=True)
    ticker = threading.Thread(target=progress.tick, args=(a.tick,), daemon=True)
    ticker.start()
    try:
        with ThreadPoolExecutor(a.workers) as ex:
            futures = [ex.submit(encode, b, status, n, len(todo), epoch, progress) for n, b in enumerate(todo, 1)]
            for f in futures:
                f.result()        # encode() records its own errors; this surfaces anything unexpected
    finally:
        progress.stop.set()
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
