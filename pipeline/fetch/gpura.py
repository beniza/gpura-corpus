#!/usr/bin/env python3
"""Fetch stage: a Gpura item link -> items/<slug>/ with item.json, page images and Gpura's own text.

    python3 pipeline/fetch/gpura.py https://gpura.org/items/<slug>/ [--pages 17-19,25] [--items-dir items]

Uses only Gpura's public interfaces (Keralam Digital Archive, relaunched Nov 2026; see gpura.org/api-mcp/):
  Catalogue API  https://gpura.org/api/catalog/items/<slug>/  -> metadata, contributors with roles, IIIF link
  IIIF manifest  https://artifacts.gpura.org/public/<slug>/<slug>-manifest.json -> canvases, image services,
                 per-canvas text (supplementing annotation), full-text rendering
Gpura's servers refuse Python's own HTTP client (403), so downloads go through curl.
Prints the item folder path on the last line (run.py reads it).
"""
import argparse
import json
import re
import sys
import subprocess
import time
import unicodedata
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
API = "https://gpura.org/api/catalog/items/{slug}/"
MANIFEST = "https://artifacts.gpura.org/public/{slug}/{slug}-manifest.json"


class FetchError(SystemExit):
    """A download that failed: network trouble, a server error or a refusal (worth retrying later)."""


class NotFound(FetchError):
    """HTTP 404/410: the file does not exist (a manifest may name a text file that was never published)."""


def get(url, binary=False, tries=4):
    """Download with curl (Gpura's servers return 403 to Python's urllib). 404/410 raise NotFound at once; other
    failures are retried with a growing pause and then raise FetchError, so a passing network problem is never
    mistaken for a missing file."""
    for k in range(tries):
        p = subprocess.run(["curl", "-sS", "-L", "--max-time", "180", "-w", "\n%{http_code}", url],
                           capture_output=True)
        data, _, code = p.stdout.rpartition(b"\n")
        code = int(code) if code.strip().isdigit() else 0
        if code == 200:
            return data if binary else data.decode("utf-8")
        if code in (404, 410):
            raise NotFound(f"fetch failed: {url}: HTTP {code}")
        if k == tries - 1:
            raise FetchError(f"fetch failed: {url}: HTTP {code or p.stderr.decode(errors='replace').strip()}")
        time.sleep(5 * (k + 1))


def write_atomic(path, data):
    """Write to a temporary file and rename, so a run killed mid-write leaves no truncated file behind."""
    tmp = path.with_name(path.name + ".part")
    if isinstance(data, bytes):
        tmp.write_bytes(data)
    else:
        tmp.write_text(data, encoding="utf-8", newline="\n")
    tmp.replace(path)


def slug_of(link):
    m = re.search(r"gpura\.org/(?:s/[^/]+/)?items?/([^/?#]+)", link)
    return urllib.parse.unquote(m.group(1)) if m else link.strip("/")


def is_mal(s):
    return any("\u0d00" <= c <= "\u0d7f" for c in s or "")


_ALT = {}


def alternate_name(x):
    """The English (or other) spelling from the person's / organisation's own record (one request, cached)."""
    url = x.get("api_url")
    if url and url not in _ALT:
        try:
            _ALT[url] = (json.loads(get(url, tries=2)).get("alternate_name") or "").strip()
        except (SystemExit, ValueError):
            _ALT[url] = ""
    return _ALT.get(url, "")


def by_role(people, role, malayalam):
    """Name with this role in Malayalam script or not. The item record gives each name in one form only
    (usually Malayalam); the other spelling is the alternate_name on that name's own record."""
    xs = [x for x in people if x.get("role") == role and x.get("name")]
    for x in xs:                                   # a name already in the wanted script
        if is_mal(x["name"]) == malayalam:
            return x["name"]
    for x in xs:                                   # else the other spelling, from the name's own record
        n = alternate_name(x)
        if n and is_mal(n) == malayalam:
            return n
    return None


# Most of Gpura's text was made by a general chat model (Gemini 2.0 Flash, per its own disclaimer). Pages carry the
# model's preamble ("Here is the text extracted from the image:"), markdown fences, a disclaimer footer, and on
# empty pages a reply instead of text ("There is no text in this image.", "I'm unable to find any text in the image
# you sent.", "I'm afraid …", "Unfortunately, I am unable …", refusals). Each pattern is narrow: a reply must be the
# whole page (at most 2 lines, 300 characters) and name the image / the text / the extraction, so a printed line that
# merely starts "Here is", "I cannot" or "I'm afraid", or a heading "Disclaimer", is kept. Everything removed is
# returned, so the original can be rebuilt.
PREAMBLE = re.compile(r"^\s*(?:(?:certainly|sure|okay|ok|of course)[!,.]?\s*)?here(?:'s| is| are)\b[^\n]{0,160}?"
                      r"\b(?:image|extracted|transcri\w*|ocr)\b[^\n]{0,160}:\s*$", re.I)
