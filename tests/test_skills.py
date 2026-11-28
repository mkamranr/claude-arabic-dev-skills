"""Smoke + regression tests for every skill script.  Run:  python -m unittest discover -s tests -v"""
import datetime as dt
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"


def load(rel):
    path = SKILLS / rel
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(mod)
    return mod


def run(*args):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)


class TestFrontmatter(unittest.TestCase):
    def test_every_skill_has_valid_frontmatter(self):
        import yaml
        allowed = {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}
        for d in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
            with self.subTest(skill=d.name):
                text = (d / "SKILL.md").read_text()
                m = re.match(r"^---\n(.*?)\n---", text, re.S)
                self.assertTrue(m, "missing frontmatter")
                fm = yaml.safe_load(m.group(1))
                self.assertEqual(fm["name"], d.name)
                self.assertTrue(set(fm) <= allowed, set(fm) - allowed)
                self.assertRegex(fm["name"], r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertLessEqual(len(fm["description"]), 1024)
                self.assertNotRegex(fm["description"], r"[<>]")
                self.assertLess(len(text.splitlines()), 500, "keep SKILL.md under 500 lines")


class TestHijri(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = load("hijri-dates/scripts/hijri.py")

    def test_known_date(self):
        y, m, d, eng = self.h.to_hijri(dt.date(2026, 11, 27))
        if eng == "umm-al-qura":
            self.assertEqual((y, m, d), (1448, 6, 17))
        else:
            self.assertEqual((y, m), (1448, 6))

    def test_roundtrip(self):
        g = dt.date(2025, 1, 1)
        while g < dt.date(2027, 1, 1):
            y, m, d, _ = self.h.to_hijri(g)
            self.assertEqual(self.h.to_gregorian(y, m, d)[0], g)
            g += dt.timedelta(days=13)

    def test_tabular_fallback_close(self):
        greg = self.h._greg_to_jd(2026, 11, 27)
        y, m, d = self.h._jd_to_islamic(greg)
        self.assertEqual((y, m), (1448, 6))
        self.assertLessEqual(abs(d - 17), 2)

    def test_format(self):
        self.assertEqual(self.h.fmt_hijri(1448, 6, 17, "ar", "arabic"), "١٧ جمادى الآخرة ١٤٤٨هـ")
        line, _ = self.h.dual_line(dt.date(2026, 11, 27))
        self.assertTrue(line.startswith("الجمعة 27 نوفمبر 2026م الموافق"))

    def test_cli_json(self):
        r = run(SKILLS / "hijri-dates/scripts/hijri.py", "occasions", "1448", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.loads(r.stdout)["occasions"]), 9)


class TestNormalize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.n = load("arabic-text-normalize/scripts/ar_normalize.py")

    def test_levels(self):
        N = self.n.normalize
        self.assertEqual(N("إِسْلامٌ", "search"), "اسلام")
        self.assertEqual(N("مـــرحبا", "display"), "مرحبا")
        self.assertEqual(N("ﻣﺮﺣﺒﺎ", "display"), "مرحبا")
        self.assertEqual(N("‏نص‎", "display"), "نص")
        self.assertEqual(N("٢٠٢٦", "search"), "2026")
        self.assertEqual(N("محمد عبد الله", "match"), N("مُحمّد عبدالله", "match"))
        self.assertEqual(N("أميرة الشحي", "match"), N("اميره الشحى", "match"))
        self.assertNotEqual(N("أميرة", "search"), N("اميره", "search"))  # ة kept at search level

    def test_dupes_cli(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "n.csv"
            p.write_text("id,name\n1,أميرة الشحي\n2,اميره الشحى\n3,خالد\n", encoding="utf-8")
            r = run(SKILLS / "arabic-text-normalize/scripts/ar_normalize.py", "dupes", p, "--column", "name")
            self.assertEqual(json.loads(r.stdout)["exact_normalized_groups"][0]["row_numbers"], [2, 3])


class TestRtlDocx(unittest.TestCase):
    def test_fix_then_audit_clean(self):
        try:
            import docx  # noqa
            from docx.shared import Pt
        except ImportError:
            self.skipTest("python-docx not installed")
        script = SKILLS / "arabic-rtl-documents/scripts/rtl_docx.py"
        with tempfile.TemporaryDirectory() as t:
            src, out = Path(t) / "in.docx", Path(t) / "out.docx"
            d = docx.Document()
            r = d.add_paragraph().add_run("نص عريض مع كلمة English هنا")
            r.bold = True
            r.font.size = Pt(14)
            tb = d.add_table(rows=1, cols=2)
            tb.cell(0, 0).text = "الاسم"
            tb.cell(0, 1).text = "القيمة"
            d.save(src)
            self.assertEqual(run(script, "audit", src).returncode, 1)
            self.assertEqual(run(script, "fix", src, out, "--lang", "ar-AE").returncode, 0)
            r = run(script, "audit", out)
            self.assertEqual(r.returncode, 0, r.stdout)
            xml = zipfile.ZipFile(out).read("word/document.xml").decode()
            for tag in ("<w:bidi/>", "<w:rtl/>", "<w:bCs/>", 'w:bidi="ar-AE"', "<w:bidiVisual/>"):
                self.assertIn(tag, xml)
            docx.Document(out)  # still opens


class TestRtlAudit(unittest.TestCase):
    def test_fixture(self):
        script = SKILLS / "rtl-i18n-audit/scripts/rtl_audit.py"
        with tempfile.TemporaryDirectory() as t:
            app = Path(t) / "app"
            shutil.copytree(ROOT / "tests/fixtures/rtl-app", app)
            r = run(script, app, "--format", "json")
            data = json.loads(r.stdout)
            self.assertGreaterEqual(sum(f["fixable"] for f in data["findings"]), 20)
            run(script, app, "--fix", "--no-backup")
            html = (app / "index.html").read_text()
            self.assertIn("margin-inline-start: 8px", html)
            self.assertIn("transition: margin-inline-start", html)
            self.assertIn('class="ms-4 md:pe-2 text-start', html)
            tsx = (app / "src/Button.tsx").read_text()
            self.assertIn('cn("ps-3 pe-2 rounded-e"', tsx)
            self.assertIn("marginInlineStart: 8", tsx)
            data = json.loads(run(script, app, "--format", "json").stdout)
            self.assertEqual(sum(f["fixable"] for f in data["findings"]), 0)


class TestUpgradePlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.u = load("dependency-upgrade-planner/scripts/upgrade_plan.py")

    def test_bump_kind(self):
        k = self.u.bump_kind
        self.assertEqual(k("1.2.3", "1.2.4"), "patch")
        self.assertEqual(k("1.2.3", "1.3.0"), "minor")
        self.assertEqual(k("1.2.3", "2.0.0"), "major")
        self.assertEqual(k("0.21.1", "0.30.0"), "major")
        self.assertEqual(k("1.0.0", "2.0.0-rc.1"), "prerelease")

    def test_plan_groups(self):
        outdated = {
            "react": {"current": "17.0.2", "latest": "19.0.0", "type": "dependencies"},
            "react-dom": {"current": "17.0.2", "latest": "19.0.0", "type": "dependencies"},
            "@types/react": {"current": "17.0.2", "latest": "19.0.0", "type": "devDependencies"},
            "dayjs": {"current": "1.11.0", "latest": "1.11.9", "type": "dependencies"},
            "eslint": {"current": "8.0.0", "latest": "9.0.0", "type": "devDependencies"},
        }
        pkgs = self.u.enrich(self.u.parse_npm_outdated(outdated), "npm", {})
        waves = self.u.plan(pkgs)
        titles = [w["title"] for w in waves]
        self.assertTrue(titles[0].startswith("Wave 1"))
        self.assertIn("eslint", titles[1])          # tooling before runtime
        react = [w for w in waves if "react" in w["title"]][0]
        self.assertEqual({p["name"] for p in react["packages"]}, {"react", "react-dom", "@types/react"})


class TestI18nSync(unittest.TestCase):
    S = SKILLS / "i18n-sync/scripts/i18n_sync.py"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dir = Path(self.tmp) / "i18n"
        shutil.copytree(ROOT / "tests/fixtures/i18n", self.dir)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def check(self, sub):
        r = run(self.S, "check", self.dir / sub, "--base", "en", "--format", "json")
        return r.returncode, json.loads(r.stdout)["locales"]["ar"]["counts"]

    def test_icu_parser(self):
        m = load("i18n-sync/scripts/i18n_sync.py")
        args, pl = m.parse_icu("{n, plural, =0 {none} one {# item} other {# items for {who}}}")
        self.assertEqual(args, {"n", "who"})
        self.assertEqual(pl["n"], {"=0", "one", "other"})
        with self.assertRaises(m.ICUError):
            m.parse_icu("Hello {name")
        self.assertEqual(m.plural_categories("ar"), ["zero", "one", "two", "few", "many", "other"])

    def test_detects_problems_in_every_format(self):
        rc, c = self.check("i18next")
        self.assertEqual(rc, 1)
        self.assertEqual((c["missing"], c["empty"], c["placeholders"], c["plural"], c["obsolete"]), (1, 1, 1, 4, 1))
        _, c = self.check("icu")
        self.assertEqual((c["plural"], c["icu-syntax"]), (1, 1))
        _, c = self.check("arb")
        self.assertEqual(c["missing"], 1)
        _, c = self.check("po")
        self.assertEqual((c["placeholders"], c["plural"], c["fuzzy"], c["empty"]), (1, 1, 1, 1))

    def test_export_merge_roundtrip(self):
        todo = Path(self.tmp) / "todo.json"
        run(self.S, "export-missing", self.dir / "i18next", "--base", "en", "--target", "ar", "-o", todo,
            "--include", "placeholders")
        d = json.loads(todo.read_text(encoding="utf-8"))
        tr = {"nav.settings": "الإعدادات", "nav.logout": "تسجيل الخروج", "greeting": "مرحباً {{name}}، أهلاً بعودتك!",
              "cart.items_zero": "لا عناصر", "cart.items_two": "عنصران", "cart.items_few": "{{count}} عناصر",
              "cart.items_many": "{{cnt}} عنصراً"}  # last one is deliberately broken
        for it in d["items"]:
            it["translation"] = tr.get(it["key"])
        todo.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        r = run(self.S, "merge", todo)
        self.assertIn("rejected 1", r.stdout)
        ar = json.loads((self.dir / "i18next/ar/common.json").read_text(encoding="utf-8"))
        self.assertEqual(ar["nav"]["home"], "الرئيسية")             # existing keys preserved
        self.assertEqual(list(ar["cart"]), ["items_zero", "items_one", "items_two", "items_few", "items_other"])
        self.assertNotIn("items_many", ar["cart"])                   # invalid translation not written
        _, c = self.check("i18next")
        self.assertEqual((c.get("missing", 0), c.get("placeholders", 0), c.get("plural", 0)), (0, 0, 1))

    def test_po_merge(self):
        todo = Path(self.tmp) / "po.json"
        run(self.S, "export-missing", self.dir / "po", "--base", "en", "--target", "ar", "-o", todo, "--include", "placeholders")
        d = json.loads(todo.read_text(encoding="utf-8"))
        for it in d["items"]:
            if it["key"] == "%d file":
                it["translation"] = ["لا ملفات", "ملف واحد", "ملفان", "%d ملفات", "%d ملفاً", "%d ملف"]
            elif it["key"].startswith("Delete"):
                it["translation"] = "حذف %(name)s؟"
            elif it["key"] == "Untranslated":
                it["translation"] = "غير مترجم"
        todo.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(run(self.S, "merge", todo).returncode, 0)
        po = (self.dir / "po/ar/LC_MESSAGES/messages.po").read_text(encoding="utf-8")
        self.assertIn('msgstr[2] "ملفان"', po)
        self.assertIn('"Plural-Forms: nplurals=6;', po)
        _, c = self.check("po")
        self.assertEqual(c, {"fuzzy": 1})


class TestTranslationQA(unittest.TestCase):
    S = SKILLS / "translation-qa/scripts/translation_qa.py"

    @classmethod
    def setUpClass(cls):
        try:
            import docx  # noqa
        except ImportError:
            raise unittest.SkipTest("python-docx not installed")
        cls.tmp = tempfile.mkdtemp()
        sys.path.insert(0, str(ROOT / "tests"))
        import make_translation_fixtures
        make_translation_fixtures.build(cls.tmp)
        cls.d = Path(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def report(self, *args):
        out = self.d / "r.json"
        run(self.S, *args, "--format", "json", "-o", out)
        return json.loads(out.read_text(encoding="utf-8"))

    def test_contract_pair_catches_seeded_errors(self):
        r = self.report("pair", self.d / "contract_en.docx", self.d / "contract_ar.docx", "--glossary", self.d / "glossary.csv")
        self.assertEqual(r["alignment"], "clause-numbers")
        got = {(i["segment"], i["check"]) for i in r["issues"] if i["severity"] != "info"}
        expected = {("2", "numbers"), ("3", "currency"), ("4", "negation"), ("5", "dates"), ("6", "email"),
                    ("7", "percent"), ("8", "glossary"), ("9", "missing-segment")}
        self.assertTrue(expected <= got, expected - got)
        clean = {i["segment"] for i in r["issues"]} & {"1", "10"}
        self.assertFalse(clean, "false positives on correct clauses")

    def test_table_and_csv_modes(self):
        r = self.report("table", self.d / "bilingual_table.docx")
        self.assertEqual({i["check"] for i in r["issues"]}, {"numbers", "negation"})
        r = self.report("csv", self.d / "strings.csv", "--source-col", "en", "--target-col", "ar")
        self.assertEqual({(i["segment"], i["check"]) for i in r["issues"]},
                         {("3", "numbers"), ("4", "email"), ("5", "negation")})

    def test_number_normalisation(self):
        m = load("translation-qa/scripts/translation_qa.py")
        self.assertEqual(m.numbers("AED 1,250,000.50"), m.numbers("١٬٢٥٠٬٠٠٠٫٥٠ درهم"))
        self.assertEqual(m.clause_key("المادة الثانية: التسليم"), "2")
        self.assertEqual(m.clause_key("Article 2 Delivery"), "2")
        self.assertEqual(m.clause_key("(ب) البند الفرعي"), "(2)")


if __name__ == "__main__":
    unittest.main()
