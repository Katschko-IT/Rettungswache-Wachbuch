"""Seiten „Verwaltung“ und „Wer darf was“: Sichtbarkeit, Zustände, Wachenbindung, Abfragen."""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from coffee.models import CoffeeParticipant
from core.administration import ENTRIES, ENTRY_BY_KEY
from core.administration_state import COUNTS, Facts, Setup, attention_items, setup_steps
from core.deadline_reminders import JobStatus
from core.display_models import DisplayToken
from core.fleet_models import DisinfectantMaster, DisinfectionLevel, Vehicle
from core.integration_models import IntegrationConfig
from core.models import (
    ApiToken,
    CalendarFeedToken,
    ChatReport,
    Checklist,
    ChecklistItem,
    EmployeeActivation,
    Membership,
    RegistrationRequest,
    Station,
    StationTask,
    TotpDevice,
)
from core.mpg_models import MedicalDevice
from core.orga_models import StationContact
from core.site_profile import SiteProfile
from core.terminal_models import StationTerminal
from core.test_administration_rights import FUNCTIONS, MODULES_ON
from core.test_host_health import StatusFileMixin, alerting, iso, status
from core.test_query_counts import QueryCountMixin
from core.test_terminal import TerminalTestCase
from core.wachalltag_models import StationAsset
from core.warehouse_models import MedicalItem, StorageLocation

Role = Membership.Role
URL = "administration"
PASSWORD = "x-test-pass-123"
VIEWERS = [(role, function) for role in Role.values for function in ("", *FUNCTIONS)]


