"""Verhaltenstests für Konto-Sicherheit, App-Tokens, Push und Kalender-Abos
(core/account_views.py). Gefundene Fehler stehen als ``expectedFailure`` mit
``# FEHLER:``-Kommentar; der Produktivcode bleibt unverändert."""

import json
import unittest
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .account_views import build_station_calendar_ics
from .api.views import generate_api_token
from .forms import CalendarEventForm
from .models import (
    ApiToken,
    AuditEvent,
    CalendarEvent,
    CalendarFeedToken,
    Membership,
    PushSubscription,
    Station,
    WebAuthnCredential,
)

JSON = "application/json"
PUSH_SETTINGS = {
    "WEB_PUSH_ENABLED": True,
    "VAPID_PUBLIC_KEY": "public-test-key",
    "VAPID_PRIVATE_KEY": "private-test-key",
}
PUSH_OK = "https://fcm.googleapis.com/fcm/send/abc"


class AccountBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Testwache", slug="testwache")
        self.other_station = Station.objects.create(name="Andere", slug="andere")
        self.admin = self._member("alex", self.station, Membership.Role.ADMIN)
        self.lead = self._member("lea", self.station, Membership.Role.SHIFT_LEAD)
        self.mara = self._member("mara", self.station, Membership.Role.MEMBER)
        self.auditor = self._member("udo", self.station, Membership.Role.AUDITOR)
        self.foreign = self._member("ext", self.other_station, Membership.Role.ADMIN)

    def _member(self, username, station, role):
        user = User.objects.create_user(username, password="Passwort-123-xyz")
        Membership.objects.create(user=user, station=station, role=role)
        return user

    def _client(self, user):
        client = Client(raise_request_exception=False)
        client.force_login(user)
        return client

    def _event(self, station, title="Dienstbesprechung", description="", user=None):
        start = timezone.now() + timedelta(days=1)
        return CalendarEvent.objects.create(
            station=station, title=title, description=description, starts_at=start,
            ends_at=start + timedelta(hours=1), created_by=user or self.admin,
        )

    def _token(self, user, label="Test"):
        raw, token_hash, prefix = generate_api_token()
        return ApiToken.objects.create(
            user=user, label=label, token_prefix=prefix, token_hash=token_hash, scopes=["read:me"],
        )


