#!/usr/bin/env python3
"""
translation_qa.py — deterministic QA for English <-> Arabic translations.

Inputs
  pair  SOURCE TARGET          two documents (.docx .txt .md), aligned by clause
                               numbers (1.2, (a), Article 5 / المادة 5 / البند الثاني)
                               or, if unnumbered, by length-based paragraph alignment
  table FILE.docx              bilingual tables (one English column, one Arabic column)
  csv   FILE.csv|xlsx --source-col en --target-col ar

Checks per aligned segment
  error    empty / missing segment, numbers, amounts & currencies, percentages,
           dates & months, e-mails / URLs / reference codes, placeholders & tags,
           glossary terms (required and forbidden variants)
  warning  negation present on one side only, length ratio outlier, untranslated text,
           clause present on one side only
  info     mixed digit systems, Latin punctuation inside Arabic

Options
  --glossary FILE.csv   columns: en, ar[, ar_forbidden (| separated)][, note]
  --format md|json|csv  (json includes every aligned segment for a full semantic review)
  -o FILE               write report to file

Standard library only (openpyxl optional for .xlsx). Language direction is auto-detected.
"""
import argparse
import csv
import io
import json
import math
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

AR_LETTER = re.compile("[ء-يٱ-ۓ]")
LA_LETTER = re.compile("[A-Za-z]")
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
DIACRITICS = re.compile("[ؐ-ًؚ-ٰٟـ]")


def ar_norm(s):
    s = DIACRITICS.sub("", s)
    s = re.sub("[أإآٱ]", "ا", s)
    return s.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")


def lang_of(text):
    a, l = len(AR_LETTER.findall(text)), len(LA_LETTER.findall(text))
    if a == l == 0:
        return None
    return "ar" if a >= l else "en"


# ================================================================ reading
def docx_blocks(path):
    """Return list of ('p', text) and ('table', [[cell_text,...],...]) in body order."""
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(f"{W}body")

    def ptext(p):
        parts = []
        for node in p.iter():
            if node.tag == f"{W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{W}tab":
                parts.append("\t")
            elif node.tag in (f"{W}br", f"{W}cr"):
                parts.append("\n")
        return "".join(parts).strip()

    out = []
    for el in body:
        if el.tag == f"{W}p":
            t = ptext(el)
            if t:
                out.append(("p", t))
        elif el.tag == f"{W}tbl":
            rows = []
            for tr in el.findall(f"{W}tr"):
                rows.append(["\n".join(t for t in (ptext(p) for p in tc.iter(f"{W}p")) if t) for tc in tr.findall(f"{W}tc")])
            out.append(("table", rows))
    return out


def read_paragraphs(path):
    p = Path(path)
    if p.suffix.lower() == ".docx":
        paras = []
        for kind, val in docx_blocks(p):
            if kind == "p":
                paras.append(val)
            else:
                for row in val:
                    paras += [c for c in row if c.strip()]
        return paras
    text = p.read_text(encoding="utf-8-sig")
    # markdown/plain: blank-line separated blocks, but keep list items / headings separate
    blocks = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [l for l in chunk.splitlines() if l.strip()]
        if lines and all(re.match(r"\s*(#|[-*+]\s|\(?\w{1,3}[.)]\s)", l) for l in lines):
            blocks += [l.strip() for l in lines]
        elif lines:
            blocks.append(" ".join(l.strip() for l in lines))
    return [re.sub(r"^#+\s*", "", b) for b in blocks]


