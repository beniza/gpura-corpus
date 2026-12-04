#!/usr/bin/env python3
"""The report "Malayalam OCR requirements for Sarvam": docs/sarvam-requirements/data.json and index.html.

    python3 pipeline/tools/sarvam_requirements.py                      # the two runs in the repository
    python3 pipeline/tools/sarvam_requirements.py --run run3=sarvam_r3_="Run 3: ..."   # also score a later run
    python3 tests/check_report_links.py [--online]                     # then check every link on the page

Reads only files in the repository (and, once, Gpura's public IIIF manifests, through curl, for the crop URLs; cached
in .cache/manifests/). It makes no request to Sarvam. It writes data.json, the machine-readable record, and then the
page itself from data.json and the template pipeline/tools/sarvam_report.html (sarvam_report.py): every number on
the page is in the HTML, so the page reads with JavaScript off. "generated" is the date of the newest result in the
runs, so running the script again on the same files gives the same bytes.

Evidence links ("evidence" in data.json): a count of a string in the corpus run (run 2, whose text is the corpus
text of these books) links to an exact-spelling search limited to the books counted, with the number of lines that
search finds; a count in another run links to the pages of the stored .txt files where the string occurs. Each
example's output links to its corpus line (run 2; its page when the corpus did not place the line) or to its line in
the stored .txt file on GitHub (other runs).

S-03b (a dot reph left out) has no trace in the output, so dropped_reph() looks for it with two checks; see there.

A run is a set of page results in the sarvam stage's format, items/<slug>/ocr/<PREFIX>NNNN.json (NNNN = Gpura canvas):
  run1  ocr/sarvam_NNNN.json         the Sarvam Vision API run of November 2026 (170 pages)
  run2  ocr/sarvam_export_NNNN.json  the exports downloaded by hand in December 2026 (505 pages)
A later run in the same format is scored with --run ID=PREFIX=LABEL; the pass table then gets a column for it.

The text is counted exactly as Sarvam returned it: no Unicode normalisation, no clean-up, line for line as in the
ocr/<PREFIX>NNNN.txt files the document links to (sarvam_format.block_lines: table cells one per line). Blocks tagged
"image" are left out of those files and of every count; they are reported on their own ("image_blocks").

What the counts mean (the page explains each):
  NTA     a word-internal ൻ/ന് + optional vowel sign + റ; every sequence is listed with its code points.
  TTA     റ + (virama | e/ē sign | nothing) + റ.
  respellings  words that one run spells two or more ways in one book when only the NTA/TTA sequence differs.
  reph    U+0D4E; chillu ർ (U+0D7C) directly followed by a consonant (a candidate for a printed dot reph).
  scripts characters from Indic blocks other than Malayalam (U+0900-0CFF, U+0D80-0DFF; Devanagari dandas apart).
  below   a block that starts below the bottom of the last line the corpus found on the scan.
  empty   a block with 20 or more letters and no corpus line under it.
  merged  a paragraph block over 3 or more corpus lines that has at most half as many lines of text.
"""
import argparse
import difflib
import html
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline" / "fetch"))
sys.path.insert(0, str(REPO / "pipeline" / "tools"))
from sarvam_format import block_lines  # noqa: E402
from sarvam_nte import lines_by_source_line  # noqa: E402

OUT = REPO / "docs" / "sarvam-requirements" / "data.json"
CACHE = REPO / ".cache" / "manifests"
PAGES_GPURA = 1_200_000        # "over 1.2 million pages" (the report's approved sentence); the one at-scale basis

SHORT = {"1846-jnanakeertanangal": "Jnanakeertanangal (1846)", "1872-malayalam-english-google-hermann-gundert":
         "Gundert's dictionary (1872)", "1877-kerala-bhashavyakaranam-glp": "Pachumoothath's grammar (1877)",
         "1903-balavyakaranam-glp": "Balavyakaranam (1903)", "1951-10-oct-03-sathyadeepam": "Sathyadeepam (1951)",
         "1957-sir-isaac-newton": "Newton (1957)", "1957-sohrab-and-rustam-standard-09": "Sohrab and Rustam (1957)",
         "1965-01-jan-19-thozhilali": "Thozhilali (19 Jan 1965)"}

RUNS = [
    {"id": "run1", "prefix": "sarvam_", "label": "Run 1: Sarvam Vision API, November 2026",
     "short": "Run 1 (API, Nov 2026)"},
    {"id": "run2", "prefix": "sarvam_export_", "label": "Run 2: Sarvam exports downloaded by hand, December 2026",
     "short": "Run 2 (exports, Dec 2026)"},
]

# ---- the document's own figures and requests (quoted, for comparison; never used as results) ----
DOC_NEWTON_TABLE = {   # "FOR REVIEW: Malayalam OCR requirements for Sarvam Akshar", section 1, as read on 4 Dec 2026
    "തന്റെ": [0, 94, 20, 2], "ന്യൂട്ടന്റെ": [0, 108, 4, 0], "അദ്ദേഹത്തിന്റെ": [0, 28, 13, 0], "അതിന്റെ": [0, 17, 11, 0]}
DOC_NEWTON_TABLE_FORMS = ["ൻെറ", "ന്റെ", "ൻറെ", "ൻ്റെ"]
DOC_CLAIMS = {"nta_na_virama_rra_run1": 555, "nta_chillu_rra_e_run1": 129, "nta_chillu_e_rra_run1": 1,
              "newton_respelled_words": 30, "leibniz_rr": 8, "leibniz_rvr": 2, "pages": 170}
# The pass criteria's fixed inventory (book, canvas, corpus line, the word on it): the lines on the pages the document
# says were checked. A later run is scored on these lines whatever it returns, so a dropped word counts against it.
NTA_CHECKED = [("1957-sir-isaac-newton", c, lid, (lambda k: lambda w: key(w) == k)(k)) for c, lid, k in (
    (11, "p011_r06_l002", "ന്യൂട്ടന്റെ"), (13, "p013_r03_l007", "തന്റെ"), (13, "p013_r03_l012", "തന്റെ"),
    (14, "p014_r02_l005", "തന്റെ"), (16, "p016_r02_l002", "തന്റെ"), (16, "p016_r03_l004", "തന്റെ"),
    (16, "p016_r03_l010", "തന്റെ"), (39, "p039_r03_l009", "ന്യൂട്ടന്റെ"), (100, "p100_r02_l001", "ന്യൂട്ടന്റെ"),
    (100, "p100_r03_l002", "ന്യൂട്ടന്റെ"))]
REPH_WORDS = {"apurna": re.compile("^അപൂ[ർൎ]?ണ്ണ"), "chaturthi": re.compile("^ചതു[ർൎ]?ത്ഥി"),
              "artha": re.compile("^അ[ർൎ]?ത്ഥമാ"), "arthatte": re.compile("^അ[ർൎ]?ത്ഥത്ത")}
REPH_CHECKED = [("1903-balavyakaranam-glp", c, lid, REPH_WORDS[k].match) for c, lid, k in (
    (8, "p008_r07_l004", "apurna"), (50, "p050_r02_l002", "chaturthi"), (50, "p050_r31_l001", "chaturthi"),
    (50, "p050_r02_l001", "artha"))]
REPH_CHECKED = [x for x in REPH_CHECKED if x[2] != "p050_r02_l001"]   # that word's reph is dropped: S-03b
# S-03b's checked case: the document's അൎത്ഥമാക്കുന്ന, returned with no reph in both runs
DROPPED_CHECKED = [("1903-balavyakaranam-glp", 50, "p050_r02_l001", REPH_WORDS["artha"].match)]
BLANK_BELOW = (37, 126, 135)
GLOSS = {"തന്റെ": ("thante", "his"), "ന്യൂട്ടന്റെ": ("nyuuTTante", "Newton's"),
         "അദ്ദേഹത്തിന്റെ": ("addhehaththinte", "his, formal"), "അതിന്റെ": ("athinte", "its")}

# The "unicode test" sheet, the requirements document's reference for expected sequences (read 4 Dec 2026), in full:
# section 1 (NTA) and section 2 (TTA), each with a side-by-side and a stacked column and the sheet's own row labels,
# and section 3 (the dot reph, "Repham").
SHEET_NTA = {"side": ["ൻറ", "ൻെറ", "ൻേറ", "ൻെറാ", "ൻേറാ", "ൻറൗ", "ൻെറൗ"],
             "stacked": ["ൻ്റ", "ൻ്റെ", "ൻ്റേ", "ൻ്റൊ", "ൻ്റോ", "ൻ്റൗ", "ൻ്റൌ"],
             "labels": ["nta", "nte", "ntE", "nto", "ntO", "ntau", "ntau (v2)"]}
SHEET_TTA = {"side": ["ററ", "റെറ", "റേറ", "റെറാ", "റേറാ", "ററൗ", "റെറൗ"],
             "stacked": ["റ്റ", "റ്റെ", "റ്റേ", "റ്റൊ", "റ്റോ", "റ്റൗ", "റ്റൌ"],
             "labels": ["ta", "te", "tE", "to", "tO", "tau", "tau (v2)"]}
SHEET_REPH = "ൎ"

WORD = re.compile(r"[ഀ-ൿ‌‍]+")
VOWEL_SIGNS = "ാ-ൌൗൢൣ"
PRE = "െേൈ"                       # e, ē, ai: printed before the consonant
NTA = re.compile("(ൻ്?|ന്‍?)([" + PRE + "]?)റ([" + VOWEL_SIGNS + "]?)")
TTA = re.compile("റ(്|[" + PRE + "]?)റ([" + VOWEL_SIGNS + "]?)")
CONS = "ക-ഺ"
REPH_CAND = re.compile("ർ[" + CONS + "]")
OTHER_INDIC = re.compile("[ऀ-ॣ०-೿඀-෿]")
UNCLEAR = "[unclear]"


def cps(s):
    return " ".join(f"{ord(c):04X}" for c in s)


def names(s):
    out = []
    for c in s:
        n = unicodedata.name(c, f"U+{ord(c):04X}")
        n = (n.replace("MALAYALAM ", "").replace("LETTER CHILLU ", "CHILLU_").replace("LETTER ", "")
             .replace("VOWEL SIGN ", "SIGN_").replace("SIGN VIRAMA", "VIRAMA").replace("ZERO WIDTH ", "ZW"))
        out.append(n.replace(" ", "_"))
    return " ".join(out)


# ---------------------------------------------------------------- shapes and keys

def nta_kind(m):
    """Which kind of sequence an NTA match is (labels used by the page)."""
    head, pre, post = m.group(1), m.group(2), m.group(3)
    if head == "ൻ":
        if pre:
            return "chillu, sign, RRA"
        if post and post in "െേൈൊോൌ":
            return "chillu, RRA, sign"
        return "chillu, RRA"
    if head == "ൻ്":
        return "chillu, virama, RRA"
    if head == "ന്‍":
        return "NA, virama, ZWJ, RRA"
    return "NA, virama, RRA"


