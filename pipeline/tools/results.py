#!/usr/bin/env python3
"""Score every page of a batch run with the reproduction benchmark and summarise for the site's results page.

    python3 pipeline/tools/results.py [data/showcase-books.json] [--workers 6]   → docs/results/results.json

For each encoded page of each book that batch.py finished (dist/batch-status.json), the three measures of
repro_bench.py: ink inside encoded line boxes, text reproduced (against the page's source text, Gpura's), and
reading order kept. Pages are grouped by page type (from the text profile in select_books.py), kind of book,
period and language; each group reports the median of each measure and the share of pages at 95% or more.
Also summarises the probe's text check (data/gpura-text-check.json): books checked and books replaced.
Needs the scans in items/<slug>/images/ (batch.py leaves them there).
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))


def score(job):
    slug, pid = job
    os.environ["GPURA_ITEM_DIR"] = str(REPO / "items" / slug)
    import repro_bench as rb
    from rapidfuzz import fuzz
    from rapidfuzz.distance import Levenshtein
    try:
        lines = rb.page_lines(slug, pid)
        texts = [rb.norm(t) for _, t, _ in lines]
        rkind, ref = rb.reference(slug, pid)
        ref = [rb.norm(r) for r in ref if rb.norm(r)]
        err = chars = 0
        idx = []
        for r in ref:
            j = max(range(len(texts)), key=lambda k: fuzz.ratio(texts[k], r)) if texts else -1
            err += min(len(r), Levenshtein.distance(texts[j] if j >= 0 else "", r)); chars += len(r); idx.append(j)
        pairs = [(a, b) for a, b in zip(idx, idx[1:]) if a >= 0 and b >= 0]   # unmatched lines say nothing about order
        order = (100.0 * sum(b >= a for a, b in pairs) / len(pairs)) if pairs else None
        src = {}
        for _, _, s in lines:
            src[s] = src.get(s, 0) + 1
        return {"item": slug, "page": pid, "lines": len(lines), "sources": src, "reference": rkind, "ref_lines": len(ref),
                "ink": round(rb.ink_coverage(slug, pid, [b for b, _, _ in lines]), 1),   # 0 if text was missed
                "text": round(100.0 * (1 - err / chars), 1) if chars else None,
                "order": round(order, 1) if order is not None else None}
    except Exception as e:  # noqa: BLE001  (a missing scan or file: report, do not stop)
        return {"item": slug, "page": pid, "error": f"{type(e).__name__}: {e}"[:200]}


def summary(rows, key):
    groups = {}
    for r in rows:
        groups.setdefault(r[key], []).append(r)
    out = []
    for g, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        rec = {"group": g, "pages": len(rs), "books": len({r["item"] for r in rs})}
        for m in ("ink", "text", "order"):
            v = [r[m] for r in rs if r.get(m) is not None]
            rec[m] = round(statistics.median(v), 1) if v else None
            rec[m + "_95"] = round(100.0 * sum(x >= 95 for x in v) / len(v)) if v else None
        out.append(rec)
    return out


def text_check():
    """The probe's verdicts (data/gpura-text-check.json): how many books were checked and which were replaced."""
    f = REPO / "data" / "gpura-text-check.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    bad = [v for v in d.values() if v.get("verdict") == "unreliable"]
    ms = lambda v: bool(re.search(r"-ms$|manuscript", v["slug"]))     # the rule select_books.py uses
    return {"probed": len(d), "checked": sum(v.get("verdict") in ("reliable", "unreliable") for v in d.values()),
            "reliable": sum(v.get("verdict") == "reliable" for v in d.values()), "unreliable": len(bad),
            "errors": sum(v.get("verdict") == "error" for v in d.values()), "manuscripts": sum(map(ms, bad)),
            "replaced": [{"item": v["slug"], "title": v.get("title"), "year": v.get("year"), "kind": v.get("kind"),
                          "score": v.get("median_score"), "manuscript": ms(v), "note": v.get("note")}
                         for v in sorted(bad, key=lambda v: v["slug"])]}


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # "→" and "—" on a Windows console
    ap = argparse.ArgumentParser()
    ap.add_argument("list", nargs="?", default=str(REPO / "data" / "showcase-books.json"))
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", default=str(REPO / "docs" / "results" / "results.json"))
    a = ap.parse_args()
    books = {b["slug"]: b for b in json.loads(Path(a.list).read_text(encoding="utf-8"))}
    status = json.loads((REPO / "dist" / "batch-status.json").read_text(encoding="utf-8"))
    done = [s for s in books if status.get(s, {}).get("state") == "done"]
    jobs = []
    for s in done:
        for f in sorted((REPO / "items" / s / "ocr").glob("p*.lines.json")):
            jobs.append((s, f.name.split(".")[0]))
    print(f"scoring {len(jobs)} pages of {len(done)} books…", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(a.workers) as ex:
        rows = list(ex.map(score, jobs, chunksize=8))
    errors = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    for r in rows:
        b = books[r["item"]]
        r["type"] = b["page_profile"].get(str(int(r["page"][1:])), "prose")
        r.update({"kind": b["kind"], "period": b["period"], "language": b["language_group"]})
    scored = [r for r in rows if r["text"] is not None]
    res = {"generated": time.strftime("%Y-%m-%d"), "books": len(done), "pages": len(rows),
           "pages_scored": len(scored), "errors": len(errors),
           "overall": summary([{**r, "all": "all"} for r in scored], "all")[0] if scored else {},
           "by_type": summary(scored, "type"), "by_kind": summary(scored, "kind"),
           "by_period": summary(scored, "period"), "by_language": summary(scored, "language"),
           "text_check": text_check(),
           # lowest score first; among equal scores, the pages that lost the most source text
           "weakest": sorted(scored, key=lambda r: (min(x for x in (r["ink"], r["text"], r["order"]) if x is not None),
                                                    -r["ref_lines"]))[:30],
           "rows": [{k: r[k] for k in ("item", "page", "type", "ink", "text", "order", "lines")} for r in rows]}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    o = res["overall"]
    print(f"{len(scored)} pages scored in {round(time.time() - t0)} s; {len(errors)} errors")
    if o:
        print(f"median ink {o['ink']}%, text {o['text']}%, order {o['order']}%; "
              f"pages at 95%+: ink {o['ink_95']}%, text {o['text_95']}%, order {o['order_95']}%")
    for e in errors[:5]:
        print("  error", e)


if __name__ == "__main__":
    main()
