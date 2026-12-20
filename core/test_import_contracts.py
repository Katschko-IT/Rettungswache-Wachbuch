"""Roadmap 0.29 Teil B: Modulgrenzen über .importlinter absichern.

Prüft die Import-Vertragsdatei (.importlinter), die drei Verträge, die
Obergrenzen für Altbestand-Ausnahmen (Ratsche: darf nur schrumpfen), die
Einbindung in der CI und die Modulkarte (docs/MODULKARTE.md).
"""

from __future__ import annotations

import configparser
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPORTLINTER = ROOT / ".importlinter"
MODULKARTE = ROOT / "docs" / "MODULKARTE.md"
CI = ROOT / ".github" / "workflows" / "ci.yml"

# Stand 18.12.2026 (Roadmap 0.29, Teil B). Diese Werte dürfen nur schrumpfen:
# jeder entfernte Altbestand-Import senkt die Zahl dauerhaft.
IGNORED_IMPORTS_MAX = {
    "no-demo-imports": 14,
    "no-cross-domain-views": 3,
    "layers": 65,
}
IGNORED_IMPORTS_TOTAL_MAX = sum(IGNORED_IMPORTS_MAX.values())

EXPECTED_CONTRACTS = {
    "no-demo-imports": "forbidden",
    "no-cross-domain-views": "forbidden",
    "layers": "layers",
}

REQUIRED_DEMO_FORBIDDEN = {
    "core.demo",
    "core.demo_models",
    "core.demo_modules",
    "core.demo_sandbox",
    "core.demo_stats",
    "core.showcase_views",
}


def _parse_lines(raw: str) -> list[str]:
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _contract_ignored_imports(section: configparser.SectionProxy) -> list[str]:
    # Beide Schreibweisen erfassen, damit niemand über das veraltete
    # `ignore_imports` an der Ratsche vorbeikommt.
    entries: list[str] = []
    for key in ("ignored_imports", "ignore_imports"):
        if key in section:
            entries.extend(_parse_lines(section[key]))
    return entries


def _module_exists(module: str) -> bool:
    rel = Path(*module.split("."))
    return (ROOT / rel.with_suffix(".py")).is_file() or (ROOT / rel / "__init__.py").is_file()


class ImportContractsGateTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(IMPORTLINTER.is_file(), ".importlinter fehlt")
        self.config = configparser.ConfigParser()
        self.config.read_string(IMPORTLINTER.read_text(encoding="utf-8"))

    def test_root_packages_are_core_and_extracted_apps(self):
        self.assertIn("importlinter", self.config)
        roots = self.config["importlinter"].get("root_packages", "").split()
        self.assertEqual(roots[0], "core")
        self.assertIn("wiki", roots)
        self.assertIn("safety", roots)
        self.assertIn("coffee", roots)

    def test_all_three_contracts_exist_with_expected_types(self):
        for contract_id, expected_type in EXPECTED_CONTRACTS.items():
            section_name = f"importlinter:contract:{contract_id}"
            with self.subTest(contract=contract_id):
                self.assertIn(section_name, self.config)
                self.assertEqual(self.config[section_name].get("type"), expected_type)

    def test_demo_contract_forbids_all_demo_modules(self):
        section = self.config["importlinter:contract:no-demo-imports"]
        forbidden = set(_parse_lines(section.get("forbidden_modules", "")))
        self.assertTrue(REQUIRED_DEMO_FORBIDDEN <= forbidden)

    def test_layers_contract_defines_four_layers(self):
        section = self.config["importlinter:contract:layers"]
        layers = _parse_lines(section.get("layers", ""))
        self.assertEqual(len(layers), 4)

    def test_ignored_imports_only_shrink_and_name_real_modules(self):
        total = 0
        for contract_id, max_allowed in IGNORED_IMPORTS_MAX.items():
            section = self.config[f"importlinter:contract:{contract_id}"]
            entries = _contract_ignored_imports(section)
            total += len(entries)
            with self.subTest(contract=contract_id):
                self.assertLessEqual(
                    len(entries),
                    max_allowed,
                    f"{contract_id}: {len(entries)} ignored_imports, erlaubt sind höchstens {max_allowed}",
                )
            for entry in entries:
                with self.subTest(contract=contract_id, entry=entry):
                    self.assertNotIn("*", entry, "Wildcards in ignored_imports unterlaufen die Ratsche")
                    self.assertIn(" -> ", entry)
                    importer, imported = (part.strip() for part in entry.split(" -> ", 1))
                    self.assertTrue(_module_exists(importer), f"Modul existiert nicht: {importer}")
                    self.assertTrue(_module_exists(imported), f"Modul existiert nicht: {imported}")
        self.assertLessEqual(total, IGNORED_IMPORTS_TOTAL_MAX)

    def test_ci_runs_import_contracts_after_mypy(self):
        workflow = CI.read_text(encoding="utf-8")
        mypy_pos = workflow.index("run: mypy config core wiki safety coffee")
        step_pos = workflow.index("- name: Import contracts (.importlinter)")
        run_pos = workflow.index("run: lint-imports")
        self.assertLess(mypy_pos, step_pos)
        self.assertLess(step_pos, run_pos)

    def test_modulkarte_exists_and_is_sorted_by_target_app(self):
        self.assertTrue(MODULKARTE.is_file(), "docs/MODULKARTE.md fehlt")
        text = MODULKARTE.read_text(encoding="utf-8")
        rows: list[tuple[str, str, str]] = []
        in_table = False
        for line in text.splitlines():
            if line.strip() == "| Modul | Ziel-App | Ebene |":
                in_table = True
                continue
            if not in_table:
                continue
            if not line.startswith("|"):
                break
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if all(cell and set(cell) <= set("-:") for cell in cells):
                continue
            self.assertEqual(len(cells), 3, line)
            module = cells[0].strip("`")
            app = cells[1].strip("`")
            layer = cells[2]
            rows.append((module, app, layer))

        self.assertGreater(len(rows), 100)
        apps = [app for _, app, _ in rows]
        self.assertEqual(apps, sorted(apps), "Tabelle in docs/MODULKARTE.md muss nach Ziel-App sortiert sein")
        modules = [module for module, _, _ in rows]
        self.assertEqual(len(modules), len(set(modules)), "Doppelte Module in docs/MODULKARTE.md")
