"""Passkeys mit echten Antworten eines Software-Schlüssels: Besitz, Nutzerprüfung, Zurücksetzen."""

from __future__ import annotations

import hashlib
import json
import struct

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from webauthn.helpers import bytes_to_base64url

from core.models import AuditEvent, Membership, Station, TotpDevice, WebAuthnCredential

PASSWORD = "ein-langes-Passwort-42"
UP, UV, AT = 0x01, 0x04, 0x40


class SoftwareKey:
    """Kleiner ES256-Schlüssel (Attestation „none“) mit frei wählbarer Kennung."""

    def __init__(self, credential_id: bytes):
        self.credential_id = credential_id
        self.private_key = ec.generate_private_key(ec.SECP256R1())

    def _client_data(self, kind, challenge):
        return json.dumps({"type": kind, "challenge": challenge, "origin": "http://testserver"}).encode()

    def _credential(self, response):
        raw_id = bytes_to_base64url(self.credential_id)
        return {"id": raw_id, "rawId": raw_id, "type": "public-key", "response": response}

    def register(self, challenge):
        point = self.private_key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: point.x.to_bytes(32, "big"), -3: point.y.to_bytes(32, "big")})
        auth_data = (
            hashlib.sha256(b"testserver").digest()
            + struct.pack(">BI", UP | AT, 0)
            + bytes(16)
            + struct.pack(">H", len(self.credential_id))
            + self.credential_id
            + cose
        )
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return self._credential(
            {
                "clientDataJSON": bytes_to_base64url(self._client_data("webauthn.create", challenge)),
                "attestationObject": bytes_to_base64url(attestation),
            }
        )

    def authenticate(self, challenge, *, user_verified):
        auth_data = hashlib.sha256(b"testserver").digest() + struct.pack(">BI", UP | (UV if user_verified else 0), 0)
        client_data = self._client_data("webauthn.get", challenge)
        signature = self.private_key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        return self._credential(
            {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(auth_data),
                "signature": bytes_to_base64url(signature),
                "userHandle": None,
            }
        )


