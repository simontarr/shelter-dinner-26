#!/usr/bin/env python3
"""Compare the Google Doc's plain-text export with index.html, and optionally
apply the doc's wording to the page.

Usage:
  python3 tools/sync_check.py DOC.txt index.html          # report only
  python3 tools/sync_check.py DOC.txt index.html --apply  # report, then edit index.html

DOC.txt is the doc exported as text/plain (Google Drive download_file_content
with exportMimeType "text/plain"). The doc is the source of truth.

Only wording is changed. Anything the script cannot place safely is listed
under NEEDS A HUMAN and left alone.
"""
import difflib
import re
import sys
from html.parser import HTMLParser

# Lines in the doc that are notes for Simon, not page text.
DOC_IGNORE = {
    "Names load from the roster",
}
# Sentences in the doc that the page shows as something else (a button).
DOC_STRIP = [
    "See everyone's team and status on the Team Members and Status sheet.",
]
# Page text that is generated, live-loaded, or a button, with no doc twin.
PAGE_IGNORE = {
    "Loading names…",
    "Loading…",
    "See everyone's team and status",
    "Christmas cookies",
    "Add your cookies",
    "Download for Paprika",
}

BLOCK_TAGS = {"h1", "h2", "h3", "p", "li", "dt", "dd", "div", "main", "ul", "dl", "section"}


def norm(s):
    s = s.replace("’", "'").replace("‘", "'")
    s = s.replace("“", '"').replace("”", '"')
    s = s.replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip()


def doc_lines(path):
    text = open(path, encoding="utf-8-sig").read().replace("\r", "")
    for s in DOC_STRIP:
        text = text.replace(" " + s, "").replace(s, "")
    out = []
    for line in text.split("\n"):
        line = line.strip().lstrip("\t").strip()
        if line.startswith("* "):
            line = line[2:].strip()
        if not line or line in DOC_IGNORE:
            continue
        out.append(line)
    return out


class Blocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.buf = [], []
        self.in_main = self.skip = False

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if t:
            self.blocks.append(t)
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.in_main = True
        if tag in ("script", "style"):
            self.skip = True
        if self.in_main and (tag in BLOCK_TAGS or tag == "br"):
            self.flush()

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = False
        if self.in_main and tag in BLOCK_TAGS:
            self.flush()
        if tag == "main":
            self.in_main = False

    def handle_data(self, data):
        if self.in_main and not self.skip:
            self.buf.append(data)


def page_blocks(html):
    p = Blocks()
    p.feed(html)
    return [b for b in p.blocks if b not in PAGE_IGNORE]


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    doc_path, html_path = sys.argv[1], sys.argv[2]
    apply = "--apply" in sys.argv
    html = open(html_path, encoding="utf-8").read()

    doc = doc_lines(doc_path)
    page = page_blocks(html)
    doc_n = {norm(d) for d in doc}
    page_n = {norm(p) for p in page}
    doc_only = [d for d in doc if norm(d) not in page_n]
    page_only = [p for p in page if norm(p) not in doc_n]

    if not doc_only and not page_only:
        print("IN SYNC: the page matches the doc. Nothing to change.")
        return

    # Pair each doc-only line with its closest page-only block.
    pairs, unmatched_doc, used = [], [], set()
    for d in doc_only:
        best, score = None, 0.0
        for i, p in enumerate(page_only):
            if i in used:
                continue
            r = difflib.SequenceMatcher(None, norm(d), norm(p)).ratio()
            if r > score:
                best, score = i, r
        if best is not None and score >= 0.5:
            used.add(best)
            pairs.append((page_only[best], d))
        else:
            unmatched_doc.append(d)
    unmatched_page = [p for i, p in enumerate(page_only) if i not in used]

    if pairs:
        print("CHANGED (page -> doc):")
        for old, new in pairs:
            print(f"  - PAGE: {old}\n    DOC:  {new}")
    if unmatched_doc:
        print("NEW IN DOC (not on page):")
        for d in unmatched_doc:
            print(f"  - {d}")
    if unmatched_page:
        print("ON PAGE BUT NOT IN DOC:")
        for p in unmatched_page:
            print(f"  - {p}")

    if not apply:
        print("\nReport only. Re-run with --apply to edit index.html.")
        return

    human = []
    for old, new in pairs:
        ok = True
        sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
        edits = [op for op in sm.get_opcodes() if op[0] != "equal"]
        # Apply from the end of the string so earlier positions stay valid.
        for tag, i1, i2, j1, j2 in reversed(edits):
            for lc, rc in ((12, 12), (20, 20), (30, 30), (12, 0), (0, 12),
                           (20, 0), (0, 20), (6, 0), (0, 6), (3, 0), (0, 3), (0, 0)):
                a, b = max(0, i1 - lc), min(len(old), i2 + rc)
                old_seg = old[a:b]
                if not old_seg:
                    continue
                new_seg = old[a:i1] + new[j1:j2] + old[i2:b]
                if html.count(old_seg) == 1:
                    html = html.replace(old_seg, new_seg)
                    old = old[:i1] + new[j1:j2] + old[i2:]
                    break
            else:
                ok = False
                break
        if not ok:
            human.append(f"Could not place this change safely: PAGE '{old}' -> DOC '{new}'")
    for p in unmatched_page:
        li = re.compile(r"[ \t]*<li>" + re.escape(p) + r"</li>\n?")
        if len(li.findall(html)) == 1:
            html = li.sub("", html)
        else:
            human.append(f"Remove by hand (not a simple <li>): '{p}'")
    # A new doc line goes in as a bullet right after the bullet for the doc
    # line above it, when that line is a simple <li> on the page.
    for d in unmatched_doc:
        k = doc.index(d)
        prev = doc[k - 1] if k > 0 else None
        m = None
        if prev is not None:
            li = re.compile(r"([ \t]*)<li>" + re.escape(prev) + r"</li>\n")
            found = li.findall(html)
            if len(found) == 1:
                m = li.search(html)
        if m:
            indent = m.group(1)
            html = html[:m.end()] + f"{indent}<li>{d}</li>\n" + html[m.end():]
        else:
            human.append(f"Add by hand (new text, decide where it goes): '{d}'")

    open(html_path, "w", encoding="utf-8").write(html)
    print("\nAPPLIED the changes above to", html_path)
    if human:
        print("NEEDS A HUMAN:")
        for h in human:
            print("  -", h)
    print("Re-run without --apply to confirm the page now matches.")


if __name__ == "__main__":
    main()
