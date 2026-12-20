"""Arbeitssicherheit: Schalter, Navigation, Modulseite und Karte."""

from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils.translation import override

from core.audit_labels import annotate
from core.models import AuditEvent, Membership, Station
from core.module_overview import module_attention_cards
from core.navigation import CATALOG, function_areas, nav_config
from safety.models import SafetyForm, SafetyRecord
from safety.services import publish_revision


class SafetyContractTests(SimpleTestCase):
    def test_existing_paths(self):
        for name, args, path in (
            ("safety_dashboard", [], "/arbeitssicherheit/"),
            ("safety_trainings", [], "/arbeitssicherheit/unterweisungen/"),
            ("safety_form_create", [], "/arbeitssicherheit/unterweisungen/neu/"),
            ("safety_presets_install", [], "/arbeitssicherheit/vorlagen/uebernehmen/"),
            ("safety_training_detail", [7], "/arbeitssicherheit/unterweisungen/7/"),
            ("safety_training_confirm", [7], "/arbeitssicherheit/unterweisungen/7/bestaetigen/"),
            ("safety_form_edit", [7], "/arbeitssicherheit/unterweisungen/7/bearbeiten/"),
            ("safety_session_create", [7], "/arbeitssicherheit/unterweisungen/7/termin/"),
            ("safety_training_status", [7], "/arbeitssicherheit/unterweisungen/7/stand/"),
            ("safety_session_signlist", [7, 9], "/arbeitssicherheit/unterweisungen/7/termine/9/liste/"),
        ):
            with self.subTest(name=name):
                self.assertEqual(reverse(name, args=args), path)

    @override("de")
    def test_audit_resolves_old_object_types_without_reading_rows(self):
        event = AuditEvent(
            action="safety.form_status_changed",
            object_type="SafetyForm",
            metadata={"form_id": 1, "from": "draft", "to": "active"},
        )
        annotate([event])
        self.assertEqual(event.object_label, "Formularvorlage")
        self.assertEqual(event.change_rows, [{"field": "Status", "from": "Entwurf", "to": "In Kraft"}])


class SafetyModuleBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Sicher", slug="wache-sicher", safety_enabled=True)
        self.admin = self.person("admin", Membership.Role.ADMIN)
        self.member = self.person("member", Membership.Role.MEMBER)

    def person(self, name, role, **extra):
        user = User.objects.create_user(name, password="Test-Password-12345")
        Membership.objects.create(user=user, station=self.station, role=role, **extra)
        return user

    def training(self, title):
        form = SafetyForm.objects.create(
            station=self.station, title=title, status=SafetyForm.Status.ACTIVE, created_by=self.admin
        )
        publish_revision(form, content="Text", fields=[], user=self.admin)
        return form

    def cards(self, user):
        return {c["key"]: c for c in module_attention_cards(self.station, user)}


class SafetyDashboardTests(SafetyModuleBase):
    def test_dashboard_404_when_module_off(self):
        Station.objects.filter(pk=self.station.pk).update(safety_enabled=False)
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse("safety_dashboard")).status_code, 404)

    def test_dashboard_ok_when_on_and_lists_trainings(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse("safety_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Unterweisungen")
        self.assertNotContains(response, "Kein Unterpunkt eingeschaltet")

    def test_dashboard_hint_when_no_subarea(self):
        Station.objects.filter(pk=self.station.pk).update(safety_trainings_enabled=False)
        self.client.force_login(self.member)
        response = self.client.get(reverse("safety_dashboard"))
        self.assertContains(response, "Kein Unterpunkt eingeschaltet. Die Schalter stehen unter Einstellungen.")
        self.assertNotContains(response, reverse("safety_trainings"))

    def test_admin_sees_station_total(self):
        self.training("Brandschutz")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("safety_dashboard")), "offen in der Wache")
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(reverse("safety_dashboard")), "offen in der Wache")

    def test_auditor_gets_no_access(self):
        auditor = self.person("prueferin", Membership.Role.AUDITOR)
        self.client.force_login(auditor)
        with self.assertLogs("django.request", "WARNING"):
            self.assertEqual(self.client.get(reverse("safety_dashboard")).status_code, 403)

    def test_more_page_links_module_only_when_on(self):
        self.client.force_login(self.member)
        self.assertContains(self.client.get(reverse("more")), reverse("safety_dashboard"))
        Station.objects.filter(pk=self.station.pk).update(safety_enabled=False)
        self.assertNotContains(self.client.get(reverse("more")), reverse("safety_dashboard"))


