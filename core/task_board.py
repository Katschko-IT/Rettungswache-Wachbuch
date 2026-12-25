"""Hilfen fuer Tagesaufgaben analog zur Wandtafel."""

from __future__ import annotations

import calendar
import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Prefetch, prefetch_related_objects
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy

from .models import Station, StationTask, StationTaskCompletion
from .services import audit

DEFAULT_TASKS = (
    # Gruene Zone: taegliche Routine
    (_lazy("Fahrzeugcheck"), StationTask.Band.DAILY, None, "", 10),
    (_lazy("Gerätekontrolle"), StationTask.Band.DAILY, None, "", 20),
    (_lazy("Hygiene / Desinfektion"), StationTask.Band.DAILY, None, "", 30),
    (_lazy("Küche / Aufenthaltsraum"), StationTask.Band.DAILY, None, "", 40),
    (_lazy("Wäsche / Müll"), StationTask.Band.DAILY, None, "", 50),
    # Gelbe Zone: Wochentagsrotation
    (_lazy("Sauger und Tücher waschen"), StationTask.Band.WEEKDAY, 0, "", 10),
    (_lazy("Materialbestellung"), StationTask.Band.WEEKDAY, 1, "", 10),
    (_lazy("Küche und Kühlschrank"), StationTask.Band.WEEKDAY, 2, "", 10),
    (_lazy("Technischer Fahrzeugcheck"), StationTask.Band.WEEKDAY, 3, "", 10),
    (_lazy("Desinfektionsmittel auffüllen"), StationTask.Band.WEEKDAY, 4, "", 10),
    (_lazy("Tiefenreinigung / Wochenabschluss"), StationTask.Band.WEEKDAY, 5, "", 10),
    (_lazy("Wochenbericht und Lagerblick"), StationTask.Band.WEEKDAY, 6, "", 10),
    # Blaue Zone: zusaetzliche / individuelle Punkte
    (
        _lazy("Monatliche Fahrzeugdurchsicht"),
        StationTask.Band.EXTRA,
        4,  # 1. Freitag im Monat
        "",
        10,
    ),
    (
        _lazy("Individuelle Aufgabe"),
        StationTask.Band.EXTRA,
        None,
        _lazy("Frei nutzbar für einmalige Wachenaufgaben ohne Patientendaten."),
        20,
    ),
)


def ensure_default_station_tasks(station):
    """Legt die Standardvorlage einmalig und parallelitätssicher an."""
    # Schneller Weg ohne Sperre: Übersicht und Aufgabenseiten rufen das bei
    # jedem Aufruf; die Vorlage gibt es dann fast immer schon.
    if StationTask.objects.filter(station=station).exists():
        return 0
    with transaction.atomic():
        # Lock the stable station row before checking for tasks. A lock on a
        # non-existing StationTask row would not serialize two first requests.
        Station.objects.select_for_update().get(pk=station.pk)
        if StationTask.objects.filter(station=station).exists():
            return 0
        created = 0
        for title, band, weekday, notes, sort_order in DEFAULT_TASKS:
            task = StationTask(
                station=station,
                title=str(title),
                band=band,
                weekday=weekday,
                notes=str(notes),
                sort_order=sort_order,
            )
            # Wiederholung passend zum Band setzen, sonst gilt eine
            # Wochentagsvorlage jeden Tag.
            if band == StationTask.Band.WEEKDAY and weekday is not None:
                task.repeat = StationTask.Repeat.WEEKLY
                task.set_weekdays([weekday])
            elif weekday is not None:
                # Zusatzaufgabe mit Wochentag: jeden 1. dieser Tage im Monat.
                task.repeat = StationTask.Repeat.MONTHLY
                task.month_week = 1
            else:
                task.repeat = StationTask.Repeat.DAILY
            task.save()
            created += 1
        return created


def station_zone(station):
    """Zeitzone der Wache; bei ungültigem Wert die des Servers."""
    try:
        return ZoneInfo(station.timezone_name or "Europe/Berlin")
    except Exception:  # noqa: BLE001 - ungültige Zeitzone darf Aufgaben und Display nicht stoppen
        return timezone.get_current_timezone()