class AdministrationTestCase(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.station = Station.objects.create(name="RW Nord", slug="rw-nord", **MODULES_ON)

    def member(self, role=Role.ADMIN, function="", station=None, name="person", **user):
        account = User.objects.create_user(name, password=PASSWORD, **user)
        extra = {function: True} if function else {}
        return Membership.objects.create(user=account, station=station or self.station, role=role, **extra)

    def page(self, membership=None, url=URL, query=""):
        if membership is not None:
            self.client.force_login(membership.user)
        return self.client.get(reverse(url) + query)

    @staticmethod
    def keys(response):
        return {row["key"] for group in response.context["groups"] for row in group["rows"]}


class VisibilityTests(AdministrationTestCase):
    def expected(self, role, function):
        """Von Hand aufgeschrieben, nicht aus dem Register berechnet."""
        lead = {
            "vehicles",
            "disinfection_plan",
            "medical_devices",
            "items",
            "schedules",
            "tasks",
            "instructions",
            "trainings",
            "equipment",
            "news",
            "calendar_feeds",
            "reminders",
            "paper",
        }
        coffee = {"coffee_settings", "coffee_participants", "coffee_book", "coffee_count"}
        by_function = {
            "": set(),
            "is_mpg_lead": {"medical_devices", "reminders"},
            "is_hygiene_lead": {"disinfection_plan"},
            "is_material_lead": {"items", "reminders"},
            "is_fleet_lead": {"vehicles", "reminders"},
            "is_safety_lead": {"trainings", "reminders"},
        }[function]
        return {
            Role.MEMBER: by_function,
            Role.CASHIER: coffee | by_function,
            Role.SHIFT_LEAD: lead,
            Role.AUDITOR: set(),
        }[role]

    def test_every_role_and_function_sees_exactly_its_entries(self):
        membership = self.member()
        self.client.force_login(membership.user)
        for role, function in VIEWERS:
            if role == Role.ADMIN:
                continue
            with self.subTest(role=role, function=function):
                Membership.objects.filter(pk=membership.pk).update(
                    role=role, **{field: field == function for field in FUNCTIONS}
                )
                expected = self.expected(role, function)
                response = self.page()
                more = self.client.get(reverse("more"))
                link = f'data-nav="administration" data-order="{len(more.context["nav_conf"]["entries"]) + 1}"'
                if not expected:
                    self.assertEqual(response.status_code, 403)
                    self.assertNotContains(more, reverse(URL))
                    continue
                self.assertEqual(self.keys(response), expected)
                self.assertContains(more, link)
                self.assertContains(more, 'data-more="administration"')
                self.assertIsNone(response.context["setup"])

    def test_master_admin_sees_everything_but_the_cash_book(self):
        keys = self.keys(self.page(self.member()))
        built = {entry.key for entry in ENTRIES if entry.url}
        self.assertEqual(built - keys, {"coffee_book", "coffee_count", "feedback", "django_admin"})

    def test_entries_follow_the_modules(self):
        Station.objects.filter(pk=self.station.pk).update(**dict.fromkeys(MODULES_ON, False))
        keys = self.keys(self.page(self.member()))
        self.assertFalse({entry.key for entry in ENTRIES if entry.modules} & keys)
        lead = self.member(Role.MEMBER, "is_mpg_lead", name="mpg")
        self.assertEqual(self.page(lead).status_code, 403)

    def test_no_dead_link_for_any_viewer(self):
        membership = self.member()
        self.client.force_login(membership.user)
        for modules in (True, False):
            Station.objects.filter(pk=self.station.pk).update(**dict.fromkeys(MODULES_ON, modules))
            for role, function in VIEWERS:
                Membership.objects.filter(pk=membership.pk).update(
                    role=role, **{field: field == function for field in FUNCTIONS}
                )
                response = self.page()
                if response.status_code == 403:
                    continue
                urls = {row["url"] for group in response.context["groups"] for row in group["rows"] if row["url"]}
                urls |= {item.url for item in response.context["attention"]}
                if response.context["setup"]:
                    for step in response.context["setup"].steps:
                        urls |= {step.url, *(url for _label, url in step.links)}
                for url in urls:
                    with self.subTest(url=url, role=role, function=function, modules=modules):
                        self.assertEqual(self.client.get(url).status_code, 200)

    def test_only_get_and_login(self):
        self.assertEqual(self.client.get(reverse(URL)).status_code, 302)
        self.client.force_login(self.member().user)
        self.assertEqual(self.client.post(reverse(URL)).status_code, 405)

    def test_navigation_marks_administration_only_on_its_own_pages(self):
        self.client.force_login(self.member().user)
        marked = 'aria-current="page"'
        for name in (URL, "team", "station_settings", "display_tokens", "system_status", "audit_log"):
            html = self.client.get(reverse(name)).content.decode()
            nav = html[html.index('<nav class="app-nav') :]
            nav = nav[: nav.index("</nav>")]
            with self.subTest(page=name):
                self.assertEqual(nav.count(marked), 1)
                self.assertIn(marked, nav[nav.index('data-nav="administration"') :])
        html = self.client.get(reverse("mpg_dashboard")).content.decode()
        self.assertNotIn(marked, html[html.index('data-nav="administration"') :][:200])

    def test_auditor_keeps_audit_under_more(self):
        response = self.client.get(reverse("more"), follow=True)
        self.client.force_login(self.member(Role.AUDITOR).user)
        response = self.client.get(reverse("more"))
        self.assertContains(response, 'data-more="audit"')
        self.assertNotContains(response, 'data-more="push"')

    @override_settings(TERMINAL_ENABLED=False)
    def test_server_switch_off_shows_reason_instead_of_link(self):
        response = self.page(self.member())
        row = next(row for group in response.context["groups"] for row in group["rows"] if row["key"] == "terminal")
        self.assertEqual(row["url"], "")
        self.assertContains(response, "Auf dem Server ausgeschaltet")
        self.assertContains(response, "Datei .env")

    def test_page_names_no_person_and_no_server_details(self):
        IntegrationConfig.objects.create(
            email_host="smtp.geheim.example",
            email_from="wache@geheim.example",
            health_alert_email="alarm@geheim.example",
        )
        self.member(name="berta", role=Role.MEMBER, first_name="Berta", last_name="Beispiel", email="b@geheim.example")
        response = self.page(self.member(first_name="Anna"))
        for text in ("geheim.example", "Berta", "Beispiel", "berta"):
            self.assertNotContains(response, text)


class TerminalTests(TerminalTestCase):
    def test_terminal_has_no_administration(self):
        self.use_terminal()
        self.unlock()
        for name in (URL, "administration_roles"):
            self.assertNotEqual(self.client.get(reverse(name)).status_code, 200)
        response = self.client.get(reverse("dashboard"), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-nav="administration"')


class RolesPageTests(AdministrationTestCase):
    def test_only_the_master_admin_opens_it(self):
        for role in Role.values:
            with self.subTest(role=role):
                response = self.page(self.member(role, name=role), "administration_roles")
                self.assertEqual(response.status_code, 200 if role == Role.ADMIN else 403)

    def test_filters(self):
        admin = self.member()

        def labels(query):
            response = self.page(admin, "administration_roles", query)
            return {str(row["label"]) for area in response.context["areas"] for row in area["rows"]}

        self.assertNotIn("Audit und Prüfbericht lesen", labels("?rolle=shift_lead"))
        self.assertEqual(labels("?rolle=auditor"), {"Audit und Prüfbericht lesen"})
        self.assertIn("Desinfektionsplan ändern und bestätigen", labels("?rolle=member&funktion=hygiene"))
        self.assertEqual(labels("?rolle=unsinn&funktion=%3Cscript%3E"), labels(""))
        self.assertContains(self.page(admin, "administration_roles", "?funktion=mpg"), "keine zusätzlichen Rechte")

    def test_module_off_is_marked(self):
        Station.objects.filter(pk=self.station.pk).update(coffee_enabled=False)
        self.assertContains(self.page(self.member(), "administration_roles"), "Modul aus", count=3)

    def test_forms_that_assign_a_role_explain_it(self):
        admin = self.member()
        other = self.member(Role.MEMBER, name="zweite")
        self.client.force_login(admin.user)
        for url in (reverse("membership_update", args=[other.pk]), reverse("team_user_create"), reverse("team_create")):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), "Was darf welche Rolle?")


