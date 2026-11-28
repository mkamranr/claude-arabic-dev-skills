#!/usr/bin/env python3
"""
i18n_sync.py — keep translation files in sync with the base language.

Formats: JSON (nested or flat; i18next, next-intl, vue-i18n, react-intl, FormatJS),
         Flutter ARB, YAML (Rails / Symfony; needs PyYAML), gettext PO.
Layouts: <dir>/<lang>/<namespace>.json   <dir>/<lang>.json   <dir>/app_<lang>.arb
         <dir>/<lang>.yml (root key = lang)   <dir>/<lang>/LC_MESSAGES/<domain>.po   <dir>/<lang>.po

Checks for every target locale against the base locale:
  missing        key in base, absent in target
  obsolete       key in target, absent in base
  empty          value is empty / msgstr empty
  identical      value equals the base text (probably untranslated)
  placeholders   {name} {{name}} %s %1$s %(name)s %{name} <tag> <0> $t(key) differ
  icu-syntax     unbalanced braces / malformed plural or select
  plural         target lacks CLDR plural categories it needs
                 (Arabic needs zero, one, two, few, many, other) — ICU messages,
                 i18next _zero/_one/... keys, and PO nplurals
  fuzzy          PO entry marked fuzzy

Commands:
  i18n_sync.py check  DIR --base en [--targets ar,fr] [--format md|json] [--strict]
                      [--allow-identical FILE]   # one key or exact text per line
  i18n_sync.py export-missing DIR --base en --target ar -o todo_ar.json
                      [--include identical,placeholders,icu-syntax,fuzzy]
  i18n_sync.py merge  todo_ar.json [--dry-run]    # validates each translation, then writes
  i18n_sync.py prune  DIR --base en --target ar [--dry-run]

Exit code of `check`: 1 if errors (or any finding with --strict), else 0.
Standard library only (PyYAML optional for YAML).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, OrderedDict
from pathlib import Path

LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:[-_][A-Za-z]{4})?(?:[-_](?:[A-Z]{2}|\d{3}))?$")
PLURAL_SUFFIXES = ("zero", "one", "two", "few", "many", "other")
I18NEXT_PLURAL_RE = re.compile(r"^(?P<stem>.+)_(?P<cat>zero|one|two|few|many|other)$")
JSON_EXT = {".json", ".arb"}
YAML_EXT = {".yml", ".yaml"}

FALLBACK_PLURALS = {
    "ar": ["zero", "one", "two", "few", "many", "other"],
    "he": ["one", "two", "other"], "iw": ["one", "two", "other"],
    "fr": ["one", "many", "other"], "es": ["one", "many", "other"], "pt": ["one", "many", "other"],
    "it": ["one", "many", "other"], "ca": ["one", "many", "other"],
    "ru": ["one", "few", "many", "other"], "uk": ["one", "few", "many", "other"],
    "pl": ["one", "few", "many", "other"], "cs": ["one", "few", "many", "other"],
    "sk": ["one", "few", "many", "other"], "lt": ["one", "few", "many", "other"],
    "ro": ["one", "few", "other"], "sl": ["one", "two", "few", "other"], "ga": ["one", "two", "few", "many", "other"],
    "cy": ["zero", "one", "two", "few", "many", "other"],
    "ja": ["other"], "zh": ["other"], "ko": ["other"], "th": ["other"], "vi": ["other"],
    "id": ["other"], "ms": ["other"], "lo": ["other"], "my": ["other"],
}
_plural_cache = {}


def plural_categories(lang):
    """CLDR cardinal categories for a locale. Uses Node's Intl if present (current CLDR)."""
    base = re.split(r"[-_]", lang)[0].lower()
    if lang in _plural_cache:
        return _plural_cache[lang]
    cats = None
    if shutil.which("node"):
        try:
            out = subprocess.run(["node", "-e", "process.stdout.write(JSON.stringify(new Intl.PluralRules(process.argv[1]).resolvedOptions().pluralCategories))",
                                  lang.replace("_", "-")], capture_output=True, text=True, timeout=10).stdout
            cats = json.loads(out) if out else None
        except Exception:
            cats = None
    if not cats:
        cats = FALLBACK_PLURALS.get(base, ["one", "other"])
    cats = [c for c in PLURAL_SUFFIXES if c in cats]
    _plural_cache[lang] = cats
    return cats


# =========================================================== message parsing
class ICUError(ValueError):
    pass