NTA_KIND_ORDER = ["chillu, sign, RRA", "chillu, RRA", "chillu, RRA, sign", "chillu, virama, RRA",
                  "NA, virama, RRA", "NA, virama, ZWJ, RRA"]
NTA_KIND_LABEL = {
    "chillu, sign, RRA": "ൻെറ type: ൻ, then the e/ē sign, then റ (the document's side-by-side rule)",
    "chillu, RRA": "ൻറ with no vowel sign, or with a sign stored after റ that is written after it (ാ ി ീ ു)",
    "chillu, RRA, sign": "ൻറെ type: ൻറ with the e/ē/o sign stored after റ",
    "chillu, virama, RRA": "ൻ്റ type: chillu, virama, റ (the sheet's stacked column)",
    "NA, virama, RRA": "ന്റ type: ന, virama, റ (in neither column of the sheet)",
    "NA, virama, ZWJ, RRA": "ന്‍റ type: ന, virama, ZWJ, റ (older chillu encoding)"}


def tta_kind(m):
    mid, post = m.group(1), m.group(2)
    if mid == "്":
        return "RRA, virama, RRA"
    if mid:
        return "RRA, sign, RRA"
    if post and post in "െേൈൊോൌ":
        return "RRA, RRA, sign"
    return "RRA, RRA"


TTA_KIND_ORDER = ["RRA, sign, RRA", "RRA, RRA", "RRA, RRA, sign", "RRA, virama, RRA"]
TTA_KIND_LABEL = {"RRA, sign, RRA": "റെറ type: റ, the e/ē sign, റ (the sheet's side-by-side column)",
                  "RRA, RRA": "ററ with no vowel sign, or with a sign written after the second റ (ാ ി ീ ു)",
                  "RRA, RRA, sign": "ററെ type: ററ with the e/ē/o sign stored after the second റ",
                  "RRA, virama, RRA": "റ്റ type: റ, virama, റ (stacked)"}

TWO_PART = {"ൊ": "ൊ", "ോ": "ോ", "ൌ": "ൌ"}


def key(word):
    """The word with every NTA and TTA sequence written one way (ന്റ / റ്റ + the vowel sign after): words with the
    same key differ only in how NTA and TTA are encoded."""
    def nta(m):
        v = m.group(2) + m.group(3)
        return "ന്റ" + TWO_PART.get(v, v)

    def tta(m):
        mid = "" if m.group(1) == "്" else m.group(1)
        v = mid + m.group(2)
        return "റ്റ" + TWO_PART.get(v, v)
    return TTA.sub(tta, NTA.sub(nta, word))


# ---------------------------------------------------------------- loading

def read_json(p):
    return json.loads(p.read_text(encoding="utf-8"))


def block_text_lines(b):
    """A block's lines as Sarvam returned them: text blocks as in the corpus's page text, image blocks too."""
    ls = block_lines(b)
    if ls or b.get("layout_tag") != "image":
        return ls, False
    t = re.sub(r"<[^>]+>", "\n", b.get("text") or "")
    return [html.unescape(x).strip() for x in t.split("\n") if x.strip()], True


BOX_KEYS = ("coordinates", "bbox", "bbox_norm", "polygon", "points")


def has_line_boxes(b):
    """A block that carries a list of parts (lines or words) each with coordinates of its own."""
    return any(isinstance(v, list) and v and all(isinstance(x, dict) and any(k in x for k in BOX_KEYS) for x in v)
               for v in b.values())


def load_run(run):
    """{slug: {canvas: page}} for one run; page = {"blocks": [...], "created": str, "lines": [(text, block i)]}."""
    out = defaultdict(dict)
    rx = re.compile(re.escape(run["prefix"]) + r"(\d+)\.json$")
    for f in sorted((REPO / "items").glob(f"*/ocr/{run['prefix']}[0-9]*.json")):
        m = rx.search(f.name)
        if not m:
            continue
        d = read_json(f)
        page = d["pages"][0]
        blocks = sorted(page["blocks"], key=lambda b: b.get("reading_order", 0))
        lines, images, txt_ln, ln = [], [], [], 1
        for i, b in enumerate(blocks):
            ls, img = block_text_lines(b)
            if img:
                images.append(" ".join(ls))
            elif ls:                                # the .txt file: a block's lines, then a blank line
                lines += [(x, i) for x in ls]
                txt_ln += list(range(ln, ln + len(ls)))
                ln += len(ls) + 1
        txt = f.with_suffix(".txt")
        if txt.exists():                            # line numbers only where they are those of the stored file
            tl = txt.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")   # a CRLF checkout too
            if any(n > len(tl) or tl[n - 1] != x for n, (x, _) in zip(txt_ln, lines)):
                txt_ln = [None] * len(lines)
        else:
            txt_ln = [None] * len(lines)
        out[f.parts[-3]][int(m.group(1))] = {
            "file": f.relative_to(REPO).as_posix(), "txt": txt.relative_to(REPO).as_posix() if txt.exists() else None,
            "txt_ln": txt_ln, "blocks": blocks, "lines": lines, "images": images,
            "created": page.get("created_at") or (d.get("export") or {}).get("created_at"),
            "keys_top": sorted(d.keys()), "keys_page": sorted(page.keys()),
            "keys_block": sorted({k for b in blocks for k in b}), "size": (page.get("image_width"), page.get("image_height")),
            # text blocks, and those that carry a list of parts (lines or words) each with its own coordinates
            "text_blocks": sum(1 for b in blocks if block_lines(b)),
            "line_box_blocks": sum(1 for b in blocks if block_lines(b) and has_line_boxes(b))}
    return out


def load_gpura(slugs):
    """Gpura's own text (machine-made) where the repository has it, as a third reading: {slug: {canvas: page}}."""
    out = defaultdict(dict)
    for s in slugs:
        for f in sorted((REPO / "items" / s / "ocr").glob("gpura_existing_[0-9]*.txt")):
            t = f.read_text(encoding="utf-8")
            if t.strip():
                out[s][int(re.sub(r"\D", "", f.stem))] = {"lines": [(x.strip(), 0) for x in t.split("\n") if x.strip()],
                                                          "blocks": []}
    return out


_corpus = {}


def corpus_page(slug, canvas):
    k = (slug, canvas)
    if k not in _corpus:
        f = REPO / "items" / slug / "ocr" / f"p{canvas:03d}.lines.json"
        _corpus[k] = read_json(f) if f.exists() else None
    return _corpus[k]


def corpus_lines(slug, canvas):
    d = corpus_page(slug, canvas)
    return [l for r in (d or {}).get("regions", []) for l in r.get("lines", [])]


def find_line(slug, canvas, text):
    """The corpus line whose text (main or second reading) is closest to a line of a run's output."""
    best = (0.0, None)
    for l in corpus_lines(slug, canvas):
        for t in (l.get("text"), (l.get("alt") or {}).get("text")):
            if not t:
                continue
            sm = difflib.SequenceMatcher(None, text, t, autojunk=False)
            if sm.real_quick_ratio() <= best[0] or sm.quick_ratio() <= best[0]:
                continue
            r = sm.ratio()
            if r > best[0]:
                best = (r, l)
    return best[1] if best[0] >= 0.6 else None


_manifest, _info = {}, {}


def curl_json(url, f):
    """A JSON file from Gpura's servers (they refuse Python's urllib), cached in .cache/manifests/."""
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["curl", "-sfL", "--max-time", "60", "-o", str(f), url])
        if r.returncode != 0:
            f.unlink(missing_ok=True)
            return None
    try:
        return read_json(f)
    except ValueError:
        return None


def image_service(slug, meta, canvas):
    """The IIIF image service of a canvas, from Gpura's manifest (image names do not always follow the canvas
    number: Thozhilali's canvas 1 is page_00.jpg)."""
    if slug not in _manifest:
        d = curl_json(meta["iiif_manifest"], CACHE / f"{slug}.json") if meta.get("iiif_manifest") else None
        out = {}
        for i, c in enumerate((d or {}).get("items", []), 1):
            m = re.search(r'"(https://iiif\.gpura\.org/iiif/3/[^"/]+\.(?:jpg|png|tif))"', json.dumps(c))
            if m:
                out[i] = m.group(1)
        _manifest[slug] = out
    return _manifest[slug].get(canvas) or meta["iiif_image_base"] + f"{canvas:04d}.jpg"


def image_size(svc):
    """(width, height) of a IIIF image, from its info.json (the manifest's canvas sizes are not the image's)."""
    if svc not in _info:
        d = curl_json(svc + "/info.json", CACHE / "info" / (re.sub(r"[^\w.-]", "_", svc.split("/iiif/3/")[-1]) + ".json"))
        _info[svc] = (d["width"], d["height"]) if d and "width" in d else (None, None)
    return _info[svc]


def crop(slug, meta, canvas, box, space_w, pad=(12, 10), want=900):
    """A IIIF region URL for box = (x, y, w, h) in the pixels of an image space_w wide (the scan the corpus and
    Sarvam used), scaled to Gpura's image, padded, clamped, and never asking for more pixels than the region has."""
    svc = image_service(slug, meta, canvas)
    W, H = image_size(svc)
    k = (W / space_w) if (W and space_w) else 1.0
    x, y, w, h = [v * k for v in box]
    px, py = pad[0] * k, pad[1] * k
    x0, y0 = max(0, int(x - px)), max(0, int(y - py))
    x1, y1 = int(x + w + px + 0.999), int(y + h + py + 0.999)
    if W:
        x1, y1 = min(x1, W), min(y1, H)
    rw, rh = x1 - x0, y1 - y0
    size = min(rw, want)
    return {"url": f"{svc}/{x0},{y0},{rw},{rh}/{size},/0/default.jpg", "w": size, "h": round(rh * size / rw),
            "service": svc, "region": [x0, y0, rw, rh]}


def space_width(slug, canvas, data_runs=None):
    d = corpus_page(slug, canvas)
    if d and d.get("width"):
        return d["width"]
    for runs in (data_runs or {}).values():
        p = runs.get(slug, {}).get(canvas)
        if p and p["size"][0]:
            return p["size"][0]
    return None


def gpura_page(meta, canvas):
    return f"{meta['gpura_item']}?page={canvas}#reader"


def reader(slug, anchor):
    return f"../read/?b={slug}#{anchor}"


# ---------------------------------------------------------------- where an occurrence can be seen

BLOB = "https://github.com/beniza/gpura-corpus/blob/main/"
CORPUS_PREFIX = "sarvam_export_"     # the run whose text is the corpus text of these books (ocr/pNNN.lines.json)
CORPUS_RUN = "run2"
DROPPED_EXAMPLES = 10
REPH_WORDS_SHOWN = 15                # the commonest ർ + consonant words listed for each book
_placed = {}


