#!/usr/bin/env python3
"""
upgrade_plan.py — turn "update our dependencies" into a safe, ordered upgrade plan.

Detects ecosystems in a repo, collects outdated packages from the native tool,
classifies each bump (patch / minor / major / 0.x-breaking), groups packages that
must move together (react + react-dom + @types/react, eslint + plugins, ...),
merges in known vulnerabilities, and emits waves:

  Wave 0  security fixes (any size) — do first
  Wave 1  all patch + minor bumps in one batch (non-breaking by semver)
  Wave 2+ one major (or co-upgrade group) per wave, tooling before runtime,
          lowest blast-radius first

Supported collectors (run if the tool is installed and the manifest exists):
  npm / pnpm / yarn (package.json)   -> `npm outdated --json` / `pnpm outdated --format json`
                                        / `yarn outdated --json` (classic) and `npm audit --json`
  pip (requirements*.txt / pyproject) -> `pip list --outdated --format json` (current env!) and `pip-audit -f json`
  go (go.mod)                         -> `go list -m -u -json all`
  cargo (Cargo.toml)                  -> `cargo outdated --format json` (needs cargo-outdated)

Usage:
  upgrade_plan.py [REPO_DIR] [--format md|json] [--no-audit] [--include-dev/--prod-only]
  upgrade_plan.py --from-json outdated.json --ecosystem npm     # offline: feed saved tool output

Exit 0 always (the plan is informational). Standard library only.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

# ---------------------------------------------------------------- semver
VER_RE = re.compile(r"v?(\d+)(?:\.(\d+))?(?:\.(\d+))?([-+.]?[0-9A-Za-z.\-+]*)?")


def parse_ver(v):
    if not v:
        return None
    m = VER_RE.search(str(v))
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups()[:3]) + ((m.group(4) or "").lstrip("-+."),)


def bump_kind(cur, new):
    a, b = parse_ver(cur), parse_ver(new)
    if not a or not b:
        return "unknown"
    if b[3] and not a[3]:
        return "prerelease"
    if b[0] != a[0]:
        return "major"
    if a[0] == 0 and b[1] != a[1]:
        return "major"  # 0.x minor bumps are breaking by semver convention
    if b[1] != a[1]:
        return "minor"
    if b[2] != a[2]:
        return "patch"
    return "same" if b[3] == a[3] else "prerelease"


# ---------------------------------------------------------------- co-upgrade groups
GROUPS = [
    ("react", r"^(react|react-dom|react-test-renderer|@types/react|@types/react-dom|react-is)$"),
    ("next", r"^(next|eslint-config-next|@next/.+)$"),
    ("vue", r"^(vue|@vue/.+|vue-router|pinia|vite-plugin-vue.*|@vitejs/plugin-vue.*)$"),
    ("angular", r"^(@angular/.+|@angular-devkit/.+|@schematics/angular|zone\.js)$"),
    ("nestjs", r"^@nestjs/.+$"),
    ("vite", r"^(vite|@vitejs/.+|vitest|@vitest/.+)$"),
    ("eslint", r"^(eslint|@eslint/.+|eslint-plugin-.+|eslint-config-.+|@typescript-eslint/.+|typescript-eslint)$"),
    ("jest", r"^(jest|ts-jest|babel-jest|@types/jest|jest-environment-.+|@jest/.+)$"),
    ("babel", r"^@babel/.+$"),
    ("storybook", r"^(storybook|@storybook/.+)$"),
    ("prisma", r"^(prisma|@prisma/client)$"),
    ("tailwind", r"^(tailwindcss|@tailwindcss/.+|postcss|autoprefixer)$"),
    ("mui", r"^@mui/.+$"),
    ("aws-sdk-v3", r"^@aws-sdk/.+$"),
    ("opentelemetry", r"^@opentelemetry/.+$"),
    ("django", r"^(django|djangorestframework|django-.+)$"),
    ("pytest", r"^(pytest|pytest-.+)$"),
    ("sqlalchemy", r"^(sqlalchemy|alembic|flask-sqlalchemy)$"),
    ("pydantic", r"^(pydantic|pydantic-core|pydantic-settings|fastapi)$"),
    ("numpy-stack", r"^(numpy|pandas|scipy|scikit-learn|numba)$"),
    ("tokio", r"^(tokio|tokio-.+|hyper|axum|tower|tower-http)$"),
    ("serde", r"^(serde|serde_json|serde_derive)$"),
    ("k8s-go", r"^k8s\.io/.+$"),
    ("otel-go", r"^go\.opentelemetry\.io/.+$"),
]
TOOLING = re.compile(r"^(@types/.+|eslint.*|@eslint/.+|prettier.*|typescript|ts-node|tsx|jest.*|vitest|@vitest/.+|"
                     r"@typescript-eslint/.+|husky|lint-staged|@commitlint/.+|webpack.*|rollup.*|esbuild|"
                     r"@babel/.+|babel-.+|storybook|@storybook/.+|pytest.*|mypy|ruff|black|flake8|isort|"
                     r"pre-commit|coverage|tox|nox|playwright|@playwright/.+|cypress)$", re.I)
HIGH_RISK = re.compile(r"^(react|next|vue|@angular/core|django|flask|fastapi|pydantic|sqlalchemy|express|"
                       r"typescript|node|webpack|vite|prisma|@prisma/client|tokio|numpy|pandas|spring-.+|rails)$", re.I)


def group_of(name):
    for g, rx in GROUPS:
        if re.match(rx, name, re.I):
            return g
    return None


# ---------------------------------------------------------------- collectors
def run(cmd, cwd):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=300)
        return p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def load_json(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        # yarn classic prints JSON lines
        rows = []
        for line in s.splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return rows or None


def node_pm(repo):
    if (repo / "pnpm-lock.yaml").exists():
        return "pnpm"
    if (repo / "yarn.lock").exists():
        return "yarn"
    if (repo / "bun.lockb").exists() or (repo / "bun.lock").exists():
        return "bun"
    return "npm"


def dev_names(repo):
    try:
        pj = json.loads((repo / "package.json").read_text())
        return set(pj.get("devDependencies", {}))
    except Exception:
        return set()


def parse_npm_outdated(data, devs=frozenset()):
    pkgs = []
    if isinstance(data, dict):
        for name, info in data.items():
            if isinstance(info, list):  # workspaces: one entry per dependent
                info = info[0]
            pkgs.append({"name": name, "current": info.get("current"), "wanted": info.get("wanted"),
                         "latest": info.get("latest"),
                         "dev": info.get("type") == "devDependencies" or info.get("dependencyType") == "devDependencies" or name in devs})
    elif isinstance(data, list):  # yarn classic jsonl
        for row in data:
            if row.get("type") == "table":
                head = row["data"]["head"]
                for body in row["data"]["body"]:
                    r = dict(zip(head, body))
                    pkgs.append({"name": r.get("Package"), "current": r.get("Current"), "wanted": r.get("Wanted"),
                                 "latest": r.get("Latest"), "dev": r.get("Package Type") == "devDependencies"})
    return pkgs


def collect_node(repo):
    pm = node_pm(repo)
    devs = dev_names(repo)
    if pm == "pnpm" and shutil.which("pnpm"):
        data = load_json(run(["pnpm", "outdated", "--format", "json"], repo))
    elif pm == "yarn" and shutil.which("yarn"):
        data = load_json(run(["yarn", "outdated", "--json"], repo))
    elif shutil.which("npm"):
        data = load_json(run(["npm", "outdated", "--json", "--long"], repo))
    else:
        return pm, [], "npm not installed"
    return pm, parse_npm_outdated(data or {}, devs), None


def collect_node_audit(repo):
    if not shutil.which("npm") or not (repo / "package-lock.json").exists():
        return {}
    data = load_json(run(["npm", "audit", "--json"], repo)) or {}
    vulns = {}
    for name, v in (data.get("vulnerabilities") or {}).items():
        fix = v.get("fixAvailable")
        vulns[name] = {"severity": v.get("severity"),
                       "fix": fix.get("version") if isinstance(fix, dict) else bool(fix)}
    return vulns


def parse_pip_outdated(data):
    return [{"name": d["name"].lower(), "current": d.get("version"), "wanted": None,
             "latest": d.get("latest_version"), "dev": False} for d in (data or [])]


def declared_python(repo):
    names = set()
    for f in list(repo.glob("requirements*.txt")) + list(repo.glob("requirements/*.txt")):
        for line in f.read_text(errors="ignore").splitlines():
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)", line)
            if m and not line.strip().startswith(("#", "-")):
                names.add(m.group(1).lower().replace("_", "-"))
    pp = repo / "pyproject.toml"
    if pp.exists():
        for m in re.finditer(r"""["']([A-Za-z0-9_.\-]+)\s*(?:\[[^\]]*\])?\s*[<>=!~;]""", pp.read_text(errors="ignore")):
            names.add(m.group(1).lower().replace("_", "-"))
    return names


