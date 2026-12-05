#!/usr/bin/env python3
"""Build the XeLaTeX edition of Ororuthan Thanicha Prathyekam Cheyyendunna Prarthanakal (1836) from Gpura's OCR.

    python typeset/1836-ororuthan-cheyyendunna-prarthanakal/build_edition.py            # full edition
    python typeset/1836-ororuthan-cheyyendunna-prarthanakal/build_edition.py --build    # ... and run xelatex
    python .../build_edition.py --pages 2,3,42 --name sample --build                    # a few pages only

Inputs (nothing in items/ is changed):
  items/<slug>/item.json                     title page
  items/<slug>/ocr/gpura_existing_NNNN.txt   Gpura's text for the encoded pages (already cleaned)
  items/<slug>/ocr/gpura_full.txt            Gpura's text for every page (git-ignored; written by
                                             pipeline/fetch/gpura.py); cleaned here with the same function
  structure.json    per page: which OCR lines are headings, paragraph starts, running heads, signatures ...
  corrections.tsv   dot-reph (U+0D4E) restored where the scan prints it; every change is one row
                    (page, line, OCR text, corrected text, note); the build stops if the OCR text does not match

One typeset page per source page, one typeset line per OCR line, in the OCR's order. Lines are numbered from 1
over the non-blank lines of a page's cleaned text.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SLUG = "1836-ororuthan-cheyyendunna-prarthanakal"
ITEM = REPO / "items" / SLUG
sys.path.insert(0, str(REPO / "pipeline" / "fetch"))
from gpura import clean_gpura_text  # noqa: E402  (the pipeline's own cleaner: preamble, fences, disclaimer)

# Bailey 1.5.2 (Rachana Institute of Typography). NOT the NLCI "Bailey" 0.202 in C:/Windows/Fonts, which has the
# same family name: load this one by file.
# Override with BAILEY_FONT=<path to the .ttf> if the font is elsewhere.
BAILEY = Path(os.environ.get("BAILEY_FONT", "C:/Users/BCS_Support/AppData/Local/Microsoft/Windows/Fonts/Bailey.ttf"))


def check_font():
    """Stop if BAILEY is missing or is not the Rachana Institute's Bailey 1.5.x."""
    if not BAILEY.exists():
        sys.exit(f"font not found: {BAILEY}")
    try:
        from fontTools.ttLib import TTFont
    except ImportError:
        return
    v = TTFont(str(BAILEY))["name"].getDebugName(5) or ""
    if not v.startswith("1.5"):
        sys.exit(f"{BAILEY} is Bailey version {v!r}, expected 1.5.x (Rachana Institute of Typography)")
PAGE_MARK = re.compile(r"^--- ------ Page No (\d{4})------ ---$", re.M)


def gpura_pages():
    """{page number: cleaned text} for every page Gpura has text for."""
    pages = {}
    full = ITEM / "ocr" / "gpura_full.txt"
    if full.exists():
        t = full.read_text(encoding="utf-8").replace("\r\n", "\n")
        parts = PAGE_MARK.split(t)
        for i in range(1, len(parts), 2):
            body = parts[i + 1]
            body = re.split(r"(?m)^---Disclaimer---\s*$", body)[0]
            pages[int(parts[i])] = clean_gpura_text(body)[0]
    for f in sorted((ITEM / "ocr").glob("gpura_existing_*.txt")):
        n = int(f.stem.rsplit("_", 1)[1])
        own = f.read_text(encoding="utf-8").replace("\r\n", "\n")
        if n in pages and pages[n].strip() != own.strip():
            print(f"warning: page {n}: gpura_existing differs from gpura_full; using gpura_existing", file=sys.stderr)
        pages[n] = own
    return pages


def page_lines(text):
    return [unicodedata.normalize("NFC", l.strip()) for l in text.split("\n") if l.strip()]


def load_corrections():
    out = {}
    f = HERE / "corrections.tsv"
    if not f.exists():
        return out
    with f.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if not row["page"].strip() or row["page"].startswith("#"):
                continue
            out[(int(row["page"]), int(row["line"]))] = row
    return out