class KalenderFeedTests(AccountBase):
    def test_ics_maskiert_sonderzeichen_und_gibt_zeilenumbrueche_als_text_aus(self):
        event = self._event(
            self.station, title="Übung; Teil 1, Halle A\\B", description="Zeile 1\nZeile 2\r\nZeile 3"
        )
        body = build_station_calendar_ics(self.station, CalendarEvent.objects.filter(pk=event.pk))
        self.assertIn("SUMMARY:Übung\\; Teil 1\\, Halle A\\\\B", body)
        self.assertIn("DESCRIPTION:Zeile 1\\nZeile 2\\nZeile 3", body)
        self.assertTrue(body.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertTrue(body.endswith("END:VCALENDAR\r\n"))
        self.assertEqual(body.count("BEGIN:VEVENT"), body.count("END:VEVENT"))

    def test_ics_enthaelt_nur_termine_der_eigenen_wache(self):
        self._event(self.station, title="Eigener Termin")
        self._event(self.other_station, title="Fremder Termin", user=self.foreign)
        response = self._client(self.mara).get(reverse("calendar_feed_ics"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/calendar"))
        text = response.content.decode()
        self.assertIn("Eigener Termin", text)
        self.assertNotIn("Fremder Termin", text)

    def test_ics_rollen_modul_und_anmeldung(self):
        url = reverse("calendar_feed_ics")
        self.assertEqual(self._client(self.auditor).get(url).status_code, 403)
        self.assertEqual(Client().get(url).status_code, 302)
        self.station.calendar_enabled = False
        self.station.save(update_fields=["calendar_enabled"])
        self.assertEqual(self._client(self.mara).get(url).status_code, 404)

    def test_abo_link_liefert_nur_aktive_tokens_aktiver_wachen_mit_kalender(self):
        self._event(self.station, title="Eigener Termin")
        self._event(self.other_station, title="Fremder Termin", user=self.foreign)
        feed = CalendarFeedToken.objects.create(
            station=self.station, token="gueltig-token", created_by=self.admin
        )
        url = reverse("calendar_feed_token_ics", args=["gueltig-token"])
        response = Client().get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Eigener Termin", response.content.decode())
        self.assertNotIn("Fremder Termin", response.content.decode())
        feed.refresh_from_db()
        self.assertIsNotNone(feed.last_used_at)
        self.assertEqual(Client().get(reverse("calendar_feed_token_ics", args=["falsch"])).status_code, 404)
        self.assertEqual(Client().post(url).status_code, 405)

        CalendarFeedToken.objects.filter(pk=feed.pk).update(is_active=False)
        self.assertEqual(Client().get(url).status_code, 404)
        CalendarFeedToken.objects.filter(pk=feed.pk).update(is_active=True)
        Station.objects.filter(pk=self.station.pk).update(calendar_enabled=False)
        self.assertEqual(Client().get(url).status_code, 404)
        Station.objects.filter(pk=self.station.pk).update(calendar_enabled=True, is_active=False)
        self.assertEqual(Client().get(url).status_code, 404)

    def test_abos_verwalten_nur_schichtleitung_und_admin(self):
        url = reverse("calendar_feed_manage")
        self.assertEqual(self._client(self.mara).get(url).status_code, 403)
        self.assertEqual(self._client(self.mara).post(url, {"action": "create"}).status_code, 403)
        self.assertEqual(self._client(self.auditor).get(url).status_code, 403)
        self.assertFalse(CalendarFeedToken.objects.exists())

    def test_abo_erzeugen_widerrufen_und_wachengrenze(self):
        url = reverse("calendar_feed_manage")
        client = self._client(self.lead)
        client.post(url, {"action": "create", "label": "L" * 300})
        client.post(url, {"action": "create"})
        tokens = list(CalendarFeedToken.objects.filter(station=self.station).order_by("pk"))
        self.assertEqual(len(tokens), 2)
        self.assertEqual(len(tokens[0].label), 120)
        self.assertEqual(tokens[1].label, "Kalender-Abo")
        self.assertGreaterEqual(len(tokens[0].token), 40)
        self.assertNotEqual(tokens[0].token, tokens[1].token)
        foreign_feed = CalendarFeedToken.objects.create(
            station=self.other_station, token="fremd", created_by=self.foreign
        )
        client.post(url, {"action": "revoke", "token_id": foreign_feed.pk})
        foreign_feed.refresh_from_db()
        self.assertTrue(foreign_feed.is_active)
        client.post(url, {"action": "revoke", "token_id": tokens[0].pk})
        tokens[0].refresh_from_db()
        tokens[1].refresh_from_db()
        self.assertFalse(tokens[0].is_active)
        self.assertTrue(tokens[1].is_active)
        self.assertEqual(Client().get(reverse("calendar_feed_token_ics", args=[tokens[0].token])).status_code, 404)
        client.post(url, {"action": "revoke"})
        client.post(url, {"action": "unbekannt"})
        self.assertEqual(CalendarFeedToken.objects.filter(station=self.station, is_active=True).count(), 1)

    # FEHLER: _ics_escape ersetzt nur "\r\n" und "\n"; ein einzelnes "\r" bleibt im
    # Feldwert und beendet für Kalender-Apps die Zeile. So lassen sich über eine
    # Beschreibung weitere ICS-Eigenschaften in das Abo einschleusen.
    # core/account_views.py:72-80 (identisch in core/views.py:389-397)
    @unittest.expectedFailure
    def test_ics_schleust_ueber_einzelnes_wagenruecklaufzeichen_keine_zeilen_ein(self):
        form = CalendarEventForm({
            "title": "Termin",
            "description": "harmlos\rATTENDEE:mailto:fremd@example.org",
            "starts_at": "2030-01-01T10:00",
            "ends_at": "2030-01-01T11:00",
        })
        self.assertTrue(form.is_valid(), form.errors)
        event = self._event(self.station, description=form.cleaned_data["description"])
        body = build_station_calendar_ics(self.station, CalendarEvent.objects.filter(pk=event.pk))
        for line in body.split("\r\n"):
            self.assertNotIn("\r", line)


class AppTokenTests(AccountBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("api_tokens_manage")
        self.client = self._client(self.mara)

    def test_anonym_und_ohne_wachenzugang(self):
        response = Client().get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        loner = User.objects.create_user("loner", password="Passwort-123-xyz")
        response = self._client(loner).get(self.url)
        self.assertRedirects(response, reverse("account_home"), fetch_redirect_response=False)
        self.assertEqual(self._client(loner).post(self.url, {"action": "create"}).status_code, 302)
        self.assertFalse(ApiToken.objects.exists())

    def test_erzeugen_zeigt_klartext_einmal_und_speichert_nur_den_hash(self):
        response = self.client.post(self.url, {"action": "create", "label": "L" * 300})
        self.assertEqual(response.status_code, 200)
        raw = response.context["plaintext_token"]
        token = ApiToken.objects.get(user=self.mara)
        self.assertEqual(len(token.label), 120)
        self.assertNotIn(raw, (token.token_hash, token.token_prefix))
        self.assertTrue(raw.startswith(token.token_prefix))
        self.assertGreater(token.expires_at, timezone.now())
        event = AuditEvent.objects.get(action="api.token_created")
        self.assertNotIn(raw, json.dumps(event.metadata))
        again = self.client.get(self.url)
        self.assertIsNone(again.context["plaintext_token"])
        self.assertNotIn(raw, again.content.decode())

    def test_widerrufen_nur_eigene_aktive_tokens_mit_audit(self):
        mine = self._token(self.mara)
        foreign_token = self._token(self.lead)
        self.client.post(self.url, {"action": "revoke", "token_id": foreign_token.pk})
        foreign_token.refresh_from_db()
        self.assertTrue(foreign_token.is_active)
        self.assertFalse(AuditEvent.objects.filter(action="api.token_revoked").exists())
        self.client.post(self.url, {"action": "revoke", "token_id": mine.pk})
        mine.refresh_from_db()
        self.assertFalse(mine.is_active)
        self.client.post(self.url, {"action": "revoke", "token_id": mine.pk})
        self.assertEqual(AuditEvent.objects.filter(action="api.token_revoked").count(), 1)
        missing = self.client.post(self.url, {"action": "revoke"})
        self.assertRedirects(missing, self.url, fetch_redirect_response=False)
        foreign_token.refresh_from_db()
        self.assertTrue(foreign_token.is_active)
        self.assertEqual(AuditEvent.objects.filter(action="api.token_revoked").count(), 1)

    def test_widerrufenes_token_funktioniert_in_der_api_nicht_mehr(self):
        raw, token_hash, prefix = generate_api_token()
        ApiToken.objects.create(
            user=self.mara, label="x", token_prefix=prefix, token_hash=token_hash, scopes=["read:me"],
        )
        api = Client().get(reverse("api_v1_me"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(api.status_code, 200)
        token = ApiToken.objects.get(user=self.mara)
        self.client.post(self.url, {"action": "revoke", "token_id": token.pk})
        api = Client().get(reverse("api_v1_me"), HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(api.status_code, 401)

    # FEHLER: calendar_feed_manage (core/account_views.py:360) und api_tokens_manage
    # (core/account_views.py:402) übergeben token_id ungeprüft an filter(pk=...); leere,
    # nicht numerische oder zu große Werte lösen ValueError/OverflowError → HTTP 500 aus.
    @unittest.expectedFailure
    def test_widerrufen_mit_ungueltiger_kennung_ergibt_keine_500(self):
        targets = (
            ("calendar_feed_manage", self._client(self.lead)),
            ("api_tokens_manage", self.client),
        )
        for name, client in targets:
            for value in ("", "abc", "1.5", "99999999999999999999999"):
                with self.subTest(view=name, token_id=value):
                    response = client.post(
                        reverse(name), {"action": "revoke", "token_id": value}
                    )
                    self.assertEqual(response.status_code, 302)


class PushEinstellungenTests(AccountBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("push_settings")
        self.client = self._client(self.mara)

    def _post(self, body, client=None):
        text = body if isinstance(body, (str, bytes)) else json.dumps(body)
        return (client or self.client).post(self.url, data=text, content_type=JSON)

    @override_settings(WEB_PUSH_ENABLED=False)
    def test_ausgeschaltet_ist_404(self):
        self.assertEqual(self.client.get(self.url).status_code, 404)

    @override_settings(**PUSH_SETTINGS)
    def test_rollen_und_anmeldung(self):
        self.assertEqual(self._client(self.auditor).get(self.url).status_code, 403)
        self.assertEqual(Client().get(self.url).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    @override_settings(**PUSH_SETTINGS)
    def test_anmelden_prueft_endpunkt_und_schluessel(self):
        keys = {"p256dh": "P" * 20, "auth": "A" * 10}
        cases = {
            "ohne Endpunkt": {"keys": keys},
            "ohne Schlüssel": {"endpoint": PUSH_OK},
            "ohne auth": {"endpoint": PUSH_OK, "keys": {"p256dh": "P"}},
            "HTTP statt HTTPS": {"endpoint": "http://fcm.googleapis.com/x", "keys": keys},
            "fremder Host": {"endpoint": "https://evil.example/x", "keys": keys},
            "Host nur als Teilstring": {"endpoint": "https://fcm.googleapis.com.evil.example/x", "keys": keys},
            "Zugangsdaten in der URL": {"endpoint": "https://user:pw@fcm.googleapis.com/x", "keys": keys},
            "anderer Port": {"endpoint": "https://fcm.googleapis.com:8443/x", "keys": keys},
            "Endpunkt Zahl": {"endpoint": 123, "keys": keys},
            "interne Adresse": {"endpoint": "https://127.0.0.1/x", "keys": keys},
        }
        for label, body in cases.items():
            with self.subTest(label):
                self.assertEqual(self._post(body).status_code, 400)
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(**PUSH_SETTINGS)
    def test_anmelden_speichert_gekuerzt_und_aktualisiert_statt_zu_verdoppeln(self):
        long_path = "x" * 600
        body = {"endpoint": f"https://fcm.googleapis.com/{long_path}", "keys": {"p256dh": "P" * 300, "auth": "A" * 300}}
        self.assertEqual(self._post(body).status_code, 200)
        sub = PushSubscription.objects.get()
        self.assertEqual(len(sub.endpoint), 500)
        self.assertEqual((len(sub.p256dh), len(sub.auth)), (200, 100))
        self.assertEqual((sub.user, sub.station), (self.mara, self.station))
        self.assertEqual(self._post(body).status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 1)

    @override_settings(**PUSH_SETTINGS)
    def test_abmelden_trifft_nur_eigene_abonnements(self):
        keys = {"p256dh": "P" * 20, "auth": "A" * 10}
        self._post({"endpoint": PUSH_OK, "keys": keys})
        other = self._client(self.lead)
        self._post({"endpoint": PUSH_OK + "2", "keys": keys}, other)
        self.assertEqual(self._post({"action": "unsubscribe"}).status_code, 200)
        self.assertEqual(list(PushSubscription.objects.values_list("user__username", flat=True)), ["lea"])
        # Auch der Formular-POST löscht nur das eigene Abonnement.
        self._post({"endpoint": PUSH_OK, "keys": keys})
        self.assertEqual(PushSubscription.objects.filter(user=self.mara).count(), 1)
        formular = self.client.post(self.url, {"action": "unsubscribe"})
        self.assertRedirects(formular, self.url, fetch_redirect_response=False)
        self.assertEqual(list(PushSubscription.objects.values_list("user__username", flat=True)), ["lea"])

    # FEHLER: push_settings nimmt "keys" und die Schlüsselwerte ungeprüft an; eine Zeichenkette
    # oder Liste als keys bzw. eine Zahl als p256dh/auth löst AttributeError/TypeError → HTTP 500 aus.
    # core/account_views.py:282, :295-296
    @unittest.expectedFailure
    @override_settings(**PUSH_SETTINGS)
    def test_schluessel_mit_falschem_typ_ergibt_400(self):
        for keys in (
            "text",
            ["a"],
            {"p256dh": 5, "auth": 7},
            {"p256dh": "P" * 20, "auth": 7},
        ):
            with self.subTest(keys=keys):
                response = self._post({"endpoint": PUSH_OK, "keys": keys})
                self.assertEqual(response.status_code, 400)


WEBAUTHN = {"WEBAUTHN_ENABLED": True, "WEBAUTHN_RP_ID": "wache.example", "WEBAUTHN_ORIGIN": "https://wache.example"}


@override_settings(**WEBAUTHN)
class PasskeyTests(AccountBase):
    def _post(self, name, body, client=None, args=()):
        text = body if isinstance(body, (str, bytes)) else json.dumps(body)
        return (client or Client(raise_request_exception=False)).post(
            reverse(name, args=args), data=text, content_type=JSON
        )

    def _credential(self, user, cid="cred-1"):
        return WebAuthnCredential.objects.create(user=user, credential_id=cid, public_key="pk")

    def test_ausgeschaltet_ist_404(self):
        with override_settings(WEBAUTHN_ENABLED=False):
            self.assertEqual(Client().get(reverse("passkey_login_options")).status_code, 404)
            self.assertEqual(self._post("passkey_login_verify", {}).status_code, 404)

    def test_anmeldung_ohne_herausforderung_oder_mit_muell_ergibt_400(self):
        client = Client(raise_request_exception=False)
        self.assertEqual(self._post("passkey_login_verify", {"credential": {}}, client).status_code, 400)
        self.assertEqual(client.get(reverse("passkey_login_options")).status_code, 200)
        for body in ("{kaputt", "[]", "{}", '{"credential": {"id": "x"}}', '{"credential": "x"}'):
            with self.subTest(body=body):
                self.assertEqual(self._post("passkey_login_verify", body, client).status_code, 400)
        self.assertNotIn("_auth_user_id", client.session)

    def test_zweiter_faktor_ohne_ausstehende_anmeldung(self):
        client = Client(raise_request_exception=False)
        self.assertEqual(client.get(reverse("passkey_mfa_options")).status_code, 400)
        self.assertEqual(self._post("passkey_mfa_verify", {"credential": {}}, client).status_code, 400)

    def test_zweiter_faktor_zaehlt_fehlversuche_und_bricht_ab(self):
        self._credential(self.mara)
        client = Client(raise_request_exception=False)
        session = client.session
        session["mfa_pending_user_id"] = self.mara.pk
        session["webauthn_auth_challenge"] = "abc"
        session.save()
        last = None
        for _ in range(8):
            last = self._post("passkey_mfa_verify", {"credential": {"id": "x"}}, client)
            self.assertEqual(last.status_code, 400)
        self.assertEqual(last.json()["error"], "Zu viele Fehlversuche.")
        self.assertNotIn("mfa_pending_user_id", client.session)
        self.assertEqual(self._post("passkey_mfa_verify", {"credential": {}}, client).status_code, 400)

    def test_registrieren_verlangt_angemeldet_und_frische_anmeldung(self):
        self.assertEqual(Client().get(reverse("passkey_register_options")).status_code, 404)
        self.assertEqual(self._post("passkey_register_verify", {}).status_code, 404)
        client = self._client(self.mara)
        session = client.session
        session["auth_time"] = int(timezone.now().timestamp()) - 3600
        session.save()
        self.assertEqual(client.get(reverse("passkey_register_options")).status_code, 403)
        self.assertEqual(self._post("passkey_register_verify", {"credential": {}}, client).status_code, 403)

    def test_registrieren_ohne_herausforderung_oder_mit_muell_ergibt_400(self):
        client = self._client(self.mara)
        self.assertEqual(self._post("passkey_register_verify", {"credential": {}}, client).status_code, 400)
        self.assertEqual(client.get(reverse("passkey_register_options")).status_code, 200)
        for body in ("{kaputt", "{}", '{"credential": {"id": "x"}, "device_name": 5}', '{"credential": 5}'):
            with self.subTest(body=body):
                self.assertEqual(self._post("passkey_register_verify", body, client).status_code, 400)
        self.assertFalse(WebAuthnCredential.objects.exists())

    def test_entfernen_nur_eigene_passkeys_und_nur_per_post(self):
        mine = self._credential(self.mara, "mine")
        theirs = self._credential(self.lead, "theirs")
        client = self._client(self.mara)
        self.assertEqual(client.get(reverse("passkey_delete", args=[mine.pk])).status_code, 405)
        self.assertEqual(client.post(reverse("passkey_delete", args=[theirs.pk])).status_code, 404)
        self.assertEqual(Client().post(reverse("passkey_delete", args=[mine.pk])).status_code, 404)
        response = client.post(reverse("passkey_delete", args=[mine.pk]))
        self.assertRedirects(response, reverse("mfa_setup"), fetch_redirect_response=False)
        self.assertFalse(WebAuthnCredential.objects.filter(pk=mine.pk).exists())
        self.assertTrue(WebAuthnCredential.objects.filter(pk=theirs.pk).exists())
        event = AuditEvent.objects.get(action="webauthn.deleted")
        self.assertEqual(event.actor, self.mara)

    def test_entfernen_mit_veralteter_anmeldung_meldet_ab_und_behaelt_den_passkey(self):
        mine = self._credential(self.mara, "mine")
        client = self._client(self.mara)
        session = client.session
        session["auth_time"] = int(timezone.now().timestamp()) - 3600
        session.save()
        response = client.post(reverse("passkey_delete", args=[mine.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        self.assertTrue(WebAuthnCredential.objects.filter(pk=mine.pk).exists())
        self.assertNotIn("_auth_user_id", client.session)

    @override_settings(MFA_REQUIRED=True)
    def test_letzter_zweiter_faktor_darf_bei_mfa_pflicht_nicht_entfernt_werden(self):
        only = self._credential(self.mara, "only")
        response = self._client(self.mara).post(reverse("passkey_delete", args=[only.pk]))
        self.assertRedirects(response, reverse("mfa_setup"), fetch_redirect_response=False)
        self.assertTrue(WebAuthnCredential.objects.filter(pk=only.pk).exists())
        self.assertFalse(AuditEvent.objects.filter(action="webauthn.deleted").exists())
        second = self._credential(self.mara, "second")
        self._client(self.mara).post(reverse("passkey_delete", args=[only.pk]))
        self.assertEqual(list(WebAuthnCredential.objects.values_list("pk", flat=True)), [second.pk])

    # FEHLER: _json_body prüft nicht auf JSON-Objekt (anders als secure_views und api.views);
    # Listen, Zahlen, Wahrheitswerte oder Zeichenketten führen in push_settings (:277),
    # passkey_login_verify (:146), passkey_mfa_verify (:185) und passkey_register_verify (:222)
    # zu AttributeError/TypeError → HTTP 500 (passkey_login_verify ist ohne Anmeldung erreichbar).
    # core/account_views.py:49
    @unittest.expectedFailure
    @override_settings(**PUSH_SETTINGS)
    def test_nicht_objekt_json_ergibt_400(self):
        push_client = self._client(self.mara)
        login_client = Client(raise_request_exception=False)
        login_client.get(reverse("passkey_login_options"))
        mfa_client = Client(raise_request_exception=False)
        session = mfa_client.session
        session["mfa_pending_user_id"] = self.mara.pk
        session["webauthn_auth_challenge"] = "abc"
        session.save()
        reg_client = self._client(self.mara)
        reg_client.get(reverse("passkey_register_options"))
        for text in ("[1]", "5", "true", "1.5", '"credential"'):
            with self.subTest(view="push_settings", body=text):
                self.assertEqual(self._post("push_settings", text, push_client).status_code, 400)
            with self.subTest(view="passkey_login_verify", body=text):
                self.assertEqual(self._post("passkey_login_verify", text, login_client).status_code, 400)
            with self.subTest(view="passkey_mfa_verify", body=text):
                self.assertEqual(self._post("passkey_mfa_verify", text, mfa_client).status_code, 400)
            with self.subTest(view="passkey_register_verify", body=text):
                self.assertEqual(self._post("passkey_register_verify", text, reg_client).status_code, 400)

    # FEHLER: _json_body fängt UnicodeDecodeError nicht ab (anders als secure_views und
    # api.views); ungültiges UTF-8 führt in push_settings und den Passkey-Endpunkten
    # (inkl. unangemeldet erreichbarem passkey_login_verify) zu HTTP 500 statt 400.
    # core/account_views.py:49
    @unittest.expectedFailure
    @override_settings(**PUSH_SETTINGS)
    def test_ungueltiges_utf8_ergibt_400(self):
        push_client = self._client(self.mara)
        login_client = Client(raise_request_exception=False)
        login_client.get(reverse("passkey_login_options"))
        mfa_client = Client(raise_request_exception=False)
        session = mfa_client.session
        session["mfa_pending_user_id"] = self.mara.pk
        session["webauthn_auth_challenge"] = "abc"
        session.save()
        reg_client = self._client(self.mara)
        reg_client.get(reverse("passkey_register_options"))
        for name, client in (
            ("push_settings", push_client),
            ("passkey_login_verify", login_client),
            ("passkey_mfa_verify", mfa_client),
            ("passkey_register_verify", reg_client),
        ):
            with self.subTest(view=name):
                self.assertEqual(self._post(name, b"\xff\xfe", client).status_code, 400)


class MobilQrTests(AccountBase):
    def test_qr_nur_angemeldet_und_als_png(self):
        url = reverse("mobile_setup_qr")
        response = Client().get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])
        png = self._client(self.mara).get(url)
        self.assertEqual(png.status_code, 200)
        self.assertEqual(png["Content-Type"], "image/png")
        self.assertTrue(png.content.startswith(b"\x89PNG"))
        self.assertEqual(self._client(self.mara).post(url).status_code, 405)
