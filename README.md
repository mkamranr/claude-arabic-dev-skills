<div align="center">

# Arabic & Developer Workflow Skills for Claude

**Open-source Agent Skills for Arabic / right-to-left content and safe developer maintenance.**

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB.svg?logo=python&logoColor=white)](#requirements)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-compatible-D97757.svg)](https://agentskills.io)
[![Skills](https://img.shields.io/badge/skills-5-success.svg)](#skills)

[Skills](#skills) · [Quick Start](#quick-start) · [Installation](#installation) · [Development](#development) · [Contributing](#contributing)

</div>

---

## Overview

This repository provides five production-ready [Agent Skills](https://agentskills.io) that teach
Claude to handle tasks existing skill collections do not cover:

- **Arabic & RTL** — documents, Hijri dates and Arabic text processing that render and match correctly.
- **Developer workflows** — RTL readiness for web codebases and safe, staged dependency upgrades.

Each skill pairs concise instructions (`SKILL.md`) with a tested, dependency-light Python script,
so results are deterministic rather than improvised.

## Skills

| Skill | Purpose | Script |
| :--- | :--- | :--- |
| [**arabic-rtl-documents**](skills/arabic-rtl-documents) | Correct right-to-left output in Word, PowerPoint, Excel, HTML and PDF | `rtl_docx.py` |
| [**hijri-dates**](skills/hijri-dates) | Umm al-Qura Hijri ⇄ Gregorian conversion and Arabic date formatting | `hijri.py` |
| [**arabic-text-normalize**](skills/arabic-text-normalize) | Normalize Arabic text for search, matching and de-duplication | `ar_normalize.py` |
| [**rtl-i18n-audit**](skills/rtl-i18n-audit) | Audit and auto-fix web codebases for RTL support | `rtl_audit.py` |
| [**dependency-upgrade-planner**](skills/dependency-upgrade-planner) | Plan and execute dependency upgrades in safe, ordered waves | `upgrade_plan.py` |

### Arabic RTL Documents

Fixes the most common Arabic rendering defects in generated files: left-aligned paragraphs,
bold and font size ignored by Arabic text, and table columns in the wrong order. Includes a
`.docx` auditor and automatic fixer, plus a reference covering PPTX, XLSX, HTML and PDF.

### Hijri Dates

Exact Umm al-Qura conversion (1343–1500 AH), Arabic dual-date lines
(e.g. `الجمعة 27 نوفمبر 2026م الموافق 17 جمادى الآخرة 1448هـ`), day-by-day tables for any Hijri
month, and estimated Islamic occasions — clearly labelled as estimates pending official announcement.

### Arabic Text Normalize

Three normalization levels (`display`, `search`, `match`) that unify diacritics, alef/hamza/yaa/
taa-marbuta variants, Arabic-Indic digits, invisible bidi marks and PDF presentation forms.
Adds normalized columns to CSV files and reports likely duplicate names without altering source data.

### RTL i18n Audit

Converts physical CSS, React style keys and Tailwind classes to logical equivalents
(`margin-left` → `margin-inline-start`, `ml-4` → `ms-4`), and produces a review list for icons,
Arabic plural forms, locale-less date/number formatting and concatenated UI strings.

### Dependency Upgrade Planner

Supports npm, pnpm, yarn, pip, Go and Cargo. Classifies each update by semver, merges known
vulnerabilities, keeps co-dependent packages together, and orders work into waves:
security fixes → patch & minor → one major upgrade per wave.

## Quick Start

```bash
# Fix Arabic layout in a Word document
python skills/arabic-rtl-documents/scripts/rtl_docx.py fix report.docx report-rtl.docx --lang ar-AE

# Convert a date to Hijri
python skills/hijri-dates/scripts/hijri.py dual 2026-11-27

# Find duplicate Arabic names in a CSV
python skills/arabic-text-normalize/scripts/ar_normalize.py dupes people.csv --column name

# Preview RTL fixes for a web project
python skills/rtl-i18n-audit/scripts/rtl_audit.py src/ --fix --dry-run

# Generate a dependency upgrade plan
python skills/dependency-upgrade-planner/scripts/upgrade_plan.py .
```

Once installed, Claude uses these skills automatically when a request matches —
for example, *"Create this report in Arabic"* or *"Upgrade our dependencies."*

## Installation

### Claude Code

```text
/plugin marketplace add mkamranr/claude-arabic-dev-skills
/plugin install arabic-skills@claude-arabic-dev-skills
/plugin install devflow-skills@claude-arabic-dev-skills
```

Alternatively, copy any folder from `skills/` into `~/.claude/skills/` (personal) or
`.claude/skills/` (project).

### Claude.ai and Claude Desktop

Zip a skill folder and upload it under **Settings → Capabilities → Skills**:

```bash
cd skills && zip -r hijri-dates.zip hijri-dates
```

### Claude API

Upload a skill through the Skills API (`/v1/skills`) and reference it in the container
of a Messages API request.

## Requirements

| Component | Requirement |
| :--- | :--- |
| Python | 3.9 or later |
| `rtl_docx.py` | `lxml` |
| `hijri.py` | `hijridate` *(optional — without it, an approximate calendar is used and flagged)* |
| `ar_normalize.py`, `rtl_audit.py`, `upgrade_plan.py` | Standard library only |
| Tests | `python-docx`, `PyYAML` |

## Repository Structure

```text
claude-arabic-dev-skills/
├── .claude-plugin/
│   └── marketplace.json        # Claude Code plugin marketplace
├── .github/workflows/ci.yml    # Continuous integration
├── skills/
│   ├── arabic-rtl-documents/
│   ├── arabic-text-normalize/
│   ├── dependency-upgrade-planner/
│   ├── hijri-dates/
│   └── rtl-i18n-audit/
├── tests/
├── CONTRIBUTING.md
├── LICENSE
└── README.md
```

Each skill folder contains a `SKILL.md` and a `scripts/` directory; some include `references/`.

## Development

```bash
pip install lxml hijridate python-docx pyyaml
python -m unittest discover -s tests -v
```

The test suite validates every `SKILL.md` frontmatter and exercises each script.
CI runs it on Python 3.9 and 3.12 for every push and pull request.

## Contributing

Contributions are welcome — new skills, fixes and test cases, especially from native Arabic
speakers and teams shipping RTL products. Please read [CONTRIBUTING.md](CONTRIBUTING.md) before
opening a pull request.

## Disclaimer

Hijri occasion dates are calculated estimates; official dates are determined by moon-sighting
authorities. Review all automated code changes and dependency upgrades before merging.
This project is not affiliated with or endorsed by Anthropic.

## License

Released under the [Apache License 2.0](LICENSE).