def task_day(station, moment: datetime | None = None) -> date:
    """Aufgabentag der Wache zu ``moment`` (Standard: jetzt).

    Vor ``Station.task_day_start`` gilt noch der Vortag. Einzige Quelle für
    „heute“ bei Tagesaufgaben; alles andere rechnet mit dem Kalendertag.
    """
    zone = station_zone(station)
    local = timezone.localtime(moment or timezone.now(), zone)
    start = station.task_day_start
    # Verglichen wird die Uhr an der Wand. In der doppelten Stunde der
    # Winterzeit zählt das erste Erreichen, der Tag springt nicht zurück.
    first = datetime.combine(local.date(), start, tzinfo=zone)
    if local.time() >= start or local.astimezone(UTC) >= first.astimezone(UTC):
        return local.date()
    return local.date() - timedelta(days=1)


def next_task_day_start(station) -> datetime:
    """Zeitpunkt, zu dem der nächste Aufgabentag beginnt, in der Zeitzone der Wache."""
    zone = station_zone(station)
    following = task_day(station) + timedelta(days=1)
    # Über UTC, damit eine im März fehlende Uhrzeit zu einer echten wird.
    moment = datetime.combine(following, station.task_day_start, tzinfo=zone).astimezone(UTC)
    while task_day(station, moment - timedelta(minutes=1)) == following:
        moment -= timedelta(minutes=1)
    return moment.astimezone(zone)


