"""Verwaltung → Lagerorte und Desinfektionsmittel (nur Master-Admin).

Beides lässt sich anlegen und ändern, aber nicht löschen: Am Lagerort hängen
Bestände, am Mittel Desinfektionsprotokolle. Die Seiten legen beim Öffnen
nichts an.
"""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods

from .access import membership_required, station_module_required
from .fleet_forms import DisinfectantForm
from .fleet_models import DisinfectantMaster
from .models import Membership, Station
from .services import audit, structure_changes
from .warehouse_forms import StorageLocationForm
from .warehouse_models import StorageLocation

ADMIN = {Membership.Role.ADMIN}


def _location_rows(station) -> list[dict]:
    """Lagerorte als Baum in Lesereihenfolge, jeweils mit den Namen darüber."""
    locations = list(StorageLocation.objects.filter(station=station).order_by("name", "pk"))
    children: dict[int | None, list[StorageLocation]] = {}
    for location in locations:
        children.setdefault(location.parent_id, []).append(location)
    rows: list[dict] = []
    seen: set[int] = set()

    def walk(parent_id, above):
        for location in children.get(parent_id, []):
            if location.pk in seen:
                continue
            seen.add(location.pk)
            rows.append({"location": location, "above": " → ".join(above)})
            walk(location.pk, [*above, location.name])

    walk(None, [])
    # Ein Kreis aus Altdaten hätte keinen Anfang; auch er muss sichtbar bleiben.
    rows.extend({"location": location, "above": ""} for location in locations if location.pk not in seen)
    return rows


@membership_required(ADMIN)
@station_module_required("warehouse_enabled")
@require_GET
def administration_locations(request):
    return render(request, "core/administration_locations.html", {"rows": _location_rows(request.membership.station)})


@membership_required(ADMIN)
@station_module_required("warehouse_enabled")
@require_http_methods(["GET", "POST"])
def administration_location_create(request):
    return _location_edit(request, StorageLocation(station=request.membership.station, kind=StorageLocation.Kind.OTHER))


@membership_required(ADMIN)
@station_module_required("warehouse_enabled")
@require_http_methods(["GET", "POST"])
def administration_location_edit(request, pk):
    return _location_edit(request, get_object_or_404(StorageLocation, pk=pk, station=request.membership.station))


def _location_edit(request, location):
    created = location.pk is None
    title = _("Lagerort anlegen") if created else _("Lagerort bearbeiten")
    return _edit(
        request,
        lambda: StorageLocationForm(request.POST or None, instance=location, station=request.membership.station),
        title=title,
        back=("administration_locations", _("Zurück zu den Lagerorten")),
        action="warehouse.location_created" if created else "warehouse.location_updated",
        flags=("kind", "is_cold_storage"),
        success=_("Lagerort gespeichert."),
    )


@membership_required(ADMIN)
@station_module_required("fleet_enabled")
@require_GET
def administration_disinfectants(request):
    rows = DisinfectantMaster.objects.filter(station=request.membership.station).order_by("-is_active", "name", "pk")
    return render(request, "core/administration_disinfectants.html", {"disinfectants": rows})


@membership_required(ADMIN)
@station_module_required("fleet_enabled")
@require_http_methods(["GET", "POST"])
def administration_disinfectant_create(request):
    return _disinfectant_edit(request, DisinfectantMaster(station=request.membership.station))


@membership_required(ADMIN)
@station_module_required("fleet_enabled")
@require_http_methods(["GET", "POST"])
def administration_disinfectant_edit(request, pk):
    return _disinfectant_edit(request, get_object_or_404(DisinfectantMaster, pk=pk, station=request.membership.station))


def _disinfectant_edit(request, agent):
    created = agent.pk is None
    return _edit(
        request,
        lambda: DisinfectantForm(request.POST or None, instance=agent),
        title=_("Desinfektionsmittel anlegen") if created else _("Desinfektionsmittel bearbeiten"),
        back=("administration_disinfectants", _("Zurück zu den Desinfektionsmitteln")),
        action="fleet.disinfectant_created" if created else "fleet.disinfectant_updated",
        flags=("default_exposure_minutes", "is_vah_listed", "is_active"),
        success=_("Desinfektionsmittel gespeichert."),
    )


def _edit(request, build_form, *, title, back, action, flags, success):
    station = request.membership.station
    with transaction.atomic():
        if request.method == "POST":
            # Eine Änderung nach der anderen: Zwei gleichzeitige könnten sonst das
            # letzte Mittel abwählen oder zwei Lagerorte ineinander legen.
            Station.objects.select_for_update().get(pk=station.pk)
        form = build_form()
        if request.method == "POST" and form.is_valid():
            saved = form.save()
            if form.changed_data or action.endswith("_created"):
                # Namen und Beschreibungen sind Freitext: nur der Feldname kommt ins Audit.
                changed = [name for name in flags if name in form.changed_data]
                metadata: dict = {"fields": list(form.changed_data)}
                if action.endswith("_updated"):
                    metadata["changes"] = structure_changes(
                        {name: form.initial.get(name) for name in changed},
                        {name: getattr(saved, name) for name in changed},
                    )
                audit(request.user, station, action, saved, metadata)
            messages.success(request, success)
            return redirect(back[0])
    return render(
        request,
        "core/administration_item_form.html",
        {"form": form, "title": title, "back_url": reverse(back[0]), "back_label": back[1]},
    )
