"""Ersteinrichtung nur über „Verwaltung“: Stellen, an denen ein neuer Master-Admin hängen blieb."""

from __future__ import annotations

import smtplib
import socket
import ssl

from django.contrib.auth.models import User
from django.test import override_settings
from django.urls import reverse
from django.utils import translation

from core.administration import ENTRY_BY_KEY
from core.administration_state import Facts, setup_steps
from core.display_views import AVAILABLE_MODULES
from core.integration_views import _mail_problem
from core.models import Membership, TotpDevice
from core.site_profile import SiteProfile
from core.test_administration_forms import FormsTestCase

Role = Membership.Role


@override_settings(MFA_ENABLED=True)
class FirstSetupTests(FormsTestCase):
    def setUp(self):
        super().setUp()
        translation.activate("de")
        self.addCleanup(translation.deactivate)

    def step(self, key):
        return next(step for step in setup_steps(Facts(self.membership, [])) if step.key == key)

    def person(self, name, role=Role.MEMBER, station=None):
        user = User.objects.create_user(name, first_name=name.title())
        return Membership.objects.create(user=user, station=station or self.station, role=role)

    def test_every_empty_module_has_its_own_link(self):
        step = self.step("content")
        labels = [str(label) for label, _url in step.links]
        self.assertIn("Fahrzeuge", labels)
        for label in labels[:-1]:
            self.assertIn(label, step.text)

    def test_legal_step_names_what_is_missing(self):
        self.assertIn("Anbieter, Ort des Anbieters, E-Mail für Datenschutzfragen", self.step("legal").text)
        SiteProfile.objects.create(pk=1, operator_name="DRK", email="a@wache.example")
        step = self.step("legal")
        self.assertFalse(step.done)
        self.assertIn("Noch einzutragen: Ort des Anbieters.", step.text)
        SiteProfile.objects.filter(pk=1).update(city="Musterstadt")
        step = self.step("legal")
        self.assertTrue(step.done)
        self.assertNotIn("Noch einzutragen", step.text)

    def test_team_shows_which_master_admin_lacks_the_second_factor(self):
        TotpDevice.objects.create(user=self.admin, secret="x", is_confirmed=True)
        second = self.person("tom", Role.ADMIN)
        self.person("max")
        self.person("fremd", Role.ADMIN, station=self.other)
        response = self.client.get(reverse("team"))
        self.assertEqual(response.context["without_mfa"], {second.pk})
        self.assertContains(response, "Ohne zweiten Faktor", count=1)

    @override_settings(MFA_ENABLED=False)
    def test_team_is_silent_without_second_factor_on_the_server(self):
        self.assertNotContains(self.client.get(reverse("team")), "Ohne zweiten Faktor")

    def test_invitation_shows_the_role_in_words(self):
        response = self.client.post(
            reverse("team_invite_create"), {"username": "nia", "first_name": "Nia", "role": Role.SHIFT_LEAD}
        )
        self.assertContains(response, "Rolle: Schichtleitung.")
        self.assertNotContains(response, "shift_lead")

    def test_saving_from_a_jump_link_leads_back_to_the_message(self):
        # Ohne eigene Adresse behielte das Formular den Anker (#module) und die Meldung stünde außer Sicht.
        for name in ("station_settings", "legal_settings", "integrations"):
            self.assertContains(self.client.get(reverse(name)), f'<form method="post" action="{reverse(name)}"')

    def test_backup_row_jumps_to_the_backup(self):
        self.assertEqual(ENTRY_BY_KEY["backup"].url, reverse("system_status") + "#betrieb")

    def test_display_texts_respect_the_product_boundary(self):
        text = " ".join(str(module["desc"]) for module in AVAILABLE_MODULES)
        for word in ("Einsätze", "Alarmierung"):
            self.assertNotIn(word, text)

    def test_english_page_translates_kinds(self):
        english = {"HTTP_ACCEPT_LANGUAGE": "en"}
        self.assertContains(self.client.get(reverse("station_settings"), **english), "Fire service")
        self.assertNotContains(self.client.get(reverse("tasks_manage"), **english), ">Täglich<")

    def test_english_bar_label_fits_on_a_phone(self):
        # „Administration“ ragte bei 320 und 390 px über den Rand.
        html = self.client.get(reverse("administration"), HTTP_ACCEPT_LANGUAGE="en").content.decode()
        self.assertRegex(html, r'data-nav="administration"[^§]*?<span>Admin</span>')

    def test_auditor_gets_a_way_out_that_works(self):
        self.client.force_login(self.person("ina", Role.AUDITOR).user)
        response = self.client.get(reverse("administration"))
        self.assertContains(response, f'href="{reverse("audit_log")}">Zum Audit', status_code=403)
        self.assertNotContains(response, "Zur Übersicht", status_code=403)
        self.assertEqual(self.client.get(reverse("audit_log")).status_code, 200)

    def test_reminder_note_only_when_nothing_can_be_changed(self):
        note = "Anlegen und ändern können Schichtleitung und Master-Admin."
        member = self.person("max")
        member.is_mpg_lead = True
        member.save()
        self.client.force_login(member.user)
        self.assertContains(self.client.get(reverse("administration")), note)
        member.is_hygiene_lead = True
        member.save()
        self.assertNotContains(self.client.get(reverse("administration")), note)

    def test_failed_test_mail_says_what_to_check(self):
        for error, hint in (
            (socket.gaierror(-2, "intern"), "nicht gefunden"),
            (smtplib.SMTPAuthenticationError(535, b"intern"), "Passwort wurde abgelehnt"),
            (smtplib.SMTPSenderRefused(550, b"intern", "x"), "Absenderadresse prüfen"),
            (ssl.SSLError("intern"), "verschlüsselte Verbindung"),
            (ConnectionRefusedError("intern"), "nicht erreichbar"),
            (smtplib.SMTPDataError(554, b"intern"), "nicht angenommen"),
        ):
            with self.subTest(error=type(error).__name__):
                text = _mail_problem(error)
                self.assertIn(hint, text)
                self.assertIn(type(error).__name__, text)
                self.assertNotIn("intern", text)
