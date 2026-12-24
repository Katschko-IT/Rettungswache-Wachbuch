"""Demo: aktueller Stand in den Musterdaten, Chat-Hinweis, Kontakt und kein Versand."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from core.models import ChatGroup, ChatMessage, GroupMessage, Membership, Station
from core.site_profile import SiteProfile

ROOT = Path(__file__).resolve().parents[1]
SANDBOX_ON = {"DEMO_MODE": True, "DEMO_SANDBOX": True, "MFA_REQUIRED": False, "FEEDBACK_ENABLED": True}


@override_settings(**SANDBOX_ON)
class DemoVisitTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.post(reverse("demo_login"))
        user = User.objects.get(pk=self.client.session["_auth_user_id"])
        self.station = Membership.objects.get(user=user).station

    def switch(self, role):
        self.client.post(reverse("demo_switch_role"), {"role": role})

    def test_previous_shift_shows_handovers_answers_and_vehicle_defect(self):
        page = self.client.get(reverse("handover_list"))
        self.assertContains(page, "Von der Vorschicht offen")
        self.assertContains(page, "Mängel aus der Fahrzeugübernahme")
        self.assertContains(page, "Verstanden")
        self.assertContains(page, "Rückfrage")

    def test_checklists_have_a_schedule_in_the_future(self):
        from django.utils import timezone

        due = list(self.station.checklist_schedules.values_list("due_next", flat=True))
        self.assertEqual(len(due), 2)
        self.assertTrue(all(when > timezone.now() for when in due))

    def test_chat_has_a_group_but_no_message_and_says_why(self):
        group = ChatGroup.objects.get(station=self.station)
        self.assertGreaterEqual(group.members.count(), 3)
        self.assertFalse(GroupMessage.objects.filter(group=group).exists())
        self.assertFalse(ChatMessage.objects.filter(station=self.station).exists())
        for name in ("chat", "chat_groups", "private_chat_home"):
            self.assertContains(self.client.get(reverse(name)), "Warum ist der Chat in der Demo leer?")

    def test_every_tour_link_opens_for_every_role(self):
        for role in ("admin", "schicht", "kasse", "mitglied"):
            self.switch(role)
            html = self.client.get(reverse("dashboard")).content.decode()
            tour = html[html.index('id="demo-tour"') :]
            tour = tour[: tour.index("</section>")]
            links = set(re.findall(r'href="(/[^"]*)"', tour))
            self.assertGreaterEqual(len(links), 8)
            for link in links:
                with self.subTest(role=role, link=link):
                    self.assertEqual(self.client.get(link.replace("&amp;", "&")).status_code, 200)

    def test_tour_offers_another_role_when_the_member_wrote_the_handover(self):
        from core.demo_models import DemoSandbox
        from core.demo_sandbox import sandbox_username
        from core.models import HandoverEntry

        self.switch("mitglied")
        self.client.post(
            reverse("handover_create"),
            {"category": "material", "priority": "urgent", "title": "Von Mara", "details": "x"},
        )
        entry = HandoverEntry.objects.get(title="Von Mara")
        sandbox = DemoSandbox.objects.get(station=self.station)
        self.assertEqual(entry.author.username, sandbox_username(sandbox, "mitglied"))
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Los als Schichtleitung")
        self.assertContains(page, "Als Samira (Schichtleitung) die Übergabe öffnen")
        self.assertNotContains(page, "Los als Mitglied")

    def test_service_worker_with_an_old_cookie_keeps_the_new_session(self):
        old = self.client.cookies["rwsth_session"].value
        self.switch("mitglied")
        late = Client()
        late.cookies["rwsth_session"] = old
        response = late.get(reverse("service_worker"))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("rwsth_session", response.cookies)

    def test_member_opens_the_administration_as_admin(self):
        self.switch("mitglied")
        response = self.client.post(
            reverse("demo_switch_role"), {"role": "admin", "next": reverse("administration")}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request["PATH_INFO"], reverse("administration"))

    def test_visitors_cannot_switch_on_modules_that_call_other_servers(self):
        data = {
            "name": self.station.name,
            "chat_enabled": "on",
            "weather_enabled": "on",
            "traffic_enabled": "on",
            "traffic_radius_km": "25",
        }
        response = self.client.post(reverse("station_settings"), data, follow=True)
        self.assertContains(response, "Wetter und Verkehrslage bleiben in der Demo aus")
        self.assertContains(response, "Einstellungen wurden gespeichert")
        self.station.refresh_from_db()
        self.assertFalse(self.station.weather_enabled)
        self.assertFalse(self.station.traffic_enabled)

    def test_account_page_offers_no_password_form(self):
        page = self.client.get(reverse("account_home"))
        self.assertNotContains(page, 'id="passwort"')
        self.assertContains(page, reverse("crypto_setup"))

    def test_push_settings_do_not_exist(self):
        self.assertEqual(self.client.get(reverse("push_settings")).status_code, 404)


class DemoContactTests(TestCase):
    def test_landing_names_operator_contact_and_legal_pages(self):
        with self.settings(**SANDBOX_ON):
            page = self.client.get(reverse("landing"))
            self.assertContains(page, "noch keine Kontaktangaben eingetragen")
            self.assertContains(page, reverse("feedback"))
            SiteProfile.objects.create(
                operator_name="Beispielverein Musterwache", city="Musterstadt", email="kontakt@musterwache.example"
            )
            page = self.client.get(reverse("landing"))
        self.assertContains(page, "Diese Demo betreibt Beispielverein Musterwache.")
        self.assertContains(page, "mailto:kontakt@musterwache.example")
        self.assertContains(page, reverse("legal_notice"))
        self.assertContains(page, reverse("privacy"))

    def test_regular_installation_has_no_demo_contact(self):
        self.assertNotContains(self.client.get(reverse("landing")), "Kontakt zur Demo")

    def test_privacy_page_describes_deletion_and_guesses_no_provider(self):
        with self.settings(**SANDBOX_ON):
            page = self.client.get(reverse("privacy"))
        self.assertContains(page, "In dieser Demo gelten die Fristen aus Abschnitt 3.")
        self.assertNotContains(page, "Hetzner")


class DemoSendsNothingTests(TestCase):
    """Auch mit vollständigen Zugangsdaten in der .env verschickt eine Demo nichts."""

    def _settings(self, **env):
        names = ("EMAIL_BACKEND", "WEB_PUSH_ENABLED", "PUSH_RELAY_URL")
        code = "from django.conf import settings as s; from core.integrations import email_config; "
        code = "import django; django.setup(); " + code
        code += "print(*[repr(getattr(s, n)) for n in %r], repr(email_config() is None), sep='|')" % (names,)
        environment = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings",
            "EMAIL_HOST": "smtp.example.test",
            "WEB_PUSH_ENABLED": "true",
            "PUSH_RELAY_URL": "https://relay.example.test",
            **env,
        }
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, env=environment, check=True, cwd=ROOT
        )
        return result.stdout.strip().splitlines()[-1].split("|")

    def test_both_demo_modes_send_neither_mail_nor_push(self):
        silent = ["'django.core.mail.backends.dummy.EmailBackend'", "False", "''", "True"]
        self.assertEqual(self._settings(DEMO_MODE="true", DEMO_SANDBOX="true"), silent)
        self.assertEqual(self._settings(DEMO_MODE="true", DEMO_SANDBOX="false"), silent)
        self.assertEqual(
            self._settings(DEMO_MODE="false", DEMO_SANDBOX="false"),
            ["'core.mail_backend.IntegrationEmailBackend'", "True", "'https://relay.example.test'", "False"],
        )

    def test_every_sending_service_knows_the_demo_mode(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        for service in ("web", "notify-worker", "push-worker"):
            block = re.search(rf"^  {service}:\n(.*?)(?=^  \S)", compose, re.M | re.S).group(1)
            self.assertIn("DEMO_MODE: ${DEMO_MODE:-false}", block, service)
            self.assertIn("DEMO_SANDBOX: ${DEMO_SANDBOX:-false}", block, service)


@override_settings(DEMO_MODE=True, DEMO_SANDBOX=False)
class SharedDemoTests(TestCase):
    def test_reset_replaces_group_and_schedules(self):
        call_command("load_demo_data", verbosity=0)
        call_command("load_demo_data", "--reset", verbosity=0)
        station = Station.get_default()
        self.assertEqual(ChatGroup.objects.filter(station=station).count(), 1)
        self.assertEqual(station.checklist_schedules.count(), 2)
        self.assertEqual(station.city, "Musterstadt")

    def test_existing_address_is_kept(self):
        Station.objects.filter(pk=Station.get_default().pk).update(city="Beispielort")
        call_command("load_demo_data", verbosity=0)
        self.assertEqual(Station.get_default().city, "Beispielort")