FENCE = re.compile(r"^\s*```[a-z]*\s*$", re.I)
DISCLAIMER_BLOCK = re.compile(r"(?ms)^\s*-{2,}\s*Disclaimer\s*-{2,}\s*$(.*)\Z", re.I)
GEMINI_LINE = re.compile(r"(?m)^[^\n]*auto-generated using Google Gemini[^\n]*$\n?", re.I)
I_AM = r"i(?:['’]?m| am)"          # I'm, I’m, Im, I am
LEAD = r"^\s*(?:(?:unfortunately|sorry)[,!.]?\s*)?"
# "I'm unable to …" / "I cannot …" only as a failure to read the supplied image or its text: a reading verb whose
# object is the image or the text ("read the text", "make out any text", "process this image"). Prose is kept:
# "I'm unable to forget the image of my home.", "I'm unable to see how this text supports your argument."
READ_VERB = (r"(?:read|see|find|locate|extract|identify|make out|transcribe|process|recogni[sz]e|detect|discern|decipher|"
             r"access|view|open|analy[sz]e|interpret|provide|perform)")
OBJ_WORD = (r"(?:any|the|this|that|these|those|your|an?|all|of|some|its|much|enough|clear|clearly|legible|readable|visible|"
            r"discernible|meaningful|specific|actual|written|printed|provided|uploaded|attached|given|whole|full|complete)")
OBJECT = (r"(?:(?:image|picture|photo)s?\b(?! of\b)|(?:scans?|text|words|writing|content|ocr|transcriptions?|characters|"
          r"letters)\b)")
UNABLE = (rf"(?:{I_AM} (?:unable|not able) to|i (?:can ?not|can['’]t)) (?:\w+ )?{READ_VERB} (?:{OBJ_WORD} ){{0,3}}"
          rf"{OBJECT}")
REPLY = re.compile(LEAD + r"(?:there (?:is|are) no (?:visible |legible |readable |discernible |clear )?(?:text|words|writing)|"
                   rf"{UNABLE}|"
                   r"(?:the|this) image (?:is blank|does not contain|doesn['’]t contain|contains no|appears to be))", re.I)
# Openings that print uses too ("I'm afraid of the dark.", "I am so sorry for your loss."): a reply only when the page
# also says the model could not read it.
SOFT_REPLY = re.compile(LEAD + rf"(?:{I_AM} (?:so |very |really )?sorry|{I_AM} afraid|"
                        rf"{I_AM} having (?:some )?(?:trouble|difficulty)|"
                        r"there (?:is|are) (?:some |faint |very faint |little )?(?:text|writing) (?:in|on) (?:the|this) "
                        r"(?:image|page|picture|scan)\b[^\n]{0,60}?\bbut\b)", re.I)
CANNOT_READ = re.compile(r"\b(?:can ?not|can['’]t|unable|not able|does not contain|doesn['’]t contain|"
                         r"no (?:visible |legible |readable |discernible |clear )?text|"
                         r"too (?:faint|blurry|faded|dark|small|low)|difficult to (?:read|extract|make out))\b", re.I)
REPLY_TOPIC = re.compile(r"\b(?:image|picture|photo|scan|text|transcri\w*|extract\w*)\b", re.I)
# A page whose only line is the model's sentence around the page's text: 'The image contains the text "MATHEMATICS".'
WRAPPED = re.compile(r'^(The image contains the text ["“])(.+?)(["”]\.)$')