# --- TeX output -----------------------------------------------------------------------------------------------
def bailey_cmap():
    """Code points Bailey can draw. Printable ASCII characters whose glyph is empty are left out: Bailey 1.5.2's
    'v' has no outline, so it is set in the Latin fallback instead."""
    try:
        from fontTools.ttLib import TTFont
        from fontTools.pens.boundsPen import BoundsPen
    except ImportError:                     # no fontTools: assume Malayalam + ASCII only
        return set(range(0x20, 0x7F)) | set(range(0x0D00, 0x0D80)) | {0x200C, 0x200D}
    f = TTFont(str(BAILEY))
    cmap, glyphs = f.getBestCmap(), f.getGlyphSet()
    out = set(cmap)
    for cp in range(0x21, 0x7F):
        if cp in cmap:
            pen = BoundsPen(glyphs)
            glyphs[cmap[cp]].draw(pen)
            if pen.bounds is None:
                out.discard(cp)
    return out


CMAP = None
SPECIAL = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#", "%": r"\%", "&": r"\&", "$": r"\$",
           "_": r"\_", "^": r"\^{}", "~": r"\textasciitilde{}"}


def fallback_cmd(ch):
    cp = ord(ch)
    if cp < 0x7F:
        return r"\fbLatin"                  # Latin the font draws blank: not OCR noise, so not grey
    if 0x0B80 <= cp <= 0x0BFF:
        return r"\fbIndic"
    if 0x2460 <= cp <= 0x24FF or 0x2600 <= cp <= 0x27BF:
        return r"\fbSymbol"
    return r"\fbOther"


def tex_escape(s):
    """Escape TeX specials; wrap runs of characters Bailey lacks in a fallback font (they are OCR misreadings)."""
    global CMAP
    if CMAP is None:
        CMAP = bailey_cmap()
    out, run, run_cmd = [], [], None

    def flush():
        nonlocal run, run_cmd
        if run:
            out.append(run_cmd + "{" + "".join(run) + "}")
        run, run_cmd = [], None

    for ch in s:
        if ord(ch) in CMAP or ch == " ":
            flush()
            out.append(SPECIAL.get(ch, ch))
        else:
            cmd = fallback_cmd(ch)
            if run and cmd != run_cmd:
                flush()
            run_cmd = cmd
            run.append(SPECIAL.get(ch, ch))
    flush()
    return "".join(out)