class AttentionTests(StatusFileMixin, AdministrationTestCase):
    def texts(self, membership):
        fresh = Membership.objects.select_related("station", "user").get(pk=membership.pk)
        entries = [entry for entry in ENTRIES if entry.visible_to(fresh)]
        return [item.text for item in attention_items(Facts(fresh, entries))]

    def test_empty(self):
        self.write(status())
        response = self.page(self.member())
        self.assertEqual(response.context["attention"], [])
        self.assertContains(response, "Gerade ist nichts zu erledigen.")

    def test_registration_waits_until_it_is_handled(self):
        admin = self.member()
        waiting = User.objects.create_user("neu", password=PASSWORD)
        request = RegistrationRequest.objects.create(user=waiting, preferred_station=self.station)
        with mock.patch("core.community_views.registration_enabled", return_value=True):
            self.assertEqual(self.texts(admin), ["1 Person wartet auf Freigabe"])
            RegistrationRequest.objects.filter(pk=request.pk).update(status=RegistrationRequest.Status.REJECTED)
            self.assertEqual(self.texts(admin), [])
        with mock.patch("core.community_views.registration_enabled", return_value=False):
            RegistrationRequest.objects.filter(pk=request.pk).update(status=RegistrationRequest.Status.PENDING)
            self.assertEqual(self.texts(admin), [])

    def test_server_problem_is_urgent_first_and_only_for_the_admin(self):
        self.write(alerting())
        DisinfectionLevel.objects.create(station=self.station, name="Stufe 1")
        response = self.page(self.member())
        first, second = response.context["attention"]
        self.assertEqual((first.text, first.urgent), ("Server: 1 Punkt prüfen", True))
        self.assertFalse(second.urgent)
        self.assertContains(response, "Dringend")
        self.assertNotContains(response, "data-host-health")
        lead = self.member(Role.SHIFT_LEAD, name="leitung")
        self.assertEqual(self.texts(lead)[0], "1 Desinfektionsstufe nicht bestätigt")

    def test_silent_monitoring_is_reported(self):
        self.write(status(checked_at=iso(timezone.now() - timedelta(days=2))))
        self.assertIn("Die Server-Überwachung meldet sich nicht mehr", self.texts(self.member()))

    def test_reminders(self):
        admin = self.member()
        now = timezone.now()
        fine = JobStatus(last_success_at=now)
        cases = (
            ({"reminders": JobStatus(), "digest": JobStatus()}, False),
            ({"reminders": fine, "digest": fine}, False),
            ({"reminders": JobStatus(last_success_at=now - timedelta(hours=49)), "digest": fine}, True),
            ({"reminders": fine, "digest": JobStatus(last_success_at=now - timedelta(days=9))}, True),
            ({"reminders": JobStatus(last_success_at=now, error_at=now), "digest": fine}, True),
        )
        for jobs, late in cases:
            with self.subTest(jobs=jobs), mock.patch("core.deadline_reminders.schedule_status", return_value=jobs):
                self.assertEqual("Erinnerungen laufen nicht" in self.texts(admin), late)

    @override_settings(TERMINAL_ENABLED=True)
    def test_locked_terminal(self):
        admin = self.member()
        terminal = StationTerminal.objects.create(
            station=self.station,
            token_hash="a" * 64,
            created_by=admin.user,
            locked_until=timezone.now() + timedelta(minutes=5),
        )
        self.assertEqual(len(self.texts(admin)), 1)
        terminal.revoked_at = timezone.now()
        terminal.save()
        self.assertEqual(self.texts(admin), [])

    def test_shift_lead_and_cashier(self):
        lead = self.member(Role.SHIFT_LEAD, name="leitung")
        self.assertIn("Anlegen kann sie der Master-Admin.", self.texts(lead)[0])
        Checklist.objects.create(station=self.station, title="Tagescheck")
        self.assertEqual(self.texts(lead), [])
        cashier = self.member(Role.CASHIER, name="kasse")
        self.assertEqual(self.texts(cashier), ["Noch niemand nimmt an der Kaffeekasse teil"])
        CoffeeParticipant.objects.create(station=self.station, user=lead.user, since=timezone.localdate())
        self.assertEqual(self.texts(cashier), [])

    def test_function_sees_cards_of_its_own_area_only(self):
        cards = [
            {
                "key": key,
                "href": "/x/",
                "title": title,
                "subtitle": "Jetzt",
                "value": 2,
                "attention": True,
                "tone": "warn",
            }
            for key, title in (("mpg", "Geräte"), ("warehouse", "Artikel"))
        ]
        with mock.patch("core.module_overview.module_attention_cards", return_value=cards) as build:
            self.assertEqual(self.texts(self.member(Role.MEMBER, "is_mpg_lead", name="mpg")), ["2 Geräte: Jetzt"])
            build.reset_mock()
            self.texts(self.member(Role.MEMBER, "is_hygiene_lead", name="hygiene"))
            build.assert_not_called()


