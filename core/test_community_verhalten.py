"""Verhaltenstests für Registrierung, Konto, Profilbild und Wachenchat
(core/community_views.py). Die dabei gefundenen Fehler sind behoben;
die Tests sichern das Verhalten ab."""

import json
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .api.views import generate_api_token
from .models import (
    ApiToken,
    AuditEvent,
    ChatMessage,
    Membership,
    RegistrationRequest,
    Station,
    UserCryptoIdentity,
    UserProfile,
)
from .test_chat_api import make_envelope

PASSWORD = "Sehr-sicheres-Passwort-77"
JSON = "application/json"


def png_bytes(size=(400, 300), image_format="PNG"):
    buffer = BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format=image_format)
    return buffer.getvalue()


class CommunityBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Testwache", slug="testwache")
        self.other_station = Station.objects.create(name="Andere", slug="andere")
        self.admin = self._member("alex", "Alex", self.station, Membership.Role.ADMIN)
        self.lead = self._member("lea", "Lea", self.station, Membership.Role.SHIFT_LEAD)
        self.mara = self._member("mara", "Mara", self.station, Membership.Role.MEMBER)
        self.auditor = self._member("udo", "Udo", self.station, Membership.Role.AUDITOR)
        self.foreign = self._member("ext", "Ext", self.other_station, Membership.Role.MEMBER)
        self.foreign_admin = self._member("fa", "Fa", self.other_station, Membership.Role.ADMIN)

    def _member(self, username, first, station, role):
        user = User.objects.create_user(username, first_name=first, password=PASSWORD)
        Membership.objects.create(user=user, station=station, role=role)
        return user

    def _client(self, user):
        client = Client(raise_request_exception=False)
        client.force_login(user)
        return client

    def _identity(self, user):
        return UserCryptoIdentity.objects.create(
            user=user,
            public_jwk={"kty": "EC", "crv": "P-256", "x": "AAAA", "y": "BBBB"},
            wrapped_private_jwk="AAAA.BBBB",
            kdf_salt="c2FsdHNhbHRzYWx0",
            kdf_iterations=600_000,
        )