def parse_icu(msg):
    """Return (args:set, plurals:{arg: set(categories)}). Raises ICUError on bad syntax.
    Supports apostrophe escaping, simple args, plural/selectordinal/select (nested)."""
    args, plurals = set(), {}
    i, n = 0, len(msg)

    def parse_message(i, depth, in_plural):
        while i < n:
            c = msg[i]
            if c == "'":
                # '' -> literal quote; '{...}' quoted literal
                if i + 1 < n and msg[i + 1] == "'":
                    i += 2
                    continue
                if i + 1 < n and msg[i + 1] in "{}#|":
                    j = msg.find("'", i + 1)
                    i = n if j == -1 else j + 1
                    continue
                i += 1
                continue
            if c == "{":
                i = parse_argument(i + 1, depth)
                continue
            if c == "}":
                if depth == 0:
                    raise ICUError(f"unexpected '}}' at {i}")
                return i
            i += 1
        if depth:
            raise ICUError("unclosed '{'")
        return i

    def skip_ws(i):
        while i < n and msg[i].isspace():
            i += 1
        return i

    def parse_argument(i, depth):
        i = skip_ws(i)
        m = re.compile(r"[\w.\-]+").match(msg, i)
        if not m:
            raise ICUError(f"empty or invalid argument name at {i}")
        name = m.group(0)
        args.add(name)
        i = skip_ws(m.end())
        if i < n and msg[i] == "}":
            return i + 1
        if i >= n or msg[i] != ",":
            raise ICUError(f"expected ',' or '}}' after argument {name!r}")
        i = skip_ws(i + 1)
        m = re.compile(r"\w+").match(msg, i)
        if not m:
            raise ICUError(f"missing type for argument {name!r}")
        typ = m.group(0)
        i = skip_ws(m.end())
        if typ in ("plural", "select", "selectordinal"):
            if i >= n or msg[i] != ",":
                raise ICUError(f"expected ',' after {typ}")
            i = skip_ws(i + 1)
            cats = set()
            # optional offset:n
            mo = re.compile(r"offset:\s*\d+").match(msg, i)
            if mo:
                i = skip_ws(mo.end())
            while i < n and msg[i] != "}":
                ms = re.compile(r"=?[\w\-]+").match(msg, i)
                if not ms:
                    raise ICUError(f"bad selector in {typ} {name!r} at {i}")
                sel = ms.group(0)
                cats.add(sel)
                i = skip_ws(ms.end())
                if i >= n or msg[i] != "{":
                    raise ICUError(f"selector {sel!r} of {name!r} needs a {{message}}")
                i = parse_message(i + 1, depth + 1, typ != "select")
                if i >= n or msg[i] != "}":
                    raise ICUError(f"unclosed option {sel!r} in {name!r}")
                i = skip_ws(i + 1)
            if i >= n:
                raise ICUError(f"unclosed {typ} {name!r}")
            if "other" not in cats:
                raise ICUError(f"{typ} {name!r} has no 'other' option")
            if typ != "select":
                plurals[name] = plurals.get(name, set()) | cats
            return i + 1
        # simple formatted arg: {d, date, short} / {n, number, ::currency/EUR}
        depth2 = 0
        while i < n:
            if msg[i] == "{":
                depth2 += 1
            elif msg[i] == "}":
                if depth2 == 0:
                    return i + 1
                depth2 -= 1
            i += 1
        raise ICUError(f"unclosed argument {name!r}")

    parse_message(0, 0, False)
    return args, plurals


TOKEN_PATTERNS = [
    ("i18next", re.compile(r"\{\{\s*-?\s*([\w.\-]+)[^}]*\}\}")),
    ("nesting", re.compile(r"\$t\(([^)]+)\)")),
    ("printf", re.compile(r"%(?:\d+\$)?[-+ #0]*\d*(?:\.\d+)?[sdifuxXoeEgGcp@]|%\([\w.]+\)[sdifr]")),
    ("rails", re.compile(r"%\{[\w.]+\}")),
    ("tag", re.compile(r"</?[A-Za-z0-9][\w\-]*(?:\s[^<>]*)?/?>")),
]


def tokens(msg, syntax):
    """Multiset of placeholder tokens (normalised) for comparison."""
    found = Counter()
    if not isinstance(msg, str):
        return found
    for kind, rx in TOKEN_PATTERNS:
        if kind == "i18next" and syntax != "i18next":
            continue
        for m in rx.finditer(msg):
            t = m.group(0)
            if kind == "i18next":
                t = "{{" + m.group(1) + "}}"
            elif kind == "tag":
                t = re.sub(r"\s.*", "", t.rstrip("/>")).lower() + ">"
            found[t] += 1
    if syntax == "icu":
        try:
            args, _ = parse_icu(msg)
            for a in args:
                found["{" + a + "}"] += 1  # presence, not count: ICU may repeat per branch
        except ICUError:
            pass
    return found