# ================================================================ clause numbers
AR_ORDINALS = {
    "الأول": 1, "الاول": 1, "الأولى": 1, "الاولى": 1, "الثاني": 2, "الثانية": 2, "الثالث": 3, "الثالثة": 3,
    "الرابع": 4, "الرابعة": 4, "الخامس": 5, "الخامسة": 5, "السادس": 6, "السادسة": 6, "السابع": 7,
    "السابعة": 7, "الثامن": 8, "الثامنة": 8, "التاسع": 9, "التاسعة": 9, "العاشر": 10, "العاشرة": 10,
    "الحادي عشر": 11, "الحادية عشرة": 11, "الثاني عشر": 12, "الثانية عشرة": 12,
}
EN_ORDINALS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
AR_LETTER_ITEMS = "أبجدهوزحطيكلمنسعفصقرشتثخذضظغ"  # أبجد order used for (أ) (ب) ...
EN_LETTER_ITEMS = "abcdefghijklmnopqrstuvwxyz"

CLAUSE_PATTERNS = [
    re.compile(r"^(?:article|clause|section)\s+(\d+(?:\.\d+)*|[a-z]+)\b", re.I),
    re.compile(r"^(?:المادة|البند|الفقرة|الفصل)\s*[\(\[]?\s*([\d٠-٩]+(?:[.٫][\d٠-٩]+)*|[؀-ۿ]+(?:\s+عشرة?)?)\s*[\)\]]?"),
    re.compile(r"^[\(\[]?\s*([\d٠-٩]+(?:[.٫][\d٠-٩]+)*)\s*[\)\].\-–:]?\s"),
    re.compile(r"^[\(\[]\s*([a-z]|[ivx]+|[ء-ي])\s*[\)\]]\s*", re.I),
    re.compile(r"^([a-z]|[ء-ي])\s*[\).]\s", re.I),
]


def clause_key(text):
    t = text.strip()
    for rx in CLAUSE_PATTERNS:
        m = rx.match(t)
        if not m:
            continue
        g = m.group(1).translate(AR_DIGITS).replace("٫", ".").strip().lower()
        if re.fullmatch(r"\d+(?:\.\d+)*", g):
            return g.rstrip(".")
        if g in EN_ORDINALS:
            return str(EN_ORDINALS[g])
        if g in AR_ORDINALS:
            return str(AR_ORDINALS[g])
        if len(g) == 1 and g in EN_LETTER_ITEMS:
            return "(" + str(EN_LETTER_ITEMS.index(g) + 1) + ")"
        if len(g) == 1 and g in AR_LETTER_ITEMS:
            return "(" + str(AR_LETTER_ITEMS.index(g) + 1) + ")"
        if re.fullmatch(r"[ivx]+", g):
            return "(" + str(roman(g)) + ")"
    return None


def roman(s):
    vals = {"i": 1, "v": 5, "x": 10}
    total = 0
    for i, c in enumerate(s):
        v = vals[c]
        total += -v if i + 1 < len(s) and vals[s[i + 1]] > v else v
    return total


def qualify(keys):
    """Turn sub-item keys like (1) into parent-qualified keys 3/(1) so (a) under 3 ≠ (a) under 4."""
    out, parent = [], None
    for k in keys:
        if k is None:
            out.append(None)
        elif k.startswith("("):
            out.append(f"{parent}/{k}" if parent else k)
        else:
            parent = k
            out.append(k)
    return out


# ================================================================ alignment
def align_by_clause(src, tgt):
    sk, tk = qualify([clause_key(s) for s in src]), qualify([clause_key(t) for t in tgt])
    pairs = []
    tindex = {}
    for j, k in enumerate(tk):
        if k:
            tindex.setdefault(k, []).append(j)
    # merge unnumbered paragraphs into the preceding numbered one
    def groups(items, keys):
        g, cur_key, cur = [], "__preamble__", []
        for it, k in zip(items, keys):
            if k:
                if cur:
                    g.append((cur_key, cur))
                cur_key, cur = k, [it]
            else:
                cur.append(it)
        if cur:
            g.append((cur_key, cur))
        return g
    sg, tg = groups(src, sk), groups(tgt, tk)
    tdict = {}
    for k, items in tg:
        tdict.setdefault(k, []).append(" ".join(items))
    used = set()
    for k, items in sg:
        s = " ".join(items)
        if k in tdict and tdict[k]:
            pairs.append((k, s, tdict[k].pop(0)))
            used.add(k)
        else:
            pairs.append((k, s, ""))
    for k, rest in tdict.items():
        for t in rest:
            pairs.append((k, "", t))
    return pairs