class SetupTests(StatusFileMixin, AdministrationTestCase):
    def setUp(self):
        super().setUp()
        Station.objects.filter(pk=self.station.pk).update(
            **dict.fromkeys(MODULES_ON, False) | {"checklists_enabled": True, "display_enabled": True}
        )
        self.admin = self.member()

    def steps(self):
        fresh = Membership.objects.select_related("station", "user").get(pk=self.admin.pk)
        return {step.key: step for step in setup_steps(Facts(fresh, []))}

    def assert_done(self, *keys):
        steps = self.steps()
        self.assertEqual({key for key in keys if steps[key].done}, set(keys))

    @override_settings(MFA_ENABLED=True, TERMINAL_ENABLED=True, EMAIL_HOST="")
    def test_every_step_in_both_states(self):
        steps = self.steps()
        self.assertEqual([key for key, step in steps.items() if step.done], [])
        self.assertEqual(steps["mfa"].url, reverse("mfa_setup"))
        self.assertIn("Checklisten", steps["content"].text)

        Station.objects.filter(pk=self.station.pk).update(street="Weg 1", postal_code="12345", city="Ort")
        checklist = Checklist.objects.create(station=self.station, title="Tagescheck")
        self.assertFalse(self.steps()["content"].done, "Eine Checkliste ohne Prüfpunkt ist kein Inhalt.")
        ChecklistItem.objects.create(checklist=checklist, text="Sauerstoff")
        TotpDevice.objects.create(user=self.admin.user, secret="x", is_confirmed=True)
        self.assert_done("station", "content", "mfa")

        second = self.member(name="zweite")
        self.assert_done("people", "second_admin")
        steps = self.steps()
        self.assertEqual((steps["mfa"].done, steps["mfa"].url), (False, reverse("team")))
        TotpDevice.objects.create(user=second.user, secret="y", is_confirmed=True)

        IntegrationConfig.objects.create(email_host="smtp.example.org", email_from="wache@example.org")
        profile = SiteProfile.objects.create(operator_name="Kreis")
        self.assertFalse(self.steps()["legal"].done)
        for field, value in {
            "street": "Weg 1",
            "postal_code": "12345",
            "city": "Ort",
            "email": "info@example.org",
        }.items():
            setattr(profile, field, value)
        profile.save()
        self.write(status())
        cache.clear()
        self.assert_done("mfa", "email", "legal", "backup")

        from core.terminal import set_station_code

        set_station_code(self.station, "4826", set_by=self.admin.user)
        now = timezone.now()
        terminal = StationTerminal.objects.create(station=self.station, token_hash="a" * 64, created_by=self.admin.user)
        display = DisplayToken.objects.create(station=self.station, label="Flur", token_hash="b" * 64)
        token = ApiToken.objects.create(user=second.user, label="Handy", token_prefix="abc", token_hash="c" * 64)
        steps = self.steps()
        self.assertTrue(steps["terminal_code"].done)
        self.assertFalse(steps["terminal"].done or steps["display"].done or steps["app"].done)
        for item in (terminal, display, token):
            type(item).objects.filter(pk=item.pk).update(last_used_at=now)
        self.assert_done(*self.steps())
        self.assertTrue(Setup(list(self.steps().values())).complete)

        page = self.page(self.admin)
        self.assertContains(page, "Einrichtung abgeschlossen.")
        self.assertNotContains(page, "<progress")
        self.assertContains(self.page(query="?einrichtung=alle"), "<progress")

    def test_unmonitored_backup_is_never_done_and_not_counted(self):
        step = self.steps()["backup"]
        self.assertEqual((step.done, step.required, step.state.text), (False, False, "Nicht überwacht"))
        self.assertIn("staffeta status", step.text)
        self.write(status(checked_at=iso(timezone.now() - timedelta(days=2))))
        self.assertFalse(self.steps()["backup"].done)
        self.write(status(backup={"newest_at": None, "age_hours": None}))
        step = self.steps()["backup"]
        self.assertEqual((step.done, step.required), (False, True))

    def test_terminal_service_account_is_no_person(self):
        from core.terminal import set_station_code

        set_station_code(self.station, "4826", set_by=self.admin.user)
        self.assertEqual(Membership.objects.filter(station=self.station).count(), 2)
        self.assertFalse(self.steps()["people"].done)

    def test_progress_counts_required_steps_only(self):
        page = self.page(self.admin)
        setup = page.context["setup"]
        self.assertEqual(setup.required_total, sum(step.required for step in setup.steps))
        self.assertContains(page, f"{setup.required_done} von {setup.required_total} Pflichtschritten fertig")
        order = [step.required for step in setup.open_steps]
        self.assertEqual(order, sorted(order, reverse=True))


