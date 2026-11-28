---
description: Review an English↔Arabic translation against its source and report errors
argument-hint: "<source-file> <translation-file> [glossary.csv]  |  <bilingual.docx>  |  <file.csv> <source-col> <target-col>"
---

Use the **translation-reviewer** agent to quality-check this translation.

Arguments: $ARGUMENTS
- Two document paths → `pair` mode (first is the source).
- One .docx path → `table` mode (bilingual table).
- A .csv/.xlsx path followed by two column names → `csv` mode.
- An optional `.csv` glossary path anywhere in the arguments → pass it as `--glossary`.

Follow the translation-qa skill end to end and finish with the report file path and the
verdict in one line.
