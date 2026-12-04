#!/usr/bin/env python3
"""Align stage: page image + Gpura's existing text -> ocr/<page>.lines.json (automatic, unreviewed).

For each page:
  1. find printed text lines by projection profiles on near-black, low-chroma pixels
     (coloured reader ink - blue/violet ballpoint - is ignored, so underlines do not merge lines);
  2. run Tesseract once on the page (psm 6) and attach its words to the detected lines by box centre;
     the Tesseract text is used only to decide which archive line belongs to which detected line;
  3. align Gpura's own text lines to the detected lines (dynamic programming on fuzzy similarity);
  4. write lines.json in the same contract the reviewed specimen uses.

Lines that match nothing:
  - a detected line with no archive line keeps the Tesseract reading, flagged unclear (cert low), when Surya
    found it, when Tesseract's confidence is at least 0.6, or when the page has no archive text, and the reading
    has at least 2 word characters; otherwise it is dropped (not written to lines.json);
  - an archive line with no detected line goes to "unplaced" (the text may not be on the page).

Second pass (recover_weak): a box the page would drop that looks like print is read again alone at double size;
if that reading matches an unplaced archive line between the matched lines around it, the pair is added
(lines.json "reread" says so).  Lines already placed are never changed, nor are their IDs: a recovered line takes
the ID of the line before it plus a letter (p003_r07_l005a; see insert_recovered in build_page).

    python3 pipeline/align/auto_lines.py [p017 p018 ...]   (GPURA_ITEM_DIR set; run.py does this)
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image
from rapidfuzz import fuzz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import ITEM, REPO, SOURCE_LABEL, canvas_no, item_dir, page_id, page_image, sarvam_text_file, spelling  # noqa: E402

ROOT = item_dir()
_ai = ROOT / "ocr" / "ai_readings.json"          # AI readings for lines Gpura has no text for (pipeline/ai/)
AI_READINGS = json.loads(_ai.read_text(encoding="utf-8")) if _ai.exists() else {}
# the same reading found by its box: a line ID changes when region grouping changes, its box does not
AI_BY_BOX = {(k.split("_")[0], tuple(v["bbox"])): v for k, v in AI_READINGS.items()}
TESSDATA = os.environ.get("GPURA_TESSDATA") or str(REPO / ".cache" / "tessdata")
REREAD_STATS = {}   # page -> (re-reads, lines recovered, Tesseract seconds), for the stage's log
ID_STATS = {}       # page -> (line IDs kept, added, dropped) where earlier line IDs are kept (KEEP_IDS)
EXACT = spelling() == "source"     # the main text is the source's exact string (common.spelling)
# Keep the line IDs of the lines.json on disk where a line's box still matches (item.json "keep_line_ids"):
# line IDs are public addresses (reader links, search, citations)
KEEP_IDS = bool(ITEM.get("keep_line_ids")) or os.environ.get("GPURA_KEEP_IDS") == "1"
NON_TEXT_CONF = 0.45  # a page with no Gpura text and a median Tesseract confidence below this is not text
MIN_SIM = 35          # below this a detected line and an archive line are never paired
END_PUNCT = tuple(".?!:;”’\"')]")
WORD_FINAL = ("്", "ം", "ൻ", "ർ", "ൽ", "ൾ", "ൺ", "ഃ")   # shapes that end Malayalam words


# --------------------------------------------------------------------------- text normalisation
CHILLU_ZWJ = {"ണ്\u200d": "ൺ", "ന്\u200d": "ൻ", "ര്\u200d": "ർ", "ല്\u200d": "ൽ", "ള്\u200d": "ൾ", "ക്\u200d": "ൿ"}


def encode(s):
    """Apply the corpus encoding rules to archive text (see README 'Encoding conventions')."""
    s = unicodedata.normalize("NFC", s)
    for a, b in CHILLU_ZWJ.items():
        s = s.replace(a, b)
    s = s.replace("\u0d4e", "ർ")                       # dot reph -> atomic chillu RR
    s = s.replace("ൻ്റ", "ന്റ").replace("ൻറ", "ന്റ")   # NTA, however the archive spelled it
    s = s.replace("ററ", "റ്റ")                         # TTA in reformed-script print
    return re.sub(r"[ \t]+", " ", s).strip()


def source_text(s):
    """The source's exact string: NFC (no change to Sarvam's or Gpura's text, which are NFC), runs of spaces as one."""
    return re.sub(r"[ 	]+", " ", unicodedata.normalize("NFC", s)).strip()


def source_reading(raw):
    """(main text, fields that go beside it) of a source line, under the item's spelling switch (common.spelling):
    the normalised text with the source's string in text_archive, or the source's string with the normalised text in
    text_normalised.  The fields are left out where they would repeat the main text."""
    raw = raw.strip()
    norm = encode(raw)
    if EXACT:
        main = source_text(raw)
        extra = {"text_normalised": norm} if norm != main else {}
    else:
        main, extra = norm, {}
    if raw != main:
        extra["text_archive"] = raw
    return main, extra


BASE = str.maketrans({"ൻ": "ന", "ർ": "ര", "ൽ": "ല", "ൾ": "ള", "ൺ": "ണ", "ൿ": "ക", "്": None,
                      "\u200c": None, "\u200d": None, "ു": None})


def key(s):
    """Loose form for similarity only: encoding differences and punctuation removed."""
    s = encode(s).translate(BASE)
    return re.sub(r"[^\w]", "", s)


def sim(a, b):
    a, b = key(a), key(b)
    if not a or not b:
        return 0.0
    return fuzz.ratio(a, b)