def fill(station, tag, amount=1, *, by):
    """Von allem etwas, was die Seite zählt."""
    now = timezone.now()
    for number in range(amount):
        name = f"{tag}-{number}"
        user = User.objects.create(username=name)
        Membership.objects.create(user=user, station=station, role=Role.ADMIN)
        RegistrationRequest.objects.create(user=User.objects.create(username=f"r-{name}"), preferred_station=station)
        EmployeeActivation.objects.create(
            station=station,
            user=User.objects.create(username=f"i-{name}"),
            token_hash=f"{name:x<64}",
            expires_at=now + timedelta(days=1),
            created_by=by,
        )
        Vehicle.objects.create(station=station, slug=name, call_sign=name, license_plate=name[-20:])
        MedicalDevice.objects.create(station=station, slug=name, name=name)
        MedicalItem.objects.create(station=station, slug=name, name=name)
        StorageLocation.objects.create(station=station, slug=name, name=name)
        DisinfectantMaster.objects.create(station=station, name=name)
        DisinfectionLevel.objects.create(station=station, name=name)
        ChecklistItem.objects.create(checklist=Checklist.objects.create(station=station, title=name), text="Sauerstoff")
        StationTask.objects.create(station=station, title=name)
        StationContact.objects.create(station=station, name=name, phone_primary="1")
        StationAsset.objects.create(station=station, asset_id=name, label=name)
        CoffeeParticipant.objects.create(station=station, user=user, since=timezone.localdate())
        StationTerminal.objects.create(
            station=station,
            token_hash=f"t-{name:x<60}",
            created_by=by,
            last_used_at=now,
            locked_until=now + timedelta(hours=1),
        )
        DisplayToken.objects.create(station=station, label=name, token_hash=f"d-{name:x<60}", last_used_at=now)
        ApiToken.objects.create(
            user=user, label=name, token_prefix="abc", token_hash=f"a-{name:x<60}", last_used_at=now
        )
        CalendarFeedToken.objects.create(station=station, label=name, token=name, created_by=by)
        ChatReport.objects.create(
            station=station,
            reporter=user,
            reported=by,
            scope=ChatReport.Scope.STATION,
            message_id=number + 1,
            message_created_at=now,
            reason=ChatReport.Reason.OTHER,
        )


