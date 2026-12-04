"""The page docs/sarvam-requirements/index.html, made from data.json and the template sarvam_report.html.

sarvam_requirements.py calls render() after it writes data.json, so the page and the data always agree. Every number
and table is written into the HTML here; the page needs no JavaScript to read or print. The output depends only on
data.json and the template: running the script again on the same data gives the same bytes.

Template syntax (strict: an unknown name stops the build):
  {{name}}            a value from the context built in context(): HTML, already escaped and linked
  {{table:id}}        a table, numbered "Table N." in the order the tables appear in the template
  {{tref:id}}         a link to that table: "Table N"
  {{examples:sec}}    the examples of one section of data.json as figures, numbered "Figure N." in order
  {{frefs:sec}}       a link to those figures: "Figure N" or "Figures N–M"

How a count links (section 3.5 of the page): a count in the corpus run (run 2) links to an exact-spelling search of
the corpus limited to the books counted; a count in another run links to a row of the "where" table, which lists the
pages of the stored files where the string occurs. Every such link is checked by tests/check_report_links.py.
"""
import html
import re
from pathlib import Path

TEMPLATE = Path(__file__).with_name("sarvam_report.html")
CODE = "https://github.com/beniza/gpura-corpus/blob/main/pipeline/tools/sarvam_requirements.py"
NTE_FILE = "https://github.com/beniza/gpura-corpus/blob/main/data/sarvam-nte.json"
DOC = "https://docs.google.com/document/d/1DLaEoWqczR5_Lf6sSm3hePmTB2tBbJHTGiAF7WMbuxU/edit"   # the requirements document (public)
SHEET = "https://docs.google.com/spreadsheets/d/1a7KDH8E4N3S_j8-d387wSTopSpTAo7D3moB0tEXxDzE/edit"   # its "unicode test" sheet (public)
CORPUS_PREFIX = "sarvam_export_"
NEWTON = "1957-sir-isaac-newton"
PACHU = "1877-kerala-bhashavyakaranam-glp"
TOKEN = re.compile(r"\{\{(?:(table|tref|examples|frefs):)?([\w.-]+)\}\}")
ML_RUN = re.compile("([ഀ-ൿ‌‍]+(?:[ ‌‍]+[ഀ-ൿ]+)*)")


def esc(s):
    return html.escape("" if s is None else str(s), quote=True)


def mlw(s):
    """Escape s and put each run of Malayalam in a lang="ml" span (the Malayalam font and the old/new script
    switch apply to those)."""
    return ML_RUN.sub(r'<span lang="ml">\1</span>', esc(s))


def ml(s):
    return f'<span lang="ml">{esc(s)}</span>'


def num(n):
    return f"{n:,}" if isinstance(n, int) else esc(n)


def rate(n, pages):
    """n per 1,000 pages, to whole numbers (one decimal below 10)."""
    if not pages:
        return "–"
    v = n * 1000 / pages
    return f"{v:,.0f}" if v >= 10 or v == 0 else f"{v:.1f}"


def times(n):
    return "once" if n == 1 else "twice" if n == 2 else f"{n:,} times"


class Page:
    def __init__(self, d):
        self.d = d
        self.runs = d["runs"]
        self.R = {r["id"]: r for r in self.runs}
        self.corpus_run = next(r["id"] for r in self.runs if r["prefix"] == CORPUS_PREFIX)
        self.where = []                      # rows of the "where" table, in order of first use
        self.where_ids = {}
        self.tnum, self.fnum = {}, {}        # table id -> number; section -> (first, last) figure number
        self.links = 0

    # ---- names
    def book(self, s):
        return self.d["books"].get(s, {}).get("short") or s

    def run_short(self, rid):
        return {"run1": "Run 1", "run2": "Run 2"}.get(rid, self.R[rid]["short"])

    # ---- linked counts
    def ev(self, q, book=None):
        k = f"{q}|{book or ''}"
        if k not in self.d["evidence"]:
            raise KeyError(f"no evidence entry for {k!r}: register it in sarvam_requirements.py")
        return self.d["evidence"][k]

    def count(self, n, q, book=None, rid=None, text=None):
        """n (or text) linked to the evidence for the string q in run rid (default: the corpus run)."""
        rid = rid or self.corpus_run
        e = self.ev(q, book)
        r = e["runs"][rid]
        scope = self.book(book) if book else "the books of the run"
        shown = text if text is not None else num(n)
        if "search" in r:
            other = r["search_lines"] - r["search_lines_sarvam"]
            t = (f"Exact-spelling search for {q} in {scope}: {r['search_lines']:,} lines of the corpus text"
                 + (f", {other:,} of them not Sarvam's (Tesseract or an AI reading)" if other else ""))
            a = f'<a href="{esc(r["search"])}" title="{esc(t)}">{shown}</a>'
            f = r.get("first")
            if f:                   # the search finds no line of Sarvam's: also link where the string first occurs
                why = ("on a line not placed on the scan" if f["kind"] == "page" else "")
                a += (f' <a class="first" href="{esc(f["href"])}" title="{esc(f"First occurrence, {why}".strip(", "))}">'
                      f'(p.&nbsp;{f["page"]})</a>')
            return a
        k = f"{rid}|{q}|{book or ''}"
        if k not in self.where_ids:
            self.where_ids[k] = f"w{len(self.where) + 1}"
            self.where.append((self.where_ids[k], rid, q, book, r))
        t = f"Where {q} occurs in {self.run_short(rid)}'s files ({scope})"
        return f'<a href="#{self.where_ids[k]}" title="{esc(t)}">{shown}</a>'

    # ---- tables and figures
    def table(self, tid, caption, head, rows, note=None, cls=""):
        """head: [(html, numeric)]; rows: [[cell]], a cell being html or (html, numeric); the first cell of a row is
        its header (th scope=row) unless the row starts with None."""
        n = self.tnum[tid]
        h = "".join(f'<th scope="col"{" class=num" if isnum else ""}>{t}</th>' for t, isnum in head)
        body = []
        for row in rows:
            cells = []
            for i, c in enumerate(row):
                t, isnum = (c if isinstance(c, tuple) else (c, False))
                tag = "th scope=\"row\"" if i == 0 else "td"
                cells.append(f'<{tag}{" class=num" if isnum else ""}>{t}</{tag.split()[0]}>')
            body.append("<tr>" + "".join(cells) + "</tr>")
        cap = f"Table {n}. {caption}" + (f"<small>{note}</small>" if note else "")
        return (f'<div class="tw{(" " + cls) if cls else ""}"><table id="tbl-{tid}"><caption>{cap}</caption>'
                f"<thead><tr>{h}</tr></thead><tbody>{''.join(body)}</tbody></table></div>")

    def tref(self, tid):
        return f'<a href="#tbl-{tid}">Table {self.tnum[tid]}</a>'

    def frefs(self, sec):
        a, b = self.fnum[sec]
        if b < a:
            raise KeyError(f"no figures in section {sec}")
        return (f'<a href="#fig-{a}">Figure {a}</a>' if a == b else
                f'<a href="#fig-{a}">Figures {a}</a>–<a href="#fig-{b}">{b}</a>')


