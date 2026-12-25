"""Design-Tokens: Jede benutzte Variable ist definiert.

Auslöser war das Audit vom 2026-11-03: ``--text-muted`` und ``--text-dim`` wurden
verwendet, aber nie definiert und fielen still auf Browser-Standards zurück.
"""

from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

CSS_DIR = Path(settings.BASE_DIR) / "core" / "static" / "core"
# Werden zur Laufzeit gesetzt (ui.js: data-band) und haben bewusst keine Vorgabe.
RUNTIME_VARIABLES = {"--band", "--band-soft"}

BASE_DIR = Path(settings.BASE_DIR)
# Formregel (docs/DESIGN-SYSTEM.md, „Formen“): Rund löst etwas aus, alles andere ist
# eckig. Nur diese Bausteine dürfen --radius-button nutzen. Wer hier etwas ergänzt,
# ergänzt einen Knopf, eine Antwort, einen Filter oder eine Taste.
ROUND_COMPONENTS = {
    "administration.css": {".administration-filter a"},
    "app.css": {
        "button",
        'input[type="submit"]',
        ".skip-link",
        ".logout-form button",
        ".language-switch button",
        ".button",
        "button.text-action",
        ".filter-nav a",
        ".copy-iban",
        ".icon-button",
        ".choice-tile",
        ".quick-amounts a",
        ".response-kind-option",
        ".photo-capture-btn",
        ".photo-upload-btn",
        ".chip-pill",
    },
    "display.css": {".display-fullscreen-button", ".display-exit-link", ".nav-display-toggle"},
    "modules.css": {
        ".filter-tabs a",
        ".filter-tabs button",
        'input[type="file"]::file-selector-button',
        ".checklist-item-row .radio-label",
    },
    "osk.css": {".osk-key", ".osk-toggle"},
    "public.css": {".pub-button"},
    "tasks_week.css": {".week-check button"},
    "terminal.css": {
        ".terminal-unlock-hint",
        ".terminal-keypad button",
        ".terminal-size button",
        ".terminal-unlock-cancel",
        ".terminal-week a",
    },
    "site/styles.css": {".skip-link", ".lang-switch > *"},
}
SQUARE_VALUES = {"0", "inherit", "var(--radius)", "var(--radius-sm)", "var(--radius-lg)"}


def _css():
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(CSS_DIR.glob("*.css"))}


class DesignTokenTests(SimpleTestCase):
    def test_every_used_variable_is_defined(self):
        files = _css()
        defined = set(RUNTIME_VARIABLES)
        for text in files.values():
            defined |= set(re.findall(r"(--[\w-]+)\s*:", text))
        missing = {}
        for name, text in files.items():
            for variable in re.findall(r"var\((--[\w-]+)", text):
                if variable not in defined:
                    missing.setdefault(variable, set()).add(name)
        self.assertEqual(missing, {})

    def test_hidden_inputs_cannot_widen_the_page(self):
        self.assertIn("input.visually-hidden", _css()["accessibility.css"])


def _rules(text):
    """Alle innersten CSS-Regeln als (Selektoren, Deklarationen), ohne Kommentare."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        yield [" ".join(part.split()) for part in selectors.split(",")], body


class ShapeRuleTests(SimpleTestCase):
    """Rund löst etwas aus, alles andere ist eckig."""

    def setUp(self):
        self.files = _css()
        for name in ("site/styles.css", "docs/praesentation/slides.css"):
            self.files[name] = (BASE_DIR / name).read_text(encoding="utf-8")

    def test_tokens_hold_the_rule(self):
        tokens = self.files["tokens.css"]
        for line in (
            "--radius-button: 999px;",
            "--radius-sm: 0;",
            "--radius: 0;",
            "--radius-lg: 0;",
            "--touch: 3rem;",
            "--touch-main: 3.5rem;",
        ):
            self.assertIn(line, tokens)
        # Sperrbildschirm und Wandanzeige laden tokens.css nicht und setzen dieselben Werte;
        # am Wachenterminal sind alle Ziele 64 px groß.
        values = set()
        for text in self.files.values():
            values |= set(re.findall(r"(--radius[\w-]*)\s*:\s*([^;]+);", text))
        self.assertEqual(
            values, {("--radius-button", "999px"), ("--radius", "0"), ("--radius-sm", "0"), ("--radius-lg", "0")}
        )
        self.assertRegex(
            self.files["terminal.css"], r"body\[data-terminal-device\] \{\s*--touch: 4rem;\s*--touch-main: 4rem;"
        )

    def test_only_listed_components_are_round(self):
        found, literal = {}, []
        for name, text in self.files.items():
            for selectors, body in _rules(text):
                for prop, value in re.findall(r"(border(?:-[a-z]+)*-radius)\s*:\s*([^;}]+)", body):
                    value = value.replace("!important", "").strip()
                    if value == "var(--radius-button)":
                        found.setdefault(name, set()).update(selectors)
                    elif value not in SQUARE_VALUES:
                        literal.append(f"{name}: {', '.join(selectors)} {{ {prop}: {value} }}")
        self.assertEqual(literal, [])
        self.assertEqual(found, ROUND_COMPONENTS)

    def test_lime_never_fills_a_button(self):
        lime = "#c8e63c"
        names = {n for text in self.files.values() for n in re.findall(rf"(--[\w-]+)\s*:\s*{lime}", text, flags=re.I)}
        forbidden = [lime, *(f"var({name})" for name in names)]
        for name, text in self.files.items():
            for selectors, body in _rules(text):
                if any(part in ROUND_COMPONENTS.get(name, ()) or ".button" in part for part in selectors):
                    for value in forbidden:
                        self.assertNotIn(value, body.lower(), f"{name}: {selectors}")

    def test_template_comments_stay_invisible(self):
        """Django kennt {# … #} nur einzeilig; mehrzeilig steht der Text auf der Seite."""
        visible = [
            f"{path.relative_to(BASE_DIR)}:{number}"
            for path in sorted((BASE_DIR / "templates").rglob("*.html"))
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if line.count("{#") != line.count("#}")
        ]
        self.assertEqual(visible, [])

    def test_every_icon_exists(self):
        """Ein Tippfehler im Namen lässt einen Knopf ohne Bild zurück."""
        known = set(re.findall(r'<symbol[^>]*id="i-([\w-]+)"', (CSS_DIR / "icons.svg").read_text(encoding="utf-8")))
        used = {
            (name, str(path.relative_to(BASE_DIR)))
            for path in (BASE_DIR / "templates").rglob("*.html")
            for name in re.findall(r"_icon\.html['\"] with name=['\"]([\w-]+)['\"]", path.read_text(encoding="utf-8"))
        }
        self.assertGreater(len(used), 50)
        self.assertEqual({entry for entry in used if entry[0] not in known}, set())

    def test_scroll_areas_work_with_the_keyboard(self):
        """Breite Tabellen rollen im eigenen Kasten; der braucht Fokus und Namen."""
        missing = [
            f"{path.relative_to(BASE_DIR)}: {tag}"
            for path in (BASE_DIR / "templates").rglob("*.html")
            for tag in re.findall(
                r'<div class="[^"]*(?:paper-scroll|report-scroll|table-responsive|table-scroll|table-wrap)[^>]*>',
                path.read_text(encoding="utf-8"),
            )
            if not all(part in tag for part in ('tabindex="0"', 'role="region"', "aria-label"))
        ]
        self.assertEqual(missing, [])
