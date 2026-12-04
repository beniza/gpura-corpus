#!/usr/bin/env python3
"""Every -nte ending in Sarvam's text, with the corpus line it is on: data/sarvam-nte.json.

    python3 pipeline/tools/sarvam_nte.py [item ...]     # default: every item with item.json "sarvam_export"

For the study of how Sarvam Vision spells the Malayalam ending -nte: it writes ന്റെ, ൻറെ or ൻ്റെ (the scans print
ൻെറ). Reads only files in the repository: ocr/sarvam_NNNN.json (an export converted by pipeline/fetch/sarvam_export.py)
(ocr/sarvam_export_NNNN.json) and ocr/pNNN.lines.json. One record per occurrence, in page and reading order:
  book, page (viewer page), line_id, word_original (the word as Sarvam wrote it), word_published (the word in the
  corpus's main text of that line), form (which of FORMS Sarvam wrote), ending (true: the form ends the word, as in
  തന്റെ; false: more follows, as in തന്റെയും), reading ("main": Sarvam's text is the line's main text; "alt": its
  second reading), url (the line in the corpus reader), and for a word with no line, why: "unplaced" (alignment
  placed that line of Sarvam's text on no printed line), "not in the page text" (an image block, whose text the page
  text leaves out) or "page not encoded".
A word is a run of Malayalam letters and signs (with ZWJ/ZWNJ); one record per form in it.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline"))
sys.path.insert(0, str(REPO / "pipeline" / "fetch"))
from common import spelling  # noqa: E402
from sarvam_format import block_lines  # noqa: E402

FORMS = ("ൻെറ", "ന്റെ", "ൻറെ", "ൻ്റെ")
FORM = re.compile("|".join(map(re.escape, FORMS)))
WORD = re.compile(r"[ഀ-ൿ‌‍]+")
READER = "https://beniza.github.io/gpura-corpus/read/?b={item}#{line}"
OUT = REPO / "data" / "sarvam-nte.json"


CHILLU_ZWJ = {"ണ്‍": "ൺ", "ന്‍": "ൻ", "ര്‍": "ർ", "ല്‍": "ൽ", "ള്‍": "ൾ", "ക്‍": "ൿ"}


def _encode(s):
    """pipeline/align/auto_lines.encode for one word (that module needs an item to load)."""
    s = unicodedata.normalize("NFC", s)
    for a, b in CHILLU_ZWJ.items():
        s = s.replace(a, b)
    s = s.replace("ൎ", "ർ").replace("ൻ്റ", "ന്റ").replace("ൻറ", "ന്റ").replace("ററ", "റ്റ")
    return s


def lines_by_source_line(item, canvas):
    """{(source, line number in that text): (line id, "main"|"alt")} of the page's lines.json, or None."""
    f = item / "ocr" / f"p{canvas:03d}.lines.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    out = {}
    for r in d["regions"]:
        for l in r.get("lines", []):
            if l.get("archive_line"):
                out[(l.get("source") or "gpura", l["archive_line"])] = (l["id"], "main", l["text"])
            a = l.get("alt")
            if a and a.get("archive_line"):
                out[(a["source"], a["archive_line"])] = (l["id"], "alt", a["text"])
    return out


def book(item):
    meta = json.loads((item / "item.json").read_text(encoding="utf-8"))
    exact = spelling(meta) == "source"
    recs = []
    for f in sorted((item / "ocr").glob("sarvam_export_[0-9]*.json"), key=lambda f: int(re.sub(r"\D", "", f.stem))):
        res = json.loads(f.read_text(encoding="utf-8"))
        if "export" not in res:
            continue
        canvas = int(re.sub(r"\D", "", f.stem))
        placed = lines_by_source_line(item, canvas)
        n = 0                                       # line number in ocr/sarvam_export_NNNN.txt (to_text's lines)
        for b in sorted(res["pages"][0]["blocks"], key=lambda b: b.get("reading_order", 0)):
            ls = block_lines(b)
            in_text = bool(ls)
            if not in_text:                         # an image block: its text is not in the page text
                ls = [x for x in re.sub(r"<[^>]+>", " ", b.get("text") or "").split("\n") if x.strip()]
            for raw in ls:
                if in_text:
                    n += 1
                hit = placed.get(("sarvam", n)) if in_text and placed is not None else None
                for w in WORD.findall(unicodedata.normalize("NFC", raw)):
                    for m in FORM.finditer(w):
                        pub = None
                        if hit:
                            pub = w if exact or hit[1] == "alt" else _encode(w)
                        recs.append({"book": item.name, "page": canvas, "line_id": hit[0] if hit else None,
                                     "word_original": w, "word_published": pub, "form": m.group(),
                                     "ending": m.end() == len(w), **({"reading": hit[1]} if hit else {}),
                                     "url": READER.format(item=item.name, line=hit[0]) if hit else None,
                                     **({} if hit else {"why_no_line": "page not encoded" if placed is None else
                                                        "unplaced" if in_text else "not in the page text"})})
    return recs


def main():
    names = sys.argv[1:] or sorted(p.parent.name for p in (REPO / "items").glob("*/item.json")
                                   if "sarvam_export" in json.loads(p.read_text(encoding="utf-8")))
    recs = []
    for n in names:
        r = book(REPO / "items" / n)
        recs += r
        placed = sum(1 for x in r if x["line_id"])
        print(f"  {n}: {len(r)} occurrences, {placed} on a line, {len(r) - placed} without")
    by_form = {f: sum(1 for x in recs if x["form"] == f) for f in FORMS}
    placed = sum(1 for x in recs if x["line_id"])
    out = {"about": "Every occurrence of an -nte spelling (" + ", ".join(FORMS) + ") in Sarvam's text (machine-made, "
                    "Sarvam Vision; exports downloaded by hand) for the books listed, with the corpus line it is on. "
                    "Made by pipeline/tools/sarvam_nte.py; fields described there.",
           "books": names, "total": len(recs), "with_line": placed, "without_line": len(recs) - placed,
           "by_form": by_form, "occurrences": recs}
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"  {OUT.relative_to(REPO)}: {len(recs)} occurrences ({placed} on a line); by form {by_form}")


if __name__ == "__main__":
    main()