def align_by_length(src, tgt):
    """Gale–Church-style DP over paragraph lengths (1-1, 1-0, 0-1, 2-1, 1-2)."""
    ls, lt = [max(len(s), 1) for s in src], [max(len(t), 1) for t in tgt]
    ratio = (sum(lt) / sum(ls)) if ls and lt else 1.0
    INF = float("inf")
    n, m = len(src), len(tgt)
    D = [[INF] * (m + 1) for _ in range(n + 1)]
    B = [[None] * (m + 1) for _ in range(n + 1)]
    D[0][0] = 0

    def cost(a, b):
        if a == 0 or b == 0:
            return 4.0
        return abs(math.log(b / (a * ratio)))
    for i in range(n + 1):
        for j in range(m + 1):
            if D[i][j] == INF:
                continue
            for di, dj, pen in ((1, 1, 0), (1, 0, 0), (0, 1, 0), (2, 1, 0.7), (1, 2, 0.7)):
                ni, nj = i + di, j + dj
                if ni > n or nj > m:
                    continue
                a, b = sum(ls[i:ni]), sum(lt[j:nj])
                c = D[i][j] + pen + (cost(a, b) if di and dj else 4.0)
                if c < D[ni][nj]:
                    D[ni][nj], B[ni][nj] = c, (i, j)
    pairs, i, j = [], n, m
    while (i, j) != (0, 0):
        pi, pj = B[i][j]
        pairs.append((None, " ".join(src[pi:i]), " ".join(tgt[pj:j])))
        i, j = pi, pj
    pairs.reverse()
    return [(str(k + 1), s, t) for k, (_, s, t) in enumerate(pairs)]


def align(src, tgt):
    sk = sum(1 for s in src if clause_key(s))
    tk = sum(1 for t in tgt if clause_key(t))
    if src and tgt and sk / len(src) >= 0.3 and tk / len(tgt) >= 0.3:
        return align_by_clause(src, tgt), "clause-numbers"
    return align_by_length(src, tgt), "length"


# ================================================================ extractors
NUM_RE = re.compile(r"(?<![\w٠-٩.])[-+]?[\d٠-٩۰-۹]+(?:[,٬\s ][\d٠-٩۰-۹]{3})*(?:[.٫][\d٠-٩۰-۹]+)?(?![\d٠-٩])")
PCT_RE = re.compile(r"([\d٠-٩]+(?:[.٫][\d٠-٩]+)?)\s*(?:%|٪|percent|per cent|بالمائة|بالمئة|في المائة|في المئة)", re.I)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()\"'،]+", re.I)
CODE_RE = re.compile(r"\b[A-Z]{2,}[A-Z0-9]*[-/_]?\d[\w\-/]*\b")
PLACEHOLDER_RE = re.compile(r"\{\{?[\w.]+\}?\}|%\d*\$?[sd]|%\([\w]+\)[sd]|</?\w+>|\[\[?[\w ]+\]?\]")

CURRENCIES = [
    ("AED", r"\bAED\b|\bDhs?\.?|\bdirhams?\b|درهم|دراهم|د\.إ"),
    ("SAR", r"\bSAR\b|\bSR\b|saudi riyals?|ريال سعودي|ريالات سعودية|ر\.س"),
    ("QAR", r"\bQAR\b|qatari riyals?|ريال قطري|ر\.ق"),
    ("OMR", r"\bOMR\b|omani rials?|ريال عماني|ر\.ع"),
    ("KWD", r"\bKWD\b|kuwaiti dinars?|دينار كويتي|د\.ك"),
    ("BHD", r"\bBHD\b|bahraini dinars?|دينار بحريني|د\.ب"),
    ("EGP", r"\bEGP\b|egyptian pounds?|جنيه مصري|ج\.م"),
    ("USD", r"\bUSD\b|US\$|\$|(?:US |U\.S\. )?dollars?|دولار"),
    ("EUR", r"\bEUR\b|€|euros?|يورو"),
    ("GBP", r"\bGBP\b|£|pounds? sterling|جنيه إسترليني|جنيه استرليني"),
]
GENERIC_RIYAL = re.compile(r"(?<![\w])(?:ريال|ريالات|riyals?|rials?)(?!\s*(?:سعودي|قطري|عماني|saudi|qatari|omani))", re.I)