def status(s):
    return f'<span class="status {esc(s)}">{esc(s)}</span>'


# ---------------------------------------------------------------- the examples

def link_label(l, run_short):
    if not l:
        return ""
    if l["kind"] == "line":
        return f'<a href="{esc(l["href"])}">corpus line {esc(l["line_id"])}</a>'
    if l["kind"] == "page":
        return f'<a href="{esc(l["href"])}">its page in the reader</a> <span class="muted">({esc(l["why"])})</span>'
    f = l["file"].rsplit("/", 1)[-1]
    return f'<a href="{esc(l["href"])}">{"line " + str(l["ln"]) + " of " if l.get("ln") else ""}{esc(f)}</a>'


def figure(P, e, n):
    d = P.d
    where = f"{P.book(e['book'])}, viewer page {e['page']}"     # (printed page numbers come from OCR: not shown)
    img = ""
    if e.get("crop"):
        c = e["crop"]
        img = (f'<img loading="lazy" src="{esc(c["url"])}" width="{c["w"]}" height="{c["h"]}"'
               f'{" class=tall" if c["h"] > 400 else ""} alt="Scan crop from Gpura: {esc(where)} ({esc(e["crop_of"])})">')
    rows = []
    for rid, outs in e["outputs"].items():
        name = P.run_short(rid)
        if e["section"] in ("invented", "merged"):
            shown = outs[:4]
            cell = "<ol class=\"lines\">" + "".join(
                f'<li>{ml(x["word"])}{(" · " + link_label(x.get("link"), name)) if x.get("link") else ""}</li>' for x in shown) + "</ol>"
            if len(outs) > 4:
                cell += f'<span class="muted">{len(outs):,} lines in all</span>'
        else:
            cell = "<br>".join(
                ml(x["word"]) + (f' <span class="cp">{esc(x["cps"])}</span>' if x.get("cps") else "") +
                (f'<span class="nm">{esc(x["names"])}</span>' if x.get("names") else "") +
                (f'<br><span class="muted">See {link_label(x.get("link"), name)}</span>' if x.get("link") else "")
                for x in outs)
        rows.append(f'<tr><th scope="row">{esc(name)}</th><td>{cell}</td></tr>')
    exp = e.get("expected") or {}
    rows.append(f'<tr><th scope="row">Expected</th><td>{mlw(exp.get("text"))}'
                + (f' <span class="cp">{esc(exp["cps"])}</span>' if exp.get("cps") else "")
                + (f'<span class="nm">{esc(exp["names"])}</span>' if exp.get("names") else "") + "</td></tr>")
    corpus = (f'<a href="{esc(e["corpus"])}">Corpus line {esc(e["line_id"])}</a>' if e.get("line_id") else
              f'<a href="{esc(e["corpus"])}">Corpus page {e["page"]}</a> <span class="muted">(no line: page only)</span>')
    links = [corpus, f'<a href="{esc(e["gpura"])}">Gpura page {e["page"]}</a>']
    if e.get("crop"):
        links.append(f'<a href="{esc(e["crop"]["url"])}">Scan crop (IIIF)</a>')
    return (f'<figure class="ex" id="fig-{n}"><span id="{esc(e["id"])}"></span>{img}<figcaption>'
            f'<p class="ex-title"><b>Figure {n}.</b> <span>{mlw(e["title"])}</span> {status(e["status"])}</p>'
            f'<p class="muted" style="margin:0">{esc(where)}{", line " + esc(e["line_id"]) if e.get("line_id") else ""}</p>'
            f'<div class="tw"><table><caption class="visually-hidden">Figure {n}: output of each run and the expected '
            f'sequence</caption><tbody>{"".join(rows)}</tbody></table></div>'
            + (f'<p class="note">{mlw(e["note"])}</p>' if e.get("note") else "")
            + f'<p class="links">{"".join(links)}</p></figcaption></figure>')


# ---------------------------------------------------------------- the context