def placed_map(slug, canvas):
    """{("sarvam", line number in the export's .txt lines): (line id, "main"|"alt", text)} of a page, or None when
    the page is not encoded (data/sarvam-nte.json uses the same map)."""
    k = (slug, canvas)
    if k not in _placed:
        _placed[k] = lines_by_source_line(REPO / "items" / slug, canvas)
    return _placed[k]


def out_link(run, slug, canvas, p, li):
    """Where line li (0-based, in p["lines"]) of a run's page can be seen. The corpus run: the corpus line it was
    placed on (kind "line"), else its page in the reader (kind "page"). Any other run: its line in the stored .txt
    file on GitHub (kind "file"), without a line number where the stored file was made by an older format."""
    if run["prefix"] == CORPUS_PREFIX:
        pm = placed_map(slug, canvas)
        hit = (pm or {}).get(("sarvam", li + 1))
        if hit:
            return {"href": reader(slug, hit[0]), "kind": "line", "line_id": hit[0]}
        return {"href": reader(slug, f"p{canvas:03d}"), "kind": "page",
                "why": "page not encoded" if pm is None else "not placed on a printed line"}
    ln = p["txt_ln"][li] if p.get("txt") else None
    href = BLOB + (p["txt"] or p["file"]) + (f"#L{ln}" if ln else "")
    return {"href": href, "kind": "file", "file": p["txt"] or p["file"], "ln": ln}


def times(n):
    return {0: "no times", 1: "once", 2: "twice"}.get(n, f"{n:,} times")


def words_at(page):
    """(word, line text, block index, line index) for every word of a page."""
    for li, (text, bi) in enumerate(page["lines"]):
        for m in WORD.finditer(text):
            yield m.group(), text, bi, li


def line_index(page, text):
    """The index of the first line of a page whose text is text (or starts with it: example texts are cut)."""
    for li, (t, _) in enumerate(page["lines"]):
        if t == text:
            return li
    return next((li for li, (t, _) in enumerate(page["lines"]) if text and t.startswith(text)), None)


# ---------------------------------------------------------------- the search index (what a search link finds)

_shards = {}


def shard_lines(slug):
    """[(line id, text)] of a book in the site's search index (docs/search/data/<slug>.json)."""
    if slug not in _shards:
        f = REPO / "docs" / "search" / "data" / f"{slug}.json"
        d = read_json(f) if f.exists() else {"p": []}
        _shards[slug] = [(p[0] + "_" + l[0], l[1]) for p in d["p"] for l in p[2]]
    return _shards[slug]


_src = {}


def line_src(slug, line_id):
    """Where a corpus line's text comes from, as the reader's data says ("sarvam", "tesseract", "ai", "gpura")."""
    page = line_id.split("_")[0]
    if (slug, page) not in _src:
        f = REPO / "docs" / "specimen" / slug / "data" / f"{page}.json"
        d = read_json(f) if f.exists() else {}
        _src[(slug, page)] = {l.get("id"): l.get("src") for r in d.get("regions") or [] for l in r.get("lines") or []}
    return _src[(slug, page)].get(line_id)


def exact_lines(q, slugs):
    """(lines, lines whose text is Sarvam's) that an exact-spelling search for q finds in these books: the same rule
    as docs/search/find.js (NFC, then every term a substring of the line; the terms are q's words). The corpus text
    of these books is Sarvam's where Sarvam's text was placed, and Tesseract's or an AI reading elsewhere, so a
    search can also find lines that are not Sarvam's."""
    terms = [unicodedata.normalize("NFC", t) for t in q.split()]
    hits = [(s, i) for s in slugs for i, t in shard_lines(s) if all(x in unicodedata.normalize("NFC", t) for x in terms)]
    return len(hits), sum(1 for s, i in hits if line_src(s, i) == "sarvam")


def search_url(q, slugs):
    from urllib.parse import quote
    return f"../search/?q={quote(q)}&exact=1&b={','.join(slugs)}"


# ---------------------------------------------------------------- S-03b: a dot reph (or r) left out

CHILLU_ZWJ = {"ണ്‍": "ൺ", "ന്‍": "ൻ", "ര്‍": "ർ", "ല്‍": "ൽ", "ള്‍": "ൾ", "ക്‍": "ൿ"}
REPH_LIKE = re.compile("(?:ർ|ൎ|ര്‍|ര്)(?=[ക-ഺ])")
TESS_RATIO = 0.75


def akey(w):
    """A word with the spellings that do not matter for attestation made one: NFC, chillu + ZWJ = atomic chillu,
    dot reph and ര് before a consonant = ർ, joiners dropped, NTA and TTA written one way (key())."""
    w = unicodedata.normalize("NFC", w)
    for a, b in CHILLU_ZWJ.items():
        w = w.replace(a, b)
    w = re.sub("ര്(?=[ക-ഺ])", "ർ", w.replace("ൎ", "ർ")).replace("‌", "").replace("‍", "")
    return key(w)


def reph_slots(w):
    """(i, w with ർ put in before w[i]) for every place in w where a consonant cluster starts after a vowel."""
    for i in range(1, len(w)):
        if re.match("[" + CONS + "]", w[i]) and w[i - 1] not in "്ർൎ‌‍" and not ("ൺ" <= w[i - 1] <= "ൿ"):
            yield i, w[:i] + "ർ" + w[i:]


def other_vocab(skip):
    """Word counts (akey) of the corpus text of every book in the search index except `skip` (the books of the
    runs): text that Sarvam did not make."""
    c = Counter()
    for f in sorted((REPO / "docs" / "search" / "data").glob("*.json")):
        if f.name == "index.json" or f.stem in skip:
            continue
        for p in read_json(f)["p"]:
            for _, t in p[2]:
                c.update(akey(w) for w in WORD.findall(t))
    return c


def tess_line(run, slug, canvas, p, li):
    """The corpus line a run's line is on (the corpus run: the line it was placed on; others: the closest line)."""
    if run["prefix"] == CORPUS_PREFIX:
        hit = (placed_map(slug, canvas) or {}).get(("sarvam", li + 1))
        return next((l for l in corpus_lines(slug, canvas) if hit and l["id"] == hit[0]), None)
    return find_line(slug, canvas, p["lines"][li][0])


def dropped_reph(run, pages, slug, other, runv):
    """Words of one book in one run that look as if a dot reph (or ർ) was left out. Two checks:
      corpus     ർ put in before a consonant cluster gives a word found in the corpus text outside the runs' books or
                 elsewhere in this run, and the word as returned is not found outside the runs' books;
      tesseract  Tesseract's reading of the same corpus line has ർ, ൎ, ര്‍ or ര് before a consonant at that place: a
                 word of Tesseract's line equals the word with ർ put in (compared with akey), or has the same two
                 code points on each side of the ർ and is close to it as a whole (ratio TESS_RATIO or more).
                 Tesseract often drops the reph itself, and often reads other letters as ര്‍, so this check finds few.
    Every hit is suspected: no check reads the scan."""
    out = []
    for canvas in sorted(pages):
        p = pages[canvas]
        tl_cache = {}
        for w, text, bi, li in words_at(p):
            if len(w) < 4:
                continue
            k = akey(w)
            slots = list(reph_slots(w))
            if not slots:
                continue
            how, found = [], None
            if other[k] == 0:
                for i, w2 in slots:
                    k2 = akey(w2)
                    if other[k2] or runv[k2]:
                        how.append("corpus")
                        found = (i, w2, other[k2], runv[k2])
                        break
            if li not in tl_cache:
                l = tess_line(run, slug, canvas, p, li)
                tl_cache[li] = (l, [x for x in WORD.findall((l or {}).get("text_tesseract") or "") if REPH_LIKE.search(x)])
            l, tw = tl_cache[li]
            for i, w2 in slots:
                k2 = akey(w2)
                near = akey(w2[max(0, i - 2):i + 3])          # two code points each side of the ർ put in
                if any(akey(t) == k2 or (near in akey(t) and
                                         difflib.SequenceMatcher(None, akey(t), k2).ratio() >= TESS_RATIO) for t in tw):
                    how.append("tesseract")
                    if not found or found[0] != i:
                        found = (i, w2, other[akey(w2)], runv[akey(w2)])
                    break
            if not how:
                continue
            i, w2, n_other, n_run = found
            out.append({"page": canvas, "word": w, "cps": cps(w), "with_r": w2, "at": i, "how": how,
                        "other": n_other, "in_run": n_run, "line": text, "tesseract": (l or {}).get("text_tesseract"),
                        "corpus_line": (l or {}).get("id"), "link": out_link(run, slug, canvas, p, li)})
    return out


# ---------------------------------------------------------------- measures

def words_of(page):
    for text, bi in page["lines"]:
        for m in WORD.finditer(text):
            yield m.group(), text, bi


def count_forms(pages):
    """NTA and TTA sequences, words and respellings for one book in one run."""
    nta_seq, nta_kind_c, tta_seq, tta_kind_c = Counter(), Counter(), Counter(), Counter()
    spell = defaultdict(Counter)                # key -> Counter(surface)
    where = {}                                  # (key, surface) -> first (canvas, line text)
    for canvas in sorted(pages):
        for w, text, _ in words_of(pages[canvas]):
            hit = False
            for m in NTA.finditer(w):
                nta_seq[m.group()] += 1
                nta_kind_c[nta_kind(m)] += 1
                hit = True
            for m in TTA.finditer(w):
                tta_seq[m.group()] += 1
                tta_kind_c[tta_kind(m)] += 1
                hit = True
            if hit:
                k = key(w)
                spell[k][w] += 1
                where.setdefault((k, w), (canvas, text))
    multi = {k: v for k, v in spell.items() if len(v) > 1}
    return {"nta_seq": nta_seq, "nta_kind": nta_kind_c, "tta_seq": tta_seq, "tta_kind": tta_kind_c,
            "spell": spell, "multi": multi, "where": where}


