"""Arbeitssicherheit: mitgelieferte Unterweisungen (Entwürfe, Übernahme pro Wache)."""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from core.models import Membership, Station
from safety.models import SafetyForm
from safety.presets import DRAFT_NOTE, PRESETS, install_presets
from safety.services import validate_fields

PASSWORD = "Test-Password-12345"


class SafetyPresetsTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Sicher", slug="wache-sicher", safety_enabled=True)
        self.other = Station.objects.create(name="Wache Fremd", slug="wache-fremd", safety_enabled=True)
        self.admin = self.person("admin", Membership.Role.ADMIN, self.station)
        self.lead = self.person("lead", Membership.Role.SHIFT_LEAD, self.station)
        self.member = self.person("member", Membership.Role.MEMBER, self.station)

    def person(self, name, role, station):
        user = User.objects.create_user(name, password=PASSWORD)
        Membership.objects.create(user=user, station=station, role=role)
        return user

    def test_presets_are_valid(self):
        self.assertEqual(len(PRESETS), 8)
        titles = [preset["title"] for preset in PRESETS]
        self.assertEqual(len(set(titles)), 8)
        for preset in PRESETS:
            with self.subTest(title=preset["title"]):
                validate_fields(preset["fields"])
                self.assertTrue(preset["content"].startswith("Entwurf:"))
                self.assertEqual(preset["content"].splitlines()[0], DRAFT_NOTE)
                self.assertEqual(preset["interval_months"], 12)
                self.assertEqual([f["type"] for f in preset["fields"]], ["confirm", "confirm"])
                self.assertTrue(all(f["required"] for f in preset["fields"]))

    def test_install_creates_drafts_once(self):
        self.assertEqual(install_presets(self.station, self.admin), 8)
        self.assertEqual(install_presets(self.station, self.admin), 0)
        forms = SafetyForm.objects.filter(station=self.station)
        self.assertEqual(forms.count(), 8)
        for form in forms:
            with self.subTest(title=form.title):
                self.assertEqual(form.status, SafetyForm.Status.DRAFT)
                self.assertEqual(form.latest_revision.version, 1)
                self.assertEqual(form.revisions.count(), 1)

    def test_oral_flags(self):
        oral = {preset["title"] for preset in PRESETS if preset["requires_oral_part"]}
        self.assertEqual(oral, {"Infektionsschutz und Biostoffe", "Gefahrstoffe und Desinfektionsmittel"})

    def test_install_route_requires_manager(self):
        url = reverse("safety_presets_install")
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertFalse(SafetyForm.objects.filter(station=self.station).exists())

        self.client.force_login(self.lead)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(SafetyForm.objects.filter(station=self.station).count(), 8)

    def test_presets_stay_inside_station(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("safety_presets_install"))
        self.assertEqual(SafetyForm.objects.filter(station=self.other).count(), 0)
        self.assertEqual(SafetyForm.objects.filter(station=self.station).count(), 8)

    def test_existing_title_is_skipped(self):
        SafetyForm.objects.create(
            station=self.station, title=PRESETS[0]["title"], status=SafetyForm.Status.ACTIVE, created_by=self.admin
        )
        self.assertEqual(install_presets(self.station, self.admin), 7)
        self.assertEqual(SafetyForm.objects.get(title=PRESETS[0]["title"]).status, SafetyForm.Status.ACTIVE)

    def test_race_with_existing_title_does_not_raise(self):
        # Zweite Anfrage im Wettlauf: Die Prüfung sieht noch keinen Titel, die erste Anfrage hat ihn schon angelegt.
        SafetyForm.objects.create(
            station=self.station, title=PRESETS[0]["title"], status=SafetyForm.Status.DRAFT, created_by=self.admin
        )
        with mock.patch("safety.presets._existing_titles", return_value=set()):
            created = install_presets(self.station, self.admin)
        self.assertEqual(created, 7)
        self.assertEqual(SafetyForm.objects.filter(station=self.station).count(), 8)
        self.assertEqual(SafetyForm.objects.filter(station=self.station, title=PRESETS[0]["title"]).count(), 1)

    def test_unrelated_integrity_error_is_raised(self):
        from django.db import IntegrityError

        with mock.patch("safety.presets._create_preset", side_effect=IntegrityError("kaputt")):
            with self.assertRaises(IntegrityError):
                install_presets(self.station, self.admin)
        self.assertFalse(SafetyForm.objects.filter(station=self.station).exists())