def context(P):
    d = P.d
    R = P.R
    r1, r2 = R["run1"], R["run2"]
    S1, S2 = d["summary"]["run1"], d["summary"]["run2"]
    p1, p2 = r1["pages"], r2["pages"]
    C = P.corpus_run
    c = {}
    c["generated"] = esc(d["generated"])
    c["code_url"] = esc(CODE)
    c["nte_file_url"] = esc(NTE_FILE)
    c["r1_pages"], c["r2_pages"] = num(p1), num(p2)
    c["r1_books"], c["r2_books"] = num(len(r1["books"])), num(len(r2["books"]))
    fmt_dates = lambda a: esc(a[0]) if a[0] == a[1] else f"{esc(a[0])} to {esc(a[1])}"
    c["r1_dates"], c["r2_dates"] = fmt_dates(r1["created"]), fmt_dates(r2["created"])
    c["newton_pages"] = num(r2["books"][NEWTON])
    c["big2_pages"] = num(r2["books"][NEWTON] + r2["books"][PACHU])

    # S-01
    for rid, S, pg in (("run1", S1, p1), ("run2", S2, p2)):
        k = rid[-1]
        c[f"s01_r{k}_na"] = P.count(S["nta_kind_na_virama_rra"], "ന്റ", rid=rid)
        c[f"s01_r{k}_notsheet"] = num(S["nta_not_in_sheet"])
        c[f"s01_r{k}_sheet_e"] = P.count(S["nta_seq_chillu_e_rra"], "ൻെറ", rid=rid, text=times(S["nta_seq_chillu_e_rra"]))
        c[f"s01_r{k}_notsheet_rate"] = rate(S["nta_not_in_sheet"], pg)
    c["s01_r2_nta"] = f'<a href="#tbl-nta_seq">{num(S2["nta"])}</a>'
    c["s01_r1_nta"] = f'<a href="#tbl-nta_seq">{num(S1["nta"])}</a>'
    # the one at-scale figure: data.json's own estimate (pages_gpura pages at run 2's rate), in millions
    if d["pages_gpura"] != 1_200_000:
        raise ValueError("the template's at-scale sentence says 1.2 million pages; data.json has " + str(d["pages_gpura"]))
    c["s01_scale"] = f"{S2['at_scale_nta_not_in_sheet'] / 1e6:.1f} million"
    nf = d["nte_file"]
    c["nte_total"], c["nte_with_line"] = num(nf["total"]), num(nf["with_line"])
    for key, form in (("nte_na", "ന്റെ"), ("nte_rre", "ൻറെ"), ("nte_virama", "ൻ്റെ"), ("nte_sheet", "ൻെറ")):
        c[key] = P.count(nf["by_form"][form], form)

    # S-02
    for rid, S, pg in (("run1", S1, p1), ("run2", S2, p2)):
        k = rid[-1]
        c[f"s02_r{k}_virama"] = P.count(S["tta_kind_rra_virama_rra"], "റ്റ", rid=rid)
        c[f"s02_r{k}_rr"] = P.count(S["tta_kind_rra_rra"], "ററ", rid=rid)
        c[f"s02_r{k}_rate"] = rate(S["tta"], pg)
        c[f"s02_r{k}_virama_rate"] = rate(S["tta_kind_rra_virama_rra"], pg)
        c[f"r{k}_respelled"] = f'<a href="#tbl-respelled">{num(S["respelled"])}</a>'
        L = {o["word"]: o["n"] for o in d["leibniz"]["exact"][rid]}
        n_rr, n_rvr = L.get("ലിബ്നിററ്സ്", 0), L.get("ലിബ്നിറ്റ്സ്", 0)
        c[f"leib_rr_r{k}"] = P.count(n_rr, "ലിബ്നിററ്സ്", NEWTON, rid, text=times(n_rr))
        c[f"leib_rvr_r{k}"] = P.count(n_rvr, "ലിബ്നിറ്റ്സ്", NEWTON, rid, text=times(n_rvr))
    THOZ = "1965-01-jan-19-thozhilali"
    tw = d["thozhilali"]["words"][C]
    c["thoz_words"] = ", ".join(ml(o["word"]) + " " + P.count(o["n"], o["word"], THOZ, text=f'{o["n"]}×') for o in tw)

    # S-03a
    pre = lambda r: {s: b for s, b in r["by_book"].items() if b["reph_candidates"] is not None}
    for rid, S, r in (("run1", S1, r1), ("run2", S2, r2)):
        k = rid[-1]
        c[f"s03_r{k}_u0d4e"] = P.count(S["u0d4e"], "ൎ", rid=rid)
        c[f"s03_r{k}_cand"] = f'<a href="#tbl-reph_words">{num(S["reph_candidates_pre1950"])}</a>'
    c["s03_pre_books"] = {3: "three", 2: "two", 1: "one"}.get(S2["pre1950_books"], num(S2["pre1950_books"]))
    c["s03_r2_cand_words"] = num(S2["reph_candidate_words_pre1950"])
    c["s03_r2_cand_pages"] = num(S2["pre1950_pages"])
    c["s03_r2_cand_rate"] = rate(S2["reph_candidates_pre1950"], S2["pre1950_pages"])

    # S-03b
    DR = d["dropped_reph"]["runs"]
    tot = lambda rid, k: sum(b[k] for b in DR[rid].values())
    for rid, pg in (("run1", p1), ("run2", p2)):
        k = rid[-1]
        c[f"s03b_r{k}_n"] = f'<a href="#tbl-s03b_all">{num(tot(rid, "n"))}</a>'
        c[f"s03b_r{k}_rate"] = rate(tot(rid, "n"), pg)
    c["s03b_r2_words"] = num(len({o["word"] for b in DR["run2"].values() for o in b["occurrences"]}))   # each word once, across books
    c["s03b_r2_pages"] = num(tot("run2", "pages_with"))
    nt = tot("run1", "tesseract") + tot("run2", "tesseract")
    c["s03b_tess"] = "none" if nt == 0 else num(nt)
    c["s03b_all"] = num(tot("run1", "n") + tot("run2", "n"))
    nd = sum(1 for e in d["examples"] if e["section"] == "reph_dropped" and e.get("dropped"))
    c["s03b_examples"] = {10: "ten"}.get(nd, num(nd))

    # S-04
    for rid, S, pg in (("run1", S1, p1), ("run2", S2, p2)):
        k = rid[-1]
        c[f"s04_r{k}_newton3"] = num(S["below_lines_newton3"])
        c[f"s04_r{k}_below"] = num(S["below_lines"])
        c[f"s04_r{k}_below_pages"] = num(S["below_pages"])
        c[f"s04_r{k}_p158"] = num(S["newton_p158_lines"])
        c[f"s04_r{k}_desc"] = num(S["describes"])
        c[f"s04_r{k}_below_rate"] = rate(S["below_pages"], pg)
        c[f"s04_r{k}_rep_rate"] = rate(S["repeated_pages"], pg)
    c["s04_r2_rep_pages"], c["s04_r2_rep_lines"], c["s04_r2_rep_max"] = (
        num(S2["repeated_pages"]), num(S2["repeated_lines"]), num(S2["repeated_max"]))
    c["s04_r2_p158_unclear"] = num(S2["newton_p158_unclear"])

    # S-05
    for rid, S, pg in (("run1", S1, p1), ("run2", S2, p2)):
        k = rid[-1]
        c[f"s05_r{k}_chars"] = f'<a href="#tbl-scripts_all">{num(S["other_script_chars"])}</a>'
        c[f"s05_r{k}_pages"] = num(S["other_script_pages"])
        sc = S["other_scripts"]
        c[f"s05_r{k}_scripts"] = esc(", ".join(sc[:-1]) + " and " + sc[-1] if len(sc) > 1 else "".join(sc))
        c[f"s05_r{k}_rate"] = rate(S["other_script_pages"], pg)

    # S-06
    c["s06_changed"] = {4: "all four", 3: "three of the four", 2: "two of the four", 1: "one of the four",
                        0: "none of the four"}[d["summary"]["newton_table"]["rows_changed"]["run2"]]
    # the pass table in one phrase
    parts = []
    for p in d["pass"]:
        ok = sum(1 for x in p["rows"] if x["ok"])
        parts.append(f"{P.run_short(p['run']).lower()} passes {ok} of {len(p['rows'])} criteria")
    c["pass_summary"] = esc("; ".join(parts))

    # S-07
    for rid, S in (("run1", S1), ("run2", S2)):
        k = rid[-1]
        c[f"s07_r{k}_merged"] = num(S["merged_blocks"])
        c[f"s07_r{k}_ndhra"] = P.count(S["ndhra"], "ന്ധ്ര", rid=rid, text=times(S["ndhra"]))
        c[f"s07_r{k}_ndhRa"] = P.count(S["ndhRa"], "ന്ധ്റ", rid=rid, text="never" if not S["ndhRa"] else times(S["ndhRa"]))
    c["s07_r2_merged_rate"] = rate(S2["merged_blocks"], p2)
    c["s07_r2_samv_rate"] = rate(S2["samvruthokaram"], p2)

    # S-08
    for rid, S in (("run1", S1), ("run2", S2)):
        k = rid[-1]
        c[f"s08_r{k}_tables"], c[f"s08_r{k}_cells"] = num(S["table_blocks"]), num(S["table_cells"])
    c["s08_r2_nolines"] = f'<a href="#tbl-nolines">{num(S2["nolines_pages_with_text"])}</a>'
    c["s08_r2_nolines_lines"] = num(S2["nolines_unplaced"])
    c["s08_r2_nolines_rate"] = rate(S2["nolines_pages_with_text"], p2)
    c["s08_r2_tables_rate"] = rate(S2["table_blocks"], p2)
    pc = next(x for x in d["layout"]["coverage"] if x["run"] == "run2" and x["book"] == PACHU)
    c["s08_pachu_pages"], c["s08_pachu_total"] = num(pc["pages"]), num(pc["pages_total"])
    c["s08_pachu_first"] = num(pc["export_page_1_canvas"] or pc["first_canvas"])

    # limitations
    old = sorted({(e["book"], e["page"]) for e in d["examples"] for rid, outs in e["outputs"].items() if rid != C
                  for x in outs if x.get("link") and x["link"]["kind"] == "file" and not x["link"].get("ln")})
    c["r1_noline_pages"] = ("One stored run-1 file was written in an older format ("
                            + ", ".join(f"{esc(P.book(s))} p. {p}" for s, p in old)
                            + "), so its links open the file without a line number.") if old else ""
    return c