COUNT_TOKENS = {"{{count}}", "%d", "%s", "%i", "%u", "%(count)d", "%(count)s", "%{count}", "{count}"}


def compare_message(key, base, target, syntax, lang, plural_form=None):
    """Return list of (severity, kind, detail).
    plural_form: CLDR category of an i18next/PO plural form; zero/one/two may omit the count
    (Arabic "رسالة واحدة" = "one message" without the number) — not an error."""
    out = []
    if not isinstance(base, str) or not isinstance(target, str):
        return out
    if syntax == "icu":
        try:
            _, bp = parse_icu(base)
        except ICUError:
            bp = {}
        try:
            _, tp = parse_icu(target)
        except ICUError as e:
            out.append(("error", "icu-syntax", str(e)))
            return out
        need = set(plural_categories(lang))
        for arg, cats in tp.items():
            covered = {c for c in cats if not c.startswith("=")}
            covered |= {{"=0": "zero", "=1": "one", "=2": "two"}.get(c, "") for c in cats}
            miss = [c for c in PLURAL_SUFFIXES if c in need and c not in covered]
            if miss:
                out.append(("warning", "plural", f"{{{arg}, plural}} missing {', '.join(miss)} for {lang}"))
        for arg in bp:
            if arg not in tp:
                out.append(("error", "plural", f"base pluralises {{{arg}}} but target does not"))
    bt, tt = tokens(base, syntax), tokens(target, syntax)
    if syntax == "icu":
        bt = Counter(set(bt)); tt = Counter(set(tt))
    if bt != tt:
        missing = list((bt - tt).elements())
        extra = list((tt - bt).elements())
        if plural_form in ("zero", "one", "two") and not extra and set(missing) <= COUNT_TOKENS:
            return out
        detail = []
        if missing:
            detail.append("missing " + " ".join(sorted(set(missing))))
        if extra:
            detail.append("unexpected " + " ".join(sorted(set(extra))))
        out.append(("error", "placeholders", "; ".join(detail)))
    return out