def parse_task_date(value) -> date | None:
    """Tag im Format JJJJ-MM-TT; ``None`` bei allem anderen."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    # Außerhalb davon gibt es keine Aufgaben, und das Blättern liefe über die Datumsgrenzen.
    return day if 2000 <= day.year <= 2100 else None


def week_monday(value: date) -> date:
    return value - timedelta(days=value.weekday())


def iso_week_label(value: date) -> str:
    return _("KW %(week)s") % {"week": value.isocalendar().week}


def _active_tasks(station):
    tasks = list(
        StationTask.objects.filter(station=station, is_active=True).order_by("band", "weekday", "sort_order", "title")
    )
    # Gemeinsame Häkchen gelten auch außerhalb des Zeitraums: eine Abfrage für alle.
    prefetch_related_objects(
        [task for task in tasks if task.has_shared_completion],
        Prefetch("completions", queryset=StationTaskCompletion.objects.select_related("completed_by")),
    )
    return tasks


def completions_for_dates(station, dates):
    return {
        (item.task_id, item.work_date): item
        for item in StationTaskCompletion.objects.filter(
            station=station,
            work_date__in=dates,
        ).select_related("completed_by", "task")
    }


def _is_missed(station, task, day: date, today: date) -> bool:
    """Ob eine offene Aufgabe am vergangenen Tag ``day`` versäumt wurde."""
    # Vor dem Anlegen gab es nichts zu erledigen.
    if day >= today or task_day(station, task.created_at) > day:
        return False
    # Einmalige Aufgaben mit Frist sind erst mit Ablauf der Frist oder nach
    # dem letzten Termin versäumt.
    if task.repeat == StationTask.Repeat.ONCE and task.due_date and task.due_date >= today:
        return bool(task.end_date and task.end_date < today)
    return True


def _entry(station, task, day: date, today: date, done_map):
    completion = done_map.get((task.pk, day))
    if not completion and task.has_shared_completion:
        completion = next(iter(task.shared_completions()), None)
    return {
        "task": task,
        "date": day,
        "completion": completion,
        # Zählt ab heute, sonst hieße jede Aufgabe an ihrem Fristtag „Heute fällig!“.
        "urgency": task.get_urgency(today),
        "is_past": day < today,
        "missed": not completion and _is_missed(station, task, day, today),
    }


def _previous_open(station, tasks, previous: date, done_map):
    """Aufgaben des vorigen Aufgabentags, die offen geblieben sind."""
    items = []
    for task in tasks:
        # Einmalige Aufgaben mit Frist bleiben bis zum Erledigen in der
        # Tagesliste. Nur mit letztem Termin am Vortag fallen sie dort heraus.
        if task.repeat == StationTask.Repeat.ONCE and task.due_date and task.end_date != previous:
            continue
        if not task.applies_to_date(previous):
            continue
        item = _entry(station, task, previous, previous + timedelta(days=1), done_map)
        if item["missed"]:
            items.append(item)
    return items


def day_board(station, work_date: date | None = None):
    """Aufgaben eines Tages; ohne Datum die des laufenden Aufgabentags."""
    today = task_day(station)
    work_date = work_date or today
    is_today = work_date == today
    previous = work_date - timedelta(days=1) if is_today else None
    active = _active_tasks(station)
    tasks = [task for task in active if task.applies_to_date(work_date)]
    done_map = completions_for_dates(station, [work_date, previous] if previous else [work_date])
    groups: dict[str, list[dict]] = {
        StationTask.Band.DAILY: [],
        StationTask.Band.WEEKDAY: [],
        StationTask.Band.EXTRA: [],
    }
    done_count = missed_count = 0
    for task in tasks:
        item = _entry(station, task, work_date, today, done_map)
        if item["completion"]:
            done_count += 1
        if item["missed"]:
            missed_count += 1
        groups[task.band].append(item)

    def _urgency_sort_key(item):
        is_done = 1 if item["completion"] else 0
        urg = item["urgency"]
        level_map = {
            "overdue": 0,
            "critical": 1,
            "warning": 2,
            "ok": 3,
            "none": 4,
        }
        level_order = level_map.get(urg.get("level"), 4)
        days = urg.get("days_left") if urg.get("days_left") is not None else 9999
        return (is_done, level_order, days, item["task"].sort_order, item["task"].title)

    for band in groups:
        groups[band].sort(key=_urgency_sort_key)

    total = len(tasks)
    return {
        "work_date": work_date,
        "week_label": iso_week_label(work_date),
        "groups": groups,
        "total": total,
        "done_count": done_count,
        "open_count": total - done_count,
        "missed_count": missed_count,
        "still_open_count": total - done_count - missed_count,
        "zone": station_zone(station),
        "is_today": is_today,
        "is_past": work_date < today,
        # Nur beim laufenden Tag und nur, wenn er nicht um Mitternacht wechselt.
        "ends_on": work_date + timedelta(days=1) if is_today and station.task_day_start != time(0) else None,
        "day_start": station.task_day_start,
        "previous_open": _previous_open(station, active, previous, done_map) if previous else [],
    }


def week_board(station, any_day: date):
    today = task_day(station)
    monday = week_monday(any_day)
    days = [monday + timedelta(days=offset) for offset in range(7)]
    tasks = _active_tasks(station)
    done_map = completions_for_dates(station, days)
    entries = {
        (task.pk, day): _entry(station, task, day, today, done_map)
        for task in tasks
        for day in days
        if task.applies_to_date(day)
    }
    # Eine Zeile je täglicher Aufgabe, die an mindestens einem Tag der Woche gilt.
    daily = [task for task in tasks if task.band == StationTask.Band.DAILY or task.repeat == StationTask.Repeat.DAILY]
    rows = []
    for task in daily:
        cells = [{"date": day, "is_today": day == today, "item": entries.get((task.pk, day))} for day in days]
        if any(cell["item"] for cell in cells):
            rows.append({"task": task, "cells": cells})
    others = [task for task in tasks if task not in daily]
    columns = []
    for day in days:
        day_tasks = [entries[task.pk, day] for task in tasks if (task.pk, day) in entries]
        columns.append(
            {
                "date": day,
                "is_today": day == today,
                "tasks": day_tasks,
                "others": [entries[task.pk, day] for task in others if (task.pk, day) in entries],
                "done_count": sum(1 for item in day_tasks if item["completion"]),
                "total": len(day_tasks),
            }
        )
    return {
        "monday": monday,
        "sunday": days[-1],
        "week_label": iso_week_label(monday),
        "columns": columns,
        "rows": rows,
        "zone": station_zone(station),
    }


def month_tasks(station, any_day: date):
    """Monatliche Aufgaben und einmalige mit Termin im Monat von ``any_day``, nach Datum."""
    today = task_day(station)
    first = any_day.replace(day=1)
    last_day = calendar.monthrange(first.year, first.month)[1]
    days = [first + timedelta(days=offset) for offset in range(last_day)]
    found = []
    for task in _active_tasks(station):
        if task.repeat == StationTask.Repeat.MONTHLY:
            found += [(day, task) for day in days if task.applies_to_date(day)]
        elif task.repeat == StationTask.Repeat.ONCE:
            # Mit Frist steht sie an vielen Tagen, im Monat nur einmal am Termin.
            found += [(day, task) for day in days if day == task.once_date and task.applies_to_date(day)]
    found.sort(key=lambda pair: (pair[0], pair[1].sort_order, pair[1].title))
    done_map = completions_for_dates(station, {day for day, _task in found})
    return [_entry(station, task, day, today, done_map) for day, task in found]


def month_board(station, any_day: date):
    today = task_day(station)
    first = any_day.replace(day=1)
    by_date: dict[date, list[dict]] = {}
    for item in month_tasks(station, any_day):
        by_date.setdefault(item["date"], []).append(item)
    done_count = sum(1 for items in by_date.values() for item in items if item["completion"])
    total = sum(len(items) for items in by_date.values())
    return {
        "first": first,
        "previous": (first - timedelta(days=1)).replace(day=1),
        "next": (first + timedelta(days=31)).replace(day=1),
        "days": [{"date": day, "is_today": day == today, "items": items} for day, items in by_date.items()],
        "total": total,
        "done_count": done_count,
        "open_count": total - done_count,
        "zone": station_zone(station),
    }


def task_entry(station, task, day: date):
    """Eintrag einer Aufgabe an einem Tag, frisch aus der Datenbank."""
    return _entry(station, task, day, task_day(station), completions_for_dates(station, [day]))


class TaskDayError(ValueError):
    """Die Aufgabe gilt nicht für den gewählten Tag."""


def _can_toggle(task, day: date) -> bool:
    if not task.has_shared_completion:
        return task.applies_to_date(day)
    # Hier zählt nur der Zeitraum: Nach dem Erledigen fehlt die Aufgabe an späteren
    # Tagen, das gemeinsame Häkchen lässt sich von dort trotzdem wieder öffnen.
    return (not task.start_date or day >= task.start_date) and (not task.end_date or day <= task.end_date)


def toggle_task_completion(*, task, membership, work_date: date, mark_done: bool):
    """Hakt ab oder öffnet wieder; ``TaskDayError``, wenn der Tag nicht zur Aufgabe passt."""
    station = membership.station
    audit_fields = ["task", "work_date"]
    with transaction.atomic():
        # Serialize all completion changes for the same task, including the
        # first completion where no row exists yet.
        locked_task = StationTask.objects.select_for_update().get(
            pk=task.pk,
            station=station,
            is_active=True,
        )
        if not _can_toggle(locked_task, work_date):
            raise TaskDayError
        completions = StationTaskCompletion.objects.select_for_update().filter(task=locked_task)
        if not locked_task.has_shared_completion:
            completions = completions.filter(work_date=work_date)
        elif locked_task.start_date:
            # Ältere Einträge sind Nachweise aus einer früheren Wiederholung.
            completions = completions.filter(work_date__gte=locked_task.start_date)
        existing = list(completions)
        if mark_done:
            if existing:
                return existing[0]
            completion = StationTaskCompletion.objects.create(
                task=locked_task,
                station=station,
                work_date=work_date,
                completed_by=membership.user,
                is_late_entry=task_day(station) > work_date,
            )
            audit(
                membership.user,
                station,
                "station_task.completed",
                completion,
                {
                    "fields": [*audit_fields, "is_late_entry"] if completion.is_late_entry else audit_fields,
                },
            )
            return completion
        for completion in existing:
            audit(
                membership.user,
                station,
                "station_task.reopened",
                completion,
                {
                    "fields": [*audit_fields, "is_late_entry"] if completion.is_late_entry else audit_fields,
                },
            )
            completion.delete()
    return None
