"""Shared helpers: the item folder, its item.json and its pages.

Every stage runs with GPURA_ITEM_DIR set (run.py does this).  Item-specific facts
(metadata, IIIF URLs, wording of provenance notes) live in <item>/item.json, never in
the stage scripts.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ["GPURA_ITEM_DIR"]) if os.environ.get("GPURA_ITEM_DIR") else None


def item_dir():
    if ROOT is None:
        raise SystemExit("GPURA_ITEM_DIR is not set (run the stage through run.py)")
    return ROOT


def load_item():
    p = item_dir() / "item.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


ITEM = load_item() if ROOT is not None else {}

# Provenance wording for automatic encodings; a reviewed item overrides it in item.json "provenance".
AUTO_PROVENANCE = {
    "page_comment": "line boxes detected automatically (projection profiles); TextEquiv index=1 is Gpura's existing OCR "
                    "text for the line, aligned automatically and NOT reviewed; index=2 is the Tesseract reading used "
                    "for the alignment (mal+eng) with its mean word confidence; index=3 (where present) is Gpura's "
                    "string before the corpus encoding rules were applied.",
    "text1": "Gpura's existing OCR text, aligned automatically (not reviewed)",
    "text1_tesseract": "Tesseract reading (mal+eng); Gpura has no matching text for this line (not reviewed)",
    "text1_sarvam": "Sarvam's text (machine-made, Sarvam Vision Document AI reading of the page), aligned automatically (not reviewed)",
    # the six books of the -nte study (item.json "text_source": "sarvam"): TextEquivs named in their own comments
    "page_comment_sources": "line boxes detected automatically; TextEquiv index=1 is the line's text from the source named "
                            "in its @comments (Sarvam's text or Gpura's, both machine-made), aligned automatically and NOT "
                            "reviewed; index=2 is the Tesseract reading used for the alignment (mal+eng) with its mean word "
                            "confidence; further TextEquivs, where present, are named in their @comments: the source's "
                            "string or its normalised spelling, and the line's other reading (the reader's Gpura | Sarvam "
                            "switch).",
    "text_normalised": "the same reading with the corpus spelling rules applied (NTA ൻറ, ൻ്റ -> ന്റ; atomic chillus; "
                       "TTA ററ -> റ്റ); index=1 keeps the source's exact spelling",
    "alt": "the line's other reading: {source}, aligned automatically to this line (not reviewed; similarity {match})",
    "alt_normalised": "that other reading with the corpus spelling rules applied",
    "alt_archive": "that other reading's original string",
    "text1_exact": " (the source's exact spelling)",
    "text1_ai": "AI reading of the line image; Gpura has no matching text for this line (not reviewed)",
    "text2": "Tesseract reading used for alignment (own encoding)",
    "text3": "Gpura's original string, before encoding normalisation",
    "alto_alternative": "Tesseract reading used for alignment",
    "alto_step": "Line boxes detected automatically; line text is Gpura's existing OCR aligned to them (ocr/*.lines.json), "
                 "not reviewed; ALTERNATIVE = Tesseract reading used for the alignment.",
    "alto_software": "Gpura corpus pipeline (auto_lines.py) + Tesseract",
}
PROV = {**AUTO_PROVENANCE, **ITEM.get("provenance", {})}
for _k in ("text1_tesseract", "text1_ai", "text1_sarvam"):
    PROV.setdefault(_k, AUTO_PROVENANCE[_k])

def sarvam_text_file(n, item=None):
    """Canvas n's Sarvam text: the export's (ocr/sarvam_export_NNNN.txt, made by pipeline/fetch/sarvam_export.py) for an
    item with item.json "sarvam_export", else the sarvam stage's (ocr/sarvam_NNNN.txt).  An item that has both keeps
    the stage's files untouched (published links point to them); the export is its Sarvam text."""
    it = ITEM if item is None else item
    return item_dir() / "ocr" / (f"sarvam_export_{int(n):04d}.txt" if it.get("sarvam_export") else f"sarvam_{int(n):04d}.txt")


