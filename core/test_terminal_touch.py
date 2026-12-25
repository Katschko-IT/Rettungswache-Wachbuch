"""Wachenterminal nur mit dem Finger: Leerlauf, Wege, Bildschirmtastatur, Doppeltipp.

Die Bedienung im Browser prüft tests/a11y/run-terminal.js.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import timedelta
from unittest import skipUnless

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.forms import CalendarEventForm, TotpConfirmForm
from core.models import CalendarEvent, HandoverEntry, PinboardNote, Station
from core.services import audit
from core.terminal import COOKIE_NAME, SESSION_LAST_SEEN
from core.test_terminal import CODE, TerminalTestCase
from core.wachalltag_models import Defect

LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/141.0.0.0 Safari/537.36"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0.0.0 Safari/537.36"
OSK_JS = settings.BASE_DIR / "core" / "static" / "core" / "osk.js"


def form_key(response) -> str:
    return re.search(r'name="form_key" value="([0-9a-f]{32})"', response.content.decode())[1]


class IdleTests(TerminalTestCase):
    def setUp(self):
        super().setUp()
        self.use_terminal()

    def age_session(self, seconds):
        session = self.client.session
        session[SESSION_LAST_SEEN] = (timezone.now() - timedelta(seconds=seconds)).timestamp()
        session.save()

    def test_activity_extends_the_session(self):
        self.unlock()
        self.age_session(100)
        self.assertEqual(self.client.post(reverse("terminal_active")).status_code, 200)
        self.assertGreater(self.client.session[SESSION_LAST_SEEN], timezone.now().timestamp() - 5)

    def test_activity_after_the_limit_ends_the_session(self):
        """NEGATIV: Die Meldung „wird bedient“ belebt keine abgelaufene Sitzung."""
        self.unlock()
        self.age_session(121)
        response = self.client.post(reverse("terminal_active"))
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response["Clear-Site-Data"], '"cache", "storage"')
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_expired_session_leaves_nothing_in_the_browser(self):
        """NEGATIV: Auch ohne „Sperren“ (Absturz, Ausfall) sieht die nächste Person nichts."""
        for name in ("terminal_home", "login"):
            response = self.client.get(reverse(name))
            self.assertEqual(response["Clear-Site-Data"], '"storage"', name)
        self.client.cookies.clear()
        self.assertNotIn("Clear-Site-Data", self.client.get(reverse("login")))

    def test_automatic_lock_does_not_claim_lost_input(self):
        """Der Browser sperrt per POST; kommt er nach dem Server, ging trotzdem nichts verloren."""
        self.unlock()
        self.age_session(121)
        response = self.client.post(reverse("terminal_logout"), follow=True)
        self.assertNotContains(response, "nicht gespeichert")

    def test_activity_needs_a_session_and_post(self):
        self.assertEqual(self.client.post(reverse("terminal_active")).status_code, 401)
        self.unlock()
        self.assertEqual(self.client.get(reverse("terminal_active")).status_code, 405)

    def test_lost_input_is_explained(self):
        self.unlock()
        self.age_session(121)
        response = self.client.post(reverse("handover_create"), {"title": "weg"}, follow=True)
        self.assertEqual(response.redirect_chain[-1][0], reverse("terminal_home"))
        self.assertContains(response, "Die letzte Eingabe wurde nicht gespeichert.")
        self.assertFalse(HandoverEntry.objects.filter(title="weg").exists())


class WaysTests(TerminalTestCase):
    def setUp(self):
        super().setUp()
        self.use_terminal()

    def test_personal_login_ends_the_shared_session(self):
        self.unlock()
        self.assertContains(self.client.get(reverse("terminal_menu")), reverse("terminal_personal_login"))
        response = self.client.post(reverse("terminal_personal_login"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        page = self.client.get(reverse("login"))
        self.assertContains(page, "Zum Sperrbildschirm")
        self.assertContains(page, "data-idle-logout")

    def test_personal_login_needs_a_registered_terminal(self):
        """NEGATIV: Ein fremdes Gerät bekommt die Leiste des Terminals nicht."""
        del self.client.cookies[COOKIE_NAME]
        response = self.client.post(reverse("terminal_personal_login"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertNotContains(self.client.get(reverse("login")), "Zum Sperrbildschirm")

    def test_code_as_json(self):
        headers = {"Accept": "application/json"}
        wrong = self.client.post(reverse("terminal_home"), {"code": "0000"}, headers=headers)
        self.assertEqual((wrong.status_code, wrong.json()), (400, {"error": "Falscher Code."}))
        right = self.client.post(reverse("terminal_home"), {"code": CODE}, headers=headers)
        self.assertEqual(right.json(), {"url": reverse("terminal_menu")})
        self.assertIn("_auth_user_id", self.client.session)

    def test_everyday_pages_link_nowhere_forbidden(self):
        """Jeder interne Link, den der Alltagsmodus zeigt, führt auch hin."""
        modules = [f.name for f in Station._meta.fields if f.name.endswith("_enabled")]
        Station.objects.filter(pk=self.station.pk).update(**dict.fromkeys(modules, True))
        HandoverEntry.objects.create(station=self.station, title="Tor", details="klemmt", author=self.user)
        Defect.objects.create(station=self.station, title="Tor", description="klemmt", created_by=self.user)
        PinboardNote.objects.create(station=self.station, title="Aushang", body="Text", author=self.user)
        CalendarEvent.objects.create(
            station=self.station,
            title="Übung",
            starts_at=timezone.now(),
            ends_at=timezone.now() + timedelta(hours=1),
            created_by=self.user,
        )
        self.unlock()
        starts = [
            reverse(name)
            for name in (
                "terminal_menu", "handover_list", "handover_create", "defects_web", "defect_create_web",
                "calendar", "pinboard", "checklists", "tasks_today", "tasks_week", "tasks_month", "privacy", "help_index",
            )
        ]  # fmt: skip
        seen, dead = set(), []
        for start in starts:
            page = self.client.get(start)
            self.assertEqual(page.status_code, 200, start)
            for href in re.findall(r'<a\b[^>]*?\bhref="(/[^"#]*)', page.content.decode()):
                href = href.replace("&amp;", "&")
                if href in seen or href.startswith(("/static/", "/abmelden/")):
                    continue
                seen.add(href)
                response = self.client.get(href, follow=True)
                blocked = any(url == reverse("terminal_menu") for url, _status in response.redirect_chain)
                if response.status_code != 200 or blocked:
                    dead.append((start, href, response.status_code))
        self.assertGreater(len(seen), 15)
        self.assertEqual(dead, [])

    def test_defect_at_the_shared_screen_has_no_owner(self):
        self.unlock()
        self.assertNotContains(self.client.get(reverse("defect_create_web")), "Mir zuordnen")
        self.client.post(
            reverse("defect_create_web"),
            {
                "title": "Tür klemmt",
                "description": "Halle",
                "priority": "normal",
                "category": Defect.Category.choices[0][0],
                "assign": "1",
            },
        )
        self.assertIsNone(Defect.objects.get(title="Tür klemmt").owner)


class KeyboardOnLoginTests(TerminalTestCase):
    """Über die Domain kennt der Browser das Terminal vor der Registrierung nicht."""

    def has_keyboard(self, name, agent):
        return "core/osk" in self.client.get(reverse(name), headers={"User-Agent": agent}).content.decode()

    def test_only_linux_login_pages_get_it_without_registration(self):
        self.assertTrue(self.has_keyboard("login", LINUX))
        self.assertFalse(self.has_keyboard("login", WINDOWS))
        self.assertFalse(self.has_keyboard("privacy", LINUX))
        with override_settings(TERMINAL_ENABLED=False):
            self.assertFalse(self.has_keyboard("login", LINUX))


class FormOnceTests(TerminalTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.url = reverse("pinboard_create")
        self.data = {"title": "Dienstplan", "body": "Text", "category": PinboardNote.Category.INFO}

    def submit(self, key):
        return self.client.post(self.url, {**self.data, "form_key": key}, follow=True)

    def test_second_submit_of_the_same_form_is_dropped(self):
        key = form_key(self.client.get(self.url))
        self.submit(key)
        self.assertEqual(PinboardNote.objects.count(), 1)
        self.assertContains(self.submit(key), "nicht doppelt angelegt")
        self.assertEqual(PinboardNote.objects.count(), 1)

    def test_same_text_in_a_new_form_is_allowed(self):
        for _ in range(2):
            self.submit(form_key(self.client.get(self.url)))
        self.assertEqual(PinboardNote.objects.count(), 2)

    def test_errors_do_not_use_up_the_key(self):
        key = form_key(self.client.get(self.url))
        title, self.data["title"] = self.data["title"], ""
        self.submit(key)
        self.data["title"] = title
        self.submit(key)
        self.assertEqual(PinboardNote.objects.count(), 1)

    def test_key_counts_per_account(self):
        key = form_key(self.client.get(self.url))
        self.submit(key)
        self.client.force_login(self.admin)
        self.submit(key)
        self.assertEqual(PinboardNote.objects.count(), 2)


class PagesTests(TerminalTestCase):
    def test_audit_log_shows_events_without_an_account(self):
        audit(None, self.station, "terminal.code_failed", self.terminal, {"failures": 1})
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("audit_log")).status_code, 200)

    def test_calendar_labels_are_german(self):
        labels = {str(field.label) for field in CalendarEventForm().fields.values()}
        self.assertFalse({label for label in labels if "Ends" in label or "Starts" in label}, labels)

    def test_wrong_code_leaves_an_empty_field(self):
        form = TotpConfirmForm({"token": "123456"})
        self.assertTrue(form.is_valid())
        form.reject("Falsch")
        self.assertIn("Falsch", str(form.errors))
        self.assertNotIn("123456", str(form["token"]))

    @override_settings(QR_LOGIN_ENABLED=True, QR_LOGIN_ALLOW_INSECURE_TEST_ORIGIN=True)
    def test_signed_in_phone_goes_to_the_manual_code(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("qr_login_wait")), reverse("qr_login_manual"))


@skipUnless(shutil.which("node"), "node fehlt")
class KeyboardScriptTests(SimpleTestCase):
    def run_node(self, code):
        result = subprocess.run(
            ["node", "-e", f"const assert = require('assert'); const osk = require(process.argv[1]);\n{code}", OSK_JS],  # noqa: S607
            capture_output=True, text=True, check=False, timeout=60,
        )  # fmt: skip
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_decimal_input(self):
        """Ein Zahlenfeld verwirft „12.“; der Puffer behält das Komma."""
        self.run_node(
            """
            const typed = (keys) => {
              let state = { buffer: "", value: "" };
              for (const key of keys) state = osk.numberInput(state.buffer, key) || state;
              return state;
            };
            assert.equal(typed("12,50").value, "12.50");
            assert.equal(typed("1,2,3").value, "1.23");
            assert.deepEqual(typed("12,"), { buffer: "12.", value: "12" });
            assert.equal(typed(["1", "2", ",", "{bksp}", "5"]).value, "125");
            assert.equal(typed([",", "5"]).value, "0.5");
            """
        )

    def test_date_steps(self):
        self.run_node(
            """
            const january = new Date(2026, 0, 31, 14, 5);
            assert.equal(osk.dateValue(osk.dateStep(january, "month", 1), "date"), "2026-02-28");
            assert.equal(osk.dateValue(osk.dateStep(january, "day", 1), "datetime-local"), "2026-02-01T14:05");
            assert.equal(osk.dateValue(january, "time"), "14:05");
            """
        )
