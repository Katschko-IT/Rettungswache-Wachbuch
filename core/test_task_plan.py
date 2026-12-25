"""Tages-, Wochen- und Monatsaufgaben in Web und App (ADR-0007)."""

from __future__ import annotations

import re
from datetime import date, time, timedelta

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import translation

from core.api.views import DEFAULT_MOBILE_SCOPES, generate_api_token
from core.forms import StationTaskForm
from core.models import ApiToken, AuditEvent, Membership, Station, StationTask, StationTaskCompletion
from core.task_board import day_board, month_tasks, next_task_day_start, week_board
from core.terminal import set_station_code
from core.test_task_day import FRI, THU, Band, Repeat, TaskDayTestCase, at, local

MON = date(2026, 12, 21)
SUN = date(2026, 12, 27)
NOW = local(FRI, 9)
ONCE = {"band": Band.EXTRA, "repeat": Repeat.ONCE}
MONTHLY = {"band": Band.EXTRA, "repeat": Repeat.MONTHLY}


def days(first, count):
    return [first + timedelta(days=offset) for offset in range(count)]


class MonthlyWeekdayTests(SimpleTestCase):
    def dates(self, week, weekday, year=2026, **kwargs):
        task = StationTask(repeat=Repeat.MONTHLY, month_week=week, weekday=weekday, **kwargs)
        return [day for day in days(date(year, 1, 1), 365) if task.applies_to_date(day)]

    def test_first_friday_and_last_monday(self):
        first_friday = self.dates(1, 4)
        self.assertEqual(first_friday[:3], [date(2026, 1, 2), date(2026, 2, 6), date(2026, 3, 6)])
        last_monday = self.dates(5, 0)
        self.assertEqual(last_monday[:3], [date(2026, 1, 26), date(2026, 2, 23), date(2026, 3, 30)])
        for found in (first_friday, last_monday, self.dates(4, 6)):
            self.assertEqual([day.month for day in found], list(range(1, 13)))

    def test_fourth_and_last_differ_in_long_months(self):
        # Januar 2026 hat fünf Freitage.
        self.assertEqual(self.dates(4, 4)[0], date(2026, 1, 23))
        self.assertEqual(self.dates(5, 4)[0], date(2026, 1, 30))

    def test_interval_and_limits(self):
        found = self.dates(2, 1, repeat_interval=3, start_date=date(2026, 2, 11), end_date=date(2026, 8, 31))
        # Der 10. Februar liegt vor dem ersten Termin.
        self.assertEqual(found, [date(2026, 5, 12), date(2026, 8, 11)])

    def test_day_of_month_stays_as_it_was(self):
        task = StationTask(repeat=Repeat.MONTHLY, month_day=31)
        self.assertTrue(task.applies_to_date(date(2026, 2, 28)))
        self.assertFalse(StationTask(repeat=Repeat.MONTHLY).applies_to_date(date(2026, 2, 28)))


class RepeatLabelTests(SimpleTestCase):
    CASES = (
        ({"repeat": Repeat.ONCE}, "Einmalig", "Once"),
        ({"repeat": Repeat.DAILY}, "Jeden Tag", "Every day"),
        ({"repeat": Repeat.DAILY, "repeat_interval": 3}, "Alle 3 Tage", "Every 3 days"),
        ({"repeat": Repeat.WEEKLY, "weekdays": "0"}, "Jeden Montag", "Every Monday"),
        (
            {"repeat": Repeat.WEEKLY, "weekdays": "0,2,4"},
            "Jeden Montag, Mittwoch und Freitag",
            "Every Monday, Wednesday and Friday",
        ),
        (
            {"repeat": Repeat.WEEKLY, "weekdays": "3", "repeat_interval": 2},
            "Alle 2 Wochen am Donnerstag",
            "Every 2 weeks on Thursday",
        ),
        ({"repeat": Repeat.MONTHLY, "month_day": 15}, "Jeden Monat am 15.", "Every month on day 15"),
        (
            {"repeat": Repeat.MONTHLY, "month_day": 31},
            "Jeden Monat am letzten Tag",
            "Every month on the last day",
        ),
        (
            {"repeat": Repeat.MONTHLY, "month_day": 1, "repeat_interval": 6},
            "Alle 6 Monate am 1.",
            "Every 6 months on day 1",
        ),
        (
            {"repeat": Repeat.MONTHLY, "month_week": 5, "weekday": 0},
            "Jeden letzten Montag im Monat",
            "Every last Monday of the month",
        ),
        (
            {"repeat": Repeat.MONTHLY, "month_week": 1, "weekday": 4},
            "Jeden 1. Freitag im Monat",
            "Every 1st Friday of the month",
        ),
        (
            {"repeat": Repeat.MONTHLY, "month_week": 2, "weekday": 1, "repeat_interval": 3},
            "Alle 3 Monate am 2. Dienstag",
            "Every 3 months on the 2nd Tuesday",
        ),
    )

    def test_label_in_both_languages(self):
        for fields, german, english in self.CASES:
            for language, expected in (("de", german), ("en", english)):
                with self.subTest(expected=expected), translation.override(language):
                    self.assertEqual(str(StationTask(**fields).repeat_label), expected)


