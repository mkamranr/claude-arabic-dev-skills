#!/usr/bin/env python3
"""
rtl_docx.py — audit and fix right-to-left (Arabic) support in .docx files.

Word stores Arabic layout in properties that most generators (python-docx,
docx.js, pandoc defaults, LLM-written XML) forget:

  paragraph  w:pPr/w:bidi           -> paragraph direction RTL (start = right)
  run        w:rPr/w:rtl            -> run is right-to-left text
  run        w:rFonts/@w:cs         -> font used for Arabic ("complex script")
  run        w:szCs, w:bCs, w:iCs   -> size / bold / italic FOR ARABIC
  run        w:lang/@w:bidi         -> proofing language for Arabic (ar-AE ...)
  table      w:tblPr/w:bidiVisual   -> column order mirrored (first col on right)
  section    w:sectPr/w:bidi        -> page/section RTL (columns, gutters)

Without w:szCs / w:bCs, Arabic text silently ignores font size and bold even
though the Latin text in the same run honours them — the #1 "why is my Arabic
tiny/not bold" bug.

Usage:
  rtl_docx.py audit  in.docx [--json]
  rtl_docx.py fix    in.docx out.docx [--font "Noto Naskh Arabic"] [--lang ar-AE]
                     [--mode auto|all] [--no-tables] [--no-sections]

  --mode auto  (default) only paragraphs whose first strong character is Arabic
               (or that are >= 50% Arabic letters) become RTL paragraphs.
               Runs containing Arabic always get run-level fixes.
  --mode all   every paragraph becomes RTL (whole-document Arabic).

Only the standard library + lxml are required.
"""
import argparse
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def q(tag):
    return f"{{{W}}}{tag}"


ARABIC_RE = re.compile(
    "[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]"
)
ARABIC_LETTER_RE = re.compile("[ؠ-يٱ-ۓۺ-ۼݐ-ݿ]")
LATIN_LETTER_RE = re.compile("[A-Za-zÀ-ɏ]")

# Schema order of children (ECMA-376 transitional). Inserting out of order
# produces files Word may refuse to open or "repair".
RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
    "dstrike", "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid",
    "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz",
    "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign",
    "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath",
]
PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
    "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs",
    "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
    "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
    "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr",
    "pPrChange",
]
TBLPR_ORDER = [
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize",
    "tblStyleColBandSize", "tblW", "jc", "tblCellSpacing", "tblInd",
    "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook", "tblCaption",
    "tblDescription", "tblPrChange",
]
SECTPR_ORDER = [
    "headerReference", "footerReference", "footnotePr", "endnotePr", "type",
    "pgSz", "pgMar", "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols",
    "formProt", "vAlign", "noEndnote", "titlePg", "textDirection", "bidi",
    "rtlGutter", "docGrid", "printerSettings", "sectPrChange",
]
RPRDEFAULT_ORDER = ["rPr"]


def ensure_child(parent, tag, order, first=False):
    """Return existing child <w:tag>, or create it at the schema-correct spot."""
    existing = parent.find(q(tag))
    if existing is not None:
        return existing, False
    new = etree.Element(q(tag))
    if tag in order:
        idx = order.index(tag)
        later = set(order[idx + 1:])
        for i, child in enumerate(parent):
            local = etree.QName(child).localname if isinstance(child.tag, str) else None
            if local in later:
                parent.insert(i, new)
                return new, True
    if first:
        parent.insert(0, new)
    else:
        parent.append(new)
    return new, True


def ensure_ppr(p):
    ppr = p.find(q("pPr"))
    if ppr is None:
        ppr = etree.Element(q("pPr"))
        p.insert(0, ppr)
    return ppr


def ensure_rpr(r):
    rpr = r.find(q("rPr"))
    if rpr is None:
        rpr = etree.Element(q("rPr"))
        r.insert(0, rpr)
    return rpr


def run_text(r):
    return "".join(t.text or "" for t in r.iter(q("t")))


def para_text(p):
    return "".join(t.text or "" for t in p.iter(q("t")))


def first_strong(text):
    for ch in text:
        if ARABIC_LETTER_RE.match(ch):
            return "rtl"
        if LATIN_LETTER_RE.match(ch):
            return "ltr"
    return None


def is_arabic_paragraph(text):
    ar = len(ARABIC_LETTER_RE.findall(text))
    la = len(LATIN_LETTER_RE.findall(text))
    if ar == 0:
        # e.g. a cell holding only Arabic-Indic digits "١٢٠٠" — RTL if no Latin
        return bool(ARABIC_RE.search(text)) and la == 0
    return first_strong(text) == "rtl" or ar >= la


