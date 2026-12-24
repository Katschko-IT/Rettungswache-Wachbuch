"""„Passwort vergessen?“: Einmalpasswort per E-Mail oder persönlich vom Master-Admin."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from unittest import mock

import pyotp
from axes.models import AccessAttempt
from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import password_reset
from core.crypto_at_rest import encrypt_secret
from core.management.commands.housekeeping import run_housekeeping
from core.management.commands.notify_crew import send_account_mail
from core.models import (
    ApiToken,
    AuditEvent,
    Membership,
    Station,
    TotpDevice,
    UserCryptoIdentity,
)
from core.password_reset_models import AccountMail, OneTimePassword
from core.terminal import create_pairing, set_station_code

MAIL_ON = {"EMAIL_HOST": "smtp.example.org", "DEMO_SANDBOX": False, "MFA_REQUIRED": False}
OLD = "Altes-Passwort-2026"
NEW = "Ganz-Neues-Passwort-77"
CODE_RE = re.compile(r"^[a-z2-9]{6}-[a-z2-9]{6}-[a-z2-9]{6}$", re.MULTILINE)


@override_settings(**MAIL_ON)
class ResetTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(name="Resetwache", slug="resetwache")
        cls.admin = cls.person("chefin", Membership.Role.ADMIN)
        cls.user = cls.person("mia", Membership.Role.MEMBER)

    @classmethod
    def person(cls, name, role=Membership.Role.MEMBER, *, email=None, station=None, **extra):
        email = f"{name}@example.org" if email is None else email
        user = User.objects.create_user(name, email, OLD, first_name=name.title(), **extra)
        Membership.objects.create(user=user, station=station or cls.station, role=role)
        return user

    def setUp(self):
        self.login_url = reverse("login")
        self.forgot = reverse("password_reset_request")

    def ask(self, identifier, client=None, **extra):
        return (client or self.client).post(self.forgot, {"identifier": identifier}, **extra)

    def code_for(self, identifier="mia"):
        mail.outbox.clear()
        password_reset.queue_reset_request(identifier)
        password_reset.deliver_account_mail()
        # Daneben kann ein Hinweis („Passwort geändert“) unterwegs sein.
        (match,) = [found for message in mail.outbox if (found := CODE_RE.search(message.body))]
        return match.group(0)

    def sign_in(self, username, password, client=None):
        return (client or self.client).post(self.login_url, {"username": username, "password": password})

    def logged_in(self, client=None):
        return "_auth_user_id" in (client or self.client).session

    def factor(self, user):
        secret = pyotp.random_base32()
        TotpDevice.objects.update_or_create(
            user=user,
            defaults={"secret": encrypt_secret(secret), "is_confirmed": True, "confirmed_at": timezone.now()},
        )
        return secret


class RequestPageTests(ResetTestCase):
    def test_login_page_links_to_the_form(self):
        self.assertContains(self.client.get(self.login_url), self.forgot)
        page = self.client.get(self.forgot)
        self.assertContains(page, 'name="identifier"')
        self.assertContains(page, "eigene Passphrase")

    def test_answer_is_the_same_with_and_without_account(self):
        self.person("inaktiv", is_active=False)
        self.person("ohne", email="")
        answers = set()
        for index, name in enumerate(["mia", "MIA@example.org", "niemand@example.org", "inaktiv", "ohne", "chefin"]):
            with self.assertNumQueries(8):
                response = self.ask(name, REMOTE_ADDR=f"192.0.2.{index + 1}")
            answers.add((response.status_code, response["Location"]))
            page = self.client.get(response["Location"])
            self.assertContains(page, "Wenn die Angabe zu genau einem Konto")
        self.assertEqual(len(answers), 1)
        # Die Anfrage selbst verschickt und prüft nichts.
        self.assertEqual(mail.outbox, [])
        self.assertFalse(OneTimePassword.objects.exists())
        self.assertEqual(AccountMail.objects.count(), 6)

    def test_without_mail_the_page_points_to_the_admin(self):
        with override_settings(EMAIL_HOST=""):
            for response in (self.client.get(self.forgot), self.ask("mia")):
                self.assertContains(response, "verschickt keine E-Mails")
                self.assertNotContains(response, 'name="identifier"')
        self.assertFalse(AccountMail.objects.exists())

    def test_limit_per_address(self):
        for _ in range(5):
            self.assertEqual(self.ask("mia").status_code, 302)
        self.assertEqual(self.ask("niemand").status_code, 429)
        self.assertEqual(self.ask("mia", REMOTE_ADDR="198.51.100.7").status_code, 302)

    def test_full_queue_is_not_extended(self):
        with mock.patch.object(password_reset, "MAX_PENDING_REQUESTS", 1):
            self.ask("mia")
            self.assertEqual(self.ask("mia").status_code, 429)
        self.assertEqual(AccountMail.objects.count(), 1)

    def test_signed_in_people_go_to_their_account(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(self.forgot), reverse("account_home"))

    def test_the_page_is_not_offered_in_the_public_demo(self):
        with override_settings(DEMO_SANDBOX=True):
            self.assertNotContains(self.client.get(self.login_url), self.forgot)
            self.assertContains(self.client.get(self.forgot), "verschickt keine E-Mails")


class DeliveryTests(ResetTestCase):
    def test_mail_contains_the_code_and_no_personal_data(self):
        code = self.code_for("Mia@Example.org")
        message = mail.outbox[0]
        self.assertEqual(message.to, ["mia@example.org"])
        for unwanted in ("http", "mia", "Mia", self.station.name, OLD):
            self.assertNotIn(unwanted, message.body)
        self.assertIn("ignoriere diese E-Mail", message.body)
        row = OneTimePassword.objects.get(user=self.user)
        self.assertNotIn(code, row.code_hash)
        self.assertEqual(row.code_hash, password_reset.hash_code(code))
        self.assertAlmostEqual(row.expires_at, timezone.now() + timedelta(minutes=30), delta=timedelta(seconds=20))
        self.assertFalse(AccountMail.objects.exists())
        event = AuditEvent.objects.get(action="password_reset.requested")
        self.assertIsNone(event.actor)
        self.assertEqual(event.metadata, {"via": "web"})

    def test_code_is_strong_and_easy_to_type(self):
        codes = {password_reset.generate_code() for _ in range(200)}
        self.assertEqual(len(codes), 200)
        self.assertGreaterEqual(len(password_reset.CODE_ALPHABET) ** 18, 2**80)
        self.assertFalse(set("ilo01") & set(password_reset.CODE_ALPHABET))
        code = codes.pop()
        self.assertEqual(
            password_reset.hash_code(code), password_reset.hash_code(f" {code.upper().replace('-', ' ')}\n")
        )

    def test_no_mail_for_accounts_that_must_not_get_one(self):
        self.person("inaktiv", is_active=False)
        self.person("ohne", email="")
        invited = User.objects.create_user("neu", "neu@example.org", None, is_active=False)
        self.assertFalse(invited.has_usable_password())
        User.objects.create_user("sso", "sso@example.org", None)
        service = set_station_code(self.station, "4711", set_by=self.admin).service_user
        User.objects.filter(pk=service.pk).update(email="terminal@example.org")
        for name in ("inaktiv", "ohne", "neu", "sso", service.username, "terminal@example.org", "niemand"):
            password_reset.queue_reset_request(name)
        for _ in range(3):
            password_reset.deliver_account_mail()
        self.assertEqual(mail.outbox, [])
        self.assertFalse(OneTimePassword.objects.exists())
        self.assertFalse(AccountMail.objects.exists())

    @override_settings(DEMO_MODE=True)
    def test_shared_demo_accounts_get_nothing(self):
        self.person("demo-schicht")
        password_reset.queue_reset_request("demo-schicht")
        password_reset.deliver_account_mail()
        self.assertEqual(mail.outbox, [])

    def test_admins_need_a_second_factor(self):
        superuser = User.objects.create_superuser("root", "root@example.org", OLD)
        for user in (self.admin, superuser):
            with self.subTest(user=user.username):
                mail.outbox.clear()
                password_reset.queue_reset_request(user.username)
                password_reset.deliver_account_mail()
                self.assertIn("keinen zweiten Faktor", mail.outbox[0].body)
                self.assertIsNone(CODE_RE.search(mail.outbox[0].body))
                self.assertFalse(OneTimePassword.objects.filter(user=user).exists())
                self.factor(user)
                self.code_for(user.username)

    def test_shared_address_gets_a_hint_but_no_code(self):
        self.person("tim", email="MIA@example.org")
        # Auch über den eindeutigen Benutzernamen: Das Postfach gehört nicht nur einer Person.
        for identifier in ("mia@example.org", "mia"):
            mail.outbox.clear()
            password_reset.queue_reset_request(identifier)
            password_reset.deliver_account_mail()
            self.assertEqual(len(mail.outbox), 1)
            self.assertIn("bei mehreren Konten", mail.outbox[0].body)
            self.assertIsNone(CODE_RE.search(mail.outbox[0].body))
        self.assertFalse(OneTimePassword.objects.exists())

    def test_username_that_equals_a_foreign_address_does_not_redirect_the_code(self):
        self.person("mia@example.org", email="angreifer@example.org")
        password_reset.queue_reset_request("mia@example.org")
        password_reset.deliver_account_mail()
        self.assertEqual([message.to for message in mail.outbox], [["mia@example.org"]])
        self.assertIsNone(CODE_RE.search(mail.outbox[0].body))

    def test_limit_per_account_against_mail_bombing(self):
        for _ in range(6):
            password_reset.queue_reset_request("mia")
            password_reset.queue_reset_request("mia@example.org")
        for _ in range(4):
            password_reset.deliver_account_mail()
        self.assertEqual(len(mail.outbox), 3)
        # Das zuletzt verschickte Einmalpasswort bleibt gültig.
        code = CODE_RE.search(mail.outbox[-1].body).group(0)
        self.sign_in("mia", code)
        self.assertTrue(self.logged_in())

    def test_failed_delivery_is_retried_and_then_dropped(self):
        password_reset.queue_reset_request("mia")
        now = timezone.now()
        with (
            mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError("mia@x")),
            self.assertLogs("core.password_reset", "ERROR") as logs,
        ):
            self.assertFalse(password_reset.deliver_account_mail(now))
            self.assertTrue(password_reset.deliver_account_mail(now))
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("mia", logs.output[0])
        self.assertEqual(AccountMail.objects.get().attempts, 1)
        self.assertFalse(password_reset._valid_codes().exists())
        password_reset.deliver_account_mail(now + timedelta(minutes=3))
        self.assertEqual(len(mail.outbox), 1)
        password_reset.queue_reset_request("mia")
        with self.assertLogs("core.password_reset", "WARNING"):
            password_reset.deliver_account_mail(now + timedelta(minutes=30))
        self.assertFalse(AccountMail.objects.exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_worker_step_never_raises(self):
        with (
            mock.patch("core.management.commands.notify_crew.deliver_account_mail", side_effect=RuntimeError),
            self.assertLogs("core.management.commands.notify_crew", "ERROR"),
        ):
            self.assertFalse(send_account_mail())

    def test_a_stuck_mail_server_is_tried_once_per_round(self):
        for name in ("mia", "tim", "ida"):
            if name != "mia":
                self.person(name)
            password_reset.queue_reset_request(name)
        with (
            mock.patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=TimeoutError) as send,
            self.assertLogs("core.password_reset", "ERROR"),
        ):
            self.assertFalse(send_account_mail())
        self.assertEqual(send.call_count, 1)
        self.assertEqual(AccountMail.objects.count(), 3)


class LoginTests(ResetTestCase):
    def set_own_password(self, password=NEW, client=None):
        return (client or self.client).post(
            reverse("account_home"),
            {"action": "password", "password-new_password1": password, "password-new_password2": password},
        )

    def test_old_password_stays_valid_until_the_code_is_used(self):
        self.code_for()
        self.sign_in("mia", OLD)
        self.assertTrue(self.logged_in())
        self.assertNotIn(password_reset.SESSION_CHANGE_DUE, self.client.session)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_full_way_to_an_own_password(self):
        other = self.client_class()
        self.sign_in("mia", OLD, other)
        ApiToken.objects.create(user=self.user, label="Handy", token_prefix="wb_x", token_hash="a" * 64)
        pairing = create_pairing(self.user.station_memberships.get())
        code = self.code_for()
        mail.outbox.clear()

        response = self.sign_in("mia", code)
        self.assertRedirects(response, "/konto/#passwort", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        self.assertEqual(other.get(reverse("dashboard")).status_code, 302)
        self.assertFalse(ApiToken.objects.filter(user=self.user, is_active=True).exists())
        self.assertIsNone(__import__("core.terminal", fromlist=["x"]).consume_pairing(pairing))
        event = AuditEvent.objects.get(action="password_reset.completed")
        self.assertEqual((event.actor, event.metadata), (self.user, {"fields": ["password"]}))
        password_reset.deliver_account_mail()
        self.assertIn("zurückgesetzt", mail.outbox[0].body)

        # Erst das eigene Passwort, dann der Rest.
        for name in ("dashboard", "api_tokens_manage", "crypto_setup", "mfa_setup", "team"):
            self.assertRedirects(self.client.get(reverse(name)), "/konto/#passwort", fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("handover_create"), {}).status_code, 403)
        page = self.client.get(reverse("account_home"))
        self.assertContains(page, 'name="password-new_password1"')
        self.assertNotContains(page, 'name="password-old_password"')
        self.assertNotContains(page, 'name="profile-email"')
        self.assertContains(page, "Chat-Schlüssel")
        self.client.post(reverse("account_home"), {"action": "profile", "profile-email": "neu@example.org"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "mia@example.org")

        self.assertEqual(self.set_own_password(code).status_code, 200)
        self.assertEqual(self.set_own_password("12345").status_code, 200)
        self.assertEqual(self.set_own_password().status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertFalse(OneTimePassword.objects.exists())
        fresh = self.client_class()
        self.sign_in("mia", OLD, fresh)
        self.assertFalse(self.logged_in(fresh))
        self.sign_in("mia", NEW, fresh)
        self.assertTrue(self.logged_in(fresh))

    def test_code_works_once(self):
        code = self.code_for()
        self.sign_in("mia", code)
        second = self.client_class()
        self.sign_in("mia", code, second)
        self.assertFalse(self.logged_in(second))

    def test_expired_and_replaced_codes_fail(self):
        first = self.code_for()
        second = self.code_for()
        self.sign_in("mia", first)
        self.assertFalse(self.logged_in())
        OneTimePassword.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.sign_in("mia", second)
        self.assertFalse(self.logged_in())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    def test_code_of_another_person_fails(self):
        code = self.code_for()
        self.person("tim")
        self.sign_in("tim", code)
        self.assertFalse(self.logged_in())

    def test_deactivated_account_cannot_use_a_code(self):
        code = self.code_for()
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.sign_in("mia", code)
        self.assertFalse(self.logged_in())

    def test_promotion_to_admin_without_factor_invalidates_the_code(self):
        code = self.code_for()
        Membership.objects.filter(user=self.user).update(role=Membership.Role.ADMIN)
        self.sign_in("mia", code)
        self.assertFalse(self.logged_in())

    def test_second_factor_stays_required(self):
        secret = self.factor(self.user)
        code = self.code_for()
        response = self.sign_in("mia", code)
        self.assertRedirects(response, reverse("mfa_verify"))
        self.assertFalse(self.logged_in())
        # Noch nichts passiert: altes Passwort gültig, Einmalpasswort offen.
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))
        self.client.post(reverse("mfa_verify"), {"token": "000000"})
        self.assertFalse(self.logged_in())
        self.assertTrue(password_reset._valid_codes().filter(user=self.user).exists())
        response = self.client.post(reverse("mfa_verify"), {"token": pyotp.TOTP(secret).now()})
        self.assertRedirects(response, "/konto/#passwort", fetch_redirect_response=False)
        self.assertTrue(self.logged_in())
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        self.assertTrue(TotpDevice.objects.filter(user=self.user, is_confirmed=True).exists())

    def test_code_replaced_before_the_second_factor_fails(self):
        secret = self.factor(self.user)
        self.sign_in("mia", self.code_for())
        self.code_for()
        self.assertRedirects(
            self.client.post(reverse("mfa_verify"), {"token": pyotp.TOTP(secret).now()}), self.login_url
        )
        self.assertFalse(self.logged_in())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    def test_half_finished_login_with_the_old_password_ends_with_the_reset(self):
        secret = self.factor(self.user)
        thief = self.client_class()
        self.sign_in("mia", OLD, thief)
        self.assertTrue(password_reset.redeem(self.user, password_reset.hash_code(self.code_for())))
        thief.post(reverse("mfa_verify"), {"token": pyotp.TOTP(secret).now()})
        self.assertFalse(self.logged_in(thief))

    @override_settings(WEBAUTHN_ENABLED=True, WEBAUTHN_RP_ID="wache.example", WEBAUTHN_ORIGIN="https://wache.example")
    def test_passkey_as_second_factor_redeems_the_code(self):
        self.factor(self.user)
        self.sign_in("mia", self.code_for())
        session = self.client.session
        session["webauthn_auth_challenge"] = "eA"
        session.save()
        with mock.patch("core.account_views.verify_authentication", return_value=self.user):
            response = self.client.post(
                reverse("passkey_mfa_verify"), json.dumps({"credential": {}}), content_type="application/json"
            )
        self.assertEqual(response.json(), {"ok": True, "redirect": "/konto/#passwort"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())

    @override_settings(MFA_REQUIRED=True)
    def test_required_factor_is_set_up_before_the_password(self):
        self.sign_in("mia", self.code_for())
        self.assertRedirects(
            self.client.get(reverse("account_home")), reverse("mfa_setup"), fetch_redirect_response=False
        )
        self.assertEqual(self.client.get(reverse("mfa_setup")).status_code, 200)
        self.factor(self.user)
        self.assertRedirects(self.client.get(reverse("mfa_setup")), "/konto/#passwort", fetch_redirect_response=False)

    def test_the_duty_survives_a_new_login_and_an_old_session_cannot_set_it(self):
        self.sign_in("mia", self.code_for())
        session = self.client.session
        session["auth_time"] = int(timezone.now().timestamp()) - password_reset.CHANGE_MAX_AGE_SECONDS - 5
        session.save()
        self.set_own_password()
        self.assertFalse(self.logged_in())
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_usable_password())
        # Ohne eigenes Passwort hilft ein weiteres Einmalpasswort.
        self.sign_in("mia", self.code_for())
        self.assertTrue(password_reset.SESSION_CHANGE_DUE in self.client.session)
        self.assertEqual(self.set_own_password().status_code, 302)

    def test_a_foreign_request_does_not_break_the_open_step(self):
        self.sign_in("mia", self.code_for())
        self.code_for()
        self.assertEqual(self.set_own_password().status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))

    def test_form_without_old_password_only_after_a_code(self):
        self.sign_in("mia", OLD)
        self.set_own_password()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))
        # Auch eine gefälschte Sitzungsangabe reicht nicht.
        session = self.client.session
        session[password_reset.SESSION_CHANGE_DUE] = self.user.pk
        session.save()
        self.set_own_password()
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(OLD))

    def test_app_token_endpoint_rejects_codes(self):
        code = self.code_for()
        response = self.client.post(
            "/api/v1/token/", json.dumps({"username": "mia", "password": code}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 401)
        self.assertFalse(ApiToken.objects.exists())
        self.assertTrue(password_reset._valid_codes().filter(user=self.user).exists())

    def test_axes_counts_and_blocks_codes(self):
        code = self.code_for()
        for _ in range(5):
            self.sign_in("mia", password_reset.generate_code())
        self.assertTrue(AccessAttempt.objects.filter(username="mia").exists())
        self.assertEqual(self.sign_in("mia", code).status_code, 429)
        self.assertFalse(self.logged_in())

    def test_chat_keys_stay_untouched(self):
        identity = UserCryptoIdentity.objects.create(
            user=self.user, public_jwk={"kty": "EC"}, wrapped_private_jwk="x" * 40, kdf_salt="s" * 16
        )
        self.sign_in("mia", self.code_for())
        self.set_own_password()
        again = UserCryptoIdentity.objects.get(user=self.user)
        self.assertEqual((again.pk, again.wrapped_private_jwk), (identity.pk, "x" * 40))

    def test_normal_password_change_discards_an_open_code(self):
        code = self.code_for()
        self.sign_in("mia", OLD)
        self.client.post(
            reverse("account_home"),
            {
                "action": "password",
                "password-old_password": OLD,
                "password-new_password1": NEW,
                "password-new_password2": NEW,
            },
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))
        fresh = self.client_class()
        self.sign_in("mia", code, fresh)
        self.assertFalse(self.logged_in(fresh))


class EmailChangeTests(ResetTestCase):
    def save(self, password="", email="neu@example.org"):
        return self.client.post(
            reverse("account_home"),
            {
                "action": "profile",
                "profile-first_name": "Mia",
                "profile-last_name": "",
                "profile-email": email,
                "profile-current_password": password,
            },
        )

    def test_new_address_needs_the_password_and_warns_the_old_one(self):
        self.client.force_login(self.user)
        code = self.code_for()
        mail.outbox.clear()
        for wrong in ("", "falsch"):
            self.assertEqual(self.save(wrong).status_code, 200)
            self.user.refresh_from_db()
            self.assertEqual(self.user.email, "mia@example.org")
        self.assertEqual(self.save(OLD).status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "neu@example.org")
        password_reset.deliver_account_mail()
        self.assertEqual(mail.outbox[0].to, ["mia@example.org"])
        self.assertNotIn("neu@example.org", mail.outbox[0].body)
        self.sign_in("mia", code, client := self.client_class())
        self.assertFalse(self.logged_in(client))

    def test_names_need_no_password(self):
        self.client.force_login(self.user)
        self.assertEqual(self.save(email="mia@example.org").status_code, 302)

    def test_notices_cannot_flood_a_foreign_mailbox(self):
        for _ in range(9):
            password_reset.email_changed(self.user, "opfer@example.org")
        self.assertEqual(AccountMail.objects.count(), password_reset.NOTICE_LIMIT)

    def test_foreign_notices_do_not_silence_the_own_one(self):
        """Wer die Adresse einer anderen Person ein- und austrägt, verbraucht nicht deren Hinweise."""
        attacker = self.person("tim")
        for _ in range(9):
            password_reset.email_changed(attacker, "mia@example.org")
        AccountMail.objects.all().delete()
        OneTimePassword.objects.create(
            user=self.user, code_hash="a" * 64, expires_at=timezone.now() + timedelta(minutes=5)
        )
        self.assertTrue(password_reset.redeem(self.user, "a" * 64))
        self.assertEqual(AccountMail.objects.get().kind, AccountMail.Kind.PASSWORD_CHANGED)

    def test_password_or_address_set_by_the_operator_discards_an_open_code(self):
        """Django-Admin und ``changepassword`` laufen nicht über das eigene Konto."""
        for field in ("password", "email"):
            with self.subTest(field=field):
                code = self.code_for()
                user = User.objects.get(pk=self.user.pk)
                if field == "password":
                    user.set_password(NEW)
                else:
                    user.email = "neu@example.org"
                user.save()
                self.sign_in("mia", code, client := self.client_class())
                self.assertFalse(self.logged_in(client))

    def test_other_changes_keep_the_code(self):
        code = self.code_for()
        self.sign_in("mia", OLD)
        user = User.objects.get(pk=self.user.pk)
        user.first_name = "Maria"
        user.save()
        self.sign_in("mia", code, client := self.client_class())
        self.assertTrue(self.logged_in(client))


class AdminResetTests(ResetTestCase):
    def setUp(self):
        super().setUp()
        self.sign_in("chefin", OLD)
        self.member = self.user.station_memberships.get()

    def post(self, membership=None, way="mail"):
        pk = (membership or self.member).pk
        return self.client.post(reverse("membership_password_reset", args=[pk]), {"way": way})

    def page(self, membership=None):
        return self.client.get(reverse("membership_update", args=[(membership or self.member).pk]))

    def test_mail_way(self):
        self.assertContains(self.page(), "Einmalpasswort per E-Mail schicken")
        response = self.post()
        self.assertRedirects(response, reverse("membership_update", args=[self.member.pk]))
        password_reset.deliver_account_mail()
        self.assertEqual(mail.outbox[0].to, ["mia@example.org"])
        event = AuditEvent.objects.get(action="password_reset.mail_by_admin")
        self.assertEqual((event.actor, event.metadata), (self.admin, {"via": "email"}))
        # Mit E-Mail bekommt der Master-Admin das Einmalpasswort nie zu sehen.
        self.assertEqual(self.post(way="personal").status_code, 302)
        self.assertFalse(AuditEvent.objects.filter(action="password_reset.personal_code").exists())

    def test_personal_way_without_mail_shows_the_code_once(self):
        for off in ({"EMAIL_HOST": ""}, {}):
            with self.subTest(off=off), override_settings(**off):
                if not off:
                    User.objects.filter(pk=self.user.pk).update(email="")
                self.assertContains(self.page(), "Einmalpasswort anzeigen")
                response = self.post(way="personal")
                self.assertIn("no-store", response["Cache-Control"])
                code = re.search(r"[a-z2-9]{6}(-[a-z2-9]{6}){2}", response.content.decode()).group(0)
                self.assertNotContains(self.page(), code)
        event = AuditEvent.objects.filter(action="password_reset.personal_code").latest("pk")
        self.assertEqual(event.metadata, {"fields": ["one_time_password"]})
        fresh = self.client_class()
        self.assertRedirects(self.sign_in("mia", code, fresh), "/konto/#passwort", fetch_redirect_response=False)

    def test_shared_address_uses_the_personal_way(self):
        self.person("tim", email="mia@example.org")
        self.assertContains(self.page(), "steht bei mehreren Konten")
        self.assertEqual(self.post(way="personal").status_code, 200)

    def test_not_for_oneself_higher_roles_or_other_stations(self):
        own = self.admin.station_memberships.get()
        superuser = self.person("betrieb", is_superuser=True, is_staff=True)
        colleague = self.person("chef2", Membership.Role.ADMIN)
        inactive = self.person("weg")
        Membership.objects.filter(user=inactive).update(is_active=False)
        self.factor(superuser)
        service = set_station_code(self.station, "4711", set_by=self.admin).service_user
        for user in (self.admin, superuser, colleague, inactive, service):
            with self.subTest(user=user.username):
                membership = user.station_memberships.get()
                self.assertNotContains(self.page(membership), "Einmalpasswort per E-Mail schicken")
                for way in ("mail", "personal"):
                    self.assertEqual(self.post(membership, way).status_code, 302)
        other_station = Station.objects.create(name="Fremd", slug="fremd")
        stranger = self.person("fremd", station=other_station)
        self.assertEqual(self.post(stranger.station_memberships.get()).status_code, 404)
        self.assertFalse(AccountMail.objects.exists())
        self.assertFalse(OneTimePassword.objects.exists())
        self.assertEqual(own.user, self.admin)
        # Ein zweiter Master-Admin geht nur mit zweitem Faktor.
        self.factor(colleague)
        self.post(colleague.station_memberships.get())
        self.assertEqual(AccountMail.objects.count(), 1)

    def test_only_admins(self):
        for role in (Membership.Role.MEMBER, Membership.Role.SHIFT_LEAD, Membership.Role.CASHIER, "auditor"):
            client = self.client_class()
            client.force_login(self.person(f"rolle-{role}", role))
            url = reverse("membership_password_reset", args=[self.member.pk])
            self.assertEqual(client.post(url, {"way": "mail"}).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertFalse(AccountMail.objects.exists())

    def test_needs_a_fresh_login(self):
        session = self.client.session
        session["auth_time"] = int(timezone.now().timestamp()) - 16 * 60
        session.save()
        response = self.post()
        self.assertIn(self.login_url, response["Location"])
        self.assertIn("Passwort einer anderen Person", str(next(iter(get_messages(response.wsgi_request)))))
        self.assertFalse(AccountMail.objects.exists())

    def test_limit(self):
        for _ in range(6):
            self.post()
        self.assertEqual(AuditEvent.objects.filter(action="password_reset.mail_by_admin").count(), 5)
        self.assertEqual(AccountMail.objects.count(), 1)

    def test_station_admin_cannot_remove_the_factor_of_a_server_admin(self):
        superuser = self.person("betrieb", is_superuser=True, is_staff=True)
        self.factor(superuser)
        self.factor(self.user)
        for user in (superuser, self.user):
            self.client.post(reverse("membership_mfa_reset", args=[user.station_memberships.get().pk]))
        self.assertEqual(list(TotpDevice.objects.values_list("user__username", flat=True)), ["betrieb"])


class CleanupTests(ResetTestCase):
    def test_worker_knows_the_same_second_factors_as_web(self):
        """Ohne WEBAUTHN_* gälte ein Admin, der nur einen Passkey hat, beim Versand als ohne zweiten Faktor."""
        source = (settings.BASE_DIR / "docker-compose.yml").read_text()
        worker = source.split("\n  notify-worker:\n", 1)[1].split("\n    networks:\n", 1)[0]
        for name in ("DJANGO_SECRET_KEY", "MFA_ENABLED", "WEBAUTHN_ENABLED", "WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN"):
            with self.subTest(name=name):
                self.assertIn(f"\n      {name}: ", worker)

    def test_housekeeping(self):
        tim = self.person("tim")
        self.code_for()
        self.code_for("tim")
        password_reset.redeem(tim, OneTimePassword.objects.get(user=tim).code_hash)
        AccountMail.objects.all().delete()
        password_reset.queue_reset_request("mia")
        run_housekeeping(timezone.now() + timedelta(minutes=5))
        self.assertEqual((OneTimePassword.objects.count(), AccountMail.objects.count()), (2, 1))
        run_housekeeping(timezone.now() + timedelta(hours=1))
        # Tim hat noch kein eigenes Passwort: Der Vermerk bleibt bis dahin.
        self.assertEqual(list(OneTimePassword.objects.values_list("user__username", flat=True)), ["tim"])
        self.assertFalse(AccountMail.objects.exists())