class MonthlyFormTests(TaskDayTestCase):
    def form(self, instance=None, **data):
        return StationTaskForm(
            {
                "title": "Durchsicht",
                "band": "extra",
                "use_band_color": "on",
                "repeat": "monthly",
                "repeat_interval": "1",
                "sort_order": "10",
                "is_active": "on",
                **data,
            },
            instance=instance,
        )

    def test_weekday_in_the_month(self):
        self.user = self.lead.user
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("task_create"), self.form(month_week="5", month_weekday="0", month_day="12").data
        )
        self.assertRedirects(response, reverse("tasks_manage"))
        task = StationTask.objects.get(title="Durchsicht")
        self.assertEqual((task.month_week, task.weekday, task.month_day), (5, 0, None))
        self.assertContains(self.client.get(reverse("tasks_manage")), "Jeden letzten Montag im Monat")
        edit = self.client.get(reverse("task_edit", args=[task.pk]))
        self.assertContains(edit, '<option value="5" selected>')
        self.assertEqual(edit.context["form"]["month_weekday"].value(), 0)

    def test_each_choice_needs_its_own_field(self):
        self.assertIn("month_day", self.form().errors)
        self.assertIn("month_weekday", self.form(month_week="2").errors)
        self.assertIn("month_week", self.form(month_week="6", month_weekday="1").errors)
        self.assertTrue(self.form(month_day="12").is_valid())

    def test_interval_may_be_missing_only_for_single_tasks(self):
        # ui.js sendet ausgeblendete Felder nicht mit.
        task = self.make("Alle drei Tage", repeat_interval=3)
        data = self.form(repeat="once", start_date="2026-12-24").data
        del data["repeat_interval"]
        for value in ({}, {"repeat_interval": ""}):
            form = StationTaskForm({**data, **value}, instance=task)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.save().repeat_interval, 1)
        for repeat in ("daily", "monthly", ""):
            self.assertIn("repeat_interval", StationTaskForm({**data, "repeat": repeat}).errors)
        self.assertIn("required", str(StationTaskForm()["repeat_interval"]))

    def test_switching_back_clears_the_weekday(self):
        task = self.make("Durchsicht", month_week=1, weekday=4, **MONTHLY)
        for data, expected in (
            ({"month_day": "12"}, (None, None, 12)),
            ({"repeat": "daily", "month_week": "1", "month_weekday": "4"}, (None, None, 12)),
        ):
            form = self.form(instance=task, **{"month_day": "12", **data})
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            task.refresh_from_db()
            self.assertEqual((task.month_week, task.weekday, task.month_day), expected)

    def test_new_stations_get_the_first_friday(self):
        station = Station.objects.create(name="Neue Wache", slug="neue-wache")
        Membership.objects.filter(pk=self.member.pk).update(station=station)
        with self.at(NOW):
            self.client.get(reverse("tasks_today"))
        task = StationTask.objects.get(station=station, title="Monatliche Fahrzeugdurchsicht")
        self.assertEqual(task.repeat_label, "Jeden 1. Freitag im Monat")
        self.assertTrue(task.applies_to_date(date(2027, 1, 1)))
        self.assertFalse(task.applies_to_date(FRI))


