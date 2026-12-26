"""Chat-Schlüssel ändern und ersetzen, Meldungen darüber und kein Klartext auf dem Weg (ADR-0004)."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .auth_session import SESSION_KEY_AUTH_TIME
from .chat_identity import PUSH_BODY, PUSH_TITLE, IdentityError, save_identity
from .models import (
    ApiToken,
    AuditEvent,
    ChatGroupMember,
    ChatMessage,
    GroupMessage,
    PrivateConversation,
    PrivateMessage,
    PushOutbox,
    SecureMail,
    TotpDevice,
    UserCryptoIdentity,
)
from .notification_models import MobilePushDevice, UserNotification
from .password_reset import _handle
from .password_reset_models import AccountMail
from .test_chat_api import make_envelope
from .test_chat_web import WebChatBase

ROOT = Path(settings.BASE_DIR)
NEW_JWK = {
    "kty": "EC",
    "crv": "P-256",
    "x": "axfR8uEsQkf4vOblY6RA8ncDfYEt6zOg9KE5RdiYwpY",
    "y": "T-NC4v4af5uO5-tKfA-eFivOM1drMV7Oy7ZAaDe_UfU",
}
OLD_JWK = {
    "kty": "EC",
    "crv": "P-256",
    "x": "AZQtv9vAQ-cNiNrOIXNMnoltPWutBNOBKBaT-vVGU1M",
    "y": "X-eE4z_DhcDRcTARZ7-_DM0KtrG4dnc3M9lFEJAJFa0",
}
PASSWORD = "login-passwort-1"  # noqa: S105


def bundle(jwk, **extra):
    return {
        "public_jwk": jwk,
        "wrapped_private_jwk": "NEUERUMSCHLAG" * 4,
        "kdf_salt": "c2FsdHNhbHRzYWx0",
        "kdf_iterations": 600_000,
        "replace": True,
        **extra,
    }


class KeyChangeTests(WebChatBase):
    def setUp(self):
        super().setUp()
        self.mara.set_password(PASSWORD)
        self.mara.email = "mara@example.org"
        self.mara.save()
        self.url = reverse("crypto_setup")
        self.api = reverse("api_v1_chat_identity")
        self.old_jwk = OLD_JWK
        UserCryptoIdentity.objects.filter(user=self.mara).update(public_jwk=OLD_JWK)

    def post(self, body, client=None):
        return (client or self.web(self.mara)).post(self.url, json.dumps(body), content_type="application/json")

    def old_session(self):
        client = self.web(self.mara)
        session = client.session
        session[SESSION_KEY_AUTH_TIME] -= 16 * 60
        session.save()
        return client

    def key(self):
        return UserCryptoIdentity.objects.get(user=self.mara).public_jwk

    def test_replacing_tells_the_account_and_every_contact(self):
        MobilePushDevice.objects.create(user=self.timo, station=self.station, platform="ios", token="t")
        with override_settings(PUSH_RELAY_URL="https://relay.example.org"):
            self.assertEqual(self.post(bundle(NEW_JWK)).status_code, 200)
        self.assertEqual(self.key(), NEW_JWK)
        notes = UserNotification.objects.filter(kind="chat_security")
        self.assertEqual({note.user for note in notes}, {self.mara, self.alex, self.timo})
        self.assertIn("Mara", notes.get(user=self.timo).body)
        self.assertIn("Warst du das nicht?", notes.get(user=self.mara).body)
        # Auf dem Sperrbildschirm steht kein Name.
        self.assertEqual(
            [(row.payload["title"], row.payload["body"]) for row in PushOutbox.objects.all()],
            [(PUSH_TITLE, PUSH_BODY)],
        )
        self.assertEqual(AuditEvent.objects.filter(action="crypto.keys_replaced").count(), 1)

    def test_every_replacement_is_a_new_notice(self):
        self.post(bundle(NEW_JWK))
        self.post(bundle(self.old_jwk))
        self.assertEqual(UserNotification.objects.filter(user=self.timo, kind="chat_security").count(), 2)

    @override_settings(EMAIL_ENABLED=True)
    def test_owner_gets_a_mail_without_name_or_key(self):
        AccountMail.objects.create(kind=AccountMail.Kind.CHAT_KEY_REPLACED, user=self.mara, address=self.mara.email)
        from django.core import mail

        _handle(AccountMail.objects.get(), first=True)
        self.assertEqual(mail.outbox[0].to, ["mara@example.org"])
        self.assertNotIn("Mara", mail.outbox[0].body)
        self.assertNotIn(NEW_JWK["x"], mail.outbox[0].body)

    def test_new_passphrase_keeps_the_key_and_stays_quiet(self):
        self.assertEqual(self.post(bundle(self.old_jwk, rewrap=True)).status_code, 200)
        self.assertEqual(self.key(), self.old_jwk)
        self.assertFalse(UserNotification.objects.filter(kind="chat_security").exists())
        self.assertFalse(AuditEvent.objects.filter(action="crypto.keys_replaced").exists())

    def test_changing_the_passphrase_never_swaps_the_key(self):
        response = self.post(bundle(NEW_JWK, rewrap=True))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.key(), self.old_jwk)

    def test_a_key_changed_meanwhile_on_another_device_survives(self):
        """Alter Umschlag oder erster Schlüssel darf den gerade gespeicherten nicht still überschreiben."""
        rows = UserCryptoIdentity.objects.filter(user=self.mara)

        def other_device(_replaced):
            rows.update(public_jwk=NEW_JWK, wrapped_private_jwk="ANDERESGERAET" * 4)

        with self.assertRaises(IdentityError):
            save_identity(
                self.mara,
                self.station,
                bundle(OLD_JWK, rewrap=True),
                default_iterations=600_000,
                allow_change=other_device,
            )
        self.assertEqual((self.key(), rows.get().wrapped_private_jwk), (NEW_JWK, "ANDERESGERAET" * 4))
        # Erster Schlüssel auf zwei Geräten: Beim Prüfen gab es noch keinen.
        first = UserCryptoIdentity.objects.filter
        answers = [first(pk=0), first(user=self.mara)]
        with (
            patch.object(UserCryptoIdentity.objects, "filter", side_effect=answers),
            self.assertRaises(IdentityError),
        ):
            save_identity(
                self.mara,
                self.station,
                bundle(OLD_JWK),
                default_iterations=600_000,
                allow_change=lambda _replaced: None,
            )
        self.assertEqual(self.key(), NEW_JWK)

    def test_an_old_session_cannot_change_anything(self):
        for body in (bundle(NEW_JWK), bundle(self.old_jwk, rewrap=True)):
            self.assertEqual(self.post(body, self.old_session()).status_code, 403)
        self.assertEqual(self.key(), self.old_jwk)
        self.assertNotIn("NEUER", UserCryptoIdentity.objects.get(user=self.mara).wrapped_private_jwk)

    def test_old_session_is_sent_to_the_login_and_back(self):
        client = self.old_session()
        self.assertEqual(client.get(self.url).status_code, 200)
        response = client.get(self.url, {"aendern": "1"})
        self.assertRedirects(
            response, f"{reverse('login')}?next={self.url}%3Faendern%3D1", fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", client.session)

    def test_first_key_needs_no_fresh_login(self):
        UserCryptoIdentity.objects.filter(user=self.mara).delete()
        self.assertEqual(self.post(bundle(NEW_JWK, replace=False), self.old_session()).status_code, 200)

    def test_api_token_alone_cannot_replace_the_key(self):
        raw = self._token(self.mara)
        for extra in ({}, {"current_password": "falsch"}, {"current_password": 7}):
            self.assertEqual(self._post_json(self.api, raw, bundle(NEW_JWK, **extra)).status_code, 403)
        self.assertEqual(self.key(), self.old_jwk)
        body = bundle(NEW_JWK, current_password=PASSWORD)
        self.assertEqual(self._post_json(self.api, raw, body).status_code, 200)
        self.assertEqual(self.key(), NEW_JWK)
        self.assertTrue(UserNotification.objects.filter(user=self.timo, kind="chat_security").exists())

    def test_api_refuses_replacing_with_a_second_factor(self):
        raw = self._token(self.mara)
        TotpDevice.objects.create(user=self.mara, secret="x", is_confirmed=True)
        body = bundle(NEW_JWK, current_password=PASSWORD)
        self.assertEqual(self._post_json(self.api, raw, body).status_code, 403)
        self.assertEqual(self.key(), self.old_jwk)

    def test_api_old_token_needs_the_password_for_a_new_passphrase(self):
        raw = self._token(self.mara)
        self.assertEqual(self._post_json(self.api, raw, bundle(self.old_jwk, rewrap=True)).status_code, 200)
        ApiToken.objects.filter(user=self.mara).update(created_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(self._post_json(self.api, raw, bundle(self.old_jwk, rewrap=True)).status_code, 403)
        body = bundle(self.old_jwk, rewrap=True, current_password=PASSWORD)
        self.assertEqual(self._post_json(self.api, raw, body).status_code, 200)

    # --- Argon2id (ADR-0006) ---

    ARGON = {"kdf": "argon2id-m65536-t3-p4", "kdf_salt": "BwcHBwcHBwcHBwcHBwcHBw", "kdf_iterations": 3}

    def row(self):
        return UserCryptoIdentity.objects.get(user=self.mara)

    def upgrade(self, jwk=OLD_JWK, **extra):
        return bundle(jwk, **{"rewrap": True, "expected_salt": self.row().kdf_salt, **self.ARGON, **extra})

    def test_unlocking_long_after_the_login_moves_to_argon2id_once(self):
        """Web und App: ohne frische Anmeldung, aber nur von PBKDF2 zu Argon2id um denselben Schlüssel."""
        raw = self._token(self.mara)
        ApiToken.objects.filter(user=self.mara).update(created_at=timezone.now() - timedelta(days=9))
        senders = {
            "web": lambda body: self.post(body, self.old_session()),
            "api": lambda body: self._post_json(self.api, raw, body),
        }
        for name, send in senders.items():
            with self.subTest(name):
                UserCryptoIdentity.objects.filter(user=self.mara).update(
                    kdf="pbkdf2-sha256", kdf_salt="c2FsdHNhbHRzYWx0", kdf_iterations=600_000
                )
                self.assertEqual(send(self.upgrade()).status_code, 200)
                row = self.row()
                self.assertEqual(
                    (row.kdf, row.kdf_salt, row.kdf_iterations, row.public_jwk), (*self.ARGON.values(), OLD_JWK)
                )
                # Ab jetzt gilt wieder die Regel für „Passphrase ändern“.
                self.assertEqual(send(self.upgrade()).status_code, 403)
        self.assertFalse(UserNotification.objects.filter(kind="chat_security").exists())
        self.assertFalse(AuditEvent.objects.filter(action="crypto.keys_replaced").exists())
        event = AuditEvent.objects.filter(action="crypto.keys_upserted").first()
        self.assertEqual(event.metadata["fields"], ["wrapped_private_jwk"])

    def test_the_quiet_way_cannot_be_used_for_anything_else(self):
        client = self.old_session()
        without_salt = self.upgrade()
        del without_salt["expected_salt"]
        cases = {
            "anderer Schlüssel": (self.upgrade(NEW_JWK, rewrap=False), 403),
            "anderer Schlüssel als Umstellung": (self.upgrade(NEW_JWK), 400),
            "ohne Salt": (without_salt, 403),
            "ohne rewrap": (self.upgrade(rewrap=False), 403),
            "neue Passphrase im Web": (self.upgrade(passphrase_changed=True), 403),
            "wieder PBKDF2": (bundle(OLD_JWK, rewrap=True, expected_salt=self.row().kdf_salt), 403),
        }
        before = self.row()
        for name, (body, status) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.post(body, client).status_code, status)
        self.assertEqual((self.row().public_jwk, self.row().updated_at), (before.public_jwk, before.updated_at))

    def test_changing_the_passphrase_in_the_app_checks_the_login_password(self):
        """Auch wenn der Umschlag noch PBKDF2 ist und die Änderung zugleich auf Argon2id umstellt."""
        raw = self._token(self.mara)
        ApiToken.objects.filter(user=self.mara).update(created_at=timezone.now() - timedelta(days=9))
        before = self.row().wrapped_private_jwk
        for password in ("voellig-falsch", "", None):
            with self.subTest(password):
                response = self._post_json(self.api, raw, self.upgrade(current_password=password))
                self.assertEqual(response.status_code, 403)
        self.assertEqual((self.row().kdf, self.row().wrapped_private_jwk), ("pbkdf2-sha256", before))
        self.assertEqual(self._post_json(self.api, raw, self.upgrade(current_password=PASSWORD)).status_code, 200)
        self.assertEqual(self.row().kdf, self.ARGON["kdf"])

    def test_a_passphrase_changed_meanwhile_is_never_overwritten(self):
        raw = self._token(self.mara)
        before = self.row().wrapped_private_jwk
        for salt in ("YW5kZXJlcyBzYWx0IQ", None, 7):
            body = self.upgrade(expected_salt=salt)
            self.assertEqual(self.post(body).status_code, 409)
            self.assertEqual(self._post_json(self.api, raw, body).status_code, 409)
        self.assertEqual(self.row().wrapped_private_jwk, before)
        # Auch unter der Sperre: Das andere Gerät ist zwischen Prüfung und Speichern fertig geworden.
        rows = UserCryptoIdentity.objects.filter(user=self.mara)
        with self.assertRaises(IdentityError) as caught:
            save_identity(
                self.mara,
                self.station,
                bundle(OLD_JWK, rewrap=True, expected_salt=self.row().kdf_salt),
                default_iterations=600_000,
                allow_change=lambda _replaced: rows.update(kdf_salt="bmV1ZXMgc2FsdCBuZXU"),
            )
        self.assertEqual(caught.exception.reason, "conflict")
        self.assertEqual(self.row().wrapped_private_jwk, before)

    def test_argon2id_never_goes_back(self):
        self.assertEqual(self.post(self.upgrade()).status_code, 200)
        raw = self._token(self.mara)
        for jwk, extra in ((OLD_JWK, {"rewrap": True}), (NEW_JWK, {"current_password": PASSWORD})):
            body = bundle(jwk, **extra)
            self.assertEqual(self.post(body).status_code, 409)
            response = self._post_json(self.api, raw, body)
            self.assertEqual(response.status_code, 409)
            self.assertIn("App aktualisieren", response.content.decode())
        self.assertEqual((self.row().kdf, self.key()), (self.ARGON["kdf"], OLD_JWK))

    def test_key_fields_refuse_nul_and_half_surrogates(self):
        raw = self._token(self.mara)
        for field, value in (
            ("wrapped_private_jwk", "A" * 39 + "\0"),
            ("wrapped_private_jwk", "\ud800" + "A" * 39),
            ("kdf_salt", "c2FsdHNhbHRzYWx0\0"),
            ("kdf_salt", "c2FsdHNhbHRzYWx0\ud800"),
        ):
            with self.subTest(field=field, value=value):
                body = bundle(self.old_jwk, rewrap=True, **{field: value})
                self.assertEqual(self.post(body).status_code, 400)
                self.assertEqual(self._post_json(self.api, raw, body).status_code, 422)
        row = self.row()
        self.assertEqual((row.wrapped_private_jwk, row.kdf_salt), ("AAAA.BBBB", "c2FsdHNhbHRzYWx0"))

    def test_only_two_methods_with_fixed_values(self):
        raw = self._token(self.mara)
        for patch_ in (
            {"kdf": "argon2id"},
            {"kdf": "argon2id-m65536-t3-p1"},
            {"kdf": None},
            {"kdf": ["pbkdf2-sha256"]},
            {"kdf_iterations": 600_000},
            {"kdf_iterations": "3"},
            {"kdf_iterations": None},
            {"kdf_salt": "BwcHBwcHBwcHBwcHBwcH"},
            {"kdf_salt": "ä" * 22},
        ):
            with self.subTest(patch_):
                body = self.upgrade(**patch_)
                self.assertEqual(self.post(body).status_code, 400)
                self.assertEqual(self._post_json(self.api, raw, body).status_code, 422)
        self.assertEqual(self.row().kdf, "pbkdf2-sha256")

    def test_old_app_is_told_to_update(self):
        raw = self._token(self.mara)
        old = self.client.get(self.api, **self._auth(raw)).json()
        self.assertEqual((old["kdf"], old["kdf_new"]), ("pbkdf2-sha256", self.ARGON["kdf"]))
        self.post(self.upgrade())
        response = self.client.get(self.api, **self._auth(raw))
        self.assertEqual(response.status_code, 409)
        self.assertIn("Bitte die App aktualisieren", response.content.decode())
        self.assertNotIn("wrapped_private_jwk", response.content.decode())
        new = self.client.get(self.api, {"kdf": "argon2id"}, **self._auth(raw)).json()
        self.assertEqual((new["kdf"], new["kdf_new"]), (self.ARGON["kdf"], self.ARGON["kdf"]))
        UserCryptoIdentity.objects.filter(user=self.mara).delete()
        none = self.client.get(self.api, **self._auth(raw)).json()
        self.assertEqual((none["configured"], none["kdf"], none["kdf_new"]), (False, None, self.ARGON["kdf"]))

    def test_web_waits_for_the_app_while_a_token_is_valid(self):
        client = self.web(self.mara)
        ask = lambda: client.get(reverse("crypto_bundle")).json()["kdf_new"]  # noqa: E731
        argon, tokens = self.ARGON["kdf"], ApiToken.objects.filter(user=self.mara)
        self.assertEqual(ask(), argon)
        self._token(self.timo)
        self.assertEqual(ask(), argon)
        raw = self._token(self.mara)
        self.assertEqual(ask(), "pbkdf2-sha256")
        # App 1.4 fragt auch beim Öffnen per Biometrie so; umgestellt ist damit noch nichts.
        self.client.get(self.api, {"kdf": "argon2id"}, **self._auth(raw))
        self.assertEqual(ask(), "pbkdf2-sha256")
        tokens.update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(ask(), argon)
        tokens.update(expires_at=None)
        self.assertEqual(ask(), "pbkdf2-sha256")
        tokens.update(is_active=False)
        self.assertEqual(ask(), argon)
        tokens.update(is_active=True)
        UserCryptoIdentity.objects.filter(user=self.mara).update(kdf=argon)
        self.assertEqual(ask(), argon)
        UserCryptoIdentity.objects.filter(user=self.mara).delete()
        self.assertEqual(ask(), argon)

    def test_new_group_member_is_announced_to_everyone(self):
        self.assertEqual(self.web(self.mara).post(self.members, {"add": self.alex.pk}).status_code, 302)
        notes = UserNotification.objects.filter(kind="chat_security")
        self.assertEqual({note.user for note in notes}, {self.mara, self.timo, self.alex})
        self.assertTrue(all("Alex" in note.body for note in notes))
        # Wer schon dabei ist, löst keine Meldung aus.
        self.web(self.mara).post(self.members, {"add": self.alex.pk})
        self.assertEqual(UserNotification.objects.filter(kind="chat_security").count(), 3)

    def test_admin_cannot_join_a_foreign_group(self):
        client = self.web(self.alex)
        self.assertEqual(client.post(self.members, {"add": self.alex.pk}).status_code, 404)
        url = reverse("api_v1_chat_group_members", args=[self.group.pk])
        response = self._post_json(url, self._token(self.alex), {"add": [self.alex.pk]})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ChatGroupMember.objects.filter(group=self.group, user=self.alex).exists())
        self.assertFalse(UserNotification.objects.exists())


class NoPlaintextTests(WebChatBase):
    """Jeder Sendeweg weist Lesbares ab; gespeichert wird dann nichts."""

    SECRET = "Lesbarer Text der nie ankommen darf"  # noqa: S105

    def setUp(self):
        super().setUp()
        low, high = sorted((self.mara.pk, self.timo.pk))
        self.private = PrivateConversation.objects.create(station=self.station, user_low_id=low, user_high_id=high)

    def routes(self):
        everyone = [self.alex.pk, self.mara.pk, self.timo.pk]
        pair = [self.mara.pk, self.timo.pk]
        return {
            "station": (reverse("chat"), reverse("api_v1_chat"), everyone, {}),
            "group": (self.thread, reverse("api_v1_chat_group_detail", args=[self.group.pk]), pair, {}),
            "private": (
                reverse("private_chat_thread", args=[self.private.pk]),
                reverse("api_v1_chat_private_thread", args=[self.private.pk]),
                pair,
                {},
            ),
            "mail": (reverse("secure_mail_inbox"), reverse("api_v1_post"), pair, {"recipient_ids": [self.timo.pk]}),
        }

    def test_all_routes_refuse_readable_content(self):
        web, raw = self.web(self.mara), self._token(self.mara)
        for name, (web_url, api_url, people, extra) in self.routes().items():
            envelope = {**make_envelope(people), **extra}
            for label, body in {
                "nur Text": {"body": self.SECRET, **extra},
                "Text neben Umschlag": {**envelope, "body": self.SECRET},
                "Betreff": {**envelope, "subject": self.SECRET},
                "als unverschlüsselt markiert": {**envelope, "is_encrypted": False},
            }.items():
                with self.subTest(route=name, body=label):
                    response = web.post(web_url, json.dumps(body), content_type="application/json")
                    self.assertEqual(response.status_code, 400)
                    self.assertNotIn(self.SECRET, response.content.decode())
                    self.assertEqual(self._post_json(api_url, raw, body).status_code, 422)
            web.post(web_url, {"body": self.SECRET, "subject": self.SECRET})
        for model in (ChatMessage, GroupMessage, PrivateMessage, SecureMail):
            self.assertFalse(model.objects.exists())
        # Dieselben Wege nehmen verschlüsselte Nachrichten an.
        for name, (web_url, _api_url, people, extra) in self.routes().items():
            with self.subTest(route=name):
                body = {**make_envelope(people), **extra}
                self.assertEqual(web.post(web_url, json.dumps(body), content_type="application/json").status_code, 200)
        self.assertFalse(ChatMessage.objects.filter(is_encrypted=False).exists())
        self.assertNotIn(self.SECRET, json.dumps(list(AuditEvent.objects.values_list("metadata", flat=True))))


class NoLeakTests(SimpleTestCase):
    def test_messages_and_keys_are_not_in_the_django_admin(self):
        for model in (ChatMessage, GroupMessage, PrivateMessage, SecureMail, UserCryptoIdentity):
            self.assertFalse(admin.site.is_registered(model), model)
        self.assertTrue(admin.site.is_registered(User))

    def test_secret_fields_have_no_name(self):
        """Ohne JavaScript schickt der Browser ein Formular ab: Felder ohne ``name`` bleiben dabei weg."""
        templates = ROOT / "templates"
        for name in ("core/crypto_setup.html", "core/_chat_thread.html", "core/secure_mail_inbox.html", "base.html"):
            source = (templates / name).read_text(encoding="utf-8")
            for tag in re.findall(r"<(?:input|textarea)\b[^>]*>", source):
                if "data-secret" in tag or 'type="password"' in tag:
                    with self.subTest(template=name, tag=tag):
                        self.assertIn("data-secret", tag)
                        self.assertNotIn(" name=", tag)
