---
name: i18n-sync
description: Keep app translation files in sync with the base language and fill the gaps — finds missing, empty, untranslated, obsolete and broken keys (placeholder mismatches, invalid ICU syntax, missing plural forms such as Arabic's six) across i18next, next-intl, vue-i18n, react-intl/FormatJS JSON, Flutter ARB, Rails/Symfony YAML and gettext PO files, then exports the gaps for translation and merges translations back with validation. Use when adding a language to an app, when translations are out of date or missing, before a release, when reviewing locale files in a PR, or when the user asks to translate an app's strings (especially into Arabic).
license: Apache-2.0
compatibility: Python 3.9+, standard library only. PyYAML for YAML files. Node.js optional (used for current CLDR plural rules; built-in table otherwise).
metadata:
  version: "1.0.0"
---

# i18n sync

Translation files drift: developers add English keys, nobody adds the Arabic ones, a
translator renames `{{name}}` to `{{nom}}`, and Arabic plurals get two forms instead of six.
The app still builds — users just see raw keys, English fallbacks or crashes in ICU
formatting. This skill finds every gap mechanically and closes it safely.

## Workflow

1. **Locate the locale directory and base language.** Look for `locales/`, `messages/`,
   `i18n/`, `lang/`, `l10n/`, `config/locales/`, `*.arb`, `LC_MESSAGES/`. The base is the
   language developers write first (usually `en`); check the i18n config if unsure.
2. **Check:**
   ```bash
   python scripts/i18n_sync.py check <dir> --base en               # all detected locales
   python scripts/i18n_sync.py check <dir> --base en --targets ar --format json
   ```
   Show the summary table to the user. Brand names and codes legitimately stay identical —
   put them in an allow-list file (one key or exact text per line) and pass
   `--allow-identical i18n-allow.txt`.
3. **Export the gaps:**
   ```bash
   python scripts/i18n_sync.py export-missing <dir> --base en --target ar -o todo_ar.json \
       --include identical,placeholders,icu-syntax,fuzzy
   ```
   Each item has `source`, `current` (if any), required `placeholders` and, for plurals,
   the `plural_categories` the target language needs.
4. **Translate** — fill each item's `translation` in `todo_ar.json` yourself, following
   the rules below (read the surrounding keys for context: a key named `button.save`
   needs a short imperative, `errors.network` a full sentence). For PO plural entries the
   translation is a list with one string per plural form, in CLDR order.
   For large files, translate in batches of ~100 items and keep terminology consistent;
   if the project has a glossary, follow it.
5. **Merge** — validation runs before anything is written; rejected items are listed:
   ```bash
   python scripts/i18n_sync.py merge todo_ar.json --dry-run
   python scripts/i18n_sync.py merge todo_ar.json
   ```
   Fix rejected items and merge again. Keys are written in the base file's order;
   i18next plural keys are grouped `_zero … _other`.
6. **Optionally prune** keys that no longer exist in the base:
   `python scripts/i18n_sync.py prune <dir> --base en --target ar --dry-run` (then without).
   Confirm with the user first — obsolete keys may still be used by an older app version.
7. **Re-run `check`** and report: counts before/after, anything left for human review
   (legal text, marketing copy, ambiguous keys).

## Translation rules

- **Placeholders, tags and nesting are code.** Keep `{name}`, `{{count}}`, `%s`, `%1$s`,
  `%(name)s`, `%{name}`, `<0>…</0>`, `<b>…</b>`, `$t(key)` exactly — never translate,
  rename or drop them. Reorder them freely to fit the target grammar.
- **ICU** `{count, plural, …}` / `{g, select, …}`: translate only the text inside branches;
  keys like `one`, `other`, `=0`, `male` stay as they are. Keep `#`.
- **Arabic plurals need all six forms** (the script tells you which are missing):

  | Category | Numbers | Example ("message") |
  |---|---|---|
  | zero | 0 | لا توجد رسائل |
  | one | 1 | رسالة واحدة |
  | two | 2 | رسالتان |
  | few | 3–10 | {{count}} رسائل (plural) |
  | many | 11–99 | {{count}} رسالةً (singular, accusative) |
  | other | 100+, fractions | {{count}} رسالة (singular) |

  zero/one/two forms usually omit the number — the script accepts that. Numbers 3–10 take
  the opposite gender of the noun (ثلاث رسائل / ثلاثة ملفات); with a placeholder the
  digit is rendered, so only the noun form matters.
- **Register**: Modern Standard Arabic, concise UI style. Buttons are imperatives or
  verbal nouns consistently (حفظ / إلغاء / تسجيل الخروج). Avoid gendered "you" where a
  neutral form exists (use verbal nouns or plural forms) unless the app already addresses
  users in one gender.
- **Do not translate**: product/brand names, code identifiers, units in code, URLs,
  email addresses, keyboard shortcuts.
- Arabic punctuation in Arabic text: `،` `؛` `؟`. Keep Western digits unless the project
  uses Arabic-Indic digits elsewhere — digits normally come from the formatter, not the string.
- Never put bidi control characters into strings to "fix" layout; fix it in the UI
  (see `rtl-i18n-audit`).

## CI guard

```yaml
- run: python skills/i18n-sync/scripts/i18n_sync.py check src/locales --base en --allow-identical i18n-allow.txt
```
Exit code is 1 when any error exists (missing, empty, placeholders, ICU syntax, plural);
add `--strict` to fail on warnings (identical, obsolete, fuzzy) too.

## Limits

Detects locale files by directory or filename (`en/…`, `en.json`, `app_en.arb`,
`en/LC_MESSAGES/x.po`). Not supported yet: Android `strings.xml`, iOS `.strings`/
`.xcstrings`, XLIFF, `.properties` — for those, convert or check by hand using the same rules.
PO catalogs for a brand-new language are created with `msginit`, not by this script.
YAML writes drop comments (PyYAML limitation); tell the user before merging into YAML.