class SharedTickTests(TaskDayTestCase):
    """Einmalige Aufgaben mit Frist: ein Häkchen für alle Tage."""

    def setUp(self):
        super().setUp()
        self.task = self.make("Rettungsweste prüfen", start_date=MON, due_date=SUN, **ONCE)

    def state(self, day):
        board = day_board(self.station, day)
        return [
            bool(item["completion"])
            for group in board["groups"].values()
            for item in group
            if item["task"] == self.task
        ]

    def test_tick_counts_on_every_day_and_is_stored_once(self):
        with self.at(NOW):
            for day in (THU, FRI, SUN, FRI):
                self.toggle(self.task, tag=day.isoformat())
            self.assertEqual(StationTaskCompletion.objects.count(), 1)
            self.assertEqual([self.state(day) for day in days(MON, 8)], [[True]] * 7 + [[]])

    def test_reopening_on_any_day_removes_it_everywhere(self):
        with self.at(NOW):
            self.toggle(self.task, tag=THU.isoformat())
            self.toggle(self.task, done=False, tag=SUN.isoformat())
            self.assertFalse(StationTaskCompletion.objects.exists())
            self.assertEqual([self.state(day) for day in days(MON, 7)], [[False]] * 7)
        self.assertEqual(AuditEvent.objects.filter(action="station_task.reopened").count(), 1)

    def test_reopening_clears_ticks_from_before_the_update(self):
        for day in (MON, THU):
            StationTaskCompletion.objects.create(
                task=self.task, station=self.station, work_date=day, completed_by=self.member.user
            )
        with self.at(NOW):
            self.toggle(self.task, done=False, tag=FRI.isoformat())
        self.assertFalse(StationTaskCompletion.objects.exists())

    def test_overdue_task_stays_visible_on_the_day_it_was_done(self):
        StationTask.objects.filter(pk=self.task.pk).update(due_date=THU)
        with self.at(NOW):
            self.assertEqual(self.state(FRI), [False])
            self.toggle(self.task, tag=FRI.isoformat())
            self.assertEqual([self.state(day) for day in days(THU, 3)], [[True], [True], []])
            self.toggle(self.task, done=False, tag=FRI.isoformat())
            self.assertEqual([self.state(day) for day in days(THU, 3)], [[False]] * 3)

    def test_shared_tick_opens_on_days_after_it(self):
        StationTask.objects.filter(pk=self.task.pk).update(due_date=THU)
        with self.at(NOW):
            self.toggle(self.task, tag=THU.isoformat())
            self.toggle(self.task, tag=FRI.isoformat())
            self.assertEqual(StationTaskCompletion.objects.get().work_date, THU)
            self.toggle(self.task, done=False, tag=SUN.isoformat())
            self.assertFalse(StationTaskCompletion.objects.exists())

    def test_days_outside_the_period_stay_refused(self):
        StationTask.objects.filter(pk=self.task.pk).update(due_date=THU, end_date=FRI)
        with self.at(NOW):
            for day in (MON - timedelta(days=1), FRI + timedelta(days=1)):
                self.toggle(self.task, tag=day.isoformat())
                self.assertFalse(StationTaskCompletion.objects.exists())
            self.toggle(self.task, tag=FRI.isoformat())
            self.toggle(self.task, done=False, tag=SUN.isoformat())
        self.assertEqual(StationTaskCompletion.objects.get().work_date, FRI)

    def test_ticks_from_before_the_first_day_are_kept(self):
        """Eine tägliche Aufgabe wird einmalig mit Frist: Alte Tage bleiben erledigt."""
        old = days(MON - timedelta(days=10), 10)
        for day in old:
            StationTaskCompletion.objects.create(
                task=self.task, station=self.station, work_date=day, completed_by=self.member.user
            )
        stored = StationTaskCompletion.objects.order_by("work_date").values_list("work_date", flat=True)
        for due in (SUN, THU):
            StationTask.objects.filter(pk=self.task.pk).update(due_date=due)
            with self.subTest(due=due), self.at(NOW):
                self.assertEqual(self.state(FRI), [False])
                self.toggle(self.task)
                self.assertEqual(self.state(FRI), [True])
                self.assertEqual(list(stored.all()), [*old, FRI])
                self.toggle(self.task, done=False)
                self.assertEqual(self.state(FRI), [False])
                self.assertEqual(list(stored.all()), old)

    def test_other_tasks_keep_one_tick_per_day(self):
        with self.at(NOW):
            for day in (THU, FRI):
                self.toggle(self.daily, tag=day.isoformat())
            self.toggle(self.daily, done=False, tag=FRI.isoformat())
        self.assertEqual(StationTaskCompletion.objects.get().work_date, THU)


