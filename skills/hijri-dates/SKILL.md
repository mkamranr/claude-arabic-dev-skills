---
name: hijri-dates
description: Convert and format Hijri (Islamic, Umm al-Qura) and Gregorian dates correctly, write dual-dated Arabic lines like "الموافق ... هـ", list the days of Ramadan or any Hijri month, and estimate Islamic occasions (Ramadan, Eid al-Fitr, Arafah, Eid al-Adha, Hijri New Year). Use whenever a task mentions Hijri/هجري dates, Islamic holidays, Ramadan schedules or working hours, GCC official letters that need both calendars, or date calculations for Saudi/GCC contexts. Do not compute Hijri dates from memory — use the script.
license: Apache-2.0
compatibility: Python 3.9+. Optional `pip install hijridate` for exact Umm al-Qura (1343–1500 AH); without it an approximate arithmetic calendar is used and flagged.
metadata:
  version: "1.0.0"
---

# Hijri dates

Language models are unreliable at Hijri arithmetic: Hijri months are 29 or 30 days by
observation/tables, not by rule, so "add 354 days" and mental conversion are routinely off
by one or more days. Always compute with the script.

## Setup

```bash
pip install hijridate     # exact Umm al-Qura tables; add --break-system-packages if needed
```
If the install is impossible the script still works, using an arithmetic calendar, and
every result carries `engine: tabular-approx` — tell the user dates may be off by a day.

## Commands

```bash
python scripts/hijri.py to-hijri 2026-11-27                 # 17 جمادى الآخرة 1448هـ
python scripts/hijri.py to-hijri 2026-11-27 --digits arabic # ١٧ جمادى الآخرة ١٤٤٨هـ
python scripts/hijri.py to-gregorian 1448-09-01 --format en # 8 February 2027
python scripts/hijri.py dual 2026-11-27                     # الجمعة 27 نوفمبر 2026م الموافق 17 جمادى الآخرة 1448هـ
python scripts/hijri.py dual 2026-11-27 --style levant      # uses تشرين الثاني instead of نوفمبر
python scripts/hijri.py today --tz Asia/Riyadh
python scripts/hijri.py month 1448-09                       # every day of Ramadan 1448 with Gregorian date + weekday
python scripts/hijri.py occasions 1448                      # estimated occasions in a Hijri year
python scripts/hijri.py occasions --gregorian-year 2027     # occasions falling in a Gregorian year
```
Add `--json` after the command for structured output (use it when feeding a spreadsheet,
calendar file or code).

## Rules

1. **Occasions are estimates.** Ramadan, Eid and Arafah are fixed by moon-sighting
   committees and may differ by a day from Umm al-Qura and between countries. Write
   "expected on" / "من المتوقع" and recommend confirming the official announcement.
   Never present a calculated Eid date as the official public-holiday date.
2. **Public holidays ≠ religious dates.** Governments set holiday *periods* (e.g. several days
   around Eid, or moving a holiday to a weekday) by decree each year. If the user needs
   holidays for payroll, SLAs or leave, ask for the official circular or state the
   assumption explicitly.
3. **Day boundary.** The Islamic day begins at sunset; the script converts civil (midnight)
   dates, which is the convention for documents. Mention this only if the user asks about
   evening events (e.g. "the night of 27 Ramadan" is the evening *before* the 27th's daytime).
4. **Formatting conventions**
   - Hijri suffix `هـ`, Gregorian suffix `م`; English: `AH` / `CE`.
   - Order in Arabic official letters: Hijri first is common in Saudi Arabia,
     Gregorian first elsewhere in the GCC — follow the user's existing documents if any.
   - Gregorian month names: Gulf/Egypt use يناير…ديسمبر (`--style gulf`); Levant/Iraq use
     كانون الثاني…كانون الأول (`--style levant`).
   - Digits: follow the document (see `arabic-rtl-documents`). ISO `YYYY-MM-DD` for data.
5. **Weekends** (useful for business-day maths): most GCC states use Friday–Saturday;
   the UAE moved to Saturday–Sunday (with a shorter Friday) for the federal government
   in 2022. Confirm for the specific entity — private sector and emirates vary.
6. **Ramadan working hours** usually shrink by decree; don't assume numbers.
7. Data columns: store Gregorian ISO dates as the source of truth and derive Hijri for
   display; never store only a formatted Arabic string.

## Example: Ramadan timetable in a sheet

```bash
python scripts/hijri.py month 1448-09 --json > ramadan.json
```
Then build rows from `rows[]` (hijri_day, gregorian, weekday) and label the table
"calculated (Umm al-Qura) — subject to official moon-sighting".