PREAMBLE = r"""%% Generated by build_edition.py -- edit structure.json / corrections.tsv and rebuild, not this file.
\documentclass[12pt]{article}
\usepackage[paperwidth=110mm,paperheight=180.3mm,top=11mm,bottom=15mm,left=10mm,right=10mm,
            footskip=8mm]{geometry}
\usepackage{fontspec}
\usepackage{xcolor}
\usepackage{graphicx}
\usepackage{fancyhdr}
\usepackage[hidelinks]{hyperref}
\setmainfont{@@FONTFILE@@}[Path=@@FONTDIR@@,Script=Malayalam]
\newfontfamily\fbIndicFont{Nirmala UI}[Script=Tamil]
\newfontfamily\fbOtherFont{Segoe UI}
\newfontfamily\fbSymbolFont{Segoe UI Symbol}
\newfontfamily\latin{lmroman10-regular.otf}   % English matter (Bailey 1.5.2 draws 'v' blank)
\newcommand\fbLatin[1]{{\latin #1}}
\newcommand\mlfont{\normalfont}
% characters the font lacks are OCR misreadings: fallback font, in grey
\newcommand\fbIndic[1]{{\color{runhead}\fbIndicFont #1}}
\newcommand\fbOther[1]{{\color{runhead}\fbOtherFont #1}}
\newcommand\fbSymbol[1]{{\color{runhead}\fbSymbolFont #1}}
\definecolor{runhead}{gray}{0.45}
\definecolor{note}{gray}{0.4}
% body type: 15pt on 21pt, one source line per typeset line, no stretching
\newcommand\bodysize{\fontsize{15pt}{21pt}\selectfont}
\setlength\parindent{0pt}
\setlength\parskip{0pt}
\lineskiplimit=-\maxdimen
\newlength\ind \setlength\ind{1.6em}
\newcounter{srcpage}
\pagestyle{fancy}
\fancyhf{}
\renewcommand\headrulewidth{0pt}
\fancyfoot[R]{\footnotesize\color{note}[\thesrcpage]}
\newsavebox\linebox
\def\curl{0}\newcommand\setl[1]{\def\curl{#1}}
% \fit{width}{text}: set text at its natural width; if wider than the measure, shrink it (never wrap) and log it
\newcommand\fit[2]{\sbox\linebox{#2}%
  \ifdim\wd\linebox>#1\relax\typeout{SHRUNK LINE: page \thesrcpage\space line \curl: \the\wd\linebox\space > #1}%
    \resizebox{#1}{!}{\usebox\linebox}\else\usebox\linebox\fi}
\newcommand\Ln[1]{\leavevmode\fit{\linewidth}{#1}\par}                                % flush left
\newcommand\Lp[1]{\leavevmode\hspace*{\ind}\fit{\dimexpr\linewidth-\ind}{#1}\par}   % paragraph start
\newcommand\Lc[1]{\leavevmode\makebox[\linewidth]{\fit{\linewidth}{#1}}\par}               % centred
\newcommand\Lh[1]{\leavevmode\makebox[\linewidth]{\small\color{runhead}\fit{\linewidth}{#1}}\par\vspace{2pt}} % running head
\newcommand\Ls[1]{\par\vfill\leavevmode\hspace*{0.25\linewidth}{\small\color{runhead}#1}\par}  % signature mark
\newcommand\Lf[1]{{\fontsize{11pt}{17pt}\selectfont\leavevmode\fit{\linewidth}{#1}\par}}        % footnote line
\newcommand\Lfp[1]{{\fontsize{11pt}{17pt}\selectfont\leavevmode\hspace*{\ind}\fit{\dimexpr\linewidth-\ind}{#1}\par}}
\newcommand\Lbig[1]{{\fontsize{26pt}{36pt}\selectfont\leavevmode\makebox[\linewidth]{\fit{\linewidth}{#1}}\par}}  % title line
\newcommand\Lnote[1]{\leavevmode\makebox[\linewidth]{\small\color{runhead}\fit{\linewidth}{#1}}\par}          % handwritten library marks
\newcommand\Lsmall[1]{\leavevmode\makebox[\linewidth]{\small\fit{\linewidth}{#1}}\par}                         % small centred line (imprint)
\newcommand\Rule{\par\vspace{6pt}\leavevmode\makebox[\linewidth]{\rule{0.36\linewidth}{0.5pt}}\par\vspace{6pt}}
\newcommand\FnRule{\par\vspace{5pt}\rule{\linewidth}{0.4pt}\par\vspace{3pt}}
\newcommand\Gap{\par\vspace{10pt}}
\newcommand\srcpage[1]{\clearpage\setcounter{srcpage}{#1}\bodysize}
\begin{document}
"""


