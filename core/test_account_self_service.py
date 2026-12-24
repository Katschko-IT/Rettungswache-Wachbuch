"""Jede Person pflegt ihr eigenes Konto selbst: im Web und über die Token-API."""

from __future__ import annotations

import base64
import json
import struct
import zlib
from io import BytesIO

import pyotp
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.api.views import DEFAULT_MOBILE_SCOPES, generate_api_token
from core.auth_session import SESSION_KEY_AUTH_TIME
from core.crypto_at_rest import decrypt_secret, encrypt_secret
from core.models import ApiToken, AuditEvent, Membership, Station, TotpDevice, UserProfile, WebAuthnCredential
from core.site_profile import SiteProfile
from core.terminal import set_station_code

PASSWORD = "Altes-Passwort-77x"
NEW_PASSWORD = "Neues-Passwort-88y"
WEBAUTHN = {"WEBAUTHN_ENABLED": True, "WEBAUTHN_RP_ID": "testserver", "WEBAUTHN_ORIGIN": "http://testserver"}


def phone_photo(size=(400, 300), orientation=6) -> bytes:
    """Querformat-Pixel (links rot, rechts blau) mit EXIF-Drehung und Aufnahmeort."""
    image = Image.new("RGB", size, (0, 0, 255))
    image.paste((255, 0, 0), (0, 0, size[0] // 2, size[1]))
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "GEHEIMKAMERA"
    exif.get_ifd(0x8825)[1] = "N"
    out = BytesIO()
    image.save(out, "JPEG", quality=95, exif=exif)
    return out.getvalue()


def png_claiming(width, height) -> bytes:
    """Winzige PNG-Datei, die riesige Maße behauptet."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0")) + chunk(b"IEND", b"")


class AccountBase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", city="Nordstadt")
        self.mara = self.person("mara")
        self.ben = self.person("ben")

    def person(self, name, role=Membership.Role.MEMBER):
        user = User.objects.create_user(name, password=PASSWORD, first_name=name.title(), email=f"{name}@example.org")
        Membership.objects.create(user=user, station=self.station, role=role)
        return user

    def token(self, user, scopes=None):
        raw, token_hash, prefix = generate_api_token()
        ApiToken.objects.create(
            user=user,
            label="App",
            token_prefix=prefix,
            token_hash=token_hash,
            scopes=list(DEFAULT_MOBILE_SCOPES) if scopes is None else scopes,
        )
        return raw

    def api(self, method, name, raw, body=None):
        return getattr(Client(), method)(
            reverse(name),
            data=json.dumps(body) if body is not None else "",
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {raw}",
        )


class WebAccountTests(AccountBase):
    def test_every_role_opens_and_changes_the_own_account(self):
        for role in Membership.Role.values:
            with self.subTest(role):
                user = self.person(f"rolle-{role}", role)
                self.client.force_login(user)
                page = self.client.get(reverse("account_home"))
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, f'class="icon-button account-button" href="{reverse("account_home")}"')
                self.assertContains(page, reverse("mfa_setup"))
                data = {
                    "action": "profile",
                    "profile-first_name": "Neu",
                    "profile-last_name": "Name",
                    "profile-email": "neu@example.org",
                    "profile-current_password": PASSWORD,
                }
                self.assertRedirects(self.client.post(reverse("account_home"), data), reverse("account_home"))
                user.refresh_from_db()
                self.assertEqual((user.first_name, user.last_name), ("Neu", "Name"))
                self.assertEqual(self.change_password().status_code, 302)
                user.refresh_from_db()
                self.assertTrue(user.check_password(NEW_PASSWORD))

    def change_password(self, old=PASSWORD):
        return self.client.post(
            reverse("account_home"),
            {
                "action": "password",
                "password-old_password": old,
                "password-new_password1": NEW_PASSWORD,
                "password-new_password2": NEW_PASSWORD,
            },
        )

    def test_username_role_and_other_accounts_cannot_be_changed(self):
        self.client.force_login(self.mara)
        self.client.post(
            reverse("account_home"),
            {
                "action": "profile",
                "profile-first_name": "Maria",
                "profile-email": "mara@example.org",
                "profile-username": "chef",
                "profile-is_superuser": "on",
                "username": "chef",
                "user": self.ben.pk,
                "user_id": self.ben.pk,
            },
        )
        self.mara.refresh_from_db()
        self.ben.refresh_from_db()
        self.assertEqual((self.mara.username, self.mara.first_name), ("mara", "Maria"))
        self.assertFalse(self.mara.is_superuser)
        self.assertEqual(self.ben.first_name, "Ben")

    def test_profile_audit_names_fields_but_no_values(self):
        self.client.force_login(self.mara)
        self.client.post(
            reverse("account_home"),
            {
                "action": "profile",
                "profile-first_name": "Mara",
                "profile-email": "privat@example.org",
                "profile-current_password": PASSWORD,
            },
        )
        event = AuditEvent.objects.get(action="profile.updated")
        self.assertEqual(event.metadata, {"fields": ["email"]})

    def test_password_change_ends_other_sessions_and_is_rate_limited(self):
        other = Client()
        other.force_login(self.mara)
        self.client.force_login(self.mara)
        self.change_password()
        self.assertEqual(self.client.get(reverse("account_home")).status_code, 200)
        self.assertRedirects(
            other.get(reverse("account_home")),
            f"{reverse('login')}?next={reverse('account_home')}",
            fetch_redirect_response=False,
        )
        for _ in range(9):
            self.change_password(old="falsch")
        limited = self.change_password(old=NEW_PASSWORD)
        self.assertRedirects(limited, reverse("account_home"), fetch_redirect_response=False)
        self.assertEqual(AuditEvent.objects.filter(action="account.password_changed").count(), 1)

    def test_new_email_needs_the_current_password(self):
        """An die Adresse geht das Einmalpasswort (core/password_reset.py)."""
        self.client.force_login(self.mara)
        data = {"action": "profile", "profile-first_name": "Maria"}
        for email in ("angreifer@example.org", ""):
            for password in ("", "falsch"):
                with self.subTest(email=email, password=password):
                    response = self.client.post(
                        reverse("account_home"),
                        data | {"profile-email": email, "profile-current_password": password},
                    )
                    self.assertIn("current_password", response.context["profile_form"].errors)
        self.mara.refresh_from_db()
        self.assertEqual((self.mara.email, self.mara.first_name), ("mara@example.org", "Mara"))
        # Namen ändern sich ohne Passwort.
        self.client.post(reverse("account_home"), data | {"profile-email": "mara@example.org"})
        self.mara.refresh_from_db()
        self.assertEqual(self.mara.first_name, "Maria")

    def test_open_one_time_password_ends_with_new_email_and_new_password(self):
        from core.password_reset import issue_code
        from core.password_reset_models import OneTimePassword

        self.client.force_login(self.mara)
        issue_code(self.mara)
        self.client.post(
            reverse("account_home"),
            {
                "action": "profile",
                "profile-first_name": "Mara",
                "profile-email": "neu@example.org",
                "profile-current_password": PASSWORD,
            },
        )
        self.assertFalse(OneTimePassword.objects.exists())
        issue_code(self.mara)
        self.change_password()
        self.assertFalse(OneTimePassword.objects.exists())

    def test_rotated_phone_photo_is_stored_upright_without_metadata(self):
        self.client.force_login(self.mara)
        upload = SimpleUploadedFile("foto.jpg", phone_photo(), "image/jpeg")
        self.client.post(reverse("account_home"), {"action": "avatar", "avatar-avatar": upload})
        profile = UserProfile.for_user(self.mara)
        stored = bytes(profile.avatar)
        image = Image.open(BytesIO(stored)).convert("RGB")
        self.assertEqual(image.size, (192, 192))
        # Orientierung 6: die linke (rote) Hälfte gehört nach oben.
        self.assertGreater(image.getpixel((96, 30))[0], 200)
        self.assertGreater(image.getpixel((96, 160))[2], 200)
        self.assertNotIn(b"GEHEIMKAMERA", stored)
        self.assertNotIn(b"Exif", stored)
        # Neue Adresse nach jeder Änderung, sonst zeigt der Browser minutenlang das alte Bild.
        page = self.client.get(reverse("account_home"))
        self.assertContains(page, f"?v={int(profile.avatar_updated_at.timestamp())}")
        self.assertContains(page, "core/avatar_upload.js")

    @override_settings(DEMO_MODE=True, DEMO_SANDBOX=False)
    def test_shared_demo_account_cannot_be_changed_for_everyone(self):
        user = self.person("demo-admin", Membership.Role.ADMIN)
        self.client.force_login(user)
        self.change_password()
        user.refresh_from_db()
        self.assertTrue(user.check_password(PASSWORD))

    @override_settings(DEMO_MODE=True, DEMO_SANDBOX=False, **WEBAUTHN)
    def test_shared_demo_account_cannot_get_a_second_factor(self):
        """Sonst sperrt der erste Besucher alle anderen aus."""
        self.client.force_login(self.person("demo-admin", Membership.Role.ADMIN))
        self.assertNotContains(self.client.get(reverse("account_home")), reverse("mfa_setup"))
        for method, name in (
            ("get", "mfa_setup"),
            ("get", "mfa_authenticator"),
            ("post", "mfa_disable"),
            ("get", "passkey_register_options"),
            ("post", "passkey_register_verify"),
        ):
            with self.subTest(name):
                self.assertEqual(getattr(self.client, method)(reverse(name)).status_code, 403)
        self.assertFalse(TotpDevice.objects.exists())

    def test_django_admin_has_no_second_way_to_change_the_password(self):
        """Dort fehlten Versuchsgrenze und das Ende der App-Tokens."""
        admin = self.person("chef", Membership.Role.ADMIN)
        User.objects.filter(pk=admin.pk).update(is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        response = self.client.post(
            reverse("admin:password_change"),
            {"old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD},
        )
        self.assertRedirects(response, reverse("account_home"))
        admin.refresh_from_db()
        self.assertTrue(admin.check_password(PASSWORD))

    def test_avatar_uploads_are_limited_together_with_the_app(self):
        self.client.force_login(self.mara)
        raw = self.token(self.mara)
        for _ in range(10):
            self.client.post(reverse("account_home"), {"action": "avatar"})
        upload = SimpleUploadedFile("foto.jpg", phone_photo(), "image/jpeg")
        response = self.client.post(reverse("account_home"), {"action": "avatar", "avatar-avatar": upload})
        self.assertRedirects(response, reverse("account_home"))
        self.assertFalse(UserProfile.for_user(self.mara).has_avatar)
        self.assertEqual(self.api("post", "api_v1_me_avatar", raw, {}).status_code, 429)

    def test_auditor_gets_no_link_into_a_forbidden_page(self):
        self.client.force_login(self.person("pruefer", Membership.Role.AUDITOR))
        with self.settings(WEB_PUSH_ENABLED=True, VAPID_PUBLIC_KEY="x", VAPID_PRIVATE_KEY="y"):
            self.assertNotContains(self.client.get(reverse("account_home")), reverse("push_settings"))


@override_settings(**WEBAUTHN)
class AuthenticatorChangeTests(AccountBase):
    def setUp(self):
        super().setUp()
        self.secret = pyotp.random_base32()
        SiteProfile.objects.update_or_create(pk=1, defaults={"mfa_required": True})
        self.client.force_login(self.mara)

    def add_totp(self):
        TotpDevice.objects.create(
            user=self.mara, secret=encrypt_secret(self.secret), is_confirmed=True, confirmed_at=timezone.now()
        )

    def add_passkey(self):
        return WebAuthnCredential.objects.create(user=self.mara, credential_id="cred", public_key="pk")

    def stored_secret(self):
        return decrypt_secret(TotpDevice.objects.get(user=self.mara).secret)

    def test_move_to_new_phone_while_second_factor_is_required(self):
        self.add_totp()
        self.assertContains(self.client.get(reverse("mfa_setup")), reverse("mfa_authenticator"))
        page = self.client.get(reverse("mfa_authenticator"))
        new_secret = page.context["secret"]
        self.assertNotEqual(new_secret, self.secret)
        self.assertIn("no-store", page["Cache-Control"])
        self.assertNotIn(new_secret, str(dict(self.client.session)))
        # Falscher Code: Das alte Gerät gilt weiter, der angezeigte QR-Code bleibt gleich.
        wrong = self.client.post(reverse("mfa_authenticator"), {"token": "000000"})
        self.assertEqual(wrong.context["secret"], new_secret)
        self.assertEqual(self.stored_secret(), self.secret)
        done = self.client.post(reverse("mfa_authenticator"), {"token": pyotp.TOTP(new_secret).now()})
        self.assertRedirects(done, reverse("mfa_setup"))
        self.assertEqual(self.stored_secret(), new_secret)
        self.assertTrue(AuditEvent.objects.filter(action="mfa.totp_replaced", actor=self.mara).exists())

    def test_change_needs_a_fresh_login(self):
        self.add_totp()
        session = self.client.session
        session[SESSION_KEY_AUTH_TIME] = int(timezone.now().timestamp()) - 3600
        session.save()
        response = self.client.get(reverse("mfa_authenticator"))
        self.assertTrue(response.url.startswith(reverse("login")))
        self.assertEqual(self.stored_secret(), self.secret)

    def test_first_setup_needs_a_fresh_login(self):
        session = self.client.session
        session[SESSION_KEY_AUTH_TIME] = int(timezone.now().timestamp()) - 3600
        session.save()
        response = self.client.get(reverse("mfa_setup"))
        self.assertTrue(response.url.startswith(reverse("login")))
        self.assertFalse(TotpDevice.objects.exists())

    def test_without_any_factor_leads_to_first_setup(self):
        self.assertRedirects(self.client.get(reverse("mfa_authenticator")), reverse("mfa_setup"))

    def test_passkey_only_account_can_add_and_remove_authenticator(self):
        self.add_passkey()
        page = self.client.get(reverse("mfa_authenticator"))
        self.client.post(reverse("mfa_authenticator"), {"token": pyotp.TOTP(page.context["secret"]).now()})
        self.assertTrue(TotpDevice.objects.filter(user=self.mara, is_confirmed=True).exists())
        self.client.post(reverse("mfa_disable"), {"factor": "totp"})
        self.assertFalse(TotpDevice.objects.exists())
        self.assertTrue(WebAuthnCredential.objects.filter(user=self.mara).exists())

    def test_last_factor_stays_when_required(self):
        self.add_totp()
        self.client.post(reverse("mfa_disable"), {"factor": "totp"})
        self.client.post(reverse("mfa_disable"))
        self.assertTrue(TotpDevice.objects.filter(user=self.mara).exists())
        page = self.client.get(reverse("mfa_setup"))
        self.assertNotContains(page, reverse("mfa_disable"))


class AccountApiTests(AccountBase):
    def setUp(self):
        super().setUp()
        self.raw = self.token(self.mara)

    def test_profile_read_and_partial_change(self):
        data = self.api("get", "api_v1_me_profile", self.raw).json()
        self.assertEqual(data["user"]["email"], "mara@example.org")
        self.assertEqual(data["avatar"], {"exists": False, "updated_at": None, "url": "/api/v1/me/profilbild/"})
        self.assertTrue(data["can_edit"])
        changed = self.api("patch", "api_v1_me_profile", self.raw, {"last_name": "Muster"})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["user"]["last_name"], "Muster")
        self.mara.refresh_from_db()
        self.ben.refresh_from_db()
        self.assertEqual((self.mara.first_name, self.mara.last_name), ("Mara", "Muster"))
        self.assertEqual(self.ben.last_name, "")

    def test_new_email_needs_the_current_password(self):
        """Ein gestohlenes Token darf die Adresse für „Passwort vergessen?“ nicht umlenken."""
        body = {"email": "angreifer@example.org"}
        for extra in ({}, {"current_password": "falsch"}):
            response = self.api("patch", "api_v1_me_profile", self.raw, body | extra)
            self.assertEqual(response.status_code, 422)
            self.assertIn("current_password", response.content.decode())
        self.mara.refresh_from_db()
        self.assertEqual(self.mara.email, "mara@example.org")
        ok = self.api(
            "patch", "api_v1_me_profile", self.raw, {"email": "neu@example.org", "current_password": PASSWORD}
        )
        self.assertEqual(ok.json()["user"]["email"], "neu@example.org")
        for _ in range(8):
            self.api("patch", "api_v1_me_profile", self.raw, body | {"current_password": "falsch"})
        limited = self.api("patch", "api_v1_me_profile", self.raw, body | {"current_password": PASSWORD})
        self.assertEqual((limited.status_code, limited["Retry-After"]), (429, "900"))

    def test_auditor_and_cashier_manage_their_own_account(self):
        for role in (Membership.Role.AUDITOR, Membership.Role.CASHIER):
            with self.subTest(role):
                raw = self.token(self.person(f"api-{role}", role))
                self.assertEqual(self.api("get", "api_v1_me_profile", raw).status_code, 200)
                self.assertEqual(self.api("patch", "api_v1_me_profile", raw, {"first_name": "Neu"}).status_code, 200)

    def test_profile_rejects_foreign_fields_and_bad_values(self):
        before = User.objects.filter(pk=self.mara.pk).values().get()
        for body in (
            {"username": "chef"},
            {"role": "admin", "first_name": "X"},
            {"id": self.ben.pk, "first_name": "X"},
            {"email": "kein-mail"},
            {"first_name": 5},
            {"first_name": None},
            {"first_name": "\ud800"},
            {"email": "neu@example.org", "current_password": "\ud800"},
            {"first_name": "x" * 151},
        ):
            with self.subTest(body):
                response = self.api("patch", "api_v1_me_profile", self.raw, body)
                self.assertEqual(response.status_code, 422)
                self.assertTrue(response.json()["error"].get("fields") or response.json().get("fields"))
        for body in ({}, [1]):
            self.assertEqual(self.api("patch", "api_v1_me_profile", self.raw, body).status_code, 400)
        self.assertEqual(User.objects.filter(pk=self.mara.pk).values().get(), before)

    def test_old_token_without_write_scope_reads_only(self):
        raw = self.token(self.mara, scopes=["read:me"])
        self.assertFalse(self.api("get", "api_v1_me_profile", raw).json()["can_edit"])
        for method, name, body in (
            ("patch", "api_v1_me_profile", {"first_name": "X"}),
            ("post", "api_v1_me_avatar", {}),
            ("delete", "api_v1_me_avatar", None),
            ("post", "api_v1_me_password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
        ):
            with self.subTest(name):
                self.assertEqual(self.api(method, name, raw, body).status_code, 403)
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password(PASSWORD))

    def test_no_access_without_token_or_with_web_session(self):
        self.client.force_login(self.mara)
        for name in ("api_v1_me_profile", "api_v1_me_avatar"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 401)

    def test_me_stays_without_email(self):
        """Clients speichern /me/ offline; die E-Mail darf dort nicht stehen."""
        self.assertNotIn("example.org", self.api("get", "api_v1_me", self.raw).content.decode())

    @override_settings(**WEBAUTHN)
    def test_two_factor_is_visible_but_not_changeable(self):
        TotpDevice.objects.create(user=self.mara, secret=encrypt_secret("GEHEIM"), is_confirmed=True)
        WebAuthnCredential.objects.create(user=self.mara, credential_id="cred", public_key="pk")
        response = self.api("get", "api_v1_me_profile", self.raw)
        self.assertEqual(
            response.json()["two_factor"],
            {
                "available": True,
                "enabled": True,
                "authenticator": True,
                "passkey_count": 1,
                "required": False,
                "manage_url": "/konto/mfa/",
            },
        )
        self.assertNotIn("GEHEIM", response.content.decode())
        self.assertEqual(
            self.api("patch", "api_v1_me_profile", self.raw, {"two_factor": {"enabled": False}}).status_code, 422
        )
        for name in ("mfa_disable", "mfa_authenticator", "mfa_setup"):
            self.api("post", name, self.raw, {})
        self.assertTrue(TotpDevice.objects.filter(user=self.mara).exists())
        self.assertTrue(WebAuthnCredential.objects.filter(user=self.mara).exists())

    # --- Passwort ---------------------------------------------------------

    def change(self, raw=None, current=PASSWORD, new=NEW_PASSWORD):
        return self.api(
            "post", "api_v1_me_password", raw or self.raw, {"current_password": current, "new_password": new}
        )

    def test_password_change_keeps_calling_app_and_ends_everything_else(self):
        second = self.token(self.mara)
        colleague = self.token(self.ben)
        self.client.force_login(self.mara)
        response = self.change()
        self.assertEqual(response.json(), {"ok": True, "token_kept": True, "revoked_tokens": 1})
        self.assertEqual(self.api("get", "api_v1_me_profile", self.raw).status_code, 200)
        self.assertEqual(self.api("get", "api_v1_me_profile", second).status_code, 401)
        self.assertEqual(self.api("get", "api_v1_me_profile", colleague).status_code, 200)
        self.assertEqual(self.client.get(reverse("account_home")).status_code, 302)
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password(NEW_PASSWORD))
        text = str(list(AuditEvent.objects.values_list("metadata", flat=True)))
        self.assertNotIn(NEW_PASSWORD, text)

    def test_wrong_current_or_weak_new_password_changes_nothing(self):
        wrong = self.change(current="falsch")
        self.assertEqual(wrong.status_code, 422)
        self.assertIn("current_password", wrong.content.decode())
        self.assertIn("new_password", self.change(new="12345678").content.decode())
        self.assertEqual(self.change(current="").status_code, 400)
        self.assertEqual(self.change(new=["x"]).status_code, 400)
        # Halbes Unicode-Zeichen: gültiges JSON, aber nicht speicherbar (vorher 500).
        self.assertEqual(self.change(current="\ud800").status_code, 400)
        self.assertEqual(self.change(new=NEW_PASSWORD + "\ud800").status_code, 400)
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password(PASSWORD))
        self.assertTrue(ApiToken.objects.get(user=self.mara).is_active)

    def test_guessing_the_current_password_is_limited_across_tokens(self):
        second = self.token(self.mara)
        for index in range(10):
            self.assertEqual(self.change(raw=second if index % 2 else self.raw, current="falsch").status_code, 422)
        limited = self.change()
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited["Retry-After"], "900")
        self.mara.refresh_from_db()
        self.assertTrue(self.mara.check_password(PASSWORD))

    # --- Profilbild -------------------------------------------------------

    def upload(self, raw_image, content_type="image/jpeg"):
        return self.api(
            "post",
            "api_v1_me_avatar",
            self.raw,
            {"content_type": content_type, "data_base64": base64.b64encode(raw_image).decode()},
        )

    def test_avatar_upload_read_and_delete(self):
        self.assertEqual(self.api("get", "api_v1_me_avatar", self.raw).status_code, 404)
        created = self.upload(phone_photo())
        self.assertEqual(created.status_code, 201)
        self.assertTrue(created.json()["avatar"]["exists"])
        image = self.api("get", "api_v1_me_avatar", self.raw)
        self.assertEqual((image["Content-Type"], image["Cache-Control"]), ("image/jpeg", "private, no-store"))
        self.assertNotIn(b"GEHEIMKAMERA", image.content)
        self.assertEqual(self.api("get", "api_v1_me_avatar", self.token(self.ben)).status_code, 404)
        for _ in range(2):
            self.assertFalse(self.api("delete", "api_v1_me_avatar", self.raw).json()["avatar"]["exists"])
        self.assertEqual(AuditEvent.objects.filter(action="profile.avatar_cleared").count(), 1)

    def test_image_attacks_are_rejected(self):
        gif = BytesIO()
        Image.new("RGB", (10, 10)).save(gif, "GIF")
        cases = {
            "SVG": (b"<svg onload='alert(1)'/>", "image/svg+xml", 415),
            "HTML als JPEG": (b"<script>alert(1)</script>", "image/jpeg", 415),
            "GIF als JPEG": (gif.getvalue(), "image/jpeg", 415),
            "abgeschnitten": (phone_photo()[:900], "image/jpeg", 415),
            "Pixelbombe": (png_claiming(6000, 6000), "image/png", 422),
            "riesige Pixelbombe": (png_claiming(60000, 60000), "image/png", 415),
            "zu groß": (phone_photo() + b"\0" * (2 * 1024 * 1024), "image/jpeg", 413),
        }
        for label, (data, content_type, status) in cases.items():
            with self.subTest(label):
                self.assertEqual(self.upload(data, content_type).status_code, status)
        bad = self.api("post", "api_v1_me_avatar", self.raw, {"content_type": "image/png", "data_base64": "%%%"})
        self.assertEqual(bad.status_code, 422)
        self.assertFalse(UserProfile.for_user(self.mara).has_avatar)

    # --- Dienstkonto und Demo ---------------------------------------------

    def test_terminal_service_account_cannot_be_changed(self):
        service = set_station_code(self.station, "4826", set_by=self.mara).service_user
        raw = self.token(service)
        self.assertFalse(self.api("get", "api_v1_me_profile", raw).json()["can_edit"])
        for method, name, body in (
            ("patch", "api_v1_me_profile", {"first_name": "X"}),
            ("post", "api_v1_me_avatar", {}),
            ("delete", "api_v1_me_avatar", None),
            ("post", "api_v1_me_password", {"current_password": "x", "new_password": NEW_PASSWORD}),
        ):
            with self.subTest(name):
                self.assertEqual(self.api(method, name, raw, body).status_code, 403)
        service.refresh_from_db()
        self.assertFalse(service.has_usable_password())

    @override_settings(DEMO_MODE=True, DEMO_SANDBOX=True)
    def test_demo_visit_account_has_no_app_access(self):
        from core.demo_sandbox import create_sandbox

        _sandbox, users = create_sandbox()
        user = next(iter(users.values()))
        self.assertEqual(self.api("get", "api_v1_me_profile", self.token(user)).status_code, 403)