@override_settings(REGISTRATION_ENABLED=True, REGISTRATION_RATE_LIMIT=2)
class RegistrierungTests(CommunityBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("register")

    def _data(self, **patch):
        data = {
            "username": "neu@example.org",
            "first_name": "Neu",
            "preferred_station": self.station.pk,
            "note": "",
            "password1": PASSWORD,
            "password2": PASSWORD,
        }
        data.update(patch)
        return data

    def test_ausgeschaltete_registrierung_ist_nicht_erreichbar(self):
        with override_settings(REGISTRATION_ENABLED=False):
            self.assertEqual(Client().get(self.url).status_code, 404)
            self.assertEqual(Client().post(self.url, self._data()).status_code, 404)
        self.assertFalse(User.objects.filter(username="neu@example.org").exists())

    def test_angemeldete_werden_zur_startseite_geleitet(self):
        response = self._client(self.mara).post(self.url, self._data())
        self.assertRedirects(response, reverse("landing"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(username="neu@example.org").exists())

    def test_ungueltige_eingaben_legen_kein_konto_an(self):
        cases = {
            "Passwörter verschieden": self._data(password2="anders"),
            "zu einfaches Passwort": self._data(password1="12345678", password2="12345678"),
            "Passwort leer": self._data(password1="", password2=""),
            "Benutzername leer": self._data(username="   "),
            "Benutzername vergeben": self._data(username="mara"),
            "Benutzername vergeben (Groß/Klein)": self._data(username="MARA"),
            "Benutzername zu lang": self._data(username="x" * 151),
            "Wache fehlt": self._data(preferred_station=""),
            "Wache keine Zahl": self._data(preferred_station="abc"),
            "Wache unbekannt": self._data(preferred_station=999_999),
            "Hinweis zu lang": self._data(note="x" * 301),
        }
        before = User.objects.count()
        for label, data in cases.items():
            with self.subTest(label):
                response = Client().post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(User.objects.count(), before)
        self.assertFalse(RegistrationRequest.objects.exists())

    def test_inaktive_wache_ist_nicht_waehlbar(self):
        self.other_station.is_active = False
        self.other_station.save(update_fields=["is_active"])
        response = Client().post(self.url, self._data(preferred_station=self.other_station.pk))
        self.assertEqual(response.status_code, 200)
        self.assertIn("preferred_station", response.context["form"].errors)

    def test_erfolgreiche_registrierung_ist_ausstehend_ohne_wachenzugang_und_mit_audit(self):
        response = Client().post(self.url, self._data(username="  neu@example.org  "))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        user = User.objects.get(username="neu@example.org")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(Membership.objects.filter(user=user).exists())
        request = RegistrationRequest.objects.get(user=user)
        self.assertEqual(request.status, RegistrationRequest.Status.PENDING)
        self.assertEqual(request.preferred_station, self.station)
        self.assertTrue(UserProfile.objects.filter(user=user).exists())
        event = AuditEvent.objects.get(action="registration.submitted")
        self.assertEqual(event.station, self.station)
        self.assertNotIn(PASSWORD, json.dumps(event.metadata))

    def test_ratenbegrenzung_pro_adresse_verhindert_weitere_konten(self):
        for index in range(2):
            response = Client().post(self.url, self._data(username=f"neu{index}@example.org"))
            self.assertEqual(response.status_code, 302)
        blocked = Client().post(self.url, self._data(username="neu9@example.org"))
        self.assertEqual(blocked.status_code, 200)
        self.assertFalse(User.objects.filter(username="neu9@example.org").exists())
        # Eine andere Adresse ist davon nicht betroffen.
        other_ip = Client(REMOTE_ADDR="203.0.113.9").post(self.url, self._data(username="neu8@example.org"))
        self.assertEqual(other_ip.status_code, 302)

    @override_settings(REGISTRATION_RATE_LIMIT=50)
    def test_benutzername_mit_unerlaubten_zeichen_wird_abgelehnt(self):
        for name in ("max muster", "max<b>", "max\tmuster", "max/muster"):
            with self.subTest(name=name):
                response = Client().post(self.url, self._data(username=name))
                self.assertEqual(response.status_code, 200)
                self.assertFalse(User.objects.filter(username=name).exists())


class ZurueckweisenTests(CommunityBase):
    def setUp(self):
        super().setUp()
        self.applicant = User.objects.create_user("bewerber", password=PASSWORD)
        self.request_obj = RegistrationRequest.objects.create(user=self.applicant, preferred_station=self.station)
        self.url = reverse("registration_reject", args=[self.request_obj.pk])

    def test_nur_admin_der_gewuenschten_wache_darf_ablehnen(self):
        for user in (self.mara, self.lead, self.auditor):
            with self.subTest(user=user.username):
                self.assertEqual(self._client(user).post(self.url).status_code, 403)
        self.assertEqual(self._client(self.foreign_admin).post(self.url).status_code, 404)
        self.assertEqual(Client().post(self.url).status_code, 302)
        self.request_obj.refresh_from_db()
        self.assertEqual(self.request_obj.status, RegistrationRequest.Status.PENDING)
        self.applicant.refresh_from_db()
        self.assertTrue(self.applicant.is_active)

    def test_get_ist_nicht_erlaubt(self):
        self.assertEqual(self._client(self.admin).get(self.url).status_code, 405)

    def test_ablehnen_sperrt_konto_protokolliert_und_ist_einmalig(self):
        client = self._client(self.admin)
        self.assertEqual(client.post(self.url).status_code, 302)
        self.request_obj.refresh_from_db()
        self.assertEqual(self.request_obj.status, RegistrationRequest.Status.REJECTED)
        self.assertEqual(self.request_obj.reviewed_by, self.admin)
        self.assertIsNotNone(self.request_obj.reviewed_at)
        self.applicant.refresh_from_db()
        self.assertFalse(self.applicant.is_active)
        self.assertEqual(AuditEvent.objects.filter(action="registration.rejected").count(), 1)
        # Zweites Ablehnen findet keine ausstehende Anfrage mehr und schreibt kein weiteres Audit.
        self.assertEqual(client.post(self.url).status_code, 404)
        self.assertEqual(AuditEvent.objects.filter(action="registration.rejected").count(), 1)

    def test_bereits_freigegebene_anfrage_bleibt_unveraendert(self):
        self.request_obj.status = RegistrationRequest.Status.APPROVED
        self.request_obj.save(update_fields=["status"])
        self.assertEqual(self._client(self.admin).post(self.url).status_code, 404)
        self.applicant.refresh_from_db()
        self.assertTrue(self.applicant.is_active)


class KontoTests(CommunityBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("account_home")
        self.client = self._client(self.mara)

    def test_anonym_wird_zur_anmeldung_geleitet(self):
        response = Client().get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_profil_speichern_und_ungueltige_werte(self):
        ok = self.client.post(
            self.url,
            {
                "action": "profile",
                "profile-first_name": "Maria",
                "profile-last_name": "Muster",
                "profile-email": "maria@example.org",
            },
        )
        self.assertRedirects(ok, self.url, fetch_redirect_response=False)
        self.mara.refresh_from_db()
        self.assertEqual((self.mara.first_name, self.mara.email), ("Maria", "maria@example.org"))
        for label, patch in {
            "E-Mail ungültig": {"profile-email": "kein-mail"},
            "Vorname zu lang": {"profile-first_name": "x" * 151},
        }.items():
            with self.subTest(label):
                data = {
                    "action": "profile",
                    "profile-first_name": "Neu",
                    "profile-last_name": "",
                    "profile-email": "neu@example.org",
                    **patch,
                }
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["profile_form"].errors)
        self.mara.refresh_from_db()
        self.assertEqual(self.mara.first_name, "Maria")

    def test_unbekannte_aktion_aendert_nichts(self):
        before = User.objects.get(pk=self.mara.pk).password
        response = self.client.post(self.url, {"action": "loeschen", "x": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.get(pk=self.mara.pk).password, before)

    def test_passwort_aendern_prueft_altes_passwort_und_regeln(self):
        for label, patch in {
            "altes Passwort falsch": {"password-old_password": "falsch"},
            "neue Passwörter verschieden": {"password-new_password2": "anders-anders-1A"},
            "neues Passwort zu einfach": {
                "password-new_password1": "12345678",
                "password-new_password2": "12345678",
            },
        }.items():
            with self.subTest(label):
                data = {
                    "action": "password",
                    "password-old_password": PASSWORD,
                    "password-new_password1": "Neues-Passwort-88x",
                    "password-new_password2": "Neues-Passwort-88x",
                    **patch,
                }
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["password_form"].errors)
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password(PASSWORD))

    def test_passwortwechsel_widerruft_app_tokens_haelt_sitzung_und_schreibt_audit(self):
        raw, token_hash, prefix = generate_api_token()
        active = ApiToken.objects.create(user=self.mara, label="A", token_prefix=prefix, token_hash=token_hash)
        raw2, hash2, prefix2 = generate_api_token()
        foreign_token = ApiToken.objects.create(user=self.lead, label="B", token_prefix=prefix2, token_hash=hash2)
        response = self.client.post(
            self.url,
            {
                "action": "password",
                "password-old_password": PASSWORD,
                "password-new_password1": "Neues-Passwort-88x",
                "password-new_password2": "Neues-Passwort-88x",
            },
        )
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        active.refresh_from_db()
        foreign_token.refresh_from_db()
        self.assertFalse(active.is_active)
        self.assertTrue(foreign_token.is_active)
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password("Neues-Passwort-88x"))
        # Die laufende Sitzung bleibt gültig.
        self.assertEqual(self.client.get(self.url).status_code, 200)
        event = AuditEvent.objects.get(action="api.tokens_revoked_password")
        self.assertEqual(event.metadata["count"], 1)
        self.assertEqual(event.station, self.station)

    def test_profilbild_pruefungen(self):
        too_big = SimpleUploadedFile("gross.png", png_bytes((3000, 3000)) + b"0" * (2 * 1024 * 1024), "image/png")
        not_image = SimpleUploadedFile("x.png", b"das ist kein Bild", "image/png")
        script = SimpleUploadedFile("x.svg", b"<svg onload=alert(1)/>", "image/svg+xml")
        for label, upload in {"zu groß": too_big, "kein Bild": not_image, "SVG": script}.items():
            with self.subTest(label):
                response = self.client.post(self.url, {"action": "avatar", "avatar-avatar": upload})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["avatar_form"].errors)
        neither = self.client.post(self.url, {"action": "avatar"})
        self.assertTrue(neither.context["avatar_form"].errors)
        both = self.client.post(
            self.url,
            {
                "action": "avatar",
                "avatar-clear_avatar": "on",
                "avatar-avatar": SimpleUploadedFile("a.png", png_bytes(), "image/png"),
            },
        )
        self.assertTrue(both.context["avatar_form"].errors)
        self.assertFalse(UserProfile.for_user(self.mara).avatar)
        self.assertFalse(AuditEvent.objects.filter(action__startswith="profile.avatar").exists())

    def test_profilbild_speichern_und_entfernen_mit_audit(self):
        upload = SimpleUploadedFile("a.png", png_bytes((800, 400)), "image/png")
        self.assertEqual(self.client.post(self.url, {"action": "avatar", "avatar-avatar": upload}).status_code, 302)
        profile = UserProfile.for_user(self.mara)
        self.assertTrue(profile.avatar)
        stored = Image.open(BytesIO(bytes(profile.avatar)))
        self.assertLessEqual(max(stored.size), 192)
        self.assertEqual(AuditEvent.objects.filter(action="profile.avatar_updated").count(), 1)
        cleared = self.client.post(self.url, {"action": "avatar", "avatar-clear_avatar": "on"})
        self.assertEqual(cleared.status_code, 302)
        profile.refresh_from_db()
        self.assertFalse(profile.avatar)
        self.assertIsNone(profile.avatar_updated_at)
        self.assertEqual(AuditEvent.objects.filter(action="profile.avatar_cleared").count(), 1)