class SafetySettingsTests(SafetyModuleBase):
    def test_settings_form_saves_switches(self):
        self.client.force_login(self.admin)
        data = {
            "name": self.station.name,
            "organization_profile": self.station.organization_profile,
            "holiday_state": self.station.holiday_state,
            "traffic_radius_km": 25,
            "safety_enabled": "on",
            "safety_trainings_enabled": "on",
            "safety_names_agreed": "on",
        }
        response = self.client.post(reverse("station_settings"), data)
        self.assertEqual(response.status_code, 302)
        self.station.refresh_from_db()
        self.assertTrue(self.station.safety_enabled)
        self.assertTrue(self.station.safety_trainings_enabled)
        self.assertTrue(self.station.safety_names_agreed)
        data.pop("safety_names_agreed")
        data.pop("safety_trainings_enabled")
        self.client.post(reverse("station_settings"), data)
        self.station.refresh_from_db()
        self.assertFalse(self.station.safety_names_agreed)
        self.assertFalse(self.station.safety_trainings_enabled)

    def test_settings_page_shows_labels(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("station_settings"))
        for label in (
            "Arbeitssicherheit",
            "Unterweisungen (Arbeitssicherheit)",
            "Namen offener Unterweisungen für die Leitung anzeigen",
        ):
            self.assertContains(page, label)


class SafetyNavigationTests(SafetyModuleBase):
    def test_nav_entry_only_when_enabled(self):
        def available(station):
            return {o["key"]: o["available"] for o in nav_config(station)["options"]}["safety"]

        self.assertTrue(available(self.station))
        self.station.safety_enabled = False
        self.assertFalse(available(self.station))

    def test_safety_lead_gets_area_first(self):
        user = self.person("sifa", Membership.Role.MEMBER, is_safety_lead=True)
        membership = Membership.objects.get(user=user)
        self.assertEqual(function_areas(membership)[0], "safety")


class SafetyCardTests(SafetyModuleBase):
    def test_overview_card_counts_own_open(self):
        done, _open = self.training("Brandschutz"), self.training("Erste Hilfe")
        SafetyRecord.objects.create(
            station=self.station, form=done, revision=done.latest_revision, user=self.member, answers=[]
        )
        card = self.cards(self.member)["safety"]
        self.assertEqual(card["value"], 1)
        self.assertEqual(card["title"], "Unterweisung")
        self.assertEqual(card["subtitle"], "offen")
        self.assertEqual(card["href"], reverse("safety_trainings"))

    def test_no_card_when_nothing_open(self):
        self.assertNotIn("safety", self.cards(self.member))
        form = self.training("Brandschutz")
        SafetyRecord.objects.create(
            station=self.station, form=form, revision=form.latest_revision, user=self.member, answers=[]
        )
        self.assertNotIn("safety", self.cards(self.member))

    def test_no_card_when_switch_off_or_auditor(self):
        self.training("Brandschutz")
        auditor = self.person("prueferin", Membership.Role.AUDITOR)
        self.assertNotIn("safety", self.cards(auditor))
        Station.objects.filter(pk=self.station.pk).update(safety_trainings_enabled=False)
        self.station.refresh_from_db()
        self.assertNotIn("safety", self.cards(self.member))

    def test_trainings_list_opens_for_member(self):
        self.training("Brandschutz")
        self.client.force_login(self.member)
        response = self.client.get(reverse("safety_trainings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Brandschutz")


class NavigationIconTests(TestCase):
    def test_every_catalog_key_has_an_icon_symbol(self):
        sprite = (Path(__file__).resolve().parents[1] / "core" / "static" / "core" / "icons.svg").read_text(
            encoding="utf-8"
        )
        for key in CATALOG:
            with self.subTest(key=key):
                self.assertIn(f'id="i-{key}"', sprite)
