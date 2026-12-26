"""Zweiter Faktor: freiwillig, aber empfohlen. Push endet mit den anderen Zugängen."""

from __future__ import annotations

import json
import subprocess
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core import password_reset
from core.account_service import HINT_COOKIE
from core.administration_state import Facts, Setup, setup_steps
from core.crypto_at_rest import encrypt_secret
from core.models import ApiToken, Membership, MobilePushDevice, PushOutbox, PushSubscription, Station, TotpDevice
from core.push import browser_check
from core.site_profile import SiteProfile
from core.terminal import create_terminal_device, set_station_code

PASSWORD = "Altes-Passwort-2026"
NEW_PASSWORD = "Ganz-Neues-Passwort-77"
HINT = "two-factor-hint"
PUSH_ON = {"WEB_PUSH_ENABLED": True, "VAPID_PUBLIC_KEY": "BPtest", "VAPID_PRIVATE_KEY": "private"}
ENDPOINT = "https://fcm.googleapis.com/fcm/send/"


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.station = Station.objects.create(name="Wahlwache", slug="wahlwache")
        cls.admin = cls.person("chefin", Membership.Role.ADMIN)
        cls.mia = cls.person("mia", Membership.Role.MEMBER)

    @classmethod
    def person(cls, name, role):
        user = User.objects.create_user(name, f"{name}@example.org", PASSWORD)
        Membership.objects.create(user=user, station=cls.station, role=role)
        return user

    def factor(self, user):
        TotpDevice.objects.update_or_create(
            user=user, defaults={"secret": encrypt_secret("JBSWY3DPEHPK3PXP"), "is_confirmed": True}
        )

    def sign_in(self, user, client=None):
        return (client or self.client).post(reverse("login"), {"username": user.username, "password": PASSWORD})


