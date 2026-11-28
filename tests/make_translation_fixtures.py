"""Builds EN/AR contract fixtures with deliberately seeded translation errors (needs python-docx)."""
import sys
from pathlib import Path
from docx import Document

EN = [
    "Supply Agreement",
    "Article 1 Definitions",
    "In this Agreement, the Supplier means Yama Trading LLC and the Buyer means the purchasing entity.",
    "Article 2 Delivery",
    "The Supplier shall deliver 500 units within 30 days of the Purchase Order.",
    "Article 3 Price",
    "The total price is AED 1,250,000 payable in two instalments.",
    "Article 4 Assignment",
    "The Buyer shall not assign this Agreement without prior written consent.",
    "Article 5 Term",
    "This Agreement starts on 1 January 2027 and ends on 31 December 2027.",
    "Article 6 Notices",
    "Notices shall be sent to legal@yama.ae quoting reference PO-2027-118.",
    "Article 7 Late Payment",
    "Late payments incur a penalty of 2% per month.",
    "Article 8 Warranty",
    "The Supplier is responsible for the warranty for 12 months.",
    "Article 9 Confidentiality",
    "Each party shall keep the terms of this Agreement confidential.",
    "Article 10 Governing Law",
    "This Agreement is governed by the laws of the United Arab Emirates.",
]
AR = [
    "اتفاقية توريد",
    "المادة (1) التعريفات",
    "في هذه الاتفاقية، يقصد بالمورد شركة يما للتجارة ذ.م.م ويقصد بالمشتري الجهة المشترية.",
    "المادة الثانية التسليم",
    "يلتزم المورد بتوريد 50 وحدة خلال 30 يوماً من أمر الشراء.",
    "المادة ٣ السعر",
    "إجمالي السعر 1,250,000 دولار يدفع على دفعتين.",
    "المادة (4) التنازل",
    "يجوز للمشتري التنازل عن هذه الاتفاقية بموافقة خطية مسبقة.",
    "المادة (5) المدة",
    "تبدأ هذه الاتفاقية في 1 يناير 2027 وتنتهي في 31 نوفمبر 2027.",
    "المادة (6) الإشعارات",
    "ترسل الإشعارات إلى legal@yama.com مع ذكر المرجع PO-2027-118.",
    "المادة (7) التأخر في السداد",
    "تفرض غرامة على المدفوعات المتأخرة.",
    "المادة (8) الضمان",
    "البائع مسؤول عن الضمان لمدة 12 شهراً.",
    "المادة (10) القانون الواجب التطبيق",
    "تخضع هذه الاتفاقية لقوانين دولة الإمارات العربية المتحدة.",
]
GLOSSARY = """en,ar,ar_forbidden,note
Supplier,المورد,البائع,Defined term
Buyer,المشتري,,Defined term
Purchase Order,أمر الشراء,طلب الشراء,
Agreement,الاتفاقية|اتفاقية|العقد,,
"""

def build(out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    for name, paras in (("contract_en.docx", EN), ("contract_ar.docx", AR)):
        d = Document()
        for p in paras:
            d.add_paragraph(p)
        d.save(out / name)
    d = Document()
    t = d.add_table(rows=0, cols=2)
    for en, ar in [(EN[4], AR[4]), (EN[8], AR[8]), (EN[20], AR[18])]:
        r = t.add_row().cells
        r[0].text, r[1].text = en, ar
    d.save(out / "bilingual_table.docx")
    (out / "glossary.csv").write_text(GLOSSARY, encoding="utf-8")
    with open(out / "strings.csv", "w", encoding="utf-8") as f:
        f.write("id,en,ar\n1,Save,حفظ\n2,You have 3 new messages,لديك 5 رسائل جديدة\n3,Contact support@yama.ae,تواصل مع الدعم\n4,Do not share your password,شارك كلمة المرور\n")

if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "fixtures/translation")
