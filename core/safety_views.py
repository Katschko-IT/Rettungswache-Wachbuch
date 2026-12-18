"""Views für Arbeitssicherheit: Modulseite und Platzhalter für die Unterweisungen."""
from __future__ import annotations

from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from .access import CONTENT_ROLES, membership_required, station_module_required
from .safety_models import can_manage, open_counts, own_open


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("safety_enabled")
@require_GET
def safety_dashboard(request):
    """Modulseite: ein Unterpunkt je Kachel, nur eingeschaltete Unterpunkte."""
    station = request.membership.station
    today = timezone.localdate()
    trainings = None
    if station.safety_trainings_enabled:
        trainings = {"own_open": len(own_open(station, request.user, today)), "station_open": None}
        if can_manage(request.membership):
            trainings["station_open"] = sum(opened for opened, _total in open_counts(station, today).values())
    return render(request, "core/safety_dashboard.html", {"trainings": trainings})


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("safety_enabled")
@require_GET
def safety_trainings(request):
    """Platzhalter bis zur Ansicht der Unterweisungen (Task 3)."""
    raise Http404