EN_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                           "september", "october", "november", "december"], 1)}
EN_MONTHS.update({m[:3]: i for m, i in list(EN_MONTHS.items())})
EN_MONTHS["sept"] = 9
AR_MONTHS = {}
for i, (g, l) in enumerate(zip(["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
                               ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]), 1):
    AR_MONTHS[ar_norm(g)] = i
    AR_MONTHS[ar_norm(l)] = i
AR_MONTHS[ar_norm("ابريل")] = 4
AR_MONTHS[ar_norm("اغسطس")] = 8
AR_MONTHS[ar_norm("اكتوبر")] = 10
AR_MONTHS[ar_norm("يونيه")] = 6
AR_MONTHS[ar_norm("يوليه")] = 7
HIJRI_MONTHS = ["محرم", "صفر", "ربيع الأول", "ربيع الآخر", "ربيع الثاني", "جمادى الأولى", "جمادى الآخرة", "جمادى الثانية",
                "رجب", "شعبان", "رمضان", "شوال", "ذو القعدة", "ذو الحجة"]

NEG_EN = re.compile(r"\b(?:not|no|never|neither|nor|none|without|cannot|can't|won't|shan't|mustn't|unless|except|excluding|prohibited|forbidden)\b|n't\b", re.I)
NEG_AR = re.compile(r"(?<![؀-ۿ])(?:لا|لن|لم|ليس|ليست|ليسوا|غير|عدم|دون|بدون|ما لم|إلا|الا|باستثناء|يحظر|يُحظر|محظور|يمنع|يُمنع|ممنوع|يجوز\s+عدم)(?![؀-ۿ])")

SMALL_NUM_WORDS = {
    "en": {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
           "sixty": 60, "ninety": 90, "hundred": 100, "thousand": 1000, "half": 0.5, "first": 1, "second": 2, "third": 3},
    "ar": {"صفر": 0, "واحد": 1, "واحده": 1, "اثنان": 2, "اثنين": 2, "اثنتان": 2, "اثنتين": 2, "ثلاث": 3, "ثلاثه": 3,
           "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6, "سبع": 7, "سبعه": 7, "ثماني": 8, "ثمانيه": 8,
           "ثمان": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10, "عشرين": 20, "عشرون": 20, "ثلاثين": 30, "ثلاثون": 30,
           "اربعين": 40, "اربعون": 40, "خمسين": 50, "خمسون": 50, "ستين": 60, "ستون": 60, "تسعين": 90, "تسعون": 90,
           "مائه": 100, "مئه": 100, "الف": 1000, "نصف": 0.5, "يومين": 2, "شهرين": 2, "سنتين": 2, "عامين": 2,
           "يوما": None, "الاول": 1, "الثاني": 2, "الثالث": 3, "الاولى": 1, "الثانيه": 2, "الثالثه": 3},
}


def to_number(tok):
    t = tok.translate(AR_DIGITS).replace("٫", ".").replace("٬", ",").replace(" ", ",")
    t = re.sub(r"\s", ",", t)
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", t):
        t = t.replace(",", "")
    t = t.replace(",", ".") if re.fullmatch(r"[-+]?\d+,\d{1,2}", t) else t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return int(v) if v.is_integer() else round(v, 6)