@override_settings(MFA_ENABLED=True, MFA_REQUIRED=False, DEMO_MODE=False, DEMO_SANDBOX=False)
class RecommendationTests(Base):
    def test_hint_after_login_can_be_put_away_and_stays_in_the_account(self):
        self.sign_in(self.mia)
        page = self.client.get(reverse("dashboard"))
        self.assertContains(page, "Empfohlen: zweiter Faktor")
        self.assertNotContains(page, "Dringend empfohlen")
        self.assertContains(page, reverse("mfa_hint_later"))

        response = self.client.post(reverse("mfa_hint_later"))
        self.assertRedirects(response, reverse("landing"), fetch_redirect_response=False)
        cookie = response.cookies[HINT_COOKIE]
        self.assertEqual((cookie.value, bool(cookie["httponly"]), cookie["samesite"]), ("1", True, "Lax"))
        self.assertGreater(cookie["max-age"], 90 * 24 * 3600)
        self.assertNotContains(self.client.get(reverse("dashboard")), HINT)
        # Auch bei der nächsten Anmeldung in diesem Browser.
        self.client.post(reverse("logout"))
        self.sign_in(self.mia)
        self.assertNotContains(self.client.get(reverse("dashboard")), HINT)

        account = self.client.get(reverse("account_home"))
        self.assertContains(account, "Empfohlen: zweiter Faktor")
        self.assertNotContains(account, reverse("mfa_hint_later"))
        # Nur auf der Startseite, nicht auf jeder Seite.
        del self.client.cookies[HINT_COOKIE]
        self.assertNotContains(self.client.get(reverse("handover_list")), HINT)

    def test_admins_get_the_stronger_wording(self):
        self.client.force_login(self.admin)
        for name in ("dashboard", "account_home"):
            self.assertContains(self.client.get(reverse(name)), "Dringend empfohlen: zweiter Faktor")
        # Der Text stimmt: Ohne zweiten Faktor gibt es kein Einmalpasswort.
        self.assertEqual(password_reset.account_problem(self.admin), "second_factor")

    def test_auditors_see_it_on_their_first_page(self):
        self.client.force_login(self.person("pruefer", Membership.Role.AUDITOR))
        self.assertContains(self.client.get(reverse("audit_log")), HINT)

    def assert_no_hint(self):
        for name in ("dashboard", "account_home"):
            self.assertNotContains(self.client.get(reverse(name)), HINT)

    def test_no_hint_with_factor_or_when_switched_off(self):
        self.client.force_login(self.mia)
        with self.settings(MFA_ENABLED=False):
            self.assert_no_hint()
        self.factor(self.mia)
        self.assert_no_hint()

    @override_settings(DEMO_MODE=True)
    def test_no_hint_for_shared_demo_accounts(self):
        self.client.force_login(self.person("demo-admin", Membership.Role.ADMIN))
        self.assert_no_hint()

    @override_settings(TERMINAL_ENABLED=True)
    def test_no_hint_on_the_station_terminal(self):
        set_station_code(self.station, "4826", set_by=self.admin)
        _terminal, raw = create_terminal_device(self.station, label="Flur", created_by=self.admin)
        self.client.cookies["rwsth_terminal"] = raw
        self.client.force_login(self.mia)
        self.assert_no_hint()

    def test_later_needs_a_post(self):
        self.client.force_login(self.mia)
        self.assertEqual(self.client.get(reverse("mfa_hint_later")).status_code, 405)

    def test_duty_stays_a_choice_and_replaces_the_hint(self):
        SiteProfile.objects.create(operator_name="Kreis", mfa_required=True)
        self.client.force_login(self.mia)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("mfa_setup"))
        self.factor(self.mia)
        self.assert_no_hint()

    def test_setup_list_recommends_without_blocking(self):
        def step():
            facts = Facts(Membership.objects.get(user=self.admin), [])
            return next(item for item in setup_steps(facts) if item.key == "mfa")

        self.assertEqual((step().done, step().required, step().state.text), (False, False, "Empfohlen"))
        self.assertNotIn(step().state.tone, ("warning", "danger"))
        self.assertTrue(Setup([step()]).complete)
        SiteProfile.objects.create(operator_name="Kreis", mfa_required=True)
        self.assertEqual((step().required, step().state.text), (True, "Offen"))

    def test_app_login_with_password_works_without_a_second_factor(self):
        def token(user):
            return self.client.post(
                reverse("api_v1_token"),
                json.dumps({"username": user.username, "password": PASSWORD}),
                content_type="application/json",
            )

        self.assertEqual(token(self.mia).status_code, 200)
        self.factor(self.mia)
        self.assertEqual(token(self.mia).json()["error"]["code"], "mfa_required")


