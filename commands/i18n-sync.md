---
description: Check app translation files against the base language and fill missing translations
argument-hint: "[locale-dir] [target-locales, e.g. ar,fr]"
---

Use the **i18n-translator** agent to bring the translation files up to date.

Arguments: $ARGUMENTS
- First argument (optional): the locale directory. If absent, detect it.
- Second argument (optional): comma-separated target locales. If absent, use every locale
  that has errors.

Follow the i18n-sync skill: check → export-missing → translate → merge (dry run first) →
re-check, then report what changed and what still needs human review.
