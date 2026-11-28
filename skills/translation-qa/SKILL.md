---
name: translation-qa
description: Quality-check English↔Arabic translations of contracts, policies, letters, reports, websites and UI strings — aligns source and translation clause by clause (or row by row in bilingual tables and spreadsheets), runs deterministic checks for numbers, amounts, currencies, percentages, dates, emails, URLs, reference codes, placeholders, negation and glossary terms, then guides a structured meaning review and produces a report with suggested fixes. Use when asked to review, proofread, verify, compare or QA a translation, check a bilingual document or table, confirm the Arabic matches the English (or vice versa), or validate translated strings before release.
license: Apache-2.0
compatibility: Python 3.9+, standard library only (openpyxl optional for .xlsx). Reads .docx, .txt, .md, .csv, .xlsx.
metadata:
  version: "1.0.0"
---

# Translation QA (English ↔ Arabic)

Translation errors that matter are rarely about style. They're a 500 that became 50,
AED that became dollars, a "shall not" that lost its "not", a missing clause, or a defined
term translated three different ways. A model reading two long documents side by side
misses these. This skill catches them mechanically first, then reviews meaning segment by
segment.

## Workflow

1. **Collect inputs.** Source and translation as two files, a bilingual .docx table, or a
   CSV/XLSX with source and target columns. Ask which side is the original if unclear (the
   script detects language, not which one is authoritative).
2. **Glossary (strongly recommended for contracts and policies).** If the user has one, use
   it. Otherwise build one from the source's definitions clause and recurring defined terms
   (Supplier, Buyer, Effective Date, Services …) and confirm it with the user. CSV columns:
   `en,ar,ar_forbidden,note` — `ar` and `ar_forbidden` accept `|`-separated variants.
3. **Run the checks:**
   ```bash
   python scripts/translation_qa.py pair source.docx target.docx --glossary glossary.csv
   python scripts/translation_qa.py table bilingual.docx --glossary glossary.csv
   python scripts/translation_qa.py csv strings.csv --source-col en --target-col ar
   # add --format json -o qa.json for the full aligned segment list
   ```
   Check the reported **alignment** method. `clause-numbers` is reliable; `length`
   alignment on unnumbered documents can drift — spot-check a few pairs, and use
   `--align index` if paragraphs correspond one to one.
4. **Triage the script's findings.** Each one is a lead, not a verdict: confirm by reading
   the segment pair. Drop false positives (e.g. a number written as words), keep the rest.
5. **Meaning review — every segment.** Export JSON and read all segment pairs in order (batches
   of ~40 for long documents). For each, check the categories below and record issues with
   severity and a corrected translation. Do not skip segments the script passed: it cannot
   detect mistranslation, shifted obligations, or wrong party names.
6. **Report.** Lead with a verdict (ready / ready after fixes / not ready), counts by
   severity and category, then a table: segment · category · severity · source · current
   translation · suggested fix · reason. Offer to apply the fixes to the target file
   (only after the user agrees; keep the original and deliver a corrected copy).

## Review categories and severity

| Category | Look for |
|---|---|
| Accuracy – mistranslation | Meaning changed; wrong party, subject or object; wrong tense with legal effect |
| Accuracy – omission / addition | Missing or extra conditions, qualifiers, exceptions, list items, sentences |
| Obligation & modality | shall/must ↔ يلتزم/يجب; may ↔ يجوز; shall not/may not ↔ لا يجوز/يُحظر; "best efforts" vs "reasonable efforts" |
| Numbers, dates, amounts | Anything the script flagged, plus amounts in words vs digits, Hijri/Gregorian mismatch |
| Terminology | Glossary violations; the same source term translated inconsistently |
| Fluency | Literal calques, broken grammar, wrong agreement (gender/number), English word order |
| Register & locale | Not formal MSA where required; wrong punctuation (، ؛ ؟); inconsistent digits; untranslated text |

Severity: **critical** — changes rights, obligations, money, dates or safety; **major** —
meaning distorted or a defined term wrong, but recoverable from context; **minor** —
fluency, style, punctuation.

## English ↔ Arabic legal equivalents (reference)

| English | Arabic (common usage) |
|---|---|
| shall / is obliged to | يلتزم / يجب على |
| shall not / may not | لا يجوز / يُحظر على |
| may | يجوز |
| including but not limited to | بما في ذلك على سبيل المثال لا الحصر |
| notwithstanding | على الرغم من / مع عدم الإخلال بـ |
| subject to | مع مراعاة / رهناً بـ |
| in writing | كتابةً / خطياً |
| terminate / termination | يُنهي / إنهاء |
| indemnify | يعوّض |
| liability | المسؤولية |
| force majeure | القوة القاهرة |
| governing law | القانون الواجب التطبيق |
| hereinafter referred to as | ويُشار إليه فيما بعد بـ |

Prefer the equivalents already used in the user's documents or house glossary over this table.

## Notes

- Check which language prevails if the document has a "prevailing language" clause, and say
  so in the report; discrepancies in the prevailing text are the highest risk. This is a
  language review, not legal advice — recommend legal review for critical contract findings.
- The script normalises Arabic-Indic digits, thousands separators and `٫` decimals, so
  `1,250,000` and `١٬٢٥٠٬٠٠٠` match; it accepts small numbers written as words (ثلاثة, two)
  and common Arabic duals (يومين, نسختان).
- For app/UI strings in locale files, use the `i18n-sync` skill first (placeholders,
  plurals, missing keys), then this skill for meaning.
