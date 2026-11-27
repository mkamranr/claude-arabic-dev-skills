---
name: arabic-rtl-documents
description: Make Arabic and bilingual Arabic/English documents render correctly right-to-left — Word (.docx), PowerPoint (.pptx), Excel (.xlsx), HTML and PDF. Use whenever Claude creates or edits any file that contains Arabic (or Persian/Urdu) text, when a user says Arabic looks reversed, left-aligned, disconnected, not bold, too small, or that table columns are in the wrong order, or when asked for a bilingual EN/AR document. Includes an auditor and an automatic fixer for .docx.
license: Apache-2.0
metadata:
  version: "1.0.0"
---

# Arabic & RTL documents

Generators (python-docx, docx.js, python-pptx, openpyxl, reportlab, plain HTML) default to
left-to-right. Arabic placed in them *looks* almost right in a quick glance and is wrong in
ways native readers notice immediately: left alignment, the full stop on the wrong side,
tables whose first column is on the left, bold/size silently ignored, letters disconnected
in PDFs. This skill makes the output correct the first time.

## Workflow

1. **Decide document direction.**
   - Mostly Arabic → whole document RTL (paragraphs, tables, sections, sheet view, `dir="rtl"`).
   - Bilingual → set direction **per paragraph / per cell**, never per document. For
     side-by-side EN/AR, use a 2-column table: English cell LTR on the left, Arabic cell
     RTL on the right (tables stay LTR in this case).
   - Mostly English with Arabic names → only mark the Arabic runs RTL.
2. **Pick fonts that contain Arabic** (Latin-only fonts fall back unpredictably):
   Arial, Tahoma, Segoe UI (ship with Windows/Office); Noto Naskh Arabic / Noto Sans Arabic,
   Amiri, Cairo, IBM Plex Sans Arabic, Tajawal (open source). Use the same font for the Latin
   side when possible so baselines match. Ask the user if they have a mandated corporate or
   government font.
3. **Build the file** with the format's normal skill (docx/pptx/xlsx/pdf), applying the rules
   in [references/formats.md](references/formats.md) for that format.
4. **For .docx always run the fixer, then the auditor** — even on files you generated yourself:
   ```bash
   python scripts/rtl_docx.py fix  in.docx out.docx --font "Arial" --lang ar-AE   # ar-SA, ar-EG ...
   python scripts/rtl_docx.py audit out.docx      # exit code 0 = no issues
   ```
   `--mode all` forces every paragraph/table/section RTL for an all-Arabic document.
   The fixer: adds `w:bidi` to Arabic paragraphs, `w:rtl` + complex-script font +
   `w:lang/@w:bidi` to Arabic runs, copies `sz→szCs`, `b→bCs`, `i→iCs` (in runs **and**
   styles, so Arabic headings are bold), splits runs mixing Arabic and Latin, mirrors
   mostly-Arabic tables (`w:bidiVisual`) and marks sections RTL when the document is mostly
   Arabic. It inserts elements in schema order so Word opens the file without "repair".
5. **Verify visually.** Convert to PDF (`soffice --headless --convert-to pdf out.docx`) and
   look at page 1: Arabic right-aligned, full stops on the left end of Arabic sentences,
   first table column on the right, headings bold, English words in the correct position.

## Rules that apply to every format

- **Never reverse Arabic strings yourself** and never insert characters in "visual order".
  Store text in logical order; the renderer applies the Unicode Bidi Algorithm. The only
  exception is raw-canvas PDF libraries (see formats.md → PDF).
- **Numbers**: ask or follow context. Gulf government/business documents commonly use
  Western digits (0-9) in Arabic text; many formal or Levantine/Egyptian contexts use
  Arabic-Indic digits (٠-٩). Be consistent within a document. Phone numbers, IDs, IBANs,
  codes and URLs stay Western and LTR.
- **Mixed-direction snippets** (an English product name, an email, `v2.0`, a percentage)
  inside Arabic: wrap in their own run (docx/pptx) or `<bdi>`/`<span dir="ltr">` (HTML) so
  neutral punctuation does not jump to the wrong side. In plain strings use the isolates
  U+2066 LRI … U+2069 PDI rather than the older LRE/RLE/PDF marks.
- **Punctuation**: Arabic comma `،`, semicolon `؛`, question mark `؟`; with Arabic-Indic
  digits use the Arabic percent sign `٪` and decimal separator `٫`.
- **Never apply letter-spacing / tracking to Arabic** — it breaks the joins between letters.
  Likewise no `text-transform`, small-caps or faux-italic on Arabic runs.
- **Mirroring**: "next" arrows, progress bars, timelines, chevrons and charts' category order
  flip in RTL; logos, clocks, media play buttons and numbers do not.
- **Do not justify-stretch with spaces.** Arabic justification uses kashida (tatweel);
  let Word/LibreOffice do it (`jc="both"` / `text-align: justify`) or keep start-aligned.
- **Dates**: if the document needs Hijri dates use the `hijri-dates` skill.

## Files

- `scripts/rtl_docx.py` — audit + fix for .docx (stdlib + lxml).
- `references/formats.md` — exact settings for DOCX, PPTX, XLSX, HTML/CSS and PDF, with code.