def is_on(el):
    """w:b / w:i etc. are on unless w:val is false/0/off."""
    if el is None:
        return False
    v = el.get(q("val"))
    return v is None or v.lower() not in ("0", "false", "off")


# --------------------------------------------------------------------------- audit
def audit_document(doc_root, styles_root=None):
    issues = []
    body = doc_root.find(q("body"))
    paras = list(body.iter(q("p"))) if body is not None else []
    arabic_paras = 0
    for idx, p in enumerate(paras):
        text = para_text(p)
        if not ARABIC_RE.search(text):
            continue
        arabic_paras += 1
        snippet = text.strip()[:40]
        ppr = p.find(q("pPr"))
        bidi = ppr.find(q("bidi")) if ppr is not None else None
        if is_arabic_paragraph(text) and not is_on(bidi):
            issues.append({"where": f"paragraph {idx}", "text": snippet,
                           "issue": "Arabic paragraph without w:bidi (renders left-aligned, punctuation on wrong side)"})
        jc = ppr.find(q("jc")) if ppr is not None else None
        if is_on(bidi) and jc is not None and jc.get(q("val")) in ("left", "right"):
            issues.append({"where": f"paragraph {idx}", "text": snippet,
                           "issue": f"RTL paragraph has explicit jc='{jc.get(q('val'))}' — verify alignment visually (prefer 'start'/'end' or none)"})
        for r in p.iter(q("r")):
            rt = run_text(r)
            if not ARABIC_RE.search(rt):
                continue
            rpr = r.find(q("rPr"))
            g = (lambda t: rpr.find(q(t)) if rpr is not None else None)
            if ARABIC_LETTER_RE.search(rt) and LATIN_LETTER_RE.search(rt):
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": "Run mixes Arabic and Latin letters — split it so Latin keeps its own font/direction"})
            if not is_on(g("rtl")):
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": "Arabic run missing w:rtl"})
            if g("sz") is not None and g("szCs") is None:
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": "w:sz set without w:szCs — Arabic ignores the font size"})
            if is_on(g("b")) and not is_on(g("bCs")):
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": "bold (w:b) without w:bCs — Arabic will not be bold"})
            if is_on(g("i")) and not is_on(g("iCs")):
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": "italic (w:i) without w:iCs — Arabic will not be italic"})
            rf = g("rFonts")
            if rf is not None and rf.get(q("ascii")) and not rf.get(q("cs")) and not rf.get(q("cstheme")):
                issues.append({"where": f"paragraph {idx}", "text": rt.strip()[:30],
                               "issue": f"font '{rf.get(q('ascii'))}' set for Latin only; no w:cs font for Arabic"})
    for t_idx, tbl in enumerate(body.iter(q("tbl")) if body is not None else []):
        txt = "".join(t.text or "" for t in tbl.iter(q("t")))
        if ARABIC_LETTER_RE.search(txt) and len(ARABIC_LETTER_RE.findall(txt)) >= len(LATIN_LETTER_RE.findall(txt)):
            tblpr = tbl.find(q("tblPr"))
            if tblpr is None or not is_on(tblpr.find(q("bidiVisual"))):
                issues.append({"where": f"table {t_idx}", "text": txt.strip()[:40],
                               "issue": "Mostly-Arabic table without w:bidiVisual (first column appears on the left)"})
    text_paras = sum(1 for p in paras if para_text(p).strip())
    ar_dominant = sum(1 for p in paras if is_arabic_paragraph(para_text(p)))
    if body is not None and text_paras and ar_dominant * 2 >= text_paras:
        for s_idx, sect in enumerate(body.iter(q("sectPr"))):
            if not is_on(sect.find(q("bidi"))):
                issues.append({"where": f"section {s_idx}", "text": "",
                               "issue": "Section not marked RTL (w:sectPr/w:bidi) — document is mostly Arabic but columns/gutters stay LTR"})
    if styles_root is not None and arabic_paras:
        lang = styles_root.find(".//w:docDefaults//w:lang", NS)
        if lang is None or not lang.get(q("bidi")):
            issues.append({"where": "styles.xml docDefaults", "text": "",
                           "issue": "No default Arabic proofing language (w:lang/@w:bidi)"})
    return {"arabic_paragraphs": arabic_paras, "issue_count": len(issues), "issues": issues}