@override_settings(
    WEBAUTHN_ENABLED=True, WEBAUTHN_RP_ID="testserver", WEBAUTHN_ORIGIN="http://testserver", MFA_ENABLED=True
)
class PasskeySecurityTests(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Schlüssel", slug="wache-schluessel")
        self.admin = self._member("chefin", Membership.Role.ADMIN)
        self.member = self._member("mitglied", Membership.Role.MEMBER)

    def _member(self, name, role):
        user = User.objects.create_user(name, password=PASSWORD)
        Membership.objects.create(user=user, station=self.station, role=role)
        return user

    def _logged_in(self, user):
        client = Client()
        client.post(reverse("login"), {"username": user.username, "password": PASSWORD})
        self.assertEqual(client.session["_auth_user_id"], str(user.pk))
        return client

    def _post(self, client, url_name, credential):
        return client.post(
            reverse(url_name), data=json.dumps({"credential": credential}), content_type="application/json"
        )

    def _register(self, client, key):
        options = client.get(reverse("passkey_register_options")).json()
        return self._post(client, "passkey_register_verify", key.register(options["challenge"]))

    def _password_step(self):
        client = Client()
        response = client.post(reverse("login"), {"username": self.admin.username, "password": PASSWORD})
        self.assertRedirects(response, reverse("mfa_verify"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", client.session)
        return client

    # --- SEC-1: Kennung gehört dem ersten Konto ------------------------------

    def test_foreign_credential_id_is_refused_and_second_factor_stays(self):
        self.assertEqual(self._register(self._logged_in(self.admin), SoftwareKey(b"a" * 32)).status_code, 200)
        before = WebAuthnCredential.objects.values().get()

        response = self._register(self._logged_in(self.member), SoftwareKey(b"a" * 32))

        self.assertEqual(response.status_code, 409)
        self.assertEqual(WebAuthnCredential.objects.values().get(), before)
        self._password_step()

    def test_registered_credential_id_is_refused_on_the_own_account(self):
        client = self._logged_in(self.admin)
        self.assertEqual(self._register(client, SoftwareKey(b"a" * 32)).status_code, 200)
        before = WebAuthnCredential.objects.values().get()

        self.assertEqual(self._register(client, SoftwareKey(b"a" * 32)).status_code, 409)
        self.assertEqual(WebAuthnCredential.objects.values().get(), before)
        self.assertEqual(self._register(client, SoftwareKey(b"b" * 32)).status_code, 200)

    # --- SEC-3: Anmeldung ohne Passwort braucht PIN oder Biometrie -----------

    def test_passwordless_login_requires_user_verification(self):
        key = SoftwareKey(b"a" * 32)
        self._register(self._logged_in(self.admin), key)
        client = Client()
        options = client.get(reverse("passkey_login_options")).json()
        self.assertEqual(options["userVerification"], "required")

        refused = self._post(
            client, "passkey_login_verify", key.authenticate(options["challenge"], user_verified=False)
        )
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Passwort", refused.json()["error"])
        self.assertNotIn("_auth_user_id", client.session)

        accepted = self._post(
            client, "passkey_login_verify", key.authenticate(options["challenge"], user_verified=True)
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(client.session["_auth_user_id"], str(self.admin.pk))

    def test_second_factor_after_password_works_without_user_verification(self):
        key = SoftwareKey(b"a" * 32)
        self._register(self._logged_in(self.admin), key)
        client = self._password_step()
        options = client.get(reverse("passkey_mfa_options")).json()
        self.assertEqual(options["userVerification"], "preferred")

        response = self._post(client, "passkey_mfa_verify", key.authenticate(options["challenge"], user_verified=False))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(client.session["_auth_user_id"], str(self.admin.pk))

    # --- SEC-2: Zurücksetzen durch die Administration ------------------------

    def _reset(self):
        client = self._logged_in(self.admin)
        pk = self.member.station_memberships.get().pk
        page = client.get(reverse("membership_update", args=[pk]))
        response = client.post(reverse("membership_mfa_reset", args=[pk]), follow=True)
        return page, response

    def test_admin_reset_removes_a_passkey_without_totp(self):
        WebAuthnCredential.objects.create(user=self.member, credential_id="verloren", public_key="pk")
        page, response = self._reset()
        self.assertContains(page, "Zwei-Faktor zurücksetzen")
        self.assertContains(response, "Zwei-Faktor-Anmeldung wurde zurückgesetzt.")
        self.assertFalse(WebAuthnCredential.objects.exists())
        self.assertEqual(AuditEvent.objects.get(action="mfa.reset").metadata, {"fields": ["webauthn"]})

    def test_admin_reset_removes_totp_and_passkeys_of_this_person_only(self):
        TotpDevice.objects.create(user=self.member, secret="x", is_confirmed=True)
        WebAuthnCredential.objects.create(user=self.member, credential_id="verloren", public_key="pk")
        other = WebAuthnCredential.objects.create(
            user=self._member("andere", Membership.Role.MEMBER), credential_id="bleibt", public_key="pk"
        )
        self._reset()
        self.assertFalse(TotpDevice.objects.exists())
        self.assertEqual(WebAuthnCredential.objects.get(), other)
        self.assertEqual(AuditEvent.objects.get(action="mfa.reset").metadata, {"fields": ["totp", "webauthn"]})

    def test_admin_reset_needs_a_fresh_login(self):
        WebAuthnCredential.objects.create(user=self.member, credential_id="bleibt", public_key="pk")
        client = self._logged_in(self.admin)
        session = client.session
        session["auth_time"] -= 3600
        session.save()
        response = client.post(
            reverse("membership_mfa_reset", args=[self.member.station_memberships.get().pk]), follow=True
        )
        self.assertContains(response, "Zur Sicherheit bitte erneut anmelden")
        self.assertTrue(WebAuthnCredential.objects.exists())

    def test_admin_reset_without_factor_says_so(self):
        page, response = self._reset()
        self.assertNotContains(page, "Zwei-Faktor zurücksetzen")
        self.assertContains(response, "Für diese Person ist kein zweiter Faktor eingerichtet.")
        self.assertFalse(AuditEvent.objects.filter(action="mfa.reset").exists())
