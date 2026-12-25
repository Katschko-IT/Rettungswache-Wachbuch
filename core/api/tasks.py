"""Tages-, Wochen- und Monatsaufgaben für die App (ADR-0007).

- ``GET  /api/v1/aufgaben/?view=day|week|month&date=JJJJ-MM-TT``
- ``POST /api/v1/aufgaben/<id>/status/``  ``{"date": …, "done": true|false}``

Welche Aufgabe an welchem Tag gilt und welcher Tag läuft, entscheidet allein
``core/task_board.py``; Webseite und App rechnen damit gleich.
"""

from __future__ import annotations

import calendar
from datetime import timedelta

from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from ..access import CONTENT_ROLES
from ..models import StationTask
from ..task_board import (
    TaskDayError,
    day_board,
    ensure_default_station_tasks,
    month_board,
    next_task_day_start,
    parse_task_date,
    station_zone,
    task_day,
    task_entry,
    toggle_task_completion,
    week_board,
)
from . import views as base


def _refuse(request, scope):
    if not base._scope_allowed(request.api_token, scope):
        # Am Wortlaut erkennt die App, dass eine neue Anmeldung hilft.
        return base._json_error(request, f"Scope {scope} fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return base._json_error(request, "Rolle hat keinen Zugriff auf die Aufgaben.", status=403)
    if not request.membership.station.tasks_enabled:
        return base._json_error(request, "Modul ist nicht aktiviert.", status=404)
    return None


def _item(entry, zone):
    task, completion = entry["task"], entry["completion"]
    return {
        "task_id": task.pk,
        "date": entry["date"].isoformat(),
        "title": task.title,
        "notes": task.notes,
        "area": task.band,
        "color": task.color,
        "repeat": task.repeat,
        "repeat_label": task.repeat_label,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "status": "done" if completion else "missed" if entry["missed"] else "open",
        "is_late_entry": bool(completion and completion.is_late_entry),
        "completed_at": timezone.localtime(completion.completed_at, zone).isoformat() if completion else None,
        # Wie auf der Webseite nur der Vorname.
        "completed_by": (completion.completed_by.first_name or completion.completed_by.username) if completion else "",
        # Wer die Aufgaben sieht, darf auf der Webseite jeden Tag abhaken, auch künftige.
        "can_toggle": True,
    }


@csrf_exempt
@require_GET
@base.api_token_required
def board(request):
    refused = _refuse(request, "read:tasks")
    if refused:
        return refused
    station = request.membership.station
    view = request.GET.get("view", "day")
    if view not in {"day", "week", "month"}:
        return base._json_error(request, "view muss day, week oder month sein.", status=400)
    today = task_day(station)
    day = parse_task_date(request.GET["date"]) if "date" in request.GET else today
    if day is None:
        return base._json_error(request, "date muss ein Tag im Format JJJJ-MM-TT sein.", status=400)
    ensure_default_station_tasks(station)
    first = last = day
    previous_open = []
    if view == "day":
        data = day_board(station, day)
        days = [(day, [entry for group in data["groups"].values() for entry in group])]
        previous_open = data["previous_open"]
    elif view == "week":
        data = week_board(station, day)
        first, last = data["monday"], data["monday"] + timedelta(days=6)
        days = [(column["date"], column["tasks"]) for column in data["columns"]]
    else:
        data = month_board(station, day)
        first = data["first"]
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        days = [(column["date"], column["items"]) for column in data["days"]]
    zone = station_zone(station)
    return base.JsonResponse(
        {
            "view": view,
            "task_day": today.isoformat(),
            "day_start": f"{station.task_day_start:%H:%M}",
            "next_day_start": next_task_day_start(station).isoformat(),
            "from": first.isoformat(),
            "to": last.isoformat(),
            "days": [
                {
                    "date": date.isoformat(),
                    "total": len(entries),
                    "done": sum(1 for entry in entries if entry["completion"]),
                    "items": [_item(entry, zone) for entry in entries],
                }
                for date, entries in days
            ],
            "previous_open": [_item(entry, zone) for entry in previous_open],
        }
    )


@csrf_exempt
@require_POST
@base.api_token_required
def set_status(request, pk):
    refused = _refuse(request, "write:tasks")
    if refused:
        return refused
    station = request.membership.station
    body = base._parse_json(request) or {}
    day, done = parse_task_date(body.get("date")), body.get("done")
    if day is None or not isinstance(done, bool):
        return base._json_error(request, "date (JJJJ-MM-TT) und done (true oder false) sind erforderlich.", status=400)
    try:
        task = StationTask.objects.get(pk=pk, station=station, is_active=True)
        toggle_task_completion(task=task, membership=request.membership, work_date=day, mark_done=done)
    except StationTask.DoesNotExist:
        return base._json_error(request, "Aufgabe nicht gefunden.", status=404)
    except TaskDayError:
        return base._json_error(request, "Diese Aufgabe gilt nicht für den gewählten Tag.", status=409)
    return base.JsonResponse({"item": _item(task_entry(station, task, day), station_zone(station))})