# ---------------------------------------------------------------- the tables

def tables(P):
    d = P.d
    R = P.R
    runs = P.runs
    C = P.corpus_run
    T = {}
    rh = [(esc(P.run_short(r["id"])), True) for r in runs]

    # 1. books
    books = sorted({s for r in runs for s in r["books"]})
    rows = []
    for s in books:
        b = d["books"][s]
        rows.append([f'<a href="{esc(b["corpus"])}">{esc(P.book(s))}</a>', esc(b.get("date") or "")]
                    + [(num(r["books"].get(s, 0)) if r["books"].get(s) else "–", True) for r in runs]
                    + [(num(b.get("pages_total") or 0), True)])
    rows.append(["All", ""] + [(num(r["pages"]), True) for r in runs] + [("", True)])
    T["books"] = P.table("books", "The books and the pages each run covers",
                         [("Book", False), ("Date", False)] + [(f"{h} pages", True) for h, _ in rh] + [("Pages in the book", True)], rows)

    # the test sheet, in full: NTA and TTA with each vowel sign, side by side and stacked; then the dot reph
    def sq(x):
        return f'{ml(x["seq"])} <span class="cp">{esc(x["cps"])}</span>'
    rows = []
    for name, sh in (("NTA", d["sheet_nta"]), ("TTA", d["sheet_tta"])):
        for i, label in enumerate(sh["labels"]):
            rows.append([f"{name}: {esc(label)}", sq(sh["side"][i]), sq(sh["stacked"][i])])
    rp = d["sheet_reph"]
    rows.append(["Dot reph (section 3, “Repham”)", f'{ml(rp["seq"])} <span class="cp">{esc(rp["cps"])}</span>',
                 "– (the sheet gives one entry)"])
    T["sheet"] = P.table("sheet", "The test sheet: the code-point sequence expected for each printed shape",
                         [("Row (the sheet's label)", False), ("Side-by-side print", False), ("Stacked print", False)], rows,
                         note="Reproduced in full from the sheet <a href=\"" + SHEET + "\">“unicode test”</a>, the "
                              "reference for expected sequences in Gpura's requirements document <a href=\"" + DOC +
                              "\">“Malayalam OCR requirements for Sarvam Akshar”</a>: section 1 "
                              "(NTA), section 2 (TTA) and section 3 (the dot reph). The labels are the sheet's own "
                              "transliterations: e and E are the short and long e, o and O the short and long o, and "
                              "“v2” is a second way of writing au.")

    # summary
    S = d["summary"]
    srow = lambda sid, name, st, measure, vals: [f'<a href="#{sid.lower()}">{sid}</a>', f"{mlw(name)}<span class=nm>{esc(measure)}</span>",
                                                 " ".join(status(x) for x in st)] + [(v, True) for v in vals]
    dr = d["dropped_reph"]["runs"]
    rows = [
        srow("S-01", "NTA mapping", ["confirmed"], "NTA sequences in neither column of the test sheet", [num(S[r["id"]]["nta_not_in_sheet"]) for r in runs]),
        srow("S-02", "TTA mapping", ["measured"], "words spelled two or more ways in one book (NTA or TTA)", [num(S[r["id"]]["respelled"]) for r in runs]),
        srow("S-03a", "Dot reph converted to ർ", ["confirmed"], "U+0D4E in the output", [num(S[r["id"]]["u0d4e"]) for r in runs]),
        srow("S-03b", "Dot reph dropped", ["suspected"], "words flagged by the corpus check", [num(sum(b["n"] for b in dr[r["id"]].values())) for r in runs]),
        srow("S-04", "Invented text", ["confirmed"], "lines below the last printed line", [num(S[r["id"]]["below_lines"]) for r in runs]),
        srow("S-05", "Wrong script", ["confirmed"], "characters from other Indic scripts", [num(S[r["id"]]["other_script_chars"]) for r in runs]),
        srow("S-06", "Run-to-run instability", ["measured"], "Newton table words split differently from the document", [num(S["newton_table"]["rows_changed"][r["id"]]) + " of 4" for r in runs]),
        srow("S-07", "Merged lines, conjuncts, older forms", ["suspected"], "paragraph blocks with lines merged or missing", [num(S[r["id"]]["merged_blocks"]) for r in runs]),
        srow("S-08", "Layout", ["measured"], "table cells returned instead of lines", [num(S[r["id"]]["table_cells"]) for r in runs]),
    ]
    T["summary"] = P.table("summary", "The findings, with the main count in each run",
                           [("ID", False), ("Issue and measure", False), ("Status", False)] + rh, rows)

    # S-01
    def mrow(label, key, q=None, rate_of=True):
        cells = [label]
        for r in runs:
            n = S[r["id"]][key] if isinstance(key, str) else key(r)
            v = P.count(n, q, rid=r["id"]) if q else num(n)
            cells += [(v, True), (rate(n, r["pages"]), True)]
        return cells
    head = [("Measure", False)] + [h for r in runs for h in ((esc(P.run_short(r["id"])), True), ("per 1,000 pages", True))]
    pass_of = {p["run"]: {x["id"]: x for x in p["rows"]} for p in d["pass"]}
    T["s01"] = P.table("s01", "S-01: NTA sequences in each run", head, [
        mrow('<a href="#tbl-nta_seq">NTA sequences in the output</a>', "nta"),
        mrow("of these, in neither column of the test sheet", "nta_not_in_sheet"),
        mrow(f'{ml("ന്റ")} type (0D28 0D4D 0D31), not in the sheet', "nta_kind_na_virama_rra", "ന്റ"),
        mrow(f'{ml("ൻറെ")} (0D7B 0D31 0D46), not in the sheet', "nta_seq_chillu_rra_e", "ൻറെ"),
        mrow(f'{ml("ൻ്റ")} type (0D7B 0D4D 0D31), the sheet\'s stacked column', "nta_kind_chillu_virama_rra", "ൻ്റ"),
        mrow(f'{ml("ൻെറ")} (0D7B 0D46 0D31), the sheet\'s side-by-side form', "nta_seq_chillu_e_rra", "ൻെറ"),
        ["Checked Newton lines returned as " + ml("ൻെറ")] + [c for r in runs for c in ((esc(pass_of[r["id"]]["sheet"]["measure"]), True), ("", True))],
    ], note="Counts link to the evidence (section 3.5). The test sheet is in " + P.tref("sheet") + ". The ൻറെ row counts that sequence exactly; a type counts every sequence of that kind.")

    # S-02
    T["s02"] = P.table("s02", "S-02: TTA sequences in each run", head, [
        mrow('<a href="#tbl-tta_seq">TTA sequences in the output</a>', "tta"),
        mrow(f'{ml("റ്റ")} type (0D31 0D4D 0D31), stacked', "tta_kind_rra_virama_rra", "റ്റ"),
        mrow(f'{ml("ററ")} type (0D31 0D31), side by side', "tta_kind_rra_rra", "ററ"),
        mrow(f'{ml("റെറ")} type: റ, vowel sign, റ', "tta_kind_rra_sign_rra"),
        mrow('<a href="#tbl-respelled">Words spelled two or more ways in one book</a> (NTA or TTA)', "respelled"),
    ])

    # S-03b by book
    rows = []
    for r in runs:
        for s, b in dr[r["id"]].items():
            if not b["pages"]:
                continue
            rows.append([esc(P.book(s)), esc(P.run_short(r["id"])), (num(b["pages"]), True),
                         (f'<a href="#d-{r["id"]}-{s}">{num(b["n"])}</a>' if b["n"] else "0", True), (num(b["words"]), True),
                         (num(b["tesseract"]), True), (rate(b["n"], b["pages"]), True)])
    T["s03b"] = P.table("s03b", "S-03b: words flagged as having lost a dot reph or ർ, by book and run",
                        [("Book", False), ("Run", False), ("Pages", True), ("Flagged", True), ("Words", True),
                         ("Also by Tesseract", True), ("per 1,000 pages", True)], rows,
                        note="All suspected. Flagged: occurrences found by the corpus check; each links to its rows in "
                             + P.tref("s03b_all") + ".")

    # S-04
    T["s04"] = P.table("s04", "S-04: text that is not on the page", head, [
        mrow("Lines below the last printed line, all books", "below_lines"),
        mrow("Pages with such lines", "below_pages"),
        mrow("of the lines, on Newton pp. 37, 126 and 135", "below_lines_newton3"),
        mrow("Pages with one line returned 10 or more times", "repeated_pages"),
        mrow("Lines on those pages that repeat", "repeated_lines"),
        mrow("Newton p. 158 (no printed line found): lines returned", "newton_p158_lines"),
        mrow("Descriptions of pictures in text blocks (lines)", "describes"),
    ])

    # S-05 by book
    rows = []
    for r in runs:
        for s, b in r["by_book"].items():
            o = b["other_scripts"]
            if not o:
                continue
            by = sorted({sc for x in o for sc in x["scripts"]})
            rows.append([esc(P.book(s)), esc(P.run_short(r["id"])), (num(sum(x["n"] for x in o)), True),
                         (num(len({x["page"] for x in o})), True), esc(", ".join(by))])
    T["scripts"] = P.table("scripts", "S-05: characters from other Indic scripts, by book and run",
                           [("Book", False), ("Run", False), ("Characters", True), ("Pages", True), ("Scripts", False)], rows)

    # S-05 every occurrence
    rows = []
    for r in runs:
        for s, b in r["by_book"].items():
            for x in b["other_scripts"]:
                l = x.get("link")
                rows.append([esc(P.book(s)), esc(P.run_short(r["id"])), (num(x["page"]), True),
                             f'{esc(x["chars"])} <span class="cp">{esc(x["cps"])}</span><span class="nm">{esc(", ".join(x["scripts"]))}</span>',
                             mlw(x["text"]), link_label(l, P.run_short(r["id"]))])
    T["scripts_all"] = P.table("scripts_all", "S-05: every line with a character from another Indic script",
                               [("Book", False), ("Run", False), ("Page", True), ("Characters", False), ("Line as returned", False), ("Link", False)], rows)

    # S-06 Newton table
    nt = d["newton_table"]
    forms = nt["forms"]
    rows = []
    for row in nt["rows"]:
        stem = row["word"][:-len("ന്റെ")]
        for i, (src, label) in enumerate([("doc", "The document")] + [(r["id"], P.run_short(r["id"])) for r in runs]):
            v = row[src]
            cells = [(ml(row["word"]) + f' <span class="muted">/{esc(row["roman"])}/ ({esc(row["gloss"])})</span>') if i == 0 else "", esc(label)]
            for f, n in zip(forms, v):
                cells.append((num(n) if src == "doc" else P.count(n, stem + f["seq"], NEWTON, src), True))
            cells.append((num(sum(v)), True))
            rows.append(cells)
    T["newton"] = P.table("newton", "S-06: four words in the Newton book by the form of their -nte ending: the document's figures, run 1 and run 2",
                          [("Word", False), ("Counted by", False)] + [(f'{ml(f["seq"])}<span class="nm">{esc(f["cps"])}</span>', True) for f in forms] + [("All", True)],
                          rows, note="Each count of a run links to the exact word in the Newton book.")

    # S-07 older forms
    keys = [("samvruthokaram ു്", "ു്"), ("old AU sign ൌ (0D4C)", "ൌ"), ("AU length mark ൗ (0D57)", "ൗ"),
            ("dot reph ൎ (0D4E)", "ൎ"), ("ന്ധ്ര", "ന്ധ്ര"), ("ന്ധ്റ", "ന്ധ്റ")]
    rows = []
    for k, q in keys:
        cells = [mlw(k)]
        for r in runs:
            n = r["old_forms"].get(k, 0)
            cells += [(P.count(n, q, rid=r["id"]), True), (rate(n, r["pages"]), True)]
        rows.append(cells)
    for k in ("atomic chillus (0D7A-0D7F)", "chillu with ZWJ (്‍)", "text not in NFC (lines)"):
        cells = [mlw(k)]
        for r in runs:
            n = r["old_forms"].get(k, 0)
            cells += [(num(n), True), (rate(n, r["pages"]), True)]
        rows.append(cells)
    T["old"] = P.table("old", "S-07: older letter forms and conjuncts in the output, all books", head, rows,
                       note="Places to check on the scan, not errors in themselves.")

    # S-08 placed / unplaced
    rows = []
    for u in d["layout"]["unplaced"]:
        nl = [x for x in d["layout"]["nolines"] if x["book"] == u["book"]]
        rows.append([esc(P.book(u["book"])), (num(u["placed"]), True), (num(u["unplaced"]), True),
                     (num(len(nl)), True), (num(sum(1 for x in nl if x["sarvam_lines"])), True)])
    T["placed"] = P.table("placed", "S-08: run-2 lines placed on a printed line, by book",
                          [("Book", False), ("Lines on a printed line", True), ("Lines on no printed line", True),
                           ("Pages with no printed line found", True), ("of these, with Sarvam text", True)], rows)

    # P2
    p2 = d["p2"]
    yes = lambda k: "; ".join(f"{P.run_short(r['id'])}: {'yes' if p2[r['id']][k] else 'no'}" for r in runs)
    T["p2"] = P.table("p2", "P2 requests and what the output carries today", [("Request", False), ("In the output today", False)], [
        ["Text for each printed line, with its coordinates", f"Coordinates for blocks only ({yes('line_coordinates')})"],
        ["A confidence score per line or word", f"One score per block ({yes('block_confidence')})"],
        ["Modern spelling, if offered, as a separate field", f"No separate field ({yes('normalised_field')})"],
        ["Documentation of any normalisation the model applies", "None found"],
        ["A model version that archives can record", f"No model or version field ({yes('model_version')})"],
        ["A request flag for diplomatic (as-printed) output", "Not offered"],
    ], note="Fields in the output: " + " ".join(
        f"{esc(P.run_short(r['id']))}: top {esc(', '.join(p2[r['id']]['fields']['top']))}; page {esc(', '.join(p2[r['id']]['fields']['page']))}; "
        f"block {esc(', '.join(p2[r['id']]['fields']['block']))}." for r in runs))

    # pass criteria
    LABEL = {"sheet": ("S-01", "The ten checked Newton lines return ൻെറ"),
             "one_spelling": ("S-01, S-02", "Each word spelled one way within a book (NTA and TTA)"),
             "reph": ("S-03a", "The checked Balavyakaranam lines return U+0D4E"),
             "dropped": ("S-03b", "The checked dropped reph is returned, and no word is flagged"),
             "blank": ("S-04", "No text below the last printed line on Newton pp. 37, 126 and 135"),
             "repeated": ("S-04", "No page with one line returned 10 or more times"),
             "script": ("S-05", "No character of another script unless printed"),
             "stable": ("S-06", "The four Newton table words each come back in one form"),
             "merged": ("S-07", "No paragraph block with lines merged or missing"),
             "lines": ("S-08", "Coordinates for each printed line")}
    order = ["sheet", "one_spelling", "reph", "dropped", "blank", "repeated", "script", "stable", "merged", "lines"]
    rows = []
    for k in order:
        sid, label = LABEL[k]
        cells = [esc(sid), mlw(label)]
        for p in d["pass"]:
            x = next(y for y in p["rows"] if y["id"] == k)
            cells.append(f'<span class="{"ok" if x["ok"] else "fail"}">{"pass" if x["ok"] else "fail"}</span>: '
                         f'{esc(x["measure"])}<span class="nm">{mlw(x["detail"])}</span>')
        rows.append(cells)
    T["pass"] = P.table("pass", "Pass criteria, scored on each run",
                        [("Issue", False), ("Criterion", False)] + [(esc(P.run_short(p["run"])), False) for p in d["pass"]], rows)

    # appendix: every NTA / TTA sequence
    def seq_table(tid, caption, seqs, key):
        rows = []
        for q in seqs:
            cells = [ml(q["seq"]), f'<span class="cp">{esc(q["cps"])}</span><span class="nm">{esc(q["names"])}</span>',
                     esc(q["sheet"] or "neither")]
            for r in runs:
                cells.append((P.count(r[key].get(q["seq"], 0), q["seq"], rid=r["id"]), True))
            rows.append(cells)
        rows.append(["All", "", ""] + [(num(r[key + "_total"]), True) for r in runs])
        return P.table(tid, caption, [("Sequence", False), ("Code points", False), ("Test sheet column", False)] + rh, rows)
    T["nta_seq"] = seq_table("nta_seq", "Every NTA sequence in the output, with its code points and test-sheet column", d["nta_sequences"], "nta")
    T["tta_seq"] = seq_table("tta_seq", "Every TTA sequence in the output, with its code points and test-sheet column", d["tta_sequences"], "tta")

    # NTA kinds by book
    rows = []
    for s in books:
        for r in runs:
            b = r["by_book"].get(s)
            if not b:
                continue
            rows.append([esc(P.book(s)), esc(P.run_short(r["id"]))] + [(num(b["nta_kind"].get(k["id"], 0)), True) for k in d["nta_kinds"]]
                        + [(num(b["nta_total"]), True)])
    T["nta_books"] = P.table("nta_books", "NTA sequences by kind, book and run",
                             [("Book", False), ("Run", False)] + [(mlw(k["label"].split(" type")[0].split(" with")[0]), True) for k in d["nta_kinds"]] + [("All", True)],
                             rows, note="; ".join(mlw(k["label"]) for k in d["nta_kinds"]) + ".")

    # Leibniz
    words = []
    for r in runs:
        for o in d["leibniz"]["all"][r["id"]]:
            if o["word"] not in [w for w, _ in words]:
                words.append((o["word"], o["cps"]))
    rows = []
    for w, cp in words:
        cells = [ml(w), f'<span class="cp">{esc(cp)}</span>']
        for r in runs:
            n = next((o["n"] for o in d["leibniz"]["all"][r["id"]] if o["word"] == w), 0)
            cells.append((P.count(n, w, NEWTON, r["id"]), True))
        rows.append(cells)
    T["leibniz"] = P.table("leibniz", "Every spelling of Leibniz's name in the Newton book, as returned",
                           [("Word as returned", False), ("Code points", False)] + rh, rows)

    # respelled words
    rows = []
    for r in runs:
        for s, b in r["by_book"].items():
            for x in b["respelled_list"]:
                sp = " · ".join(
                    ml(y["word"]) + " " + (P.count(y["n"], y["word"], s, r["id"], text=f'{y["n"]}×') if r["id"] == C else
                                           f'<a href="{esc(y["href"])}" title="First occurrence, p. {y["page"]}">{y["n"]}×</a>')
                    for y in x["spellings"])
                rows.append([esc(P.book(s)), esc(P.run_short(r["id"])), sp])
    T["respelled"] = P.table("respelled", "Words spelled more than one way in one book (NTA or TTA only)",
                             [("Book", False), ("Run", False), ("Spellings, with counts", False)], rows,
                             note="Run 2 counts link to an exact-spelling search in that book; run 1 counts link to the first occurrence in the stored file.")

    # reph candidate words
    rows = []
    for r in runs:
        for s, b in r["by_book"].items():
            L = b["reph_candidates"]
            if L is None:
                continue
            tot = sum(x["n"] for x in L)
            shown = L[:15]
            words = ", ".join(ml(x["word"]) + " " + (P.count(x["n"], x["word"], s, text=f'{x["n"]}×') if r["id"] == C else f'{x["n"]}×') for x in shown)
            rows.append([esc(P.book(s)), esc(P.run_short(r["id"])), (num(b["pages"]), True), (num(tot), True), (num(len(L)), True),
                         words + (f' <span class="muted">and {len(L) - len(shown):,} more words in data.json</span>' if len(L) > len(shown) else "")])
    T["reph_words"] = P.table("reph_words", "S-03a: ർ directly before a consonant in books printed before 1950, the commonest words",
                              [("Book", False), ("Run", False), ("Pages", True), ("Places", True), ("Words", True), ("Commonest words", False)], rows,
                              note="Places to look on the scan for a printed dot reph; not confirmed cases.")

    # S-03b every occurrence
    rows = []
    for r in runs:
        for s, b in dr[r["id"]].items():
            for i, o in enumerate(b["occurrences"]):
                anchor = f' id="d-{r["id"]}-{s}"' if i == 0 else ""
                wcell = ml(o["word"])
                if r["id"] == C:
                    wcell = ml(o["word"]) + " " + P.count(None, o["word"], s, text="(search)")
                rows.append([f'<span{anchor}>{esc(P.book(s))}</span>', esc(P.run_short(r["id"])), (num(o["page"]), True), wcell,
                             ml(o["with_r"]) + f' <span class="muted">({o["other"]:,} in other books, {o["in_run"]:,} in the run)</span>',
                             esc(" and ".join(o["how"])), link_label(o["link"], P.run_short(r["id"]))])
    T["s03b_all"] = P.table("s03b_all", "S-03b: every word flagged by the dropped-reph checks: the list to confirm on the scan",
                            [("Book", False), ("Run", False), ("Page", True), ("Word as returned", False), ("With ർ put in", False),
                             ("Check", False), ("Link", False)], rows,
                            note="All suspected. What the page prints at each place (a dot reph or a chillu ർ) is to be read on the scan.")

    # pages with no printed line
    rows = []
    for x in d["layout"]["nolines"]:
        if not x["sarvam_lines"]:
            continue
        href = f'../read/?b={x["book"]}#p{x["page"]:03d}'
        rows.append([esc(P.book(x["book"])), (f'<a href="{esc(href)}">{x["page"]}</a>', True), (num(x["sarvam_lines"]), True), (num(x["unplaced"]), True)])
    T["nolines"] = P.table("nolines", "S-08: run-2 pages with Sarvam text but no printed line found by the corpus",
                           [("Book", False), ("Page (opens the page only)", True), ("Sarvam lines", True), ("Lines not shown", True)], rows)
    return T


