"""Verhaltenstests der Web-Ansichten für Schlüssel, privaten Chat und sichere Post
(core/secure_views.py, core/messaging.py). Gefundene Fehler stehen als ``expectedFailure``
mit ``# FEHLER:``-Kommentar; der Produktivcode bleibt unverändert."""

import json
import unittest
from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .messaging import b64url_ok, ordered_pair, validate_encrypted_payload
from .models import (
    AuditEvent,
    Membership,
    PrivateConversation,
    PrivateMessage,
    SecureMail,
    SecureMailRecipient,
    Station,
    UserCryptoIdentity,
)
from .test_chat_api import make_envelope

OVERFLOW_NUMBER = "1e999"
JSON = "application/json"


def key_body(**patch):
    body = {
        "public_jwk": {"kty": "EC", "crv": "P-256", "x": "AAAA", "y": "BBBB"},
        "wrapped_private_jwk": "A" * 40,
        "kdf_salt": "c2FsdHNhbHRzYWx0",
        "kdf_iterations": 600_000,
    }
    body.update(patch)
    return body


def _nur_unter_sqlite_fehlerhaft(test):
    """expectedFailure nur dort, wo der Fehler auftritt: SQLite wirft OverflowError, PostgreSQL nicht."""
    return unittest.expectedFailure(test) if connection.vendor == "sqlite" else test



class SecureBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Testwache", slug="testwache")
        self.other_station = Station.objects.create(name="Andere", slug="andere")
        self.alex = self._member("alex", "Alex", self.station, Membership.Role.ADMIN)
        self.mara = self._member("mara", "Mara", self.station, Membership.Role.MEMBER)
        self.lead = self._member("lea", "Lea", self.station, Membership.Role.SHIFT_LEAD)
        self.auditor = self._member("udo", "Udo", self.station, Membership.Role.AUDITOR)
        self.foreign = self._member("ext", "Ext", self.other_station, Membership.Role.MEMBER)
        self.client = Client(raise_request_exception=False)
        self.client.force_login(self.alex)

    def _member(self, username, first, station, role):
        user = User.objects.create_user(username, first_name=first, password="x" * 12)
        Membership.objects.create(user=user, station=station, role=role)
        return user

    def _identity(self, user):
        return UserCryptoIdentity.objects.create(
            user=user,
            public_jwk={"kty": "EC", "crv": "P-256", "x": "AAAA", "y": "BBBB"},
            wrapped_private_jwk="AAAA.BBBB",
            kdf_salt="c2FsdHNhbHRzYWx0",
            kdf_iterations=600_000,
        )

    def _post_json(self, url, body, client=None):
        text = body if isinstance(body, str) else json.dumps(body)
        return (client or self.client).post(url, data=text, content_type=JSON)

    def _conversation(self, a, b):
        low, high = sorted((a.id, b.id))
        return PrivateConversation.objects.create(
            station=self.station, user_low_id=low, user_high_id=high
        )

    def _client_for(self, user):
        client = Client(raise_request_exception=False)
        client.force_login(user)
        return client