class ProfilbildAnzeigeTests(CommunityBase):
    def _set_avatar(self, user):
        profile = UserProfile.for_user(user)
        profile.avatar = png_bytes((50, 50))
        profile.avatar_content_type = "image/png"
        profile.save()

    def test_sichtbarkeit_nach_wache(self):
        self._set_avatar(self.mara)
        url = reverse("avatar_image", args=[self.mara.pk])
        self.assertEqual(Client().get(url).status_code, 404)
        self.assertEqual(self._client(self.foreign).get(url).status_code, 404)
        own = self._client(self.mara).get(url)
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own["Content-Type"], "image/png")
        self.assertIn("private", own["Cache-Control"])
        self.assertEqual(self._client(self.lead).get(url).status_code, 200)
        self.assertEqual(self._client(self.auditor).get(url).status_code, 200)

    def test_ohne_bild_inaktiv_oder_unbekannt_ist_404(self):
        client = self._client(self.lead)
        self.assertEqual(client.get(reverse("avatar_image", args=[self.mara.pk])).status_code, 404)
        self._set_avatar(self.mara)
        User.objects.filter(pk=self.mara.pk).update(is_active=False)
        self.assertEqual(client.get(reverse("avatar_image", args=[self.mara.pk])).status_code, 404)
        self.assertEqual(client.get(reverse("avatar_image", args=[10**9])).status_code, 404)

    def test_nach_wachenwechsel_sieht_die_alte_wache_das_bild_nicht_mehr(self):
        self._set_avatar(self.mara)
        Membership.objects.filter(user=self.mara).update(station=self.other_station)
        self.assertEqual(self._client(self.lead).get(reverse("avatar_image", args=[self.mara.pk])).status_code, 404)

    def test_nutzer_ohne_wache_sieht_nur_das_eigene_bild(self):
        loner = User.objects.create_user("loner", password=PASSWORD)
        self._set_avatar(loner)
        self._set_avatar(self.mara)
        client = self._client(loner)
        self.assertEqual(client.get(reverse("avatar_image", args=[loner.pk])).status_code, 200)
        self.assertEqual(client.get(reverse("avatar_image", args=[self.mara.pk])).status_code, 404)