# --------------------------------------------------------------------------- fix
def fix_run(r, font, lang):
    rpr = ensure_rpr(r)
    changed = 0
    rtl, c = ensure_child(rpr, "rtl", RPR_ORDER); changed += c
    rf, c = ensure_child(rpr, "rFonts", RPR_ORDER); changed += c
    if font and not rf.get(q("cs")):
        rf.set(q("cs"), font); changed += 1
    sz = rpr.find(q("sz"))
    if sz is not None and rpr.find(q("szCs")) is None:
        szcs, _ = ensure_child(rpr, "szCs", RPR_ORDER)
        szcs.set(q("val"), sz.get(q("val"))); changed += 1
    if is_on(rpr.find(q("b"))) and rpr.find(q("bCs")) is None:
        ensure_child(rpr, "bCs", RPR_ORDER); changed += 1
    if is_on(rpr.find(q("i"))) and rpr.find(q("iCs")) is None:
        ensure_child(rpr, "iCs", RPR_ORDER); changed += 1
    lg, c = ensure_child(rpr, "lang", RPR_ORDER)
    if not lg.get(q("bidi")):
        lg.set(q("bidi"), lang); changed += 1
    return changed


SEG_AR = "ar"
SEG_LA = "la"


def _segments(text):
    """Split text into (script, chunk) where neutrals join the preceding chunk."""
    segs = []
    for ch in text:
        if ARABIC_RE.match(ch):
            kind = SEG_AR
        elif LATIN_LETTER_RE.match(ch):
            kind = SEG_LA
        else:
            kind = None
        if not segs:
            segs.append([kind, ch])
        elif kind is None or kind == segs[-1][0] or segs[-1][0] is None:
            if segs[-1][0] is None and kind is not None:
                segs[-1][0] = kind
            segs[-1][1] += ch
        else:
            segs.append([kind, ch])
    return segs


def split_mixed_runs(p):
    """Split runs that mix Arabic and Latin letters so only Arabic parts get w:rtl.
    Only touches simple runs (one w:t, optional w:rPr) to stay lossless."""
    import copy
    n = 0
    for r in list(p.iter(q("r"))):
        kids = [c for c in r if isinstance(c.tag, str)]
        tags = [etree.QName(c).localname for c in kids]
        if tags.count("t") != 1 or set(tags) - {"t", "rPr"}:
            continue
        text = run_text(r)
        if not (ARABIC_LETTER_RE.search(text) and LATIN_LETTER_RE.search(text)):
            continue
        segs = _segments(text)
        if len(segs) < 2:
            continue
        parent = r.getparent()
        pos = parent.index(r)
        for i, (_, chunk) in enumerate(segs):
            nr = copy.deepcopy(r)
            t = nr.find(q("t"))
            t.text = chunk
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            parent.insert(pos + i, nr)
        parent.remove(r)
        n += 1
    return n


def fix_document(doc_root, font, lang, mode, tables=True, sections=True):
    stats = {"paragraphs_rtl": 0, "runs_split": 0, "runs_fixed": 0, "tables_mirrored": 0, "sections_rtl": 0}
    body = doc_root.find(q("body"))
    any_arabic = False
    ar_paras = text_paras = 0
    for p in body.iter(q("p")):
        text = para_text(p)
        if text.strip():
            text_paras += 1
            ar_paras += int(is_arabic_paragraph(text))
        stats["runs_split"] += split_mixed_runs(p)
        has_ar = bool(ARABIC_RE.search(text))
        any_arabic |= has_ar
        make_rtl = mode == "all" or (has_ar and is_arabic_paragraph(text))
        if make_rtl:
            ppr = ensure_ppr(p)
            b = ppr.find(q("bidi"))
            if b is None or not is_on(b):
                if b is not None:
                    b.attrib.pop(q("val"), None)
                else:
                    ensure_child(ppr, "bidi", PPR_ORDER)
                stats["paragraphs_rtl"] += 1
            # paragraph mark run properties: keep the pilcrow RTL too
            prpr = ppr.find(q("rPr"))
            if prpr is None:
                prpr, _ = ensure_child(ppr, "rPr", PPR_ORDER)
            ensure_child(prpr, "rtl", RPR_ORDER)
        for r in p.iter(q("r")):
            rt = run_text(r)
            if ARABIC_RE.search(rt) or (mode == "all" and rt.strip() and not LATIN_LETTER_RE.search(rt)):
                if fix_run(r, font, lang):
                    stats["runs_fixed"] += 1
    if tables:
        for tbl in body.iter(q("tbl")):
            txt = "".join(t.text or "" for t in tbl.iter(q("t")))
            ar, la = len(ARABIC_LETTER_RE.findall(txt)), len(LATIN_LETTER_RE.findall(txt))
            if (mode == "all" and txt.strip()) or (ar and ar >= la):
                tblpr = tbl.find(q("tblPr"))
                if tblpr is None:
                    tblpr = etree.Element(q("tblPr"))
                    tbl.insert(0, tblpr)
                _, c = ensure_child(tblpr, "bidiVisual", TBLPR_ORDER)
                stats["tables_mirrored"] += int(c)
    mostly_arabic = text_paras > 0 and ar_paras * 2 >= text_paras
    if sections and (mode == "all" or mostly_arabic):
        for sect in body.iter(q("sectPr")):
            _, c = ensure_child(sect, "bidi", SECTPR_ORDER)
            stats["sections_rtl"] += int(c)
    stats["document_has_arabic"] = any_arabic
    return stats