class WeekPlanTests(TaskDayTestCase):
    def page(self, moment=NOW, **params):
        with self.at(moment):
            return self.client.get(reverse("tasks_week"), params)

    def table(self, page):
        return page.content.decode().split("<table")[1].split("</table>")[0]

    def test_rows_hold_every_daily_task_of_any_day(self):
        self.make("Ab Donnerstag", start_date=THU)
        self.make("Bis Dienstag", end_date=MON + timedelta(days=1))
        self.make("Alle drei Tage", repeat_interval=3, start_date=MON + timedelta(days=1))
        self.make("Nächste Woche", start_date=SUN + timedelta(days=1))
        page = self.page()
        rows = {row["task"].title: [bool(c["item"]) for c in row["cells"]] for row in page.context["board"]["rows"]}
        self.assertEqual(
            rows,
            {
                "Fahrzeugcheck": [True] * 7,
                "Ab Donnerstag": [False] * 3 + [True] * 4,
                "Bis Dienstag": [True] * 2 + [False] * 5,
                "Alle drei Tage": [False, True, False, False, True, False, False],
            },
        )
        self.assertIn("Ab Donnerstag", self.table(page))

    def test_other_tasks_stand_below_their_day(self):
        self.make("Freitags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="4")
        self.make("Am 24.", month_day=24, **MONTHLY)
        self.make("Einmal", start_date=MON, **ONCE)
        board = self.page().context["board"]
        self.assertEqual(
            [[item["task"].title for item in column["others"]] for column in board["columns"]],
            [["Einmal"], [], [], ["Am 24."], ["Freitags"], [], []],
        )

    def test_table_has_head_cells_and_names_every_button(self):
        self.make("Freitags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="4")
        table = self.table(self.page())
        self.assertIn("<caption", table)
        self.assertEqual(len(re.findall(r'<th scope="col"', table)), 8)
        self.assertEqual(table.count('aria-current="date"'), 1)
        self.assertRegex(table, r'<th scope="row"[^>]*>\s*Fahrzeugcheck')
        self.assertRegex(table, r'<th scope="row"[^>]*>\s*An diesem Tag')
        buttons = re.findall(r"<button.*?</button>", table, re.S)
        self.assertEqual(len(buttons), 8)
        spoken = [" ".join(re.sub(r"<[^>]+>", " ", button).split()) for button in buttons]
        self.assertEqual(spoken[3], "Fahrzeugcheck, Donnerstag, 24.12.: nicht erledigt. Nachtragen")
        self.assertEqual(spoken[4], "Fahrzeugcheck, Freitag, 25.12.: offen. Abhaken")
        self.assertEqual(spoken[7], "Freitags, Freitag, 25.12.: offen. Abhaken")

    def test_missed_and_late_are_written_out(self):
        with self.at(NOW):
            self.toggle(self.daily, tag=THU.isoformat())
            self.toggle(self.daily)
        table = self.table(self.page())
        self.assertEqual(table.count('<span class="week-note">nicht erledigt</span>'), 3)
        self.assertEqual(table.count('<span class="week-note">nachgetragen</span>'), 1)
        self.assertIn(
            "Fahrzeugcheck, Donnerstag, 24.12.: erledigt, nachgetragen. Wieder öffnen", " ".join(table.split())
        )

    def test_names_stay_out_of_the_week(self):
        with self.at(NOW):
            self.toggle(self.daily)
        self.assertNotIn("Mira", self.table(self.page()))

    def test_week_navigation(self):
        page = self.page(woche="2026-12-16")
        self.assertEqual(page.context["board"]["monday"], date(2026, 12, 14))
        for text in ("?woche=2026-12-07", "?woche=2026-12-21", "Diese Woche"):
            self.assertContains(page, text)
        self.assertNotContains(page, 'aria-current="date"')

    def test_ticking_leads_back_to_the_same_cell(self):
        table = self.table(self.page())
        self.assertIn(f'value="/aufgaben/woche/#w-{self.daily.pk}-2026-12-25"', table)
        self.assertIn(f'id="w-{self.daily.pk}-2026-12-25"', table)


class MonthPlanTests(TaskDayTestCase):
    def setUp(self):
        super().setUp()
        self.make("Freitags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="4")
        self.monthly = self.make("Letzter Montag", month_week=5, weekday=0, **MONTHLY)
        self.make("Am 10.", month_day=10, **MONTHLY)
        self.once = self.make("Mit Frist", start_date=date(2026, 11, 20), due_date=FRI, **ONCE)
        self.make("Einmal", start_date=THU, **ONCE)
        self.make("Nächster Monat", start_date=THU, due_date=date(2027, 1, 4), **ONCE)

    def test_monthly_and_dated_tasks_by_date(self):
        with self.at(NOW):
            page = self.client.get(reverse("tasks_month"))
        found = [(day["date"].day, [i["task"].title for i in day["items"]]) for day in page.context["board"]["days"]]
        self.assertEqual(found, [(10, ["Am 10."]), (24, ["Einmal"]), (25, ["Mit Frist"]), (28, ["Letzter Montag"])])
        self.assertContains(page, "Dezember 2026")
        self.assertContains(page, "Jeden letzten Montag im Monat")
        self.assertContains(page, "?monat=2026-11-01")
        self.assertContains(page, "?monat=2027-01-01")
        self.assertContains(page, "Dieser Monat")

    def test_last_possible_day_before_the_deadline(self):
        StationTask.objects.filter(pk=self.once.pk).update(end_date=THU)
        with at(NOW):
            entries = {item["task"].title: item["date"] for item in month_tasks(self.station, FRI)}
        self.assertEqual(entries["Mit Frist"], THU)

    def test_urgency_counts_from_today_not_from_the_deadline(self):
        for due, label in (
            (date(2027, 1, 10), "Noch 16 Tage"),
            (date(2026, 12, 11), "Seit 14 Tagen überfällig!"),
            (FRI + timedelta(days=1), "Morgen fällig!"),
            (FRI, "Heute fällig!"),
        ):
            StationTask.objects.filter(pk=self.once.pk).update(due_date=due)
            with self.subTest(label=label), self.at(NOW):
                page = self.client.get(reverse("tasks_month"), {"monat": due.isoformat()})
                self.assertContains(page, label)
                self.assertContains(page, "Heute fällig!", count=int(due == FRI))

    def test_tick_and_reopen_from_the_month(self):
        url = reverse("tasks_month")
        with self.at(NOW):
            for done in (True, False):
                response = self.toggle(self.monthly, done=done, tag="2026-12-28", next=url)
                self.assertRedirects(response, url)
                self.assertEqual(StationTaskCompletion.objects.exists(), done)

    def test_start_of_the_task_day_decides_the_month(self):
        with self.at(local(date(2027, 1, 1), 7, 59)):
            self.assertEqual(self.client.get(reverse("tasks_month")).context["board"]["first"], date(2026, 12, 1))

    def test_empty_month(self):
        StationTask.objects.exclude(pk=self.daily.pk).delete()
        with self.at(NOW):
            self.assertContains(self.client.get(reverse("tasks_month")), "Keine Aufgaben in diesem Monat.")

    def test_all_three_views_share_the_switch(self):
        self.user = self.lead.user
        for name, params in (("tasks_today", {}), ("tasks_week", {}), ("tasks_month", {})):
            with self.at(NOW):
                page = self.client.get(reverse(name), params)
            nav = page.content.decode().split('class="filter-nav"')[1].split("</nav>")[0]
            self.assertEqual(re.findall(r">([^<>]+)</a>", nav), ["Heute", "Woche", "Monat"])
            self.assertRegex(nav, rf'href="{reverse(name)}[^"]*" aria-current="page"')
            self.assertEqual(nav.count("aria-current"), 1)

    def test_auditor_and_disabled_module(self):
        self.user = self.person("Anton", Membership.Role.AUDITOR).user
        with self.at(NOW):
            self.assertEqual(self.client.get(reverse("tasks_month")).status_code, 403)
        self.user = self.member.user
        Station.objects.update(tasks_enabled=False)
        with self.at(NOW):
            self.assertEqual(self.client.get(reverse("tasks_month")).status_code, 404)

    def test_far_away_dates_open_the_current_period(self):
        for name, key in (("tasks_today", "tag"), ("tasks_week", "woche"), ("tasks_month", "monat")):
            for value in ("0001-01-01", "9999-12-31", "2026-W52-5", "20261224", "gestern"):
                with self.subTest(name=name, value=value), self.at(NOW):
                    page = self.client.get(reverse(name), {key: value})
                    board = page.context["board"]
                    current = board.get("work_date") or board.get("monday") or board["first"]
                    self.assertIn(current, (FRI, MON, date(2026, 12, 1)))


class QueryCountTests(TaskDayTestCase):
    def fill(self, number):
        for index in range(number):
            self.make(f"Täglich {number} {index}")
            self.make(f"Monatlich {number} {index}", month_day=index % 28 + 1, **MONTHLY)
            task = self.make(f"Frist {number} {index}", start_date=MON, due_date=THU, **ONCE)
            StationTaskCompletion.objects.create(
                task=task, station=self.station, work_date=THU, completed_by=self.member.user
            )

    def test_boards_need_three_queries_for_any_number_of_tasks(self):
        for number in (1, 12):
            self.fill(number)
            with at(NOW):
                for board in (day_board, week_board, month_tasks):
                    # Aufgaben, Häkchen der Tage, gemeinsame Häkchen.
                    with self.subTest(board=board.__name__, number=number), self.assertNumQueries(3):
                        board(self.station, FRI)

    def test_pages_do_not_grow(self):
        counts = []
        for number in (1, 12):
            self.fill(number)
            with self.at(NOW):
                for name in ("tasks_today", "tasks_week", "tasks_month"):
                    with CaptureQueriesContext(connection) as queries:
                        self.client.get(reverse(name))
                    counts.append(len(queries))
        self.assertEqual(counts[:3], counts[3:])
        self.assertLessEqual(max(counts), 12)


class NextDayStartTests(SimpleTestCase):
    def test_start_in_the_zone_of_the_station(self):
        station = Station(name="W", timezone_name="Europe/Berlin", task_day_start=time(8))
        with at(local(FRI, 7, 59)):
            self.assertEqual(next_task_day_start(station).isoformat(), "2026-12-25T08:00:00+01:00")
        with at(local(FRI, 8)):
            self.assertEqual(next_task_day_start(station).isoformat(), "2026-12-26T08:00:00+01:00")

    def test_clock_changes(self):
        station = Station(name="W", timezone_name="Europe/Berlin", task_day_start=time(2, 30))
        # Im März fehlt 02:30 Uhr: Der Tag wechselt mit dem Sprung auf 03:00 Uhr.
        with at(local(date(2026, 3, 28), 12)):
            self.assertEqual(next_task_day_start(station).isoformat(), "2026-03-29T03:00:00+02:00")
        # Im Oktober gibt es 02:30 Uhr zweimal, das erste Mal zählt.
        with at(local(date(2026, 10, 24), 12)):
            self.assertEqual(next_task_day_start(station).isoformat(), "2026-10-25T02:30:00+02:00")


class TaskApiTests(TaskDayTestCase):
    url = "/api/v1/aufgaben/"

    def token(self, membership=None, scopes=None):
        raw, digest, prefix = generate_api_token()
        ApiToken.objects.create(
            user=(membership or self.member).user,
            label="App",
            token_prefix=prefix,
            token_hash=digest,
            scopes=list(DEFAULT_MOBILE_SCOPES if scopes is None else scopes),
        )
        return {"HTTP_AUTHORIZATION": f"Token {raw}"}

    def setUp(self):
        super().setUp()
        self.auth = self.token()

    def read(self, moment=NOW, status=200, auth=None, language="de", **params):
        with at(moment):
            response = self.client.get(
                self.url, params, headers={"accept-language": language}, **(self.auth if auth is None else auth)
            )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def write(self, task, body, moment=NOW, status=200, auth=None):
        pk = getattr(task, "pk", task)
        with at(moment):
            response = self.client.post(
                f"{self.url}{pk}/status/",
                body,
                content_type="application/json",
                **(self.auth if auth is None else auth),
            )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_day_with_previous_open(self):
        self.make("Prüfen", notes="Mit Liste", color="#ff8800", month_day=25, **MONTHLY)
        data = self.read()
        self.assertEqual(
            {key: data[key] for key in ("view", "task_day", "day_start", "next_day_start", "from", "to")},
            {
                "view": "day",
                "task_day": "2026-12-25",
                "day_start": "08:00",
                "next_day_start": "2026-12-26T08:00:00+01:00",
                "from": "2026-12-25",
                "to": "2026-12-25",
            },
        )
        (day,) = data["days"]
        self.assertEqual((day["date"], day["total"], day["done"]), ("2026-12-25", 2, 0))
        self.assertEqual(
            day["items"][1],
            {
                "task_id": StationTask.objects.get(title="Prüfen").pk,
                "date": "2026-12-25",
                "title": "Prüfen",
                "notes": "Mit Liste",
                "area": "extra",
                "color": "#ff8800",
                "repeat": "monthly",
                "repeat_label": "Jeden Monat am 25.",
                "due_date": None,
                "status": "open",
                "is_late_entry": False,
                "completed_at": None,
                "completed_by": "",
                "can_toggle": True,
            },
        )
        (missed,) = data["previous_open"]
        self.assertEqual((missed["date"], missed["status"]), ("2026-12-24", "missed"))
        # Andere Tage nennen nichts vom Vortag, und vor acht läuft noch der alte Tag.
        self.assertEqual(self.read(date="2026-12-24")["previous_open"], [])
        self.assertEqual(self.read(moment=local(FRI, 7, 59))["task_day"], "2026-12-24")

    def test_week_has_seven_days_even_without_tasks(self):
        StationTask.objects.filter(pk=self.daily.pk).update(start_date=THU)
        data = self.read(view="week", date="2026-12-23")
        self.assertEqual((data["from"], data["to"]), ("2026-12-21", "2026-12-27"))
        self.assertEqual([day["date"] for day in data["days"]], [day.isoformat() for day in days(MON, 7)])
        self.assertEqual([day["total"] for day in data["days"]], [0, 0, 0, 1, 1, 1, 1])
        self.assertEqual([day["items"][0]["status"] for day in data["days"][3:]], ["missed", "open", "open", "open"])
        self.assertTrue(data["days"][6]["items"][0]["can_toggle"])
        self.assertEqual(data["previous_open"], [])

    def test_month_lists_only_monthly_and_dated_tasks(self):
        self.make("Freitags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="4")
        self.make("Letzter Montag", month_week=5, weekday=0, **MONTHLY)
        self.make("Mit Frist", start_date=MON, due_date=FRI, **ONCE)
        data = self.read(view="month", date="2026-12-03")
        self.assertEqual((data["from"], data["to"]), ("2026-12-01", "2026-12-31"))
        self.assertEqual(
            [(day["date"], [item["title"] for item in day["items"]]) for day in data["days"]],
            [("2026-12-25", ["Mit Frist"]), ("2026-12-28", ["Letzter Montag"])],
        )
        self.assertEqual(self.read(view="month", date="2026-11-30")["to"], "2026-11-30")

    def test_label_follows_the_language_of_the_request(self):
        label = self.read(language="en")["days"][0]["items"][0]["repeat_label"]
        self.assertEqual(label, "Every day")

    def test_invalid_query(self):
        for params in (
            {"view": "year"},
            {"view": ""},
            {"date": ""},
            {"date": "2026-13-01"},
            {"date": "20261225"},
            {"date": "2026-W52-5"},
            {"date": "9999-12-31", "view": "week"},
            {"date": "0001-01-01"},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.read(status=400, **params)["error"]["code"], "validation_error")

    def test_tick_late_and_reopen(self):
        for _attempt in range(2):
            item = self.write(self.daily, {"date": "2026-12-24", "done": True})["item"]
        self.assertEqual(
            {key: item[key] for key in ("date", "status", "is_late_entry", "completed_at", "completed_by")},
            {
                "date": "2026-12-24",
                "status": "done",
                "is_late_entry": True,
                "completed_at": item["completed_at"],
                "completed_by": "Mira",
            },
        )
        self.assertRegex(item["completed_at"], r"^2026-12-25T09:00:00(\.\d+)?\+01:00$")
        self.assertEqual(AuditEvent.objects.filter(action="station_task.completed").count(), 1)
        for _attempt in range(2):
            item = self.write(self.daily, {"date": "2026-12-24", "done": False})["item"]
        self.assertEqual((item["status"], item["completed_at"], item["completed_by"]), ("missed", None, ""))
        self.assertEqual(AuditEvent.objects.filter(action="station_task.reopened").count(), 1)

    def test_shared_tick_names_the_requested_day(self):
        task = self.make("Mit Frist", start_date=MON, due_date=SUN, **ONCE)
        self.write(task, {"date": "2026-12-24", "done": True})
        item = self.write(task, {"date": "2026-12-27", "done": True})["item"]
        self.assertEqual((item["date"], item["status"], item["due_date"]), ("2026-12-27", "done", "2026-12-27"))
        item = self.write(task, {"date": "2026-12-26", "done": False})["item"]
        self.assertEqual((item["date"], item["status"]), ("2026-12-26", "open"))
        week = self.read(view="week")
        states = {i["status"] for day in week["days"] for i in day["items"] if i["task_id"] == task.pk}
        # Die Frist läuft noch, versäumt ist also nichts.
        self.assertEqual(states, {"open"})

    def test_missed_needs_a_task_that_existed_and_was_due(self):
        late = self.make("Frist vorbei", start_date=MON, due_date=THU, **ONCE)
        new = self.make("Neu", created=local(FRI, 8, 30))
        found = {}
        for day in self.read(view="week")["days"]:
            for item in day["items"]:
                found.setdefault(item["task_id"], []).append(item["status"])
        self.assertEqual(found[late.pk], ["missed"] * 4 + ["open"] * 3)
        self.assertEqual(found[new.pk], ["open"] * 7)

    def test_overdue_task_can_be_sent_twice_and_reopened(self):
        task = self.make("Überfällig", start_date=MON, due_date=THU, **ONCE)
        for done in (True, True, False, False):
            item = self.write(task, {"date": "2026-12-25", "done": done})["item"]
            self.assertEqual(item["status"], "done" if done else "open")

    def test_shared_tick_opens_on_days_after_it(self):
        task = self.make("Überfällig", start_date=MON, due_date=THU, **ONCE)
        for day, done in (("24", True), ("25", True), ("25", False), ("26", True), ("27", False)):
            item = self.write(task, {"date": f"2026-12-{day}", "done": done})["item"]
            self.assertEqual((item["date"], item["status"]), (f"2026-12-{day}", "done" if done else "open"))
            self.assertEqual(StationTaskCompletion.objects.count(), int(done))
        self.write(task, {"date": "2026-12-20", "done": True}, status=409)

    def test_refusals(self):
        other = Station.objects.create(name="Andere Wache", slug="andere-wache")
        good = {"date": "2026-12-25", "done": True}
        self.write(self.make("Fremd", station=other), good, status=404)
        self.write(self.make("Abgeschaltet", is_active=False), good, status=404)
        self.write(999999, good, status=404)
        self.write(self.make("Montags", repeat=Repeat.WEEKLY, weekdays="0"), good, status=409)
        for body in (
            {},
            [],
            {"date": "2026-12-25"},
            {"done": True},
            {"date": "2026-12-25", "done": "false"},
            {"date": "2026-12-25", "done": 1},
            {"date": 20261225, "done": True},
            {"date": "25.12.2026", "done": True},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.write(self.daily, body, status=400)["error"]["code"], "validation_error")
        self.assertFalse(StationTaskCompletion.objects.exists())

    def test_scopes_role_and_module(self):
        good = {"date": "2026-12-25", "done": True}
        old = self.token(scopes=["read:me", "read:checklists", "write:checklists"])
        self.assertEqual(self.read(status=403, auth=old)["error"]["message"], "Scope read:tasks fehlt.")
        self.assertEqual(
            self.write(self.daily, good, status=403, auth=old)["error"]["message"], "Scope write:tasks fehlt."
        )
        self.write(self.daily, good, status=403, auth=self.token(scopes=["read:tasks"]))
        auditor = self.token(self.person("Anton", Membership.Role.AUDITOR))
        self.read(status=403, auth=auditor)
        self.write(self.daily, good, status=403, auth=auditor)
        self.read(status=401, auth={})
        Station.objects.update(tasks_enabled=False)
        self.read(status=404)
        self.write(self.daily, good, status=404)
        self.assertFalse(StationTaskCompletion.objects.exists())

    def test_new_apps_get_the_scopes_and_old_ones_stay(self):
        old = self.token(scopes=["read:me"])
        response = self.client.post(
            "/api/v1/token/", {"username": "mira", "password": "pw-123456789"}, content_type="application/json"
        )
        auth = {"HTTP_AUTHORIZATION": f"Token {response.json()['token']}"}
        scopes = self.client.get("/api/v1/me/", **auth).json()["token"]["scopes"]
        self.assertLessEqual({"read:tasks", "write:tasks"}, set(scopes))
        self.assertEqual(self.client.get("/api/v1/me/", **old).json()["token"]["scopes"], ["read:me"])

    def test_module_switch_next_to_chat_plus(self):
        for enabled in (True, False):
            Station.objects.update(tasks_enabled=enabled)
            me = self.client.get("/api/v1/me/", **self.auth).json()
            overview = self.client.get("/api/v1/uebersicht/", **self.auth).json()
            for modules in (me["membership"]["station"]["modules"], overview["modules"]):
                self.assertEqual((modules["tasks"], modules["task_board"]), (enabled, enabled))
        self.assertEqual(self.client.get("/api/v1/").json()["endpoints"]["aufgaben"], self.url)

    def test_fixed_number_of_queries(self):
        for number in (1, 20):
            for index in range(number):
                self.make(f"Täglich {number} {index}")
                self.make(f"Monatlich {number} {index}", month_day=index + 1, **MONTHLY)
                task = self.make(f"Frist {number} {index}", start_date=MON, due_date=THU, **ONCE)
                self.write(task, {"date": "2026-12-24", "done": True})
            for view in ("day", "week", "month"):
                with at(NOW), CaptureQueriesContext(connection) as queries:
                    self.client.get(self.url, {"view": view}, **self.auth)
                tables = [q["sql"] for q in queries if "core_stationtask" in q["sql"]]
                # Vorlage vorhanden?, Aufgaben, Häkchen der Tage, gemeinsame Häkchen.
                self.assertEqual(len(tables), 4, view)
                self.assertLessEqual(len(queries), 14, view)

    def test_terminal_account_has_a_plain_name(self):
        account = set_station_code(self.station, "4827", set_by=self.lead.user).service_user
        StationTaskCompletion.objects.create(task=self.daily, station=self.station, work_date=FRI, completed_by=account)
        self.assertEqual(self.read()["days"][0]["items"][0]["completed_by"], "Wachenterminal")


class ScriptTests(SimpleTestCase):
    def test_script_starts_in_browsers_without_has(self):
        # Ein unbekannter Selektor bricht den Start aller Bausteine auf jeder Seite ab.
        script = (settings.BASE_DIR / "core" / "static" / "core" / "ui.js").read_text(encoding="utf-8")
        self.assertNotIn(":has(", script)
