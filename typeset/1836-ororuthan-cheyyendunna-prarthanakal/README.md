# Ororuthan Thanicha Prathyekam Cheyyendunna Prarthanakal (1836): typeset edition

A XeLaTeX edition of the 1836 CMS Press (Kottayam) prayer book, made from Gpura's OCR. The OCR was made by Gemini
2.0 Flash, according to Gpura's own notice, and **has not been reviewed by a person**.

- `prarthanakal.pdf`: 57 pages, the title page plus one page for each of the 56 source pages.
- `prarthanakal.tex`: generated; don't edit it by hand.
- `build_edition.py`: writes the .tex from the OCR and, with `--build`, runs XeLaTeX twice and checks the log.
- `structure.json`: the layout of each page (headings, paragraph starts, rules, signature marks, footnote).
- `corrections.tsv`: every change made to the OCR text (see below).
- `compare-pNNN.png`: scan and typeset page side by side, at 150 dpi, for pages 2, 3, 7, 37, 42 and 55.

## Rebuilding

    set PYTHONUTF8=1
    python typeset/1836-ororuthan-cheyyendunna-prarthanakal/build_edition.py --build
    python .../build_edition.py --pages 2,3,42 --name sample --build    # a few pages only

Requirements:
- MiKTeX XeLaTeX and Python 3 with fontTools.
- The Rachana Institute of Typography's **Bailey 1.5.2**, loaded by file path:
  `C:/Users/BCS_Support/AppData/Local/Microsoft/Windows/Fonts/Bailey.ttf`. Set `BAILEY_FONT` to use another path.
  The font is not committed to this repository; install it or point `BAILEY_FONT` at a copy.
  The script stops if that file's version is not 1.5.x. It never loads the font by name, because NLCI's
  unrelated "Bailey" 0.202 has the same family name.
- Fallback fonts for the OCR noise: Nirmala UI, Segoe UI and Segoe UI Symbol. The English text on the title page
  is set in Latin Modern Roman.

Inputs, none of them changed by the build:
- `items/1836-ororuthan-cheyyendunna-prarthanakal/item.json`, used for the title page.
- `ocr/gpura_existing_NNNN.txt`, for the 25 encoded pages.
- `ocr/gpura_full.txt`, for the other 30 pages that have text. The script cleans it with the pipeline's own
  `clean_gpura_text`, which removes the model's preambles and code fences.

`gpura_full.txt` is git-ignored, so a fresh clone has to fetch it again with `pipeline/fetch/gpura.py` before
this edition will build.

## Layout

- **Page:** 110 × 180.3 mm, which is the scan's proportion (1286 × 2108 px). The text block is 90 mm wide.
- **Type:** Bailey 1.5.2, 15 pt on 21 pt leading. Headings use the same font with no bold. The title on p055 is
  set at 26 pt. Bailey is Rachana-based (Rachana Institute of Typography); it is not a copy of the 1836 type.
- **Lines:** one source page per typeset page, and one OCR line per typeset line, in the OCR's order.
  - Words split across lines stay split, and no hyphen is added.
  - Lines are flush left with no justification.
  - Headings, centred lines and short rules follow the scan. Paragraph starts are indented 1.6 em, as printed.
  - No line had to be shrunk to fit. The build logs any line it shrinks ("SHRUNK LINE"); there are none.
- **Grey type:**
  - Printed page numbers (running heads) at the top. Where the OCR had one, its text is kept, even when it's
    wrong (see "OCR errors"). Where it had none, the number was read from the scan (see below).
  - Signature marks (a 2, b, b3, C2 …) near the foot of the page.
  - The handwritten library marks on p001.
  - OCR noise in other scripts.
- **Scan page number:** at the foot of each page, on the right, in brackets, e.g. [42].
- **Page 23:** Gpura has no text for this page. It is a placeholder page that carries only its running head.
- **Title page:** made from item.json. The title there is Gpura's metadata title in modern spelling
  (പ്രാർത്ഥനകൾ), not the 1836 title-page text; the 1836 title page itself is source page 1.

## Changes to the OCR text (`corrections.tsv`)

Every change is one row: page, line (1-based over the non-blank lines of the cleaned page; 0 = a running head
added above line 1), the OCR text, the corrected text, and a note. The build stops if a row's OCR text no longer
matches the OCR, so every change can be traced and undone.

