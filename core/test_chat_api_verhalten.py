"""Verhaltenstests der Chat-/Post-API (core/api/chat.py): Rollen, Wachengrenze,
ungültige Eingaben, Wiederholungen und Audit. Die dabei gefundenen Fehler sind behoben;
die Tests sichern das Verhalten ab."""

import json

from django.urls import reverse

from .messaging import MAX_CIPHER_CHARS
from .models import (
    AuditEvent,
    ChatGroup,
    ChatGroupMember,
    ChatMessage,
    Membership,
    PrivateConversation,
    SecureMail,
    SecureMailRecipient,
)
from .test_chat_api import P256_JWK, ChatApiBase, make_envelope

# JSON-Zahlen wie 1e999 liest Python als unendlich; ein Client kann sie schicken.
OVERFLOW_NUMBER = "1e999"


class ChatApiVerhaltenBase(ChatApiBase):
    def setUp(self):
        super().setUp()
        self.lead = self._member("lead@example.org", "Lea", self.station, Membership.Role.SHIFT_LEAD)
        self.auditor = self._member("audit@example.org", "Udo", self.station, Membership.Role.AUDITOR)
        self.client.raise_request_exception = False

    def _post_raw(self, url, raw, body_text):
        return self.client.post(url, data=body_text, content_type="application/json", **self._auth(raw))


class ChatApiRollenTests(ChatApiVerhaltenBase):
    def test_auditor_darf_keine_nachrichten_lesen_oder_schreiben(self):
        raw = self._token(self.auditor)
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        urls = [
            reverse("api_v1_chat"),
            reverse("api_v1_chat_private"),
            reverse("api_v1_post"),
            reverse("api_v1_chat_groups"),
            reverse("api_v1_chat_keys"),
        ]
        for url in urls:
            with self.subTest(url=url, method="get"):
                self.assertEqual(self.client.get(url, **self._auth(raw)).status_code, 403)
        for url in urls[:4]:
            with self.subTest(url=url, method="post"):
                response = self._post_json(url, raw, make_envelope([self.auditor.id]))
                self.assertEqual(response.status_code, 403)
        self.assertFalse(ChatMessage.objects.exists())
        self.assertFalse(SecureMail.objects.exists())

    def test_token_ohne_chat_scope_wird_abgelehnt(self):
        raw = self._token(self.alex, scopes=["read:me"])
        for url in (reverse("api_v1_chat"), reverse("api_v1_post"), reverse("api_v1_chat_groups")):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url, **self._auth(raw)).status_code, 403)
                self.assertEqual(self._post_json(url, raw, make_envelope([self.alex.id])).status_code, 403)

    def test_nur_lese_scope_darf_nicht_schreiben(self):
        self._identity(self.alex)
        raw = self._token(self.alex, scopes=["read:chat"])
        response = self._post_json(reverse("api_v1_chat"), raw, make_envelope([self.alex.id]))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(ChatMessage.objects.exists())

    def test_deaktiviertes_chatmodul_liefert_404(self):
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        raw = self._token(self.alex)
        for name in ("api_v1_chat", "api_v1_chat_private", "api_v1_post", "api_v1_chat_groups", "api_v1_chat_keys"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name), **self._auth(raw)).status_code, 404)

    def test_fremde_wache_sieht_weder_mail_noch_privatchat_noch_gruppe(self):
        self._identity(self.alex)
        mail = SecureMail.objects.create(
            station=self.station,
            sender=self.alex,
            ciphertext="AAAABBBB",
            nonce="AAAAAAAA",
            key_wraps={},
            algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.mara)
        low, high = sorted((self.alex.id, self.mara.id))
        conversation = PrivateConversation.objects.create(station=self.station, user_low_id=low, user_high_id=high)
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        raw = self._token(self.foreign)
        for url in (
            reverse("api_v1_post_detail", args=[mail.pk]),
            reverse("api_v1_chat_private_thread", args=[conversation.pk]),
            reverse("api_v1_chat_group_detail", args=[group.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url, **self._auth(raw)).status_code, 404)
        members = self._post_json(
            reverse("api_v1_chat_group_members", args=[group.pk]), raw, {"add": [self.foreign.id]}
        )
        self.assertEqual(members.status_code, 404)

    def test_unbeteiligte_wachenkollegin_sieht_fremde_mail_nicht(self):
        mail = SecureMail.objects.create(
            station=self.station,
            sender=self.alex,
            ciphertext="AAAABBBB",
            nonce="AAAAAAAA",
            key_wraps={},
            algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.lead)
        raw = self._token(self.mara)
        response = self.client.get(reverse("api_v1_post_detail", args=[mail.pk]), **self._auth(raw))
        self.assertEqual(response.status_code, 404)

    def test_herabgestufter_auditor_gesperrt_in_mail_detail_und_gruppenverwaltung(self):
        mail = SecureMail.objects.create(
            station=self.station,
            sender=self.alex,
            ciphertext="AAAABBBB",
            nonce="AAAAAAAA",
            key_wraps={str(self.mara.id): {"epk": {}, "wrapped_key": "AAAA.BBBB"}},
            algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.mara)
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.mara)
        ChatGroupMember.objects.create(group=group, user=self.mara)
        Membership.objects.filter(user=self.mara).update(role=Membership.Role.AUDITOR)
        raw = self._token(self.mara)
        with self.subTest(endpoint="mail_detail"):
            response = self.client.get(reverse("api_v1_post_detail", args=[mail.pk]), **self._auth(raw))
            self.assertEqual(response.status_code, 403)
        with self.subTest(endpoint="group_members"):
            response = self._post_json(
                reverse("api_v1_chat_group_members", args=[group.pk]), raw, {"add": [self.lead.id]}
            )
            self.assertEqual(response.status_code, 403)
            self.assertFalse(ChatGroupMember.objects.filter(group=group, user=self.lead).exists())


