# Data

## gpura-survey.csv

Which of Gpura's 9,260 catalogue items have text, from a survey of every item's IIIF manifest on 28 November
2026 (after Gpura's relaunch as Keralam Digital Archive). One row per item:

| Column | Meaning |
|---|---|
| `slug`, `title`, `alternate_title`, `year`, `year_end` | from the catalogue API (`/api/catalog/items/`) |
| `languages`, `types`, `formats` | language codes and Gpura's type / format labels, joined with `+` |
| `page_count` | Gpura's page count |
| `manifest` | HTTP status of the IIIF manifest (`200`, or `404`: no manifest yet) |
| `canvases` | pages (canvases) in the manifest |
| `text_canvases` | canvases with a per-page text file (a `supplementing` annotation) |
| `full_text_file` | `1` if the manifest names a whole-book text file (about half of those files do not exist) |

Summary at the time of the survey:

| Text on Gpura | Items | Pages |
|---|---|---|
| Every page | 2,258 | 181,000 |
| 90% or more of the pages | 487 | 78,000 |
| Some pages | 53 | 3,000 |
| Whole-book file only (pages marked `--- Page No NNNN ---`) | 3,094 | 363,000 |
| None | 2,291 | 229,000 |
| No manifest | 1,077 | – |

Gpura's text is machine-made. Most pages end with a disclaimer naming Google's Gemini 2.0 Flash, and many begin
with the model's preamble ("Here is the text extracted from the image:"); the fetch stage strips these
(`clean_gpura_text` in `pipeline/fetch/gpura.py`) and records what it removed in `ocr/gpura_cleaning.json`.

## showcase-books.json

The books and pages chosen for the showcase run by `pipeline/tools/select_books.py`, from the survey: only items
with Gpura text on 90% or more of their pages, spread over period, language, kind of book and page type
(contents, tables, verse, title and picture pages, prose). `pipeline/tools/batch.py` encodes them.