class WachenchatTests(CommunityBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("chat")
        self._identity(self.mara)

    def _post_json(self, body, user=None):
        text = body if isinstance(body, str) else json.dumps(body)
        return self._client(user or self.mara).post(self.url, data=text, content_type=JSON)

    def test_rollen_und_modul(self):
        self.assertEqual(self._client(self.auditor).get(self.url).status_code, 403)
        self.assertEqual(self._client(self.auditor).get(reverse("chat_signal_qr")).status_code, 403)
        self.assertEqual(Client().get(self.url).status_code, 302)
        self.station.chat_enabled = False
        self.station.save(update_fields=["chat_enabled"])
        self.assertEqual(self._client(self.mara).get(self.url).status_code, 404)
        self.assertEqual(self._client(self.lead).post(reverse("chat_hide", args=[1])).status_code, 404)

    def test_startseite_zeigt_signal_und_konfigurieren_nur_fuer_admin(self):
        self.assertFalse(self._client(self.mara).get(self.url).context["can_configure"])
        self.assertTrue(self._client(self.admin).get(self.url).context["can_configure"])

    def test_signal_qr(self):
        client = self._client(self.mara)
        self.assertEqual(client.get(reverse("chat_signal_qr")).status_code, 404)
        self.station.signal_group_url = "https://signal.group/#abc"
        self.station.save(update_fields=["signal_group_url"])
        response = client.get(reverse("chat_signal_qr"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(response.content.startswith(b"\x89PNG"))

    def test_senden_ohne_eigene_schluessel_wird_abgelehnt(self):
        response = self._post_json(make_envelope([self.lead.id]), user=self.lead)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(ChatMessage.objects.exists())

    def test_senden_prueft_umschlaege_und_body(self):
        for label, body in {
            "kaputt": "{kaputt",
            "Liste": "[1]",
            "leer": "{}",
            "Umschlag fehlt": {**make_envelope([]), "key_wraps": {}},
            "ungültiger Chiffretext": {**make_envelope([self.mara.id]), "ciphertext": "§§"},
        }.items():
            with self.subTest(label):
                self.assertEqual(self._post_json(body).status_code, 400)
        invalid_utf8 = self._client(self.mara).post(self.url, data=b"\xff", content_type=JSON)
        self.assertEqual(invalid_utf8.status_code, 400)
        self.assertFalse(ChatMessage.objects.exists())

    def test_senden_verlangt_umschlag_fuer_jedes_mitglied_mit_schluessel(self):
        self._identity(self.lead)
        self.assertEqual(self._post_json(make_envelope([self.mara.id])).status_code, 400)
        response = self._post_json(make_envelope([self.mara.id, self.lead.id]))
        self.assertEqual(response.status_code, 200)
        message = ChatMessage.objects.get()
        self.assertTrue(message.is_encrypted)
        self.assertEqual(message.body, "")
        self.assertEqual(message.station, self.station)
        event = AuditEvent.objects.get(action="chat.message_created")
        self.assertNotIn(message.ciphertext, json.dumps(event.metadata))

    def test_klartext_formular_speichert_nichts(self):
        response = self._client(self.mara).post(self.url, {"body": "Hallo zusammen"})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertFalse(ChatMessage.objects.exists())

    def test_verlauf_ohne_ausgeblendete_und_hoechstens_80(self):
        ChatMessage.objects.create(
            station=self.station,
            author=self.lead,
            ciphertext="VERSTECKT",
            nonce="AAAA",
            key_wraps={},
            algo="x",
            is_encrypted=True,
            is_hidden=True,
        )
        ChatMessage.objects.create(
            station=self.other_station,
            author=self.foreign,
            ciphertext="FREMDWACHE",
            nonce="AAAA",
            key_wraps={},
            algo="x",
            is_encrypted=True,
        )
        ChatMessage.objects.bulk_create(
            [
                ChatMessage(
                    station=self.station,
                    author=self.lead,
                    ciphertext=f"AAAA{i}",
                    nonce="AAAA",
                    key_wraps={},
                    algo="x",
                    is_encrypted=True,
                )
                for i in range(85)
            ]
        )
        # Ein leerer Formular-POST rendert den Verlauf (Altweg), das Formular ist ungültig.
        response = self._client(self.mara).post(self.url, {})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["feed"]), 80)
        self.assertNotIn("VERSTECKT", response.context["feed_json"])
        self.assertNotIn("FREMDWACHE", response.context["feed_json"])

    def test_ausblenden_nur_schichtleitung_und_admin_der_eigenen_wache(self):
        message = ChatMessage.objects.create(
            station=self.station,
            author=self.mara,
            ciphertext="AAAA",
            nonce="AAAA",
            key_wraps={},
            algo="x",
            is_encrypted=True,
        )
        url = reverse("chat_hide", args=[message.pk])
        for user in (self.mara, self.auditor):
            with self.subTest(user=user.username):
                self.assertEqual(self._client(user).post(url).status_code, 403)
        self.assertEqual(self._client(self.foreign_admin).post(url).status_code, 404)
        self.assertEqual(self._client(self.lead).get(url).status_code, 405)
        message.refresh_from_db()
        self.assertFalse(message.is_hidden)

    def test_ausblenden_protokolliert_nur_beim_ersten_mal(self):
        message = ChatMessage.objects.create(
            station=self.station,
            author=self.mara,
            ciphertext="AAAA",
            nonce="AAAA",
            key_wraps={},
            algo="x",
            is_encrypted=True,
        )
        url = reverse("chat_hide", args=[message.pk])
        client = self._client(self.lead)
        for _ in range(2):
            self.assertEqual(client.post(url).status_code, 302)
        message.refresh_from_db()
        self.assertTrue(message.is_hidden)
        self.assertEqual(AuditEvent.objects.filter(action="chat.message_hidden").count(), 1)
        # Die Nachricht bleibt erhalten (kein Löschen).
        self.assertTrue(ChatMessage.objects.filter(pk=message.pk).exists())
        self.assertEqual(client.post(reverse("chat_hide", args=[10**9])).status_code, 404)