def clean_gpura_text(t):
    """Strip a chat model's wrapping from one page of Gpura's text.

    Returns (text, info): info is {} when nothing was removed, else {"notes": [...], "removed": [...]} with every
    removed string, so the page as Gpura published it can be rebuilt."""
    notes, removed = [], []
    t = unicodedata.normalize("NFC", t.replace("\r\n", "\n"))
    m = DISCLAIMER_BLOCK.search(t)
    if m and re.search(r"auto-generated|gemini", m.group(1), re.I):
        removed.append(m.group(0).strip()); notes.append("disclaimer")
        t = t[:m.start()]
    for g in GEMINI_LINE.findall(t):
        removed.append(g.strip()); notes.append("disclaimer")
    t = GEMINI_LINE.sub("", t)
    lines = t.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    if lines and PREAMBLE.match(lines[0]):
        if re.search(r"correct|improv|readab|fix", lines[0], re.I):
            notes.append("model says it corrected the text")
        removed.append(lines.pop(0).strip()); notes.append("preamble")
    fences = [l for l in lines if FENCE.match(l)]
    if fences:
        lines = [l for l in lines if not FENCE.match(l)]
        removed += [f.strip() for f in fences]; notes.append("fence")
    t = "\n".join(lines).strip("\n")
    body = [l for l in t.split("\n") if l.strip()]
    w = WRAPPED.match(t.strip()) if len(body) == 1 else None
    if w:      # keep the text, drop the sentence around it (both parts recorded: prefix + text + suffix rebuilds it)
        removed += [w.group(1), w.group(3)]; notes.append("model sentence around the text")
        t = w.group(2)
    elif (0 < len(body) <= 2 and len(t) <= 300 and REPLY_TOPIC.search(t)
          and (REPLY.match(t) or SOFT_REPLY.match(t) and CANNOT_READ.search(t))):
        removed.append(t.strip()); notes.append("model reply instead of text")
        t = ""
    info = {"notes": sorted(set(notes), key=notes.index), "removed": removed} if removed else {}
    return (t + "\n" if t.strip() else ""), info