def respelled_list(fc, slug, limit=None):
    rows = []
    for k, v in sorted(fc["multi"].items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        rows.append({"key": k, "total": sum(v.values()),
                     "spellings": [{"word": w, "n": n, "cps": cps(w), "page": fc["where"][(k, w)][0]}
                                   for w, n in v.most_common()]})
    return rows[:limit] if limit else rows


def other_scripts(pages, slug, run=None):
    occ = []
    for canvas in sorted(pages):
        p = pages[canvas]
        for li, (text, bi) in enumerate(p["lines"]):
            chars = OTHER_INDIC.findall(text)
            if not chars:
                continue
            b = p["blocks"][bi] if p["blocks"] else {}
            scripts = sorted({unicodedata.name(c, "?").split()[0].title() for c in chars})
            occ.append({"page": canvas, "text": text[:120], "chars": "".join(chars), "cps": cps("".join(chars)),
                        "scripts": scripts, "n": len(chars), "tag": b.get("layout_tag"),
                        "confidence": b.get("confidence"), "box": box_of(b) if b else None,
                        **({"link": out_link(run, slug, canvas, p, li)} if run else {})})
    return occ


def box_of(b):
    c = b["coordinates"]
    return [round(c["x1"]), round(c["y1"]), round(c["x2"] - c["x1"]), round(c["y2"] - c["y1"])]


def letters(s):
    return sum(1 for c in s if c.isalpha() or 0x0D00 <= ord(c) <= 0x0D7F)


DESCRIBES = re.compile(r"^\[?(This image|The image|ഈ ചിത്രം|ചിത്രത്തിൽ|ചിത്രം )")
REPEAT_MIN = 10                                 # a line returned this many times on one page


def invented(pages, slug):
    """Text that may not be on the page: blocks below the last corpus line, descriptions of pictures in text
    blocks, [unclear] lines, one line repeated REPEAT_MIN or more times, and text on pages where the corpus found
    no printed line."""
    below, nolines, unclear, repeated, describes = [], [], [], [], []
    for canvas in sorted(pages):
        p = pages[canvas]
        cl = corpus_lines(slug, canvas)
        d = corpus_page(slug, canvas)
        n_unclear = sum(1 for t, _ in p["lines"] if t.strip() == UNCLEAR)
        if n_unclear:
            unclear.append({"page": canvas, "n": n_unclear, "lines": len(p["lines"])})
        rep = Counter(t for t, _ in p["lines"] if t.strip() != UNCLEAR and letters(t) >= 2)
        for t, n in rep.most_common():
            if n >= REPEAT_MIN:
                bi = next(i for x, i in p["lines"] if x == t)
                repeated.append({"page": canvas, "text": t[:80], "n": n, "lines": len(p["lines"]),
                                 "box": box_of(p["blocks"][bi])})
        for t, bi in p["lines"]:
            if DESCRIBES.search(t):
                b = p["blocks"][bi]
                describes.append({"page": canvas, "text": t[:160], "tag": b.get("layout_tag"), "box": box_of(b)})
        if d is None:
            continue
        if not cl:
            if p["lines"]:
                nolines.append({"page": canvas, "lines": len(p["lines"]),
                                "letters": sum(letters(t) for t, _ in p["lines"]),
                                "unclear": n_unclear, "first": p["lines"][0][0][:80]})
            continue
        bottom = max(l["bbox"][1] + l["bbox"][3] for l in cl)
        H = d.get("height") or 1
        for bi, b in enumerate(p["blocks"]):
            ls = [t for t, i in p["lines"] if i == bi]
            n_let = sum(letters(t) for t in ls)
            if not ls or n_let == 0:
                continue
            c = b["coordinates"]
            if c["y1"] > bottom + 0.01 * H:
                below.append({"page": canvas, "block": bi, "tag": b.get("layout_tag"), "confidence": b.get("confidence"),
                              "lines": len(ls), "letters": n_let, "text": ls, "box": box_of(b),
                              "corpus_bottom": round(bottom), "page_height": H})
    return {"below": below, "nolines": nolines, "unclear": unclear, "repeated": repeated, "describes": describes}


def merged(pages, slug):
    out = []
    for canvas in sorted(pages):
        p = pages[canvas]
        cl = corpus_lines(slug, canvas)
        if not cl:
            continue
        for bi, b in enumerate(p["blocks"]):
            if b.get("layout_tag") not in ("paragraph", "text", None):
                continue
            c = b["coordinates"]
            n_d = sum(1 for l in cl if c["x1"] <= l["bbox"][0] + l["bbox"][2] / 2 <= c["x2"]
                      and c["y1"] <= l["bbox"][1] + l["bbox"][3] / 2 <= c["y2"])
            n_s = sum(1 for t, i in p["lines"] if i == bi)
            if n_d >= 3 and n_s * 2 <= n_d:
                out.append({"page": canvas, "block": bi, "sarvam_lines": n_s, "corpus_lines": n_d,
                            "first": next((t for t, i in p["lines"] if i == bi), "")[:100], "box": box_of(b)})
    return out


def old_forms(pages):
    c = Counter()
    for canvas in pages:
        for text, _ in pages[canvas]["lines"]:
            c["samvruthokaram ു്"] += text.count("ു്")
            c["old AU sign ൌ (0D4C)"] += text.count("ൌ")
            c["AU length mark ൗ (0D57)"] += text.count("ൗ")
            c["atomic chillus (0D7A-0D7F)"] += sum(text.count(ch) for ch in "ൺൻർൽൾൿ")
            c["chillu with ZWJ (്‍)"] += text.count("്‍")
            c["dot reph ൎ (0D4E)"] += text.count("ൎ")
            c["ർ + consonant"] += len(REPH_CAND.findall(text))
            c["ന്ധ്ര"] += text.count("ന്ധ്ര")
            c["ന്ധ്റ"] += text.count("ന്ധ്റ")
            c["text not in NFC (lines)"] += text != unicodedata.normalize("NFC", text)
    return c


def reph_candidates(pages):
    words = Counter()
    first = {}
    for canvas in sorted(pages):
        for w, text, _ in words_of(pages[canvas]):
            if REPH_CAND.search(w):
                words[w] += 1
                first.setdefault(w, canvas)
    return [{"word": w, "n": n, "page": first[w]} for w, n in words.most_common()]


def tables(pages):
    blocks = cells = 0
    for canvas in pages:
        for b in pages[canvas]["blocks"]:
            t = b.get("text") or ""
            if "<table" in t:
                blocks += 1
                cells += len(block_lines(b))
    return blocks, cells


# ---------------------------------------------------------------- examples

def example_words(runs, data_runs, slug, canvas, test, meta, expected, status, section, title, note="", doc_output=None):
    """One example per corpus line: each run's word(s) on that line, a crop of the line, links.

    status "confirmed" is the document's word: it applies to one occurrence per page, the first whose run-1 output
    is the output the document quotes (doc_output; the first occurrence when none is given). Other occurrences on
    the same page are "suspected" (the document's crop shows one line)."""
    by_line = {}
    for run in runs:
        p = data_runs[run["id"]].get(slug, {}).get(canvas)
        if not p:
            continue
        for w, t, bi, li in words_at(p):
            if not test(w):
                continue
            l = tess_line(run, slug, canvas, p, li)
            box = box_of(p["blocks"][bi])
            gk = l["id"] if l else f"p{canvas:03d}/{run['id']}/block{bi}"     # no line: one example per block,
            if not l:                                                          # shared with another run's block
                gk = next((k for k, x in by_line.items() if x["line"] is None and run["id"] not in x["outputs"]
                           and same_place(x["box"], box)), gk)                 # in the same place
            e = by_line.setdefault(gk, {"line": l, "outputs": {}, "box": box})
            e["outputs"].setdefault(run["id"], []).append({"word": w, "cps": cps(w), "names": names(w), "line": t,
                                                           "link": out_link(run, slug, canvas, p, li)})
    out = []
    sw = space_width(slug, canvas, data_runs)
    for gk, e in sorted(by_line.items()):
        l = e["line"]
        out.append({"section": section, "status": status, "title": title, "book": slug, "page": canvas,
                    "printed_page": (corpus_page(slug, canvas) or {}).get("printed_page"),
                    "line_id": l["id"] if l else None, "corpus": reader(slug, l["id"] if l else f"p{canvas:03d}"),
                    "gpura": gpura_page(meta, canvas),
                    "crop": crop(slug, meta, canvas, l["bbox"] if l else e["box"], sw),
                    "crop_of": "line" if l else "block",
                    "outputs": e["outputs"], "expected": expected, "note": note})
    if status == "confirmed" and len(out) > 1:
        # the document's checked occurrence: its run-1 output (the run the document quotes) if given, else the first
        # occurrence that run 1 returned on a corpus line, else the first one run 1 returned at all
        r1 = runs[0]["id"]
        pick = (next((x for x in out if doc_output and any(o["word"] == doc_output for o in x["outputs"].get(r1, []))), None)
                or next((x for x in out if x["outputs"].get(r1) and x["line_id"]), None)
                or next((x for x in out if x["outputs"].get(r1)), out[0]))
        for x in out:
            if x is not pick:
                x["status"] = "suspected"
                x["note"] = ("Same page as a checked line. The document's crop shows one line of this page; "
                             "this occurrence has not been checked on its own. " + x["note"]).strip()
    return out


def example_region(runs, data_runs, slug, canvas, meta, box, outputs_fn, expected, status, section, title, note=""):
    outs = {}
    for run in runs:
        p = data_runs[run["id"]].get(slug, {}).get(canvas)
        if p:
            o = outputs_fn(p)
            if o:
                for x in o:                         # each line shown links to where it can be seen
                    li = line_index(p, x["line"])
                    x["link"] = out_link(run, slug, canvas, p, li) if li is not None else None
                outs[run["id"]] = o
    return {"section": section, "status": status, "title": title, "book": slug, "page": canvas,
            "printed_page": (corpus_page(slug, canvas) or {}).get("printed_page"), "line_id": None,
            "corpus": reader(slug, f"p{canvas:03d}"), "gpura": gpura_page(meta, canvas),
            "crop": crop(slug, meta, canvas, box, space_width(slug, canvas, data_runs), pad=(0, 0), want=600) if box else None,
            "crop_of": "region", "outputs": outs, "expected": expected, "note": note}


# ---------------------------------------------------------------- main

def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", action="append", default=[], metavar="ID=PREFIX=LABEL",
                    help="also score a run stored as items/*/ocr/PREFIXNNNN.json")
    ap.add_argument("--out", type=Path, default=OUT, help="data.json to write; the page goes next to it as index.html")
    ap.add_argument("--no-page", action="store_true", help="write data.json only")
    return ap.parse_args()


