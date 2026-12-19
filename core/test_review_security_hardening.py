"""Tests für die Security-Härtung aus dem Repo-Review (PR 1).

Deckt ab:
- Standard-Rate-Limiting auf allen token-geschützten API-Endpunkten sowie
  den öffentlichen Metadaten-Endpunkten (429 + Retry-After).
- Base64-Längenbegrenzung in ``defect_attachments`` vor ``base64.b64decode``.
- ``SECURE_PROXY_SSL_HEADER`` nur aktiv bei ``TRUSTED_PROXY=True``.
- Konsistente ``MFA_ENABLED``-Prüfung bei ``obtain_token`` und ``pairing_exchange``.
- DNS-Prüfung gegen nicht-globale Adressen für DB-konfigurierte SMTP-Hosts.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import socket
import sys
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from core.api.views import generate_api_token
from core.integration_models import IntegrationConfig
from core.mail_backend import IntegrationEmailBackend
from core.models import ApiToken, Membership, RateLimit, Station
from core.terminal import create_pairing
from core.wachalltag_models import Defect


def _auth_header(user: User, label: str = "Review Test") -> dict[str, str]:
    raw, token_hash, prefix = generate_api_token()
    ApiToken.objects.create(
        user=user,
        label=label,
        token_prefix=prefix,
        token_hash=token_hash,
        scopes=[
            "read:me",
            "read:handovers",
            "write:handovers",
            "read:chat",
            "write:chat",
        ],
    )
    return {"HTTP_AUTHORIZATION": f"Token {raw}"}


class ApiDefaultRateLimitTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Rate", slug="rw-rate", city="Teststadt")
        self.user = User.objects.create_user("rateuser", password="password123")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.MEMBER)
        self.auth = _auth_header(self.user)
        self.defect = Defect.objects.create(
            station=self.station,
            title="Defektes Kabel",
            description="Test",
            created_by=self.user,
        )

    def test_previously_unprotected_token_endpoints_enforce_default_rate_limit(self):
        # Chat, SOP und Wachalltag-Endpunkte werden über api_token_required begrenzt.
        endpoints = (
            "/api/v1/chat/",
            "/api/v1/defects/",
            "/api/v1/benachrichtigungen/",
        )
        for path in endpoints:
            with self.subTest(path=path):
                RateLimit.objects.all().delete()
                with mock.patch("core.api.views.consume", return_value=False) as consume_mock:
                    response = self.client.get(path, **self.auth)
                self.assertEqual(response.status_code, 429)
                self.assertIn("Retry-After", response.headers)
                consume_mock.assert_called_once()
                self.assertEqual(consume_mock.call_args.args[0], "default")

    def test_public_metadata_endpoints_enforce_rate_limit(self):
        for name in ("api_v1_root", "api_v1_openapi"):
            with self.subTest(name=name):
                with mock.patch("core.api.views.consume", return_value=False):
                    response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 429)
                self.assertIn("Retry-After", response.headers)

    def test_defect_attachment_rejects_oversized_base64_before_decode(self):
        oversized = "A" * (((5 * 1024 * 1024 + 2) // 3) * 4 + 65)
        payload = json.dumps(
            {
                "filename": "riesig.jpg",
                "content_type": "image/jpeg",
                "data_base64": oversized,
            }
        )
        url = reverse("api_v1_defect_attachments", args=[self.defect.pk])
        with mock.patch.object(base64, "b64decode", side_effect=AssertionError("b64decode must not run")):
            response = self.client.post(url, data=payload, content_type="application/json", **self.auth)
        self.assertEqual(response.status_code, 413)

    def test_defect_attachment_uses_dedicated_rate_limit_bucket(self):
        url = reverse("api_v1_defect_attachments", args=[self.defect.pk])
        with mock.patch("core.api.views.consume", return_value=False) as consume_mock:
            response = self.client.get(url, **self.auth)
        self.assertEqual(response.status_code, 429)
        consume_mock.assert_called_once()
        self.assertEqual(consume_mock.call_args.args[0], "attachments")


class ProxySslHeaderSettingsTests(TestCase):
    def _reload_settings(self, trusted_proxy: str):
        env = {
            "DJANGO_SECRET_KEY": "test-proxy-secret-key",
            "DJANGO_DEBUG": "false",
            "TRUSTED_PROXY": trusted_proxy,
        }
        with mock.patch.dict(os.environ, env, clear=False):
            sys.modules.pop("config.settings", None)
            try:
                return importlib.import_module("config.settings")
            finally:
                # Stelle das reguläre Settings-Modul wieder her.
                sys.modules.pop("config.settings", None)
                importlib.import_module("config.settings")

    def test_secure_proxy_ssl_header_disabled_without_trusted_proxy(self):
        mod = self._reload_settings("false")
        self.assertFalse(mod.TRUSTED_PROXY)
        self.assertIsNone(mod.SECURE_PROXY_SSL_HEADER)

    def test_secure_proxy_ssl_header_enabled_with_trusted_proxy(self):
        mod = self._reload_settings("true")
        self.assertTrue(mod.TRUSTED_PROXY)
        self.assertEqual(mod.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))


class MfaEnabledConsistencyTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW MFA", slug="rw-mfa", city="Teststadt")
        self.user = User.objects.create_user("mfaoff", password="SecurePassword123!")
        self.membership = Membership.objects.create(
            user=self.user, station=self.station, role=Membership.Role.MEMBER
        )

    @override_settings(MFA_ENABLED=False, MFA_REQUIRED=True)
    def test_obtain_token_respects_mfa_enabled_false(self):
        response = self.client.post(
            reverse("api_v1_token"),
            data=json.dumps({"username": "mfaoff", "password": "SecurePassword123!"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])

    @override_settings(MFA_ENABLED=False, MFA_REQUIRED=True, TERMINAL_ENABLED=True)
    def test_pairing_exchange_respects_mfa_enabled_false(self):
        code = create_pairing(self.membership)
        response = self.client.post(
            reverse("api_v1_token_pairing"),
            data=json.dumps({"code": code, "label": "Test-Handy"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])


@override_settings(EMAIL_HOST="", HEALTH_ALERT_EMAIL=[], SIGNAL_NUMBER="", DEMO_SANDBOX=False)
class SmtpSsrfGuardTests(TestCase):
    def _configure_db_smtp(self, host: str = "smtp.wache.example") -> None:
        config = IntegrationConfig.load()
        config.email_host = host
        config.email_port = 587
        config.email_security = IntegrationConfig.Security.STARTTLS
        config.email_user = "wachbuch"
        config.email_from = "wachbuch@wache.example"
        config.set_email_password("geheim-und-lang")
        config.save()

    def test_db_smtp_rejects_non_global_resolved_addresses(self):
        self._configure_db_smtp()
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254"):
            with self.subTest(ip=ip):
                backend = IntegrationEmailBackend()
                fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 587))]
                with (
                    mock.patch("core.mail_backend.socket.getaddrinfo", return_value=fake_addr),
                    mock.patch("smtplib.SMTP") as smtp,
                ):
                    with self.assertRaises(ValueError):
                        backend.open()
                    smtp.assert_not_called()

    def test_db_smtp_allows_global_resolved_address(self):
        self._configure_db_smtp()
        backend = IntegrationEmailBackend()
        fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 587))]
        with (
            mock.patch("core.mail_backend.socket.getaddrinfo", return_value=fake_addr),
            mock.patch("django.core.mail.backends.smtp.EmailBackend.open", return_value=True) as super_open,
        ):
            self.assertTrue(backend.open())
            super_open.assert_called_once()

    @override_settings(EMAIL_HOST="127.0.0.1", EMAIL_PORT=25, EMAIL_USE_TLS=False, EMAIL_USE_SSL=False)
    def test_env_smtp_skips_global_ip_check_for_local_relays(self):
        backend = IntegrationEmailBackend()
        with (
            mock.patch("core.mail_backend.socket.getaddrinfo") as getaddrinfo,
            mock.patch("django.core.mail.backends.smtp.EmailBackend.open", return_value=True) as super_open,
        ):
            self.assertTrue(backend.open())
            getaddrinfo.assert_not_called()
            super_open.assert_called_once()