def title_page(item):
    def e(s):
        return tex_escape(s)
    return rf"""\thispagestyle{{empty}}
\begin{{center}}
\vspace*{{4mm}}
{{\fontsize{{19pt}}{{30pt}}\selectfont {e(item['title'])}\par}}
\vspace{{5mm}}
{{\latin\small {e(item['title_en'])}\par}}
\vspace{{6mm}}
{{\fontsize{{12pt}}{{18pt}}\selectfont {e(item['author_ml'])}\par}}
{{\latin\small {e(item['author'])}\par}}
\vspace{{5mm}}
{{\latin\small {e(item['printer'])}, {e(item['date'])}\par}}
\vfill
{{\latin\scriptsize\color{{note}}
\begin{{minipage}}{{\linewidth}}\raggedright
Text: Gpura's OCR (made by Gemini 2.0 Flash, according to Gpura's own notice), not reviewed by a person.
One typeset page per page of the scan and one line per OCR line; spelling as in the OCR. Changes, all listed
in corrections.tsv: the dot-reph (U+0D4E, as in {{\mlfont പ്രാൎത്ഥന}}) restored where the scan shows it, and printed page
numbers the OCR missed, read from the scans. For display only, the OCR's {{\mlfont ൻ്റെ}} and {{\mlfont ൻറെ}} are
set as {{\mlfont ൻെറ}}, the shape of the print. Grey type marks running heads, signature marks and OCR
misreadings in other scripts. Page {', '.join(map(str, item['_missing']))} has no text in Gpura. The bracketed
number at the foot of each page is the page of the scan. Type: Bailey 1.5.2 (Rachana Institute of
Typography), not a copy of the 1836 type.\par
\smallskip
Scans: {e(item['gpura_item'])}\\
Holding: {e(item['holding'])}; digitised {e(item['digitized'])}.\\
Licence: {e(item['rights'])} for this item.\par
\end{{minipage}}}}
\end{{center}}
"""


NTA_CONJ = "\u0D7B\u0D4D\u0D31"      # ൻ്റ  chillu-n + virama + rra (the OCR's usual spelling of "nta")
# Display form (decided 2026-12-05). With Bailey 1.5.2 under HarfBuzz:
#   ൻ്റെ (0D7B 0D4D 0D31 0D46) draws as the stacked modern conjunct;
#   ൻറെ  (0D7B 0D31 0D46)      draws ൻ, e-sign, റ;
#   ൻെറ  (0D7B 0D46 0D31)      draws e-sign, ൻ, റ: the 1836 print's shape (the requirements document's sequence).
# Both OCR spellings are shown as ൻെറ; any other ൻ്റ as ൻറ. The OCR files and corrections.tsv keep the OCR spelling.
NTA_CONJ_E = "\u0D7B\u0D4D\u0D31\u0D46"
NTA_PLAIN_E = "\u0D7B\u0D31\u0D46"
NTA_PRINT = "\u0D7B\u0D46\u0D31"
DISPLAY_COUNT = {"conj_e": 0, "plain_e": 0, "conj_other": 0}


def display_form(text):
    DISPLAY_COUNT["conj_e"] += text.count(NTA_CONJ_E)
    text = text.replace(NTA_CONJ_E, NTA_PRINT)
    DISPLAY_COUNT["plain_e"] += text.count(NTA_PLAIN_E)
    text = text.replace(NTA_PLAIN_E, NTA_PRINT)
    DISPLAY_COUNT["conj_other"] += text.count(NTA_CONJ)
    return text.replace(NTA_CONJ, "\u0D7B\u0D31")


ROLE_CMD = {"head": r"\Lh", "sig": r"\Ls", "center": r"\Lc", "para": r"\Lp", "foot": r"\Lf", "footpara": r"\Lfp",
            "big": r"\Lbig", "note": r"\Lnote", "small": r"\Lsmall"}


def added_head(n, corr, report):
    c = corr.get((n, 0))
    if not c:
        return ""
    report.append((n, 0))
    return f"\\setl{{0}}\\Lh{{{tex_escape(unicodedata.normalize('NFC', c['corrected']))}}}"


