"""Builds a deliberately broken Arabic .docx (python-docx defaults) for testing rtl_docx.py."""
import sys
from docx import Document
from docx.shared import Pt
d = Document()
d.add_heading("تقرير الربع الثالث", level=1)
p = d.add_paragraph()
r = p.add_run("هذا نص عربي عريض بحجم ١٤ نقطة، مع كلمة English في المنتصف.")
r.bold = True; r.font.size = Pt(14); r.font.name = "Calibri"
d.add_paragraph("This paragraph is English only.")
t = d.add_table(rows=2, cols=2)
t.cell(0,0).text = "الاسم"; t.cell(0,1).text = "القيمة"
t.cell(1,0).text = "المبيعات"; t.cell(1,1).text = "١٢٠٠"
d.save(sys.argv[1])
