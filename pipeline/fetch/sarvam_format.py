"""Sarvam Vision page results (Document AI "Parse" blocks) as page text, one printed line per line.

Shared by the sarvam stage (sarvam_text.py, which calls the API) and the export converter (sarvam_export.py, which
reads exports downloaded by hand and calls nothing).  Neither the text nor the block coordinates are changed here.
"""
import html
import re


def block_lines(b):
    """A block's text as printed lines: image blocks left out, table cells one per line, tags removed."""
    t = b.get("text") or ""
    if b.get("layout_tag") == "image":
        return []
    if "<table" in t:                                 # HTML table: one line per cell, rows in order
        cells = re.findall(r"<t[hd](?:\s[^>]*)?>(.*?)</t[hd]>", t, flags=re.S)   # th/td, not thead
        return [html.unescape(re.sub(r"<br\s*/?>", " ", c)).strip() for c in cells if c.strip()]
    t = re.sub(r"<[^>]+>", "", t)
    return [html.unescape(x).strip() for x in t.split("\n") if x.strip()]


def to_text(result):
    """ocr/sarvam_NNNN.txt from a page result: one printed line per line, a blank line between blocks."""
    page = result["pages"][0]
    blocks = sorted(page["blocks"], key=lambda b: b.get("reading_order", 0))
    return "\n\n".join("\n".join(ls) for ls in (block_lines(b) for b in blocks) if ls) + "\n"