def render_page(n, lines, st, corr, report):
    """TeX for one source page. st: this page's entry in structure.json."""
    roles = {}
    for key in ROLE_CMD:
        for i in st.get(key, []):
            roles.setdefault(i, key)
    gap_before = set(st.get("gap_before", []))
    rule_after = set(st.get("rule_after", []))
    rule_before = set(st.get("rule_before", []))
    fnrule_before = set(st.get("footrule_before", []))
    out = [f"\\srcpage{{{n}}}%"]
    head = added_head(n, corr, report)
    if head:
        out.append(head)
    for i, text in enumerate(lines, 1):
        c = corr.get((n, i))
        if c:
            if c["ocr"] != text:
                sys.exit(f"corrections.tsv: page {n} line {i}: OCR text does not match:\n  file: {c['ocr']}\n  OCR:  {text}")
            text = unicodedata.normalize("NFC", c["corrected"])
            report.append((n, i))
        if i in fnrule_before:
            out.append(r"\FnRule")
        if i in rule_before:
            out.append(r"\Rule")
        if i in gap_before:
            out.append(r"\Gap")
        cmd = ROLE_CMD.get(roles.get(i), r"\Ln")
        out.append(f"\\setl{{{i}}}{cmd}{{{tex_escape(display_form(text))}}}")
        if i in rule_after:
            out.append(r"\Rule")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", help="comma list / ranges of source pages (default: all 1-56)")
    ap.add_argument("--name", default="prarthanakal", help="output basename (default prarthanakal)")
    ap.add_argument("--build", action="store_true", help="run xelatex twice and check the log")
    a = ap.parse_args()

    check_font()
    item = json.loads((ITEM / "item.json").read_text(encoding="utf-8"))
    total = item["pages_total"]
    pages = gpura_pages()
    item["_missing"] = [n for n in range(1, total + 1) if n not in pages]
    structure = json.loads((HERE / "structure.json").read_text(encoding="utf-8"))
    corr = load_corrections()
    if a.pages:
        want = []
        for part in a.pages.split(","):
            lo, _, hi = part.partition("-")
            want += list(range(int(lo), int(hi or lo) + 1))
    else:
        want = list(range(1, total + 1))

    body, applied = [], []
    if not a.pages:
        body.append(title_page(item))
    for n in want:
        if n not in pages:
            body.append(f"\\srcpage{{{n}}}%\n{added_head(n, corr, applied)}\n\\vspace*{{30mm}}\\begin{{center}}\\latin\\small\\color{{note}}"
                        f"[Gpura has no text for this page.]\\end{{center}}")
            continue
        body.append(render_page(n, page_lines(pages[n]), structure.get(str(n), {}), corr, applied))
    unused = [k for k in corr if k[0] in want and k not in applied]
    if unused:
        sys.exit(f"corrections.tsv rows not applied (line number past the page end?): {unused}")
    pre = PREAMBLE.replace("@@FONTFILE@@", BAILEY.name).replace("@@FONTDIR@@", BAILEY.parent.as_posix() + "/")
    tex = pre + "\n\n".join(body) + "\n\\end{document}\n"
    out = HERE / f"{a.name}.tex"
    out.write_text(tex, encoding="utf-8", newline="\n")
    heads = sum(1 for k in applied if k[1] == 0)
    print(f"wrote {out.name}: {len(want)} source pages, {len(applied) - heads} corrected lines, {heads} running heads "
          f"added; display ൻ്റെ->ൻെറ {DISPLAY_COUNT['conj_e']}, ൻറെ->ൻെറ {DISPLAY_COUNT['plain_e']}, "
          f"other ൻ്റ->ൻറ {DISPLAY_COUNT['conj_other']}; no text: {item['_missing']}")

    if a.build:
        for _ in range(2):
            r = subprocess.run(["xelatex", "-interaction=nonstopmode", "-halt-on-error", out.name], cwd=HERE,
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode:
                print(r.stdout[-3000:])
                sys.exit("xelatex failed")
        log = (HERE / f"{a.name}.log").read_text(encoding="utf-8", errors="replace")
        missing = sorted(set(re.findall(r"Missing character: There is no (.+?) in font", log)))
        shrunk = re.findall(r"SHRUNK LINE: .*", log)
        m = re.search(r"Output written on .*?\((\d+) pages?", log)
        print(f"pdf: {m.group(1) if m else '?'} pages; missing characters: {missing or 'none'}; "
              f"shrunk lines: {len(shrunk)}")
        for s in shrunk:
            print("  " + s)
        for junk in (".aux", ".out"):
            (HERE / f"{a.name}{junk}").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