# Names of the text sources, for notes and comments in the encoded files.
SOURCE_LABEL = {"gpura": "Gpura's text (machine-made)", "sarvam": "Sarvam's text (machine-made, Sarvam Vision)"}

# The main text's spelling: one switch.  "normalised" (the corpus default) applies the corpus encoding rules to the
# source's text (README 'Encoding conventions': ൻറ/ൻ്റ -> ന്റ, ...) and keeps the source's string beside it
# (lines.json text_archive); "source" keeps the source's exact string as the main text in every format and puts the
# normalised form beside it (lines.json text_normalised, a second reading in PAGE-XML, <choice><orig>/<reg> in TEI).
# item.json "spelling" sets it for one item; GPURA_SPELLING for a whole run.
SPELLINGS = ("normalised", "source")
SPELLING_DEFAULT = "normalised"


def spelling(item=None):
    s = os.environ.get("GPURA_SPELLING") or (ITEM if item is None else item).get("spelling") or SPELLING_DEFAULT
    if s not in SPELLINGS:
        raise SystemExit(f"unknown spelling {s!r} (item.json 'spelling' or GPURA_SPELLING): one of {SPELLINGS}")
    return s

# Rights: quote the licence Gpura states for an item (its catalogue's "license" field, kept in item.json "rights");
# never guess one. The corpus is published with Gpura's agreement (see NOTICE-data).
NOTICE_URL = "https://gpura.org/gpura-copyright-notice/"
RIGHTS_NOT_STATED = "not stated by Gpura"
_NO_LICENCE = {"", RIGHTS_NOT_STATED.lower(), "public domain (per gpura)"}   # the last: an old fetch fallback, a guess


def stated_licence(item=None):
    """The licence Gpura states for the item, or None when it states none."""
    r = str((ITEM if item is None else item).get("rights") or "").strip()
    return None if r.lower() in _NO_LICENCE else r


def tei_availability(parent, item=None):
    """Append TEI <availability>: the licence Gpura states for the item, or that it states none; the basis of
    publication; a link to Gpura's copyright notice."""
    from lxml import etree
    ns = "{http://www.tei-c.org/ns/1.0}"
    av = etree.SubElement(parent, ns + "availability")
    lic = stated_licence(item)
    if lic:
        el = etree.SubElement(av, ns + "licence", {"target": lic} if re.match(r"https?://\S+$", lic) else {})
        el.text = f"Licence stated by Gpura for this item: {lic}"
    p = etree.SubElement(av, ns + "p")
    p.text = ("Published with Gpura's agreement. See " if lic else
              "Licence not stated by Gpura for this item; published with Gpura's agreement. See ")
    ref = etree.SubElement(p, ns + "ref", {"target": NOTICE_URL})
    ref.text = "Gpura's copyright notice"
    ref.tail = "."
    return av


def page_ids():
    """Pages of the item that have a line inventory (ocr/<page>.lines.json), in canvas order."""
    ids = [p.name.split(".")[0] for p in (item_dir() / "ocr").glob("*.lines.json")]
    return sorted(ids, key=canvas_no)


def page_id(n):
    return f"p{int(n):03d}"


def canvas_no(page):
    return int(re.sub(r"\D", "", page))


def canvas_url(n):
    return ITEM["canvas_base"].format(n=int(n))


def image_url(n):
    return ITEM["iiif_image_base"] + f"{int(n):04d}.jpg/full/max/0/default.jpg"


def stamp():
    """Timestamp written into generated files.  item.json 'generated' pins it so reruns are byte-identical."""
    if ITEM.get("generated"):
        return ITEM["generated"]
    if os.environ.get("SOURCE_DATE_EPOCH"):
        return datetime.fromtimestamp(int(os.environ["SOURCE_DATE_EPOCH"]), timezone.utc).isoformat()
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def page_image(page):
    """Local scan for a page id (png from the specimen, jpg from fetch)."""
    for ext in ("png", "jpg"):
        f = item_dir() / "images" / f"{page}.{ext}"
        if f.exists():
            return f
    raise SystemExit(f"no image for {page} in {item_dir() / 'images'}")
