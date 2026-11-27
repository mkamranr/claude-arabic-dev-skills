#!/usr/bin/env python3
"""
ar_normalize.py — Arabic text normalization for search, de-duplication and matching.

Levels (each includes the previous):
  display    safe for showing to users: remove bidi control marks, tatweel (ـ),
             convert presentation forms (U+FB50-FEFF) to base letters, Persian/Urdu
             look-alikes (ک ی ۀ) -> Arabic (ك ي ه), collapse whitespace.
  search     + strip diacritics (tashkeel, Quranic marks, superscript alef),
             unify alef forms (أ إ آ ٱ -> ا), digits -> Western 0-9.
  match      + ى -> ي, ة -> ه, ؤ -> و, ئ -> ي, ء removed,
             "عبد ال" glued to "عبدال", Arabic punctuation -> ASCII.
             Lossy: use only for comparison keys, never for stored/display text.

Commands:
  ar_normalize.py text "إِسْلامٌ" --level search
  ar_normalize.py file in.txt [--level search] > out.txt
  ar_normalize.py csv in.csv --column name [--column city] [--level match] -o out.csv
        (adds <column>_norm columns; originals untouched)
  ar_normalize.py dupes in.csv --column name [--level match] [--threshold 0.92]
        (groups likely-duplicate rows by normalized key + similarity)
  ar_normalize.py compare "محمد عبد الله" "محمد عبدالله"
Pure standard library.
"""
import argparse
import csv
import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict

BIDI_CONTROLS = re.compile("[‎‏‪-‮⁦-⁩؜﻿]")
ZW = re.compile("[​‌‍]")  # ZWSP/ZWNJ/ZWJ: not meaningful in Arabic script
TATWEEL = "ـ"
DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۜ۟-۪ۨ-ۭ࣓-ࣿ]")
ALEF_FORMS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ٲ": "ا", "ٳ": "ا"})
PERSIAN_LOOKALIKES = str.maketrans({"ک": "ك", "ی": "ي", "ۍ": "ي", "ې": "ي", "ۀ": "ه", "ہ": "ه", "ھ": "ه", "ٸ": "ي"})
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
MATCH_LETTERS = str.maketrans({"ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ء": None})
PUNCT = str.maketrans({"،": ",", "؛": ";", "؟": "?", "٪": "%", "٫": ".", "٬": ",", "«": '"', "»": '"'})
ABD_AL = re.compile(r"\bعبد\s+ال")
WS = re.compile(r"\s+")

LEVELS = ("display", "search", "match")


def _presentation_forms(s):
    # NFKC maps Arabic presentation forms (ligatures, isolated/final glyphs) back to letters.
    # Apply only to those code points so other text (e.g. full-width Latin) is untouched.
    return "".join(unicodedata.normalize("NFKC", c) if "ﭐ" <= c <= "﷿" or "ﹰ" <= c <= "﻿" else c
                   for c in s)


def normalize(s: str, level: str = "search") -> str:
    if level not in LEVELS:
        raise ValueError(f"level must be one of {LEVELS}")
    if not s:
        return s
    s = BIDI_CONTROLS.sub("", s)
    s = ZW.sub("", s)
    s = _presentation_forms(s)
    s = s.replace(TATWEEL, "")
    s = s.translate(PERSIAN_LOOKALIKES)
    if level in ("search", "match"):
        s = DIACRITICS.sub("", s)
        s = s.translate(ALEF_FORMS)
        s = s.translate(DIGITS)
    if level == "match":
        s = s.translate(MATCH_LETTERS)
        s = s.translate(PUNCT)
        s = ABD_AL.sub("عبدال", s)
        s = s.lower()
    return WS.sub(" ", s).strip()


def similarity(a, b, level="match"):
    na, nb = normalize(a, level), normalize(b, level)
    if na == nb:
        return 1.0
    # token-sort ratio: robust to name order ("الشحي أميرة" vs "أميرة الشحي")
    ta, tb = " ".join(sorted(na.split())), " ".join(sorted(nb.split()))
    return max(difflib.SequenceMatcher(None, na, nb).ratio(),
               difflib.SequenceMatcher(None, ta, tb).ratio())


