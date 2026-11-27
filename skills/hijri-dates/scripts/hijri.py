#!/usr/bin/env python3
"""
hijri.py — Gregorian <-> Hijri conversion and Arabic date formatting.

Engine:
  * Umm al-Qura (official Saudi calendar, also used for printed dates across the
    GCC) via the `hijridate` package — exact for 1343-1500 AH (1924-2077 CE).
    Install: pip install hijridate
  * Fallback: arithmetic "tabular" Islamic calendar (astronomical epoch). Matches
    Umm al-Qura on ~50% of days, otherwise usually off by one day (rarely two). Output is marked approximate.

Religious occasions (Ramadan start, Eids, Arafat) are announced by moon-sighting
committees and can shift by a day from ANY calculated calendar. Always present them
as "expected/estimated" unless the user supplies the official announcement.

Commands:
  hijri.py to-hijri 2026-11-27 [--format ar|en|iso] [--digits western|arabic]
  hijri.py to-gregorian 1448-06-17 [--format ar|en|iso] [--style gulf|levant]
  hijri.py today [--tz Asia/Dubai]
  hijri.py month 1448-09                 # all days of a Hijri month (e.g. Ramadan) with Gregorian dates
  hijri.py occasions 1448                # estimated Gregorian dates of Islamic occasions in a Hijri year
  hijri.py occasions --gregorian-year 2027
  hijri.py dual 2026-11-27               # "الجمعة 27 نوفمبر 2026م الموافق 17 جمادى الآخرة 1448هـ"
Add --json to any command for machine-readable output.
"""
import argparse
import datetime as dt
import json
import math
import sys

try:
    from hijridate import Gregorian as _UGreg, Hijri as _UHijri  # type: ignore
    HAVE_UQ = True
except Exception:  # pragma: no cover
    HAVE_UQ = False

HIJRI_MONTHS_AR = ["محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة",
                   "رجب", "شعبان", "رمضان", "شوال", "ذو القعدة", "ذو الحجة"]
HIJRI_MONTHS_EN = ["Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Ula",
                   "Jumada al-Akhirah", "Rajab", "Shaban", "Ramadan", "Shawwal",
                   "Dhu al-Qadah", "Dhu al-Hijjah"]
GREG_MONTHS_AR = {
    "gulf": ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس",
             "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"],
    "levant": ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
               "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"],
}
# Python weekday(): Monday=0
WEEKDAYS_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

OCCASIONS = [  # (month, day, english, arabic)
    (1, 1, "Islamic New Year", "رأس السنة الهجرية"),
    (1, 10, "Ashura", "عاشوراء"),
    (3, 12, "Mawlid al-Nabi (commonly observed date)", "المولد النبوي"),
    (7, 27, "Isra and Mi'raj", "الإسراء والمعراج"),
    (8, 15, "Mid-Shaban", "النصف من شعبان"),
    (9, 1, "Ramadan begins", "بداية شهر رمضان"),
    (10, 1, "Eid al-Fitr", "عيد الفطر"),
    (12, 9, "Day of Arafah", "يوم عرفة"),
    (12, 10, "Eid al-Adha", "عيد الأضحى"),
]

ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

# ----------------------------------------------------------------- tabular fallback
ISLAMIC_EPOCH = 1948438.5  # astronomical (Thursday) epoch; closest to Umm al-Qura on average


def _greg_to_jd(y, m, d):
    a = (14 - m) // 12
    y2 = y + 4800 - a
    m2 = m + 12 * a - 3
    return d + (153 * m2 + 2) // 5 + 365 * y2 + y2 // 4 - y2 // 100 + y2 // 400 - 32045 - 0.5


def _jd_to_greg(jd):
    z = int(jd + 0.5)
    a = z + 32044
    b = (4 * a + 3) // 146097
    c = a - 146097 * b // 4
    d = (4 * c + 3) // 1461
    e = c - 1461 * d // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = 100 * b + d - 4800 + m // 10
    return year, month, day