class CryptoSetupVerhaltenTests(SecureBase):
    url = property(lambda self: reverse("crypto_setup"))

    def test_anonym_wird_zur_anmeldung_geleitet(self):
        response = Client().get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        self.assertEqual(
            Client().get(reverse("crypto_bundle")).status_code, 401
        )

    def test_ungueltige_schluesselanfragen_ergeben_400(self):
        cases = {
            "kein Objekt (Liste)": "[1]",
            "leeres Objekt": "{}",
            "kaputtes JSON": "{kaputt",
            "ungültiges UTF-8": None,
            "falsche Kurve": key_body(public_jwk={"kty": "EC", "crv": "P-384"}),
            "falscher Schlüsseltyp": key_body(public_jwk={"kty": "RSA", "crv": "P-256"}),
            "öffentlicher Schlüssel Text": key_body(public_jwk="x"),
            "Umschlag zu kurz": key_body(wrapped_private_jwk="A" * 31),
            "Umschlag zu lang": key_body(wrapped_private_jwk="A" * 8001),
            "Umschlag keine Zeichenkette": key_body(wrapped_private_jwk=12345),
            "Salt zu kurz": key_body(kdf_salt="A" * 15),
            "Salt zu lang": key_body(kdf_salt="A" * 129),
            "Iterationen zu klein": key_body(kdf_iterations=99_999),
            "Iterationen zu groß": key_body(kdf_iterations=1_000_001),
            "Iterationen Text": key_body(kdf_iterations="viele"),
            "Iterationen Text mit Exponent": key_body(kdf_iterations="1e400"),
            "Iterationen Wahrheitswert": key_body(kdf_iterations=True),
        }
        for label, body in cases.items():
            with self.subTest(label):
                if body is None:
                    response = self.client.post(self.url, data=b"\xff\xfe", content_type=JSON)
                else:
                    response = self._post_json(self.url, body)
                self.assertEqual(response.status_code, 400)
        self.assertFalse(UserCryptoIdentity.objects.exists())

    def test_iterationsgrenzen_sind_inklusive(self):
        for value in (100_000, 1_000_000):
            with self.subTest(value=value):
                response = self._post_json(self.url, key_body(kdf_iterations=value, replace=True))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(UserCryptoIdentity.objects.get(user=self.alex).kdf_iterations, value)

    def test_vorhandene_schluessel_nur_mit_replace_und_mit_audit(self):
        self.assertEqual(self._post_json(self.url, key_body()).status_code, 200)
        self.assertEqual(self._post_json(self.url, key_body(kdf_iterations=200_000)).status_code, 400)
        self.assertEqual(UserCryptoIdentity.objects.get(user=self.alex).kdf_iterations, 600_000)
        replaced = self._post_json(
            self.url, key_body(kdf_iterations=200_000, wrapped_private_jwk="GEHEIM" * 8, replace=True)
        )
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual(UserCryptoIdentity.objects.filter(user=self.alex).count(), 1)
        events = AuditEvent.objects.filter(action="crypto.keys_upserted")
        self.assertEqual(events.count(), 2)
        for event in events:
            self.assertEqual(event.actor, self.alex)
            self.assertEqual(event.station, self.station)
            self.assertNotIn("GEHEIM", json.dumps(event.metadata))

    def test_nutzer_ohne_wache_kann_schluessel_anlegen_audit_ohne_wache(self):
        loner = User.objects.create_user("loner", password="x" * 12)
        client = self._client_for(loner)
        self.assertEqual(self._post_json(self.url, key_body(), client).status_code, 200)
        self.assertIsNone(AuditEvent.objects.get(action="crypto.keys_upserted").station)

    def test_formular_post_ohne_json_legt_nichts_an(self):
        response = self.client.post(self.url, data={"kdf_iterations": "600000"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(UserCryptoIdentity.objects.exists())

    def test_bundle_enthaelt_nur_eigene_daten(self):
        self._identity(self.mara)
        empty = self.client.get(reverse("crypto_bundle")).json()
        self.assertEqual(empty, {"ok": False, "configured": False})
        self._identity(self.alex)
        bundle = self.client.get(reverse("crypto_bundle")).json()
        self.assertEqual(bundle["user_id"], self.alex.id)
        self.assertTrue(bundle["configured"])

    # FEHLER: crypto_setup speichert einen öffentlichen Schlüssel ohne x/y (Wert None);
    # key_fingerprint ist dann None, die Kollegenliste meldet aber has_keys=True.
    # core/secure_views.py:90
    @unittest.expectedFailure
    def test_oeffentlicher_schluessel_ohne_koordinaten_wird_abgelehnt(self):
        response = self._post_json(
            self.url, key_body(public_jwk={"kty": "EC", "crv": "P-256"})
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(UserCryptoIdentity.objects.exists())


class MessagingHelferTests(TestCase):
    def test_base64url_grenzen(self):
        self.assertTrue(b64url_ok("AbZ_-=09"))
        self.assertTrue(b64url_ok("A" * 4096))
        self.assertFalse(b64url_ok("A" * 4097))
        self.assertTrue(b64url_ok("A" * 8000, max_len=8000))
        for value in ("", None, 5, ["A"], "a b", "a+b", "a/b", "ä", " AAAA", "AAAA "):
            with self.subTest(value=value):
                self.assertFalse(b64url_ok(value))

    def test_ordered_pair_sortiert_und_verbietet_selbst(self):
        self.assertEqual(ordered_pair(9, 3), (3, 9))
        self.assertEqual(ordered_pair("9", "3"), (3, 9))
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            ordered_pair(4, 4)

    def test_payload_ohne_dict_oder_mit_zu_vielen_umschlaegen(self):
        from django.core.exceptions import ValidationError

        for body in (None, [], "x", 5):
            with self.subTest(body=body), self.assertRaises(ValidationError):
                validate_encrypted_payload(body, required_recipient_ids={1})
        wraps = make_envelope(range(1, 82))
        with self.assertRaises(ValidationError):
            validate_encrypted_payload(wraps, required_recipient_ids={1})

    def test_payload_uebernimmt_nur_noetige_felder(self):
        envelope = make_envelope([1, 2])
        envelope["key_wraps"]["1"]["epk"]["zusatz"] = "soll nicht gespeichert werden"
        envelope["key_wraps"]["1"]["extra"] = "auch nicht"
        cleaned = validate_encrypted_payload(envelope, required_recipient_ids={1, 2})
        self.assertEqual(set(cleaned["key_wraps"]), {"1", "2"})
        self.assertEqual(set(cleaned["key_wraps"]["1"]), {"epk", "wrapped_key"})
        self.assertEqual(set(cleaned["key_wraps"]["1"]["epk"]), {"kty", "crv", "x", "y"})
        self.assertEqual(cleaned["algo"], "A256GCM+ECDH-ES")


class PrivatChatVerhaltenTests(SecureBase):
    def setUp(self):
        super().setUp()
        self.home = reverse("private_chat_home")

    def test_schluesselliste_nur_der_eigenen_wache_und_nur_inhaltsrollen(self):
        self._identity(self.mara)
        self._identity(self.auditor)
        self._identity(self.foreign)
        inactive = self._member("alt", "Alt", self.station, Membership.Role.MEMBER)
        Membership.objects.filter(user=inactive).update(is_active=False)
        response = self.client.get(reverse("station_member_keys"))
        self.assertEqual(response.status_code, 200)
        ids = {item["user_id"] for item in response.json()["members"]}
        self.assertEqual(ids, {self.alex.id, self.mara.id, self.lead.id})

    def test_auditor_bleibt_aus_chat_und_post_ausgesperrt(self):
        client = self._client_for(self.auditor)
        mail = SecureMail.objects.create(
            station=self.station, sender=self.alex, ciphertext="AAAA", nonce="AAAA",
            key_wraps={}, algo="A256GCM+ECDH-ES",
        )
        for name, args in (
            ("station_member_keys", []),
            ("private_chat_home", []),
            ("secure_mail_inbox", []),
            ("secure_mail_detail", [mail.pk]),
        ):
            with self.subTest(name=name):
                self.assertEqual(client.get(reverse(name, args=args)).status_code, 403)

    def test_deaktiviertes_chatmodul_ergibt_404(self):
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        for name in ("private_chat_home", "secure_mail_inbox", "station_member_keys"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 404)

    def test_unterhaltung_starten_prueft_partner(self):
        for value in ("abc", "1.5", "  "):
            with self.subTest(peer_id=value):
                response = self.client.post(self.home, data={"peer_id": value})
                self.assertRedirects(response, self.home, fetch_redirect_response=False)
        self.assertFalse(PrivateConversation.objects.exists())
        self.assertEqual(self.client.post(self.home, data={"peer_id": self.foreign.id}).status_code, 404)
        self.assertEqual(self.client.post(self.home, data={"peer_id": self.auditor.id}).status_code, 404)
        self.assertEqual(self.client.post(self.home, data={"peer_id": 10**30}).status_code, 404)
        self_chat = self.client.post(self.home, data={"peer_id": self.alex.id})
        self.assertRedirects(self_chat, self.home, fetch_redirect_response=False)
        self.assertTrue(
            any("zwei unterschiedliche" in str(m) for m in get_messages(self_chat.wsgi_request))
        )
        self.assertFalse(PrivateConversation.objects.exists())

    def test_unterhaltung_starten_ist_wiederholbar_und_symmetrisch(self):
        first = self.client.post(self.home, data={"peer_id": self.mara.id})
        again = self.client.post(self.home, data={"peer_id": self.mara.id})
        reverse_direction = self._client_for(self.mara).post(self.home, data={"peer_id": self.alex.id})
        self.assertEqual(PrivateConversation.objects.count(), 1)
        self.assertEqual(first["Location"], again["Location"])
        self.assertEqual(first["Location"], reverse_direction["Location"])

    def test_startseite_zeigt_nur_eigene_unterhaltungen(self):
        mine = self._conversation(self.alex, self.mara)
        others = self._conversation(self.mara, self.lead)
        response = self.client.get(self.home)
        ids = {peer["id"] for peer in response.context["peers"]}
        self.assertEqual(ids, {mine.pk})
        self.assertNotIn(others.pk, ids)

    def test_dritte_person_und_fremde_wache_sehen_den_verlauf_nicht(self):
        conversation = self._conversation(self.mara, self.lead)
        PrivateMessage.objects.create(
            conversation=conversation, author=self.mara, ciphertext="AAAA", nonce="AAAA",
            key_wraps={}, algo="A256GCM+ECDH-ES",
        )
        url = reverse("private_chat_thread", args=[conversation.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self._post_json(url, make_envelope([self.alex.id, self.mara.id])).status_code, 404)
        self.assertEqual(self._client_for(self.foreign).get(url).status_code, 404)
        self.assertEqual(self._client_for(self.mara).get(url).status_code, 200)

    def test_nachricht_senden_prueft_schluessel_und_umschlaege(self):
        conversation = self._conversation(self.alex, self.mara)
        url = reverse("private_chat_thread", args=[conversation.pk])
        no_keys = self._post_json(url, make_envelope([self.alex.id, self.mara.id]))
        self.assertEqual(no_keys.status_code, 400)
        self._identity(self.alex)
        for label, body in {
            "kein Objekt": "[1]",
            "leer": "{}",
            "kaputt": "{kaputt",
            "Umschlag für Partner fehlt": make_envelope([self.alex.id]),
            "Chiffretext ungültig": {**make_envelope([self.alex.id, self.mara.id]), "ciphertext": "!!"},
        }.items():
            with self.subTest(label):
                self.assertEqual(self._post_json(url, body).status_code, 400)
        self.assertFalse(PrivateMessage.objects.exists())

    def test_nachricht_senden_speichert_mit_audit_ohne_chiffretext(self):
        conversation = self._conversation(self.alex, self.mara)
        earlier = timezone.now() - timedelta(hours=1)
        PrivateConversation.objects.filter(pk=conversation.pk).update(updated_at=earlier)
        self._identity(self.alex)
        url = reverse("private_chat_thread", args=[conversation.pk])
        body = make_envelope([self.alex.id, self.mara.id, self.foreign.id])
        response = self._post_json(url, body)
        self.assertEqual(response.status_code, 200)
        message = PrivateMessage.objects.get()
        self.assertEqual(set(message.key_wraps), {str(self.alex.id), str(self.mara.id)})
        self.assertGreater(PrivateConversation.objects.get(pk=conversation.pk).updated_at, earlier)
        event = AuditEvent.objects.get(action="private_chat.message_created")
        self.assertEqual((event.actor, event.station), (self.alex, self.station))
        self.assertNotIn(message.ciphertext, json.dumps(event.metadata))

    def test_verlauf_blendet_ausgeblendete_nachrichten_aus_und_begrenzt_auf_80(self):
        conversation = self._conversation(self.alex, self.mara)
        PrivateMessage.objects.create(
            conversation=conversation, author=self.mara, ciphertext="VERSTECKT", nonce="AAAA",
            key_wraps={}, algo="A256GCM+ECDH-ES", is_hidden=True,
        )
        PrivateMessage.objects.bulk_create([
            PrivateMessage(
                conversation=conversation, author=self.mara, ciphertext=f"AAAA{i}", nonce="AAAA",
                key_wraps={}, algo="A256GCM+ECDH-ES",
            )
            for i in range(85)
        ])
        response = self.client.get(reverse("private_chat_thread", args=[conversation.pk]))
        self.assertEqual(len(response.context["feed"]), 80)
        self.assertNotIn("VERSTECKT", response.context["feed_json"])


class SecurePostVerhaltenTests(SecureBase):
    def setUp(self):
        super().setUp()
        self._identity(self.alex)
        self.inbox = reverse("secure_mail_inbox")

    def _mail_body(self, recipient_ids, **patch):
        wrapped_for = [item for item in recipient_ids if isinstance(item, int)] if isinstance(recipient_ids, list) else []
        body = make_envelope([self.alex.id, *wrapped_for])
        body["recipient_ids"] = recipient_ids
        body.update(patch)
        return body

    def test_ohne_eigene_schluessel_wird_nichts_gesendet(self):
        client = self._client_for(self.mara)
        response = self._post_json(self.inbox, self._mail_body([self.alex.id]), client)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SecureMail.objects.exists())

    def test_empfaenger_werden_streng_geprueft(self):
        cases = {
            "kein Objekt": "[1]",
            "kaputt": "{kaputt",
            "keine Empfänger": self._mail_body([]),
            "Empfänger kein Array": self._mail_body(5),
            "Empfänger Text": self._mail_body(["x"]),
            "Eigenversand": self._mail_body([self.alex.id]),
            "fremde Wache": self._mail_body([self.foreign.id]),
            "Auditor": self._mail_body([self.auditor.id]),
            "Umschlag für Empfänger fehlt": {**make_envelope([self.alex.id]), "recipient_ids": [self.mara.id]},
        }
        for label, body in cases.items():
            with self.subTest(label):
                self.assertEqual(self._post_json(self.inbox, body).status_code, 400)
        self.assertFalse(SecureMail.objects.exists())

    def test_post_senden_legt_empfaenger_einmalig_an_und_schreibt_audit(self):
        response = self._post_json(self.inbox, self._mail_body([self.mara.id, self.mara.id, self.lead.id]))
        self.assertEqual(response.status_code, 200)
        mail = SecureMail.objects.get()
        self.assertEqual(response.json()["redirect"], reverse("secure_mail_detail", args=[mail.pk]))
        self.assertEqual(
            sorted(SecureMailRecipient.objects.filter(mail=mail).values_list("user_id", flat=True)),
            sorted([self.mara.id, self.lead.id]),
        )
        event = AuditEvent.objects.get(action="secure_mail.created")
        self.assertEqual(event.metadata["recipient_count"], 2)
        self.assertNotIn(mail.ciphertext, json.dumps(event.metadata))

    def test_detail_nur_fuer_absender_und_empfaenger_der_eigenen_wache(self):
        mail = SecureMail.objects.create(
            station=self.station, sender=self.alex, ciphertext="AAAA", nonce="AAAA",
            key_wraps={}, algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.mara)
        url = reverse("secure_mail_detail", args=[mail.pk])
        self.assertEqual(self._client_for(self.lead).get(url).status_code, 404)
        self.assertEqual(self._client_for(self.foreign).get(url).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self._client_for(self.mara).get(url).status_code, 200)

    def test_gelesen_wird_nur_beim_ersten_oeffnen_durch_den_empfaenger_gesetzt(self):
        mail = SecureMail.objects.create(
            station=self.station, sender=self.alex, ciphertext="AAAA", nonce="AAAA",
            key_wraps={}, algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.mara)
        url = reverse("secure_mail_detail", args=[mail.pk])
        self.client.get(url)
        self.assertIsNone(SecureMailRecipient.objects.get(mail=mail).read_at)
        mara = self._client_for(self.mara)
        mara.get(url)
        first = SecureMailRecipient.objects.get(mail=mail).read_at
        self.assertIsNotNone(first)
        mara.get(url)
        self.assertEqual(SecureMailRecipient.objects.get(mail=mail).read_at, first)
        self.assertEqual(self.client.post(url).status_code, 405)

    # FEHLER: secure_mail_inbox reicht eine zu große Empfängerkennung ungeprüft an
    # filter(pk__in=...) weiter (OverflowError der Datenbank) → HTTP 500 statt 400.
    # core/secure_views.py:296
    # Nur unter SQLite: PostgreSQL liefert für eine Kennung außerhalb des Wertebereichs eine leere Menge.
    @_nur_unter_sqlite_fehlerhaft
    def test_empfaenger_kennung_zu_gross_ergibt_400(self):
        response = self._post_json(self.inbox, self._mail_body([10**30]))
        self.assertEqual(response.status_code, 400)

    # FEHLER: secure_mail_inbox (:291) und private_chat_home (:182) fangen OverflowError
    # nicht ab (int(inf)); 1e999 im JSON-Körper führt zu HTTP 500 statt 400 bzw. Umleitung.
    @unittest.expectedFailure
    def test_unendliche_json_zahl_ergibt_keine_500(self):
        envelope = json.dumps(make_envelope([self.alex.id]))
        with self.subTest(view="secure_mail_inbox"):
            body = envelope[:-1] + f', "recipient_ids": [{OVERFLOW_NUMBER}]}}'
            self.assertEqual(self._post_json(self.inbox, body).status_code, 400)
        with self.subTest(view="private_chat_home"):
            response = self._post_json(
                reverse("private_chat_home"), f'{{"peer_id": {OVERFLOW_NUMBER}}}'
            )
            self.assertIn(response.status_code, (302, 400))

    # FEHLER: private_chat_home liest bei leerem Formularfeld peer_id zusätzlich request.body,
    # nachdem request.POST den Datenstrom schon gelesen hat (RawPostDataException) → HTTP 500
    # statt Umleitung mit "Bitte einen Kollegen wählen". core/secure_views.py:180
    @unittest.expectedFailure
    def test_leerer_partner_im_formular_ergibt_keine_500(self):
        for data in ({"peer_id": ""}, {}):
            with self.subTest(data=data):
                response = self.client.post(reverse("private_chat_home"), data=data)
                self.assertEqual(response.status_code, 302)

    # FEHLER: b64url_ok nutzt re.match mit "$"; das passt auch vor einem abschließenden
    # Zeilenumbruch, sodass "AAAA\n" als gültiges Base64URL durchgeht und als Nonce oder
    # Chiffretext gespeichert wird. core/messaging.py:14 und :22
    @unittest.expectedFailure
    def test_nonce_mit_zeilenumbruch_wird_abgelehnt(self):
        with self.subTest(target="b64url_ok"):
            self.assertFalse(b64url_ok("AAAABBBB\n"))
        with self.subTest(target="secure_mail_inbox"):
            body = self._mail_body([self.mara.id], nonce="AAAAAAAA\n")
            self.assertEqual(self._post_json(self.inbox, body).status_code, 400)
            self.assertFalse(SecureMail.objects.exists())
