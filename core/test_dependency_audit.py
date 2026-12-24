"""CI-Job „dependency-audit“: Schwachstellen sperren Releases, nicht die Tests.

Prüft die Ausnahmeliste (.github/pip-audit-ignores.toml), ihren Helfer und die
Verträge in ci.yml und publish-image.yml als Text.
"""

import datetime
import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / ".github" / "scripts" / "audit_ignores.py"
TODAY = datetime.date(2026, 12, 24)

spec = importlib.util.spec_from_file_location("audit_ignores", HELPER)
assert spec is not None and spec.loader is not None
audit_ignores = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit_ignores)


def entry(**values):
    return {"id": "CVE-2026-1234", "reason": "nicht erreichbar", "expires": TODAY, **values}


def ci_jobs():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z][\w-]*):\n", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


class IgnoreListTests(unittest.TestCase):
    def test_entry_is_valid_until_its_last_day_and_red_afterwards(self):
        self.assertEqual(audit_ignores.problems([entry()], TODAY), [])
        found = audit_ignores.problems([entry()], TODAY + datetime.timedelta(days=1))
        self.assertEqual(len(found), 1)
        self.assertIn("abgelaufen", found[0])

    def test_entry_lasts_at_most_thirty_days(self):
        for days, count in ((30, 0), (31, 1)):
            with self.subTest(days=days):
                expires = TODAY + datetime.timedelta(days=days)
                self.assertEqual(len(audit_ignores.problems([entry(expires=expires)], TODAY)), count)

    def test_incomplete_entries_are_rejected(self):
        for broken in ({"id": ""}, {"id": "pillow"}, {"reason": " "}, {"expires": None}, {"expires": "2026-12-24"}):
            with self.subTest(broken=broken):
                self.assertEqual(len(audit_ignores.problems([entry(**broken)], TODAY)), 1)

    def test_command_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ignores.toml"
            for content in (
                '[[ignore]]\nid = "CVE-2020-1234"\nreason = "x"\nexpires = 2020-01-01\n',
                "kein toml",
                "[[ignored]]\n",
            ):
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    result = subprocess.run([sys.executable, str(HELPER), str(path)], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("::error::", result.stderr)

    def test_command_prints_one_argument_per_entry(self):
        today = datetime.datetime.now(datetime.UTC).date() + datetime.timedelta(days=5)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ignores.toml"
            path.write_text(f'[[ignore]]\nid = "CVE-2026-1234"\nreason = "x"\nexpires = {today}\n', encoding="utf-8")
            result = subprocess.run([sys.executable, str(HELPER), str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "--ignore-vuln=CVE-2026-1234\n")

    def test_committed_entries_are_complete(self):
        # Den Ablauf prüft nur der CI-Job; die Tests sollen auch danach laufen.
        for item in audit_ignores.load(audit_ignores.DEFAULT):
            with self.subTest(id=item.get("id")):
                self.assertEqual(audit_ignores.problems([item], item["expires"]), [])

    def test_code_does_not_use_imagemath(self):
        # Begründung der Ausnahme CVE-2026-137940 (Pillow).
        for folder in ("config", "core", "wiki", "safety", "coffee", "scripts"):
            for path in (ROOT / folder).rglob("*.py"):
                if path != Path(__file__).resolve():
                    self.assertNotIn("ImageMath", path.read_text(encoding="utf-8"), path)


class AuditJobTests(unittest.TestCase):
    def setUp(self):
        self.jobs = ci_jobs()

    def test_audit_is_a_job_of_its_own(self):
        self.assertIn("pip-audit --strict", self.jobs["dependency-audit"])
        for name, job in self.jobs.items():
            if name != "dependency-audit":
                with self.subTest(job=name):
                    self.assertNotIn("pip-audit", job)
                    self.assertNotIn("dependency-audit", job)

    def test_audit_is_mandatory_for_every_run_and_release(self):
        job = self.jobs["dependency-audit"]
        self.assertNotRegex(job, r"(?m)^ +if:")
        self.assertNotIn("continue-on-error", job)
        self.assertNotIn("|| true", job)
        # Ausnahmen nur über die Liste; ein Fehler des Helfers beendet den Schritt.
        self.assertNotIn("--ignore-vuln", job)
        self.assertIn('python .github/scripts/audit_ignores.py >"$RUNNER_TEMP/audit-ignores"\n', job)
        publish = (ROOT / ".github" / "workflows" / "publish-image.yml").read_text(encoding="utf-8")
        self.assertIn("  verify:\n    uses: ./.github/workflows/ci.yml\n", publish)
        self.assertIn("    needs: [prepare, verify]\n", publish)

    def test_coverage_report_needs_a_test_run(self):
        job = self.jobs["django"]
        self.assertIn("- name: Run tests with coverage\n        id: tests\n", job)
        condition = "        if: ${{ !cancelled() && steps.tests.outcome != 'skipped' }}\n"
        for step in ("Coverage report (minimum in .coveragerc)", "Upload coverage report"):
            self.assertIn(f"      - name: {step}\n{condition}", job)