def fix_styles(styles_root, font, lang):
    dd = styles_root.find(q("docDefaults"))
    if dd is None:
        dd = etree.Element(q("docDefaults"))
        styles_root.insert(0, dd)
    rprd = dd.find(q("rPrDefault"))
    if rprd is None:
        rprd = etree.Element(q("rPrDefault"))
        dd.insert(0, rprd)
    rpr = rprd.find(q("rPr"))
    if rpr is None:
        rpr = etree.SubElement(rprd, q("rPr"))
    rf, _ = ensure_child(rpr, "rFonts", RPR_ORDER)
    if font and not rf.get(q("cs")):
        rf.set(q("cs"), font)
    lg, _ = ensure_child(rpr, "lang", RPR_ORDER)
    if not lg.get(q("bidi")):
        lg.set(q("bidi"), lang)
    sz = rpr.find(q("sz"))
    if sz is not None and rpr.find(q("szCs")) is None:
        szcs, _ = ensure_child(rpr, "szCs", RPR_ORDER)
        szcs.set(q("val"), sz.get(q("val")))
    # styles: mirror sz->szCs and b->bCs for every style so headings work in Arabic
    for st in styles_root.iter(q("style")):
        srpr = st.find(q("rPr"))
        if srpr is None:
            continue
        s = srpr.find(q("sz"))
        if s is not None and srpr.find(q("szCs")) is None:
            n, _ = ensure_child(srpr, "szCs", RPR_ORDER)
            n.set(q("val"), s.get(q("val")))
        if is_on(srpr.find(q("b"))) and srpr.find(q("bCs")) is None:
            ensure_child(srpr, "bCs", RPR_ORDER)
        if is_on(srpr.find(q("i"))) and srpr.find(q("iCs")) is None:
            ensure_child(srpr, "iCs", RPR_ORDER)
        srf = srpr.find(q("rFonts"))
        if font and srf is not None and srf.get(q("ascii")) and not srf.get(q("cs")) and not srf.get(q("cstheme")):
            srf.set(q("cs"), font)


# --------------------------------------------------------------------------- io
def read_part(zf, name):
    try:
        return etree.fromstring(zf.read(name))
    except KeyError:
        return None


def cmd_audit(args):
    with zipfile.ZipFile(args.input) as zf:
        doc = read_part(zf, "word/document.xml")
        styles = read_part(zf, "word/styles.xml")
    if doc is None:
        sys.exit("Not a .docx (word/document.xml missing)")
    report = audit_document(doc, styles)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Arabic paragraphs: {report['arabic_paragraphs']}  Issues: {report['issue_count']}")
        for i in report["issues"]:
            t = f"  «{i['text']}»" if i["text"] else ""
            print(f"- [{i['where']}] {i['issue']}{t}")
    return 1 if report["issue_count"] else 0


def cmd_fix(args):
    src, dst = Path(args.input), Path(args.output)
    tmp = Path(tempfile.mkdtemp()) / "out.docx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        stats = {}
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                root = etree.fromstring(data)
                stats = fix_document(root, args.font, args.lang, args.mode,
                                     tables=not args.no_tables, sections=not args.no_sections)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            elif item.filename == "word/styles.xml":
                root = etree.fromstring(data)
                fix_styles(root, args.font, args.lang)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            elif re.match(r"word/(header|footer)\d*\.xml$", item.filename):
                root = etree.fromstring(data)
                # headers/footers have no w:body; wrap logic: treat root as body
                fake = etree.Element(q("document"))
                body = etree.SubElement(fake, q("body"))
                body.append(root)
                fix_document(fake, args.font, args.lang, args.mode, tables=not args.no_tables, sections=False)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            zout.writestr(item, data)
    shutil.move(str(tmp), dst)
    print(json.dumps(stats, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit"); a.add_argument("input"); a.add_argument("--json", action="store_true")
    f = sub.add_parser("fix"); f.add_argument("input"); f.add_argument("output")
    f.add_argument("--font", default="Arial", help="Arabic (complex-script) font, default Arial (ships everywhere)")
    f.add_argument("--lang", default="ar-SA", help="Arabic proofing language tag, e.g. ar-AE, ar-SA, ar-EG")
    f.add_argument("--mode", choices=["auto", "all"], default="auto")
    f.add_argument("--no-tables", action="store_true")
    f.add_argument("--no-sections", action="store_true")
    args = ap.parse_args()
    sys.exit(cmd_audit(args) if args.cmd == "audit" else cmd_fix(args))


if __name__ == "__main__":
    main()
