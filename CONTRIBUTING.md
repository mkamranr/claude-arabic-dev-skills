# Contributing

Thanks for helping! Contributions of new skills, fixes and test cases are welcome —
especially from native Arabic speakers and from people who maintain RTL products.

## Ground rules

1. **One folder per skill** (agents go in `agents/`, slash commands in `commands/`) in `skills/<kebab-case-name>/` with a `SKILL.md`.
   Frontmatter keys allowed: `name` (must equal the folder name), `description`
   (≤ 1024 chars, no `<` or `>`, say *what it does and when to use it*), `license`,
   `compatibility`, `metadata`, `allowed-tools`.
2. **Keep `SKILL.md` under 500 lines.** Move long material to `references/*.md` and link it.
3. **Prefer scripts over prose for anything deterministic** (conversions, XML edits, scans).
   Scripts go in `scripts/`, run with `python scripts/x.py --help`, use the standard library
   where possible, and never require network access to work.
4. **Every script gets a test** in `tests/test_skills.py` (unittest, no pytest needed).
5. **Be honest about uncertainty.** If a result is approximate (calendar fallbacks,
   fuzzy matches), the script must say so in its output.
6. No telemetry, no secrets, no calls home.

## Workflow

```bash
git switch -c feat/<skill-or-fix>
pip install lxml hijridate python-docx pyyaml
python -m unittest discover -s tests -v
```
Open a PR describing: the problem the skill solves, an example prompt that should trigger
it, and before/after output.

## Ideas we'd love help with

- `bilingual-contracts` — generate paired EN/AR clause tables with consistent numbering
- Android `strings.xml`, iOS `.xcstrings` and XLIFF support in `i18n-sync`
- PPTX and XLSX auto-fixers for `arabic-rtl-documents` (DOCX is done)
- More co-upgrade groups and codemod pointers in `dependency-upgrade-planner`
- Hebrew, Persian and Urdu specifics for the RTL skills
- UAE/KSA e-invoicing (PINT AE / ZATCA) validation skill

## Code of conduct

Be kind, assume good intent, and review the code, not the person.
