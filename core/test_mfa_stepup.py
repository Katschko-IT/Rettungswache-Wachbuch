"""Zweiter Faktor: Schutz vor Überschreiben, erneute Anmeldung, Versuchsgrenze.

Hintergrund: Ein bestätigter TOTP-Faktor ließ sich mit einem einzelnen POST
ersetzen, das Abschalten und Passkey-Änderungen verlangten keine frische
Anmeldung, und die Code-Prüfung beim Login zählte Fehlversuche nur in der
Sitzung.
"""

from __future__ import annotations

from unittest.mock import patch

import pyotp
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import account_views, webauthn_auth
from core.auth_session import SESSION_KEY_AUTH_TIME
from core.crypto_at_rest import encrypt_secret
from core.models import AuditEvent, Membership, Station, TotpDevice, WebAuthnCredential


class MfaBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", city="Nordstadt")
        self.user = User.objects.create_user("nfs", password="x-test-pass-123")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.MEMBER)
        self.secret = pyotp.random_base32()
        self.device = TotpDevice.objects.create(
            user=self.user,
            secret=encrypt_secret(self.secret),
            is_confirmed=True,
            confirmed_at=timezone.now(),
        )

    def make_session_stale(self):
        session = self.client.session
        session[SESSION_KEY_AUTH_TIME] = int(timezone.now().timestamp()) - 3600
        session.save()

    def passkey(self):
        return WebAuthnCredential.objects.create(
            user=self.user,
            credential_id="cred-1",
            public_key="pk",
            device_name="Diensthandy",
        )


class ConfirmedTotpIsNotReplacedTests(MfaBase):
    def test_post_to_setup_keeps_confirmed_secret(self):
        self.client.force_login(self.user)
        before = self.device.secret

        response = self.client.post(reverse("mfa_setup"), {"token": "000000"})

        self.device.refresh_from_db()
        self.assertEqual(self.device.secret, before)
        self.assertTrue(self.device.is_confirmed)
        self.assertRedirects(response, reverse("mfa_setup"), fetch_redirect_response=False)

    def test_first_setup_writes_audit_event(self):
        self.device.delete()
        self.client.force_login(self.user)
        page = self.client.get(reverse("mfa_setup"))
        code = pyotp.TOTP(page.context["secret"]).now()

        self.client.post(reverse("mfa_setup"), {"token": code})

        self.assertTrue(TotpDevice.objects.get(user=self.user).is_confirmed)
        self.assertTrue(AuditEvent.objects.filter(action="mfa.totp_confirmed", actor=self.user).exists())


@override_settings(WEBAUTHN_ENABLED=True, WEBAUTHN_RP_ID="testserver", WEBAUTHN_ORIGIN="http://testserver")
class StepUpTests(MfaBase):
    def test_disable_with_stale_login_keeps_factor_and_asks_for_login(self):
        self.client.force_login(self.user)
        self.make_session_stale()

        response = self.client.post(reverse("mfa_disable"))

        self.assertTrue(TotpDevice.objects.filter(user=self.user).exists())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("login")))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_disable_with_fresh_login_removes_factor_and_writes_audit(self):
        self.client.force_login(self.user)

        self.client.post(reverse("mfa_disable"))

        self.assertFalse(TotpDevice.objects.filter(user=self.user).exists())
        self.assertTrue(AuditEvent.objects.filter(action="mfa.disabled", actor=self.user).exists())

    def test_passkey_delete_with_stale_login_keeps_passkey(self):
        credential = self.passkey()
        self.client.force_login(self.user)
        self.make_session_stale()

        self.client.post(reverse("passkey_delete", args=[credential.pk]))

        self.assertTrue(WebAuthnCredential.objects.filter(pk=credential.pk).exists())

    def test_passkey_delete_with_fresh_login_writes_audit(self):
        credential = self.passkey()
        self.client.force_login(self.user)

        self.client.post(reverse("passkey_delete", args=[credential.pk]))

        self.assertFalse(WebAuthnCredential.objects.filter(pk=credential.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action="webauthn.deleted", actor=self.user).exists())

    def test_passkey_registration_with_stale_login_is_refused(self):
        self.client.force_login(self.user)
        self.make_session_stale()

        options = self.client.get(reverse("passkey_register_options"))
        verify = self.client.post(
            reverse("passkey_register_verify"),
            data="{}",
            content_type="application/json",
        )

        self.assertEqual(options.status_code, 403)
        self.assertEqual(verify.status_code, 403)
        self.assertNotIn("webauthn_register_challenge", self.client.session)

    def test_adding_totp_next_to_passkey_with_stale_login_is_refused(self):
        self.device.delete()
        self.passkey()
        self.client.force_login(self.user)
        self.make_session_stale()

        response = self.client.post(reverse("mfa_setup"), {"token": "000000"})

        self.assertFalse(TotpDevice.objects.filter(user=self.user).exists())
        self.assertTrue(response.url.startswith(reverse("login")))


