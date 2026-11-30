#!/usr/bin/env python3
"""Publish the corpus ZIPs that are not kept in git as assets of one standing GitHub release.

    python3 pipeline/tools/release.py            # uploads dist/downloads/*.zip, replacing older copies

Needs the GitHub CLI (gh), logged in with write access to the repository. The release (tag RELEASE_TAG in
package.py) is created on first use; its notes list the books and page counts from docs/downloads/index.json.
Download addresses are stable: https://github.com/<owner>/<repo>/releases/download/<tag>/<file>.zip
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from package import DIST, NOTICE_URL, RELEASE_TAG   # noqa: E402


def gh(*args, check=True):
    return subprocess.run(["gh", *args], cwd=REPO, capture_output=True, text=True, check=check)


def notes():
    idx = json.loads((REPO / "docs" / "downloads" / "index.json").read_text(encoding="utf-8"))
    books = [r for r in idx if r["item"] != "*"]
    pages = sum(r.get("pages", 0) for r in books)
    return (f"Corpus files (TEI P5, PAGE-XML 2019, ALTO 4.4, plain text, metadata) for the books on the Gpura Corpus "
            f"site: {len(books)} books, {pages:,} encoded pages. One ZIP per book, and `gpura-corpus-sample.zip` with "
            f"all of them. Automatic encoding, not reviewed by a person; the text is Gpura's text (machine-made). "
            f"Licence of the books: not stated by Gpura unless a book's item.json and TEI header say otherwise; "
            f"published with Gpura's agreement. Check each work's copyright status before reuse: see NOTICE.txt "
            f"in each ZIP and Gpura's copyright notice ({NOTICE_URL}). "
            f"Browse online: https://beniza.github.io/gpura-corpus/library/")


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # "→" and "—" on a Windows console
    files = sorted(DIST.glob("*.zip"))
    if not files:
        sys.exit(f"nothing to publish in {DIST}")
    if gh("release", "view", RELEASE_TAG, check=False).returncode:
        gh("release", "create", RELEASE_TAG, "--title", "Gpura Corpus sample", "--notes", notes(), "--latest")
        print(f"created release {RELEASE_TAG}")
    else:
        gh("release", "edit", RELEASE_TAG, "--notes", notes())
    for i in range(0, len(files), 20):   # gh uploads several files per call
        batch = files[i:i + 20]
        gh("release", "upload", RELEASE_TAG, *map(str, batch), "--clobber")
        print(f"  uploaded {i + len(batch)} of {len(files)}", flush=True)
    print(f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB → release {RELEASE_TAG}")


if __name__ == "__main__":
    main()