def collect_python(repo):
    py = shutil.which("python3") or shutil.which("python")
    if not py:
        return [], "python not found"
    data = load_json(run([py, "-m", "pip", "list", "--outdated", "--format", "json"], repo))
    pkgs = parse_pip_outdated(data)
    declared = declared_python(repo)
    if declared:
        pkgs = [p for p in pkgs if p["name"].replace("_", "-") in declared]
    note = ("pip inspects the CURRENT environment — activate the project's virtualenv first; "
            "packages declared but not installed are not reported")
    return pkgs, note


def collect_python_audit(repo):
    if not shutil.which("pip-audit"):
        return {}
    data = load_json(run(["pip-audit", "-f", "json"], repo)) or {}
    vulns = {}
    for d in data.get("dependencies", []):
        if d.get("vulns"):
            fixes = [f for v in d["vulns"] for f in v.get("fix_versions", [])]
            vulns[d["name"].lower()] = {"severity": "reported", "fix": max(fixes, key=parse_ver) if fixes else None,
                                        "ids": [v["id"] for v in d["vulns"]]}
    return vulns


def collect_go(repo):
    if not shutil.which("go"):
        return [], "go not installed"
    out = run(["go", "list", "-m", "-u", "-json", "all"], repo)
    pkgs = []
    for chunk in re.findall(r"\{.*?\n\}", out, re.S):
        try:
            m = json.loads(chunk)
        except json.JSONDecodeError:
            continue
        if m.get("Update") and not m.get("Main") and not m.get("Indirect"):
            pkgs.append({"name": m["Path"], "current": m.get("Version"), "wanted": None,
                         "latest": m["Update"].get("Version"), "dev": False})
    return pkgs, None


