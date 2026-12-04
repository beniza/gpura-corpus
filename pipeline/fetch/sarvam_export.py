#!/usr/bin/env python3
"""Sarvam Vision text from an export downloaded by hand -> ocr/sarvam_NNNN.json/.txt, the sarvam stage's format.

    python3 pipeline/fetch/sarvam_export.py EXPORT_DIR items/<slug> --name "Isaac-Newton.zip" [--map MAP.json]

EXPORT_DIR is an unpacked export (metadata/page_NNN.json: page_num, image_width, image_height, created_at, blocks[]).
This makes no request to Sarvam or anywhere else.  For each export page it writes, for the Gpura canvas it shows:
  ocr/sarvam_NNNN.json  {"export": {...}, "pages": [page]}: the page as the sarvam stage stores an API result, with the
                        block coordinates scaled to the scan's pixels (the export's own in "coordinates_export"); the
                        text is not changed in any way
  ocr/sarvam_NNNN.txt   the text in the shape the align stage reads (sarvam_format.to_text)
A sarvam_NNNN.json/.txt made earlier by the API (no "export" key) is kept, renamed to sarvam_api_NNNN.json/.txt.
item.json gets "sarvam_export" (export name, date, page map where export page != canvas) and "text_source": "sarvam",
so the align stage prefers Sarvam's text to Gpura's.

Page map: export page N is canvas N unless MAP.json ({"<export page>": <canvas>, ...}) says otherwise.  Every page's
aspect ratio must agree with its scan's (within 1%), or nothing is written.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sarvam_format import to_text  # noqa: E402


def write(path, text):
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)


def ranges(ns):
    """[1, 2, 3, 7] -> "1-3, 7"."""
    out = []
    for n in sorted(ns):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{x}-{y}" if y > x else f"{x}" for x, y in out)


def scan_size(item, canvas):
    for ext in ("png", "jpg"):
        f = item / "images" / f"p{canvas:03d}.{ext}"
        if f.exists():
            with Image.open(f) as im:
                return im.size
    raise SystemExit(f"no scan for canvas {canvas} in {item / 'images'} (fetch it first)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("export", type=Path, help="unpacked export folder (holds metadata/page_NNN.json)")
    ap.add_argument("item", type=Path, help="item folder, items/<slug>")
    ap.add_argument("--name", required=True, help="the export's file name, as downloaded (recorded in item.json)")
    ap.add_argument("--map", type=Path, help="JSON {export page: canvas} where they differ")
    a = ap.parse_args()
    pmap = {int(k): int(v) for k, v in json.loads(a.map.read_text(encoding="utf-8")).items()} if a.map else {}
    pages = sorted(a.export.glob("metadata/page_*.json"), key=lambda f: int(re.sub(r"\D", "", f.stem)))
    if not pages:
        raise SystemExit(f"no metadata/page_*.json in {a.export}")
    out, dates = [], set()
    for f in pages:
        d = json.loads(f.read_text(encoding="utf-8"))
        n = int(d["page_num"])
        if f.name != f"page_{n:03d}.json":
            raise SystemExit(f"{f.name}: page_num is {n}")
        c = pmap.get(n, n)
        W, H = scan_size(a.item, c)
        sx, sy = W / d["image_width"], H / d["image_height"]
        if abs(sx / sy - 1) > 0.01:
            raise SystemExit(f"export page {n} ({d['image_width']} x {d['image_height']}) does not have the shape of "
                             f"canvas {c} ({W} x {H}): wrong page map?")
        blocks = []
        for b in d["blocks"]:
            k = b.get("coordinates") or {}
            scaled = {x: round(k[x] * (sx if x[0] == "x" else sy)) for x in ("x1", "y1", "x2", "y2") if x in k}
            blocks.append({**b, "coordinates": scaled, "coordinates_export": k})
        dates.add(d.get("created_at", "")[:10])
        page = {"page_num": n, "image_width": W, "image_height": H, "created_at": d.get("created_at"), "blocks": blocks}
        res = {"export": {"name": a.name, "page": n, "created_at": d.get("created_at"),
                          "image_width": d["image_width"], "image_height": d["image_height"],
                          "scale": [round(sx, 6), round(sy, 6)]},
               "pages": [page]}
        out.append((c, res))
    ocr = a.item / "ocr"
    kept = 0
    for c, res in out:
        js, tx = ocr / f"sarvam_{c:04d}.json", ocr / f"sarvam_{c:04d}.txt"
        if js.exists() and "export" not in json.loads(js.read_text(encoding="utf-8")):
            for f, g in ((js, ocr / f"sarvam_api_{c:04d}.json"), (tx, ocr / f"sarvam_api_{c:04d}.txt")):
                if f.exists() and not g.exists():
                    f.replace(g)
                    kept += 1
        write(js, json.dumps(res, ensure_ascii=False) + "\n")
        write(tx, to_text(res))
    itf = a.item / "item.json"
    item = json.loads(itf.read_text(encoding="utf-8"))
    item["text_source"] = "sarvam"
    item["sarvam_export"] = {"name": a.name, "created": ", ".join(sorted(x for x in dates if x)),
                             "pages": len(out), "canvases": ranges(c for c, _ in out),
                             **({"page_map": {str(k): v for k, v in sorted(pmap.items())}} if pmap else {}),
                             **({"api_files_kept": "ocr/sarvam_api_NNNN.json/.txt (an earlier Sarvam API run)"}
                                if kept or any(ocr.glob("sarvam_api_*.json")) else {})}
    write(itf, json.dumps(item, ensure_ascii=False, indent=2) + "\n")
    print(f"  {a.item.name}: {len(out)} pages from {a.name}; {kept} earlier API files renamed sarvam_api_*")


if __name__ == "__main__":
    main()
