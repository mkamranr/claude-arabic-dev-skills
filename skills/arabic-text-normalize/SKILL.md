---
name: arabic-text-normalize
description: Normalize Arabic text for search, matching and de-duplication — strip diacritics/tashkeel and tatweel, unify alef/hamza/yaa/taa-marbuta variants, convert Arabic-Indic and Persian digits, remove invisible bidi marks, fix presentation-form text copied from PDFs, and find duplicate Arabic names in CSV/Excel data. Use when searching or filtering Arabic text, joining or de-duplicating records with Arabic names, building a search index or SQL query over Arabic, cleaning Arabic data exported from PDFs or legacy systems, or when "the same" Arabic word fails to match.
license: Apache-2.0
metadata:
  version: "1.0.0"
---

# Arabic text normalization

The same Arabic name can be typed many ways: `أميرة` / `اميرة` / `اميره`, `عبد الله` /
`عبدالله`, `مُحمّد` / `محمد`, `٢٠٢٦` / `2026`, plus invisible RLM/LRM marks and glyph
"presentation forms" that come out of PDFs (`ﻣﺮﺣﺒﺎ` looks like `مرحبا` but is different
code points). Exact string comparison, `LIKE`, `VLOOKUP` and pandas joins silently miss these.

## Levels — pick the least lossy one that works

| Level | Does | Use for |
|---|---|---|
| `display` | remove bidi/zero-width marks, tatweel `ـ`, presentation forms → letters, Persian look-alikes `ک ی` → `ك ي` | cleaning text that will still be shown |
| `search` | + remove diacritics, `أ إ آ ٱ` → `ا`, digits → 0-9 | search boxes, indexes, filters |
| `match` | + `ى→ي`, `ة→ه`, `ؤ→و`, `ئ→ي`, drop `ء`, `عبد ال…` → `عبدال…`, Arabic punctuation → ASCII | comparison keys for joins / dedupe only (lossy) |

**Never overwrite the original column.** Add a `_norm` column and compare on it.
Apply the *same* level to both sides of any comparison (query and data).

## Commands

```bash
python scripts/ar_normalize.py text "إِسْلامٌ" --level search            # اسلام
python scripts/ar_normalize.py compare "محمد عبد الله" "مُحمّد عبدالله"   # shows each level + similarity
python scripts/ar_normalize.py csv people.csv --column name --column city --level match -o people_norm.csv
python scripts/ar_normalize.py dupes people.csv --column name --threshold 0.9   # JSON report of duplicate groups
python scripts/ar_normalize.py file dump.txt --level display > clean.txt
```
For .xlsx, export the sheet to CSV (or import `normalize` from the script in pandas):
```python
import sys; sys.path.insert(0, "scripts"); from ar_normalize import normalize, similarity
df["name_norm"] = df["name"].fillna("").map(lambda s: normalize(s, "match"))
```

## De-duplication workflow

1. Run `dupes` at `--level match`. `exact_normalized_groups` are near-certain duplicates;
   `fuzzy_pairs` (default ≥ 0.92) need review — short names produce false positives
   (`سارة` vs `سارا` scores ~0.89, and they may be different people).
2. Present candidates to the user as a table (row numbers, original values, score). **Do not
   merge or delete records automatically** — names are identity data.
3. Use extra columns (date of birth, ID number, phone) to confirm before merging.

## SQL / search engines

- SQL: store a normalized column populated by this function (or a trigger) and index it;
  normalize the user's query the same way. Don't try to express all variants with `LIKE`.
- Elasticsearch/OpenSearch: the built-in `arabic` analyzer already does `search`-level
  normalization + stemming; add the `match`-level mappings with a `char_filter` mapping
  if needed.
- PostgreSQL full-text has no Arabic stemmer by default; normalize in the app layer.

## Pitfalls

- `ة→ه` and `ى→ي` change meaning in some words; that's why they're match-only.
- Removing diacritics merges distinct words (عَلِم / عَلَم / عِلْم) — fine for search,
  wrong for display or linguistic work.
- Transliterated names (Mohammed / Muhammad / Mohamed) are out of scope; compare the
  Arabic originals when available.
