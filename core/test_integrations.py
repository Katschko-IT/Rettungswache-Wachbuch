"""Anbindungen: Speicher, Auflösung, Versand und die Seite unter Einstellungen."""

from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core import integrations
from core.integration_models import IntegrationConfig
from core.mail_backend import IntegrationEmailBackend
from core.models import AuditEvent, Membership, Station

NO_ENV = {"EMAIL_HOST": "", "HEALTH_ALERT_EMAIL": [], "SIGNAL_NUMBER": "", "DEMO_SANDBOX": False}


def stored_email(**overrides) -> IntegrationConfig:
    config = IntegrationConfig.load()
    config.email_host = "smtp.wache.example"
    config.email_port = 587
    config.email_security = IntegrationConfig.Security.STARTTLS
    config.email_user = "wachbuch"
    config.email_from = "wachbuch@wache.example"
    config.set_email_password("geheim-und-lang")
    for key, value in overrides.items():
        setattr(config, key, value)
    config.save()
    return config


@override_settings(**NO_ENV)
class ResolutionTests(TestCase):
    def test_nothing_configured_means_no_email(self):
        self.assertIsNone(integrations.email_config())
        self.assertFalse(integrations.email_enabled())

    def test_database_values_are_used_without_env(self):
        stored_email()
        config = integrations.email_config()
        self.assertEqual(config.source, "db")
        self.assertEqual((config.host, config.port, config.username), ("smtp.wache.example", 587, "wachbuch"))
        self.assertEqual(config.password, "geheim-und-lang")
        self.assertTrue(config.use_tls)
        self.assertFalse(config.use_ssl)

    def test_port_465_style_security_maps_to_ssl(self):
        stored_email(email_port=465, email_security=IntegrationConfig.Security.SSL)
        config = integrations.email_config()
        self.assertTrue(config.use_ssl)
        self.assertFalse(config.use_tls)

    def test_password_is_stored_encrypted(self):
        stored_email()
        raw = IntegrationConfig.objects.values_list("email_password", flat=True).get()
        self.assertNotIn("geheim-und-lang", raw)
        self.assertTrue(raw.startswith("v1."))

    @override_settings(
        EMAIL_HOST="smtp.env.example",
        EMAIL_PORT=25,
        EMAIL_HOST_USER="env",
        EMAIL_HOST_PASSWORD="p",
        EMAIL_USE_TLS=True,
        EMAIL_USE_SSL=False,
        DEFAULT_FROM_EMAIL="env@example.org",
    )
    def test_env_wins_over_database(self):
        stored_email()
        config = integrations.email_config()
        self.assertEqual(config.source, "env")
        self.assertEqual(config.host, "smtp.env.example")

    @override_settings(DEMO_SANDBOX=True)
    def test_public_demo_never_sends(self):
        stored_email()
        self.assertIsNone(integrations.email_config())

    def test_health_recipients_and_signal_number_fall_back_to_database(self):
        config = IntegrationConfig.load()
        config.health_alert_email = "a@example.org, kaputt, b@example.org"
        config.signal_number = "+4915112345678"
        config.save()
        self.assertEqual(integrations.health_alert_recipients(), ["a@example.org", "b@example.org"])
        self.assertEqual(integrations.signal_number(), "+4915112345678")

    @override_settings(HEALTH_ALERT_EMAIL=["env@example.org"], SIGNAL_NUMBER="+491700000000")
    def test_env_wins_for_health_and_signal(self):
        config = IntegrationConfig.load()
        config.health_alert_email = "a@example.org"
        config.signal_number = "+4915112345678"
        config.save()
        self.assertEqual(integrations.health_alert_recipients(), ["env@example.org"])
        self.assertEqual(integrations.signal_number(), "+491700000000")


@override_settings(**NO_ENV)
class BackendTests(TestCase):
    def test_backend_takes_connection_data_from_database(self):
        stored_email()
        backend = IntegrationEmailBackend()
        self.assertEqual(
            (backend.host, backend.port, backend.username, backend.password),
            ("smtp.wache.example", 587, "wachbuch", "geheim-und-lang"),
        )
        self.assertTrue(backend.use_tls)

    def test_backend_without_configuration_sends_nothing(self):
        backend = IntegrationEmailBackend()
        message = mail.EmailMessage("Betreff", "Text", to=["x@example.org"])
        with mock.patch("smtplib.SMTP") as smtp:
            self.assertEqual(backend.send_messages([message]), 0)
        smtp.assert_not_called()

    def test_backend_uses_stored_sender_for_default_from(self):
        stored_email()
        backend = IntegrationEmailBackend()
        message = mail.EmailMessage("Betreff", "Text", to=["x@example.org"])
        with mock.patch("django.core.mail.backends.smtp.EmailBackend.send_messages", return_value=1) as send:
            backend.send_messages([message])
        self.assertEqual(send.call_args.args[0][0].from_email, "wachbuch@wache.example")