@override_settings(MFA_REQUIRED=False, DEMO_MODE=False, DEMO_SANDBOX=False, **PUSH_ON)
class PushEndsTests(Base):
    def setUp(self):
        self.browser = self.subscription(self.mia, "mia")
        self.device = MobilePushDevice.objects.create(
            user=self.mia, station=self.station, platform="android", token="handy"
        )
        self.other = self.subscription(self.admin, "chefin")

    def subscription(self, user, name):
        return PushSubscription.objects.create(
            user=user, station=self.station, endpoint=ENDPOINT + name, p256dh="k", auth="a"
        )

    def registrations(self, user):
        return (
            PushSubscription.objects.filter(user=user).count(),
            MobilePushDevice.objects.filter(user=user).count(),
        )

    def assert_ended(self):
        self.assertEqual(self.registrations(self.mia), (0, 0))
        self.assertEqual(self.registrations(self.admin), (1, 0))

    def post_push(self, **body):
        return self.client.post(reverse("push_settings"), json.dumps(body), content_type="application/json")

    def test_password_change_on_the_web(self):
        waiting = PushOutbox.objects.create(
            station=self.station, user=self.mia, subscription=self.browser, payload="{}"
        )
        self.client.force_login(self.mia)
        self.client.post(
            reverse("account_home"),
            {
                "action": "password",
                "password-old_password": PASSWORD,
                "password-new_password1": NEW_PASSWORD,
                "password-new_password2": NEW_PASSWORD,
            },
        )
        self.mia.refresh_from_db()
        self.assertTrue(self.mia.check_password(NEW_PASSWORD))
        self.assert_ended()
        waiting.refresh_from_db()
        self.assertEqual(waiting.status, PushOutbox.Status.DISCARDED)

    def test_rejected_password_change_keeps_push(self):
        self.client.force_login(self.mia)
        self.client.post(reverse("account_home"), {"action": "password", "password-old_password": "falsch"})
        self.assertEqual(self.registrations(self.mia), (1, 1))

    def test_password_change_in_the_app_and_new_registration(self):
        from core.api.views import DEFAULT_MOBILE_SCOPES, generate_api_token

        raw, token_hash, prefix = generate_api_token()
        ApiToken.objects.create(
            user=self.mia, label="App", token_hash=token_hash, token_prefix=prefix, scopes=list(DEFAULT_MOBILE_SCOPES)
        )

        def call(path, body):
            return self.client.post(
                path, json.dumps(body), content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {raw}"
            )

        body = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
        self.assertEqual(call(reverse("api_v1_me_password"), body).status_code, 200)
        self.assert_ended()
        self.assertEqual(call("/api/v1/push/geraete/", {"platform": "android", "token": "handy"}).status_code, 201)
        self.assertEqual(self.registrations(self.mia), (0, 1))

    def test_redeemed_one_time_password(self):
        code = password_reset.issue_code(self.mia)
        self.assertEqual(self.registrations(self.mia), (1, 1), "Eine Anfrage allein beendet nichts.")
        self.client.post(reverse("login"), {"username": "mia", "password": code})
        self.assert_ended()
        # Vor dem eigenen Passwort ist die Push-Seite gesperrt: kein Abgleich.
        page = self.client.get(reverse("account_home"))
        self.assertNotContains(page, 'name="push-check"')

    def test_password_set_by_the_operator(self):
        """Django-Admin und ``manage.py changepassword``: Push und App-Zugänge enden ebenso."""

        def in_django_admin():
            boss = User.objects.create_superuser("betreiber", password=PASSWORD)
            self.client.force_login(boss)
            self.client.post(
                reverse("admin:auth_user_password_change", args=[self.mia.pk]),
                {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD, "usable_password": "true"},
            )

        def on_the_server():
            with mock.patch("django.contrib.auth.management.commands.changepassword.getpass.getpass") as typed:
                typed.return_value = "Noch-Ein-Passwort-88"
                call_command("changepassword", "mia", stdout=StringIO())

        def switched_off():
            user = User.objects.get(pk=self.mia.pk)
            user.set_unusable_password()
            user.save()

        for number, change in enumerate((in_django_admin, on_the_server, switched_off)):
            with self.subTest(change.__name__):
                PushSubscription.objects.get_or_create(
                    endpoint=ENDPOINT + "mia", defaults={"user": self.mia, "station": self.station}
                )
                token = ApiToken.objects.create(user=self.mia, label="App", token_hash=f"{number}" * 64)
                before = User.objects.get(pk=self.mia.pk).password
                change()
                self.assertNotEqual(User.objects.get(pk=self.mia.pk).password, before)
                self.assert_ended()
                token.refresh_from_db()
                self.assertFalse(token.is_active)

    def test_locked_shared_demo_accounts(self):
        demo = self.person("demo-admin", Membership.Role.ADMIN)
        self.subscription(demo, "demo")
        call_command("disable_shared_demo_accounts", stdout=StringIO())
        self.assertEqual(self.registrations(demo), (0, 0))
        self.assertEqual(self.registrations(self.mia), (1, 1))

    def test_login_with_a_stronger_hash_keeps_push(self):
        User.objects.filter(pk=self.mia.pk).update(password=make_password(PASSWORD, hasher="pbkdf2_sha256"))
        self.sign_in(self.mia)
        self.assertFalse(User.objects.get(pk=self.mia.pk).password.startswith("pbkdf2_sha256"))
        self.assertEqual(self.registrations(self.mia), (1, 1))

    def test_failed_transaction_keeps_push(self):
        with mock.patch("core.password_reset.revoke_api_tokens_for_user", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                password_reset.redeem(self.mia, password_reset.hash_code(password_reset.issue_code(self.mia)))
        self.assertEqual(self.registrations(self.mia), (1, 1))

    def test_end_of_membership_or_account(self):
        def deactivate_membership():
            membership = Membership.objects.get(user=self.mia)
            membership.is_active = False
            membership.save(update_fields=["is_active"])

        def deactivate_account():
            self.mia.is_active = False
            self.mia.save(update_fields=["is_active"])

        def delete_membership():
            Membership.objects.get(user=self.mia).delete()

        for end in (deactivate_membership, deactivate_account, delete_membership):
            with self.subTest(end.__name__):
                PushSubscription.objects.get_or_create(
                    endpoint=ENDPOINT + "mia", defaults={"user": self.mia, "station": self.station}
                )
                end()
                self.assert_ended()

    def test_deactivating_membership_revokes_app_tokens(self):
        membership = Membership.objects.get(user=self.mia)
        own = ApiToken.objects.create(
            user=self.mia, label="Handy", token_prefix="wb_self", token_hash="a" * 64, scopes=["read:me"]
        )
        other = ApiToken.objects.create(
            user=self.admin, label="Chefin", token_prefix="wb_other", token_hash="b" * 64, scopes=["read:me"]
        )
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("membership_update", args=[membership.pk]),
            {"role": Membership.Role.MEMBER},
        )
        self.assertRedirects(response, reverse("team"))
        own.refresh_from_db()
        other.refresh_from_db()
        self.assertFalse(own.is_active)
        self.assertTrue(other.is_active)

    def test_deleting_a_whole_account_still_works(self):
        self.mia.delete()
        self.assertEqual(PushSubscription.objects.get(), self.other)

    def test_browser_asks_again_after_login_and_password_change(self):
        def check():
            page = self.client.get(reverse("dashboard"))
            return page.context["push_check"]

        self.sign_in(self.mia)
        first = check()
        self.assertEqual(check(), first)
        self.assertContains(self.client.get(reverse("dashboard")), f'content="{first["check"]}"')
        self.client.post(
            reverse("account_home"),
            {
                "action": "password",
                "password-old_password": PASSWORD,
                "password-new_password1": NEW_PASSWORD,
                "password-new_password2": NEW_PASSWORD,
            },
        )
        second = check()
        self.assertEqual(second["owner"], first["owner"])
        self.assertNotEqual(second["check"], first["check"])
        # Eine andere Person im selben Browser übernimmt das Abo nicht.
        self.client.force_login(self.admin)
        self.assertNotEqual(check()["owner"], first["owner"])

    def test_no_browser_check_without_push_or_content_role(self):
        self.client.force_login(self.person("pruefer", Membership.Role.AUDITOR))
        self.assertNotContains(self.client.get(reverse("audit_log")), 'name="push-check"')
        self.client.force_login(self.mia)
        with self.settings(WEB_PUSH_ENABLED=False):
            self.assertNotContains(self.client.get(reverse("dashboard")), 'name="push-check"')
        self.assertIsNone(browser_check(None, None))

    def test_status_and_unsubscribe_concern_one_browser_of_the_own_account(self):
        self.client.force_login(self.mia)
        self.subscription(self.mia, "tablet")
        self.assertTrue(self.post_push(action="status", endpoint=ENDPOINT + "mia").json()["registered"])
        for foreign in (ENDPOINT + "chefin", ENDPOINT + "unbekannt", ""):
            self.assertFalse(self.post_push(action="status", endpoint=foreign).json()["registered"])
        for broken in (["x"], None, "a\x00b"):
            self.assertEqual(self.post_push(action="status", endpoint=broken).status_code, 400)
        self.post_push(action="unsubscribe", endpoint=ENDPOINT + "chefin")
        self.assertEqual(PushSubscription.objects.count(), 3)
        self.post_push(action="unsubscribe", endpoint=ENDPOINT + "mia")
        self.assertEqual(
            list(PushSubscription.objects.filter(user=self.mia).values_list("endpoint", flat=True)),
            [ENDPOINT + "tablet"],
        )
        self.post_push(action="unsubscribe")
        self.assertEqual(self.registrations(self.mia)[0], 0)