def where_table(P):
    rows = []
    for wid, rid, q, book, r in P.where:
        pages = ", ".join(f'<a href="{esc(w["href"])}">{"" if book else esc(P.book(w["book"])) + " "}p.&nbsp;{w["page"]}</a>'
                          + (f" ×{w['n']}" if w["n"] > 1 else "") for w in r["where"])
        rows.append([f'<span id="{wid}">{ml(q)}</span>', esc(P.book(book) if book else "all books"), esc(P.run_short(rid)),
                     (num(r["n"]), True), f'<span class="where">{pages or "none"}</span>'])
    return P.table("where", "Where each run-1 string occurs in the stored files",
                   [("String", False), ("Books", False), ("Run", False), ("Occurrences", True), ("Pages, each linked to its first line", False)],
                   rows, note="Substring counts in the stored .txt lines; a string such as ൻറ is also counted inside ൻറെ.")


def render(d):
    tpl = TEMPLATE.read_text(encoding="utf-8")
    P = Page(d)
    # number the tables and figures in the order they appear
    n_t = n_f = 0
    for m in TOKEN.finditer(tpl):
        kind, name = m.group(1), m.group(2)
        if kind == "table":
            n_t += 1
            P.tnum[name] = n_t
        elif kind == "examples":
            k = sum(1 for e in d["examples"] if e["section"] == name)
            P.fnum[name] = (n_f + 1, n_f + k)
            n_f += k
    ctx = context(P)
    T = tables(P)
    T["where"] = where_table(P)            # last: it lists the run-1 counts linked above
    figs = {}
    for sec, (a, b) in P.fnum.items():
        ex = [e for e in d["examples"] if e["section"] == sec]
        figs[sec] = '<div class="examples">' + "".join(figure(P, e, a + i) for i, e in enumerate(ex)) + "</div>"

    def sub(m):
        kind, name = m.group(1), m.group(2)
        if kind == "table":
            return T[name]
        if kind == "tref":
            return P.tref(name)
        if kind == "examples":
            return figs[name]
        if kind == "frefs":
            return P.frefs(name)
        return ctx[name]
    out = TOKEN.sub(sub, tpl)
    missing = set(T) - set(P.tnum)
    if missing:
        raise KeyError(f"tables built but not in the template: {sorted(missing)}")
    stats = f"{n_t} tables, {n_f} figures, {out.count('href=')} links"
    return out, stats
