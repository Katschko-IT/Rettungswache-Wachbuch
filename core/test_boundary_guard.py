"""Lokale Freitext-Grenzwarnung (Roadmap 0.30).

Prüft ``core/static/core/boundary_guard.js``:
- eingebunden im normalen Layout, am Terminal und im Service Worker,
- keine Netzwerk-, Storage- oder unsicheren DOM-APIs,
- Mustererkennung über Node gegen Positiv- und Negativbeispiele.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import Membership, Station

SCRIPT_PATH = Path(settings.BASE_DIR) / "core" / "static" / "core" / "boundary_guard.js"


class BoundaryGuardIntegrationTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Grenze", slug="wache-grenze")
        self.user = User.objects.create_user("grenze-user", password="pw-123456789")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.MEMBER)

    def test_script_referenced_in_app_terminal_and_service_worker(self):
        self.client.force_login(self.user)
        dashboard = self.client.get(reverse("dashboard"))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "core/boundary_guard.js")

        sw = self.client.get(reverse("service_worker"))
        self.assertEqual(sw.status_code, 200)
        self.assertContains(sw, "core/boundary_guard.js")

        template = (Path(settings.BASE_DIR) / "templates" / "core" / "terminal_home.html").read_text(encoding="utf-8")
        self.assertIn("core/boundary_guard.js", template)

    def test_script_has_no_network_storage_or_unsafe_dom_apis(self):
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        for forbidden in (
            r"\bfetch\s*\(",
            r"\bXMLHttpRequest\b",
            r"\bsendBeacon\b",
            r"\blocalStorage\b",
            r"\bsessionStorage\b",
            r"document\.cookie",
            r"\.innerHTML\b",
            r"\beval\s*\(",
        ):
            with self.subTest(pattern=forbidden):
                self.assertIsNone(re.search(forbidden, source))

    def test_pattern_detection_positive_and_negative_cases(self):
        cases = [
            ("Patient Mustermann, geb. am 12.03.1980", ["patient"]),
            ("geb. am 12.03.1980", ["patient"]),
            ("Einsatznummer 2026-123", ["mission"]),
            ("FMS Status 4", ["mission"]),
            ("ICD-10 I21", ["clinical"]),
            ("Blutdruck 140/90", ["clinical"]),
            ("Verdacht MRSA", ["pathogen"]),
            ("VRE-Meldung", ["pathogen"]),
            ("Norovirus auf Trage", ["pathogen"]),
            ("RTW 1 Übergabe, 45.200 km, O2 180 bar", []),
            ("Defekt an Trage gemeldet", []),
            ("Checkliste komplett i. O.", []),
            ("Kaffeekasse Kassensturz 42,50 EUR", []),
            ("Flächenmittel Wischdesinfektion 30 Min.", []),
            ("Status Einsatzbereit", []),
        ]
        node_script = (
            "const { detectBoundaryCategories } = require(process.argv[1]);"
            "const cases = JSON.parse(process.argv[2]);"
            "const out = cases.map(([text]) => detectBoundaryCategories(text));"
            "console.log(JSON.stringify(out));"
        )
        result = subprocess.run(  # noqa: S603
            ["node", "-e", node_script, str(SCRIPT_PATH), json.dumps(cases)],  # noqa: S607
            check=True,
            capture_output=True,
            text=True,
        )
        actual = json.loads(result.stdout)
        for (text, expected), got in zip(cases, actual, strict=True):
            with self.subTest(text=text):
                self.assertEqual(got, expected)
