"""Geführter Einrichtungsassistent: Schritte, Fortschritt und der Schritt „Anbindungen“."""

from __future__ import annotations

import re

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from core import integrations
from core.integration_models import IntegrationConfig
from core.models import AuditEvent, Station
from core.test_argon_remediation import setup_payload

TOKEN = "WIZARD-STEPS-TEST-CODE"
NO_ENV = {"EMAIL_HOST": "", "DEMO_SANDBOX": False}


def smtp_payload(**overrides):
    data = setup_payload(
        smtp_host="smtp.wache.example",
        smtp_port="587",
        smtp_security="starttls",
        smtp_user="wachbuch",
        smtp_password="geheim-und-lang",
        smtp_from="wachbuch@wache.example",
    )
    data.update(overrides)
    return data


@override_settings(SETUP_BOOTSTRAP_TOKEN=TOKEN, MFA_REQUIRED=False, **NO_ENV)
class WizardStepTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("setup_wizard")
        self.client.post(self.url, {"bootstrap_token": TOKEN})

    def test_page_is_one_form_split_into_steps(self):
        html = self.client.get(self.url).content.decode()
        self.assertEqual(len(re.findall(r"<form[^>]*data-wizard[ >]", html)), 1)
        steps = re.findall(r'<section[^>]*data-wizard-step="([a-z-]+)"', html)
        self.assertEqual(steps, ["station", "services", "admin", "operator", "security", "integrations", "summary"])

    def test_progress_lists_every_step_and_links_to_it(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn("data-wizard-progress", html)
        for key in ("station", "services", "admin", "operator", "security", "integrations", "summary"):
            self.assertIn(f'href="#wizard-{key}"', html)
            self.assertIn(f'id="wizard-{key}"', html)

    def test_works_without_javascript(self):
        html = self.client.get(self.url).content.decode()
        # Ohne JavaScript ist nichts versteckt und der Abschluss-Knopf sendet das Formular.
        self.assertNotRegex(html, r"<section[^>]*data-wizard-step[^>]*\shidden")
        self.assertRegex(html, r'<button[^>]*type="submit"[^>]*data-wizard-submit')
        response = self.client.post(self.url, setup_payload())
        self.assertRedirects(response, reverse("setup_done"), fetch_redirect_response=False)

    def test_summary_never_lists_secrets(self):
        html = self.client.get(self.url).content.decode()
        for name in ("password1", "password2", "smtp_password", "terminal_code"):
            match = re.search(rf'<input[^>]*name="{name}"[^>]*>', html)
            if match:
                self.assertIn("data-wizard-secret", match.group(0), name)

    def test_weather_problem_reopens_the_services_step(self):
        response = self.client.post(reverse("setup_weather_preview"), setup_payload(weather_enabled="on"))
        html = response.content.decode()
        self.assertRegex(html, r'<section[^>]*data-wizard-step="services"[^>]*data-wizard-current')

    def test_weather_check_does_not_need_later_steps(self):
        html = self.client.get(self.url).content.decode()
        button = re.search(r"<button[^>]*setup/wetter/[^>]*>", html).group(0)
        self.assertIn("formnovalidate", button)


@override_settings(SETUP_BOOTSTRAP_TOKEN=TOKEN, MFA_REQUIRED=False, **NO_ENV)
class WizardIntegrationStepTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("setup_wizard")
        self.client.post(self.url, {"bootstrap_token": TOKEN})

    def test_email_from_wizard_is_stored_encrypted_and_audited(self):
        response = self.client.post(self.url, smtp_payload())
        self.assertRedirects(response, reverse("setup_done"), fetch_redirect_response=False)
        config = integrations.email_config()
        self.assertEqual(
            (config.host, config.username, config.password), ("smtp.wache.example", "wachbuch", "geheim-und-lang")
        )
        self.assertNotIn("geheim", IntegrationConfig.load().email_password)
        event = AuditEvent.objects.get(action="integration.email_updated")
        self.assertEqual(event.metadata.get("via"), "setup")
        self.assertNotIn("geheim", str(event.metadata))

    def test_without_smtp_fields_nothing_is_stored(self):
        self.client.post(self.url, setup_payload())
        self.assertIsNone(integrations.email_config())
        self.assertFalse(IntegrationConfig.objects.exists())

    def test_invalid_smtp_host_stops_the_setup(self):
        response = self.client.post(self.url, smtp_payload(smtp_host="http://intern/pfad"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Station.objects.filter(name="Rettungswache Teststadt").exists())
        self.assertContains(response, "smtp.example.org")

    def test_password_is_not_echoed_after_an_error(self):
        response = self.client.post(self.url, smtp_payload(smtp_host="kaputt"))
        self.assertNotContains(response, "geheim-und-lang")

    @override_settings(EMAIL_HOST="smtp.env.example")
    def test_env_configuration_hides_the_fields(self):
        html = self.client.get(self.url).content.decode()
        self.assertNotIn('name="smtp_host"', html)
        self.assertIn(".env", html)
        self.client.post(self.url, smtp_payload())
        self.assertFalse(IntegrationConfig.objects.exists())

    def test_done_page_mentions_test_mail_when_email_was_set(self):
        self.client.post(self.url, smtp_payload())
        self.assertContains(self.client.get(reverse("setup_done")), "Test-E-Mail")