@override_settings(**NO_ENV)
class RotationTests(TestCase):
    def test_key_rotation_keeps_stored_password_readable(self):
        stored_email()
        call_command("rotate_crypto_key", verbosity=0)
        self.assertEqual(integrations.email_config().password, "geheim-und-lang")


@override_settings(**NO_ENV)
class PageTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", city="Nordstadt")
        self.admin = User.objects.create_user("chef", password="x-test-pass-123", email="chef@example.org")
        self.member = User.objects.create_user("nfs", password="x-test-pass-123")
        Membership.objects.create(user=self.admin, station=self.station, role=Membership.Role.ADMIN)
        Membership.objects.create(user=self.member, station=self.station, role=Membership.Role.MEMBER)
        self.url = reverse("integrations")

    def email_post(self, **overrides):
        data = {
            "action": "email",
            "email_host": "smtp.wache.example",
            "email_port": "587",
            "email_security": "starttls",
            "email_user": "wachbuch",
            "email_password": "geheim-und-lang",
            "email_from": "wachbuch@wache.example",
        }
        data.update(overrides)
        return self.client.post(self.url, data)

    def test_only_admins_reach_the_page(self):
        self.client.force_login(self.member)
        self.assertNotEqual(self.client.get(self.url).status_code, 200)
        self.assertNotEqual(self.email_post().status_code, 302)
        self.assertIsNone(integrations.email_config())
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_admin_saves_email_and_audit_has_no_values(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.email_post(), self.url)
        self.assertEqual(integrations.email_config().password, "geheim-und-lang")
        event = AuditEvent.objects.get(action="integration.email_updated")
        self.assertNotIn("geheim", str(event.metadata))
        self.assertNotIn("smtp.wache.example", str(event.metadata))

    def test_password_is_never_rendered(self):
        stored_email()
        self.client.force_login(self.admin)
        page = self.client.get(self.url)
        self.assertNotContains(page, "geheim-und-lang")
        self.assertContains(page, "smtp.wache.example")

    def test_empty_password_keeps_the_stored_one(self):
        stored_email()
        self.client.force_login(self.admin)
        self.email_post(email_password="", email_user="anderer")
        config = integrations.email_config()
        self.assertEqual((config.username, config.password), ("anderer", "geheim-und-lang"))

    def test_host_with_scheme_path_or_odd_port_is_rejected(self):
        self.client.force_login(self.admin)
        for bad in ({"email_host": "http://intern/pfad"}, {"email_host": "10.0.0.1:6379"}, {"email_port": "6379"}):
            with self.subTest(bad=bad):
                self.assertEqual(self.email_post(**bad).status_code, 200)
                self.assertIsNone(integrations.email_config())

    def test_remove_clears_host_and_password(self):
        stored_email()
        self.client.force_login(self.admin)
        self.client.post(self.url, {"action": "email_remove"})
        self.assertIsNone(integrations.email_config())
        self.assertEqual(IntegrationConfig.load().email_password, "")
        self.assertTrue(AuditEvent.objects.filter(action="integration.email_removed").exists())

    @override_settings(EMAIL_HOST="smtp.env.example")
    def test_env_configuration_locks_the_form(self):
        self.client.force_login(self.admin)
        self.email_post()
        self.assertEqual(IntegrationConfig.load().email_host, "")
        self.assertContains(self.client.get(self.url), ".env")

    def test_test_mail_goes_to_own_address(self):
        stored_email()
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {"action": "email_test"}, follow=True)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["chef@example.org"])
        self.assertContains(response, "chef@example.org")
        self.assertTrue(AuditEvent.objects.filter(action="integration.email_tested").exists())

    def test_failed_test_mail_shows_only_the_error_class(self):
        stored_email()
        self.client.force_login(self.admin)
        with mock.patch(
            "core.integration_views.send_test_email", side_effect=ConnectionRefusedError("220 intern.geheim banner")
        ):
            response = self.client.post(self.url, {"action": "email_test"}, follow=True)
        self.assertContains(response, "ConnectionRefusedError")
        self.assertNotContains(response, "intern.geheim")

    def test_test_mail_is_rate_limited(self):
        stored_email()
        self.client.force_login(self.admin)
        for _ in range(8):
            self.client.post(self.url, {"action": "email_test"})
        self.assertLessEqual(len(mail.outbox), 5)

    def test_health_recipients_and_signal_number_are_saved(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"action": "health", "health_alert_email": "a@example.org, b@example.org"})
        self.client.post(self.url, {"action": "signal", "signal_number": "0151 12345678"})
        self.assertEqual(integrations.health_alert_recipients(), ["a@example.org", "b@example.org"])
        self.assertEqual(integrations.signal_number(), "+4915112345678")

    def test_invalid_health_address_is_rejected(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {"action": "health", "health_alert_email": "kein-at-zeichen"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(integrations.health_alert_recipients(), [])

    def test_settings_overview_links_to_the_page(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("station_settings")), self.url)