- **Dot-reph (ൎ, U+0D4E) restored: 114 lines, 118 marks, on 48 pages.**
  - The OCR contains no dot-reph at all: it drops every one. "പ്രാത്ഥന" stands for printed "പ്രാൎത്ഥന",
    "കത്താവ" for "കൎത്താവ", "സങ്കീത്തനം" for "സങ്കീൎത്തനം", and so on.
  - Each change was checked against the page image. Candidate patterns were only used to find places to look.
  - The reph is stored before the consonant it sits on (പ്രാൎത്ഥ = പ ് ര ാ ൎ ത ് ഥ), including where that
    consonant starts a new line (e.g. p007 l14 ൎത്താവിനെയൊ, p055 l7 ൎഗ്ഗത്തിലെ).
  - In two places the OCR had the modern chillu form ർ where the print has the dot-reph, and they were changed
    to ൎ like the others: p039 l8 കർത്താവെ and p043 l9 പ്രാർത്ഥിപ്പാൻ.
  - Bailey 1.5.2 draws ൎ as a tick above the consonant, like the print.
- **Uncertain: 1 spot, left as the OCR has it.** p007 l13: the OCR has ഭാഷയെയൊ where the print has ഭാൎയ്യയെയൊ.
  Here the letters themselves are misread (ഷ for യ്യ), so the reph can't be placed without changing other
  letters.
- **Running heads added from the scans: 35 pages.** These are pages 4, 6, 7, 9, 10, 11, 14, 15, 17, 18, 23, 24,
  27, 28, 30, 31, 34, 35, 37, 38, 39, 42, 43, 44, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55 and 56.
  - The OCR has a running head on 18 pages, often misread.
  - Pages 1–3 have no printed number.

No other OCR error was corrected.

## Display-only mapping of the "nta" ligature

The OCR spells "nta" two ways. Neither spelling, as Bailey draws it, looks like the print, which shows the e-sign
before ൻ, followed by റ. So, in the .tex only, both spellings are written as ൻെറ (0D7B 0D46 0D31). That is the
sequence Bailey draws in the printed shape, and the one the project's Sarvam requirements document uses for this
shape.

| OCR spelling | code points | occurrences | typeset as |
|---|---|---|---|
| ൻ്റെ | 0D7B 0D4D 0D31 0D46 | 142 | ൻെറ |
| ൻറെ | 0D7B 0D31 0D46 | 32 | ൻെറ |
| ൻ്റ before another vowel sign | 0D7B 0D4D 0D31 | 4 | ൻറ |

The OCR files and `corrections.tsv` keep the OCR's spelling. The mapping is in `display_form()` in
`build_edition.py`.

## Characters Bailey lacks (OCR noise, set in grey)

All of these are Gemini's misreadings of Malayalam numerals. They are kept exactly as the OCR has them, set in
grey in a fallback font:

| page, line | OCR text | the print has |
|---|---|---|
| p005 l1 | ③ (U+2462) | ൫ (running head) |
| p005 l19 | аз (Cyrillic) | a 3 (signature) |
| p019 l1 | மாம் (Tamil) | ൧൯ |
| p025 l1 | உரு (Tamil) | ൨൫ |
| p032 l11 | 50 சூசி நிற௯ஸகவ வழ (Tamil) | ടും കൂടി നിനക്ക സകല ബഹു |
| p037 l8 | உவெ௯. (Tamil) | ഉച്ചെക്ക. (heading) |
| p037 l12 | ஹ (Tamil) at the end | ൧൭ |
| p039 l14 | 2م (Arabic) | ൧൪. |
| p045 l6 | ٢٠ وح (Arabic) | ൧, ൨. |
| p047 l14 | ٢٠٠٠ (Arabic digits) | ൪. ൧൦. |

One more glyph problem: Bailey 1.5.2 has an empty glyph for Latin "v". The OCR has no "v", but the title page's
English does, so that text is set in Latin Modern. The build sets any blank ASCII glyph in Latin Modern, not
grey. The log has no "Missing character" warnings.

## OCR errors noticed (left in the text)

This is not a full proofreading, only what showed up while checking the dot-reph and the running heads. Readings
of the print are given only where the scan is clear.

