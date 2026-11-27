# Per-format RTL settings

## DOCX (WordprocessingML)

| Need | XML | python-docx |
|---|---|---|
| Paragraph RTL | `<w:pPr><w:bidi/></w:pPr>` | `p._p.get_or_add_pPr()` then insert `w:bidi` (or just run `rtl_docx.py fix`) |
| Run RTL | `<w:rPr><w:rtl/></w:rPr>` | `run.font.rtl = True` |
| Arabic font | `<w:rFonts w:cs="Arial"/>` | `run._r.get_or_add_rPr().get_or_add_rFonts().set(qn('w:cs'), 'Arial')` |
| Arabic size | `<w:szCs w:val="28"/>` (half-points) | `rtl_docx.py` copies from `w:sz` |
| Arabic bold / italic | `<w:bCs/>`, `<w:iCs/>` | `run.font.cs_bold = True`, `run.font.cs_italic = True` |
| Proofing language | `<w:lang w:bidi="ar-AE"/>` | — |
| Table column order | `<w:tblPr><w:bidiVisual/></w:tblPr>` | — |
| Section / page RTL | `<w:sectPr><w:bidi/></w:sectPr>` | — |

docx.js (JavaScript): `new Paragraph({ bidirectional: true, children: [new TextRun({ text, rightToLeft: true, font: { ascii: "Arial", hAnsi: "Arial", cs: "Arial" }, sizeComplexScript: 28, boldComplexScript: true })] })`,
tables: `new Table({ visuallyRightToLeft: true, ... })`. Then still run `rtl_docx.py audit`.

Alignment: in an RTL paragraph the default start edge is the right — usually omit `w:jc`.
Use `w:jc="both"` for justified Arabic. If you must set it explicitly, check the rendered PDF.

Headers/footers, footnotes and text boxes are separate parts; `rtl_docx.py` handles
headers/footers. Digit shape (0-9 vs ٠-٩) for fields such as page numbers follows the
viewer's Word "Numeral" setting, so type literal digits in the text when the shape matters.

## PPTX (DrawingML)

```python
from pptx.oxml.ns import qn
from lxml import etree

def make_paragraph_rtl(paragraph, lang="ar-AE", font="Arial"):
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("rtl", "1")
    pPr.set("algn", "r")                      # right for RTL text; "just" for justified
    for r in paragraph.runs:
        rPr = r._r.get_or_add_rPr()
        rPr.set("lang", lang)
        # a:cs must come after a:latin / a:ea and before a:sym / hyperlinks
        cs = rPr.find(qn("a:cs"))
        if cs is None:
            cs = etree.SubElement(rPr, qn("a:cs"))
            after = [rPr.find(qn(t)) for t in ("a:sym", "a:hlinkClick", "a:hlinkMouseOver", "a:rtl", "a:extLst")]
            after = [a for a in after if a is not None]
            if after:
                after[0].addprevious(cs)
        cs.set("typeface", font)
```

- Mirror the slide layout for Arabic decks: title/logo on the right, bullets hang on the
  right, image-left/text-right layouts swap, chart category axes reverse
  (`c:scaling/c:orientation val="maxMin"` on the category axis, value axis moved right).
- Bullet indents: `marR`/`indent` apply on the right side when `rtl="1"`.

## XLSX

```python
from openpyxl.styles import Alignment
ws.sheet_view.rightToLeft = True              # column A on the right, like Arabic Excel
cell.alignment = Alignment(horizontal="right", readingOrder=2)   # 2 = RTL, 1 = LTR, 0 = context
```
Keep numeric cells numeric — never store numbers as Arabic-Indic *text*, or formulas and
sorting break. Digit shape on screen is a viewer/locale setting; if the user insists on
Arabic-Indic digits in a printout, add a separate formatted text column.

## HTML / CSS (also the best route to PDF)

```html
<html lang="ar" dir="rtl">
<style>
  body { font-family: "Noto Naskh Arabic", "Segoe UI", Tahoma, Arial, sans-serif;
         line-height: 1.7; }               /* Arabic needs more leading than Latin */
  .card { padding-inline-start: 1rem; margin-inline-end: 2rem; text-align: start;
          border-inline-start: 4px solid; }
  .en { direction: ltr; unicode-bidi: isolate; }
</style>
<p>رقم الطلب <bdi>INV-2024-001</bdi> بتاريخ <bdi>2026-11-27</bdi>.</p>
<input type="tel" dir="ltr">   <!-- phone, email, IBAN, code inputs stay LTR -->
```
- Use logical properties (`*-inline-start/end`, `inset-inline-*`, `text-align: start`)
  instead of left/right — see the `rtl-i18n-audit` skill to convert a codebase.
- Flip directional icons with `[dir="rtl"] .icon-arrow { transform: scaleX(-1); }`.
- Bilingual page: put `dir` on each block (`<section lang="en" dir="ltr">`).

## PDF

Best: write HTML as above and print with Chromium (HarfBuzz shaping + full bidi):
```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.set_content(html, wait_until="networkidle"); pg.pdf(path="out.pdf", format="A4", print_background=True)
```
Or `soffice --headless --convert-to pdf file.docx` for Word sources.

Canvas libraries do **not** shape Arabic by themselves:
- **fpdf2**: `pdf.add_font("Amiri", fname="Amiri-Regular.ttf"); pdf.set_text_shaping(True)`
  (needs `uharfbuzz`). Set alignment `align="R"`.
- **reportlab**: requires `arabic_reshaper` + `python-bidi`:
  `get_display(arabic_reshaper.reshape(text))` per line, *after* wrapping lines yourself,
  and a TTF with Arabic glyphs. This is the one case where text is stored in visual order,
  so copy-paste and search in the PDF will be degraded — prefer the HTML route.
- Check: `pdftotext out.pdf -` should return readable Arabic; letters must be joined in the
  rendered page (render page 1 to PNG and look).