@override_settings(TERMINAL_ENABLED=True, MFA_ENABLED=True)
class IsolationTests(StatusFileMixin, AdministrationTestCase):
    def snapshot(self, membership):
        context = self.page(membership).context
        return (
            [(row["key"], row["state"]) for group in context["groups"] for row in group["rows"]],
            context["attention"],
            context["setup"].steps if context["setup"] else None,
        )

    def test_other_station_never_changes_a_state(self):
        viewers = [
            self.member(role, function, name=f"{role}{function}")
            for role, function in VIEWERS
            if role != Role.AUDITOR and (function or role != Role.MEMBER)
        ]
        for viewer in viewers:  # Erstaufruf legt ggf. Standarddaten an
            self.page(viewer)
        before = [self.snapshot(viewer) for viewer in viewers]
        other = Station.objects.create(name="RW Süd", slug="rw-sued", **MODULES_ON)
        with mock.patch("core.community_views.registration_enabled", return_value=True):
            fill(other, "fremd", 2, by=User.objects.create(username="fremde-leitung"))
            for viewer, expected in zip(viewers, before, strict=True):
                with self.subTest(viewer=viewer.user.username):
                    self.assertEqual(self.snapshot(viewer), expected)

    def test_every_count_sees_the_own_station(self):
        """Gegenprobe: Die Zählungen aus test_other_station… sind nicht einfach immer leer."""
        fill(self.station, "eigen", 2, by=User.objects.create(username="leitung"))
        untouched = {"schedules", "instructions", "trainings", "terminal_codes", "errors"}
        for name in set(COUNTS) - untouched:
            with self.subTest(count=name):
                self.assertEqual(COUNTS[name](self.station).count(), 2)


@override_settings(TERMINAL_ENABLED=True, MFA_ENABLED=True)
class QueryBudgetTests(StatusFileMixin, QueryCountMixin, AdministrationTestCase):
    def budget(self, role, upper, function="", url=URL):
        self.write(status())
        viewer = self.member(role, function)
        self.client.force_login(viewer.user)
        fill(self.station, "a", 2, by=viewer.user)
        self.assert_constant(reverse(url), lambda: fill(self.station, "b", 38, by=viewer.user), upper=upper)

    def test_master_admin(self):
        self.budget(Role.ADMIN, 18)

    def test_shift_lead(self):
        self.budget(Role.SHIFT_LEAD, 10)

    def test_cashier(self):
        self.budget(Role.CASHIER, 9)

    def test_member_with_function(self):
        for function in FUNCTIONS:
            with self.subTest(function=function):
                viewer = self.member(Role.MEMBER, function, name=function)
                self.client.force_login(viewer.user)
                self.client.get(reverse(URL))
                self.assertLessEqual(len(self.queries(reverse(URL))), 14)

    def test_roles_page(self):
        self.budget(Role.ADMIN, 7, url="administration_roles")

    def test_navigation_adds_no_query(self):
        self.client.force_login(self.member().user)
        self.client.get(reverse("more"))
        with_entry = len(self.queries(reverse("more")))
        with mock.patch("core.administration.has_administration", return_value=False):
            self.assertEqual(len(self.queries(reverse("more"))), with_entry)


@override_settings(DEMO_MODE=True, DEMO_SANDBOX=True, MFA_REQUIRED=False)
class DemoTests(StatusFileMixin, TestCase):
    def test_demo_shows_no_server_state_setup_or_blocked_entry(self):
        from core.demo_sandbox import SESSION_KEY, create_sandbox

        cache.clear()
        self.write(alerting())
        sandbox, users = create_sandbox()
        self.client.force_login(users["demo-admin"])
        session = self.client.session
        session[SESSION_KEY] = sandbox.pk
        session.save()
        with CaptureQueriesContext(connection):
            response = self.client.get(reverse(URL))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["setup"])
        self.assertFalse([item for item in response.context["attention"] if "Server" in item.text])
        rows = {row["key"]: row for group in response.context["groups"] for row in group["rows"]}
        self.assertFalse({key for key in rows if not ENTRY_BY_KEY[key].demo})
        for key, row in rows.items():
            if ENTRY_BY_KEY[key].server_wide:
                self.assertIsNone(row["state"], key)
