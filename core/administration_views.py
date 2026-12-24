"""Seiten „Verwaltung“ und „Wer darf was“ (nur lesend)."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .access import membership_required
from .administration import (
    AREAS,
    GROUPS,
    RIGHTS,
    ROLE_ORDER,
    Entry,
    active_functions,
    gained_by_function,
    has_administration,
    holders,
    person,
    visible_entries,
)
from .administration_state import Facts, Setup, State, attention_items, entry_state, setup_steps
from .models import Membership

# Ab so vielen Zeilen hilft eine Suche mehr, als sie Platz kostet.
SEARCH_FROM = 10
# Funktionen, die Erinnerungen geben, aber keine zusätzlichen Rechte.
REMINDER_FUNCTIONS = ("is_mpg_lead", "is_material_lead", "is_fleet_lead")


def _row(entry: Entry, facts: Facts) -> dict:
    switched_off = entry.switch is not None and not entry.switch()
    state = State(_("Auf dem Server ausgeschaltet"), "neutral") if switched_off else None
    # Der Zustand des Servers ist in der Demo nicht sichtbar.
    if state is None and (facts.server_visible or not entry.server_wide):
        state = entry_state(entry, facts)
    return {
        "key": entry.key,
        "title": entry.title,
        "text": entry.text,
        "url": "" if switched_off or entry.status_only else entry.url,
        "server_wide": entry.server_wide,
        "switched_off": switched_off,
        "state": state,
    }


@require_GET
@never_cache
@membership_required()
def administration(request):
    membership = request.membership
    if not has_administration(membership):
        raise PermissionDenied
    entries = visible_entries(request)
    facts = Facts(membership, entries)
    groups = []
    for key, title in GROUPS:
        rows = [_row(entry, facts) for entry in entries if entry.group == key]
        if rows:
            groups.append({"key": key, "title": title, "rows": rows})
    functions = active_functions(membership)
    return render(
        request,
        "core/administration.html",
        {
            "groups": groups,
            "attention": attention_items(facts),
            # In der Demo gibt es nichts einzurichten (Serverzustand unsichtbar).
            "setup": Setup(setup_steps(facts)) if facts.server_visible else None,
            "setup_all": request.GET.get("einrichtung") == "alle",
            "show_search": len(entries) >= SEARCH_FROM,
            "reminders_only": membership.role in {Membership.Role.MEMBER, Membership.Role.CASHIER}
            and bool(functions)
            and all(field in REMINDER_FUNCTIONS for field in functions),
            # Der Serverzustand steht hier schon unter „Jetzt wichtig“.
            "host_health_banner": None,
        },
    )


@require_GET
@never_cache
@membership_required({Membership.Role.ADMIN})
def administration_roles(request):
    """Rechteübersicht, gefiltert nach Rolle und Funktion (?rolle=…&funktion=…)."""
    station = request.membership.station
    functions = {code: (field, label) for code, field, label in Membership.FUNCTIONS}
    role = request.GET.get("rolle", "")
    role = role if role in Membership.Role.values else ""
    function = request.GET.get("funktion", "")
    function = function if function in functions else ""

    rights = RIGHTS
    if role or function:
        subject = person(role or Membership.Role.MEMBER, functions[function][0] if function else "")
        rights = tuple(right for right in RIGHTS if right.allows(subject))
    areas = []
    for key, title in AREAS:
        rows = [
            {
                "label": right.label,
                "holders": holders(right),
                "module_off": bool(right.module) and not getattr(station, right.module),
            }
            for right in rights
            if right.area == key
        ]
        if rows:
            areas.append({"key": key, "title": title, "rows": rows})
    gained = gained_by_function(functions[function][0]) if function else []
    return render(
        request,
        "core/administration_roles.html",
        {
            "areas": areas,
            "roles": [(value.value, value.label) for value in ROLE_ORDER],
            "functions": [(code, label) for code, (_field, label) in functions.items()],
            "role": role,
            "function": function,
            "function_label": functions[function][1] if function else "",
            "function_gains": gained,
        },
    )