def collect_cargo(repo):
    if not shutil.which("cargo") or run(["cargo", "outdated", "--version"], repo) == "":
        return [], "cargo-outdated not installed (cargo install cargo-outdated)"
    data = load_json(run(["cargo", "outdated", "--root-deps-only", "--format", "json"], repo)) or {}
    pkgs = [{"name": d["name"], "current": d.get("project"), "wanted": d.get("compat"),
             "latest": d.get("latest"), "dev": d.get("kind") == "Development"}
            for d in data.get("dependencies", []) if d.get("latest") not in (None, "---", d.get("project"))]
    return pkgs, None


# ---------------------------------------------------------------- planning
def enrich(pkgs, eco, vulns):
    for p in pkgs:
        p["ecosystem"] = eco
        p["kind"] = bump_kind(p["current"], p["latest"])
        p["group"] = group_of(p["name"])
        p["tooling"] = bool(TOOLING.match(p["name"])) or p.get("dev", False)
        p["high_risk"] = bool(HIGH_RISK.match(p["name"]))
        v = vulns.get(p["name"]) or vulns.get(p["name"].lower())
        if v:
            p["vuln"] = v
            if isinstance(v.get("fix"), str):
                p["kind"] = bump_kind(p["current"], v["fix"])
    return [p for p in pkgs if p["kind"] != "same"]


def plan(pkgs):
    waves = []
    sec = [p for p in pkgs if p.get("vuln")]
    if sec:
        waves.append({"title": "Wave 0 — security fixes", "why": "known vulnerabilities; upgrade to the minimum fixed version, not necessarily latest",
                      "packages": sec})
    rest = [p for p in pkgs if not p.get("vuln")]
    safe = [p for p in rest if p["kind"] in ("patch", "minor")]
    if safe:
        waves.append({"title": "Wave 1 — patch & minor (batch)", "why": "non-breaking by semver; one PR, run full test suite",
                      "packages": safe})
    majors = [p for p in rest if p["kind"] in ("major", "prerelease", "unknown")]
    # bundle co-upgrade groups
    buckets = {}
    for p in majors:
        key = p["group"] or p["name"]
        buckets.setdefault(key, []).append(p)
    # pull in non-major members of the same group so the group moves together
    for key, items in buckets.items():
        names = {i["name"] for i in items}
        for p in safe:
            if p["group"] == key and p["name"] not in names:
                items.append(dict(p, note="moves with group"))

    def score(item):
        key, items = item
        tooling = all(i["tooling"] for i in items)
        risk = any(i["high_risk"] for i in items)
        return (0 if tooling else 1, 1 if risk else 0, len(items), key)

    for n, (key, items) in enumerate(sorted(buckets.items(), key=score), start=2):
        kind = "tooling" if all(i["tooling"] for i in items) else "runtime"
        waves.append({"title": f"Wave {n} — {key} ({kind}{', high risk' if any(i['high_risk'] for i in items) else ''})",
                      "why": "breaking change possible: read migration guide, apply codemods, one PR",
                      "packages": items})
    return waves