def _islamic_to_jd(y, m, d):
    return (d + math.ceil(29.5 * (m - 1)) + (y - 1) * 354
            + (3 + 11 * y) // 30 + ISLAMIC_EPOCH - 1)


def _jd_to_islamic(jd):
    jd = math.floor(jd) + 0.5
    y = (30 * (jd - ISLAMIC_EPOCH) + 10646) // 10631
    y = int(y)
    m = min(12, math.ceil((jd - (29 + _islamic_to_jd(y, 1, 1))) / 29.5) + 1)
    m = int(m)
    d = int(jd - _islamic_to_jd(y, m, 1) + 1)
    return y, m, d


# ----------------------------------------------------------------- public API
def to_hijri(g: dt.date):
    """Return (y, m, d, engine)."""
    if HAVE_UQ:
        try:
            h = _UGreg(g.year, g.month, g.day).to_hijri()
            return h.year, h.month, h.day, "umm-al-qura"
        except (ValueError, OverflowError):
            pass
    y, m, d = _jd_to_islamic(_greg_to_jd(g.year, g.month, g.day))
    return y, m, d, "tabular-approx"


def to_gregorian(y, m, d):
    """Return (date, engine)."""
    if HAVE_UQ:
        try:
            g = _UHijri(y, m, d).to_gregorian()
            return dt.date(g.year, g.month, g.day), "umm-al-qura"
        except (ValueError, OverflowError):
            pass
    if not (1 <= m <= 12 and 1 <= d <= 30):
        raise ValueError("invalid Hijri date")
    gy, gm, gd = _jd_to_greg(_islamic_to_jd(y, m, d))
    return dt.date(gy, gm, gd), "tabular-approx"


def month_length(y, m):
    if HAVE_UQ:
        try:
            return _UHijri(y, m, 1).month_length()
        except (ValueError, OverflowError):
            pass
    nxt = (y + (m == 12), 1 if m == 12 else m + 1)
    return int(_islamic_to_jd(nxt[0], nxt[1], 1) - _islamic_to_jd(y, m, 1))


def digits(s, kind):
    return s.translate(ARABIC_DIGITS) if kind == "arabic" else s


def fmt_hijri(y, m, d, fmt="ar", dig="western"):
    if fmt == "iso":
        return f"{y:04d}-{m:02d}-{d:02d}"
    if fmt == "en":
        return f"{d} {HIJRI_MONTHS_EN[m-1]} {y} AH"
    return digits(f"{d} {HIJRI_MONTHS_AR[m-1]} {y}هـ", dig)


def fmt_greg(g, fmt="ar", dig="western", style="gulf"):
    if fmt == "iso":
        return g.isoformat()
    if fmt == "en":
        return g.strftime("%-d %B %Y")
    return digits(f"{g.day} {GREG_MONTHS_AR[style][g.month-1]} {g.year}م", dig)


def parse_iso(s):
    try:
        y, m, d = (int(x) for x in s.split("-"))
    except ValueError:
        sys.exit(f"Expected YYYY-MM-DD, got {s!r}")
    return y, m, d


# ----------------------------------------------------------------- commands
def out(args, data, text):
    print(json.dumps(data, ensure_ascii=False, indent=2) if args.json else text)


def note(engine):
    return "" if engine == "umm-al-qura" else "  (approximate: tabular calendar; install `hijridate` for Umm al-Qura)"


def c_to_hijri(a):
    g = dt.date(*parse_iso(a.date))
    y, m, d, eng = to_hijri(g)
    out(a, {"gregorian": g.isoformat(), "hijri": f"{y:04d}-{m:02d}-{d:02d}", "engine": eng,
            "formatted": fmt_hijri(y, m, d, a.format, a.digits)},
        fmt_hijri(y, m, d, a.format, a.digits) + note(eng))


def c_to_greg(a):
    y, m, d = parse_iso(a.date)
    g, eng = to_gregorian(y, m, d)
    out(a, {"hijri": a.date, "gregorian": g.isoformat(), "engine": eng,
            "formatted": fmt_greg(g, a.format, a.digits, a.style)},
        fmt_greg(g, a.format, a.digits, a.style) + note(eng))


def dual_line(g, dig="western", style="gulf", lang="ar"):
    y, m, d, eng = to_hijri(g)
    if lang == "en":
        return f"{WEEKDAYS_EN[g.weekday()]}, {fmt_greg(g, 'en')} ({fmt_hijri(y, m, d, 'en')})", eng
    return (f"{WEEKDAYS_AR[g.weekday()]} {fmt_greg(g, 'ar', dig, style)} "
            f"الموافق {fmt_hijri(y, m, d, 'ar', dig)}"), eng


def c_dual(a):
    g = dt.date(*parse_iso(a.date))
    line, eng = dual_line(g, a.digits, a.style, a.lang)
    out(a, {"text": line, "engine": eng}, line + note(eng))


def c_today(a):
    try:
        from zoneinfo import ZoneInfo
        g = dt.datetime.now(ZoneInfo(a.tz)).date()
    except Exception:
        g = dt.date.today()
    line, eng = dual_line(g, a.digits, a.style, a.lang)
    out(a, {"date": g.isoformat(), "text": line, "engine": eng}, line + note(eng))


def c_month(a):
    y, m = (int(x) for x in a.month.split("-"))
    n = month_length(y, m)
    rows = []
    for d in range(1, n + 1):
        g, eng = to_gregorian(y, m, d)
        rows.append({"hijri_day": d, "gregorian": g.isoformat(), "weekday": WEEKDAYS_EN[g.weekday()]})
    text = [f"{HIJRI_MONTHS_EN[m-1]} {y} AH — {n} days (calculated){note(eng)}"]
    text += [f"{r['hijri_day']:>2}  {r['gregorian']}  {r['weekday']}" for r in rows]
    out(a, {"hijri_year": y, "hijri_month": m, "days": n, "engine": eng, "rows": rows}, "\n".join(text))


def occasions_for(hy):
    res = []
    for m, d, en, ar in OCCASIONS:
        g, eng = to_gregorian(hy, m, d)
        res.append({"occasion": en, "occasion_ar": ar, "hijri": f"{hy}-{m:02d}-{d:02d}",
                    "gregorian_estimate": g.isoformat(), "weekday": WEEKDAYS_EN[g.weekday()],
                    "engine": eng})
    return res


def c_occasions(a):
    if a.gregorian_year:
        gy = a.gregorian_year
        h1 = to_hijri(dt.date(gy, 1, 1))[0]
        rows = [r for hy in (h1, h1 + 1) for r in occasions_for(hy)
                if r["gregorian_estimate"].startswith(str(gy))]
    else:
        rows = occasions_for(int(a.hijri_year))
    text = ["ESTIMATES — official dates depend on moon sighting and may shift by +-1 day."]
    text += [f"{r['gregorian_estimate']} ({r['weekday'][:3]})  {r['hijri']}  {r['occasion']} / {r['occasion_ar']}"
             for r in rows]
    out(a, {"note": "estimates; confirm with official announcements", "occasions": rows}, "\n".join(text))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--format", choices=["ar", "en", "iso"], default="ar")
    common.add_argument("--digits", choices=["western", "arabic"], default="western")
    common.add_argument("--style", choices=["gulf", "levant"], default="gulf",
                        help="Arabic names for Gregorian months")
    common.add_argument("--lang", choices=["ar", "en"], default="ar")
    common.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("to-hijri", parents=[common]); s.add_argument("date"); s.set_defaults(f=c_to_hijri)
    s = sub.add_parser("to-gregorian", parents=[common]); s.add_argument("date"); s.set_defaults(f=c_to_greg)
    s = sub.add_parser("dual", parents=[common]); s.add_argument("date"); s.set_defaults(f=c_dual)
    s = sub.add_parser("today", parents=[common]); s.add_argument("--tz", default="Asia/Dubai"); s.set_defaults(f=c_today)
    s = sub.add_parser("month", parents=[common]); s.add_argument("month", help="YYYY-MM (Hijri)"); s.set_defaults(f=c_month)
    s = sub.add_parser("occasions", parents=[common]); s.add_argument("hijri_year", nargs="?")
    s.add_argument("--gregorian-year", type=int); s.set_defaults(f=c_occasions)
    a = ap.parse_args()
    if a.cmd == "occasions" and not (a.hijri_year or a.gregorian_year):
        ap.error("give a Hijri year or --gregorian-year")
    a.f(a)


if __name__ == "__main__":
    main()