- **Running heads and references.** Most errors are in the Malayalam numerals.
  - Running heads read as Latin digits or letters: p008 "j" (൮), p012 "22" (൧൨), p013 "02" (൧൩), p016 "om"
    (൧൬), p021 "20" (൨൧), p026 "ത" (൨൬), p029 "200" (൨൯), p032 "22" (൩൨), p033 "23" (൩൩), p040 "രം" (൪൦),
    p041 "ഹ്‌മ്" (൪൧).
  - p020 "20" stands for ൨൦ in Latin digits. p036 "൩൬" and p045 "൪൫" are right; p022 "22" is right only in
    Latin digits.
  - Scripture references:
    - p037 l7 "൩. 6." (print ൩. ൫.); p038 l7 "ര. പു." (print ൪. ൮.); p039 l5 "ൻം. ൧൭." (print ൯൦. ൧൭.).
    - p040 l6 "കര്ക. ൩." (print ൧൪൧. ൩.); p040 l12 "22. 22." (print ൨൩. ൩൪.); p040 l15 "...." (print
      "ടപ്പ. ൭. ൬൦.").
    - p041 l13 "ശെ മ്പൻ. ൻ." (print ശെ ൩൯. ൯.); p042 l6 "൧൯. ൧൨, ൩." (print ൧൯. ൧൨, ൧൩.); p042 l14
      "൧൪൩. വൃ." (print ൧൪൩. ൮.); p043 l2 "൩൮. കര്." (print ൩൮. ൧൪.).
    - p045 l5 "വര്." (print ൮൪.); p045 l10 "൧൩൨. 9." (print ൧൩൨. ൭.); p046 l6 "4൭. 2൭." (mixed digits);
      p047 l2 "20." (print ൩൦.); p048 l9 "൧൦. ര." (print ൧൦. ൪൭.); p048 l17 "ൻ. വര." (print ൯. ൨൪.).
- **ലൂക്കൊസ് on p002 l3:** the chandrakkala is not in the print, which has ലൂക്കൊസ.
- **Missing lines or words:**
  - The last line is missing on p043 (a Psalm reference after "സങ്കീ.") and on p045 ("ആകുന്നു. ൧ മൊശെ
    ൨൮. ൧൭.").
  - p007 l1 lacks the final "എ".
  - p016 l12 lacks "മത്തെ" at the start.
  - p032 l6 lacks "ന്നെ".
  - p029 l17 "33233." stands for a whole line ("ക്ക എന്നെ തന്നെ എല്പിക്കുന്നു.").
- **ള read as ഉ at the start of a line:** p004 l8 ഉഞ്ഞാലും, p005 l13 ഉഞ്ഞ, p006 l15 ഉള്ള, p013 l13
  ഉാകുന്ന.
- **വ read as പ:** p010 l17 പത്തിൻ്റെ; p011 l1, l2 and l5 പരുവാനായിട്ട, പക്ക, പരായും; p029 l15 പരുന്നു;
  p046 l9 പമായ.
- **The old ഈ ligature** is written in several wrong ways: ാരം, രം, ംരം, ൦രം (e.g. p012 l18, p014 l8, p016 l6,
  p016 l10, p021 l17, p053 l9).
- **Other misreadings:**
  - p008 l17 "30." (print ണമെ.); p012 l8 ഡാത്മാവ (ദ്ധാത്മാവ); p013 l9 അഡ്വാനം (അദ്ധ്വാനം); p026 l9
    സ്വാനങ്ങളെ (ദ്ധ്വാനങ്ങളെ).
  - p016 l15 പുകള്; p018 l4 and p051 l13 "m." (ന്നു.); p022 l10 കള്ളൊവെ (ള്ളൊവെ); p025 l8 ശൈാധ.
  - p029 l12 യൊഗ്രനാകുന്നില്ല; p036 l13 and p053 l4 സൂ (ക്രിസ്തു); p037 l11 കൂത്തിൽ; p039 l4 കൈല
    (കൈവെല); p041 l3 സമയത്തം (സമയത്ത.).
  - p051 l16 "da" (signature d 2); p054 l4 സൊത്രം (സ്തൊത്രം).
- **Stray characters and order:**
  - Stray "(" from the page edge: p034 l1 and l3, p052 l4 and l16, p056 l16.
  - p049 l1 stray "റ"; p050 l1 stray "'"; p050 l2 stray ". ".
  - p052 l1–2 "ആത്മാ / 13 അപെക്ഷിക്കുന്നു." are out of order.
  - p056 l17 "ധാരണ അവസാനം." (print "അവസാനം.").
- **The title page (p001)** includes library marks the OCR read as text: "Tam.", "ORB.50/5334 (8)", "14848420".
  They are set in grey.
