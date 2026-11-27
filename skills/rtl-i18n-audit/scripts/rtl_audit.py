#!/usr/bin/env python3
"""
rtl_audit.py — find (and optionally fix) code that breaks right-to-left layouts.

Scans CSS/SCSS/LESS, JSX/TSX/JS/TS, Vue, Svelte, Astro and HTML for:
  [fixable] physical CSS properties  margin-left -> margin-inline-start, left: -> inset-inline-start, ...
  [fixable] text-align / float left|right          -> start|end, inline-start|inline-end
  [fixable] React/JS style keys                     marginLeft -> marginInlineStart, ...
  [fixable] Tailwind physical utilities in class/className attributes
                                                    ml-4 -> ms-4, pr-2 -> pe-2, text-left -> text-start,
                                                    left-0 -> start-0, rounded-l -> rounded-s, border-r -> border-e ...
  [review]  4-value margin/padding shorthands, translateX(), background-position left/right,
            hard-coded direction: ltr, <html> without lang/dir, directional icon names,
            toLocale*String()/Intl.* without an explicit locale, string-concatenated UI text.

Usage:
  rtl_audit.py PATH [PATH ...] [--format md|json] [--fix] [--dry-run]
              [--exclude node_modules,dist,build,.next,vendor] [--no-tailwind]

  --fix       rewrite fixable findings in place (keeps a .rtlbak copy unless --no-backup)
  --dry-run   with --fix, print a unified diff instead of writing

Exit code: 0 = no findings, 1 = findings remain.
Standard library only.
"""
import argparse
import difflib
import json
import os
import re
import shutil
import sys
from pathlib import Path

CSS_EXT = {".css", ".scss", ".sass", ".less", ".styl", ".pcss"}
MARKUP_EXT = {".html", ".htm", ".vue", ".svelte", ".astro", ".jsx", ".tsx", ".js", ".ts", ".mjs", ".cjs", ".erb", ".twig", ".njk", ".hbs", ".php", ".cshtml", ".razor"}
DEFAULT_EXCLUDE = {"node_modules", "dist", "build", ".next", ".nuxt", "out", "vendor", ".git", "coverage", "__pycache__", ".svelte-kit", "storybook-static"}

# ------------------------------------------------------------------ CSS properties
CSS_PROPS = {
    "margin-left": "margin-inline-start", "margin-right": "margin-inline-end",
    "padding-left": "padding-inline-start", "padding-right": "padding-inline-end",
    "border-left": "border-inline-start", "border-right": "border-inline-end",
    "border-left-width": "border-inline-start-width", "border-right-width": "border-inline-end-width",
    "border-left-color": "border-inline-start-color", "border-right-color": "border-inline-end-color",
    "border-left-style": "border-inline-start-style", "border-right-style": "border-inline-end-style",
    "border-top-left-radius": "border-start-start-radius", "border-top-right-radius": "border-start-end-radius",
    "border-bottom-left-radius": "border-end-start-radius", "border-bottom-right-radius": "border-end-end-radius",
    "scroll-margin-left": "scroll-margin-inline-start", "scroll-margin-right": "scroll-margin-inline-end",
    "scroll-padding-left": "scroll-padding-inline-start", "scroll-padding-right": "scroll-padding-inline-end",
    "left": "inset-inline-start", "right": "inset-inline-end",
}
# property must be at a declaration start: after { ; or line start, not part of another word (e.g. "padding-left" inside "--x-padding-left")
CSS_PROP_RE = re.compile(r"(?P<pre>(?:^|[{;\s]))(?P<prop>" + "|".join(sorted(map(re.escape, CSS_PROPS), key=len, reverse=True)) + r")(?P<post>\s*:)(?!:)", re.M)
CSS_VALUE_RE = re.compile(r"(?P<pre>(?:^|[{;\s])(?:text-align|float|clear)\s*:\s*)(?P<val>left|right)\b", re.M)
TRANSITION_RE = re.compile(r"(?:^|[{;\s])(?P<prop>transition(?:-property)?|will-change)\s*:(?P<val>[^;{}]*)", re.M)
PHYS_IN_VALUE_RE = re.compile(r"(?<![\w-])(?:" + "|".join(sorted((re.escape(k) for k in CSS_PROPS if "-" in k), key=len, reverse=True)) + r")(?![\w-])")
CSS_VALUE_MAP = {("text-align", "left"): "start", ("text-align", "right"): "end",
                 ("float", "left"): "inline-start", ("float", "right"): "inline-end",
                 ("clear", "left"): "inline-start", ("clear", "right"): "inline-end"}

