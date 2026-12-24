"""Views für den Fuhrpark, Fahrzeug-Cockpit und RKI-Desinfektionsbuch."""

from __future__ import annotations

from io import BytesIO

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.http import urlencode
from django.utils.translation import gettext
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .access import CONTENT_ROLES, membership_required, station_module_required
from .csv_safety import safe_csv_writer
from .defect_refs import open_defects_for_vehicle
from .disinfection_plan import can_confirm_disinfection, ensure_default_levels
from .evidence import vehicle_must_be_active
from .fleet_forms import DisinfectionLevelRuleForm, DisinfectionProtocolForm, VehicleForm, VehicleHandoverForm
from .fleet_models import DisinfectantMaster, DisinfectionLevel, DisinfectionProtocol, Vehicle, VehicleHandover
from .models import Membership
from .paper_backfill import backfill_audit_metadata, can_backfill, newest_event_first
from .public_url import public_url
from .services import audit
from .wachalltag_models import Defect, DefectEvent, StationAsset


def ensure_default_disinfectant(station):
    """Ein neutraler Eintrag, damit Protokolle sofort möglich sind.

    Bewusst ohne Produktnamen: Mittel, Konzentration und Einwirkzeit legt die
    Wache fest (Verwaltung → Desinfektionsmittel); die Einwirkzeit ist im
    Protokoll anpassbar.
    """
    if not DisinfectantMaster.objects.filter(station=station).exists():
        DisinfectantMaster.objects.create(
            station=station,
            name="Flächendesinfektion (Wache festlegen)",
            manufacturer="",
            spectrum="laut Herstellerangabe",
            default_exposure_minutes=15,
            is_vah_listed=True,
        )


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_GET
def fleet_dashboard(request):
    """Flotten-Cockpit-Matrix mit Status-Übersicht, Füllständen und Fristenampel."""
    station = request.membership.station

    ensure_default_disinfectant(station)
    ensure_default_levels(station)

    # Fahrzeuge aus dem älteren Geräte-Modul übernehmen. Nur vorhandene Angaben
    # werden übertragen; ein Kennzeichen wird nicht erfunden.
    from django.utils.text import slugify

    from .wachalltag_models import StationAsset

    asset_to_vehicle = {
        StationAsset.Status.READY: Vehicle.TacticalStatus.READY,
        StationAsset.Status.LIMITED: Vehicle.TacticalStatus.LIMITED,
        StationAsset.Status.WORKSHOP: Vehicle.TacticalStatus.WORKSHOP,
    }
    for legacy in StationAsset.objects.filter(station=station, kind=StationAsset.Kind.VEHICLE):
        slug = slugify(legacy.asset_id)[:64] or f"fahrzeug-{legacy.pk}"
        if not Vehicle.objects.filter(station=station, slug=slug).exists():
            Vehicle.objects.create(
                station=station,
                slug=slug,
                call_sign=legacy.label,
                license_plate="",
                tactical_status=asset_to_vehicle.get(legacy.status, Vehicle.TacticalStatus.OUT_OF_SERVICE),
            )

    vehicles_qs = Vehicle.objects.filter(station=station, is_active=True)
    # Abgelaufene Einwirkzeiten: Besatzung benachrichtigen (idempotent), auch
    # falls der notify-worker gerade nicht läuft. Kein Statuswechsel.
    from .crew_notifications import notify_vehicle_ready

    for waiting in vehicles_qs.filter(tactical_status=Vehicle.TacticalStatus.DISINFECTION):
        if waiting.awaiting_crew_release:
            notify_vehicle_ready(waiting)

    query = request.GET.get("q", "").strip()
    if query:
        vehicles_qs = vehicles_qs.filter(
            Q(call_sign__icontains=query)
            | Q(slug__iexact=query)
            | Q(license_plate__icontains=query)
            | Q(chassis_manufacturer__icontains=query)
            | Q(body_manufacturer__icontains=query)
        )

    vehicle_type = request.GET.get("type", "").strip()
    if vehicle_type:
        vehicles_qs = vehicles_qs.filter(vehicle_type=vehicle_type)

    vehicles_list = list(vehicles_qs)
    filter_mode = request.GET.get("filter", "all").strip()

    ready_count = 0
    limited_count = 0
    disinfection_count = 0
    workshop_count = 0
    urgent_inspections_count = 0
    out_of_service = (Vehicle.TacticalStatus.WORKSHOP, Vehicle.TacticalStatus.OUT_OF_SERVICE)

    for v in vehicles_list:
        st = v.tactical_status
        if st == Vehicle.TacticalStatus.DISINFECTION or v.is_disinfection_locked:
            disinfection_count += 1
        elif st in Vehicle.READY_STATUSES:
            ready_count += 1
        elif st == Vehicle.TacticalStatus.LIMITED:
            limited_count += 1
        elif st in out_of_service:
            workshop_count += 1

        if v.urgency["level"] in ("overdue", "critical"):
            urgent_inspections_count += 1

    # Filter anwenden
    if filter_mode == "ready":
        vehicles_list = [
            v for v in vehicles_list if v.tactical_status in Vehicle.READY_STATUSES and not v.is_disinfection_locked
        ]
    elif filter_mode == "limited":
        vehicles_list = [
            v
            for v in vehicles_list
            if v.tactical_status == Vehicle.TacticalStatus.LIMITED and not v.is_disinfection_locked
        ]
    elif filter_mode == "disinfection":
        vehicles_list = [
            v
            for v in vehicles_list
            if v.tactical_status == Vehicle.TacticalStatus.DISINFECTION or v.is_disinfection_locked
        ]
    elif filter_mode == "workshop":
        vehicles_list = [v for v in vehicles_list if v.tactical_status in out_of_service]
    elif filter_mode == "urgent_inspections":
        vehicles_list = [v for v in vehicles_list if v.urgency["level"] in ("overdue", "critical")]

    open_defects = Defect.objects.filter(
        station=station,
        category=Defect.Category.VEHICLE,
        status__in=[Defect.Status.OPEN, Defect.Status.IN_PROGRESS, Defect.Status.WAITING],
    ).order_by("-priority", "created_at")[:5]

    # Nach Beginn laut Bogen (Nachtrag) bzw. Erfassung, neueste zuerst.
    recent_disinfections = newest_event_first(
        DisinfectionProtocol.objects.filter(station=station).select_related("vehicle", "performed_by", "disinfectant"),
        "started_at",
    )[:5]

    can_manage = request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}

    kpis = {
        "total": len(vehicles_list),
        "ready": ready_count,
        "limited": limited_count,
        "disinfection": disinfection_count,
        "workshop": workshop_count,
        "urgent_inspections": urgent_inspections_count,
    }

    return render(
        request,
        "core/fleet_dashboard.html",
        {
            "vehicles": vehicles_list,
            "filter_mode": filter_mode,
            "query": query,
            "vehicle_type": vehicle_type,
            "types": Vehicle.VehicleType.choices,
            "kpis": kpis,
            "open_defects": open_defects,
            "recent_disinfections": recent_disinfections,
            "can_manage": can_manage,
            "can_confirm_disinfection": can_confirm_disinfection(request.membership),
        },
    )


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_http_methods(["GET", "POST"])
def vehicle_create(request):
    """Neues Einsatzfahrzeug anlegen."""
    station = request.membership.station
    can_manage = request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}
    if not can_manage:
        messages.error(request, _("Fahrzeuge legen Schichtleitung und Admin an."))
        return redirect("fleet_dashboard")

    if request.method == "POST":
        form = VehicleForm(request.POST, station=station)
        if form.is_valid():
            vehicle = form.save(commit=False)
            vehicle.station = station
            vehicle.save()
            messages.success(request, _("Fahrzeug %(vehicle)s angelegt.") % {"vehicle": vehicle.call_sign})
            return redirect("fleet_vehicle_detail", slug=vehicle.slug)
    else:
        form = VehicleForm(station=station)

    return render(
        request,
        "core/fleet_vehicle_form.html",
        {"form": form, "title": _("Neues Fahrzeug anlegen"), "action_label": _("Fahrzeug speichern")},
    )


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_http_methods(["GET", "POST"])
def vehicle_edit(request, slug: str):
    """Fahrzeugdaten bearbeiten."""
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)
    can_manage = request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}
    if not can_manage:
        messages.error(request, _("Fahrzeugdaten bearbeiten Schichtleitung und Admin."))
        return redirect("fleet_vehicle_detail", slug=vehicle.slug)

    if request.method == "POST":
        form = VehicleForm(request.POST, instance=vehicle, station=station)
        if form.is_valid():
            form.save()
            messages.success(request, _("Änderungen an %(vehicle)s gespeichert.") % {"vehicle": vehicle.call_sign})
            return redirect("fleet_vehicle_detail", slug=vehicle.slug)
    else:
        form = VehicleForm(instance=vehicle, station=station)

    return render(
        request,
        "core/fleet_vehicle_form.html",
        {
            "form": form,
            "vehicle": vehicle,
            "title": _("Fahrzeug bearbeiten: %(vehicle)s") % {"vehicle": vehicle.call_sign},
            "action_label": _("Aktualisieren"),
        },
    )


