---
name: dependency-upgrade-planner
description: Plan and execute dependency upgrades safely — detects npm/pnpm/yarn, pip, Go and Cargo projects, lists outdated packages, classifies patch/minor/major (treating 0.x minors as breaking), merges npm audit / pip-audit vulnerabilities, keeps co-dependent packages together (react + react-dom + @types/react, eslint + plugins, @angular/*, pytest plugins) and produces ordered upgrade waves, then walks through each wave with changelog review, codemods, tests and one commit per wave. Use when asked to update, bump or upgrade dependencies, fix outdated or vulnerable packages, handle Dependabot/Renovate backlogs, or migrate a framework major version.
license: Apache-2.0
compatibility: Python 3.8+ (stdlib only). Uses whichever of npm, pnpm, yarn, pip, pip-audit, go, cargo-outdated are installed.
metadata:
  version: "1.0.0"
---

# Dependency upgrade planner

"Update all dependencies" done as one big `npm update`/`ncu -u` produces a red build and a
diff nobody can review. This skill turns it into small, ordered, reversible steps.

## 1. Plan

```bash
python scripts/upgrade_plan.py <repo>              # markdown plan
python scripts/upgrade_plan.py <repo> --format json
python scripts/upgrade_plan.py <repo> --prod-only  # ignore devDependencies
python scripts/upgrade_plan.py --from-json outdated.json --ecosystem npm   # no network / CI artefact
```
Prerequisites: dependencies installed (`npm ci`, active Python venv), clean git tree,
and a test command that currently passes — **run the tests first**; if they already fail,
stop and tell the user, because you can't attribute failures afterwards.

Show the plan to the user and confirm scope (all waves, security only, or prod only)
before changing anything.

## 2. Execute wave by wave

For **each** wave:

1. Branch or commit point: `git switch -c deps/wave-N-<name>` (or one commit per wave).
2. Read what changes — for every major:
   - The package's CHANGELOG / GitHub releases / official migration guide for **every
     major between current and target** (React 17→19 means reading 18 *and* 19 notes).
   - Note removed APIs, changed defaults, new peer-dependency and runtime minimums
     (Node, Python, Go versions) — a runtime bump may block the wave.
3. Upgrade only that wave's packages, pinned to the target shown:
   - npm `npm install react@19.3.1 react-dom@19.3.1 @types/react@19…` (pnpm add / yarn add)
   - pip: edit the requirement pins, then `pip install -r requirements.txt` and regenerate
     any lock (`pip-compile`, `uv lock`, `poetry lock`)
   - go: `go get module@vX && go mod tidy`; cargo: edit `Cargo.toml`, `cargo update -p name`
4. Apply official codemods when they exist (examples: `npx @next/codemod`,
   `npx codemod react/19/migration-recipe`, `npx @angular/cli update`, `npx storybook@latest upgrade`,
   `npx @eslint/migrate-config` for flat config, `django-upgrade`, `pyupgrade`). Check
   the migration guide for the current command rather than guessing flags.
5. Search the codebase for every removed/renamed API from the notes (`grep -rn`), fix them.
6. Run: install → type-check → lint → unit tests → build → (e2e if present).
7. Green → commit `chore(deps): <wave summary>` with a bullet list of versions and notable
   breaking changes handled. Red → fix if the cause is clear and local; otherwise revert
   the wave, record why, and continue with the next independent wave.

## 3. Report

Finish with a table: wave, packages, result (✅ merged / ⏭ skipped / ❌ reverted + reason),
follow-ups (e.g. "eslint 10 requires flat config — needs decision"), and any remaining
vulnerabilities with their severity.

## Rules

- Security wave first, and upgrade to the **minimum fixed version** unless the user asks
  for latest. If the fix needs a major, say so and treat it as a major wave.
- Never use `npm audit fix --force` or `--legacy-peer-deps` / `--force` to silence peer
  conflicts; resolve the conflict by moving the group together.
- Keep groups together (the script bundles them). Framework + its type packages + its
  test renderer always move in the same wave. In Angular projects TypeScript, RxJS and
  zone.js follow `ng update`'s required versions, not "latest".
- Don't bump a package past what the project's runtime supports (check `engines`,
  `python_requires`, `go` directive, `rust-version`, Docker base image, CI matrix).
- Monorepos: run per workspace or use the workspace-aware command; keep one version per
  package across workspaces when possible.
- Lockfile only changes are fine in Wave 1; never hand-edit lockfiles.
- Prereleases (`-rc`, `-beta`) are listed but should be skipped unless the user asks.
