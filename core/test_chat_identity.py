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