class BrowserPushScriptTests(SimpleTestCase):
    """``app.js`` in Node: Wann meldet sich ein Browser selbst wieder für Push an?"""

    HARNESS = """
const source = require("fs").readFileSync(process.argv[1], "utf8");
const store = {}, server = new Set(), sent = [];
let endpoint = "https://push.example/a", permission = "granted";
async function page(owner, check) {
  const meta = { content: check, dataset: { owner, url: "/push/" }, getAttribute: () => check };
  const doc = {
    documentElement: { dataset: {} }, body: { hasAttribute: () => false }, hidden: false,
    querySelector: (q) => (q.includes("push-check") ? meta : null),
    querySelectorAll: () => [], getElementById: () => null, addEventListener: () => {},
  };
  const subscription = { endpoint, toJSON: () => ({ endpoint, keys: {} }) };
  const registration = { pushManager: { getSubscription: async () => (endpoint ? subscription : null) } };
  const window = { PushManager: 1, addEventListener: () => {}, matchMedia: () => ({ matches: false }) };
  const navigator = { onLine: true, serviceWorker: { ready: Promise.resolve(registration) } };
  const localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
  const fetch = async (_url, options) => {
    const body = JSON.parse(options.body);
    sent.push(body.action || "subscribe");
    if (!body.action) server.add(body.endpoint);
    return { ok: true, json: async () => ({ ok: true, registered: server.has(body.endpoint) }) };
  };
  new Function("document", "window", "navigator", "localStorage", "Notification", "fetch", "wbT", source)(
    doc, window, navigator, localStorage, { permission }, fetch, (_k, text) => text);
  await new Promise((done) => setTimeout(done, 20));
  return sent.splice(0).join(",");
}
const same = (got, want) => { if (got !== want) throw new Error(`${got} statt ${want}`); };
"""

    def run_page(self, code):
        script = Path(settings.BASE_DIR) / "core" / "static" / "core" / "app.js"
        program = f"{self.HARNESS}(async () => {{ {code} }})().catch((e) => {{ console.error(e); process.exit(1); }});"
        result = subprocess.run(
            ["node", "-e", program, str(script)],  # noqa: S607
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_renews_once_after_a_new_login_for_the_same_person(self):
        self.run_page("""
            server.add(endpoint);
            same(await page("mia", "1"), "status");            // bestehendes Abo: Besitz merken
            same(await page("mia", "1"), "");                  // nicht auf jeder Seite
            server.clear();                                    // Passwortwechsel
            same(await page("mia", "2"), "status,subscribe");
            same(await page("mia", "2"), "");
        """)

    def test_never_subscribes_another_person_or_without_consent(self):
        self.run_page("""
            same(await page("mia", "1"), "status");            // unbekanntes Abo: nicht von selbst anmelden
            same(await page("mia", "1"), "");
            server.add(endpoint);
            same(await page("mia", "2"), "status");
            server.clear();
            same(await page("ole", "3"), "");                  // fremdes Abo bleibt unberührt
            same(await page("mia", "4"), "status,subscribe");
            permission = "denied"; server.clear();
            same(await page("mia", "5"), "");
        """)


@override_settings(MFA_ENABLED=True, MFA_REQUIRED=False, DEMO_MODE=False, DEMO_SANDBOX=False)
class LaterDutyTests(Base):
    """Die später eingeschaltete Pflicht gilt auch für schon verbundene Apps."""

    def test_existing_app_token_stops_until_the_factor_is_set_up(self):
        from core.api.views import generate_api_token

        raw, digest, prefix = generate_api_token()
        ApiToken.objects.create(user=self.mia, label="App", token_prefix=prefix, token_hash=digest, scopes=["read:me"])
        headers = {"authorization": f"Bearer {raw}"}
        self.assertEqual(self.client.get("/api/v1/me/", headers=headers).status_code, 200)

        SiteProfile.objects.update_or_create(pk=1, defaults={"mfa_required": True})
        blocked = self.client.get("/api/v1/me/", headers=headers)
        self.assertEqual(blocked.status_code, 403)
        self.assertIn("mfa_setup_required", blocked.content.decode())

        self.factor(self.mia)
        self.assertEqual(self.client.get("/api/v1/me/", headers=headers).status_code, 200)