# --------------------------------------------------------------------------- line detection
def otsu(v):
    hist = np.bincount(v.ravel(), minlength=256).astype(float)
    p = hist / hist.sum()
    w = np.cumsum(p)
    mu = np.cumsum(p * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (mu[-1] * w - mu) ** 2 / (w * (1 - w))
    if np.all(np.isnan(s)):          # a flat page (one grey level): no threshold separates ink from paper
        return int(np.argmax(hist))
    return int(np.nanargmax(s))


def runs(mask):
    """[start, end) runs of True in a 1-D bool array."""
    d = np.diff(np.concatenate([[0], mask.astype(int), [0]]))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def smooth(v, k):
    return np.convolve(v, np.ones(k) / k, mode="same") if k > 1 else v


def dense_page_pitch(med, tall, hs, ink):
    """The line height `med`, corrected where printed lines touch.

    On dense pages (skewed scans, long descenders) many bands hold 2-3 printed lines, so the median of the
    taller bands overestimates the line height and the 1.6 x med split rule leaves those bands whole.  Of the
    taller bands, those under 1.45 x the median band are single lines: their median is used instead, but only
    when the page has enough glyphs to measure the character height (300), the old estimate is above 3 character
    heights (simple pages: 2.1-2.8), and the new one is at least 2 character heights and under 0.9 x the old.
    Without these guards it breaks title and noise pages.
    """
    single = tall[tall < 1.45 * np.percentile(hs, 50)]
    if len(single) < 3:
        return med
    m1 = float(np.median(single))
    if m1 >= 0.9 * med:
        return med                                     # no smaller estimate: skip the labelling below
    from scipy import ndimage
    H, W = ink.shape
    sl = ndimage.find_objects(ndimage.label(ink)[0])
    gh = np.array([s[0].stop - s[0].start for s in sl]); gw = np.array([s[1].stop - s[1].start for s in sl])
    ok = (gh >= 0.004 * H) & (gh < 0.05 * H) & (gw < 0.1 * W)     # glyph-sized components (as page_complexity)
    if ok.sum() < 300:
        return med
    ch = float(np.median(gh[ok]))
    if med > 3.0 * ch and m1 >= 2.0 * ch:
        return m1
    return med


def ink_mask(img):
    """Print ink: dark, low-chroma pixels (coloured reader ink is left out), without scanner borders."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    mx, mn = a.max(axis=2), a.min(axis=2)
    t = otsu(mx.astype(np.uint8))
    ink = (mx < t * 0.85) & ((mx - mn) < 70)          # dark and grey: print, not coloured ballpoint
    # text area: ignore scanner borders / gutter shadow (columns or rows that are mostly ink)
    colfrac = ink.mean(axis=0)
    rowfrac = ink.mean(axis=1)
    ink[:, colfrac > 0.5] = False
    ink[rowfrac > 0.5, :] = False
    return ink


def detect_lines(img):
    ink = ink_mask(img)
    H, W = ink.shape
    cols = smooth(ink.sum(axis=0).astype(float), 25)
    xs = np.where(cols > 0.01 * H)[0]
    if not len(xs):
        return [], ink
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    rows = smooth(ink[:, x0:x1].sum(axis=1).astype(float), 5)
    bands = [(s, e) for s, e in runs(rows > 0.004 * (x1 - x0))]
    if not bands:
        return [], ink
    hs = np.array([e - s for s, e in bands])
    if len(hs) > 3:
        tall = hs[hs > np.percentile(hs, 30)]
        med = float(np.median(tall)) if len(tall) else float(hs.max())   # equal heights: nothing above the 30th pct
        med_raw, med = med, dense_page_pitch(med, tall, hs, ink)
    else:
        med = med_raw = float(hs.max())
    # merge diacritic slivers into the nearest neighbour band
    merged = []
    for s, e in bands:
        if merged and (s - merged[-1][1] < 0.18 * med or (e - s) < 0.35 * med and s - merged[-1][1] < 0.45 * med):
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    out = []
    for s, e in merged:
        h = e - s
        if h < 0.3 * med and rows[s:e].max() < 0.02 * (x1 - x0):
            continue                                   # specks
        k = max(1, int(round(h / (med * 1.15)))) if h > 1.6 * med else 1
        for i in range(k):                             # touching lines: cut at the profile minima
            if k == 1:
                out.append((s, e))
                break
            lo = s + int(h * i / k) if i else s                 # even cuts, refined at the profile minima below
            hi_ = s + int(h * (i + 1) / k) if i < k - 1 else e
            if i:
                w0 = max(s, s + int(h * i / k) - int(med * 0.3))
                w1 = min(e, s + int(h * i / k) + int(med * 0.3))
                if w1 > w0:                            # bands of 1-3 px give an empty window: keep the even cut
                    lo = w0 + int(np.argmin(rows[w0:w1]))
            if i < k - 1:
                w0 = max(s, s + int(h * (i + 1) / k) - int(med * 0.3))
                w1 = min(e, s + int(h * (i + 1) / k) + int(med * 0.3))
                if w1 > w0:
                    hi_ = w0 + int(np.argmin(rows[w0:w1]))
            out.append((lo, hi_))
    # horizontal segments within each band (page number | running head, table cells ...)
    gap = max(int(2.5 * med), int(0.06 * W))          # wider than any word space: page number | running head
    band_segs = []
    for s, e in out:
        c = ink[s:e, x0:x1].sum(axis=0) > 0
        segs = []
        for cs, ce in runs(c):
            if segs and cs - segs[-1][1] < gap:
                segs[-1] = (segs[-1][0], ce)
            else:
                segs.append((cs, ce))
        band_segs.append(segs)
    # table rows (a contents page: title ........ page number): a narrow last segment ending at the
    # right edge of the text, repeated on 3 or more bands with aligned right edges, is a column of the
    # same row, not a separate line.  Keep the row as one line.  Running heads (one band) are unaffected.
    tw = x1 - x0
    rows_ = set()
    tails = [(bi, sg[-1][1]) for bi, sg in enumerate(band_segs)
             if len(sg) > 1 and sg[-1][1] - sg[-1][0] < 0.25 * tw and sg[-1][1] > 0.75 * tw]
    if len(tails) >= 3:
        edge = float(np.median([r for _, r in tails]))
        rows_ = {bi for bi, r in tails if abs(r - edge) < 0.04 * tw}
        if len(rows_) >= 3:
            for bi in rows_:
                band_segs[bi] = [(band_segs[bi][0][0], band_segs[bi][-1][1])]
        else:
            rows_ = set()
    lines = []
    for bi, (s, e) in enumerate(out):
        segs = band_segs[bi]
        for cs, ce in segs:
            sub = ink[s:e, x0 + cs:x0 + ce]
            if sub.sum() < 0.05 * med * med:
                continue                               # stray mark
            r = np.where(sub.sum(axis=1) > 0)[0]
            ys, ye = s + int(r[0]), s + int(r[-1]) + 1
            prof = sub.sum(axis=1)
            base = s + int(np.where(prof > 0.35 * prof.max())[0][-1])
            lines.append({"band": bi, "bbox": [x0 + int(cs), ys, int(ce - cs), ye - ys], "baseline_y": min(max(base, ys), ye),
                          "table_row": bi in rows_})
    for l in lines:
        l["pitch"] = med
        l["pitch_raw"] = med_raw                       # before dense_page_pitch: page_complexity uses it
    return lines, ink


# --------------------------------------------------------------------------- complex pages and Surya
SURYA_VENVS = ("venv-surya-gpu", "venv-surya")       # set up with pipeline/tools/setup_bench.sh


def page_complexity(lines, ink):
    """Reasons our projection-profile detector is likely wrong on this page (empty list: simple page).

    It reads a page as horizontal stripes of ink, so it fails where something stands beside the text:
    a second column, a picture, an advertisement box.  Two symptoms show it: boxes much taller than a
    line (lines glued together by a picture or a neighbouring column), and a vertical gap through the
    text block (columns).  A contents page whose rows were recognised is left to our detector: a
    neural detector cuts its rows into cells.
    """
    if not lines:
        return []
    from scipy import ndimage
    H, W = ink.shape
    # character height from connected components: independent of how well the lines were found
    sl = ndimage.find_objects(ndimage.label(ink)[0])
    hs = np.array([s[0].stop - s[0].start for s in sl]); ws = np.array([s[1].stop - s[1].start for s in sl])
    ok = (hs >= 0.004 * H) & (hs < 0.05 * H) & (ws < 0.1 * W)
    if ok.sum() < 50:
        return []                                      # too little text to judge
    ch = float(np.median(hs[ok]))
    # the line height before dense_page_pitch's correction: the correction was tested only on pages this check
    # leaves to our detector; with the corrected height about 90 pages that now go to Surya would not (untested)
    pitch = lines[0]["pitch_raw"]
    reasons = []
    if pitch > 4 * ch:                                 # simple pages: 2.1-2.8 character heights per line
        reasons.append(f"detected lines are {pitch / ch:.0f} character heights tall (lines glued together "
                       f"by columns, pictures or ornament)")
    xs0 = min(l["bbox"][0] for l in lines); xs1 = max(l["bbox"][0] + l["bbox"][2] for l in lines)
    ys0 = min(l["bbox"][1] for l in lines); ys1 = max(l["bbox"][1] + l["bbox"][3] for l in lines)
    block = ink[ys0:ys1, xs0:xs1]
    if block.size and (xs1 - xs0) > 40 * ch:           # a contents page's page-number column sits at the edge
        prof = smooth(block.sum(axis=0).astype(float), max(3, int(ch)))
        med = np.median(prof)
        for s, e in runs(prof < 0.08 * med):
            left, right = s / len(prof), 1 - e / len(prof)
            if e - s >= 0.4 * ch and left > 0.2 and right > 0.2:     # text on both sides: columns
                reasons.append("a vertical gap runs through the text block (columns)")
                break
    return reasons


def surya_python():
    for v in SURYA_VENVS:
        for sub in ("Scripts/python.exe", "bin/python"):
            f = REPO / ".cache" / v / sub
            if f.exists():
                return f
    return None


SURYA_CHUNK = 32     # pages per Surya call: each call costs ~15 s to start (new process), then ~1.5 s a page;
                     # 32 keeps start-up near a quarter of a full chunk and the GPU lock held about a minute


def write_atomic(path, text):
    """Write to a temporary file and rename: a run stopped mid-write never leaves a truncated file behind."""
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


class gpu_lock:
    """Cross-process lock held by the operating system on .cache/surya-gpu.lock (msvcrt on Windows, flock elsewhere).
    The OS releases it when the holder exits or crashes, so there is no stale-lock recovery that could race."""
    path = REPO / ".cache" / "surya-gpu.lock"

    def __enter__(self):
        import time
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(self.path, "a+b")
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.f.seek(0)
                    msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:          # held by another process
                time.sleep(1)

    def __exit__(self, *exc):
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_UN)
        finally:
            self.f.close()


def surya_boxes(pids):
    """Surya line boxes for these pages, cached per page in ocr/<page>.surya.json."""
    out, todo = {}, []
    for pid in pids:
        c = ROOT / "ocr" / f"{pid}.surya.json"
        if c.exists():
            out[pid] = json.loads(c.read_text(encoding="utf-8"))
        else:
            todo.append(pid)
    if todo:
        py = surya_python()
        if not py:
            return out
        tmp = ROOT / "ocr" / "_surya_batch.json"
        print(f"  surya: detecting lines on {len(todo)} complex page(s), {SURYA_CHUNK} at a time", flush=True)
        # in chunks: the GPU lock is released between chunks, so a long book does not hold up the other workers,
        # and each chunk's results are saved at once, so a stopped run keeps them
        for i in range(0, len(todo), SURYA_CHUNK):
            chunk = todo[i:i + SURYA_CHUNK]
            paths = [str(page_image(p)) for p in chunk]
            with gpu_lock():   # books encoded in parallel share one GPU: one Surya process at a time
                r = subprocess.run([str(py), str(REPO / "pipeline" / "align" / "surya_lines.py"), str(tmp)] + paths,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
                if r.returncode:   # Surya's own messages go to the log, so a failure can be diagnosed
                    print("\n".join(r.stderr.strip().splitlines()[-15:]), file=sys.stderr, flush=True)
                    raise SystemExit(f"surya failed (exit {r.returncode})")
            res = json.loads(tmp.read_text(encoding="utf-8"))
            tmp.unlink()
            for pid, p in zip(chunk, paths):
                rec = {"surya": res["surya"], "boxes": res["pages"][p]}
                write_atomic(ROOT / "ocr" / f"{pid}.surya.json", json.dumps(rec) + "\n")
                out[pid] = rec
    return out


def xycut(boxes):
    """Reading order by recursive XY-cut: split at a full-width horizontal gap (top to bottom) or, failing
    that, a full-height vertical gap (left to right); boxes are [x, y, w, h]."""
    if len(boxes) <= 1:        # also the empty page: nothing to order
        return list(boxes)
    for axis in (1, 0):
        iv = sorted(((b[axis], b[axis] + b[axis + 2]) for b in boxes))
        end, cut = iv[0][1], None
        for s, e in iv[1:]:
            if s > end:
                cut = end
                break
            end = max(end, e)
        if cut is not None:
            a = [b for b in boxes if b[axis] + b[axis + 2] <= cut]
            return xycut(a) + xycut([b for b in boxes if b[axis] + b[axis + 2] > cut])
    # no clean cut (a headline or box crosses the column gaps): columns by left edge, then top to bottom
    span = max(b[0] + b[2] for b in boxes) - min(b[0] for b in boxes)
    xs = sorted(b[0] for b in boxes)
    starts = [xs[0]] + [x for p, x in zip(xs, xs[1:]) if x - p > 0.04 * span]
    col = lambda b: max(i for i, s in enumerate(starts) if s <= b[0])
    return sorted(boxes, key=lambda b: (col(b), b[1], b[0]))


def lines_from_surya(rec, W):
    """Surya boxes -> our line records: drop specks, rejoin contents rows split into cells, order."""
    boxes = [[x1, y1, x2 - x1, y2 - y1] for x1, y1, x2, y2 in rec["boxes"] if x2 > x1 and y2 > y1]
    if not boxes:
        return []
    med = float(np.median([b[3] for b in boxes]))
    boxes = [b for b in boxes if b[3] >= 0.4 * med and b[2] >= 0.6 * med]       # border ornaments, specks
    if not boxes:          # only specks or tall slivers (an ornament, a rotated page): no lines, like a blank page
        return []
    # rows: boxes sharing most of their height
    rows = []
    for b in sorted(boxes, key=lambda b: (b[1] + b[3] / 2, b[0])):
        cy = b[1] + b[3] / 2
        for r in rows:
            if abs(r["cy"] - cy) < 0.5 * med and all(o[0] + o[2] <= b[0] or b[0] + b[2] <= o[0] for o in r["boxes"]):
                r["boxes"].append(b)
                break
        else:
            rows.append({"cy": cy, "boxes": [b]})
    # a contents row cut into cells (number | title | page number): the same rule as detect_lines, a narrow
    # last cell ending on an aligned right edge on 3+ rows.  Rows of a multi-column page are not touched.
    xs0 = min(b[0] for b in boxes); tw = max(b[0] + b[2] for b in boxes) - xs0
    tails = []
    for i, r in enumerate(rows):
        r["boxes"].sort(key=lambda b: b[0])
        last = r["boxes"][-1]
        if len(r["boxes"]) > 1 and last[2] < 0.25 * tw and last[0] + last[2] - xs0 > 0.75 * tw:
            tails.append((i, last[0] + last[2]))
    merged = set()
    if len(tails) >= 3:
        edge = float(np.median([e for _, e in tails]))
        merged = {i for i, e in tails if abs(e - edge) < 0.04 * tw}
        if len(merged) < 3:
            merged = set()
    out = []
    for i, r in enumerate(rows):
        if i in merged:
            bs = r["boxes"]
            x0_ = min(b[0] for b in bs); y0_ = min(b[1] for b in bs)
            out.append([x0_, y0_, max(b[0] + b[2] for b in bs) - x0_, max(b[1] + b[3] for b in bs) - y0_])
        else:
            out.extend(r["boxes"])
    lines = []
    for bi, (x, y, w, h) in enumerate(xycut(out)):
        lines.append({"band": bi, "bbox": [int(x), int(y), int(w), int(h)], "baseline_y": int(y + 0.8 * h),
                      "pitch": med, "table_row": False})
    return lines


# --------------------------------------------------------------------------- tesseract
def tesseract_bin():
    for c in (os.environ.get("GPURA_TESSERACT"), shutil.which("tesseract"),
              r"C:\Program Files\Tesseract-OCR\tesseract.exe", "/usr/bin/tesseract", "/opt/homebrew/bin/tesseract"):
        if c and Path(c).exists():
            return c
    raise SystemExit("Tesseract not found: install it or set GPURA_TESSERACT")


def paper_white(img):
    """Tesseract's input: greyscale, paper -> white (Otsu threshold on the page), print keeps its grey levels."""
    grey = img.convert("L")
    t = otsu(np.asarray(grey))
    return grey.point(lambda v: 255 if v > t else v)


def line_crop(grey, bbox):
    x, y, w, h = bbox
    return grey.crop((x - 8, y - 8, x + w + 8, y + h + 8))


def tesseract_tsv(args):
    """Run Tesseract with TSV output; (header columns, data rows as lists of fields)."""
    r = subprocess.run([tesseract_bin(), *args, "--tessdata-dir", TESSDATA, "-c", "tessedit_create_tsv=1"],
                       capture_output=True, check=True)
    out = r.stdout.decode("utf-8").splitlines()
    if not out:
        return [], []
    cols = out[0].split("\t")
    return cols, [f for f in (row.split("\t") for row in out[1:]) if len(f) == len(cols)]


def ocr_lines(img, lines, pid):
    """One Tesseract call per page on a strip of the detected line crops stacked vertically (psm 6).

    Every detected line gets a reading, which the page-level layout analysis does not guarantee."""
    if not lines:          # nothing detected on the page (blank, or a picture only)
        return
    cache = ROOT / "ocr" / f"{pid}.tess.tsv"
    pad = 30
    grey = paper_white(img)
    crops = [line_crop(grey, l["bbox"]) for l in lines]
    width = max((c.width for c in crops), default=1) + 2 * pad
    offs, y = [], pad
    for c in crops:
        offs.append(y)
        y += c.height + pad
    key_ = json.dumps([l["bbox"] for l in lines], default=int)
    if not cache.exists() or not cache.with_suffix(".key").exists() or cache.with_suffix(".key").read_text() != key_:
        # Tesseract cannot take an image taller than ~32k pixels (a newspaper page has 800+ lines), so the
        # stack is read in chunks of at most 20,000 pixels; word tops are shifted back to strip coordinates
        chunks, start = [], 0
        for k, (c, o) in enumerate(zip(crops, offs)):
            if o + c.height - offs[start] > 20000 and k > start:
                chunks.append((start, k)); start = k
        chunks.append((start, len(crops)))
        header, rows_out = None, []
        tmp = ROOT / "ocr" / f"{pid}.strip.png"
        for a, b in chunks:
            top = offs[a] - pad
            strip = Image.new("L", (width, offs[b - 1] + crops[b - 1].height + pad - top), 255)
            for c, o in zip(crops[a:b], offs[a:b]):
                strip.paste(c, (pad, o - top))
            strip.save(tmp)
            r = subprocess.run([tesseract_bin(), str(tmp), "stdout", "--tessdata-dir", TESSDATA, "-l", "mal+eng",
                                "--psm", "6", "-c", "tessedit_create_tsv=1"], capture_output=True, check=True)
            out = r.stdout.decode("utf-8").splitlines()
            if not out:
                continue
            header = header or out[0]
            cols = out[0].split("\t")
            ti = cols.index("top")
            for row in out[1:]:
                f = row.split("\t")
                if len(f) == len(cols):
                    f[ti] = str(int(f[ti]) + top)
                    rows_out.append("\t".join(f))
        tmp.unlink(missing_ok=True)
        cache.write_text((header or "") + "\n" + "\n".join(rows_out) + "\n", encoding="utf-8", newline="\n")
        cache.with_suffix(".key").write_text(key_)
    rows = csv.DictReader(io.StringIO(cache.read_text(encoding="utf-8")), delimiter="	", quoting=csv.QUOTE_NONE)
    words = [w for w in rows if w["level"] == "5" and w["text"].strip()]
    for l in lines:
        l["words"] = []
    for w in words:
        cy = int(w["top"]) + int(w["height"]) / 2
        for l, o, c in zip(lines, offs, crops):
            if o - pad / 2 <= cy < o + c.height + pad / 2:
                l["words"].append((int(w["left"]), w["text"], float(w["conf"])))
                break
    for l in lines:
        ws = sorted(l["words"])
        l["text_tesseract"] = " ".join(t for _, t, _ in ws)
        cs = [c for _, _, c in ws if c >= 0]
        l["conf"] = round(sum(cs) / len(cs) / 100, 3) if cs else None


# --------------------------------------------------------------------------- archive text
def archive_sources(n):
    """The page's existing texts, each one entry per printed line, in order of preference: Gpura's OCR, then the
    Sarvam Vision reading (the sarvam stage's ocr/sarvam_NNNN.txt, pipeline/fetch/sarvam_text.py, or for an item with
    "sarvam_export" the export's ocr/sarvam_export_NNNN.txt: common.sarvam_text_file); item.json "text_source":
    "sarvam" puts Sarvam's first.  Texts that are missing or empty are left out.  Returns [(source, lines), ...]."""
    order = (("gpura", ROOT / "ocr" / f"gpura_existing_{n:04d}.txt"), ("sarvam", sarvam_text_file(n)))
    if ITEM.get("text_source") == "sarvam":          # e.g. Gpura's text for this book has lost its line breaks
        order = order[::-1]
    out = []
    for src, f in order:
        if not f.exists() or not f.read_text(encoding="utf-8").strip():
            continue
        lines, block = [], 0
        for raw in f.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                block += 1
                continue
            lines.append({"raw": raw.strip(), "text": source_reading(raw)[0], "block": block, "src": src})
        out.append((src, lines))
    return out


def archive_lines(n):
    """The page's main text (the first of archive_sources), or []."""
    srcs = archive_sources(n)
    return srcs[0][1] if srcs else []


def align_second(lines, second, base, surya):
    """Pairs of detected lines with the lines of the page's other text (item.json "readings": "both"), as
    {line index: (index in second, similarity)}.  base: {line index: main text} of the lines that already carry a
    source line; their similarity is the better of that text's and the Tesseract reading's (two machine readings of
    the same print agree far better than either with Tesseract).  Ordered alignment, or on a Surya page best pairs
    first at align_any_order's stricter bar."""
    S = [[max(sim(base[i], g["text"]) if i in base else 0.0, sim(l["text_tesseract"], g["text"])) for g in second]
         for i, l in enumerate(lines)]
    if not surya:
        return align(lines, second, S=S)
    cand = sorted(((S[i][j], i, j) for i in range(len(lines)) for j in range(len(second))), reverse=True)
    pairs, used = {}, set()
    for s_, i, j in cand:
        if s_ < MIN_SIM + 15:
            break
        if i not in pairs and j not in used:
            pairs[i] = (j, s_)
            used.add(j)
    return pairs


def align(lines, arch, min_sim=MIN_SIM, S=None):
    """Monotone alignment of archive lines to detected lines; returns {line index: (archive index, similarity)}.
    Pairs below min_sim are never made.  S: the similarity matrix, if not that of the lines' Tesseract readings."""
    n, m = len(lines), len(arch)
    if S is None:
        S = [[sim(l["text_tesseract"], g["text"]) for g in arch] for l in lines]
    best = np.zeros((n + 1, m + 1))
    move = np.zeros((n + 1, m + 1), dtype=np.int8)
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 and j == 0:
                continue
            c = []
            if i and j and S[i - 1][j - 1] >= min_sim:
                c.append((best[i - 1][j - 1] + S[i - 1][j - 1] - min_sim + 1, 1))
            if i:
                c.append((best[i - 1][j], 2))
            if j:
                c.append((best[i][j - 1], 3))
            best[i][j], move[i][j] = max(c)
    pairs, i, j = {}, n, m
    while i or j:
        mv = move[i][j]
        if mv == 1:
            pairs[i - 1] = (j - 1, S[i - 1][j - 1])
            i, j = i - 1, j - 1
        elif mv == 2:
            i -= 1
        else:
            j -= 1
    return pairs


def fill_gaps(lines, arch, pairs):
    """Between two matched lines (and before the first / after the last), if as many detected lines as
    source lines are left unmatched, pair them in order.  Tesseract reads some lines too badly to match
    (contents rows full of leader dots), but the order and the count still say which is which.  Such
    pairs keep their low similarity, so they are flagged as weak matches."""
    anchors = sorted(pairs.items())
    bounds = [(-1, -1)] + [(i, j) for i, (j, _) in anchors] + [(len(lines), len(arch))]
    filled = dict(pairs)
    for (i0, j0), (i1, j1) in zip(bounds, bounds[1:]):
        di = list(range(i0 + 1, i1)); dj = list(range(j0 + 1, j1))
        if not dj or not (0 <= len(di) - len(dj) <= 2):
            continue
        # every source line in the gap goes to one detected line, in order; up to two detected lines
        # (a column label, a rule) are left out, choosing the placement with the highest total similarity
        S = [[sim(lines[i]["text_tesseract"], arch[j]["text"]) for j in dj] for i in di]
        n, m = len(di), len(dj)
        f = [[-1e9] * (m + 1) for _ in range(n + 1)]
        f[0][0] = 0
        for a in range(1, n + 1):
            for b in range(0, min(a, m) + 1):
                f[a][b] = max(f[a - 1][b], f[a - 1][b - 1] + S[a - 1][b - 1] if b else -1e9)
        a, b = n, m
        while b:
            if f[a][b] == f[a - 1][b - 1] + S[a - 1][b - 1]:
                filled[di[a - 1]] = (dj[b - 1], S[a - 1][b - 1])
                b -= 1
            a -= 1
    return filled


def align_any_order(lines, arch):
    """Best one-to-one matches regardless of order, for pages whose reading order is uncertain
    (multi-column pages detected by Surya): pairs taken greedily, highest similarity first."""
    cand = sorted(((sim(l["text_tesseract"], g["text"]), i, j) for i, l in enumerate(lines) for j, g in enumerate(arch)),
                  reverse=True)
    pairs, used = {}, set()
    for s_, i, j in cand:
        if s_ < MIN_SIM + 15:                              # stricter than the ordered alignment: no order to lean on
            break
        if i not in pairs and j not in used:
            pairs[i] = (j, s_)
            used.add(j)
    return pairs


# --------------------------------------------------------------------------- second pass: weak lines re-read
# Small or faint print often gives an empty or unusable reading in the page strip (psm 6), so the line matches
# nothing and is dropped.  Read alone at double size, many such lines become readable: first as one text line
# (psm 7), then, for boxes that still match nothing, as a block (psm 6), which reads boxes that hold two printed
# lines or a sliver of the neighbouring line.  The pass runs after the page's alignment and never changes a line
# already placed: it only pairs dropped boxes with source lines left unplaced in the same gap.
REREAD_SCALE = 2
REREAD_PSMS = (7, 6)
REREAD_PAD = 30
REREAD_MIN_CHARS = 4       # in the re-read and in the source line: short strings ("ത ക", "13") match by chance
REREAD_SIM = MIN_SIM + 5   # wrong pairs in a 10-book test (psm 7): 11 of 86 at MIN_SIM, 3 of 71 at +5, 1 of 63 at +10
_REREAD_ID = None


def reread_key(psm):
    """Everything a re-read depends on: a change in settings, Tesseract or its models invalidates the cache."""
    global _REREAD_ID
    if _REREAD_ID is None:
        import hashlib
        r = subprocess.run([tesseract_bin(), "--version"], capture_output=True)
        version = (r.stdout or r.stderr).decode("utf-8", "replace").splitlines()[:1]
        models = {m: hashlib.sha1((Path(TESSDATA) / f"{m}.traineddata").read_bytes()).hexdigest()[:16]
                  for m in ("mal", "eng")}
        _REREAD_ID = {"tesseract": version, "models": models}
    return json.dumps({"scale": REREAD_SCALE, "resample": "lanczos", "psm": psm, "lang": "mal+eng", "pad": REREAD_PAD,
                       "prep": "paper-white, margin 8", "words": "tesseract order", **_REREAD_ID}, sort_keys=True)


def reread(img, boxes, pid, psm):
    """Read each box alone, scaled REREAD_SCALE x (Lanczos), mal+eng, with the strip's preprocessing.
    Returns ({box tuple: (text, conf)}, seconds spent in Tesseract).  One Tesseract call reads all of a page's
    boxes (a list of images).  Cached per page in ocr/<page>.reread.json, keyed by reread_key(psm) and the box."""
    import time
    cache = ROOT / "ocr" / f"{pid}.reread.json"
    k = reread_key(psm)
    rec = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    rec = {kk: v for kk, v in rec.items() if kk in {reread_key(p) for p in REREAD_PSMS}}   # drop stale settings
    have = rec.setdefault(k, {})
    bk = lambda b: ",".join(str(int(v)) for v in b)
    todo = [b for b in dict.fromkeys(tuple(int(v) for v in b) for b in boxes) if bk(b) not in have]
    secs = 0.0
    if todo:
        grey = paper_white(img)
        tmp = ROOT / "ocr" / f"_reread_{pid}"
        tmp.mkdir(exist_ok=True)
        try:
            paths = []
            for n, b in enumerate(todo):
                c = line_crop(grey, b)
                c = c.resize((c.width * REREAD_SCALE, c.height * REREAD_SCALE), Image.LANCZOS)
                im = Image.new("L", (c.width + 2 * REREAD_PAD, c.height + 2 * REREAD_PAD), 255)
                im.paste(c, (REREAD_PAD, REREAD_PAD))
                paths.append(tmp / f"{n:04d}.png")
                im.save(paths[-1])
            (tmp / "list.txt").write_text("\n".join(str(p) for p in paths) + "\n", encoding="utf-8")
            t0 = time.perf_counter()
            cols, rows = tesseract_tsv([str(tmp / "list.txt"), "stdout", "-l", "mal+eng", "--psm", str(psm)])
            secs = time.perf_counter() - t0
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        words = {}
        if cols:
            ci = {c: n for n, c in enumerate(cols)}
            for f in rows:
                if f[ci["level"]] == "5" and f[ci["text"]].strip():
                    words.setdefault(int(f[ci["page_num"]]) - 1, []).append((f[ci["text"]], float(f[ci["conf"]])))
        for n, b in enumerate(todo):
            ws = words.get(n, [])                     # Tesseract's reading order (psm 6 may find two lines)
            cs = [c for _, c in ws if c >= 0]
            have[bk(b)] = {"text": " ".join(t for t, _ in ws), "conf": round(sum(cs) / len(cs) / 100, 3) if cs else None}
        write_atomic(cache, json.dumps(rec, ensure_ascii=False, indent=0) + "\n")
    return {tuple(int(v) for v in b): (have[bk(b)]["text"], have[bk(b)]["conf"]) for b in boxes}, secs


def looks_like_text(ink, bbox):
    """Enough character-sized ink components in the box: not a rule, specks, a picture or an empty box."""
    from scipy import ndimage
    x, y, w, h = (int(v) for v in bbox)
    sub = ink[max(y, 0):y + h, max(x, 0):x + w]
    if not sub.any():
        return False
    sl = ndimage.find_objects(ndimage.label(sub)[0])
    gh = np.array([s[0].stop - s[0].start for s in sl]); gw = np.array([s[1].stop - s[1].start for s in sl])
    size = np.array([(s[0].stop - s[0].start) * (s[1].stop - s[1].start) for s in sl])
    glyph = (gh >= max(3, 0.2 * h)) & (gw <= 2.5 * h) & (gw >= 2)
    return glyph.sum() >= 4 and size[glyph].sum() >= 0.5 * size.sum()


def box_polygon(b):
    return [[b[0], b[1]], [b[0] + b[2], b[1]], [b[0] + b[2], b[1] + b[3]], [b[0], b[1] + b[3]]]


def suffix(k):
    """a, b, ... z, za, zb, ...: the k-th recovered line after one line (in reading and in sort order)."""
    return "z" * (k // 26) + "abcdefghijklmnopqrstuvwxyz"[k % 26]


def kept_unmatched(l, arch, surya):
    """The keep rule for a detected line that matches no source line (see the module docstring)."""
    return (surya or (l["conf"] and (l["conf"] >= 0.6 or not arch))) and len(key(l["text_tesseract"])) >= 2


def recover_weak(img, lines, arch, pairs, pid, surya):
    """Second pass: pair boxes the page would drop with source lines left unplaced in the same gap, through
    re-reads at double size.  The gap of a box: the source lines between those matched to the nearest matched
    lines above and below it (reading order).  A pairing needs REREAD_MIN_CHARS word characters in both the
    re-read and the source line, and similarity >= REREAD_SIM; one source line per box, in order within the gap.
    On a Surya page whose matched neighbours are out of order (columns), the box may pair with any unplaced line,
    at align_any_order's stricter bar.  Each box is read with REREAD_PSMS[0]; boxes left unpaired are read again
    with the next setting and the gaps are paired again, each box with its best reading.  Lines already placed
    are never changed.
    Returns ({line index: (archive index, similarity, reading, conf, psm)}, boxes read, Tesseract seconds)."""
    long_enough = lambda t: len(key(t)) >= REREAD_MIN_CHARS
    used = {j for j, _ in pairs.values()}
    free = [j for j in range(len(arch)) if j not in used and long_enough(arch[j]["text"])]
    drop = [i for i, l in enumerate(lines) if i not in pairs and not kept_unmatched(l, arch, surya)]
    if not drop or not free:
        return {}, 0, 0.0
    anchors = sorted(pairs)
    groups = {}                 # (j0, j1): dropped boxes whose gap is source lines j0 < j < j1; None: any line
    for i in drop:
        i0 = max((a for a in anchors if a < i), default=None)
        i1 = min((a for a in anchors if a > i), default=None)
        j0 = pairs[i0][0] if i0 is not None else -1
        j1 = pairs[i1][0] if i1 is not None else len(arch)
        g = (j0, j1) if j0 < j1 else None
        if g is None and not surya:
            continue             # the ordered alignment never crosses: cannot happen
        if g is None or any(j0 < j < j1 for j in free):
            groups.setdefault(g, []).append(i)
    if not groups:
        return {}, 0, 0.0
    ink = ink_mask(img)
    groups = {g: [i for i in ii if looks_like_text(ink, lines[i]["bbox"])] for g, ii in groups.items()}
    cands = [i for ii in groups.values() for i in ii]
    readings = {i: [] for i in cands}      # box -> [(text, conf, psm)], in REREAD_PSMS order

    def best(i, j):                        # (similarity, (text, conf, psm)) of box i's best reading for source line j
        return max(((sim(t, arch[j]["text"]), (t, c, p)) for t, c, p in readings[i] if long_enough(t)),
                   default=(0.0, None), key=lambda x: x[0])

    def pair():
        out, taken = {}, set()
        for g in sorted(g for g in groups if g is not None):
            ii = [i for i in groups[g] if any(long_enough(t) for t, _, _ in readings[i])]
            jj = [j for j in free if g[0] < j < g[1] and j not in taken]   # Surya gaps can overlap
            if not ii or not jj:
                continue
            S = [[best(i, j)[0] for j in jj] for i in ii]
            for a, (b, s_) in align(ii, jj, REREAD_SIM, S).items():
                out[ii[a]] = (jj[b], s_, *best(ii[a], jj[b])[1])
                taken.add(jj[b])
        if None in groups:      # Surya page, neighbours out of order: best pairs first, as align_any_order
            cand = sorted(((best(i, j)[0], i, j) for i in groups[None] for j in free if j not in taken), reverse=True)
            for s_, i, j in cand:
                if s_ < MIN_SIM + 15:
                    break
                if i not in out and j not in taken:
                    out[i] = (j, s_, *best(i, j)[1])
                    taken.add(j)
        return out

    out, n_read, secs, todo = {}, 0, 0.0, cands
    for psm in REREAD_PSMS:
        if not todo:
            break
        got, t = reread(img, [lines[i]["bbox"] for i in todo], pid, psm)
        n_read += len(todo); secs += t
        for i in todo:
            readings[i].append((*got[tuple(int(v) for v in lines[i]["bbox"])], psm))
        out = pair()
        todo = [i for i in cands if i not in out]
    return out, n_read, secs


# --------------------------------------------------------------------------- hyphenation estimate
TOKEN = re.compile(r"[\u0d00-\u0d7f\u200c\u200d]+")
_LEX = None


def lexicon():
    """Word counts from the whole book's archive text, excluding line-initial/final tokens (often fragments)."""
    global _LEX
    if _LEX is None:
        _LEX = Counter()
        f = ROOT / "ocr" / "gpura_full.txt"
        src = f.read_text(encoding="utf-8") if f.exists() else "\n".join(
            p.read_text(encoding="utf-8") for p in (ROOT / "ocr").glob("gpura_existing_*.txt"))
        for line in src.splitlines():
            toks = TOKEN.findall(encode(line))
            _LEX.update(toks[1:-1])
    return _LEX


def word_split(a_line, b_line):
    """True if a_line's last word continues on b_line (the print uses no hyphen)."""
    if not a_line or not b_line or a_line.rstrip().endswith(END_PUNCT):
        return False
    ta, tb = TOKEN.findall(a_line), TOKEN.findall(b_line)
    if not ta or not tb or not a_line.rstrip()[-1:].strip() or not TOKEN.fullmatch(a_line.split()[-1]) or \
            not TOKEN.match(b_line.split()[0]):
        return False
    a, b = ta[-1], tb[0]
    if unicodedata.category(b[0]) in ("Mn", "Mc"):
        return True                                    # next line starts with a vowel sign: cannot start a word
    if len(b) > 2 and b[1] == "്" and b[0] == b[2]:
        return True                                    # starts with a doubled consonant (ന്ന, ട്ട ...)
    lex = lexicon()
    ca, cb, cj = lex[a], lex[b], lex[a + b]
    if cj and cj >= min(ca, cb):
        return True                                    # the joined word is at least as common as a half
    if ca or a.endswith(WORD_FINAL):
        return False                                   # the line ends on a known word or a word-final shape
    return len(a) <= 6                                 # a short piece that never occurs as a word: a fragment


# --------------------------------------------------------------------------- page -> lines.json
def insert_recovered(out_regions, extra, order, line_record, pid, W, reserved=frozenset()):
    """Add the lines paired by recover_weak without changing any other line or its ID (IDs are public
    addresses: reader links, search, citations).  A recovered line joins the text region (paragraph or
    heading) of the line placed before it in reading order, right after that line, as <that line's id>a, b, ...
    If that line is running matter (page number, running head) or there is none, the line opens the text region
    of the next placed line, as <that region's id>_l000a, b, ...  If neither is a text region, the line goes into
    a new region after the region before it, <that region's id>a (<page>_r00a before the first region), whose
    lines are numbered _l001, _l002 ...  Existing region types are kept; a region's box grows to hold its new
    lines; reading_order is renumbered in document order.
    extra: the recovered lines (detection index in "index"); order: line id -> detection index of each placed line;
    line_record(line, id): its lines.json record; W: the page width (for the heading rule); reserved: line IDs that
    must not be given out (earlier addresses of lines no longer on the page)."""
    placed =[(order[l["id"]], r, l) for r in out_regions for l in r["lines"]]     # lines placed before
    text_region = lambda r: r["type"] in ("paragraph", "heading")
    body_w = max((l["bbox"][2] for r in out_regions for l in r["lines"]), default=W)
    added = {}                                     # id of the region before -> the new region after it
    for l in sorted(extra, key=lambda l: l["index"]):
        if line_record(l, "") is None:         # an AI reading says the box holds no text: not a line
            continue
        prev = next(((r, o) for i, r, o in reversed(placed) if i < l["index"]), None)
        nxt = next(((r, o) for i, r, o in placed if i > l["index"]), None)
        if (prev and text_region(prev[0])) or (nxt and text_region(nxt[0])):
            r, o, base = prev + (prev[1]["id"],) if prev and text_region(prev[0]) else \
                (nxt[0], None, f"{nxt[0]['id']}_l000")
            ids = {m["id"] for m in r["lines"]}
            k = 0
            while base + suffix(k) in ids or base + suffix(k) in reserved:   # after the same line, in reading order
                k += 1
            line = line_record(l, base + suffix(k))
            r["lines"].insert((r["lines"].index(o) + 1 if o else 0) + k, line)
        else:                                  # only running matter around: a region of its own
            after = prev[0]["id"] if prev else f"{pid}_r00"
            if after not in added:
                added[after] = {"id": after + "a", "type": None, "production": "printed", "orientation": 0,
                                "bbox": list(l["bbox"]), "polygon": None, "reading_order": None, "lines": []}
                out_regions.insert(out_regions.index(prev[0]) + 1 if prev else 0, added[after])
            r = added[after]
            line = line_record(l, f"{r['id']}_l{len(r['lines']) + 1:03d}")
            r["lines"].append(line)
            txt = " ".join(m["text"] for m in r["lines"])
            r["type"] = "heading" if len(r["lines"]) == 1 and line["bbox"][2] < 0.7 * body_w and \
                not txt.rstrip().endswith((".", ",")) else "paragraph"       # make_regions' rule
        x0, y0 = min(r["bbox"][0], line["bbox"][0]), min(r["bbox"][1], line["bbox"][1])
        x1 = max(r["bbox"][0] + r["bbox"][2], line["bbox"][0] + line["bbox"][2])
        y1 = max(r["bbox"][1] + r["bbox"][3], line["bbox"][1] + line["bbox"][3])
        r["bbox"] = [x0, y0, x1 - x0, y1 - y0]
        r["polygon"] = box_polygon(r["bbox"])
    for ri, r in enumerate(out_regions, 1):
        r["reading_order"] = ri


def iou(a, b):
    """Intersection over union of two [x, y, w, h] boxes."""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


KEEP_IOU = 0.8     # a box that moved this little is still the same line


def earlier_skeleton(pid, fresh, line_record, order):
    """KEEP_IDS: the page's regions and line IDs from its lines.json on disk, filled with this run's lines.

    Each earlier line is matched one to one with a line of this run (`fresh`, the detected lines kept, each with its
    detection "index") by its box: identical boxes first, then the largest overlap of at least KEEP_IOU.  A matched
    line keeps its earlier ID, region and place; its record (text, source, flags) is this run's.  Earlier regions keep
    their IDs and types (their boxes fit the lines kept); regions left with no line are dropped.
    Returns (regions, lines of this run with no earlier line, earlier line IDs, (kept, dropped)), or None when there is
    no automatic lines.json to keep."""
    f = ROOT / "ocr" / f"{pid}.lines.json"
    if not f.exists():
        return None
    old = json.loads(f.read_text(encoding="utf-8"))
    if not old.get("automatic"):
        return None
    olds = [l for r in old["regions"] for l in r.get("lines", [])]
    used, match, by_box = set(), {}, {}
    for l in fresh:
        by_box.setdefault(tuple(int(v) for v in l["bbox"]), []).append(l)
    for ol in olds:
        c = [l for l in by_box.get(tuple(int(v) for v in ol["bbox"]), []) if id(l) not in used]
        if c:
            match[ol["id"]] = c[0]
            used.add(id(c[0]))
    cand = sorted(((iou(ol["bbox"], l["bbox"]), k, ol["id"], l["index"], l) for k, ol in enumerate(olds)
                   if ol["id"] not in match for l in fresh if id(l) not in used), key=lambda x: (-x[0], x[1], x[3]))
    for v, _, oid, _, l in cand:
        if v < KEEP_IOU:
            break
        if oid not in match and id(l) not in used:
            match[oid] = l
            used.add(id(l))
    regions = []
    for r in old["regions"]:
        rec = {k: v for k, v in r.items() if k not in ("lines", "continues")}
        rec["lines"] = []
        for ol in r.get("lines", []):
            l = match.get(ol["id"])
            line = line_record(l, ol["id"]) if l is not None else None
            if line is not None:
                order[line["id"]] = l["index"]
                rec["lines"].append(line)
        if rec["lines"]:
            bs = [l["bbox"] for l in rec["lines"]]
            x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
            rec["bbox"] = [x0, y0, max(b[0] + b[2] for b in bs) - x0, max(b[1] + b[3] for b in bs) - y0]
            rec["polygon"] = box_polygon(rec["bbox"])
            regions.append(rec)
    for ri, r in enumerate(regions, 1):
        r["reading_order"] = ri
    kept = sum(len(r["lines"]) for r in regions)
    return regions, [l for l in fresh if id(l) not in used], {l["id"] for l in olds}, (kept, len(olds) - kept)


def build_page(pid, prev_tail, det):
    n = canvas_no(pid)
    img = Image.open(page_image(pid))
    W, H = img.size
    lines = det["lines"]
    ocr_lines(img, lines, pid)
    srcs = archive_sources(n)
    arch = srcs[0][1] if srcs else []
    # the page's other text, aligned to the same lines as a second reading (item.json "readings": "both")
    second = srcs[1][1] if len(srcs) > 1 and ITEM.get("readings") == "both" else []
    surya = det["info"]["name"] == "surya"
    pairs = align_any_order(lines, arch) if surya else fill_gaps(lines, arch, align(lines, arch))
    weak, n_read, secs = recover_weak(img, lines, arch, pairs, pid, surya) if arch else ({}, 0, 0.0)
    REREAD_STATS[pid] = (n_read, len(weak), secs)

    kept, extra = [], []                               # extra: lines recovered by the second pass
    for i, l in enumerate(lines):
        l["index"] = i
        if i in pairs:
            j, s = pairs[i]
            l.update(text=arch[j]["text"], raw=arch[j]["raw"], block=arch[j]["block"], score=round(s, 1), arch=j,
                     src=arch[j]["src"])
            kept.append(l)
        elif i in weak:
            j, s, reading, conf, psm = weak[i]
            first = l["text_tesseract"].strip()
            l.update(text=arch[j]["text"], raw=arch[j]["raw"], block=arch[j]["block"], score=round(s, 1), arch=j,
                     src=arch[j]["src"], text_tesseract=reading, conf=conf,
                     reread=(f"Paired with {'Sarvam' if arch[j]['src'] == 'sarvam' else 'Gpura'}'s line by a second "
                             f"Tesseract reading of this line alone at {REREAD_SCALE}x size (psm {psm}): the "
                             f"page reading " + (f"«{first}» matched no line" if first else "was empty") +
                             "; the Tesseract reading kept with this line is the second one."))
            extra.append(l)
        elif kept_unmatched(l, arch, surya):
            l.update(text=encode(l["text_tesseract"]), raw=None, block=None, score=None, arch=None)
            kept.append(l)                             # printed line Gpura's text lacks
    used2 = set()                                      # lines of the second text placed
    if second:
        base = {l["index"]: l["text"] for l in kept + extra if l.get("raw") is not None}
        placed = {l["index"] for l in kept + extra}
        for i, (j, s) in sorted(align_second(lines, second, base, surya).items()):
            l, g = lines[i], second[j]
            if i in base:
                l["alt"] = (j, s)
                used2.add(j)
            elif i in placed or (s >= REREAD_SIM and len(key(g["text"])) >= REREAD_MIN_CHARS
                                 and len(key(l["text_tesseract"])) >= REREAD_MIN_CHARS):
                # the main text has no line here, the other text has: its line is this line's only reading
                l.update(text=g["text"], raw=g["raw"], block=g["block"], score=round(s, 1), arch=j, src=g["src"])
                if l in kept:
                    kept.remove(l)
                extra.append(l)
                used2.add(j)
        extra.sort(key=lambda l: l["index"])
    confs = sorted(l["conf"] or 0 for l in kept)      # the same lines the AI export measures
    non_text = None
    surya_text = det["info"]["name"] == "surya" and len(kept) >= 15   # Surya finds text, not texture
    if not arch and confs and confs[len(confs) // 2] < NON_TEXT_CONF and not surya_text:
        non_text = round(confs[len(confs) // 2], 2)   # cover, endpaper or plate: Tesseract reads only noise
        kept = []
    used = {pairs[i][0] for i in pairs} | {weak[i][0] for i in weak}
    unplaced = [{"text": g["text"], "archive_line": j + 1, "source": g["src"]} for j, g in enumerate(arch) if j not in used]
    unplaced += [{"text": g["text"], "archive_line": j + 1, "source": g["src"]} for j, g in enumerate(second) if j not in used2]

    def line_record(l, lid):
        """The lines.json record of a kept line; None: an AI reading says the box holds no text."""
        x, y, w, h = l["bbox"]
        flags, ai = [], AI_READINGS.get(lid)
        if not ai or list(ai["bbox"]) != [int(x), int(y), int(w), int(h)]:
            ai = AI_BY_BOX.get((pid, (int(x), int(y), int(w), int(h))))
        if l["raw"] is None and ai and list(ai["bbox"]) == [int(x), int(y), int(w), int(h)]:
            if not ai["text"].strip():
                return None                       # the model saw no text: a rule, border or speck, not a line
            l["text"] = encode(ai["text"])        # the box is unchanged, so the reading belongs to this line
            flags.append({"type": "unclear", "start": 0, "end": len(l["text"]), "cert": "medium",
                          "source": "ai", "note": ("Gpura has no text for this page; " if not arch else
                                   "No line in Sarvam's text for this page matches this printed line; " if arch[0]["src"] == "sarvam" else
                                                   "No line in Gpura's text matches this printed line; ") +
                          f"the reading was made by an AI model ({ai['model']}) from the line image. Not reviewed."})
        elif l["raw"] is None:
            flags.append({"type": "unclear", "start": 0, "end": len(l["text"]), "cert": "low",
                          "note": ("Gpura has no text for this page; " if not arch else
                                   "No line in Sarvam's text for this page matches this printed line; " if arch[0]["src"] == "sarvam" else
                                   "No line in Gpura's text matches this printed line; ") +
                                  "the reading is raw Tesseract output."})
        elif l["score"] < 60:
            who = "Sarvam's" if l.get("src") == "sarvam" else "Gpura's"
            flags.append({"type": "unclear", "start": 0, "end": len(l["text"]), "cert": "medium",
                          "note": f"Weak match between {who} line and the Tesseract reading of this line (similarity {l['score']})."})
        line = {"id": lid, "bbox": [x, y, w, h], "baseline": [[x, l["baseline_y"]], [x + w, l["baseline_y"]]],
                "text_tesseract": l["text_tesseract"], "conf": l["conf"], "text": l["text"], "hyphen_end": False,
                "flags": flags}
        if l.get("src") == "sarvam":
            line["source"] = "sarvam"                  # Sarvam Vision's reading (Gpura has none, or text_source)
        if l["raw"]:
            line.update(source_reading(l["raw"])[1])          # the source's string or the normalised text, beside the main
            if ITEM.get("text_source") == "sarvam":    # which line of the page's source text (as "unplaced")
                line["archive_line"] = l["arch"] + 1
        if l.get("alt") is not None:                   # the page's other text for this line (a second reading)
            j, s = l["alt"]
            main, beside = source_reading(second[j]["raw"])
            line["alt"] = {"source": second[j]["src"], "text": main, **beside, "match": round(s, 1), "archive_line": j + 1}
        if l["score"] is not None:
            line["match"] = l["score"]
        if l.get("reread"):
            line["reread"] = l["reread"]
        if flags and flags[0].get("source") == "ai":
            line["source"], line["ai_model"] = "ai", ai["model"]
        return line

    def make_regions(kept):
        """regions: consecutive lines of one archive block, same column, no large vertical gap"""
        pitch = lines[0]["pitch"] if lines else 80
        body_w = max((l["bbox"][2] for l in kept), default=W)
        regions, cur = [], None
        for l in kept:
            x, y, w, h = l["bbox"]
            alone = sum(1 for o in kept if o["band"] == l["band"]) > 1
            prev = cur["lines"][-1]["bbox"] if cur else None
            new_column = det["info"]["name"] == "surya" and prev is not None and \
                (y < prev[1] or min(x + w, prev[0] + prev[2]) - max(x, prev[0]) < 0.5 * min(w, prev[2]))
            if cur is None or alone or cur["alone"] or new_column or l["block"] != cur["block"] or \
                    y - (prev[1] + prev[3]) > 0.9 * pitch:
                cur = {"lines": [], "block": l["block"], "alone": alone}
                regions.append(cur)
            cur["lines"].append(l)

        out_regions = []
        for ri, r in enumerate(regions, 1):
            ls = r["lines"]
            xs = [l["bbox"][0] for l in ls]; ys = [l["bbox"][1] for l in ls]
            xe = [l["bbox"][0] + l["bbox"][2] for l in ls]; ye = [l["bbox"][1] + l["bbox"][3] for l in ls]
            bbox = [min(xs), min(ys), max(xe) - min(xs), max(ye) - min(ys)]
            txt = " ".join(l["text"] for l in ls)
            top, bottom = bbox[1] < 0.12 * H, bbox[1] > 0.88 * H
            if len(ls) == 1 and re.fullmatch(r"[\d൦-൯]{1,4}", key(txt) or "x") and (top or bottom):
                typ = "page-number"
            elif len(ls) == 1 and top and ri <= 2 and (r["alone"] or bbox[1] < 0.07 * H):
                typ = "header"
            elif len(ls) == 1 and bbox[2] < 0.7 * body_w and not txt.rstrip().endswith((".", ",")):
                typ = "heading"
            else:
                typ = "paragraph"
            rid = f"{pid}_r{ri:02d}"
            rec = {"id": rid, "type": typ, "production": "printed", "orientation": 0, "bbox": bbox,
                   "polygon": box_polygon(bbox), "reading_order": ri, "lines": []}
            for li, l in enumerate(ls, 1):
                line = line_record(l, f"{rid}_l{li:03d}")
                if line is not None:
                    order[line["id"]] = l["index"]
                    rec["lines"].append(line)
            if rec["lines"]:
                out_regions.append(rec)
        return out_regions

    order = {}                                         # line id -> index of its detected line
    skel = earlier_skeleton(pid, sorted(kept + extra, key=lambda l: l["index"]), line_record, order) if KEEP_IDS else None
    if skel:                                           # earlier regions and line IDs kept; new lines added after them
        out_regions, new, reserved, (n_kept, n_dropped) = skel
        if new and out_regions:
            insert_recovered(out_regions, new, order, line_record, pid, W, reserved)
        elif new:                                      # no earlier line left: numbered as usual
            out_regions = make_regions(new)
        n_now = sum(len(r["lines"]) for r in out_regions)
        ID_STATS[pid] = (n_kept, n_now - n_kept, n_dropped)
    else:
        out_regions = make_regions(kept)
        if extra and any(r["lines"] for r in out_regions):
            insert_recovered(out_regions, extra, order, line_record, pid, W)
        elif extra:                                    # nothing placed before: no ID to keep, number them as usual
            out_regions = make_regions(sorted(kept + extra, key=lambda l: l["index"]))

    # hyphenation: within the running text flow (paragraph lines, in order)
    flow = [l for r in out_regions if r["type"] in ("paragraph", "heading") for l in r["lines"]]
    for a_, b_ in zip(flow, flow[1:]):
        a_["hyphen_end"] = word_split(a_["text"], b_["text"])
    paras = [r for r in out_regions if r["type"] == "paragraph"]
    if prev_tail:
        join(prev_tail, paras)
    tail = page_tail(out_regions)

    data = {"page": pid, "canvas": n, "printed_page": next((r["lines"][0]["text"] for r in out_regions
                                                             if r["type"] == "page-number"), None),
            "width": W, "height": H, "automatic": True, "detector": det["info"],
            "regions": out_regions, "unplaced": unplaced,
            **({"non_text": f"No lines encoded: Gpura has no text for this page and Tesseract's median confidence "
                            f"is {non_text} (below {NON_TEXT_CONF}), so it is treated as a cover, endpaper or plate."}
               if non_text is not None else {}),
            "notes": [
                "AUTOMATIC, NOT REVIEWED. Coordinates are pixels in the full-resolution scan, origin top-left; bbox = [x, y, w, h].",
                ("Line boxes: Surya text-line detector (complex page: " + "; ".join(det["info"]["reasons"]) + "); "
                 "reading order by XY-cut. Baselines are estimated." if det["info"]["name"] == "surya" else
                 "Line boxes: projection profiles on dark, low-chroma pixels (coloured reader ink ignored). Baselines are estimated."),
            ] + text_notes(srcs, bool(second)) + [
                "hyphen_end is ESTIMATED from the book's own vocabulary (Gpura's full text) and Malayalam script rules; the print uses no hyphen.",
                "unplaced = source text lines (Gpura's, or Sarvam's: source) that matched no detected printed line: they may be mis-OCR, reader handwriting, or text that is not on the page."
                if ITEM.get("text_source") == "sarvam" else
                "unplaced = Gpura text lines that matched no detected printed line: they may be mis-OCR, reader handwriting, or text that is not on the page.",
            ] + (["reread = the line was paired through a second Tesseract reading of the line alone at double size, "
                  "because the page reading of it was empty or matched nothing; match is the similarity of that reading."]
                 if weak else [])}
    return data, tail


def text_notes(srcs, both):
    """The lines.json notes on where `text` comes from and how it is spelled."""
    if ITEM.get("text_source") != "sarvam" and not EXACT and not both:      # the wording of the corpus so far
        return ["text = Gpura's existing OCR line (or, where Gpura has none, Sarvam Vision's reading: source = sarvam), aligned to the detected line by fuzzy match against Tesseract (mal+eng, psm 6); "
                "text_archive keeps Gpura's original where the corpus encoding rules changed it; match = similarity 0-100.",
                "Encoding rules applied to Gpura's text: NFC; chillu+ZWJ and dot reph -> atomic chillus; NTA (ൻറ, ൻ്റ) -> ന്റ; TTA (ററ) -> റ്റ."]
    names = " or ".join(SOURCE_LABEL[s] for s, _ in srcs) or "none"
    out = [f"text = a line of this page's source text ({names}; source = sarvam for Sarvam's, absent for Gpura's), "
           "aligned to the detected line by fuzzy match against Tesseract (mal+eng, psm 6); match = similarity 0-100; "
           "archive_line = its line number in that text (ocr/sarvam_export_NNNN.txt or sarvam_NNNN.txt, or gpura_existing_NNNN.txt; blank lines "
           "not counted)."]
    if both:
        out.append("alt = the same line in the page's other source text (source, text, match): a second reading of "
                   "the line, aligned to it as well.")
    if EXACT:
        out.append("Spelling: text is the source's exact string (NFC). text_normalised = the same line with the corpus "
                   "encoding rules applied (chillu+ZWJ and dot reph -> atomic chillus; NTA (ൻറ, ൻ്റ) -> ന്റ; TTA (ററ) -> റ്റ), "
                   "where that differs.")
    else:
        out.append("Encoding rules applied to the source text: NFC; chillu+ZWJ and dot reph -> atomic chillus; NTA (ൻറ, ൻ്റ) -> ന്റ; "
                   "TTA (ററ) -> റ്റ. text_archive keeps the source's original where they changed it.")
    if KEEP_IDS:
        out.append("Line IDs: a line whose box matches a line of the earlier lines.json keeps that line's ID and region; "
                   "other lines are added after the line before them (ID + a, b, ...).")
    return out


def page_tail(regions):
    """(last paragraph, its last line, whether that line ends the page's running text) or None. Only a line that
    ends the running text can carry a hyphen_end set by the next page; otherwise its hyphen_end belongs to the
    heading that follows it on its own page."""
    paras = [r for r in regions if r["type"] == "paragraph"]
    if not paras:
        return None
    flow = [l for r in regions if r["type"] in ("paragraph", "heading") for l in r["lines"]]
    last = paras[-1]["lines"][-1]
    return paras[-1], last, bool(flow) and flow[-1] is last


def join(prev_tail, paras):
    """Join a page's first paragraph to the previous page's last one (a paragraph or a word running on), or clear
    a join recorded earlier that no longer holds. Changes both pages' records in place."""
    pr, pl, ends_flow = prev_tail
    if paras and not pl["text"].rstrip().endswith(END_PUNCT):
        paras[0]["continues"] = pr["id"]
        if ends_flow:
            pl["hyphen_end"] = word_split(pl["text"], paras[0]["lines"][0]["text"])
    else:
        if paras:
            paras[0].pop("continues", None)
        if ends_flow:
            pl["hyphen_end"] = False


def disk_page(n, disk):
    """(path, data) of canvas n's automatic lines.json, read once per run (cached in `disk`), or None: no such
    page, a reviewed page (never changed by align), or a page not in item.json's canvases_encoded (a stale file)."""
    if n in disk:
        return disk[n]
    f = ROOT / "ocr" / f"{page_id(n)}.lines.json" if n >= 1 else None
    enc = ITEM.get("canvases_encoded")
    rec = None
    if f is not None and f.exists() and (enc is None or n in enc):
        data = json.loads(f.read_text(encoding="utf-8"))
        if data.get("automatic"):
            rec = (f, data)
    disk[n] = rec
    return rec


def tail_on_disk(n, disk):
    """The tail (see page_tail) of canvas n's lines.json on disk, with (path, data) for rewriting it."""
    rec = disk_page(n, disk)
    tail = page_tail(rec[1].get("regions", [])) if rec else None
    return (tail, rec) if tail else (None, None)


def main():
    # in page order, whatever order they were given in: joins run from each page to the next
    pages = sorted(set(sys.argv[1:] or [page_id(n) for n in ITEM.get("canvases_encoded", [])]), key=canvas_no)
    # detector: "auto" (default) uses ours and switches a page to Surya when it looks complex;
    # "ours" or "surya" forces one.  Set in item.json ("detector") or GPURA_DETECTOR.
    mode = os.environ.get("GPURA_DETECTOR") or ITEM.get("detector", "auto")
    reviewed = {pid for pid in pages if (ROOT / "ocr" / f"{pid}.lines.json").exists() and
                not json.loads((ROOT / "ocr" / f"{pid}.lines.json").read_text(encoding="utf-8")).get("automatic")}
    dets = {}
    for pid in pages:
        if pid in reviewed:
            continue
        lines, ink = detect_lines(Image.open(page_image(pid)))
        reasons = ["forced (detector = surya)"] if mode == "surya" else page_complexity(lines, ink) if mode == "auto" else []
        dets[pid] = {"lines": lines, "info": {"name": "projection-profiles"}, "reasons": reasons}
    complex_ = [pid for pid, d in dets.items() if d["reasons"]]
    if complex_:
        found = surya_boxes(complex_)
        missing = [pid for pid in complex_ if pid not in found]
        if missing:
            print(f"  surya not installed (bash pipeline/tools/setup_bench.sh surya): {len(missing)} complex page(s) "
                  f"keep the projection-profile lines: {', '.join(missing)}")
        for pid in complex_:
            d = dets[pid]
            if pid in found:
                d["lines"] = lines_from_surya(found[pid], Image.open(page_image(pid)).size[0])
                d["info"] = {"name": "surya", "version": found[pid]["surya"], "reasons": d["reasons"]}
            else:
                d["info"]["looks_complex"] = d["reasons"]
    tail, done, prev_n, disk, built = None, {}, None, {}, {}
    for pid in pages:
        out = ROOT / "ocr" / f"{pid}.lines.json"
        if pid in reviewed:
            print(f"  {pid}: reviewed lines.json present, left untouched")
            tail = None
            continue
        n, prev_file = canvas_no(pid), None
        if prev_n is None or n != prev_n + 1:
            # a paragraph or hyphenated word only runs on to the very next page (sampled books skip pages); when
            # that page is not in this run (the run covers some pages only), its last paragraph comes from disk
            tail, prev_file = tail_on_disk(n - 1, disk)
        prev_n = n
        prev_hyphen = tail[1]["hyphen_end"] if tail else None
        data, next_tail = build_page(pid, tail, dets[pid])
        if prev_file and tail[1]["hyphen_end"] != prev_hyphen:
            done[prev_file[0]] = prev_file[1]   # the join changed the previous page's last hyphen_end: write it too
        tail = next_tail
        built[n] = (data, next_tail)
        done[out] = data              # written at the end: the next page can still set this page's last hyphen_end
    # the other direction: a rebuilt page whose next page is not in this run may start, end or change that page's
    # join (its first paragraph's `continues`, this page's last hyphen_end)
    for n, (data, t) in built.items():
        if n + 1 in built or page_id(n + 1) in reviewed:
            continue
        rec = disk_page(n + 1, disk)
        if not rec:
            continue
        f, nxt = rec
        paras = [r for r in nxt.get("regions", []) if r["type"] == "paragraph"]
        before = json.dumps([paras[0].get("continues") if paras else None])
        if t:
            join(t, paras)
        elif paras:
            paras[0].pop("continues", None)
        if json.dumps([paras[0].get("continues") if paras else None]) != before:
            done[f] = nxt
    for out, data in sorted(done.items(), key=lambda kv: canvas_no(kv[1]["page"])):
        write_atomic(out, json.dumps(data, ensure_ascii=False, indent=1, default=int) + "\n")
        pid = data["page"]
        nl = sum(len(r["lines"]) for r in data["regions"])
        na = sum(1 for r in data["regions"] for l in r["lines"] if l.get("source") == "ai")
        nt = sum(1 for r in data["regions"] for l in r["lines"] if "match" not in l) - na
        rr = REREAD_STATS.get(pid)
        print(f"  {pid}: [{data['detector']['name']}] {len(data['regions'])} regions, {nl} lines ({nt} Tesseract-only, {na} AI), "
              f"{len(data['unplaced'])} archive lines unplaced"
              + (f"; {rr[0]} re-reads of weak lines at {REREAD_SCALE}x, {rr[1]} recovered ({rr[2]:.1f} s)" if rr and rr[0] else "")
              + (f"; line IDs kept {ID_STATS[pid][0]}, added {ID_STATS[pid][1]}, dropped {ID_STATS[pid][2]}" if pid in ID_STATS else ""))


if __name__ == "__main__":
    main()
