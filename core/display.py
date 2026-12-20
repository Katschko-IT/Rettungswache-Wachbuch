"""Datenaufbereitung für den Wachen-Display-Modus.

Grundregel: Auf einem Wandmonitor im Flur darf nur stehen, was auch ein
Besucher sehen dürfte. Deshalb enthält dieser Baustein ausschließlich
aggregierte Angaben und keine Freitexte aus Übergaben, keine Namen von
Mitarbeitenden außer einem ausdrücklich freigegebenen Geburtstagsvornamen und
keine Beträge oder Kontaktdaten.

Auf dem Display stehen keine Emojis (ROADMAP 0.28): Auch Emojis aus Titeln,
die Nutzer eingeben (Kalender, Pinnwand, Neuigkeiten, Modulüberschriften),
entfernt ``without_emoji`` vor der Ausgabe.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _

from .models import BirthdayPreference, CalendarEvent, HandoverEntry, WasteCollection
from .task_board import day_board

# Emoji-Blöcke und ihre Bausteine (Varianten-Selektoren, Verbinder,
# Tastenkappe, Flaggen-Tags). Pfeile, °, ₂, „“ und – bleiben erhalten.
_EMOJI = re.compile(
    "["
    "\U0001f000-\U0001faff"  # Spielsteine, Karten, Symbole, Emoticons, Verkehr, Flaggen
    "\u2600-\u27bf"  # Verschiedene Symbole, Dingbats
    "\u2b00-\u2bff"  # Symbole und Pfeile (Stern, Quadrate)
    "\u231a\u231b\u23e9-\u23fa\u24c2\u25aa\u25ab\u25b6\u25c0\u25fb-\u25fe"
    "\u2934\u2935\u3030\u303d\u3297\u3299"
    "\u200d\u20e3\ufe0e\ufe0f"
    "\U000e0020-\U000e007f"
    "]+"
)


def strip_emoji(value: str) -> str:
    """Text ohne Emojis; dabei entstehende doppelte Leerzeichen fallen weg."""
    if not value or not _EMOJI.search(value):
        return value
    return " ".join(_EMOJI.sub(" ", value).split())


def without_emoji(data):
    """``strip_emoji`` für jeden Text in Listen und Wörterbüchern (Kopie)."""
    if isinstance(data, str):
        return strip_emoji(data)
    if isinstance(data, dict):
        return {key: without_emoji(value) for key, value in data.items()}
    if isinstance(data, (list, tuple)):
        return [without_emoji(value) for value in data]
    return data


def _local_today(station):
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(station.timezone_name or "Europe/Berlin")
    except Exception:  # noqa: BLE001 - ungültige Zeitzone darf das Display nicht stoppen
        tz = timezone.get_current_timezone()
    return timezone.localtime(timezone.now(), tz).date(), tz


def _day_bounds(day, tz):
    start = datetime.combine(day, datetime.min.time(), tzinfo=tz)
    return start, start + timedelta(days=1)


def _warehouse_alerts(station, day, limit: int = 5) -> list[dict]:
    """Material, um das sich die Schicht kümmern muss: Rückruf, Verfall, Mindestbestand.

    Nur Artikelname und Ampel – keine Mengen je Lagerort, keine Chargennummern.
    """
    from django.db.models import F, Q, Sum
    from django.db.models.functions import Coalesce

    from .warehouse_models import ItemBatch, MedicalItem

    soon = day + timedelta(days=30)
    alerts = []
    listed = set()
    batches = (
        ItemBatch.objects.filter(station=station, stock_items__quantity__gt=0)
        .filter(
            Q(is_recalled=True)
            | Q(calculated_exp_date__lte=soon)
            | Q(calculated_exp_date__isnull=True, manufacturer_exp_date__lte=soon)
        )
        .select_related("item")
        .distinct()
        .order_by("-is_recalled", "calculated_exp_date")[:limit]
    )
    for batch in batches:
        if batch.item_id in listed:
            continue
        listed.add(batch.item_id)
        urgency = batch.urgency
        alerts.append(
            {
                "name": batch.item.name[:45],
                "label": urgency["label"][:60],
                "level": urgency["level"],
                "color": urgency["color"],
            }
        )
    low_stock = (
        MedicalItem.objects.filter(station=station)
        .exclude(pk__in=listed)
        .annotate(stock=Coalesce(Sum("stock_items__quantity", filter=Q(stock_items__batch__is_recalled=False)), 0))
        .filter(stock__lt=F("min_stock"))
        .order_by("name")[: max(0, limit - len(alerts))]
    )
    for item in low_stock:
        alerts.append(
            {
                "name": item.name[:45],
                "label": _("Unter Mindestbestand (%(stock)s von %(minimum)s)")
                % {
                    "stock": item.stock,
                    "minimum": item.min_stock,
                },
                "level": "low",
                "color": "amber",
            }
        )
    return alerts


def display_payload(station) -> dict:
    """Aggregierte Anzeige-Daten für genau eine Wache."""
    day, tz = _local_today(station)
    start, end = _day_bounds(day, tz)

    events = []
    if station.calendar_enabled:
        for event in CalendarEvent.objects.filter(station=station, starts_at__gte=start, starts_at__lt=end).order_by(
            "starts_at"
        )[:6]:
            events.append(
                {
                    "time": timezone.localtime(event.starts_at, tz).strftime("%H:%M"),
                    "title": event.title[:80],
                }
            )

    waste = []
    if station.waste_calendar_enabled:
        for item in WasteCollection.objects.filter(
            station=station, starts_at__gte=start, starts_at__lt=start + timedelta(days=3)
        ).order_by("starts_at")[:3]:
            waste.append(
                {
                    "day": timezone.localtime(item.starts_at, tz).strftime("%d.%m."),
                    "title": item.title[:60],
                }
            )

    tasks = {"total": 0, "done": 0, "open": 0, "urgent_count": 0, "urgent_items": []}
    if station.tasks_enabled:
        board = day_board(station, day)
        urgent_items = []
        for grp in board["groups"].values():
            for itm in grp:
                if not itm.get("completion") and itm.get("urgency", {}).get("has_due"):
                    urg = itm["urgency"]
                    if urg.get("is_urgent") or urg.get("level") in ("overdue", "critical", "warning"):
                        urgent_items.append(
                            {
                                "title": itm["task"].title[:45],
                                "label": urg["label"],
                                "level": urg["level"],
                                "color": urg["color"],
                            }
                        )
        tasks = {
            "total": board["total"],
            "done": board["done_count"],
            "open": board["open_count"],
            "urgent_count": len(urgent_items),
            "urgent_items": urgent_items[:5],
        }

    # Nachträge vom Papierbogen sind Vergangenheit: Sie zählen nicht als neue
    # dringende Übergabe (kein Gong, keine Zahl auf dem Display).
    urgent = (
        HandoverEntry.objects.filter(
            station=station,
            priority=HandoverEntry.Priority.URGENT,
            is_paper_backfill=False,
        )
        .exclude(status=HandoverEntry.Status.DONE)
        .count()
    )

    birthdays = []
    if station.birthdays_enabled:
        for preference in BirthdayPreference.objects.filter(
            station=station,
            is_visible=True,
            consented_at__isnull=False,
            withdrawn_at__isnull=True,
            day=day.day,
            month=day.month,
        ).select_related("user")[:5]:
            first = (preference.user.first_name or "").strip()
            last = (preference.user.last_name or "").strip()
            if not first:
                continue
            # Nur Vorname plus Anfangsbuchstabe, kein Geburtsjahr.
            birthdays.append({"name": f"{first} {last[:1]}." if last else first})

    weather = None
    if getattr(station, "weather_enabled", False):
        try:
            from .weather import forecast_for_station, weather_code_label

            forecast = forecast_for_station(station)
            today = forecast.days[0]
            weather = {
                "max": round(float(today["temperature_max"])),
                "min": round(float(today["temperature_min"])),
                "code": today.get("weather_code"),
                "label": weather_code_label(today.get("weather_code")),
                "precipitation": today.get("precipitation_mm"),
                "stale": bool(forecast.stale),
            }
        except Exception:  # noqa: BLE001 - Wetter ist optional
            weather = None

    # Verkehr ist optional und darf die Anzeige nie blockieren: Schlägt eine
    # Quelle fehl, bleibt die Liste leer statt die ganze Anzeige zu kippen.
    traffic = None
    if getattr(station, "traffic_enabled", False):
        try:
            from .traffic import traffic_payload

            traffic = traffic_payload(station)
        except Exception:  # noqa: BLE001 - Verkehr ist optional
            traffic = None

    pinboard = []
    if getattr(station, "pinboard_enabled", False):
        try:
            from .models import PinboardNote

            for note in PinboardNote.objects.filter(station=station, is_pinned=True, is_archived=False).order_by(
                "-updated_at"
            )[:4]:
                pinboard.append(
                    {
                        "title": note.title[:80],
                        "category": note.category,
                    }
                )
        except Exception:  # noqa: BLE001
            pinboard = []

    # Neuigkeiten haben keinen eigenen Modulschalter (Station.news_enabled gibt
    # es nicht); die Abfrage darf deshalb nicht an einem solchen Feld hängen.
    news = []
    try:
        from .news import active_posts

        for post in active_posts(station).order_by("-created_at")[:4]:
            news.append({"title": post.title[:80]})
    except Exception:  # noqa: BLE001
        news = []

    mpg_alerts = []
    if getattr(station, "mpg_enabled", False):
        try:
            from .mpg_models import MedicalDevice

            for dev in MedicalDevice.objects.filter(station=station).exclude(
                current_status=MedicalDevice.Status.DECOMMISSIONED
            ):
                urg = dev.urgency
                if dev.current_status == MedicalDevice.Status.OOB:
                    mpg_alerts.append(
                        {
                            "name": dev.name[:45],
                            "label": "Gesperrt",
                            "level": "overdue",
                            "color": "rose",
                        }
                    )
                elif urg["level"] in ("overdue", "critical"):
                    mpg_alerts.append(
                        {
                            "name": dev.name[:45],
                            "label": urg["label"],
                            "level": urg["level"],
                            "color": urg["color"],
                        }
                    )
        except Exception:  # noqa: BLE001
            mpg_alerts = []

    fleet_vehicles = []
    if getattr(station, "fleet_enabled", False):
        try:
            from .fleet_models import Vehicle

            # Nur der neutrale Fahrzeugzustand (einer von fünf): keine
            # Statusbemerkung (Freitext), keine Stufe, Einwirkzeit oder
            # Bemerkung der Desinfektion, keine Einsatzphasen oder FMS-Codes.
            for v in Vehicle.objects.filter(station=station, is_active=True).order_by("call_sign"):
                fleet_vehicles.append(
                    {
                        "call_sign": v.call_sign[:30],
                        "license_plate": v.license_plate[:20],
                        "status": v.tactical_status,
                        "awaiting_release": v.awaiting_crew_release,
                        "status_label": str(v.get_tactical_status_display()),
                        "status_short": v.status_short,
                        "is_locked": v.is_disinfection_locked,
                        "locked_until": timezone.localtime(v.disinfection_locked_until, tz).strftime("%H:%M")
                        if v.disinfection_locked_until
                        else None,
                        "fuel": v.fuel_level_percent,
                        "o2": v.o2_pressure_bar,
                    }
                )
        except Exception:  # noqa: BLE001
            fleet_vehicles = []

    warehouse_alerts = []
    if getattr(station, "warehouse_enabled", False):
        try:
            warehouse_alerts = _warehouse_alerts(station, day)
        except Exception:  # noqa: BLE001
            warehouse_alerts = []

    payload = without_emoji(
        {
            "station": station.name,
            "date": day.isoformat(),
            "events": events,
            "waste": waste,
            "tasks": tasks,
            "urgent_handovers": urgent,
            "birthdays": birthdays,
            "weather": weather,
            "traffic": traffic,
            "pinboard": pinboard,
            "news": news,
            "mpg_alerts": mpg_alerts[:5],
            "fleet_vehicles": fleet_vehicles,
            "warehouse_alerts": warehouse_alerts,
        }
    )
    # Ein Titel nur aus Emojis bleibt leer: nicht als leerer Eintrag zeigen.
    for key in ("pinboard", "news"):
        payload[key] = [entry for entry in payload[key] if entry.get("title")]
    return payload