def numbers(text, skip_leading_clause=True):
    t = text
    if skip_leading_clause:
        for rx in CLAUSE_PATTERNS:
            m = rx.match(t.strip())
            if m:
                t = t.strip()[m.end():]
                break
    t = EMAIL_RE.sub(" ", URL_RE.sub(" ", t))
    t = CODE_RE.sub(" ", t)
    return Counter(n for n in (to_number(m.group(0)) for m in NUM_RE.finditer(t)) if n is not None)


def word_numbers(text, lang):
    words = re.findall(r"[\w']+", ar_norm(text.lower()) if lang == "ar" else text.lower())
    vals = set()
    table = SMALL_NUM_WORDS[lang]
    for w in words:
        for cand in (w, w[2:] if lang == "ar" and w.startswith("ال") else w, w[1:] if lang == "ar" and w[:1] in "وبلف" else w):
            if cand in table and table[cand] is not None:
                vals.add(table[cand])
    # Arabic dual nouns carry the number 2 without a digit (يومان، نسختين ...)
    if lang == "ar" and re.search(r"(?<![\u0600-\u06FF])(?:[وبلف]?(?:ال)?)(?:" + "|".join(AR_DUALS) + r")(?![\u0600-\u06FF])", ar_norm(text)):
        vals.add(2)
    return vals


AR_DUALS = [ar_norm(w) for w in (
    "يومان", "يومين", "شهران", "شهرين", "سنتان", "سنتين", "عامان", "عامين", "أسبوعان", "أسبوعين", "ساعتان", "ساعتين",
    "نسختان", "نسختين", "طرفان", "طرفين", "مرتان", "مرتين", "دقيقتان", "دقيقتين", "ليلتان", "ليلتين", "فقرتان", "فقرتين")]


def currencies(text):
    found = set()
    for code, rx in CURRENCIES:
        if re.search(rx, text, re.I):
            found.add(code)
    if GENERIC_RIYAL.search(text) and not found & {"SAR", "QAR", "OMR"}:
        found.add("RIYAL")
    return found


def months(text, lang):
    if lang == "en":
        # English month names are capitalised; this also keeps the modal verb "may" out
        return {EN_MONTHS[w.lower()] for w in re.findall(r"\b[A-Z][a-z]+\b", text)
                if w.lower() in EN_MONTHS and not (w == "May" and re.search(r"\bMay\s+(?:not|be|have|only|also|the|we|you|I)\b", text))}
    n = ar_norm(text)
    found = set()
    for name, i in AR_MONTHS.items():
        if re.search(r"(?<![؀-ۿ])" + re.escape(name) + r"(?![؀-ۿ])", n):
            found.add(i)
    return found


def percentages(text):
    return Counter(to_number(m.group(1)) for m in PCT_RE.finditer(text))


# ================================================================ glossary
def load_glossary(path):
    if not path:
        return []
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            if r.get("en") and r.get("ar"):
                rows.append({"en": r["en"], "ar": [x.strip() for x in r["ar"].split("|") if x.strip()],
                             "forbidden": [x.strip() for x in r.get("ar_forbidden", "").split("|") if x.strip()],
                             "note": r.get("note", "")})
    return rows


def ar_contains(text, term):
    """Arabic term presence tolerant to prefixes (و ب ل ف ك ال) and ل+ال contraction."""
    nt, nterm = ar_norm(text), ar_norm(term)
    if nterm in nt:
        return True
    if nterm.startswith("ال") and nterm[2:] and re.search(r"(?:لل|ل)" + re.escape(nterm[2:]), nt):
        return True
    if nterm.startswith("ال") and len(nterm) > 4 and nterm[2:] in nt:
        return True
    return False


