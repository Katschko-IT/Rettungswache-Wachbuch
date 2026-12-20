"""R-012: Statische Prüfungen in CI und pre-commit.

Ruff mit Sicherheits- und Django-Regeln, mypy mit schrumpfendem Altbestand,
Mindestwert der Testabdeckung und CodeQL. Die Workflows laufen nur auf GitHub;
geprüft werden hier die Verträge in den Dateien (als Text, ohne YAML-Bibliothek).
"""

import configparser
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"

# Stand 0.29. Beide Werte dürfen nur in eine Richtung wandern:
# weniger Altbestand in mypy.ini, höherer Mindestwert in .coveragerc.
MYPY_LEGACY_MODULES_MAX = 0
COVERAGE_FLOOR_MIN = 88.0


def ini(path: Path) -> configparser.ConfigParser:
    parser = configparser.ConfigParser()
    parser.read_string(path.read_text(encoding="utf-8"))
    return parser


class RuffGateTests(unittest.TestCase):
    def setUp(self):
        self.config = tomllib.loads((ROOT / "ruff.toml").read_text(encoding="utf-8"))

    def test_rules_cover_bugs_security_and_django(self):
        select = set(self.config["lint"]["select"])
        for group in ("E4", "E7", "E9", "F", "B", "S", "DJ", "UP", "DTZ", "SIM"):
            self.assertIn(group, select)
        ignored = set(self.config["lint"].get("ignore", []))
        self.assertFalse({"S", "B", "F", "DJ007"} & ignored)

    def test_security_rules_apply_to_server_code(self):
        for pattern, rules in self.config["lint"]["per-file-ignores"].items():
            if "test" in pattern or "migrations" in pattern:
                continue
            with self.subTest(pattern=pattern):
                self.assertNotIn("S", rules)
                self.assertNotIn("B", rules)

    def test_ci_takes_rules_only_from_ruff_toml(self):
        lines = [line for line in CI.read_text(encoding="utf-8").splitlines() if "ruff check" in line]
        self.assertEqual(
            lines,
            [
                "        run: ruff check config core wiki safety coffee scripts .github/scripts manage.py --output-format=concise"
            ],
        )

    def test_format_and_import_sorting_are_enforced(self):
        select = set(self.config["lint"]["select"])
        self.assertIn("I", select)
        self.assertIn(
            "        run: ruff format --check config core wiki safety coffee scripts .github/scripts manage.py",
            CI.read_text(encoding="utf-8").splitlines(),
        )
        self.assertIn("id: ruff-format", (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))

    def test_pre_commit_uses_the_ci_version_without_legacy_linters(self):
        pinned = re.search(r"^ruff==(\S+)$", (ROOT / "requirements-ci.in").read_text(encoding="utf-8"), re.M)
        precommit = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        self.assertIn("astral-sh/ruff-pre-commit", precommit)
        self.assertIn(f"rev: v{pinned.group(1)}", precommit)
        for legacy in ("psf/black", "pycqa/isort", "pycqa/flake8"):
            self.assertNotIn(legacy, precommit)


class MypyGateTests(unittest.TestCase):
    def setUp(self):
        self.config = ini(ROOT / "mypy.ini")

    def legacy(self):
        return [
            name[len("mypy-") :]
            for name in self.config.sections()
            if name.startswith("mypy-") and self.config[name].getboolean("ignore_errors", fallback=False)
        ]

    def test_ci_runs_mypy_with_django_stubs(self):
        self.assertIn("run: mypy config core wiki safety coffee", CI.read_text(encoding="utf-8"))
        self.assertEqual(self.config["mypy"]["plugins"], "mypy_django_plugin.main")
        self.assertEqual(self.config["mypy.plugins.django-stubs"]["django_settings_module"], "config.test_settings")
        self.assertFalse(self.config["mypy"].getboolean("ignore_errors", fallback=False))
        self.assertFalse(self.config["mypy"].getboolean("ignore_missing_imports", fallback=False))

    def test_legacy_list_only_shrinks_and_names_real_modules(self):
        modules = self.legacy()
        self.assertLessEqual(len(modules), MYPY_LEGACY_MODULES_MAX)
        for module in modules:
            with self.subTest(module=module):
                self.assertNotIn("*", module)
                self.assertTrue((ROOT / (module.replace(".", "/") + ".py")).is_file())

    def test_requirements_pin_mypy_and_stubs(self):
        pins = (ROOT / "requirements-ci.in").read_text(encoding="utf-8")
        for package in ("mypy==", "django-stubs==", "coverage=="):
            self.assertIn(package, pins)


class CoverageGateTests(unittest.TestCase):
    def test_suite_runs_under_coverage_with_a_floor(self):
        config = ini(ROOT / ".coveragerc")
        self.assertGreaterEqual(config.getfloat("report", "fail_under"), COVERAGE_FLOOR_MIN)
        self.assertTrue(config.getboolean("run", "branch"))
        self.assertIn("core/migrations/*", config.get("run", "omit"))
        workflow = CI.read_text(encoding="utf-8")
        self.assertIn("run: coverage run manage.py test --settings=config.test_settings", workflow)
        # Der letzte Bericht prüft den Mindestwert (ohne --fail-under=0).
        self.assertIn("          coverage report --format=total >/dev/null\n", workflow)


class CodeqlGateTests(unittest.TestCase):
    def test_codeql_covers_server_scripts_and_workflows(self):
        text = (ROOT / ".github" / "workflows" / "codeql.yml").read_text(encoding="utf-8")
        self.assertIn("language: [python, javascript-typescript, actions]", text)
        self.assertIn("security-events: write", text)
        self.assertIn("queries: security-extended", text)
        for line in text.splitlines():
            if "uses:" in line:
                self.assertRegex(line.strip(), r"uses: [\w./-]+@[0-9a-f]{40} # v\d")