# =========================================================== file model
def flatten(obj, prefix=()):
    """Yield (path_tuple, value) for leaves; arrays of strings are kept as leaves."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from flatten(v, prefix + (str(k),))
    else:
        yield prefix, obj


def set_path(obj, path, value, order_ref=None):
    cur = obj
    for p in path[:-1]:
        if p not in cur or not isinstance(cur[p], dict):
            cur[p] = OrderedDict()
        cur = cur[p]
    cur[path[-1]] = value


def del_path(obj, path):
    cur = obj
    stack = []
    for p in path[:-1]:
        stack.append((cur, p))
        cur = cur.get(p, {})
    cur.pop(path[-1], None)
    # remove empty parents
    for parent, p in reversed(stack):
        if isinstance(parent.get(p), dict) and not parent[p]:
            parent.pop(p)


def reorder_like(target, base):
    """Return target ordered like base (extra keys kept at end)."""
    if not isinstance(target, dict) or not isinstance(base, dict):
        return target
    out = OrderedDict()
    for k in base:
        if k in target:
            out[k] = reorder_like(target[k], base[k])
    for k, v in target.items():
        if k not in out:
            out[k] = v
    return group_plurals(out)


def group_plurals(d):
    """Keep i18next plural siblings together, in CLDR order (zero, one, two, few, many, other)."""
    order, placed = [], set()
    keys = list(d)
    for k in keys:
        if k in placed:
            continue
        m = I18NEXT_PLURAL_RE.match(k)
        if m:
            sib = [s for s in keys if I18NEXT_PLURAL_RE.match(s) and I18NEXT_PLURAL_RE.match(s).group("stem") == m.group("stem")]
            sib.sort(key=lambda s: PLURAL_SUFFIXES.index(I18NEXT_PLURAL_RE.match(s).group("cat")))
            order += sib; placed |= set(sib)
        else:
            order.append(k); placed.add(k)
    return OrderedDict((k, d[k]) for k in order)


class LocaleFile:
    def __init__(self, path, lang, ns):
        self.path, self.lang, self.ns = Path(path), lang, ns
        self.ext = self.path.suffix.lower()
        self.kind = "po" if self.ext in (".po", ".pot") else "yaml" if self.ext in YAML_EXT else "json"
        self.indent = 2
        self.root_key = None
        self.data = self._load()

    # ----- load / save
    def _load(self):
        text = self.path.read_text(encoding="utf-8-sig")
        if self.kind == "json":
            m = re.search(r"\n([ \t]+)\S", text)
            self.indent = m.group(1) if m and m.group(1).startswith("\t") else (len(m.group(1)) if m else 2)
            return json.loads(text, object_pairs_hook=OrderedDict) if text.strip() else OrderedDict()
        if self.kind == "yaml":
            try:
                import yaml
            except ImportError:
                sys.exit("PyYAML required for YAML files: pip install pyyaml")
            data = yaml.safe_load(text) or {}
            if isinstance(data, dict) and len(data) == 1 and next(iter(data)).replace("_", "-").lower() == self.lang.replace("_", "-").lower():
                self.root_key = next(iter(data))
                data = data[self.root_key] or {}
            return data
        return parse_po(text)

    def save(self):
        if self.kind == "json":
            txt = json.dumps(self.data, ensure_ascii=False, indent=self.indent) + "\n"
            self.path.write_text(txt, encoding="utf-8")
        elif self.kind == "yaml":
            import yaml
            data = {self.root_key: to_plain(self.data)} if self.root_key else to_plain(self.data)
            self.path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
        else:
            self.path.write_text(render_po(self.data), encoding="utf-8")

    # ----- views
    def entries(self):
        """dict key_tuple -> value (strings only). ARB metadata (@...) excluded."""
        if self.kind == "po":
            return {e["key"]: e for e in self.data["entries"] if e["key"] != ("", None)}
        out = OrderedDict()
        for path, v in flatten(self.data):
            if self.ext == ".arb" and any(p.startswith("@") for p in path):
                continue
            out[path] = v
        return out

    @property
    def label(self):
        return str(self.path)

    @property
    def abspath(self):
        return str(self.path.resolve())


def to_plain(o):
    if isinstance(o, dict):
        return {k: to_plain(v) for k, v in o.items()}
    return o


# ----------------------------------------------------------- PO
def _po_unquote(s):
    s = s.strip()
    if s.startswith('"') and s.endswith('"'):
        s = s[1:-1]
    return (s.replace(r"\\", "\x00").replace(r"\n", "\n").replace(r"\t", "\t")
             .replace(r"\"", '"').replace("\x00", "\\"))


def _po_quote(s):
    s = s.replace("\\", r"\\").replace('"', r"\"").replace("\t", r"\t")
    if "\n" in s.rstrip("\n") or len(s) > 76:
        parts = re.split(r"(?<=\n)", s.replace("\n", "\\n\n"))
        parts = [p.replace("\\n\n", "\\n") for p in parts if p]
        return '""\n' + "\n".join(f'"{p}"' for p in parts)
    return f'"{s.replace(chr(10), chr(92) + "n")}"'


def parse_po(text):
    entries, header = [], {}
    block = []
    for line in text.splitlines() + [""]:
        if line.strip() == "":
            if block:
                entries.append(_parse_po_block(block))
                block = []
        else:
            block.append(line)
    for e in entries:
        if e["msgid"] == "" and e.get("msgctxt") is None:
            for hl in e["msgstr"].get(0, "").split("\n"):
                if ":" in hl:
                    k, v = hl.split(":", 1)
                    header[k.strip()] = v.strip()
    npl = re.search(r"nplurals\s*=\s*(\d+)", header.get("Plural-Forms", ""))
    return {"entries": entries, "header": header, "nplurals": int(npl.group(1)) if npl else None}


def _parse_po_block(lines):
    e = {"comments": [], "msgctxt": None, "msgid": "", "msgid_plural": None, "msgstr": {}, "flags": set(), "obsolete": False}
    field, idx = None, None
    for raw in lines:
        line = raw
        if line.startswith("#~"):
            e["obsolete"] = True
            line = line[2:].lstrip()
        if line.startswith("#"):
            e["comments"].append(raw)
            if line.startswith("#,"):
                e["flags"] |= {f.strip() for f in line[2:].split(",")}
            continue
        m = re.match(r"(msgctxt|msgid_plural|msgid|msgstr)(?:\[(\d+)\])?\s+(.*)", line)
        if m:
            field, idx = m.group(1), int(m.group(2)) if m.group(2) else 0
            val = _po_unquote(m.group(3))
        elif line.startswith('"'):
            val = _po_unquote(line)
        else:
            continue
        if field == "msgstr":
            e["msgstr"][idx] = e["msgstr"].get(idx, "") + val
        elif field:
            e[field] = (e.get(field) or "") + val
    e["key"] = (e["msgid"], e["msgctxt"])
    return e


def render_po(data):
    out = []
    for e in data["entries"]:
        lines = [c for c in e["comments"] if not c.startswith("#,")]
        if e["flags"]:
            lines.insert(len([c for c in lines if c.startswith(("# ", "#.", "#:"))]), "#, " + ", ".join(sorted(e["flags"])))
        pre = "#~ " if e["obsolete"] else ""
        if e["msgctxt"] is not None:
            lines.append(f"{pre}msgctxt {_po_quote(e['msgctxt'])}")
        lines.append(f"{pre}msgid {_po_quote(e['msgid'])}")
        if e["msgid_plural"] is not None:
            lines.append(f"{pre}msgid_plural {_po_quote(e['msgid_plural'])}")
            for i in sorted(e["msgstr"]) or [0]:
                lines.append(f"{pre}msgstr[{i}] {_po_quote(e['msgstr'].get(i, ''))}")
        else:
            lines.append(f"{pre}msgstr {_po_quote(e['msgstr'].get(0, ''))}")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


# =========================================================== discovery
def lang_of(name):
    stem = re.sub(r"\.(json|arb|ya?ml|po|pot)$", "", name, flags=re.I)
    if LOCALE_RE.match(stem):
        return stem
    m = re.search(r"(?:^|[_.\-])([a-z]{2,3}(?:[_-][A-Z]{2})?)$", stem)  # app_en, messages.ar
    return m.group(1) if m else None


def discover(root):
    """Return {lang: [LocaleFile]} and a namespace key for matching."""
    root = Path(root)
    found = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in JSON_EXT | YAML_EXT | {".po"}:
            continue
        if any(part in ("node_modules", ".git", "dist", "build") for part in p.parts):
            continue
        rel = p.relative_to(root)
        parts = rel.parts
        lang = ns = None
        # <lang>/LC_MESSAGES/<domain>.po
        if len(parts) >= 3 and parts[-2] == "LC_MESSAGES" and LOCALE_RE.match(parts[-3]):
            lang, ns = parts[-3], "/".join(parts[:-3] + (p.stem,))
        # <lang>/<ns>.json  (lang dir anywhere in path)
        elif len(parts) >= 2 and LOCALE_RE.match(parts[-2]):
            lang, ns = parts[-2], "/".join(parts[:-2] + (p.name,))
        else:
            lang = lang_of(p.name)
            if lang:
                stem, ext = p.name[: -len(p.suffix)], p.suffix
                ns = "/".join(parts[:-1] + (stem[: len(stem) - len(lang)] + "{lang}" + ext,))
        if not lang:
            continue
        try:
            lf = LocaleFile(p, lang, ns)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            print(f"skip {p}: {e}", file=sys.stderr)
            continue
        found.setdefault(lang, []).append(lf)
    return found


def syntax_of(files):
    for f in files:
        if f.kind == "po":
            return "printf"
        for _, v in f.entries().items():
            if isinstance(v, str) and "{{" in v:
                return "i18next"
    return "icu"


def pair_files(found, base, target):
    bmap = {f.ns: f for f in found.get(base, [])}
    tmap = {f.ns: f for f in found.get(target, [])}
    return [(bmap[ns], tmap.get(ns), ns) for ns in bmap]


def keystr(k):
    return ".".join(k)


# =========================================================== analysis
def analyse_pair(bf, tf, target, syntax, allow):
    """Return list of finding dicts."""
    F = []
    if tf is None:
        F.append({"severity": "error", "kind": "missing-file", "file": bf.label.replace(bf.lang, target), "key": "",
                  "detail": f"no {target} file for namespace {bf.ns}"})
        return F
    if bf.kind == "po" or tf.kind == "po":
        return analyse_po(tf, target)
    be, te = bf.entries(), tf.entries()
    need = set(plural_categories(target))
    base_groups = {}
    if syntax == "i18next":
        for k in be:
            m = I18NEXT_PLURAL_RE.match(k[-1])
            if m:
                base_groups.setdefault(k[:-1] + (m.group("stem"),), {})[m.group("cat")] = k
    def plural_info(k):
        m = I18NEXT_PLURAL_RE.match(k[-1])
        if m and (k[:-1] + (m.group("stem"),)) in base_groups:
            return k[:-1] + (m.group("stem"),), m.group("cat")
        return None, None

    for k, bv in be.items():
        stem, cat = plural_info(k)
        if stem is not None and cat not in need:
            continue  # e.g. en _one not required in ja
        ks = keystr(k)
        if k not in te:
            F.append({"severity": "error", "kind": "missing", "file": tf.label, "key": ks, "detail": "", "base": bv})
            continue
        tv = te[k]
        if isinstance(bv, str) and (tv is None or (isinstance(tv, str) and not tv.strip())):
            F.append({"severity": "error", "kind": "empty", "file": tf.label, "key": ks, "detail": "", "base": bv})
            continue
        if (isinstance(bv, str) and tv == bv and len(re.findall(r"[^\W\d_]", bv)) > 3
                and ks not in allow and bv not in allow):
            F.append({"severity": "warning", "kind": "identical", "file": tf.label, "key": ks,
                      "detail": "same as base — untranslated?", "base": bv})
        for sev, kind, det in compare_message(ks, bv, tv, syntax, target, plural_form=cat):
            F.append({"severity": sev, "kind": kind, "file": tf.label, "key": ks, "detail": det, "base": bv, "target": tv})
    # i18next plural categories needed by target but absent in base
    for stem, cats in base_groups.items():
        src = cats.get("other") or next(iter(cats.values()))
        for c in need:
            k = stem[:-1] + (f"{stem[-1]}_{c}",)
            if k not in te:
                F.append({"severity": "error", "kind": "plural", "file": tf.label, "key": keystr(k),
                          "detail": f"{target} needs plural form '{c}'", "base": be[src], "plural_of": keystr(src)})
    for k in te:
        if k in be:
            continue
        stem, cat = plural_info(k)
        if stem is not None:
            continue
        F.append({"severity": "warning", "kind": "obsolete", "file": tf.label, "key": keystr(k), "detail": "not in base"})
    # dedupe (plural missing may duplicate 'missing')
    seen, out = set(), []
    for f in F:
        sig = (f["file"], f["key"], f["kind"] if f["kind"] != "plural" else "missing")
        if f["kind"] in ("missing", "plural") and (f["file"], f["key"], "missing") in seen:
            continue
        seen.add(sig if f["kind"] not in ("missing", "plural") else (f["file"], f["key"], "missing"))
        out.append(f)
    return out


def analyse_po(tf, target):
    F = []
    need = len(plural_categories(target))
    npl = tf.data.get("nplurals")
    if npl is not None and npl != need:
        F.append({"severity": "warning", "kind": "plural", "file": tf.label, "key": "Plural-Forms",
                  "detail": f"header nplurals={npl}, CLDR expects {need} for {target}"})
    for e in tf.data["entries"]:
        if e["msgid"] == "" or e["obsolete"]:
            continue
        key = e["msgid"] if e["msgctxt"] is None else f"{e['msgctxt']}\x04{e['msgid']}"
        if "fuzzy" in e["flags"]:
            F.append({"severity": "warning", "kind": "fuzzy", "file": tf.label, "key": key, "detail": "marked fuzzy", "base": e["msgid"]})
        strs = e["msgstr"]
        if e["msgid_plural"] is not None:
            want = npl or need
            have = [i for i in range(want) if strs.get(i, "").strip()]
            if len(have) < want:
                F.append({"severity": "error", "kind": "empty" if not have else "plural", "file": tf.label, "key": key,
                          "detail": f"{len(have)}/{want} plural forms translated", "base": e["msgid"]})
            cats = plural_categories(target) if len(plural_categories(target)) == want else []
            for i, s in strs.items():
                if s.strip():
                    form = cats[i] if i < len(cats) else None
                    src = e["msgid_plural"]
                    for sev, kind, det in compare_message(key, e["msgid_plural"], s, "printf", target, plural_form=form):
                        F.append({"severity": sev, "kind": kind, "file": tf.label, "key": key, "detail": f"msgstr[{i}]: {det}", "base": src})
        else:
            s = strs.get(0, "")
            if not s.strip():
                F.append({"severity": "error", "kind": "empty", "file": tf.label, "key": key, "detail": "", "base": e["msgid"]})
                continue
            for sev, kind, det in compare_message(key, e["msgid"], s, "printf", target):
                F.append({"severity": sev, "kind": kind, "file": tf.label, "key": key, "detail": det, "base": e["msgid"], "target": s})
    return F


def load_allow(path):
    if not path:
        return set()
    return {l.strip() for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}


def resolve_targets(found, base, targets):
    if base not in found:
        sys.exit(f"base locale {base!r} not found; detected: {', '.join(sorted(found)) or 'none'}")
    return targets.split(",") if targets else sorted(l for l in found if l != base)


# =========================================================== commands
def cmd_check(a):
    found = discover(a.dir)
    targets = resolve_targets(found, a.base, a.targets)
    syntax = a.syntax if a.syntax != "auto" else syntax_of(found[a.base])
    allow = load_allow(a.allow_identical)
    report = {"base": a.base, "syntax": syntax, "locales": {}}
    for t in targets:
        F = []
        for bf, tf, ns in pair_files(found, a.base, t):
            F += analyse_pair(bf, tf, t, syntax, allow)
        total = sum(len(bf.entries()) for bf in found[a.base])
        report["locales"][t] = {"base_keys": total, "plural_categories": plural_categories(t),
                                "counts": dict(Counter(f["kind"] for f in F)), "findings": F}
    errors = sum(1 for l in report["locales"].values() for f in l["findings"] if f["severity"] == "error")
    anyf = sum(len(l["findings"]) for l in report["locales"].values())
    if a.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"# i18n sync report\n\nBase: `{a.base}` · message syntax: {syntax}\n")
        print("| Locale | Keys | Missing | Empty | Placeholders | Plural | ICU | Identical | Obsolete |")
        print("|---|---|---|---|---|---|---|---|---|")
        for t, l in report["locales"].items():
            c = l["counts"]
            print(f"| {t} | {l['base_keys']} | {c.get('missing', 0) + c.get('missing-file', 0)} | {c.get('empty', 0)} | "
                  f"{c.get('placeholders', 0)} | {c.get('plural', 0)} | {c.get('icu-syntax', 0)} | {c.get('identical', 0)} | {c.get('obsolete', 0)} |")
        for t, l in report["locales"].items():
            if not l["findings"]:
                continue
            print(f"\n## {t}  (plural categories: {', '.join(l['plural_categories'])})\n")
            for f in l["findings"][: a.limit]:
                print(f"- **{f['kind']}** `{f['key']}` {f['detail']}  \n  _{f['file']}_")
            if len(l["findings"]) > a.limit:
                print(f"- … {len(l['findings']) - a.limit} more (use --format json)")
    return 1 if errors or (a.strict and anyf) else 0


def cmd_export(a):
    found = discover(a.dir)
    resolve_targets(found, a.base, a.target)
    syntax = syntax_of(found[a.base])
    include = set(a.include.split(",")) if a.include else set()
    kinds = {"missing", "missing-file", "plural", "empty"} | include
    items = []
    for bf, tf, ns in pair_files(found, a.base, a.target):
        F = analyse_pair(bf, tf, a.target, syntax, set())
        for f in F:
            if f["kind"] not in kinds:
                continue
            if f["kind"] == "missing-file":
                if bf.kind == "po":
                    continue  # create PO catalogs with msginit / your extraction tool
                for k, v in bf.entries().items():
                    if isinstance(v, str):
                        items.append(_item(bf, None, ns, k, v, "missing", a))
                continue
            items.append({
                "file": str(Path(f["file"]).resolve()), "namespace": ns, "key": f["key"], "kind": f["kind"],
                "source": f.get("base"), "current": f.get("target"),
                "placeholders": sorted(tokens(f.get("base") or "", syntax)),
                "plural_categories": plural_categories(a.target) if f["kind"] == "plural" or (isinstance(f.get("base"), str) and "plural," in f.get("base", "")) else None,
                "translation": None,
            })
    todo = {"base": a.base, "target": a.target, "syntax": syntax, "dir": str(Path(a.dir).resolve()),
            "instructions": "Fill 'translation' for each item (string; for PO plurals a list with one string per plural form). "
                            "Keep every placeholder exactly. Then run: i18n_sync.py merge <this file>",
            "items": items}
    Path(a.output).write_text(json.dumps(todo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(items)} items -> {a.output}")
    return 0


def _item(bf, tf, ns, k, v, kind, a):
    target_path = str(bf.path).replace(f"/{bf.lang}/", f"/{a.target}/").replace(f"{bf.lang}.", f"{a.target}.").replace(f"_{bf.lang}.", f"_{a.target}.")
    return {"file": str(Path(target_path).resolve()), "namespace": ns, "key": keystr(k), "kind": kind,
            "source": v, "current": None, "placeholders": [], "plural_categories": None, "translation": None}


def split_key(ks):
    return tuple(ks.split("."))


def cmd_merge(a):
    todo = json.loads(Path(a.todo).read_text(encoding="utf-8"))
    syntax, target, base = todo["syntax"], todo["target"], todo["base"]
    found = discover(todo["dir"])
    by_path = {f.abspath: f for f in found.get(target, [])}
    base_by_ns = {f.ns: f for f in found.get(base, [])}
    written, rejected, skipped = Counter(), [], 0
    for it in todo["items"]:
        tr = it.get("translation")
        if tr in (None, "", []):
            skipped += 1
            continue
        fpath = str(Path(it["file"]).resolve())
        lf = by_path.get(fpath)
        if lf is None and Path(fpath).exists():
            rejected.append((it["key"], f"{fpath} exists but was not detected as a {target} file"))
            continue
        if lf is None:
            bf = base_by_ns.get(it["namespace"])
            p = Path(fpath)
            p.parent.mkdir(parents=True, exist_ok=True)
            if bf is not None and bf.kind == "json":
                p.write_text("{}\n" if bf.ext == ".json" else json.dumps({"@@locale": target}) + "\n", encoding="utf-8")
            elif bf is not None and bf.kind == "yaml":
                p.write_text(f"{target}: {{}}\n", encoding="utf-8")
            else:
                rejected.append((it["key"], "target file missing and cannot be created for this format"))
                continue
            lf = by_path[fpath] = LocaleFile(p, target, it["namespace"])
            if lf.kind == "yaml" and lf.root_key is None:
                lf.root_key = target
        # validate
        problems = []
        srcs = tr if isinstance(tr, list) else [tr]
        pm = I18NEXT_PLURAL_RE.match(it["key"].split(".")[-1]) if syntax == "i18next" else None
        cats = plural_categories(target)
        for idx, s in enumerate(srcs):
            form = pm.group("cat") if pm else (cats[idx] if isinstance(tr, list) and idx < len(cats) else None)
            for sev, kind, det in compare_message(it["key"], it["source"] or "", s, syntax, target, plural_form=form):
                if sev == "error" and not (kind == "plural" and "base pluralises" in det and lf.kind == "po"):
                    problems.append(f"{kind}: {det}")
        if problems:
            rejected.append((it["key"], "; ".join(problems)))
            continue
        if lf.kind == "po":
            ok = _merge_po(lf, it, tr)
            if not ok:
                rejected.append((it["key"], "msgid not found in PO file"))
                continue
        else:
            set_path(lf.data, split_key(it["key"]), tr)
        written[lf.abspath] += 1
    for path in written:
        lf = by_path[path]
        if lf.kind != "po":
            bf = base_by_ns.get(lf.ns)
            if bf is not None:
                lf.data = reorder_like(lf.data, bf.data)
        if not a.dry_run:
            lf.save()
    print(f"merged {sum(written.values())} translations into {len(written)} files"
          + (" (dry run)" if a.dry_run else "") + f"; skipped {skipped} empty; rejected {len(rejected)}")
    for k, why in rejected:
        print(f"  REJECTED {k}: {why}")
    return 1 if rejected else 0


def _merge_po(lf, it, tr):
    ctx, msgid = it["key"].split("\x04", 1) if "\x04" in it["key"] else (None, it["key"])
    for e in lf.data["entries"]:
        if e["msgid"] == msgid and e["msgctxt"] == ctx:
            if isinstance(tr, list):
                e["msgstr"] = {i: s for i, s in enumerate(tr)}
            else:
                e["msgstr"] = {0: tr}
            e["flags"].discard("fuzzy")
            return True
    return False


def cmd_prune(a):
    found = discover(a.dir)
    resolve_targets(found, a.base, a.target)
    syntax = syntax_of(found[a.base])
    n = 0
    for bf, tf, ns in pair_files(found, a.base, a.target):
        if tf is None or tf.kind == "po":
            continue
        obs = [f for f in analyse_pair(bf, tf, a.target, syntax, set()) if f["kind"] == "obsolete"]
        for f in obs:
            print(f"{'would remove' if a.dry_run else 'removed'} {tf.label}: {f['key']}")
            if not a.dry_run:
                del_path(tf.data, split_key(f["key"]))
        if obs and not a.dry_run:
            tf.save()
        n += len(obs)
    print(f"{n} obsolete keys")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("dir"); c.add_argument("--base", required=True)
    c.add_argument("--targets"); c.add_argument("--format", choices=["md", "json"], default="md")
    c.add_argument("--strict", action="store_true"); c.add_argument("--allow-identical")
    c.add_argument("--syntax", choices=["auto", "icu", "i18next", "printf"], default="auto")
    c.add_argument("--limit", type=int, default=200); c.set_defaults(f=cmd_check)
    e = sub.add_parser("export-missing"); e.add_argument("dir"); e.add_argument("--base", required=True)
    e.add_argument("--target", required=True); e.add_argument("-o", "--output", required=True)
    e.add_argument("--include", help="also export: identical,placeholders,icu-syntax,fuzzy"); e.set_defaults(f=cmd_export)
    m = sub.add_parser("merge"); m.add_argument("todo"); m.add_argument("--dry-run", action="store_true"); m.set_defaults(f=cmd_merge)
    p = sub.add_parser("prune"); p.add_argument("dir"); p.add_argument("--base", required=True)
    p.add_argument("--target", required=True); p.add_argument("--dry-run", action="store_true"); p.set_defaults(f=cmd_prune)
    a = ap.parse_args()
    sys.exit(a.f(a))


if __name__ == "__main__":
    main()