def render_md(eco_info, waves):
    out = ["# Dependency upgrade plan", ""]
    for eco, info in eco_info.items():
        out.append(f"- **{eco}**: {info['count']} outdated" + (f" — _{info['note']}_" if info.get("note") else ""))
    if not waves:
        out += ["", "Everything is up to date."]
        return "\n".join(out)
    for w in waves:
        out += ["", f"## {w['title']}", f"_{w['why']}_", "", "| Package | Current | Target | Bump | Notes |", "|---|---|---|---|---|"]
        for p in w["packages"]:
            target = p["vuln"]["fix"] if p.get("vuln") and isinstance(p["vuln"].get("fix"), str) else p["latest"]
            notes = []
            if p.get("vuln"):
                notes.append(f"⚠ {p['vuln'].get('severity')} vuln" + (f" {','.join(p['vuln'].get('ids', []))}" if p["vuln"].get("ids") else ""))
            if p.get("dev"):
                notes.append("dev")
            if p.get("group"):
                notes.append(f"group: {p['group']}")
            if p.get("note"):
                notes.append(p["note"])
            if p["ecosystem"] != "npm" and len(eco_info) > 1:
                notes.append(p["ecosystem"])
            out.append(f"| `{p['name']}` | {p['current']} | {target} | {p['kind']} | {'; '.join(notes)} |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", default=".")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--no-audit", action="store_true")
    ap.add_argument("--prod-only", action="store_true", help="skip devDependencies")
    ap.add_argument("--from-json", help="saved output of an outdated command")
    ap.add_argument("--ecosystem", choices=["npm", "pip", "go", "cargo"], help="with --from-json")
    a = ap.parse_args()
    repo = Path(a.repo).resolve()

    all_pkgs, eco_info = [], {}
    if a.from_json:
        data = load_json(Path(a.from_json).read_text())
        eco = a.ecosystem or "npm"
        pkgs = parse_pip_outdated(data) if eco == "pip" else parse_npm_outdated(data, dev_names(repo))
        all_pkgs += enrich(pkgs, eco, {})
        eco_info[eco] = {"count": len(pkgs), "note": f"from {a.from_json}"}
    else:
        if (repo / "package.json").exists():
            pm, pkgs, note = collect_node(repo)
            vulns = {} if a.no_audit else collect_node_audit(repo)
            all_pkgs += enrich(pkgs, "npm", vulns)
            eco_info[f"node ({pm})"] = {"count": len(pkgs), "note": note}
        if any(repo.glob("requirements*.txt")) or (repo / "pyproject.toml").exists() or (repo / "requirements").is_dir():
            pkgs, note = collect_python(repo)
            vulns = {} if a.no_audit else collect_python_audit(repo)
            all_pkgs += enrich(pkgs, "pip", vulns)
            eco_info["python (pip)"] = {"count": len(pkgs), "note": note}
        if (repo / "go.mod").exists():
            pkgs, note = collect_go(repo)
            all_pkgs += enrich(pkgs, "go", {})
            eco_info["go"] = {"count": len(pkgs), "note": note}
        if (repo / "Cargo.toml").exists():
            pkgs, note = collect_cargo(repo)
            all_pkgs += enrich(pkgs, "cargo", {})
            eco_info["rust (cargo)"] = {"count": len(pkgs), "note": note}
        if not eco_info:
            sys.exit(f"No supported manifest found in {repo}")
    if a.prod_only:
        all_pkgs = [p for p in all_pkgs if not p.get("dev")]
    waves = plan(all_pkgs)
    if a.format == "json":
        print(json.dumps({"ecosystems": eco_info, "waves": waves}, indent=2))
    else:
        print(render_md(eco_info, waves))


if __name__ == "__main__":
    main()