class ChatApiEingabeTests(ChatApiVerhaltenBase):
    def setUp(self):
        super().setUp()
        self._identity(self.alex)
        self.raw = self._token(self.alex)

    def test_station_chat_lehnt_ungueltige_umschlaege_ab(self):
        valid = make_envelope([self.alex.id])
        cases = {
            "ciphertext kein Base64": {**valid, "ciphertext": "kein base64!"},
            "ciphertext leer": {**valid, "ciphertext": ""},
            "ciphertext zu lang": {**valid, "ciphertext": "A" * (MAX_CIPHER_CHARS + 1)},
            "nonce zu lang": {**valid, "nonce": "A" * 65},
            "ciphertext keine Zeichenkette": {**valid, "ciphertext": 12345},
            "keine Schlüsselumschläge": {**valid, "key_wraps": {}},
            "Umschläge als Liste": {**valid, "key_wraps": []},
            "Umschlag ohne Punkt": {
                **valid,
                "key_wraps": {str(self.alex.id): {**valid["key_wraps"][str(self.alex.id)], "wrapped_key": "AAAABBBB"}},
            },
            "falsche Kurve": {
                **valid,
                "key_wraps": {
                    str(self.alex.id): {
                        "epk": {"kty": "EC", "crv": "P-384", "x": "AAAA", "y": "BBBB"},
                        "wrapped_key": "AAAA.BBBB",
                    }
                },
            },
        }
        for label, body in cases.items():
            with self.subTest(label):
                response = self._post_json(reverse("api_v1_chat"), self.raw, body)
                self.assertEqual(response.status_code, 422)
        self.assertFalse(ChatMessage.objects.exists())

    def test_station_chat_verlangt_umschlag_fuer_jedes_mitglied_mit_schluessel(self):
        self._identity(self.mara)
        response = self._post_json(reverse("api_v1_chat"), self.raw, make_envelope([self.alex.id]))
        self.assertEqual(response.status_code, 422)
        ok = self._post_json(reverse("api_v1_chat"), self.raw, make_envelope([self.alex.id, self.mara.id]))
        self.assertEqual(ok.status_code, 201)

    def test_station_chat_ignoriert_umschlaege_fuer_fremde_nutzer(self):
        body = make_envelope([self.alex.id, self.foreign.id])
        response = self._post_json(reverse("api_v1_chat"), self.raw, body)
        self.assertEqual(response.status_code, 201)
        stored = ChatMessage.objects.get(pk=response.json()["id"])
        self.assertEqual(set(stored.key_wraps), {str(self.alex.id)})

    def test_kaputtes_oder_nicht_objekt_json_ergibt_400_statt_500(self):
        for url in (
            reverse("api_v1_chat"),
            reverse("api_v1_chat_identity"),
            reverse("api_v1_post"),
        ):
            for text in ("{kaputt", "[1, 2]", "42", '"text"'):
                with self.subTest(url=url, body=text):
                    self.assertEqual(self._post_raw(url, self.raw, text).status_code, 400)
        invalid_utf8 = self.client.post(
            reverse("api_v1_chat"),
            data=b"\xff\xfe",
            content_type="application/json",
            **self._auth(self.raw),
        )
        self.assertEqual(invalid_utf8.status_code, 400)

    def test_private_chat_start_mit_ungueltigem_partner(self):
        url = reverse("api_v1_chat_private")
        for value in ("abc", None, [], {}, ""):
            with self.subTest(peer_id=value):
                self.assertEqual(self._post_json(url, self.raw, {"peer_id": value}).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, {"peer_id": self.alex.id}).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, {"peer_id": self.foreign.id}).status_code, 404)
        self.assertEqual(self._post_json(url, self.raw, {"peer_id": 10**30}).status_code, 404)
        self.assertEqual(self._post_json(url, self.raw, {"peer_id": self.auditor.id}).status_code, 404)
        self.assertFalse(PrivateConversation.objects.exists())

    def test_private_chat_start_ist_idempotent_und_symmetrisch(self):
        url = reverse("api_v1_chat_private")
        first = self._post_json(url, self.raw, {"peer_id": self.mara.id})
        again = self._post_json(url, self.raw, {"peer_id": self.mara.id})
        from_peer = self._post_json(url, self._token(self.mara), {"peer_id": self.alex.id})
        self.assertEqual({first.json()["id"], again.json()["id"], from_peer.json()["id"]}, {first.json()["id"]})
        self.assertEqual(PrivateConversation.objects.count(), 1)

    def test_private_nachricht_braucht_umschlaege_fuer_beide(self):
        conversation = PrivateConversation.objects.create(
            station=self.station,
            user_low_id=min(self.alex.id, self.mara.id),
            user_high_id=max(self.alex.id, self.mara.id),
        )
        url = reverse("api_v1_chat_private_thread", args=[conversation.pk])
        self.assertEqual(self._post_json(url, self.raw, make_envelope([self.alex.id])).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, make_envelope([self.alex.id, self.mara.id])).status_code, 201)
        # Dritte Person der Wache kommt nicht in die Unterhaltung.
        other = self._token(self.lead)
        self.assertEqual(self.client.get(url, **self._auth(other)).status_code, 404)

    def test_mail_empfaenger_werden_geprueft(self):
        url = reverse("api_v1_post")
        envelope = make_envelope([self.alex.id, self.mara.id])
        cases = {
            "keine Empfänger": ({**envelope, "recipient_ids": []}, 422),
            "Empfänger kein Array": ({**envelope, "recipient_ids": 5}, 422),
            "Empfänger nicht numerisch": ({**envelope, "recipient_ids": ["x"]}, 422),
            "Eigenversand": ({**envelope, "recipient_ids": [self.alex.id]}, 422),
            "fremde Wache": ({**envelope, "recipient_ids": [self.foreign.id]}, 422),
            "Auditor als Empfänger": ({**envelope, "recipient_ids": [self.auditor.id]}, 422),
            "Umschlag für Empfänger fehlt": (
                {**make_envelope([self.alex.id]), "recipient_ids": [self.mara.id]},
                422,
            ),
        }
        for label, (body, status) in cases.items():
            with self.subTest(label):
                self.assertEqual(self._post_json(url, self.raw, body).status_code, status)
        self.assertFalse(SecureMail.objects.exists())

    def test_mail_wird_mit_audit_ohne_chiffretext_gespeichert(self):
        body = {**make_envelope([self.alex.id, self.mara.id]), "recipient_ids": [self.mara.id, self.mara.id]}
        response = self._post_json(reverse("api_v1_post"), self.raw, body)
        self.assertEqual(response.status_code, 201)
        mail = SecureMail.objects.get(pk=response.json()["id"])
        self.assertEqual(SecureMailRecipient.objects.filter(mail=mail).count(), 1)
        event = AuditEvent.objects.get(action="secure_mail.created")
        self.assertEqual(event.station, self.station)
        self.assertEqual(event.actor, self.alex)
        self.assertEqual(event.metadata["recipient_count"], 1)
        self.assertNotIn("AAAABBBBCCCC", json.dumps(event.metadata))

    def test_mail_lesen_setzt_gelesen_nur_einmal(self):
        mail = SecureMail.objects.create(
            station=self.station,
            sender=self.alex,
            ciphertext="AAAABBBB",
            nonce="AAAAAAAA",
            key_wraps={},
            algo="A256GCM+ECDH-ES",
        )
        SecureMailRecipient.objects.create(mail=mail, user=self.mara)
        url = reverse("api_v1_post_detail", args=[mail.pk])
        raw = self._token(self.mara)
        self.assertEqual(self.client.get(url, **self._auth(raw)).status_code, 200)
        first_read = SecureMailRecipient.objects.get(mail=mail, user=self.mara).read_at
        self.assertIsNotNone(first_read)
        self.assertEqual(self.client.get(url, **self._auth(raw)).status_code, 200)
        self.assertEqual(SecureMailRecipient.objects.get(mail=mail, user=self.mara).read_at, first_read)
        # Der Absender sieht den Lesestatus, ohne ihn selbst zu verändern.
        sender_view = self.client.get(url, **self._auth(self.raw)).json()
        self.assertEqual([item["read"] for item in sender_view["recipients"]], [True])

    def test_gruppe_anlegen_prueft_name_und_mitglieder(self):
        url = reverse("api_v1_chat_groups")
        bad = {
            "kein Name": {"name": "   ", "member_ids": []},
            "Name zu lang": {"name": "x" * 121, "member_ids": []},
            "Name Liste": {"name": ["G"], "member_ids": []},
            "Name Zahl": {"name": 123, "member_ids": []},
            "Name mit NUL": {"name": "G\0", "member_ids": []},
            "Name mit Surrogat": {"name": "\ud800", "member_ids": []},
            "Mitglieder kein Array": {"name": "G", "member_ids": "1"},
            "Mitglied nicht numerisch": {"name": "G", "member_ids": ["x"]},
            "Mitglied fremde Wache": {"name": "G", "member_ids": [self.foreign.id]},
            "Mitglied Auditor": {"name": "G", "member_ids": [self.auditor.id]},
        }
        for label, body in bad.items():
            with self.subTest(label):
                self.assertEqual(self._post_json(url, self.raw, body).status_code, 422)
        self.assertFalse(ChatGroup.objects.exists())
        ok = self._post_json(url, self.raw, {"name": "x" * 120, "member_ids": [self.mara.id, self.mara.id]})
        self.assertEqual(ok.status_code, 201)
        group = ChatGroup.objects.get()
        self.assertEqual(group.members.count(), 2)
        self.assertEqual(AuditEvent.objects.filter(action="chat_group.created").count(), 1)

    def test_gruppenverwaltung_nur_fuer_ersteller_oder_admin(self):
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.lead)
        for user in (self.lead, self.mara, self.alex):
            ChatGroupMember.objects.create(group=group, user=user)
        url = reverse("api_v1_chat_group_members", args=[group.pk])
        mara_token = self._token(self.mara)
        denied = self._post_json(url, mara_token, {"remove": [self.alex.id]})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(group.members.count(), 3)
        # Admin darf entfernen, den Ersteller aber nie.
        response = self._post_json(url, self.raw, {"remove": [self.lead.id, self.mara.id]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(group.members.values_list("user_id", flat=True)), {self.lead.id, self.alex.id})

    def test_gruppenverwaltung_lehnt_fremde_und_ungueltige_ids_ab(self):
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        url = reverse("api_v1_chat_group_members", args=[group.pk])
        self.assertEqual(self._post_json(url, self.raw, {"add": ["x"]}).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, {"add": 7}).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, {"add": [self.foreign.id]}).status_code, 422)
        self.assertEqual(self._post_json(url, self.raw, {"add": [self.auditor.id]}).status_code, 422)
        self.assertEqual(group.members.count(), 1)

    def test_gruppenverwaltung_schreibt_audit(self):
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        url = reverse("api_v1_chat_group_members", args=[group.pk])
        self.assertEqual(self._post_json(url, self.raw, {"add": [self.mara.id, self.lead.id]}).status_code, 200)
        event = AuditEvent.objects.get(action="chat_group.members_changed")
        self.assertEqual(event.metadata["added"], 2)
        self.assertEqual(event.metadata["removed"], 0)

    def test_identity_grenzwerte(self):
        # Ein anderer Schlüssel braucht das Anmelde-Passwort (core/api/chat.py).
        self.alex.set_password("login-passwort-1")
        self.alex.save()
        self.raw = self._token(self.alex)  # Das alte Token endet mit dem Passwort.
        url = reverse("api_v1_chat_identity")
        base = {
            "public_jwk": P256_JWK,
            "wrapped_private_jwk": "A" * 40,
            "kdf_salt": "c2FsdHNhbHRzYWx0",
            "replace": True,
            "current_password": "login-passwort-1",
        }
        for label, patch, status in [
            ("zu wenige Iterationen", {"kdf_iterations": 99_999}, 422),
            ("zu viele Iterationen", {"kdf_iterations": 1_000_001}, 422),
            ("Iterationen Text", {"kdf_iterations": "viele"}, 422),
            ("Iterationen Liste", {"kdf_iterations": [1]}, 422),
            ("untere Grenze", {"kdf_iterations": 100_000}, 200),
            ("obere Grenze", {"kdf_iterations": 1_000_000}, 200),
            ("falsche Kurve", {"public_jwk": {"kty": "EC", "crv": "P-384"}}, 422),
            ("Umschlag zu kurz", {"wrapped_private_jwk": "A" * 31}, 422),
            ("Umschlag zu lang", {"wrapped_private_jwk": "A" * 8001}, 422),
            ("Salt zu kurz", {"kdf_salt": "A" * 15}, 422),
            ("Salt zu lang", {"kdf_salt": "A" * 129}, 422),
        ]:
            with self.subTest(label):
                payload = {"kdf_iterations": 600_000, **base, **patch}
                self.assertEqual(self._post_json(url, self.raw, payload).status_code, status)

    def test_identity_ersetzen_schreibt_audit_ohne_privaten_schluessel(self):
        # Ein anderer Schlüssel braucht das Anmelde-Passwort (core/api/chat.py).
        self.alex.set_password("login-passwort-1")
        self.alex.save()
        self.raw = self._token(self.alex)  # Das alte Token endet mit dem Passwort.
        url = reverse("api_v1_chat_identity")
        payload = {
            "public_jwk": P256_JWK,
            "wrapped_private_jwk": "GEHEIMERUMSCHLAG" * 4,
            "kdf_salt": "c2FsdHNhbHRzYWx0",
            "kdf_iterations": 600_000,
            "replace": True,
            "current_password": "login-passwort-1",
        }
        self.assertEqual(self._post_json(url, self.raw, payload).status_code, 200)
        event = AuditEvent.objects.get(action="crypto.keys_upserted")
        self.assertNotIn("GEHEIMERUMSCHLAG", json.dumps(event.metadata))
        self.assertEqual(event.station, self.station)

    def test_identity_nimmt_nur_kanonische_punkte_auf_der_kurve(self):
        url = reverse("api_v1_chat_identity")
        for label, patch in [
            ("zu kurz", {"x": "AAAA"}),
            ("33 Byte", {"x": "A" * 44}),
            ("größer als die Feldprimzahl", {"x": "_" * 43}),
            ("nicht auf der Kurve", {"y": P256_JWK["x"]}),
            ("Punkt im Unendlichen", {"x": "A" * 43, "y": "A" * 43}),
            ("mit Auffüllzeichen", {"x": P256_JWK["x"] + "="}),
            # Letztes Zeichen trägt nur vier Bit: „Z“ dekodiert wie „Y“.
            ("nicht kanonisch", {"x": P256_JWK["x"][:-1] + "Z"}),
        ]:
            with self.subTest(label):
                payload = {
                    "public_jwk": {**P256_JWK, **patch},
                    "wrapped_private_jwk": "A" * 40,
                    "kdf_salt": "c2FsdHNhbHRzYWx0",
                    "replace": True,
                }
                self.assertEqual(self._post_json(url, self.raw, payload).status_code, 422)

    def test_identity_ohne_koordinaten_wird_abgelehnt(self):
        payload = {
            "public_jwk": {"kty": "EC", "crv": "P-256"},
            "wrapped_private_jwk": "A" * 40,
            "kdf_salt": "c2FsdHNhbHRzYWx0",
            "kdf_iterations": 600_000,
            "replace": True,
        }
        response = self._post_json(reverse("api_v1_chat_identity"), self.raw, payload)
        self.assertEqual(response.status_code, 422)

    def test_unendliche_json_zahl_ergibt_422_statt_500(self):
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        envelope = json.dumps(make_envelope([self.alex.id]))
        cases = [
            (
                "identity",
                reverse("api_v1_chat_identity"),
                f'{{"public_jwk":{json.dumps(P256_JWK)},'
                f'"wrapped_private_jwk":"{"A" * 40}","kdf_salt":"c2FsdHNhbHRzYWx0",'
                f'"kdf_iterations":{OVERFLOW_NUMBER},"replace":true}}',
            ),
            ("private_home", reverse("api_v1_chat_private"), f'{{"peer_id": {OVERFLOW_NUMBER}}}'),
            (
                "mail_inbox",
                reverse("api_v1_post"),
                envelope[:-1] + f', "recipient_ids": [{OVERFLOW_NUMBER}]}}',
            ),
            (
                "groups",
                reverse("api_v1_chat_groups"),
                f'{{"name": "Neu", "member_ids": [{OVERFLOW_NUMBER}]}}',
            ),
            (
                "group_members",
                reverse("api_v1_chat_group_members", args=[group.pk]),
                f'{{"add": [{OVERFLOW_NUMBER}]}}',
            ),
        ]
        for label, url, body in cases:
            with self.subTest(endpoint=label):
                response = self._post_raw(url, self.raw, body)
                self.assertEqual(response.status_code, 422)
        self.assertEqual(ChatGroup.objects.count(), 1)

    def test_zu_grosse_kennung_in_liste_ergibt_422_statt_500(self):
        group = ChatGroup.objects.create(station=self.station, name="G", created_by=self.alex)
        ChatGroupMember.objects.create(group=group, user=self.alex)
        cases = [
            (
                "mail_inbox",
                reverse("api_v1_post"),
                {**make_envelope([self.alex.id]), "recipient_ids": [10**30]},
            ),
            (
                "groups",
                reverse("api_v1_chat_groups"),
                {"name": "Neu", "member_ids": [10**30]},
            ),
            (
                "group_members",
                reverse("api_v1_chat_group_members", args=[group.pk]),
                {"add": [10**30]},
            ),
        ]
        for label, url, payload in cases:
            with self.subTest(endpoint=label):
                self.assertEqual(self._post_json(url, self.raw, payload).status_code, 422)
        self.assertEqual(ChatGroup.objects.count(), 1)

    # Hinweis: Der Fehler in b64url_ok (core/messaging.py:14, :22 – abschließendes "\n")
    # wird einmalig in core/test_secure_verhalten.py geprüft.