# ------------------------------------------------------------------ JS style objects
JS_KEYS = {
    "marginLeft": "marginInlineStart", "marginRight": "marginInlineEnd",
    "paddingLeft": "paddingInlineStart", "paddingRight": "paddingInlineEnd",
    "borderLeft": "borderInlineStart", "borderRight": "borderInlineEnd",
    "borderLeftWidth": "borderInlineStartWidth", "borderRightWidth": "borderInlineEndWidth",
    "borderLeftColor": "borderInlineStartColor", "borderRightColor": "borderInlineEndColor",
    "borderTopLeftRadius": "borderStartStartRadius", "borderTopRightRadius": "borderStartEndRadius",
    "borderBottomLeftRadius": "borderEndStartRadius", "borderBottomRightRadius": "borderEndEndRadius",
}
JS_KEY_RE = re.compile(r"(?<![\w$.])(?P<key>" + "|".join(sorted(JS_KEYS, key=len, reverse=True)) + r")(?P<post>\s*:)")
JS_ALIGN_RE = re.compile(r"(?P<pre>\btextAlign\s*:\s*['\"])(?P<val>left|right)(?=['\"])")

# ------------------------------------------------------------------ Tailwind
TW_PREFIX_MAP = {  # physical -> logical (Tailwind >= 3.3)
    "ml": "ms", "mr": "me", "pl": "ps", "pr": "pe",
    "left": "start", "right": "end",
    "rounded-l": "rounded-s", "rounded-r": "rounded-e",
    "rounded-tl": "rounded-ss", "rounded-tr": "rounded-se", "rounded-bl": "rounded-es", "rounded-br": "rounded-ee",
    "border-l": "border-s", "border-r": "border-e",
    "scroll-ml": "scroll-ms", "scroll-mr": "scroll-me", "scroll-pl": "scroll-ps", "scroll-pr": "scroll-pe",
}
TW_EXACT_MAP = {"text-left": "text-start", "text-right": "text-end",
                "float-left": "float-start", "float-right": "float-end",
                "clear-left": "clear-start", "clear-right": "clear-end"}
TW_REVIEW = {"space-x-": "space-x-* is physical; add rtl:space-x-reverse or use gap-*",
             "divide-x": "divide-x is physical; add rtl:divide-x-reverse",
             "translate-x-": "translate-x is physical; mirror with rtl:-translate-x-* if it encodes direction",
             "bg-left": "bg-left/right is physical", "bg-right": "bg-left/right is physical",
             "origin-left": "origin-left is physical", "origin-right": "origin-right is physical"}
CLASS_ATTR_RE = re.compile(r"""(?P<attr>\b(?:class|className|:class|class:list)\s*=\s*)(?P<q>["'`{])""")

TW_TOKEN_RE = re.compile(
    r"(?P<head>(?:^|(?<=[\s\"'`]))(?:[\w\-\[\]&:@/.]*:)?!?-?)"
    r"(?P<util>" + "|".join(sorted(map(re.escape, TW_PREFIX_MAP), key=len, reverse=True)) + r")"
    r"(?P<tail>(?:-[\w.\[\]/%()#,]+)?)(?=$|[\s\"'`])"
)
TW_EXACT_RE = re.compile(r"(?P<head>(?:^|(?<=[\s\"'`]))(?:[\w\-\[\]&:@/.]*:)?!?)(?P<util>" + "|".join(TW_EXACT_MAP) + r")(?=$|[\s\"'`])")

# ------------------------------------------------------------------ review-only patterns
REVIEW_PATTERNS = [
    ("css", re.compile(r"(?:^|[{;\s])(margin|padding)\s*:\s*[^;{}]*?\S+\s+\S+\s+\S+\s+\S+\s*(?:;|$)", re.M),
     "4-value margin/padding shorthand: left/right values do not flip — use margin-block + margin-inline"),
    ("css", re.compile(r"translateX\(\s*-?[\d.]"), "translateX() with a fixed direction — mirror under [dir=rtl] if it encodes direction"),
    ("css", re.compile(r"background-position[^;]*\b(left|right)\b"), "background-position left/right is physical"),
    ("any", re.compile(r"direction\s*:\s*['\"]?ltr"), "hard-coded direction: ltr — ok for code/phone/email fields, otherwise remove"),
    ("markup", re.compile(r"<html(?![^>]*\bdir=)[^>]*>", re.I), "<html> without dir= attribute — set dir from the active locale"),
    ("markup", re.compile(r"<html(?![^>]*\blang=)[^>]*>", re.I), "<html> without lang= attribute"),
    ("markup", re.compile(r"\b(?:Arrow|Chevron|Caret)(?:Left|Right|Forward|Back)\w*|\b(?:arrow|chevron|caret)[-_](?:left|right|forward|back)\b"),
     "directional icon — mirror in RTL (e.g. [dir=rtl] .icon { transform: scaleX(-1) }) unless it means a physical direction"),
    ("script", re.compile(r"\.toLocale(?:Date|Time)?String\(\s*\)"), "toLocale*String() without a locale — pass the app locale (e.g. 'ar-AE')"),
    ("script", re.compile(r"new Intl\.\w+\(\s*\)"), "Intl formatter without an explicit locale"),
    ("script", re.compile(r"""(['"`])[^'"`\n]*[A-Za-z]{3,}[^'"`\n]*\1\s*\+\s*\w+\s*\+\s*(['"`])[^'"`\n]*[A-Za-z]{2,}"""),
     "string concatenation of UI text — word order differs in Arabic; use an ICU message with placeholders"),
]