def main():
    a = parse_args()
    runs = [dict(r) for r in RUNS]
    for spec in a.run:
        rid, prefix, label = (spec.split("=", 2) + ["", ""])[:3]
        runs.append({"id": rid, "prefix": prefix, "label": label or rid, "short": label or rid})
    data_runs = {r["id"]: load_run(r) for r in runs}
    slugs = sorted({s for d in data_runs.values() for s in d})
    metas = {s: read_json(REPO / "items" / s / "item.json") for s in slugs}
    gpura = load_gpura(slugs)

    out = {"about": "Evidence for docs/sarvam-requirements/. Made by pipeline/tools/sarvam_requirements.py from the "
                    "Sarvam page results in the repository; no number on the page is typed by hand.",
           # the data date (the newest result in the runs), not the day the script ran: the page is reproducible
           "generated": max(p["created"][:10] for d in data_runs.values() for s in d for p in d[s].values()
                            if p["created"]),
           "tool": "pipeline/tools/sarvam_requirements.py",
           "pages_gpura": PAGES_GPURA, "repeat_min": REPEAT_MIN, "doc_claims": DOC_CLAIMS,
           "sheet_nta": {**{k: [{"seq": s, "cps": cps(s)} for s in SHEET_NTA[k]] for k in ("side", "stacked")},
                         "labels": SHEET_NTA["labels"]},
           "sheet_tta": {**{k: [{"seq": s, "cps": cps(s)} for s in SHEET_TTA[k]] for k in ("side", "stacked")},
                         "labels": SHEET_TTA["labels"]},
           "sheet_reph": {"seq": SHEET_REPH, "cps": cps(SHEET_REPH), "names": names(SHEET_REPH)},
           "nta_kinds": [{"id": k, "label": NTA_KIND_LABEL[k]} for k in NTA_KIND_ORDER],
           "tta_kinds": [{"id": k, "label": TTA_KIND_LABEL[k]} for k in TTA_KIND_ORDER],
           "runs": [], "books": {}}

    for s in slugs:
        m = metas[s]
        exp = m.get("sarvam_export") or {}
        out["books"][s] = {"title": m.get("title"), "title_en": m.get("title_en"), "date": m.get("date"),
                           "pages_total": m.get("pages_total"), "gpura": m.get("gpura_item"),
                           "short": SHORT.get(s, s), "corpus": f"../book/?b={s}", "export_page_map": bool(exp.get("page_map")),
                           "gpura_text_pages": len(gpura.get(s, {}))}

    per = {}                                     # (run, slug) -> form counts
    for r in runs:
        d = data_runs[r["id"]]
        created = sorted(p["created"][:10] for s in d for p in d[s].values() if p["created"])
        rr = {"id": r["id"], "label": r["label"], "short": r["short"], "prefix": r["prefix"],
              "pages": sum(len(v) for v in d.values()), "books": {s: len(d[s]) for s in sorted(d)},
              "created": [created[0], created[-1]] if created else None,
              "created_by_book": {s: sorted({p["created"][:10] for p in d[s].values() if p["created"]}) for s in d},
              "blocks": sum(len(p["blocks"]) for s in d for p in d[s].values()),
              "image_blocks": {"with_text": sum(len(p["images"]) for s in d for p in d[s].values()),
                               "pages": sum(1 for s in d for p in d[s].values() if p["images"]),
                               "describing": sum(1 for s in d for p in d[s].values() for t in p["images"]
                                                 if re.search(r"^(This image|ഈ ചിത്രം|ചിത്രത്തിൽ|ചിത്രം )", t)),
                               "sample": next(([s, c, p["images"][0][:120]] for s in sorted(d) for c, p in sorted(d[s].items())
                                               if p["images"] and p["images"][0].startswith("This image")), None)},
              "lines": sum(len(p["lines"]) for s in d for p in d[s].values()),
              "fields": {"top": sorted({k for s in d for p in d[s].values() for k in p["keys_top"]}),
                         "page": sorted({k for s in d for p in d[s].values() for k in p["keys_page"]}),
                         "block": sorted({k for s in d for p in d[s].values() for k in p["keys_block"]})},
              "by_book": {}}
        tot_nta, tot_kind, tot_tta, tot_tkind, tot_old = Counter(), Counter(), Counter(), Counter(), Counter()
        for s in sorted(d):
            fc = count_forms(d[s])
            per[(r["id"], s)] = fc
            of = old_forms(d[s])
            tb = tables(d[s])
            inv = invented(d[s], s)
            rr["by_book"][s] = {
                "pages": len(d[s]),
                "nta": dict(fc["nta_seq"]), "nta_kind": dict(fc["nta_kind"]), "nta_total": sum(fc["nta_seq"].values()),
                "tta": dict(fc["tta_seq"]), "tta_kind": dict(fc["tta_kind"]), "tta_total": sum(fc["tta_seq"].values()),
                "respelled": len(fc["multi"]), "respelled_list": respelled_list(fc, s),
                "old_forms": dict(of), "reph_candidates": reph_candidates(d[s]) if (metas[s].get("date") or "9")[:4] < "1950" else None,
                "other_scripts": other_scripts(d[s], s, r), "tables": {"blocks": tb[0], "cells": tb[1]},
                "invented": inv, "merged": merged(d[s], s)}
            tot_nta.update(fc["nta_seq"]); tot_kind.update(fc["nta_kind"]); tot_tta.update(fc["tta_seq"])
            tot_tkind.update(fc["tta_kind"]); tot_old.update(of)
        rr["nta"] = dict(tot_nta); rr["nta_kind"] = dict(tot_kind); rr["nta_total"] = sum(tot_nta.values())
        rr["tta"] = dict(tot_tta); rr["tta_kind"] = dict(tot_tkind); rr["tta_total"] = sum(tot_tta.values())
        rr["old_forms"] = dict(tot_old)
        rr["respelled"] = sum(b["respelled"] for b in rr["by_book"].values())
        rr["other_script_chars"] = sum(o["n"] for b in rr["by_book"].values() for o in b["other_scripts"])
        rr["other_script_pages"] = len({(s, o["page"]) for s, b in rr["by_book"].items() for o in b["other_scripts"]})
        out["runs"].append(rr)

    # Gpura's text as a third reading (only books whose Gpura text is in the repository)
    out["gpura_text"] = {}
    for s, pages in gpura.items():
        fc = count_forms(pages)
        out["gpura_text"][s] = {"pages": len(pages), "nta_kind": dict(fc["nta_kind"]), "nta": dict(fc["nta_seq"]),
                                "tta_kind": dict(fc["tta_kind"]), "respelled": len(fc["multi"]),
                                "old_forms": dict(old_forms(pages))}

    # NTA: every sequence, with its code points and the sheet column it is in
    allseq = sorted({q for r in out["runs"] for q in r["nta"]} | {q for g in out["gpura_text"].values() for q in g["nta"]},
                    key=lambda q: (NTA_KIND_ORDER.index(nta_kind(NTA.fullmatch(q))), q))
    out["nta_sequences"] = [{"seq": q, "cps": cps(q), "names": names(q), "kind": nta_kind(NTA.fullmatch(q)),
                             "sheet": "side-by-side" if q in SHEET_NTA["side"] else "stacked" if q in SHEET_NTA["stacked"] else None}
                            for q in allseq]
    tseq = sorted({q for r in out["runs"] for q in r["tta"]}, key=lambda q: (TTA_KIND_ORDER.index(tta_kind(TTA.fullmatch(q))), q))
    out["tta_sequences"] = [{"seq": q, "cps": cps(q), "names": names(q), "kind": tta_kind(TTA.fullmatch(q)),
                             "sheet": "side-by-side" if q in SHEET_TTA["side"] else "stacked" if q in SHEET_TTA["stacked"] else None}
                            for q in tseq]
    for r in out["runs"]:
        r["nta_in_sheet"] = sum(n for q, n in r["nta"].items() if q in SHEET_NTA["side"] + SHEET_NTA["stacked"])
        r["nta_not_in_sheet"] = r["nta_total"] - r["nta_in_sheet"]

    # The document's Newton table, recounted: exact words, by -nte form
    NEWTON = "1957-sir-isaac-newton"
    nt = []
    for word, doc_counts in DOC_NEWTON_TABLE.items():
        row = {"word": word, "roman": GLOSS[word][0], "gloss": GLOSS[word][1], "doc": doc_counts}
        stem = word[:-len("ന്റെ")]
        for r in runs:
            sp = per.get((r["id"], NEWTON), {"spell": {}})["spell"].get(key(word), Counter())
            row[r["id"]] = [sp.get(stem + f, 0) for f in DOC_NEWTON_TABLE_FORMS]
            row[r["id"] + "_other"] = {w: n for w, n in sp.items() if w not in [stem + f for f in DOC_NEWTON_TABLE_FORMS]}
        nt.append(row)
    out["newton_table"] = {"forms": [{"seq": f, "cps": cps(f)} for f in DOC_NEWTON_TABLE_FORMS], "rows": nt}

    # Leibniz and the Thozhilali words
    def word_counts(slug, test):
        res = {}
        for r in runs:
            c = Counter()
            for canvas, p in data_runs[r["id"]].get(slug, {}).items():
                for w, _, _ in words_of(p):
                    if test(w):
                        c[w] += 1
            res[r["id"]] = [{"word": w, "n": n, "cps": cps(w)} for w, n in c.most_common()]
        return res
    out["leibniz"] = {"exact": word_counts(NEWTON, lambda w: w in ("ലിബ്നിററ്സ്", "ലിബ്നിറ്റ്സ്")),
                      "all": word_counts(NEWTON, lambda w: re.match("ല[ിീ]ബ്നി", w) is not None)}
    THOZ = "1965-01-jan-19-thozhilali"
    out["thozhilali"] = {"words": word_counts(THOZ, lambda w: key(w).startswith(("സിറ്റി", "കമ്മറ്റി"))),
                         "item_date": metas.get(THOZ, {}).get("date"), "doc_page": "18 May 1965",
                         "in_corpus": any("1965-05-may-18" in s for s in slugs)}

    # Examples. Status "confirmed" only where the document says the case was checked against the scan.
    ex = []
    gl = lambda key_: (lambda w: key(w) == key_)
    for canvas in (13, 14, 16):
        ex += example_words(runs, data_runs, NEWTON, canvas, gl("തന്റെ"), metas[NEWTON],
                            {"text": "തൻെറ", "cps": cps("തൻെറ"), "names": names("തൻെറ")}, "confirmed", "nta",
                            f"Newton p. {canvas}: തന്റെ (thante, his)",
                            doc_output={13: "തൻ്റെ", 14: "തൻറെ", 16: "തന്റെ"}[canvas])
    for canvas in (100, 11, 39):
        ex += example_words(runs, data_runs, NEWTON, canvas, gl("ന്യൂട്ടന്റെ"), metas[NEWTON],
                            {"text": "ന്യൂട്ടൻെറ", "cps": cps("ന്യൂട്ടൻെറ"), "names": names("ന്യൂട്ടൻെറ")}, "confirmed", "nta",
                            f"Newton p. {canvas}: ന്യൂട്ടന്റെ (nyuuTTante, Newton's)", doc_output="ന്യൂട്ടന്റെ")
    # TTA: the first page on which each spelling of Leibniz's name appears (run 1), both runs shown
    seen = set()
    for r in runs[:1]:
        for o in out["leibniz"]["exact"][r["id"]]:
            for canvas in sorted(data_runs[r["id"]][NEWTON]):
                if o["word"] in seen:
                    break
                if any(w == o["word"] for w, _, _ in words_of(data_runs[r["id"]][NEWTON][canvas])):
                    seen.add(o["word"])
                    ex += example_words(runs, data_runs, NEWTON, canvas, lambda w: key(w) == "ലിബ്നിറ്റ്സ്", metas[NEWTON],
                                        {"text": "printed shape to confirm", "cps": "", "names": ""}, "suspected", "tta",
                                        f"Newton p. {canvas}: ലിബ്നിറ്റ്സ് (Leibniz)")
    BALA = "1903-balavyakaranam-glp"
    ex += example_words(runs, data_runs, BALA, 8, REPH_WORDS["apurna"].match, metas[BALA],
                        {"text": "അപൂൎണ്ണക്രിയ", "cps": cps("അപൂൎണ്ണ"), "names": names("ൎണ")}, "confirmed", "reph",
                        "Balavyakaranam p. 8 (contents): അപൂൎണ്ണക്രിയ")
    ex += example_words(runs, data_runs, BALA, 50, REPH_WORDS["chaturthi"].match, metas[BALA],
                        {"text": "ചതുൎത്ഥി", "cps": cps("ചതുൎത്ഥി"), "names": names("ൎത")}, "confirmed", "reph",
                        "Balavyakaranam p. 50: ചതുൎത്ഥി")
    ex += example_words(runs, data_runs, BALA, 50, REPH_WORDS["artha"].match, metas[BALA],
                        {"text": "അൎത്ഥ…", "cps": cps("അൎത്ഥ"), "names": names("അൎത")}, "confirmed", "reph_dropped",
                        "Balavyakaranam p. 50, line 1, third word: the reph is dropped",
                        note="The document gives this word as അൎത്ഥമാക്കുന്ന (with ക്ക); both runs end it ‑മാകുന്ന (one ക).")
    ex += example_words(runs, data_runs, BALA, 50, REPH_WORDS["arthatte"].match, metas[BALA],
                        {"text": "to confirm", "cps": "", "names": ""}, "suspected", "reph_dropped",
                        "Balavyakaranam p. 50: അത്ഥത്തെ, a second word on the page with no reph")
    # wrong script: every page with characters of another Indic script, in any run (one example per page and line)
    seen_boxes = []
    for r in runs:
        for slug in sorted(data_runs[r["id"]]):
            for o in other_scripts(data_runs[r["id"]][slug], slug):
                canvas = o["page"]
                l = find_line(slug, canvas, o["text"]) if letters(o["text"]) > len(o["chars"]) + 3 else None
                box = l["bbox"] if l else o["box"]
                if any(sb[0] == slug and sb[1] == canvas and overlaps(sb[2], box) for sb in seen_boxes):
                    continue
                seen_boxes.append((slug, canvas, box))
                is_digit = all(unicodedata.category(c) == "Nd" for c in o["chars"])

                def pick(pp, b=o["box"], t0=o["text"]):
                    near = [(t, i) for t, i in pp["lines"] if pp["blocks"] and overlaps(box_of(pp["blocks"][i]), b)]
                    hit = [t for t, _ in near if OTHER_INDIC.search(t)]
                    if not hit and near:
                        hit = [max(near, key=lambda ti: difflib.SequenceMatcher(None, t0, ti[0]).ratio())[0]]
                    return [{"word": t, "cps": cps("".join(OTHER_INDIC.findall(t))), "line": t} for t in hit[:3]]
                e = example_region(runs, data_runs, slug, canvas, metas[slug], box if l else expand(box, 30), pick,
                                   {"text": "the digits as printed (Western or Malayalam)" if is_digit else "to confirm",
                                    "cps": "", "names": ""},
                                   "confirmed" if (slug, canvas) == (NEWTON, 13) else "suspected", "script",
                                   f"{SHORT.get(slug, slug)} p. {canvas}: {', '.join(o['scripts'])} characters")
                if l:
                    e["line_id"], e["corpus"], e["crop_of"] = l["id"], reader(slug, l["id"]), "line"
                    e["crop"] = crop(slug, metas[slug], canvas, l["bbox"], space_width(slug, canvas, data_runs))
                ex.append(e)
    # invented text below the last printed line (the document's three pages) and Newton p158
    for canvas in (37, 126, 135):
        cl = corpus_lines(NEWTON, canvas)
        d = corpus_page(NEWTON, canvas)
        bottom = max(l["bbox"][1] + l["bbox"][3] for l in cl)
        box = [0, bottom + 10, d["width"], d["height"] - bottom - 10]
        ex.append(example_region(runs, data_runs, NEWTON, canvas, metas[NEWTON], box,
                                 lambda pp, bt=bottom, H=d["height"]: [{"word": t, "cps": "", "line": t} for t, i in pp["lines"]
                                                                       if pp["blocks"][i]["coordinates"]["y1"] > bt + 0.01 * H],
                                 {"text": "no text", "cps": "", "names": ""}, "confirmed", "invented",
                                 f"Newton p. {canvas} (printed {d.get('printed_page')}): below the last printed line"))
    d = corpus_page(NEWTON, 158)
    ex.append(example_region(runs, data_runs, NEWTON, 158, metas[NEWTON], [0, 0, d["width"], d["height"]],
                             lambda pp: [{"word": t, "cps": "", "line": t} for t, i in pp["lines"]],
                             {"text": "to confirm: the corpus found no printed line on this page", "cps": "", "names": ""},
                             "suspected", "invented", "Newton p. 158: a page with no printed line found"))
    # modernised conjunct candidates (the document's own example is not in either run)
    SATH = "1951-10-oct-03-sathyadeepam"
    ex += example_words(runs, data_runs, SATH, 8, lambda w: "ന്ധ്ര" in w, metas[SATH],
                        {"text": "to confirm", "cps": "", "names": ""}, "suspected", "conjunct",
                        "Sathyadeepam p. 8: ന്ധ്ര")
    # TTA in the Thozhilali issue that is in the corpus (19 January 1965)
    for canvas in sorted({c for r in runs for c in data_runs[r["id"]].get(THOZ, {})}):
        ex += example_words(runs, data_runs, THOZ, canvas, lambda w: key(w).startswith(("സിറ്റി", "കമ്മറ്റി")), metas[THOZ],
                            {"text": "printed shape to confirm", "cps": "", "names": ""}, "suspected", "tta",
                            f"Thozhilali, 19 January 1965, p. {canvas}")
    # repetition, descriptions and merged lines: the largest cases in each run
    for r in runs:
        bb = per_book(out, r["id"])
        allrep = sorted(((x, s) for s, b in bb.items() for x in b["invented"]["repeated"]), key=lambda xs: -xs[0]["n"])
        for x, s in allrep[:2]:
            ex.append(example_region(runs, data_runs, s, x["page"], metas[s], x["box"],
                                     lambda pp, t=x["text"]: [{"word": f"{sum(1 for y, _ in pp['lines'] if y[:80] == t)} × " + t,
                                                               "cps": "", "line": t}],
                                     {"text": "each printed line once", "cps": "", "names": ""}, "suspected", "invented",
                                     f"{SHORT.get(s, s)} p. {x['page']}: one line returned {x['n']} times"))
        desc = [(x, s) for s, b in bb.items() for x in b["invented"]["describes"]]
        if desc:
            x, s = desc[0]
            ex.append(example_region(runs, data_runs, s, x["page"], metas[s], x["box"],
                                     lambda pp, b=x["box"]: [{"word": t, "cps": "", "line": t} for t, i in pp["lines"]
                                                             if DESCRIBES.search(t) and overlaps(box_of(pp["blocks"][i]), b)],
                                     {"text": "no text (or the printed text, if any)", "cps": "", "names": ""}, "suspected",
                                     "invented", f"{SHORT.get(s, s)} p. {x['page']}: a description in a {x['tag']} block"))
        mg = [(x, s) for s, b in bb.items() for x in b["merged"]]
        for x, s in mg[:1]:
            ex.append(example_region(runs, data_runs, s, x["page"], metas[s], x["box"],
                                     lambda pp, b=x["box"]: [{"word": t, "cps": "", "line": t} for t, i in pp["lines"]
                                                             if box_of(pp["blocks"][i]) == b] or
                                                            [{"word": t, "cps": "", "line": t} for t, i in pp["lines"]
                                                             if overlaps(box_of(pp["blocks"][i]), b)][:x["corpus_lines"]],
                                     {"text": f"{x['corpus_lines']} lines, as printed", "cps": "", "names": ""}, "suspected",
                                     "merged", f"{SHORT.get(s, s)} p. {x['page']}: a block over {x['corpus_lines']} printed lines "
                                               f"returned as {x['sarvam_lines']}"))
    # S-03b: words that look as if a dot reph (or ർ) was left out, by book and run; up to DROPPED_EXAMPLES examples
    skip = {s for d in data_runs.values() for s in d}
    other = other_vocab(skip)
    dr = {"about": "Words that look as if a dot reph (or ർ) was left out: see dropped_reph() in the script. "
                   "Every occurrence is suspected; none has been checked against the scan.",
          "other_books_words": sum(other.values()), "runs": {}}
    for r in runs:
        d = data_runs[r["id"]]
        runv = Counter(akey(w) for s in d for p in d[s].values() for w, _, _ in words_of(p))
        by = {}
        for s in sorted(d):
            occ = dropped_reph(r, d[s], s, other, runv)
            by[s] = {"pages": len(d[s]), "n": len(occ), "words": len({o["word"] for o in occ}),
                     "corpus": sum("corpus" in o["how"] for o in occ),
                     "tesseract": sum("tesseract" in o["how"] for o in occ),
                     "both": sum(len(o["how"]) == 2 for o in occ),
                     "pages_with": len({o["page"] for o in occ}), "occurrences": occ}
        dr["runs"][r["id"]] = by
    out["dropped_reph"] = dr
    # examples: corpus-run occurrences on a corpus line, both checks first, one word once, books in turn
    pool = defaultdict(list)
    for s, b in dr["runs"].get(CORPUS_RUN, {}).items():
        for o in sorted(b["occurrences"], key=lambda o: (-len(o["how"]), -(o["other"] + o["in_run"]), o["page"])):
            if o["link"]["kind"] == "line":
                pool[s].append(o)
    picked, used = [], set()
    while len(picked) < DROPPED_EXAMPLES and any(pool.values()):
        for s in sorted(pool):
            while pool[s] and akey(pool[s][0]["word"]) in used:
                pool[s].pop(0)
            if pool[s] and len(picked) < DROPPED_EXAMPLES:
                o = pool[s].pop(0)
                used.add(akey(o["word"]))
                picked.append((s, o))
    for s, o in sorted(picked, key=lambda so: (so[0], so[1]["page"])):
        cand = o["with_r"]
        for e in example_words(runs, data_runs, s, o["page"], lambda w, ww=o["word"]: w == ww, metas[s],
                               {"text": "to confirm on the scan", "cps": "", "names": ""}, "suspected", "reph_dropped",
                               f"{SHORT.get(s, s)} p. {o['page']}: {o['word']}",
                               note=f"Found by the {' and '.join(o['how'])} check{'s' if len(o['how']) > 1 else ''}. "
                                    f"With ർ put in: {cand}, found " + " and ".join(
                                        x for x in (f"{times(o['other'])} in other books of the corpus" if o["other"] else "",
                                                    f"{times(o['in_run'])} elsewhere in this run" if o["in_run"] else "") if x)
                                    + "."
                                    + (f" Tesseract read the line as: {o['tesseract']}" if "tesseract" in o["how"] else "")):
            if e["line_id"] == o["link"].get("line_id"):
                e["dropped"] = {"how": o["how"], "with_r": cand}
                ex.append(e)
    # the same case can come from both runs: keep the first
    uniq, seen_ex = [], set()
    for e in ex:
        k = (e["section"], e["book"], e["page"], e["line_id"] or (e["crop"] or {}).get("url") or e["title"])
        if k not in seen_ex:
            seen_ex.add(k)
            uniq.append(e)
    ex = uniq
    for i, e in enumerate(ex, 1):
        e["id"] = f"ex{i:02d}"
    out["examples"] = ex

    # Layout: export coverage, tables, unplaced lines, pages with no line found
    lay = {"coverage": [], "unplaced": [], "nolines": []}
    for r in runs:
        for s, n in sorted(r_pages(data_runs, r["id"]).items()):
            m = metas[s]
            pm = (m.get("sarvam_export") or {}).get("page_map") if r["prefix"] == "sarvam_export_" else None
            canv = sorted(data_runs[r["id"]][s])
            lay["coverage"].append({"run": r["id"], "book": s, "pages": n, "pages_total": m.get("pages_total"),
                                    "first_canvas": canv[0], "last_canvas": canv[-1],
                                    "export_page_1_canvas": pm.get("1") if pm else None})
    for s in slugs:
        if not data_runs.get("run2", {}).get(s):
            continue
        pl = un = 0
        for canvas in data_runs["run2"][s]:
            d = corpus_page(s, canvas)
            if not d:
                continue
            for l in corpus_lines(s, canvas):
                for src in (l, l.get("alt") or {}):
                    if src.get("source") == "sarvam" and src.get("archive_line"):
                        pl += 1
            un += sum(1 for u in d.get("unplaced", []) if u.get("source") == "sarvam")
        lay["unplaced"].append({"book": s, "placed": pl, "unplaced": un})
        # every encoded page of the book on which the corpus found no printed line (the reader shows no text there)
        for f in sorted((REPO / "items" / s / "ocr").glob("p[0-9][0-9][0-9].lines.json")):
            canvas = int(f.name[1:4])
            if corpus_lines(s, canvas):
                continue
            d = corpus_page(s, canvas)
            p2 = data_runs["run2"][s].get(canvas)
            lay["nolines"].append({"book": s, "page": canvas, "export_page": p2 is not None,
                                   "sarvam_lines": len(p2["lines"]) if p2 else 0,
                                   "unplaced": sum(1 for u in d.get("unplaced", []) if u.get("source") == "sarvam")})
    out["layout"] = lay

    # P2: what the output carries today. Line coordinates: every text block of every page carries its lines (or
    # words) with coordinates of their own; "line_box_blocks" says how far a run gets.
    lb = {r["id"]: (sum(p["text_blocks"] for d in [data_runs[r["id"]]] for s in d for p in d[s].values()),
                    sum(p["line_box_blocks"] for d in [data_runs[r["id"]]] for s in d for p in d[s].values()))
          for r in out["runs"]}
    out["p2"] = {r["id"]: {"fields": r["fields"],
                           "line_coordinates": lb[r["id"]][0] > 0 and lb[r["id"]][1] == lb[r["id"]][0],
                           "text_blocks": lb[r["id"]][0], "line_box_blocks": lb[r["id"]][1],
                           "block_confidence": "confidence" in r["fields"]["block"],
                           "model_version": any(re.search("model|version", k) for k in
                                                r["fields"]["top"] + r["fields"]["page"] + r["fields"]["block"]),
                           "normalised_field": any(re.search("normal|diplomatic|original", k) for k in
                                                   r["fields"]["top"] + r["fields"]["page"] + r["fields"]["block"])}
                 for r in out["runs"]}

    # Pass criteria (the document's section 6), scored per run on a fixed inventory: the corpus lines that carry the
    # checked words. A run that leaves out a page, a line or the word on it fails that item (it is counted as missing).
    passes = []
    for r in out["runs"]:
        rid = r["id"]
        d = data_runs[rid]

        def score(inventory, has_target):
            ok, missing = 0, []
            for slug, canvas, line_id, match in inventory:
                p = d.get(slug, {}).get(canvas)
                words = [w for w, t, _ in (words_of(p) if p else [])
                         if match(w) and (find_line(slug, canvas, t) or {}).get("id") == line_id]
                if not words:
                    missing.append(line_id)
                elif all(has_target(w) for w in words):
                    ok += 1
            return ok, missing
        ok, miss = score(NTA_CHECKED, lambda w: "ൻെറ" in w)
        rp, rmiss = score(REPH_CHECKED, lambda w: "\u0D4E" in w)
        nw = r["by_book"].get(NEWTON, {})
        below3 = [x for x in nw.get("invented", {}).get("below", []) if x["page"] in BLANK_BELOW]
        absent = [c for c in BLANK_BELOW if c not in d.get(NEWTON, {})]
        passes.append({"run": rid, "rows": [
            {"id": "sheet", "measure": f"{ok} of {len(NTA_CHECKED)}" + (f" ({len(miss)} not found)" if miss else ""),
             "ok": ok == len(NTA_CHECKED), "missing": miss,
             "detail": "lines on Newton pp. 11, 13, 14, 16, 39 and 100 whose checked word is returned as ൻെറ"},
            {"id": "one_spelling", "measure": str(r["respelled"]), "ok": r["respelled"] == 0,
             "detail": "words spelled two or more ways in one book (NTA/TTA only), all books",
             "by_book": {s: b["respelled"] for s, b in r["by_book"].items()}},
            {"id": "reph", "measure": f"{rp} of {len(REPH_CHECKED)}" + (f" ({len(rmiss)} not found)" if rmiss else ""),
             "ok": rp == len(REPH_CHECKED), "missing": rmiss,
             "detail": "checked lines of Balavyakaranam (pp. 8 and 50) whose reph word is returned with U+0D4E",
             "u0d4e_total": r["old_forms"].get("dot reph ൎ (0D4E)", 0)},
            {"id": "script", "measure": str(r["other_script_chars"]), "ok": r["other_script_chars"] == 0,
             "detail": f"characters from other Indic scripts, on {r['other_script_pages']} pages"},
            {"id": "blank", "measure": f"{sum(x['lines'] for x in below3)} lines" + (f" ({len(absent)} pages not in the run)" if absent else ""),
             "ok": not below3 and not absent, "missing": absent,
             "detail": "lines returned below the last printed line on Newton pp. 37, 126 and 135",
             "pages": sorted({x['page'] for x in below3})}]})
        rows = passes[-1]["rows"]
        dk, dmiss = score(DROPPED_CHECKED, lambda w: REPH_LIKE.search(w) is not None)
        drn = sum(b["n"] for b in out["dropped_reph"]["runs"][rid].values())
        rows.append({"id": "dropped", "measure": f"{dk} of {len(DROPPED_CHECKED)}; {drn} suspected",
                     "ok": dk == len(DROPPED_CHECKED) and drn == 0, "missing": dmiss,
                     "detail": "the checked word on Balavyakaranam p. 50 line 1 returned with a reph; words flagged by "
                               "the two dropped-reph checks, all books"})
        rep = {(s, x["page"]) for s, b in r["by_book"].items() for x in b["invented"]["repeated"]}
        rows.append({"id": "repeated", "measure": str(len(rep)), "ok": not rep,
                     "detail": f"pages with one line returned {REPEAT_MIN} or more times, all books"})
        # one form per word: exactly one spelling of the four -nte forms or of any other spelling (row[rid + "_other"]);
        # a word the run leaves out (no spelling at all) counts against it too
        nts = out["newton_table"]["rows"]
        bad = [row["word"] for row in nts
               if sum(1 for n in row[rid] if n) + sum(1 for n in row[rid + "_other"].values() if n) != 1]
        rows.append({"id": "stable", "measure": f"{len(bad)} of {len(nts)}", "ok": not bad, "words": bad,
                     "detail": "Newton table words not returned in exactly one form (more than one, or missing)"})
        mg = sum(len(b["merged"]) for b in r["by_book"].values())
        rows.append({"id": "merged", "measure": str(mg), "ok": mg == 0,
                     "detail": "paragraph blocks with at most half as many lines as the corpus found under them"})
        pp = out["p2"][rid]
        rows.append({"id": "lines", "measure": f"{pp['line_box_blocks']:,} of {pp['text_blocks']:,}",
                     "ok": pp["line_coordinates"],
                     "detail": "text blocks whose lines (or words) carry coordinates of their own"})
    out["pass"] = passes

    # Rates per page and what they mean at Gpura's scale (a straight-line extrapolation)
    for r in out["runs"]:
        pg = r["pages"] or 1
        r["per_page"] = {"nta": round(r["nta_total"] / pg, 2), "nta_not_in_sheet": round(r["nta_not_in_sheet"] / pg, 2),
                         "tta": round(r["tta_total"] / pg, 2)}
        r["at_scale"] = {k: round(v * PAGES_GPURA, -3) for k, v in
                         {"nta": r["nta_total"] / pg, "nta_not_in_sheet": r["nta_not_in_sheet"] / pg,
                          "tta": r["tta_total"] / pg, "other_script_pages": r["other_script_pages"] / pg}.items()}

    # One flat set of figures per run, for the page's prose and for the suggested changes to the document
    out["summary"] = {}
    for r in out["runs"]:
        bb = r["by_book"]
        nw = bb.get(NEWTON, {})
        inv = lambda k: [x for b in bb.values() for x in b["invented"][k]]
        rep = inv("repeated")
        pre1950 = {s: b["reph_candidates"] for s, b in bb.items() if b["reph_candidates"] is not None}
        nolines = [x for x in out["layout"]["nolines"]] if r["id"] == "run2" else []
        sm = {
            "pages": r["pages"], "books": len(r["books"]), "created_first": (r["created"] or [None])[0], "created_last": (r["created"] or [None, None])[1],
            "nta": r["nta_total"], "nta_not_in_sheet": r["nta_not_in_sheet"], "nta_in_sheet": r["nta_in_sheet"],
            **{"nta_kind_" + re.sub(r"\W+", "_", k).strip("_").lower(): r["nta_kind"].get(k, 0) for k in NTA_KIND_ORDER},
            "nta_seq_chillu_e_rra": r["nta"].get("ൻെറ", 0), "nta_seq_chillu_rra_e": r["nta"].get("ൻറെ", 0),
            "nta_seq_na_virama_rra_all": r["nta_kind"].get("NA, virama, RRA", 0),
            "nta_kinds_used": sum(1 for k in NTA_KIND_ORDER if r["nta_kind"].get(k)),
            "tta": r["tta_total"], **{"tta_kind_" + re.sub(r"\W+", "_", k).strip("_").lower(): r["tta_kind"].get(k, 0)
                                      for k in TTA_KIND_ORDER},
            "respelled": r["respelled"], "respelled_newton": nw.get("respelled"),
            "respelled_max_ways": max((len(x["spellings"]) for b in bb.values() for x in b["respelled_list"]), default=0),
            "respelled_max_ways_newton": max((len(x["spellings"]) for x in nw.get("respelled_list", [])), default=0),
            "u0d4e": r["old_forms"].get("dot reph ൎ (0D4E)", 0),
            "reph_candidates_pre1950": sum(x["n"] for v in pre1950.values() for x in v),
            "reph_candidate_words_pre1950": len({x["word"] for v in pre1950.values() for x in v}),   # each word once
            "pre1950_books": len(pre1950),
            "other_script_chars": r["other_script_chars"], "other_script_pages": r["other_script_pages"],
            "other_scripts": sorted({sc for b in bb.values() for o in b["other_scripts"] for sc in o["scripts"]}),
            "below_pages": len({(s, x["page"]) for s, b in bb.items() for x in b["invented"]["below"]}),
            "below_lines": sum(x["lines"] for x in inv("below")),
            "below_lines_newton3": sum(x["lines"] for x in nw.get("invented", {}).get("below", []) if x["page"] in (37, 126, 135)),
            "unclear_lines": sum(x["n"] for x in inv("unclear")),
            "newton_p158_lines": len(data_runs[r["id"]].get(NEWTON, {}).get(158, {}).get("lines", [])),
            "newton_p158_unclear": sum(x["n"] for x in nw.get("invented", {}).get("unclear", []) if x["page"] == 158),
            "repeated_pages": len({(s, x["page"]) for s, b in bb.items() for x in b["invented"]["repeated"]}),
            "repeated_lines": sum(x["n"] for x in rep), "repeated_max": max((x["n"] for x in rep), default=0),
            "describes": len(inv("describes")), "image_blocks_with_text": r["image_blocks"]["with_text"],
            "image_blocks_describing": r["image_blocks"]["describing"],
            "merged_blocks": sum(len(b["merged"]) for b in bb.values()),
            "table_blocks": sum(b["tables"]["blocks"] for b in bb.values()),
            "table_cells": sum(b["tables"]["cells"] for b in bb.values()),
            "samvruthokaram": r["old_forms"].get("samvruthokaram ു്", 0), "au_old": r["old_forms"].get("old AU sign ൌ (0D4C)", 0),
            "au_length": r["old_forms"].get("AU length mark ൗ (0D57)", 0),
            "chillu_atomic": r["old_forms"].get("atomic chillus (0D7A-0D7F)", 0),
            "chillu_zwj": r["old_forms"].get("chillu with ZWJ (്‍)", 0),
            "ndhra": r["old_forms"].get("ന്ധ്ര", 0), "ndhRa": r["old_forms"].get("ന്ധ്റ", 0),
            "not_nfc_lines": r["old_forms"].get("text not in NFC (lines)", 0),
            "at_scale_nta": r["at_scale"]["nta"], "at_scale_nta_not_in_sheet": r["at_scale"]["nta_not_in_sheet"],
            "at_scale_tta": r["at_scale"]["tta"], "at_scale_other_script_pages": r["at_scale"]["other_script_pages"],
            "per_page_nta": r["per_page"]["nta"], "per_page_tta": r["per_page"]["tta"],
        }
        pre_pages = sum(bb[s]["pages"] for s in pre1950)
        sm["pre1950_pages"] = pre_pages
        scale = lambda n, pages: round(n / pages * PAGES_GPURA, -3) if pages else None
        sm["at_scale_reph_candidates"] = scale(sm["reph_candidates_pre1950"], pre_pages)
        sm["at_scale_below_pages"] = scale(sm["below_pages"], r["pages"])
        sm["at_scale_repeated_pages"] = scale(sm["repeated_pages"], r["pages"])
        sm["at_scale_describes"] = scale(sm["describes"], r["pages"])
        if nolines:
            sm["nolines_pages"] = len(nolines)
            sm["nolines_pages_with_text"] = sum(1 for x in nolines if x["sarvam_lines"])
            sm["nolines_unplaced"] = sum(x["unplaced"] for x in nolines)
            sm["nolines_pachumoothath"] = sum(1 for x in nolines if x["book"] == "1877-kerala-bhashavyakaranam-glp")
            sm["nolines_pachumoothath_with_text"] = sum(1 for x in nolines if x["book"] == "1877-kerala-bhashavyakaranam-glp"
                                                        and x["sarvam_lines"])
        out["summary"][r["id"]] = sm
    nt = out["newton_table"]["rows"]
    out["summary"]["newton_table"] = {
        "doc_equals": [r["id"] for r in runs if all(row[r["id"]] == row["doc"] for row in nt)],
        "same_totals": [r["id"] for r in runs if all(sum(row[r["id"]]) == sum(row["doc"]) for row in nt)],
        "rows_changed": {r["id"]: sum(1 for row in nt if row[r["id"]] != row["doc"]) for r in runs}}
    out["summary"]["examples"] = len(ex)
    out["summary"]["examples_confirmed"] = sum(e["status"] == "confirmed" for e in ex)
    out["summary"]["examples_suspected"] = sum(e["status"] == "suspected" for e in ex)

    # Evidence for the counts of a spelling: for the corpus run, an exact-spelling search of the corpus text (and how
    # many lines it finds there); for the other runs, the pages where the string occurs in the stored .txt files.
    def evidence(q, book=None):
        e = {"q": q, "cps": cps(q), "book": book, "runs": {}}
        for r in runs:
            d = data_runs[r["id"]]
            slugs = [book] if book else sorted(d)
            if r["prefix"] == CORPUS_PREFIX:
                n_all, n_sarvam = exact_lines(q, slugs)
                e["runs"][r["id"]] = {"search": search_url(q, slugs), "search_lines": n_all, "search_lines_sarvam": n_sarvam}
                if not n_sarvam:                       # the search finds no line of Sarvam's: where it first occurs
                    first = next(((s, canvas, li) for s in slugs for canvas in sorted(d.get(s, {}))
                                  for li, (t, _) in enumerate(d[s][canvas]["lines"]) if q in t), None)
                    if first:
                        s, canvas, li = first
                        e["runs"][r["id"]]["first"] = {"book": s, "page": canvas,
                                                       **out_link(r, s, canvas, d[s][canvas], li)}
                continue
            where = []
            for s in slugs:
                for canvas in sorted(d.get(s, {})):
                    p = d[s][canvas]
                    hits = [(li, t.count(q)) for li, (t, _) in enumerate(p["lines"]) if q in t]
                    if hits:
                        where.append({"book": s, "page": canvas, "n": sum(n for _, n in hits),
                                      "href": out_link(r, s, canvas, p, hits[0][0])["href"]})
            e["runs"][r["id"]] = {"where": where, "n": sum(w["n"] for w in where)}
        return e
    reg = {}

    def register(q, book=None):
        reg.setdefault(f"{q}|{book or ''}", evidence(q, book))
    for q in [x["seq"] for x in out["nta_sequences"]] + [x["seq"] for x in out["tta_sequences"]]:
        register(q)
    for q in ("ന്റ", "ൻ്റ", "ൻറ", "ററ", "റ്റ", "ൻെറ", "ൻറെ", "ന്റെ", "ൻ്റെ", "ൎ", "ു്", "ൌ", "ൗ", "ന്ധ്ര", "ന്ധ്റ"):
        register(q)
    for row in out["newton_table"]["rows"]:
        stem = row["word"][:-len("ന്റെ")]
        for f in DOC_NEWTON_TABLE_FORMS:
            register(stem + f, NEWTON)
    for L in out["leibniz"]["all"].values():
        for o in L:
            register(o["word"], NEWTON)
    for L in out["thozhilali"]["words"].values():
        for o in L:
            register(o["word"], THOZ)
    for r in out["runs"]:                       # each spelling of a word spelled more than one way, in its book
        for s, b in r["by_book"].items():
            for x in b["respelled_list"]:
                for y in x["spellings"]:
                    if r["prefix"] == CORPUS_PREFIX:
                        register(y["word"], s)
            if b["reph_candidates"]:
                for x in b["reph_candidates"][:REPH_WORDS_SHOWN]:
                    if r["prefix"] == CORPUS_PREFIX:
                        register(x["word"], s)
    for s, b in out["dropped_reph"]["runs"].get(CORPUS_RUN, {}).items():
        for w in sorted({o["word"] for o in b["occurrences"]}):
            register(w, s)
    out["evidence"] = reg
    # first-occurrence links for the other runs' spellings in the respelled lists (no search covers those runs)
    for r in out["runs"]:
        if r["prefix"] == CORPUS_PREFIX:
            continue
        d = data_runs[r["id"]]
        for s, b in r["by_book"].items():
            for x in b["respelled_list"]:
                for y in x["spellings"]:
                    p = d[s][y["page"]]
                    li = next(li for li, (t, _) in enumerate(p["lines"]) if y["word"] in WORD.findall(t))
                    y["href"] = out_link(r, s, y["page"], p, li)["href"]
    # data/sarvam-nte.json (every -nte ending of the corpus run, with its line), as the page quotes it
    nf = REPO / "data" / "sarvam-nte.json"
    if nf.exists():
        n = read_json(nf)
        out["nte_file"] = {"file": "data/sarvam-nte.json", "books": n["books"], "total": n["total"],
                           "with_line": n["with_line"], "without_line": n["without_line"], "by_form": n["by_form"]}

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for r in out["runs"]:
        print(f"  {r['id']}: {r['pages']} pages in {len(r['books'])} books; NTA {r['nta_total']} "
              f"({r['nta_not_in_sheet']} not in the sheet); TTA {r['tta_total']}; respelled words {r['respelled']}; "
              f"other-script characters {r['other_script_chars']}")
    print(f"  {len(ex)} examples ({sum(e['status'] == 'confirmed' for e in ex)} confirmed) -> {a.out}")
    if not a.no_page:                               # the page itself, from the data just written
        from sarvam_report import render
        page = a.out.parent / "index.html"
        html_text, stats = render(json.loads(a.out.read_text(encoding="utf-8")))
        page.write_text(html_text, encoding="utf-8", newline="\n")
        print(f"  {page.relative_to(REPO) if page.is_relative_to(REPO) else page}: {stats}")


def per_book(out, rid):
    return next(r["by_book"] for r in out["runs"] if r["id"] == rid)


def r_pages(data_runs, rid):
    return {s: len(v) for s, v in data_runs[rid].items()}


def expand(b, px):
    return [b[0] - px, b[1] - px, b[2] + 2 * px, b[3] + 2 * px]


def same_place(a, b):
    """Two boxes (x, y, w, h) that mostly cover each other: the same block read in two runs."""
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy >= 0.5 * min(a[2] * a[3], b[2] * b[3])


def overlaps(a, b):
    return not (a[0] + a[2] < b[0] or b[0] + b[2] < a[0] or a[1] + a[3] < b[1] or b[1] + b[3] < a[1])


if __name__ == "__main__":
    main()