# ================================================================ checks
def check_pair(sid, src, tgt, slang, tlang, glossary, ratio_ref):
    issues = []

    def add(sev, kind, detail):
        issues.append({"segment": sid, "severity": sev, "check": kind, "detail": detail})

    if not src.strip() and tgt.strip():
        add("warning", "extra-segment", "target has text with no source counterpart (addition?)")
        return issues
    if src.strip() and not tgt.strip():
        add("error", "missing-segment", "no translation for this source segment (omission)")
        return issues
    en_text, ar_text = (src, tgt) if slang == "en" else (tgt, src)

    # numbers
    ns, nt = numbers(src), numbers(tgt)
    if ns != nt:
        miss = ns - nt
        extra = nt - ns
        tw, sw = word_numbers(tgt, tlang), word_numbers(src, slang)
        miss = Counter({k: v for k, v in miss.items() if k not in tw})
        extra = Counter({k: v for k, v in extra.items() if k not in sw})
        fmt = lambda c: ", ".join(map(str, sorted(c.elements())))
        if miss and extra:
            add("error", "numbers", f"source has {fmt(miss)} where target has {fmt(extra)}")
        elif miss:
            add("error", "numbers", f"in source but not target: {fmt(miss)}")
        elif extra:
            add("error", "numbers", f"in target but not source: {fmt(extra)}")
    ps, pt = percentages(src), percentages(tgt)
    if set(ps) != set(pt) and (ps or pt):
        add("error", "percent", f"source {sorted(ps)} vs target {sorted(pt)}")
    cs, ct = currencies(src), currencies(tgt)
    if cs or ct:
        cs2, ct2 = set(cs), set(ct)
        if "RIYAL" in ct2 and cs2 & {"SAR", "QAR", "OMR"}:
            ct2.discard("RIYAL"); ct2 |= cs2 & {"SAR", "QAR", "OMR"}
        if "RIYAL" in cs2 and ct2 & {"SAR", "QAR", "OMR"}:
            cs2.discard("RIYAL"); cs2 |= ct2 & {"SAR", "QAR", "OMR"}
        if cs2 != ct2:
            add("error", "currency", f"source {sorted(cs2) or '-'} vs target {sorted(ct2) or '-'}")
    ms, mt = months(src, slang), months(tgt, tlang)
    if ms != mt and (ms or mt):
        add("error", "dates", f"months differ: source {sorted(ms)} vs target {sorted(mt)}")
    hs = [h for h in HIJRI_MONTHS if ar_norm(h) in ar_norm(ar_text)]
    if hs and not re.search(r"hijri|\bAH\b|muharram|safar|rabi|jumad|rajab|sha.?ban|ramadan|shawwal|dhu", en_text, re.I):
        add("warning", "dates", f"Arabic side has Hijri month ({hs[0]}) but English has no Hijri date")
    # invariants
    for label, rx in (("email", EMAIL_RE), ("url", URL_RE), ("code", CODE_RE), ("placeholder", PLACEHOLDER_RE)):
        a = Counter(x.rstrip(".,;:") for x in rx.findall(src))
        b = Counter(x.rstrip(".,;:") for x in rx.findall(tgt))
        if a != b:
            miss, extra = a - b, b - a
            det = []
            if miss:
                det.append("missing " + ", ".join(sorted(miss)))
            if extra:
                det.append("unexpected " + ", ".join(sorted(extra)))
            add("error", label, "; ".join(det))
    # negation
    ne, na = bool(NEG_EN.search(en_text)), bool(NEG_AR.search(ar_text))
    if ne != na:
        side = "English" if ne else "Arabic"
        add("warning", "negation", f"negation/exception only on the {side} side — check meaning is not inverted")
    # glossary
    for g in glossary:
        if re.search(r"(?<![\w-])" + re.escape(g["en"]) + r"(?![\w-])", en_text, re.I):
            if not any(ar_contains(ar_text, t) for t in g["ar"]):
                add("error", "glossary", f"'{g['en']}' should be '{' / '.join(g['ar'])}'" + (f" ({g['note']})" if g["note"] else ""))
        for bad in g["forbidden"]:
            if ar_contains(ar_text, bad):
                add("error", "glossary", f"forbidden term '{bad}' (use '{' / '.join(g['ar'])}')")
    # untranslated
    if tlang == "ar" and len(src.split()) >= 4 and len(LA_LETTER.findall(tgt)) > 2 * max(1, len(AR_LETTER.findall(tgt))):
        add("warning", "untranslated", "target is mostly Latin script")
    if tlang == "en" and len(src.split()) >= 4 and len(AR_LETTER.findall(tgt)) > len(LA_LETTER.findall(tgt)):
        add("warning", "untranslated", "target is mostly Arabic script")
    if src.strip() == tgt.strip() and len(src.split()) >= 3:
        add("warning", "untranslated", "target identical to source")
    # length ratio
    if len(src) >= 40 and ratio_ref:
        r = (len(tgt) / len(src)) / ratio_ref
        if r < 0.5:
            add("warning", "length", f"target unusually short ({r:.2f}× typical) — possible omission")
        elif r > 2.0:
            add("warning", "length", f"target unusually long ({r:.2f}× typical) — possible addition")
    # style (Arabic side)
    if re.search(r"[0-9]", ar_text) and re.search(r"[٠-٩]", ar_text):
        add("info", "style", "Arabic text mixes Western and Arabic-Indic digits")
    if re.search(r"[؀-ۿ]\s*[,;?](?!\d)", ar_text):
        add("info", "style", "Latin punctuation after Arabic text (use ، ؛ ؟)")
    return issues