def iter_files(paths, exclude):
    for p in paths:
        p = Path(p)
        if p.is_file():
            yield p
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if d not in exclude and not d.startswith(".")]
            for f in files:
                fp = Path(root) / f
                if fp.suffix.lower() in CSS_EXT | MARKUP_EXT and not f.endswith(".min.css") and not f.endswith(".min.js"):
                    yield fp


def line_of(text, idx):
    return text.count("\n", 0, idx) + 1


def style_regions(text, suffix):
    """Return list of (start, end) where CSS syntax applies."""
    if suffix in CSS_EXT:
        return [(0, len(text))]
    regions = [(m.start(1), m.end(1)) for m in re.finditer(r"<style[^>]*>(.*?)</style>", text, re.S | re.I)]
    regions += [(m.start(1), m.end(1)) for m in re.finditer(r"""\bstyle\s*=\s*"([^"]*)\"""", text)]
    # styled-components / emotion / lit css`` template literals
    regions += [(m.start(1), m.end(1)) for m in re.finditer(r"(?:styled(?:\.\w+|\([^)]*\))|css|createGlobalStyle|keyframes)\s*`([^`]*)`", text, re.S)]
    return regions


def class_regions(text):
    regs = []
    for m in CLASS_ATTR_RE.finditer(text):
        q = m.group("q")
        start = m.end()
        if q == "{":
            # className={`...`} or className={"..."} or {cn("...")}: scan to matching brace (shallow)
            depth, i = 1, start
            while i < len(text) and depth:
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
            regs.append((start, i - 1))
        else:
            end = text.find(q, start)
            if end != -1:
                regs.append((start, end))
    # common helpers anywhere: cn(...), clsx(...), classNames(...), twMerge(...), cva(...)
    for m in re.finditer(r"\b(?:cn|clsx|classnames|classNames|twMerge|twJoin|cva|tv)\(", text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        regs.append((m.end(), i - 1))
    return regs


def audit_file(path, tailwind=True):
    text = path.read_text(encoding="utf-8", errors="replace")
    suffix = path.suffix.lower()
    findings, edits = [], []  # edits: (start, end, replacement)

    seen = set()

    def add(kind, idx, msg, fixable, rep=None, span=None):
        if (idx, msg) in seen:
            return
        seen.add((idx, msg))
        findings.append({"file": str(path), "line": line_of(text, idx), "kind": kind,
                         "message": msg, "fixable": fixable})
        if fixable and span:
            edits.append((span[0], span[1], rep))

    for (s, e) in style_regions(text, suffix):
        chunk = text[s:e]
        for m in CSS_PROP_RE.finditer(chunk):
            prop = m.group("prop")
            st = s + m.start("prop")
            add("css-property", st, f"{prop} → {CSS_PROPS[prop]}", True, CSS_PROPS[prop], (st, st + len(prop)))
        # property names inside transition / will-change values must be renamed too,
        # otherwise the animation silently stops after the property is converted
        for m in TRANSITION_RE.finditer(chunk):
            for pm in PHYS_IN_VALUE_RE.finditer(m.group("val")):
                st = s + m.start("val") + pm.start()
                old = pm.group(0)
                add("css-value", st, f"{old} → {CSS_PROPS[old]} (in {m.group('prop')})", True, CSS_PROPS[old], (st, st + len(old)))
        for m in CSS_VALUE_RE.finditer(chunk):
            prop = re.search(r"(text-align|float|clear)", m.group("pre")).group(1)
            new = CSS_VALUE_MAP[(prop, m.group("val"))]
            st = s + m.start("val")
            add("css-value", st, f"{prop}: {m.group('val')} → {new}", True, new, (st, st + len(m.group("val"))))

    if suffix in MARKUP_EXT:
        for m in JS_KEY_RE.finditer(text):
            k = m.group("key")
            add("js-style", m.start("key"), f"{k} → {JS_KEYS[k]}", True, JS_KEYS[k], (m.start("key"), m.end("key")))
        for m in JS_ALIGN_RE.finditer(text):
            new = {"left": "start", "right": "end"}[m.group("val")]
            add("js-style", m.start("val"), f"textAlign '{m.group('val')}' → '{new}'", True, new, (m.start("val"), m.end("val")))
        if tailwind:
            for (s, e) in class_regions(text):
                chunk = text[s:e]
                for m in TW_TOKEN_RE.finditer(chunk):
                    util = m.group("util")
                    tail = m.group("tail")
                    # 'left'/'right' alone (without value) aren't Tailwind utilities -> skip
                    if util in ("left", "right") and not tail:
                        continue
                    # rounded-l / border-r may appear without a value; ml/mr/pl/pr need one
                    if util in ("ml", "mr", "pl", "pr", "scroll-ml", "scroll-mr", "scroll-pl", "scroll-pr") and not tail:
                        continue
                    st = s + m.start("util")
                    new = TW_PREFIX_MAP[util]
                    add("tailwind", st, f"{util}{tail} → {new}{tail}", True, new, (st, st + len(util)))
                for m in TW_EXACT_RE.finditer(chunk):
                    st = s + m.start("util")
                    u = m.group("util")
                    add("tailwind", st, f"{u} → {TW_EXACT_MAP[u]}", True, TW_EXACT_MAP[u], (st, st + len(u)))
                for key, msg in TW_REVIEW.items():
                    for m in re.finditer(r"(?:^|(?<=[\s\"'`:]))-?" + re.escape(key), chunk):
                        add("tailwind-review", s + m.start(), msg, False)

    for scope, rx, msg in REVIEW_PATTERNS:
        if scope == "css" and not (suffix in CSS_EXT or style_regions(text, suffix)):
            continue
        if scope in ("markup", "script") and suffix not in MARKUP_EXT:
            continue
        regions = style_regions(text, suffix) if scope == "css" else [(0, len(text))]
        for (s, e) in regions:
            for m in rx.finditer(text, s, e):
                add("review", m.start(), msg, False)

    # de-duplicate overlapping edits
    edits.sort()
    clean, last_end = [], -1
    for st, en, rep in edits:
        if st >= last_end:
            clean.append((st, en, rep)); last_end = en
    return text, findings, clean


def apply_edits(text, edits):
    out, pos = [], 0
    for st, en, rep in edits:
        out.append(text[pos:st]); out.append(rep); pos = en
    out.append(text[pos:])
    return "".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--no-tailwind", action="store_true")
    ap.add_argument("--exclude", default=",".join(sorted(DEFAULT_EXCLUDE)))
    a = ap.parse_args()
    exclude = set(filter(None, a.exclude.split(",")))

    all_findings, fixed_files, fixed_count = [], [], 0
    for f in iter_files(a.paths, exclude):
        try:
            text, findings, edits = audit_file(f, tailwind=not a.no_tailwind)
        except (OSError, UnicodeError) as e:
            print(f"skip {f}: {e}", file=sys.stderr)
            continue
        if a.fix and edits:
            new = apply_edits(text, edits)
            if a.dry_run:
                sys.stdout.writelines(difflib.unified_diff(text.splitlines(True), new.splitlines(True), str(f), str(f) + " (rtl)"))
            else:
                if not a.no_backup:
                    shutil.copy2(f, str(f) + ".rtlbak")
                f.write_text(new, encoding="utf-8")
            fixed_files.append(str(f)); fixed_count += len(edits)
            findings = [x for x in findings if not x["fixable"]]
        all_findings += findings

    if a.fix and a.dry_run:
        return 0
    if a.format == "json":
        print(json.dumps({"fixed": fixed_count, "fixed_files": fixed_files, "findings": all_findings}, indent=2))
    else:
        fixable = [x for x in all_findings if x["fixable"]]
        review = [x for x in all_findings if not x["fixable"]]
        print(f"# RTL audit\n\nFixable: {len(fixable)}   Needs review: {len(review)}" + (f"   Fixed: {fixed_count} in {len(fixed_files)} files" if a.fix else ""))
        for title, group in (("Auto-fixable (run with --fix)", fixable), ("Needs human review", review)):
            if not group:
                continue
            print(f"\n## {title}\n")
            for x in group:
                print(f"- `{x['file']}:{x['line']}` [{x['kind']}] {x['message']}")
    return 1 if all_findings else 0


if __name__ == "__main__":
    sys.exit(main())
