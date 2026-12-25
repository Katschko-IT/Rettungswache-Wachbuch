"""Aufgabentag der Tagesaufgaben: Startzeit je Wache, Vortag, Nachträge.

Jeder Test hält die Uhr an (``at``); keiner hängt an der echten Tageszeit.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from core.audit_labels import annotate
from core.display import display_payload
from core.models import AuditEvent, Membership, Station, StationTask, StationTaskCompletion
from core.task_board import day_board, month_tasks, task_day, week_board

BERLIN = ZoneInfo("Europe/Berlin")
# Donnerstag, 24.12.2026; Freitag ist der Kalendertag danach.
THU, FRI = date(2026, 12, 24), date(2026, 12, 25)
Repeat, Band = StationTask.Repeat, StationTask.Band


def local(day, hour, minute=0, zone=BERLIN, fold=0):
    return datetime.combine(day, time(hour, minute), tzinfo=zone).replace(fold=fold).astimezone(UTC)


@contextmanager
def at(moment):
    with mock.patch("django.utils.timezone.now", return_value=moment):
        yield


class TaskDayTests(SimpleTestCase):
    """Die eine Funktion, die den laufenden Aufgabentag bestimmt."""

    def day(self, moment, start=time(8), zone="Europe/Berlin"):
        return task_day(Station(name="W", timezone_name=zone, task_day_start=start), moment)

    def test_new_station_starts_at_eight(self):
        self.assertEqual(Station().task_day_start, time(8, 0))

    def test_change_happens_exactly_at_the_start_time(self):
        self.assertEqual(self.day(local(FRI, 0, 30)), THU)
        self.assertEqual(self.day(local(FRI, 7, 59)), THU)
        self.assertEqual(self.day(local(FRI, 8, 0)), FRI)
        self.assertEqual(self.day(local(FRI, 23, 59)), FRI)

    def test_midnight_keeps_the_calendar_day(self):
        self.assertEqual(self.day(local(THU, 23, 59), start=time(0)), THU)
        self.assertEqual(self.day(local(FRI, 0, 0), start=time(0)), FRI)

    def test_month_and_year_change(self):
        self.assertEqual(self.day(local(date(2027, 1, 1), 7, 59)), date(2026, 12, 31))
        self.assertEqual(self.day(local(date(2027, 1, 1), 8, 0)), date(2027, 1, 1))
        self.assertEqual(self.day(local(date(2028, 3, 1), 3, 0)), date(2028, 2, 29))

    def test_both_clock_changes_use_the_clock_on_the_wall(self):
        spring, autumn = date(2026, 3, 29), date(2026, 10, 25)
        for sunday, utc_hour in ((spring, 6), (autumn, 7)):
            with self.subTest(sunday=sunday):
                change = datetime.combine(sunday, time(utc_hour), tzinfo=UTC)
                self.assertEqual(self.day(change - timedelta(minutes=1)), sunday - timedelta(days=1))
                self.assertEqual(self.day(change), sunday)

    def test_start_inside_the_missing_and_the_repeated_hour(self):
        spring, autumn, start = date(2026, 3, 29), date(2026, 10, 25), time(2, 30)
        self.assertEqual(self.day(local(spring, 1, 59), start), spring - timedelta(days=1))
        self.assertEqual(self.day(local(spring, 3, 0), start), spring)
        self.assertEqual(self.day(local(autumn, 2, 29), start), autumn - timedelta(days=1))
        self.assertEqual(self.day(local(autumn, 2, 30), start), autumn)
        # Zweites Mal 02:10 Uhr: Der Tag springt nicht zurück.
        self.assertEqual(self.day(local(autumn, 2, 10, fold=1), start), autumn)

    def test_other_timezone_counts_at_the_station(self):
        tokyo = ZoneInfo("Asia/Tokyo")
        self.assertEqual(self.day(local(FRI, 7, 59, zone=tokyo), zone="Asia/Tokyo"), THU)
        self.assertEqual(self.day(local(FRI, 8, 0, zone=tokyo), zone="Asia/Tokyo"), FRI)
        self.assertEqual(self.day(local(FRI, 8, 0, zone=tokyo)), THU)

    def test_invalid_timezone_falls_back_like_the_display(self):
        for zone in ("Mond/Krater", "", "../etc"):
            with self.subTest(zone=zone):
                self.assertEqual(self.day(local(FRI, 7, 59), zone=zone), THU)
                self.assertEqual(self.day(local(FRI, 8, 0), zone=zone), FRI)


class TaskDayTestCase(TestCase):
    def setUp(self):
        self.station = Station.objects.create(name="Wache Probe", slug="wache-probe")
        self.member = self.person("Mira", Membership.Role.MEMBER)
        self.lead = self.person("Lars", Membership.Role.SHIFT_LEAD)
        # Nur die eigenen Aufgaben zählen, nicht die Standardvorlage.
        self.daily = self.make("Fahrzeugcheck")
        self.user = self.member.user

    @contextmanager
    def at(self, moment):
        """Uhr anhalten und neu anmelden: Zeitsprünge beenden sonst die Sitzung."""
        with at(moment):
            self.client.force_login(self.user)
            yield

    def person(self, name, role, station=None):
        user = User.objects.create_user(name.lower(), password="pw-123456789", first_name=name)
        return Membership.objects.create(user=user, station=station or self.station, role=role)

    def make(self, title, created=None, **kwargs):
        task = StationTask.objects.create(**{"station": self.station, "title": title, "band": Band.DAILY, **kwargs})
        StationTask.objects.filter(pk=task.pk).update(created_at=created or local(date(2026, 1, 1), 12))
        return task

    def toggle(self, task, done=True, **data):
        return self.client.post(
            reverse("task_toggle", args=[task.pk]), {"erledigt": "1" if done else "0", **data}, follow=True
        )

    def previous_titles(self, moment):
        with self.at(moment):
            return [item["task"].title for item in day_board(self.station)["previous_open"]]


class CurrentDayViewTests(TaskDayTestCase):
    def test_day_view_changes_at_eight_and_names_the_end(self):
        for moment, shown, until in (
            (local(FRI, 0, 30), "Donnerstag, 24.12.2026", "läuft bis Fr., 08:00 Uhr"),
            (local(FRI, 7, 59), "Donnerstag, 24.12.2026", "läuft bis Fr., 08:00 Uhr"),
            (local(FRI, 8, 0), "Freitag, 25.12.2026", "läuft bis Sa., 08:00 Uhr"),
        ):
            with self.subTest(moment=moment), self.at(moment):
                page = self.client.get(reverse("tasks_today"))
                self.assertContains(page, f"Heute · {shown}")
                self.assertContains(page, until)

    def test_midnight_start_shows_no_end(self):
        Station.objects.update(task_day_start=time(0))
        with self.at(local(FRI, 0, 30)):
            page = self.client.get(reverse("tasks_today"))
        self.assertContains(page, "Heute · Freitag, 25.12.2026")
        self.assertNotContains(page, "läuft bis")

    def test_other_days_are_not_today_and_have_no_previous_block(self):
        with self.at(local(FRI, 9)):
            for day in (THU, FRI + timedelta(days=1)):
                page = self.client.get(reverse("tasks_today"), {"tag": day.isoformat()})
                self.assertNotContains(page, "Heute ·")
                self.assertNotContains(page, "läuft bis")
                self.assertNotContains(page, "Vom Vortag nicht erledigt")

    def test_week_marks_the_task_day_and_names_missed_tasks(self):
        with self.at(local(FRI, 3)):
            columns = week_board(self.station, THU)["columns"]
            self.assertEqual([column["date"] for column in columns if column["is_today"]], [THU])
            page = self.client.get(reverse("tasks_week"))
        # Mo bis Mi vorbei, Do läuft noch, Fr bis So kommen.
        self.assertContains(page, '<span class="status-label warning">Nicht erledigt</span>', count=3)
        self.assertContains(page, '<span class="status-label neutral">Offen</span>', count=4)

    def test_week_opens_the_week_of_the_task_day(self):
        monday = date(2026, 12, 28)
        with self.at(local(monday, 7, 59)):
            self.assertEqual(
                self.client.get(reverse("tasks_week")).context["board"]["monday"], monday - timedelta(days=7)
            )
        with self.at(local(monday, 8)):
            self.assertEqual(self.client.get(reverse("tasks_week")).context["board"]["monday"], monday)

    def test_old_day_says_not_done_instead_of_open(self):
        with self.at(local(FRI, 9)):
            page = self.client.get(reverse("tasks_today"), {"tag": THU.isoformat()})
        self.assertContains(page, "<strong>1</strong> nicht erledigt")
        self.assertNotContains(page, "<strong>1</strong> offen")
        self.assertContains(page, '<span class="status-label warning">Nicht erledigt</span>', count=1)
        self.assertContains(page, "Nachtragen")

    def test_urgency_counts_from_the_task_day(self):
        self.make("Frist am Freitag", band=Band.EXTRA, repeat=Repeat.ONCE, start_date=THU, due_date=FRI)
        self.user = self.lead.user
        for moment, label in ((local(FRI, 7, 59), "Morgen fällig!"), (local(FRI, 8), "Heute fällig!")):
            with self.subTest(label=label), self.at(moment):
                self.assertContains(self.client.get(reverse("tasks_today")), label)
                self.assertContains(self.client.get(reverse("tasks_manage")), label)
                self.assertEqual(display_payload(self.station)["tasks"]["urgent_items"][0]["label"], label)

    def test_completion_without_or_with_invalid_day_counts_for_the_task_day(self):
        for moment, expected in ((local(FRI, 7, 59), THU), (local(FRI, 8), FRI)):
            for data in ({}, {"tag": ""}, {"tag": "gestern"}, {"tag": "2026-13-40"}):
                with self.subTest(expected=expected, data=data), self.at(moment):
                    self.toggle(self.daily, **data)
                    entry = StationTaskCompletion.objects.get()
                    self.assertEqual((entry.work_date, entry.is_late_entry), (expected, False))
                    entry.delete()

    def test_station_in_another_timezone(self):
        Station.objects.update(timezone_name="Asia/Tokyo")
        # 01:00 Uhr in Berlin ist 09:00 Uhr in Tokio.
        with self.at(local(FRI, 1)):
            page = self.client.get(reverse("tasks_today"))
            self.toggle(self.daily, tag=THU.isoformat())
            old = self.client.get(reverse("tasks_today"), {"tag": THU.isoformat()})
        self.assertContains(page, "Heute · Freitag, 25.12.2026")
        self.assertContains(old, "nachgetragen am 25.12.2026, 09:00")

    def test_invalid_timezone_does_not_break_the_pages(self):
        Station.objects.update(timezone_name="Mond/Krater")
        with self.at(local(FRI, 7)):
            for name in ("tasks_today", "tasks_week", "dashboard"):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)


class PreviousDayTests(TaskDayTestCase):
    def test_block_names_state_day_and_catch_up_button(self):
        with self.at(local(FRI, 8)):
            page = self.client.get(reverse("tasks_today"))
        block = page.content.decode().split('id="vortag"')[1].split("</section>")[0]
        for text in ("Vom Vortag nicht erledigt", "Nicht erledigt</span>", "Fahrzeugcheck", "Donnerstag, 24.12.2026"):
            self.assertIn(text, block)
        self.assertIn('name="tag" value="2026-12-24"', block)
        self.assertIn("Nachtragen</button>", block)

    def test_only_the_directly_previous_day(self):
        with self.at(local(THU, 9)):
            self.toggle(self.daily)
        # Der Mittwoch blieb offen, zählt am Freitag aber nicht mehr.
        self.assertEqual(self.previous_titles(local(FRI, 9)), [])

    def test_before_the_start_time_the_previous_day_is_one_earlier(self):
        with self.at(local(FRI, 7, 59)):
            items = day_board(self.station)["previous_open"]
        self.assertEqual([item["date"] for item in items], [THU - timedelta(days=1)])

    def test_repeating_tasks(self):
        self.daily.delete()
        self.make("Donnerstags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="3")
        self.make("Freitags", band=Band.WEEKDAY, repeat=Repeat.WEEKLY, weekdays="4")
        self.make("Alle zwei Tage ab Do", repeat_interval=2, start_date=THU)
        self.make("Alle zwei Tage ab Fr", repeat_interval=2, start_date=FRI)
        self.make("Monatlich am 24.", band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=24)
        self.make("Monatlich am 25.", band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=25)
        self.assertCountEqual(
            self.previous_titles(local(FRI, 8)), ["Donnerstags", "Alle zwei Tage ab Do", "Monatlich am 24."]
        )

    def test_month_and_year_change(self):
        self.daily.delete()
        self.make("Monatsende", band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=31)
        self.assertEqual(self.previous_titles(local(date(2027, 1, 1), 8)), ["Monatsende"])
        self.assertEqual(self.previous_titles(local(date(2027, 3, 1), 8)), ["Monatsende"])

    def test_one_time_tasks(self):
        self.daily.delete()
        once = {"band": Band.EXTRA, "repeat": Repeat.ONCE}
        self.make("Nur Donnerstag", start_date=THU, **once)
        # Mit Frist: steht heute ohnehin noch in der Liste, sonst doppelt.
        self.make("Überfällig", start_date=THU, due_date=THU, **once)
        self.make("Frist läuft noch", start_date=THU, due_date=FRI + timedelta(days=3), **once)
        self.make("Letzter Termin Donnerstag", start_date=THU, due_date=THU, end_date=THU, **once)
        with self.at(local(FRI, 8)):
            board = day_board(self.station)
        today = [item["task"].title for group in board["groups"].values() for item in group]
        previous = [item["task"].title for item in board["previous_open"]]
        self.assertCountEqual(today, ["Überfällig", "Frist läuft noch"])
        self.assertCountEqual(previous, ["Nur Donnerstag", "Letzter Termin Donnerstag"])

    def test_urgency_in_the_block_counts_from_today(self):
        self.daily.delete()
        once = {"band": Band.EXTRA, "repeat": Repeat.ONCE, "start_date": THU, "end_date": THU}
        self.make("Frist gestern", due_date=THU, **once)
        self.make("Frist morgen", due_date=FRI + timedelta(days=1), **once)
        with self.at(local(FRI, 9)):
            for data in ({}, {"tag": THU.isoformat()}):
                with self.subTest(data=data):
                    page = self.client.get(reverse("tasks_today"), data)
                    self.assertContains(page, "Seit 1 Tag überfällig!", count=1)
                    self.assertContains(page, "Morgen fällig!", count=1)
                    self.assertNotContains(page, "Heute fällig!")
                    self.assertContains(page, "Nicht erledigt</span>", count=2)

    def test_days_before_a_task_existed_are_not_missed(self):
        self.daily.delete()
        # Angelegt am Mittwoch: Mo und Di gab es die Aufgabe noch nicht.
        wed = THU - timedelta(days=1)
        self.make("Neu", created=local(wed, 9))
        self.make("Neu im Monat", created=local(wed, 9), band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=22)
        with self.at(local(FRI, 9)):
            columns = week_board(self.station, FRI)["columns"]
            missed = {(i["task"].title, i["date"]) for column in columns for i in column["tasks"] if i["missed"]}
            old = self.client.get(reverse("tasks_today"), {"tag": (wed - timedelta(days=1)).isoformat()})
            month = month_tasks(self.station, FRI)
        self.assertEqual(missed, {("Neu", wed), ("Neu", THU)})
        self.assertNotContains(old, "Nicht erledigt</span>")
        self.assertContains(old, "<strong>0</strong> nicht erledigt")
        self.assertContains(old, "<strong>2</strong> offen")
        self.assertEqual([item["missed"] for item in month], [False])

    def test_one_time_task_is_missed_only_after_the_deadline(self):
        self.daily.delete()
        monday, sunday = date(2026, 12, 21), date(2026, 12, 27)
        self.make("Frist Sonntag", band=Band.EXTRA, repeat=Repeat.ONCE, start_date=monday, due_date=sunday)
        with self.at(local(FRI, 9)):
            week = self.client.get(reverse("tasks_week"))
            old = self.client.get(reverse("tasks_today"), {"tag": THU.isoformat()})
        self.assertNotContains(week, "Nicht erledigt</span>")
        self.assertContains(week, "Offen</span>", count=7)
        self.assertNotContains(old, "Nicht erledigt</span>")
        self.assertContains(old, "<strong>1</strong> offen")
        self.assertContains(old, "In 2 Tagen fällig")
        # Montag darauf ist die Frist vorbei.
        with self.at(local(sunday + timedelta(days=1), 9)):
            week = self.client.get(reverse("tasks_week"), {"woche": monday.isoformat()})
        self.assertContains(week, "Nicht erledigt</span>", count=7)

    def test_tasks_created_after_the_day_are_left_out(self):
        self.make("Neu am Freitag um acht", created=local(FRI, 8))
        self.make("Noch am Aufgabentag angelegt", created=local(FRI, 7, 59))
        self.assertCountEqual(self.previous_titles(local(FRI, 9)), ["Fahrzeugcheck", "Noch am Aufgabentag angelegt"])

    def test_inactive_and_foreign_tasks_are_left_out(self):
        self.make("Abgeschaltet", is_active=False)
        other = Station.objects.create(name="Andere Wache", slug="andere-wache")
        self.make("Fremde Aufgabe", station=other)
        self.assertEqual(self.previous_titles(local(FRI, 9)), ["Fahrzeugcheck"])

    def test_overview_and_display_show_only_a_number(self):
        self.make("Halle fegen")
        with self.at(local(FRI, 9)):
            page = self.client.get(reverse("dashboard"))
            tasks = display_payload(self.station)["tasks"]
        self.assertContains(page, "2 vom Vortag nicht erledigt")
        self.assertNotContains(page, "Halle fegen")
        self.assertEqual((tasks["previous_open"], tasks["open"]), (2, 2))
        self.assertNotIn("Halle fegen", str(tasks))

    def test_no_extra_queries_for_the_previous_day(self):
        with self.at(local(FRI, 9)):
            with CaptureQueriesContext(connection) as other_day:
                day_board(self.station, THU)
            with CaptureQueriesContext(connection) as today:
                day_board(self.station)
            self.assertEqual(len(today), len(other_day))
            for number in range(10):
                self.make(f"Aufgabe {number}")
            with CaptureQueriesContext(connection) as many:
                day_board(self.station)
        self.assertEqual(len(many), len(today))


class LateEntryTests(TaskDayTestCase):
    def test_page_opened_before_and_sent_after_the_change(self):
        with self.at(local(FRI, 7, 59)):
            self.assertContains(self.client.get(reverse("tasks_today")), 'name="tag" value="2026-12-24"')
        with self.at(local(FRI, 8, 1)):
            response = self.toggle(self.daily, tag=THU.isoformat())
        entry = StationTaskCompletion.objects.get()
        self.assertEqual((entry.work_date, entry.is_late_entry), (THU, True))
        self.assertIn(
            "Aufgabe wurde für Do, 24.12.2026 nachgetragen.", [str(m) for m in get_messages(response.wsgi_request)]
        )

    def test_catching_up_clears_the_block_and_marks_the_entry_everywhere(self):
        with self.at(local(FRI, 9, 12)):
            self.toggle(self.daily, tag=THU.isoformat())
            today = self.client.get(reverse("tasks_today"))
            old = self.client.get(reverse("tasks_today"), {"tag": THU.isoformat()})
            week = self.client.get(reverse("tasks_week"))
        self.assertNotContains(today, "Vom Vortag nicht erledigt")
        self.assertContains(old, "nachgetragen am 25.12.2026, 09:12")
        self.assertContains(old, "von Mira")
        self.assertContains(week, "nachgetragen am 25.12.2026, 09:12", count=1)
        # Der laufende Tag bleibt offen.
        self.assertFalse(StationTaskCompletion.objects.filter(work_date=FRI).exists())

    def test_reopen_deletes_the_entry_and_the_task_is_back(self):
        with self.at(local(FRI, 9)):
            self.toggle(self.daily, tag=THU.isoformat())
            self.toggle(self.daily, done=False, tag=THU.isoformat())
        self.assertFalse(StationTaskCompletion.objects.exists())
        self.assertEqual(self.previous_titles(local(FRI, 9)), ["Fahrzeugcheck"])

    def test_reopen_finds_the_entry_of_a_deadline_task_on_another_day(self):
        once = {"band": Band.EXTRA, "repeat": Repeat.ONCE, "start_date": THU}
        running = self.make("Frist läuft", due_date=FRI + timedelta(days=2), **once)
        overdue = self.make("Überfällig", due_date=THU, **once)
        # Erledigt für ``done_on``, wieder geöffnet dort, wo ein anderer Tag angezeigt wird.
        for task, done_on, url, data in (
            (running, THU, "tasks_today", {}),
            (running, THU, "tasks_week", {}),
            (overdue, FRI, "tasks_today", {"tag": THU.isoformat()}),
            (overdue, FRI, "tasks_week", {}),
        ):
            with self.subTest(task=task.title, url=url), self.at(local(FRI, 9)):
                self.toggle(task, tag=done_on.isoformat())
                page = self.client.get(reverse(url), data).content.decode()
                forms = page.split(f'action="{reverse("task_toggle", args=[task.pk])}"')[1:]
                tags = {form.split('name="tag" value="')[1].split('"')[0] for form in forms if "Wieder öffnen" in form}
                self.assertTrue(tags)
                # Jeder angezeigte Knopf muss den gemeinsamen Eintrag treffen.
                for tag in sorted(tags):
                    self.toggle(task, tag=done_on.isoformat())
                    self.assertTrue(StationTaskCompletion.objects.exists())
                    response = self.toggle(task, done=False, tag=tag)
                    self.assertIn(
                        "Aufgabe wurde wieder geöffnet.", [str(m) for m in get_messages(response.wsgi_request)]
                    )
                    self.assertFalse(StationTaskCompletion.objects.exists())

    def test_reopen_without_entry_on_a_foreign_day_is_refused(self):
        task = self.make("Nur Donnerstag", band=Band.EXTRA, repeat=Repeat.ONCE, start_date=THU)
        with self.at(local(FRI, 9)):
            response = self.toggle(task, done=False, tag=FRI.isoformat())
        self.assertIn(
            "Diese Aufgabe gilt nicht für den gewählten Tag.",
            [str(m) for m in get_messages(response.wsgi_request)],
        )

    def test_audit_names_the_late_entry(self):
        with self.at(local(FRI, 9)):
            self.toggle(self.daily, tag=THU.isoformat())
            self.toggle(self.daily, done=False, tag=THU.isoformat())
            self.toggle(self.daily)
        events = AuditEvent.objects.filter(action__startswith="station_task.").order_by("pk")
        self.assertEqual(
            [event.metadata["fields"] for event in events],
            [["task", "work_date", "is_late_entry"], ["task", "work_date", "is_late_entry"], ["task", "work_date"]],
        )
        self.assertIn("Nachgetragen", annotate(events)[0].field_labels)

    def test_client_cannot_set_or_hide_the_mark(self):
        with self.at(local(FRI, 9)):
            self.toggle(self.daily, is_late_entry="1")
            self.toggle(self.daily, tag=THU.isoformat(), is_late_entry="0", completed_at="2026-12-24T09:00")
        marks = dict(StationTaskCompletion.objects.values_list("work_date", "is_late_entry"))
        self.assertEqual(marks, {FRI: False, THU: True})

    def test_overdue_one_time_task_done_today_is_not_late(self):
        task = self.make("Überfällig", band=Band.EXTRA, repeat=Repeat.ONCE, start_date=THU, due_date=THU)
        with self.at(local(FRI, 9)):
            self.toggle(task, tag=FRI.isoformat())
        self.assertFalse(StationTaskCompletion.objects.get().is_late_entry)

    def test_changing_the_start_time_keeps_old_entries(self):
        with self.at(local(FRI, 7)):
            self.toggle(self.daily, tag=THU.isoformat())
        with self.at(local(FRI, 9)):
            self.toggle(self.make("Halle fegen"), tag=THU.isoformat())
        Station.objects.update(task_day_start=time(0))
        marks = dict(StationTaskCompletion.objects.values_list("task__title", "is_late_entry"))
        self.assertEqual(marks, {"Fahrzeugcheck": False, "Halle fegen": True})
        # Ab jetzt gilt die neue Startzeit.
        with self.at(local(FRI + timedelta(days=1), 0, 1)):
            self.toggle(self.daily, tag=FRI.isoformat())
        self.assertTrue(StationTaskCompletion.objects.get(work_date=FRI).is_late_entry)

    def test_foreign_station_and_inactive_task_are_refused(self):
        other = Station.objects.create(name="Andere Wache", slug="andere-wache")
        foreign = self.make("Fremd", station=other)
        inactive = self.make("Abgeschaltet", is_active=False)
        with self.at(local(FRI, 9)):
            for task in (foreign, inactive):
                self.assertEqual(self.toggle(task, tag=THU.isoformat()).status_code, 404)
        self.assertFalse(StationTaskCompletion.objects.exists())


class StartTimeSettingTests(TaskDayTestCase):
    url = "tasks_manage"

    def save(self, value):
        self.client.force_login(self.user)
        return self.client.post(reverse(self.url), {"task_day_start": value}, follow=True)

    def test_only_lead_and_admin_may_change_it(self):
        cashier = self.person("Karla", Membership.Role.CASHIER)
        auditor = self.person("Anton", Membership.Role.AUDITOR)
        for membership in (self.member, cashier, auditor):
            self.user = membership.user
            self.assertEqual(self.save("06:30").status_code, 403)
        self.station.refresh_from_db()
        self.assertEqual(self.station.task_day_start, time(8))
        for membership, value in (
            (self.lead, time(6, 30)),
            (self.person("Ada", Membership.Role.ADMIN), time(7)),
        ):
            self.user = membership.user
            self.assertContains(self.save(f"{value:%H:%M}"), "Beginn des Aufgabentags wurde gespeichert.")
            self.station.refresh_from_db()
            self.assertEqual(self.station.task_day_start, value)

    def test_range_and_format(self):
        self.user = self.lead.user
        for value in ("12:01", "23:00", "", "acht"):
            with self.subTest(value=value):
                self.assertTrue(self.save(value).context["day_form"].errors)
                self.station.refresh_from_db()
                self.assertEqual(self.station.task_day_start, time(8))
        for value in (time(0), time(12)):
            self.save(f"{value:%H:%M}")
            self.station.refresh_from_db()
            self.assertEqual(self.station.task_day_start, value)

    def test_change_is_audited_and_leaves_other_stations_alone(self):
        other = Station.objects.create(name="Andere Wache", slug="andere-wache")
        self.user = self.lead.user
        self.save("08:00")
        self.assertFalse(AuditEvent.objects.filter(action="station.settings_updated").exists())
        self.save("07:00")
        event = AuditEvent.objects.get(action="station.settings_updated")
        self.assertEqual(event.metadata["changes"], {"task_day_start": {"from": "08:00", "to": "07:00"}})
        self.assertEqual(annotate([event])[0].change_rows[0]["field"], "Beginn des Aufgabentags")
        other.refresh_from_db()
        self.assertEqual(other.task_day_start, time(8))


@override_settings(TERMINAL_ENABLED=True)
class TerminalDayTests(TestCase):
    """Am Terminal laufen Kalendertag und Aufgabentag nebeneinander."""

    def test_calendar_day_and_task_day_stay_apart(self):
        from core.models import CalendarEvent
        from core.terminal import COOKIE_NAME, create_terminal_device, set_station_code

        station = Station.objects.create(name="Wache Nacht", slug="wache-nacht")
        admin = User.objects.create_user("nacht-admin", password="pw-123456789")
        Membership.objects.create(user=admin, station=station, role=Membership.Role.ADMIN)
        with at(local(THU, 10)):
            StationTask.objects.create(station=station, title="Fahrzeugcheck", band=Band.DAILY)
            StationTask.objects.create(
                station=station, title="Monatsliste", band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=31
            )
            CalendarEvent.objects.create(
                station=station,
                title="Frühstück",
                starts_at=local(date(2027, 1, 1), 9),
                ends_at=local(date(2027, 1, 1), 10),
                created_by=admin,
            )
        with at(local(date(2027, 1, 1), 3)):
            _terminal, raw = create_terminal_device(station, label="Flur", created_by=admin)
            set_station_code(station, "4826", set_by=admin)
            self.client.cookies[COOKIE_NAME] = raw
            self.client.post(reverse("terminal_home"), {"code": "4826"})
            page = self.client.get(reverse("terminal_menu"))
            self.assertEqual(page.status_code, 200)
            payload = display_payload(station)
        self.assertContains(page, "Freitag, 01. Januar 2027")
        self.assertContains(page, "Frühstück")
        self.assertContains(page, "Donnerstag, 31.12.2026")
        self.assertContains(page, "läuft bis Fr., 08:00 Uhr")
        self.assertContains(page, "Vom Vortag nicht erledigt")
        self.assertContains(page, "Mittwoch, 30.12.2026")
        # Monatsaufgaben gehören zum Monat des Aufgabentags.
        self.assertContains(page, "<small>Dezember</small>")
        self.assertEqual([item["date"] for item in page.context["month_items"]], [date(2026, 12, 31)])
        self.assertEqual(payload["date"], "2027-01-01")
        self.assertEqual([event["title"] for event in payload["events"]], ["Frühstück"])
        self.assertEqual((payload["tasks"]["total"], payload["tasks"]["previous_open"]), (2, 1))

    def test_missed_monthly_tasks_are_marked(self):
        station = Station.objects.create(name="Wache Monat", slug="wache-monat")
        with at(local(THU, 10)):
            StationTask.objects.create(
                station=station, title="Prüfen", band=Band.EXTRA, repeat=Repeat.MONTHLY, month_day=24
            )
        for moment, past in ((local(FRI, 7, 59), False), (local(FRI, 8), True)):
            with at(moment):
                self.assertEqual([item["missed"] for item in month_tasks(station, FRI)], [past])