@override_settings(
    MFA_REQUIRED=True, WEBAUTHN_ENABLED=True, WEBAUTHN_RP_ID="testserver", WEBAUTHN_ORIGIN="http://testserver"
)
class FactorChangeTransactionTests(TransactionTestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Transaktion", slug="rw-transaktion")
        self.user = User.objects.create_user("transaktion", password="x-test-pass-123")
        Membership.objects.create(user=self.user, station=self.station, role=Membership.Role.MEMBER)
        self.client.force_login(self.user)

    def test_passkey_delete_prueft_innerhalb_der_transaktion(self):
        keep = WebAuthnCredential.objects.create(user=self.user, credential_id="bleibt", public_key="pk")
        remove = WebAuthnCredential.objects.create(user=self.user, credential_id="weg", public_key="pk")
        states = []
        original = account_views.user_has_totp

        def checked(user):
            states.append(connection.in_atomic_block)
            return original(user)

        with patch.object(account_views, "user_has_totp", side_effect=checked):
            response = self.client.post(reverse("passkey_delete", args=[remove.pk]))

        self.assertRedirects(response, reverse("mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(states, [True])
        self.assertEqual(list(WebAuthnCredential.objects.values_list("pk", flat=True)), [keep.pk])
        self.assertTrue(AuditEvent.objects.filter(action="webauthn.deleted", actor=self.user).exists())

    def test_mfa_disable_prueft_innerhalb_der_transaktion(self):
        TotpDevice.objects.create(
            user=self.user,
            secret=encrypt_secret("JBSWY3DPEHPK3PXP"),
            is_confirmed=True,
            confirmed_at=timezone.now(),
        )
        WebAuthnCredential.objects.create(user=self.user, credential_id="bleibt", public_key="pk")
        states = []
        original = webauthn_auth.user_has_passkey

        def checked(user):
            states.append(connection.in_atomic_block)
            return original(user)

        with patch.object(webauthn_auth, "user_has_passkey", side_effect=checked):
            response = self.client.post(reverse("mfa_disable"), {"factor": "totp"})

        self.assertRedirects(response, reverse("mfa_setup"), fetch_redirect_response=False)
        self.assertEqual(states, [True])
        self.assertFalse(TotpDevice.objects.filter(user=self.user).exists())
        self.assertTrue(WebAuthnCredential.objects.filter(user=self.user).exists())
        self.assertTrue(AuditEvent.objects.filter(action="mfa.totp_removed", actor=self.user).exists())


class LoginTotpLimitTests(MfaBase):
    def pending_client(self):
        client = Client()
        session = client.session
        session["mfa_pending_user_id"] = self.user.pk
        session.save()
        return client

    def test_code_cannot_be_used_twice(self):
        code = pyotp.TOTP(self.secret).now()

        first = self.pending_client().post(reverse("mfa_verify"), {"token": code})
        second_client = self.pending_client()
        second = second_client.post(reverse("mfa_verify"), {"token": code})

        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 200)
        self.assertNotIn("_auth_user_id", second_client.session)

    def test_failed_attempts_are_counted_across_sessions(self):
        for _ in range(10):
            self.pending_client().post(reverse("mfa_verify"), {"token": "000000"})

        client = self.pending_client()
        response = client.post(reverse("mfa_verify"), {"token": pyotp.TOTP(self.secret).now()})

        self.assertNotIn("_auth_user_id", client.session)
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