def _defect_suggestion(request, vehicle):
    """Mangelvorschlag nach einer Übernahme mit „Nein“ (``?mangel=…``)."""
    keys = [key for key in request.GET.get("mangel", "").split(",") if key in VehicleHandover.CHECKPOINT_DEFECTS]
    if not keys:
        return None
    points = [str(VehicleHandover.CHECKPOINT_DEFECTS[key]) for key in keys]
    return {
        "title": f"{vehicle.call_sign}: {'; '.join(points)}"[:160],
        "points": [str(VehicleHandover.CHECKPOINTS[key]) for key in keys],
    }


def _detail_context(request, vehicle, handover_form=None, disinfection_form=None) -> dict:
    station = request.membership.station
    # Reihenfolge nach Ereigniszeit: Nachträge vom Papierbogen stehen dort,
    # wo sie laut Bogen hingehören.
    handovers = newest_event_first(vehicle.handovers.select_related("crew_member"), "performed_at")[:10]
    disinfections = list(
        newest_event_first(vehicle.disinfections.select_related("performed_by", "disinfectant", "level"), "started_at")[
            :10
        ]
    )
    # Stufe, Einwirkzeit und Bemerkung nur für die durchführende Person,
    # Schichtleitung und Admin; alle anderen sehen „Desinfektion“.
    for protocol in disinfections:
        protocol.show_details = protocol.details_visible_to(request.membership)
    # Offene Mängel: verknüpft (Defect.vehicle, seit 0.28) oder ältere
    # Meldungen ohne Verknüpfung, deren Bezug exakt ein Name des Fahrzeugs ist
    # (nie ein Teilstring des Kennzeichens; siehe core/defect_refs.py).
    defects = open_defects_for_vehicle(vehicle).order_by("-created_at")[:5]

    can_manage = request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}

    # Übernahme ohne Vorauswahl: kein km-Stand, kein Füllstand, kein „Ja“.
    allow_backfill = can_backfill(request.user)
    if handover_form is None:
        handover_form = VehicleHandoverForm(auto_id="handover_%s", vehicle=vehicle, allow_backfill=allow_backfill)
    ensure_default_disinfectant(station)
    ensure_default_levels(station)
    if disinfection_form is None:
        disinfection_form = DisinfectionProtocolForm(
            station=station,
            auto_id="disinfection_%s",
            allow_backfill=allow_backfill,
        )

    vehicle_qr_url = request.build_absolute_uri(reverse("fleet_vehicle_qr", args=[vehicle.slug]))

    return {
        "vehicle": vehicle,
        "handovers": handovers,
        "disinfections": disinfections,
        "defects": defects,
        "can_manage": can_manage,
        "can_confirm_disinfection": can_confirm_disinfection(request.membership),
        "handover_form": handover_form,
        "disinfection_form": disinfection_form,
        "defect_suggestion": _defect_suggestion(request, vehicle),
        "vehicle_qr_url": vehicle_qr_url,
    }


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_GET
def vehicle_detail(request, slug: str):
    """Mobiles Fahrzeug-Cockpit (Schichtübernahme, Desinfektion, Fristen)."""
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)
    if vehicle.is_active and vehicle.awaiting_crew_release:
        from .crew_notifications import notify_vehicle_ready

        notify_vehicle_ready(vehicle)

    return render(request, "core/fleet_vehicle_detail.html", _detail_context(request, vehicle))


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_POST
@vehicle_must_be_active
def vehicle_status_change(request, slug: str):
    """Fahrzeugzustand setzen: einsatzbereit, eingeschränkt, Werkstatt, außer Dienst.

    Einsatzphasen und frühere Statuscodes werden nicht angenommen, damit keine
    Zeitreihe von Einsätzen im Audit entsteht. „Desinfektion“ setzt nur das
    Desinfektionsprotokoll.
    """
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)

    new_status = request.POST.get("status", "").strip()
    if new_status == Vehicle.TacticalStatus.DISINFECTION:
        messages.error(request, _("Eine Desinfektion wird über das Desinfektionsprotokoll erfasst."))
        return redirect("fleet_vehicle_detail", slug=vehicle.slug)
    if new_status not in Vehicle.SELECTABLE_STATUSES:
        messages.error(request, _("Dieser Zustand kann nicht gewählt werden."))
        return redirect("fleet_vehicle_detail", slug=vehicle.slug)

    # Desinfektions-Sperre: Während der Einwirkzeit weder einsatzbereit noch
    # eingeschränkt melden; Werkstatt und außer Dienst bleiben möglich.
    if vehicle.is_disinfection_locked and new_status in Vehicle.AVAILABLE_STATUSES:
        mins = max(1, int(vehicle.disinfection_remaining_seconds / 60))
        messages.error(
            request,
            _("Das Fahrzeug ist noch in der Einwirkzeit der Desinfektion. Freigabe in %(mins)s Min. möglich.")
            % {"mins": mins},
        )
        return redirect("fleet_vehicle_detail", slug=vehicle.slug)

    previous = vehicle.tactical_status
    vehicle.tactical_status = new_status
    if new_status == Vehicle.TacticalStatus.READY or previous == Vehicle.TacticalStatus.DISINFECTION:
        # Die Desinfektionsbemerkung gilt nach Verlassen der Desinfektion nicht mehr.
        vehicle.status_note = ""
    vehicle.save(update_fields=["tactical_status", "status_note", "updated_at"])
    audit(
        request.user,
        station,
        "fleet.status_changed",
        vehicle,
        {
            "fields": ["tactical_status"],
            "from": previous,
            "to": new_status,
        },
    )
    if new_status == Vehicle.TacticalStatus.READY:
        vehicle.matching_assets().exclude(status=StationAsset.Status.READY).update(status=StationAsset.Status.READY)
    if previous == Vehicle.TacticalStatus.DISINFECTION and new_status != previous:
        from .crew_notifications import mark_vehicle_notifications_read

        mark_vehicle_notifications_read(vehicle)

    messages.success(
        request,
        _("%(vehicle)s steht jetzt auf „%(status)s“.")
        % {
            "vehicle": vehicle.call_sign,
            "status": vehicle.get_tactical_status_display(),
        },
    )
    if new_status == Vehicle.TacticalStatus.LIMITED:
        # Den Grund hält der Mangel fest, nicht eine Freitext-Bemerkung am Zustand.
        messages.info(request, _("Bitte den Grund der Einschränkung als Mangel melden."))
        return redirect(reverse("fleet_vehicle_detail", args=[vehicle.slug]) + "#fleet-defect")
    return redirect("fleet_vehicle_detail", slug=vehicle.slug)


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_POST
@vehicle_must_be_active
def vehicle_disinfection_create(request, slug: str):
    """Desinfektionsprotokoll mit Stufe erfassen und ggf. Sperrtimer starten."""
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)

    ensure_default_levels(station)
    form = DisinfectionProtocolForm(
        request.POST,
        station=station,
        auto_id="disinfection_%s",
        allow_backfill=can_backfill(request.user),
    )
    if not form.is_valid():
        # Eingaben bleiben erhalten; Fehler stehen am jeweiligen Feld.
        messages.error(request, _("Desinfektionsprotokoll nicht gespeichert. Bitte die markierten Angaben prüfen."))
        return render(
            request,
            "core/fleet_vehicle_detail.html",
            _detail_context(request, vehicle, disinfection_form=form),
        )

    protocol = form.save(commit=False)
    protocol.station = station
    protocol.vehicle = vehicle
    protocol.performed_by = request.user
    protocol.save()

    if protocol.is_paper_backfill:
        # Nur Häkchen und Ereigniszeit, nie Stufe oder Einwirkzeit (Entscheidung D2).
        audit(
            request.user,
            station,
            "fleet.disinfection_backfilled",
            vehicle,
            {
                "disinfection_id": protocol.pk,
                **backfill_audit_metadata(protocol),
            },
        )
        if vehicle.is_disinfection_locked and vehicle.disinfection_locked_until == protocol.lock_until:
            messages.warning(
                request,
                _("Desinfektion erfasst: %(vehicle)s ist bis %(time)s Uhr gesperrt (Einwirkzeit).")
                % {
                    "vehicle": vehicle.call_sign,
                    "time": timezone.localtime(vehicle.disinfection_locked_until).strftime("%H:%M"),
                },
            )
        else:
            messages.success(
                request,
                _("Nachtrag vom Papierbogen gespeichert (Ereignis %(time)s).")
                % {
                    "time": timezone.localtime(protocol.occurred_at).strftime("%d.%m.%Y %H:%M"),
                },
            )
    elif protocol.lock_timer_applied and protocol.exposure_minutes > 0:
        messages.warning(
            request,
            _("Desinfektion erfasst: %(vehicle)s ist bis %(time)s Uhr gesperrt (Einwirkzeit).")
            % {
                "vehicle": vehicle.call_sign,
                "time": timezone.localtime(vehicle.disinfection_locked_until).strftime("%H:%M"),
            },
        )
    else:
        messages.success(request, _("Desinfektion für %(vehicle)s erfasst.") % {"vehicle": vehicle.call_sign})

    return redirect("fleet_vehicle_detail", slug=vehicle.slug)


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_POST
@vehicle_must_be_active
def vehicle_handover_create(request, slug: str):
    """Fahrzeugübernahme erfassen; jede Angabe ist aktiv gewählt."""
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)

    form = VehicleHandoverForm(
        request.POST,
        auto_id="handover_%s",
        vehicle=vehicle,
        allow_backfill=can_backfill(request.user),
    )
    if not form.is_valid():
        # Eingaben bleiben erhalten; Fehler stehen am jeweiligen Feld.
        messages.error(request, _("Schichtübernahme nicht gespeichert. Bitte die markierten Angaben prüfen."))
        return render(request, "core/fleet_vehicle_detail.html", _detail_context(request, vehicle, handover_form=form))

    handover = form.save(commit=False)
    handover.station = station
    handover.vehicle = vehicle
    handover.crew_member = request.user
    handover.save()

    # Automatische Warnung bei kritischem Sauerstoff- oder Kraftstoffstand
    # (nicht bei einem Nachtrag: Der Stand vom Papierbogen ist Vergangenheit).
    warnings = []
    if handover.is_paper_backfill:
        audit(
            request.user,
            station,
            "fleet.vehicle_handover_backfilled",
            vehicle,
            {
                "vehicle_handover_id": handover.pk,
                **backfill_audit_metadata(handover),
            },
        )
    else:
        if handover.o2_pressure_bar < 100:
            warnings.append(_("Sauerstoffvorrat niedrig (%(bar)s bar).") % {"bar": handover.o2_pressure_bar})
        if handover.fuel_percent < 30:
            warnings.append(_("Kraftstoffstand niedrig (%(percent)s %%).") % {"percent": handover.fuel_percent})

    failed = handover.failed_checkpoints
    if failed:
        # „Nein“ heißt: Mangel melden. Das Formular dazu ist vorausgefüllt.
        notice = _("Übernahme gespeichert. Mit „Nein“ beantwortet: %(points)s. Bitte jetzt den Mangel melden.") % {
            "points": ", ".join(handover.failed_checkpoint_labels),
        }
        messages.warning(request, " ".join([notice, *warnings]))
        url = reverse("fleet_vehicle_detail", args=[vehicle.slug])
        return redirect(f"{url}?{urlencode({'mangel': ','.join(failed)})}#fleet-defect")

    if handover.is_paper_backfill:
        messages.success(
            request,
            _("Nachtrag vom Papierbogen gespeichert (Ereignis %(time)s).")
            % {
                "time": timezone.localtime(handover.occurred_at).strftime("%d.%m.%Y %H:%M"),
            },
        )
    elif warnings:
        messages.warning(request, " ".join([_("Schichtübernahme gespeichert. Bitte beachten:"), *warnings]))
    else:
        messages.success(request, _("Schichtübernahme für %(vehicle)s bestätigt.") % {"vehicle": vehicle.call_sign})

    return redirect("fleet_vehicle_detail", slug=vehicle.slug)


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_POST
@vehicle_must_be_active
def vehicle_defect_report(request, slug: str):
    """Fahrzeugmangel melden und Fahrzeug auf Werkstatt setzen."""
    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)

    title = request.POST.get("title", "").strip() or _("Mangel an %(vehicle)s") % {"vehicle": vehicle.call_sign}
    description = request.POST.get("description", "").strip()
    priority = request.POST.get("priority", Defect.Priority.IMPORTANT)

    defect = Defect.objects.create(
        station=station,
        title=title[:160],
        description=f"Fahrzeug: {vehicle.call_sign} ({vehicle.license_plate})\nkm-Stand: {vehicle.current_mileage}\n\n{description}".strip(),
        asset_ref=f"{vehicle.call_sign} ({vehicle.license_plate})",
        vehicle=vehicle,
        priority=priority,
        status=Defect.Status.OPEN,
        category=Defect.Category.VEHICLE,
        created_by=request.user,
    )
    DefectEvent.objects.create(  # type: ignore[misc]  # DefectEvent.__init__ nimmt note entgegen
        defect=defect,
        station=station,
        actor=request.user,
        kind=DefectEvent.Kind.CREATED,
        note=defect.title,
    )
    audit(request.user, station, "defect.created", defect, {"via": "fleet"})

    if priority == Defect.Priority.URGENT:
        if not vehicle.is_disinfection_locked:
            previous_status = vehicle.tactical_status
            vehicle.tactical_status = Vehicle.TacticalStatus.WORKSHOP
            # Gespeichert in der Wachensprache (wie die Desinfektionsbemerkung).
            with translation.override(settings.LANGUAGE_CODE):
                vehicle.status_note = (
                    gettext("Dringender Mangel #%(id)s: %(title)s") % {"id": defect.id, "title": title}
                )[:255]
            vehicle.save(update_fields=["tactical_status", "status_note", "updated_at"])
            vehicle.matching_assets().exclude(status=StationAsset.Status.WORKSHOP).update(
                status=StationAsset.Status.WORKSHOP
            )
            audit(
                request.user,
                station,
                "fleet.status_changed",
                vehicle,
                {
                    "fields": ["tactical_status"],
                    "from": previous_status,
                    "to": Vehicle.TacticalStatus.WORKSHOP,
                },
            )
            messages.warning(
                request,
                _("Mangel #%(id)s erfasst. %(vehicle)s steht jetzt auf „Werkstatt“.")
                % {
                    "id": defect.id,
                    "vehicle": vehicle.call_sign,
                },
            )
        else:
            messages.warning(
                request,
                _("Mangel #%(id)s erfasst. %(vehicle)s bleibt in Desinfektion.")
                % {
                    "id": defect.id,
                    "vehicle": vehicle.call_sign,
                },
            )
    else:
        messages.success(request, _("Mangel #%(id)s erfasst.") % {"id": defect.id})

    return redirect("fleet_vehicle_detail", slug=vehicle.slug)


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_GET
def vehicle_qr(request, slug: str):
    """Wetterfester QR-Code für Fahrzeugtür / Sonnenblende als PNG."""
    import qrcode

    station = request.membership.station
    vehicle = get_object_or_404(Vehicle, station=station, slug=slug)

    target_url = public_url(request, reverse("fleet_vehicle_detail", args=[vehicle.slug]))
    image = qrcode.make(target_url)

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    response = HttpResponse(buffer.getvalue(), content_type="image/png")
    response["Cache-Control"] = "public, max-age=86400"
    return response


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
@require_GET
def export_fleet_csv(request):
    """Export der Flotte mit Fristen und Füllständen als CSV."""
    station = request.membership.station
    vehicles = Vehicle.objects.filter(station=station).order_by("call_sign")

    response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="Fuhrpark_{station.slug}_{timezone.localdate().isoformat()}.csv"'
    )

    writer = safe_csv_writer(response, delimiter=";")
    writer.writerow(
        [
            "Funkrufname (OPTA)",
            "Kennzeichen",
            "Typ",
            "Fahrgestell",
            "Kofferaufbau",
            "Fahrzeugzustand",
            "Kilometerstand",
            "Tank (%)",
            "AdBlue (%)",
            "O2 Druck (bar)",
            "Nächste HU (§ 29)",
            "Nächste UVV (DGUV 70)",
            "Tragentisch 10g",
            "Letzte Desinfektion",
            "In Betrieb",
        ]
    )

    for v in vehicles:
        writer.writerow(
            [
                v.call_sign,
                v.license_plate,
                v.get_vehicle_type_display(),
                v.chassis_manufacturer,
                v.body_manufacturer,
                v.get_tactical_status_display(),
                v.current_mileage,
                v.fuel_level_percent,
                v.adblue_level_percent,
                v.o2_pressure_bar,
                v.next_hu_date.isoformat() if v.next_hu_date else "",
                v.next_uvv_date.isoformat() if v.next_uvv_date else "",
                v.next_stretcher_service_date.isoformat() if v.next_stretcher_service_date else "",
                timezone.localtime(v.last_disinfection).strftime("%d.%m.%Y %H:%M") if v.last_disinfection else "",
                "Ja" if v.is_active else "Nein",
            ]
        )

    return response


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
def disinfection_levels_manage(request):
    """Übersicht der Desinfektionsstufen im Desinfektionsplan der Wache."""
    station = request.membership.station
    if not can_confirm_disinfection(request.membership):
        raise PermissionDenied

    ensure_default_disinfectant(station)
    ensure_default_levels(station)

    if request.method == "POST":
        level_id = request.POST.get("level_id")
        level = get_object_or_404(DisinfectionLevel, station=station, pk=level_id)
        form = DisinfectionLevelRuleForm(request.POST, instance=level, station=station)
        if form.is_valid():
            level = form.save(commit=False)
            level.rule_confirmed_at = timezone.now()
            level.rule_confirmed_by = request.user
            level.save()
            audit(
                request.user,
                station,
                "fleet.disinfection_level_confirmed",
                level,
                {
                    "level": level.name,
                    "disinfectant": level.disinfectant.name if level.disinfectant else "",
                    "release_rule": level.release_rule,
                    "exposure_minutes": level.exposure_minutes,
                },
            )
            messages.success(request, _("Desinfektionsstufe „%(name)s“ wurde bestätigt.") % {"name": level.name})
            return redirect("fleet_disinfection_levels_manage")
        else:
            messages.error(
                request, _("Die Desinfektionsstufe konnte nicht bestätigt werden. Bitte die Angaben prüfen.")
            )

    levels = (
        DisinfectionLevel.objects.filter(station=station)
        .select_related("disinfectant", "rule_confirmed_by")
        .order_by("id")
    )

    return render(
        request,
        "core/fleet_disinfection_levels.html",
        {
            "levels": levels,
            "can_confirm_disinfection": True,
        },
    )


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("fleet_enabled")
def disinfection_level_confirm(request, pk: int):
    """Regel einer Desinfektionsstufe bearbeiten und bestätigen."""
    station = request.membership.station
    if not can_confirm_disinfection(request.membership):
        raise PermissionDenied

    level = get_object_or_404(DisinfectionLevel, station=station, pk=pk)

    if request.method == "POST":
        form = DisinfectionLevelRuleForm(request.POST, instance=level, station=station)
        if form.is_valid():
            level = form.save(commit=False)
            level.rule_confirmed_at = timezone.now()
            level.rule_confirmed_by = request.user
            level.save()
            audit(
                request.user,
                station,
                "fleet.disinfection_level_confirmed",
                level,
                {
                    "level": level.name,
                    "disinfectant": level.disinfectant.name if level.disinfectant else "",
                    "release_rule": level.release_rule,
                    "exposure_minutes": level.exposure_minutes,
                },
            )
            messages.success(request, _("Desinfektionsstufe „%(name)s“ wurde bestätigt.") % {"name": level.name})
            return redirect("fleet_disinfection_levels_manage")
        else:
            messages.error(request, _("Bitte die markierten Angaben prüfen."))
    else:
        form = DisinfectionLevelRuleForm(instance=level, station=station)

    return render(
        request,
        "core/fleet_disinfection_level_confirm.html",
        {
            "level": level,
            "form": form,
            "can_confirm_disinfection": True,
        },
    )