def parse_pages(spec, n):
    if not spec:
        return list(range(1, n + 1))
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return [p for p in out if 1 <= p <= n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("link", help="Gpura item URL (gpura.org/items/<slug>/, or the old /item/<slug>) or slug")
    ap.add_argument("--pages", help="viewer page (canvas) numbers, e.g. 17-19,25. Default: all")
    ap.add_argument("--items-dir", default=str(REPO / "items"))
    a = ap.parse_args()

    slug = slug_of(a.link)
    item = json.loads(get(API.format(slug=urllib.parse.quote(slug))))
    slug = item["slug"]
    manifest_url = (item.get("iiif") or [{}])[0].get("manifest") or MANIFEST.format(slug=slug)
    man = json.loads(get(manifest_url))
    canvases = man["items"]
    pages = parse_pages(a.pages, len(canvases))
    out = Path(a.items_dir) / slug
    for d in ("images", "ocr", "page", "tei"):
        (out / d).mkdir(parents=True, exist_ok=True)

    first = canvases[0]["id"]
    canvas_base = re.sub(r"/canvas/\d+$", "/canvas/{n}", first)
    svc = canvases[0]["items"][0]["items"][0]["body"]["service"][0]["id"]
    image_base = re.sub(r"\d+\.jpg$", "", svc)
    rendering = {r.get("format"): r["id"] for r in man.get("rendering", [])}

    titles = [item.get("title"), item.get("alternate_title")]
    strip_year = lambda t: re.sub(r"^\s*\d{4}\s*-\s*", "", t or "").strip()
    people = item.get("contributors") or [dict(x, role="author") for x in item.get("authors") or []]
    orgs = item.get("organizations") or []
    md = {next(iter(x["label"].values()))[0]: next(iter(x["value"].values()))[0]
          for x in man.get("metadata", []) if x.get("label") and x.get("value")}
    dim = item.get("dimensions_cm") or {}
    year = item.get("year")
    meta = {
        "title": strip_year(next((t for t in titles if is_mal(t)), None) or titles[0]),
        "title_en": strip_year(next((t for t in titles if t and not is_mal(t)), None)),
        "author": by_role(people, "author", False),
        "author_ml": by_role(people, "author", True),
        "translator": by_role(people, "translator", False),
        "translator_ml": by_role(people, "translator", True),
        "editor": by_role(people, "editor", False),
        "editor_ml": by_role(people, "editor", True),
        "publisher": by_role(orgs, "publisher", False),
        "publisher_ml": by_role(orgs, "publisher", True),
        "printer": by_role(orgs, "printer", False) or by_role(orgs, "printer", True),
        "date": (f"{year}\u2013{item['year_end']}" if item.get("year_end") else str(year)) if year else None,
        "pages_total": len(canvases),
        "dimensions": (f"{dim['height']:g} \u00d7 {dim['width']:g} cm (height \u00d7 width)"
                       if dim.get("height") and dim.get("width") else None),
        "holding": by_role(orgs, "holder", False) or by_role(orgs, "holder", True) or md.get("Item Location"),
        "digitized": item.get("digitized"),
        "language": (item.get("languages") or [{}])[0].get("code") or "ml",
        "subjects": [x["name"] for x in item.get("subjects") or [] if x.get("name")],
        "abstract": item.get("abstract"),
        "gpura_item": item.get("url") or f"https://gpura.org/items/{slug}/",
        "gpura_api": item.get("api_url") or API.format(slug=slug),
        "iiif_manifest": manifest_url,
        "iiif_image_base": image_base,
        "canvas_base": canvas_base,
        "canvases_encoded": pages,
        # Gpura's licence for the item, as the catalogue states it; never guessed (see NOTICE-data)
        "rights": str(item.get("license") or "").strip() or "not stated by Gpura",
    }
    # Gpura titles often end " - <author>". If the author's record has no English spelling, the English
    # title's suffix is one.
    ml_suffix = bool(meta.get("title") and meta.get("author_ml") and meta["title"].endswith(meta["author_ml"]))
    if ml_suffix and meta.get("title_en") and not meta.get("author") and " - " in meta["title_en"]:
        meta["title_en"], meta["author"] = (x.strip() for x in meta["title_en"].rsplit(" - ", 1))
    for k, who in (("title", "author_ml"), ("title_en", "author")):
        if meta.get(k) and meta.get(who) and meta[k].endswith(meta[who]):
            meta[k] = meta[k][: -len(meta[who])].rstrip(" -–")
    meta = {k: v for k, v in meta.items() if v not in (None, "", [])}
    meta["source_label"] = f"'{meta.get('title_en') or meta.get('title')}' (Malayalam, {meta.get('date', 'n.d.')})"
    meta["status"] = ("Automatic encoding: line boxes detected by the pipeline, text is Gpura's existing OCR aligned "
                      "to those lines. Not reviewed by a person.")

    # keep anything a person added to an existing item.json (e.g. a pinned 'generated' timestamp)
    old = {}
    if (out / "item.json").exists():
        old = json.loads((out / "item.json").read_text(encoding="utf-8"))
    meta = {**meta, **{k: v for k, v in old.items() if k not in meta or k in ("generated", "status")}}
    meta["canvases_encoded"] = sorted(set(pages) | set(old.get("canvases_encoded", [])))
    write_atomic(out / "item.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n")

    full = out / "ocr" / "gpura_full.txt"
    if "text/plain" in rendering and not full.exists():
        try:      # some manifests advertise a full-text file that does not exist; per-page text still works
            full.write_text(unicodedata.normalize("NFC", get(rendering["text/plain"], tries=1)), encoding="utf-8",
                            newline="\n")
        except SystemExit as e:
            print(f"  note: full text not available ({e}); continuing with per-page text", flush=True)
    cf = out / "ocr" / "gpura_cleaning.json"     # what was stripped from each page's text (provenance, reversible)
    cleaning = json.loads(cf.read_text(encoding="utf-8")) if cf.exists() else {}
    for n in pages:
        c = canvases[n - 1]
        img = out / "images" / f"p{n:03d}.jpg"
        if not img.exists():
            body = c["items"][0]["items"][0]["body"]
            write_atomic(img, get(body["service"][0]["id"] + "/full/max/0/default.jpg", binary=True))
        txt = out / "ocr" / f"gpura_existing_{n:04d}.txt"
        if not txt.exists():
            tb = [a["body"] for ap_ in c.get("annotations", []) for a in ap_.get("items", [])
                  if a.get("motivation") == "supplementing" and a["body"].get("format") == "text/plain"]
            text = ""
            if tb:
                try:   # a manifest may name a page text file that does not exist (404): that page has no text.
                    text, info = clean_gpura_text(get(tb[0]["id"]))   # Any other failure stops the fetch, so the
                    if info:                                           # page is retried next time, never saved empty.
                        cleaning[f"{n:04d}"] = info
                except NotFound as e:
                    print(f"  note: no text for canvas {n} ({e})", flush=True)
            if cleaning:   # the removal record first: a stopped run then never leaves cleaned text without it
                write_atomic(cf, json.dumps(dict(sorted(cleaning.items())), ensure_ascii=False, indent=1) + "\n")
            write_atomic(txt, text)
        print(f"  canvas {n}: {img.name}, {txt.name}", flush=True)
    print(out)


if __name__ == "__main__":
    main()
