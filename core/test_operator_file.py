"""betreiber.json: ein Format, geprüft übernommen (core/operator_file.py)."""

from __future__ import annotations

import json
import tempfile
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import AuditEvent, Station
from core.operator_file import PROFILE_FIELDS, SITE_FIELDS, parse
from core.site_profile import SiteProfile

EXAMPLE = Path(settings.BASE_DIR) / "deploy" / "betreiber.example.json"

# Frei erfunden (.example ist für Beispiele reserviert).
VALID = {
    "format": 1,
    "public_site": True,
    "operator_name": "Beispielverein Musterwache",
    "legal_form": "e. V.",
    "represented_by": "Erika Mustermann",
    "street": "Musterweg 1",
    "postal_code": "00000",
    "city": "Musterstadt",
    "email": "kontakt@musterwache.example",
    "server_location": "germany",
    "hosting_provider": "Beispiel-Rechenzentrum, Musterstadt",
    "website_url": "https://musterwache.example",
}


@override_settings(SETUP_BOOTSTRAP_TOKEN="")
class OperatorFileCommandTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Musterwache", slug="musterwache")

    def run_command(self, data, *flags):
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as source:
            source.write(data if isinstance(data, str) else json.dumps(data))
            source.flush()
            out = StringIO()
            call_command("betreiber_uebernehmen", "--file", source.name, *flags, stdout=out)
        return out.getvalue()

    def assert_rejected(self, data, *expected):
        with self.assertRaises(CommandError) as caught:
            self.run_command(data)
        for text in ("Nichts geändert", *expected):
            self.assertIn(text, str(caught.exception))
        self.assertIsNone(SiteProfile.current())
        self.assertFalse(AuditEvent.objects.exists())
        return str(caught.exception)

    def test_valid_file_fills_imprint_and_privacy_page(self):
        self.run_command(VALID)
        profile = SiteProfile.current()
        self.assertEqual(profile.operator_name, "Beispielverein Musterwache")
        self.assertEqual(profile.country, "Deutschland")
        self.assertTrue(profile.public_site)
        self.assertIsNone(profile.updated_by)
        imprint = self.client.get(reverse("legal_notice"))
        self.assertContains(imprint, "Musterweg 1")
        self.assertContains(imprint, "Erika Mustermann")
        self.assertContains(self.client.get(reverse("privacy")), "Beispiel-Rechenzentrum, Musterstadt")

    def test_output_and_audit_name_fields_but_no_values(self):
        output = self.run_command(VALID)
        event = AuditEvent.objects.get(action="legal.updated")
        self.assertIsNone(event.actor)
        self.assertEqual(event.station, self.station)
        self.assertIn("operator_name", event.metadata["fields"])
        for text in (output, json.dumps(event.metadata)):
            for value in ("Musterwache", "Mustermann", "Musterweg", "kontakt@"):
                self.assertNotIn(value, text)
        self.assertIn("supervisory_authority", output)
        self.assertIn("website_url", output)

    def test_dry_run_saves_nothing(self):
        output = self.run_command(VALID, "--dry-run")
        self.assertIn("Würde übernommen", output)
        self.assertIsNone(SiteProfile.current())
        self.assertFalse(AuditEvent.objects.exists())

    def test_missing_required_fields_are_all_named(self):
        data = {**VALID, "street": "", "email": "", "server_location": ""}
        del data["city"], data["operator_name"], data["public_site"]
        message = self.assert_rejected({**data, "public_site": True}, "street: fehlt", "email: fehlt", "city: fehlt")
        self.assertIn("operator_name: fehlt", message)
        self.assertIn("server_location: fehlt", message)
        self.assert_rejected(data, "public_site: fehlt")

    def test_internal_server_needs_no_address_but_a_city(self):
        data = {**VALID, "public_site": False, "street": "", "postal_code": "", "email": ""}
        self.assert_rejected({**data, "city": ""}, "city: fehlt")
        self.run_command(data)
        self.assertFalse(SiteProfile.current().public_site)

    def test_form_rules_apply_and_messages_hide_the_value(self):
        message = self.assert_rejected({**VALID, "email": "keine-adresse"}, "email:")
        self.assertNotIn("keine-adresse", message)
        self.assert_rejected({**VALID, "server_location": "mond"}, "server_location:")

    def test_structure_errors(self):
        for data, expected in (
            ("{", "Kein gültiges JSON"),
            ("[]", "JSON-Objekt"),
            ('{"format": 1, "city": "A", "city": "B"}', "steht zweimal"),
            ({**VALID, "format": 2}, "format:"),
            ({**VALID, "format": True}, "format:"),
            ({**VALID, "telefon": "1"}, "telefon: unbekanntes Feld"),
            ({**VALID, "phone": 123}, "phone: erwartet wird Text"),
            ({**VALID, "public_site": "true"}, "public_site: erwartet wird true"),
            ({**VALID, "city": "Muster\nstadt"}, "city: enthält"),
            ({**VALID, "website_url": "http://musterwache.example"}, "website_url:"),
            ({**VALID, "demo_url": "https://a:b@musterwache.example"}, "demo_url:"),
        ):
            with self.subTest(expected=expected):
                self.assert_rejected(data, expected)

    def test_stored_public_site_false_stays_without_overwrite(self):
        SiteProfile.objects.create(operator_name="Vorhandener Träger", city="Altstadt", public_site=False)
        output = self.run_command(VALID)
        self.assertFalse(SiteProfile.current().public_site)
        self.assertIn("nicht geändert (ersetzen mit --overwrite):", output)
        self.run_command(VALID, "--overwrite")
        self.assertTrue(SiteProfile.current().public_site)

    def test_filled_values_stay_without_overwrite(self):
        SiteProfile.objects.create(
            operator_name="Vorhandener Träger", city="Altstadt", mfa_required=True, phone="0000", public_site=False
        )
        output = self.run_command({**VALID, "server_location": ""})
        profile = SiteProfile.current()
        self.assertEqual((profile.operator_name, profile.city), ("Vorhandener Träger", "Altstadt"))
        self.assertEqual(profile.street, "Musterweg 1")
        self.assertIn("ersetzen mit --overwrite", output)
        self.run_command(VALID, "--overwrite")
        profile = SiteProfile.current()
        self.assertEqual((profile.operator_name, profile.city), ("Beispielverein Musterwache", "Musterstadt"))
        # Leere oder fehlende Felder löschen nichts, die 2FA-Pflicht ist nicht Teil der Datei.
        self.assertEqual(profile.phone, "0000")
        self.assertTrue(profile.mfa_required)

    def test_second_run_changes_nothing(self):
        self.run_command(VALID)
        self.assertIn("Keine Änderung nötig", self.run_command(VALID))
        self.assertEqual(AuditEvent.objects.filter(action="legal.updated").count(), 1)

    @override_settings(SETUP_BOOTSTRAP_TOKEN="ABCD-EFGH-JKLM-NPQR")
    def test_waits_for_the_setup_wizard(self):
        with self.assertRaisesMessage(CommandError, "Einrichtungsassistenten"):
            self.run_command(VALID)
        self.assertIsNone(SiteProfile.current())

    def test_unreadable_file(self):
        with self.assertRaisesMessage(CommandError, "nicht lesen"):
            call_command("betreiber_uebernehmen", "--file", "/gibt/es/nicht.json")


class OperatorFileExampleTests(TestCase):
    def test_example_is_complete_explained_and_empty(self):
        raw = EXAMPLE.read_bytes()
        values = parse(raw)
        self.assertEqual(list(values), [*PROFILE_FIELDS, *SITE_FIELDS])
        self.assertEqual(list(json.loads(raw)["_felder"]), list(values))
        filled = {name for name, value in values.items() if value not in ("", True)}
        self.assertEqual(filled, {"website_url", "demo_url", "app_url", "repository_url"})
        guide = (Path(settings.BASE_DIR) / "docs" / "BETREIBERANGABEN.md").read_text(encoding="utf-8")
        for name in values:
            self.assertIn(f"`{name}`", guide)