def run_checks(pairs, glossary):
    langs = Counter()
    for _, s, t in pairs:
        if s:
            langs["s_" + (lang_of(s) or "x")] += len(s)
        if t:
            langs["t_" + (lang_of(t) or "x")] += len(t)
    slang = "ar" if langs["s_ar"] > langs["s_en"] else "en"
    tlang = "ar" if langs["t_ar"] > langs["t_en"] else "en"
    if slang == tlang:
        tlang = "en" if slang == "ar" else "ar"
    ratios = sorted(len(t) / len(s) for _, s, t in pairs if len(s) >= 40 and t)
    ratio_ref = ratios[len(ratios) // 2] if ratios else None
    segments, issues = [], []
    for sid, s, t in pairs:
        iss = check_pair(sid, s, t, slang, tlang, glossary, ratio_ref)
        segments.append({"id": sid, "source": s, "target": t, "issues": [i["check"] for i in iss]})
        issues += iss
    return {"source_lang": slang, "target_lang": tlang, "median_length_ratio": ratio_ref,
            "segments": segments, "issues": issues}


# ================================================================ inputs
def pairs_from_table_docx(path):
    pairs, n = [], 0
    for kind, val in docx_blocks(path):
        if kind != "table":
            continue
        # choose the EN and AR columns by script majority
        cols = max((len(r) for r in val), default=0)
        score = []
        for c in range(cols):
            txt = " ".join(r[c] for r in val if c < len(r))
            score.append((len(AR_LETTER.findall(txt)), len(LA_LETTER.findall(txt))))
        if cols < 2:
            continue
        ar_col = max(range(cols), key=lambda c: score[c][0] - score[c][1])
        en_col = max((c for c in range(cols) if c != ar_col), key=lambda c: score[c][1] - score[c][0])
        if score[ar_col][0] == 0 or score[en_col][1] == 0:
            continue
        for r in val:
            if max(ar_col, en_col) < len(r) and (r[en_col].strip() or r[ar_col].strip()):
                n += 1
                k = clause_key(r[en_col]) or clause_key(r[ar_col])
                pairs.append((f"{n}" + (f" [{k}]" if k else ""), r[en_col], r[ar_col]))
    if not pairs:
        sys.exit("No bilingual table found (need one mostly-English and one mostly-Arabic column).")
    return pairs


def pairs_from_csv(path, scol, tcol):
    p = Path(path)
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError:
            sys.exit("pip install openpyxl to read .xlsx (or export to CSV)")
        ws = openpyxl.load_workbook(p, read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        head = [str(h or "").strip() for h in rows[0]]
        data = [dict(zip(head, ["" if v is None else str(v) for v in r])) for r in rows[1:]]
    else:
        with open(p, encoding="utf-8-sig", newline="") as f:
            data = list(csv.DictReader(f))
        head = list(data[0].keys()) if data else []
    for c in (scol, tcol):
        if c not in head:
            sys.exit(f"column {c!r} not found; columns: {head}")
    return [(str(i + 2), r[scol] or "", r[tcol] or "") for i, r in enumerate(data)]


# ================================================================ output
def render(report, fmt, align_method):
    issues = report["issues"]
    if fmt == "json":
        report = dict(report, alignment=align_method)
        return json.dumps(report, ensure_ascii=False, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["segment", "severity", "check", "detail", "source", "target"])
        seg = {s["id"]: s for s in report["segments"]}
        for i in issues:
            s = seg[i["segment"]]
            w.writerow([i["segment"], i["severity"], i["check"], i["detail"], s["source"], s["target"]])
        return buf.getvalue()
    sev = Counter(i["severity"] for i in issues)
    by = Counter(i["check"] for i in issues)
    segs = {s["id"]: s for s in report["segments"]}
    out = ["# Translation QA report", "",
           f"Direction: **{report['source_lang']} → {report['target_lang']}** · segments: {len(report['segments'])} · "
           f"alignment: {align_method}", "",
           f"Errors: **{sev.get('error', 0)}** · Warnings: **{sev.get('warning', 0)}** · Info: {sev.get('info', 0)}", "",
           "| Check | Count |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in by.most_common()]
    for level in ("error", "warning", "info"):
        group = [i for i in issues if i["severity"] == level]
        if not group:
            continue
        out += ["", "## " + {"error": "Errors", "warning": "Warnings", "info": "Info"}[level], ""]
        for i in group:
            s = segs[i["segment"]]
            out.append(f"- **[{i['segment']}] {i['check']}** — {i['detail']}")
            if level != "info":
                out.append(f"  - src: {short(s['source'])}")
                out.append(f"  - tgt: {short(s['target'])}")
    return "\n".join(out) + "\n"


def short(s, n=160):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--glossary"); common.add_argument("--format", choices=["md", "json", "csv"], default="md")
    common.add_argument("-o", "--output")
    p = sub.add_parser("pair", parents=[common]); p.add_argument("source"); p.add_argument("target")
    p.add_argument("--align", choices=["auto", "clause", "length", "index"], default="auto")
    t = sub.add_parser("table", parents=[common]); t.add_argument("file")
    c = sub.add_parser("csv", parents=[common]); c.add_argument("file")
    c.add_argument("--source-col", required=True); c.add_argument("--target-col", required=True)
    a = ap.parse_args()

    if a.mode == "pair":
        src, tgt = read_paragraphs(a.source), read_paragraphs(a.target)
        if a.align == "clause":
            pairs, method = align_by_clause(src, tgt), "clause-numbers"
        elif a.align == "length":
            pairs, method = align_by_length(src, tgt), "length"
        elif a.align == "index":
            n = max(len(src), len(tgt))
            pairs = [(str(i + 1), src[i] if i < len(src) else "", tgt[i] if i < len(tgt) else "") for i in range(n)]
            method = "index"
        else:
            pairs, method = align(src, tgt)
    elif a.mode == "table":
        pairs, method = pairs_from_table_docx(a.file), "table-rows"
    else:
        pairs, method = pairs_from_csv(a.file, a.source_col, a.target_col), "rows"
    report = run_checks(pairs, load_glossary(a.glossary))
    text = render(report, a.format, method)
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8-sig" if a.format == "csv" else "utf-8")
        e = sum(1 for i in report["issues"] if i["severity"] == "error")
        print(f"{len(report['segments'])} segments, {e} errors, "
              f"{sum(1 for i in report['issues'] if i['severity'] == 'warning')} warnings -> {a.output}")
    else:
        sys.stdout.write(text)
    sys.exit(1 if any(i["severity"] == "error" for i in report["issues"]) else 0)


if __name__ == "__main__":
    main()
