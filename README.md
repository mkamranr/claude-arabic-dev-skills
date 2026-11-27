# claude-arabic-dev-skills

Open-source [Agent Skills](https://agentskills.io) for Claude covering two gaps the existing
skill collections leave open: **Arabic / right-to-left work** and **safe developer
maintenance workflows**. Every skill ships with a tested, dependency-light script, not just
instructions.

| Skill | What it gives Claude | Script |
|---|---|---|
| [`arabic-rtl-documents`](skills/arabic-rtl-documents) | Correct RTL Word/PowerPoint/Excel/HTML/PDF output: paragraph & run direction, complex-script fonts, Arabic bold/size (`bCs`/`szCs`), mirrored tables, bilingual layouts | `rtl_docx.py audit\|fix` — finds and repairs RTL problems in any .docx |
| [`hijri-dates`](skills/hijri-dates) | Exact Umm al-Qura Hijri ⇄ Gregorian conversion, Arabic dual-date lines, Ramadan timetables, estimated Islamic occasions with proper caveats | `hijri.py to-hijri\|to-gregorian\|dual\|month\|occasions` |
| [`arabic-text-normalize`](skills/arabic-text-normalize) | Search/match/dedupe Arabic text: diacritics, alef/hamza/yaa/taa-marbuta variants, digits, invisible bidi marks, PDF presentation forms | `ar_normalize.py text\|csv\|dupes\|compare` |
| [`rtl-i18n-audit`](skills/rtl-i18n-audit) | Make a web codebase RTL-ready: physical → logical CSS, React styles and Tailwind classes, plus review list (icons, plurals, locale-less Intl, string concatenation) | `rtl_audit.py PATH [--fix] [--dry-run]` |
| [`dependency-upgrade-planner`](skills/dependency-upgrade-planner) | Safe upgrades for npm/pnpm/yarn, pip, Go, Cargo: semver classification, vulnerability merge, co-upgrade groups, ordered waves, per-wave test & commit loop | `upgrade_plan.py [repo]` |

## Why these

A survey of [anthropics/skills](https://github.com/anthropics/skills) and the two largest
community indexes (travisvn/awesome-claude-skills, ComposioHQ/awesome-claude-skills)
in November 2026 found no skills for Arabic/RTL documents, Hijri dates, Arabic text
normalization, RTL codebase audits or dependency-upgrade planning. Meanwhile these are
everyday failure modes:

- Arabic in generated .docx renders left-aligned, ignores bold and font size, and puts
  table columns in the wrong order — because `w:bidi`, `w:rtl`, `w:bCs`, `w:szCs`,
  `w:bidiVisual` are missing.
- Hijri dates "computed" by a model are often off by a day or more.
- `أميرة` ≠ `اميره` ≠ `اميرة` breaks joins, searches and de-duplication.
- `margin-left` / `pl-4` / `text-left` across a codebase is what actually blocks an Arabic launch.
- "Update all dependencies" as one giant bump produces an unreviewable, red PR.

## Install

**Claude Code**
```
/plugin marketplace add <your-github-user>/claude-arabic-dev-skills
/plugin install arabic-skills@claude-arabic-dev-skills
/plugin install devflow-skills@claude-arabic-dev-skills
```
Or copy any folder from `skills/` into `~/.claude/skills/` (personal) or `.claude/skills/` (project).

**Claude.ai / Claude desktop** — zip a skill folder (e.g. `cd skills && zip -r hijri-dates.zip hijri-dates`)
and upload it under *Settings → Capabilities → Skills*.

**Claude API** — upload via the Skills API (`/v1/skills`) and reference the skill in the
container of a Messages request.

## Requirements

Python 3.8+. Optional extras: `lxml` (rtl_docx), `hijridate` (exact Umm al-Qura; otherwise an
approximate arithmetic calendar is used and flagged), `python-docx` + `PyYAML` (tests only).
`rtl_audit.py`, `ar_normalize.py` and `upgrade_plan.py` use the standard library only.

## Development

```bash
pip install lxml hijridate python-docx pyyaml
python -m unittest discover -s tests -v
```
CI runs the same tests plus frontmatter validation on every push (see `.github/workflows/ci.yml`).
See [CONTRIBUTING.md](CONTRIBUTING.md) for how to add a skill.

## Disclaimer

Hijri occasion dates are calculated estimates; official dates are set by moon-sighting
authorities. Always review automated code changes (`--fix`) and dependency upgrades before
merging. Not affiliated with Anthropic.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
