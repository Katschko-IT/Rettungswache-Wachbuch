"""Prüfbericht für Begehungen (0.30). Druck und Prüfsumme nutzen dieselben Tabellen."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django import forms
from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from . import deadline_reminders
from .access import membership_required
from .fleet_models import DisinfectionProtocol
from .models import Membership, Station
from .mpg_models import DeviceRoutineCheck, DeviceTrainingRecord, MaintenanceLog, MedicalDevice
from .orga_models import SOPReceipt, SOPRevision, reading_audience
from .paper import active_sops
from .paper_backfill import event_time
from .terminal import is_service_user


class PeriodForm(forms.Form):
    von = forms.DateField(label=gettext_lazy("Von"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    bis = forms.DateField(label=gettext_lazy("Bis"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        start, end = data.get("von"), data.get("bis")
        # Platz für Zeitzonenversatz und die exklusive Grenze am Folgetag.
        if start and end and (start > end or start.year == 1 or end.year == 9999):
            raise forms.ValidationError(_("Bitte einen gültigen Zeitraum wählen."))
        return data


def _year_start(today: date) -> date:
    """Zwölf Monate einschließlich heute, auch am 29. Februar."""
    try:
        anniversary = today.replace(year=today.year - 1)
    except ValueError:
        anniversary = today.replace(year=today.year - 1, day=28)
    return anniversary + timedelta(days=1)


class Table(NamedTuple):
    title: str
    columns: tuple[str, ...]
    rows: list[tuple[str, ...]]


def _result(passed: bool) -> str:
    return _("Bestanden") if passed else _("Nicht bestanden")


def _event(record: DeviceRoutineCheck | DisinfectionProtocol) -> str:
    return timezone.localtime(record.event_at).isoformat(timespec="seconds")


def _inventory(station: Station, admin: bool) -> Table:
    # Die Objekt-ID bleibt auch bei gleichen Gerätenamen oder fehlenden Inventarnummern eindeutig.
    inventory = []
    statuses = dict(MedicalDevice.Status.choices)
    for device in MedicalDevice.objects.filter(station=station):
        row: tuple[str, ...] = (f"#{device.pk}",)
        if admin:
            row += (
                f"{device.name}\n{device.inventory_number}",
                device.location,
                f"{device.manufacturer}\n{device.model_type}",
                device.serial_number,
                f"{device.udi_di or '–'} / {device.ce_notified_body or '–'}",
            )
        intervals = (
            device.stk_interval_months if device.is_anlage_1 else None,
            device.mtk_interval_months if device.is_anlage_2 else None,
            device.dguv_interval_months,
        )
        inventory.append(
            (
                *row,
                device.risk_class if device.risk_class in MedicalDevice.RiskClass.values else "–",
                " / ".join(str(months or "–") for months in intervals),
                _(statuses.get(device.current_status, "–")),
                str(device.year_of_manufacture or "–"),
                str(device.acquired_at or "–"),
                str(device.decommissioned_at or "–"),
            )
        )
    columns: tuple[str, ...] = (_("Gerät"),)
    if admin:
        columns += (
            _("Bezeichnung / Inventarnummer"),
            _("Standort"),
            _("Hersteller / Modell"),
            _("Seriennummer"),
            _("UDI-DI / CE"),
        )
    columns += (
        _("Risikoklasse"),
        _("STK / MTK / DGUV V3 (Monate)"),
        _("Zustand"),
        _("Baujahr"),
        _("Anschaffung"),
        _("Außerbetriebnahme"),
    )
    return Table(_("Bestandsverzeichnis"), columns, sorted(inventory))


def _device_book(station: Station, start: date, end: date, since: datetime, until: datetime) -> Table:
    kinds: dict[str, str] = {
        MaintenanceLog.Kind.STK: "STK",
        MaintenanceLog.Kind.MTK: "MTK",
        MaintenanceLog.Kind.DGUV: "DGUV V3",
        MaintenanceLog.Kind.REPAIR: _("Instandsetzung"),
        MaintenanceLog.Kind.INSPECTION: _("Herstellerwartung"),
    }
    entries = []
    for log in MaintenanceLog.objects.filter(
        station=station, device__station=station, performed_at__range=(start, end)
    ):
        entries.append(
            (
                str(log.performed_at),
                f"#{log.device_id}",
                kinds.get(log.kind, "–"),
                _result(log.passed),
                str(log.next_due_date or "–"),
            )
        )
    for training in DeviceTrainingRecord.objects.filter(
        station=station, device__station=station, trained_at__range=(start, end)
    ):
        entries.append(
            (str(training.trained_at), f"#{training.device_id}", _("Einweisung"), "–", str(training.valid_until or "–"))
        )

    cancellations = DeviceRoutineCheck.objects.filter(
        station=station,
        device_id=OuterRef("device_id"),
        is_cancellation=True,
        cancels_check_id=OuterRef("pk"),
    )
    checks = (
        DeviceRoutineCheck.objects.filter(station=station, device__station=station, is_cancellation=False)
        .alias(event=event_time("checked_at"))
        .filter(event__gte=since, event__lt=until)
        .annotate(voided=Exists(cancellations))
    )
    for check in checks.iterator():
        result = _("Storniert") if check.voided else _result(check.passed)
        entries.append(
            (_event(check), f"#{check.device_id}", _("Funktionskontrolle"), result, check.paper_backfill_label or "–")
        )

    return Table(
        _("MP-Buch"),
        (_("Datum"), _("Gerät"), _("Art"), _("Ergebnis"), _("Folgetermin / gültig bis / Nachtrag")),
        sorted(entries),
    )


def _disinfections(station: Station, admin: bool, since: datetime, until: datetime) -> Table:
    protocols = (
        DisinfectionProtocol.objects.filter(station=station, vehicle__station=station, disinfectant__station=station)
        .alias(event=event_time("started_at"))
        .filter(event__gte=since, event__lt=until)
    )
    columns: tuple[str, ...] = (_("Beginn"), _("Fahrzeug"), _("Mittel"))
    if admin:
        protocols = protocols.select_related("vehicle", "disinfectant", "level")
        columns += (_("Stufe"), _("Einwirkzeit (Minuten)"))
    rows = []
    for protocol in protocols.iterator():
        row: tuple[str, ...]
        if admin:
            level = protocol.level
            row = (
                protocol.vehicle.call_sign,
                protocol.disinfectant.name,
                level.name if level and level.station_id == station.pk else "–",
                str(protocol.exposure_minutes),
            )
        else:
            row = (f"#{protocol.vehicle_id}", f"#{protocol.disinfectant_id}")
        rows.append((_event(protocol), *row, protocol.paper_backfill_label or "–"))
    return Table(_("Desinfektionsnachweise"), (*columns, _("Nachtrag")), sorted(rows))


def _reading(station: Station, admin: bool, since: datetime, until: datetime) -> Table:
    # Wie ack_progress: aktuelle Zielgruppe und neueste Version. Nur Bestätigungen
    # im Zeitraum zählen. Keine Konten oder Einzelquittungen im Vorlagenkontext.
    audience = list(reading_audience(station))
    latest = SOPRevision.objects.filter(sop_id=OuterRef("pk")).order_by("-created_at", "-pk")
    documents = (
        active_sops(station)
        .filter(requires_acknowledgment=True)
        .annotate(
            revision_id=latest.values("pk")[:1],
        )
    )
    receipts = SOPReceipt.objects.filter(
        station=station,
        sop__station=station,
        acknowledged_at__gte=since,
        acknowledged_at__lt=until,
    )
    confirmed: dict[tuple[int, int], set[int]] = {}
    for doc_id, revision_id, user_id in receipts.values_list("sop_id", "revision_id", "user_id"):
        confirmed.setdefault((doc_id, revision_id), set()).add(user_id)

    rows = []
    for doc in documents:
        target = {member.user_id for member in audience if doc.matches_target(member)}
        count = len(target & confirmed.get((doc.pk, doc.revision_id), set()))
        label = f"{doc.doc_number} · {doc.title}" if admin else f"#{doc.pk}"
        version = doc.current_version if admin else f"#{doc.revision_id}"
        percent = f"{round(count / len(target) * 100)} %" if target and doc.revision_id else "–"
        rows.append((label, version if doc.revision_id else "–", str(count), str(len(target)), percent))
    return Table(
        _("Lesequote der Dienstanweisungen"),
        (_("Dienstanweisung"), _("Version"), _("Bestätigt"), _("Zielgruppe"), _("Lesequote")),
        sorted(rows),
    )


def _tables(station: Station, admin: bool, start: date, end: date) -> list[Table]:
    since = timezone.make_aware(datetime.combine(start, time.min))
    until = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min))
    tables = []
    if station.mpg_enabled:
        tables.append(_device_book(station, start, end, since, until))
        tables.append(_inventory(station, admin))
    if station.fleet_enabled:
        tables.append(_disinfections(station, admin, since, until))
    # Auch vor dem Zeitraum fällige Fristen sind noch offen und gehören in den Bericht.
    deadlines = [
        (
            str(source.due),
            source.what if start <= source.due else _("%(what)s (vor dem Zeitraum fällig)") % {"what": source.what},
            source.name if admin else f"#{source.pk}",
        )
        for source in deadline_reminders._sources(station, end)
    ]
    tables.append(Table(_("Fristen"), (_("Fällig am"), _("Art"), _("Objekt")), sorted(deadlines)))
    if station.orga_enabled:
        tables.append(_reading(station, admin, since, until))
    return tables


@require_GET
@never_cache
@membership_required({Membership.Role.AUDITOR, Membership.Role.ADMIN})
def audit_report(request):
    if is_service_user(request.user):
        raise PermissionDenied
    station = request.membership.station
    try:
        zone = ZoneInfo(station.timezone_name)
    except ZoneInfoNotFoundError, ValueError:
        zone = timezone.get_current_timezone()
    with timezone.override(zone):
        now = timezone.localtime()
        today = now.date()
        form = PeriodForm(
            {
                "von": request.GET.get("von", _year_start(today).isoformat()),
                "bis": request.GET.get("bis", today.isoformat()),
            }
        )
        if not form.is_valid():
            return render(request, "core/audit_report.html", {"form": form}, status=400)

        start, end = form.cleaned_data["von"], form.cleaned_data["bis"]
        admin = request.membership.role == Membership.Role.ADMIN
        report = {
            "station": station.name,
            "zone": str(zone),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "tables": _tables(station, admin, start, end),
        }
        # Stand und Seiteneinteilung sind Ausgabemetadaten. Nur sichtbare
        # Berichtsdaten fließen ein, insbesondere keine ausgeblendeten Freitexte.
        canonical = json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return render(
            request,
            "core/audit_report.html",
            {
                "form": form,
                "report": report,
                "generated_at": now,
                "admin": admin,
                "checksum": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            },
        )