# ------------------------------------------------------------------ commands
def c_text(a):
    print(normalize(a.text, a.level))


def c_file(a):
    with open(a.path, encoding="utf-8-sig") as f:
        for line in f:
            sys.stdout.write(normalize(line.rstrip("\n"), a.level) + "\n")


def _read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return r.fieldnames, list(r)


def c_csv(a):
    fields, rows = _read_csv(a.path)
    for col in a.column:
        if col not in fields:
            sys.exit(f"column {col!r} not in {fields}")
    new_fields = fields + [f"{c}_norm" for c in a.column if f"{c}_norm" not in fields]
    for row in rows:
        for c in a.column:
            row[f"{c}_norm"] = normalize(row[c] or "", a.level)
    out = open(a.output, "w", encoding="utf-8-sig", newline="") if a.output else sys.stdout
    w = csv.DictWriter(out, fieldnames=new_fields)
    w.writeheader(); w.writerows(rows)
    if a.output:
        out.close()
        print(f"wrote {len(rows)} rows to {a.output}", file=sys.stderr)


def c_dupes(a):
    fields, rows = _read_csv(a.path)
    col = a.column
    keys = [normalize(r[col] or "", a.level) for r in rows]
    # 1) exact normalized-key groups
    groups = defaultdict(list)
    for i, k in enumerate(keys):
        if k:
            groups[k].append(i)
    clusters = [v for v in groups.values() if len(v) > 1]
    # 2) fuzzy merge between distinct keys (blocked by first 2 chars to stay fast)
    blocks = defaultdict(list)
    for k in groups:
        blocks[k[:2]].append(k)
    seen_pairs = []
    for block in blocks.values():
        for i in range(len(block)):
            for j in range(i + 1, len(block)):
                s = similarity(block[i], block[j], a.level)
                if s >= a.threshold:
                    seen_pairs.append((block[i], block[j], round(s, 3)))
    result = {
        "rows": len(rows),
        "exact_normalized_groups": [
            {"key": keys[g[0]], "row_numbers": [i + 2 for i in g], "values": [rows[i][col] for i in g]}
            for g in clusters],
        "fuzzy_pairs": [
            {"a": x, "b": y, "score": s, "rows_a": [i + 2 for i in groups[x]], "rows_b": [i + 2 for i in groups[y]]}
            for x, y, s in sorted(seen_pairs, key=lambda t: -t[2])],
        "note": "row_numbers are 1-based spreadsheet rows including the header",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def c_compare(a):
    for lvl in LEVELS:
        print(f"{lvl:8} {normalize(a.a, lvl)!r:40} {normalize(a.b, lvl)!r:40} equal={normalize(a.a, lvl) == normalize(a.b, lvl)}")
    print(f"similarity(match) = {similarity(a.a, a.b):.3f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("text"); s.add_argument("text"); s.add_argument("--level", choices=LEVELS, default="search"); s.set_defaults(f=c_text)
    s = sub.add_parser("file"); s.add_argument("path"); s.add_argument("--level", choices=LEVELS, default="search"); s.set_defaults(f=c_file)
    s = sub.add_parser("csv"); s.add_argument("path"); s.add_argument("--column", action="append", required=True)
    s.add_argument("--level", choices=LEVELS, default="search"); s.add_argument("-o", "--output"); s.set_defaults(f=c_csv)
    s = sub.add_parser("dupes"); s.add_argument("path"); s.add_argument("--column", required=True)
    s.add_argument("--level", choices=LEVELS, default="match"); s.add_argument("--threshold", type=float, default=0.92); s.set_defaults(f=c_dupes)
    s = sub.add_parser("compare"); s.add_argument("a"); s.add_argument("b"); s.set_defaults(f=c_compare)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
