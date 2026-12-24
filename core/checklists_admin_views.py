"""Verwaltung → Checklisten: Vorlagen anlegen und ändern (nur Master-Admin).

Es gibt kein Löschen einer Checkliste, nur „In Gebrauch“ abwählen: Läufe
hängen per PROTECT an ihr. Ein entfernter Prüfpunkt ändert alte Läufe nicht,
weil jeder Lauf eine Kopie des Prüfpunkts speichert (checklists_service).
"""

from __future__ import annotations

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods

from .access import membership_required, station_module_required
from .checklists_forms import EXTRA_ITEMS, MAX_ITEMS, ChecklistForm, ChecklistItemFormSet
from .models import Checklist, ChecklistDraft, Membership
from .services import audit, structure_changes

ITEMS_PREFIX = "items"
# Abstand der gespeicherten Reihenfolge, damit sich dazwischen einfügen lässt.
POSITION_STEP = 10


@membership_required({Membership.Role.ADMIN})
@station_module_required("checklists_enabled")
@require_GET
def administration_checklists(request):
    rows = (
        Checklist.objects.filter(station=request.membership.station)
        .annotate(item_total=Count("items"))
        .order_by("-is_active", "title", "pk")
    )
    return render(request, "core/administration_checklists.html", {"checklists": rows})


@membership_required({Membership.Role.ADMIN})
@station_module_required("checklists_enabled")
@require_http_methods(["GET", "POST"])
def administration_checklist_create(request):
    return _edit(request, Checklist(station=request.membership.station))


@membership_required({Membership.Role.ADMIN})
@station_module_required("checklists_enabled")
@require_http_methods(["GET", "POST"])
def administration_checklist_edit(request, pk):
    with transaction.atomic():
        checklist = get_object_or_404(Checklist.objects.select_for_update(), pk=pk, station=request.membership.station)
        return _edit(request, checklist)


def _more_rows(data):
    """„Weitere Punkte“: dieselben Eingaben mit zusätzlichen leeren Zeilen, ohne zu speichern."""
    data = data.copy()
    key = f"{ITEMS_PREFIX}-TOTAL_FORMS"
    try:
        total = int(data.get(key, ""))
    except ValueError:
        return data
    grown = max(total, min(total + EXTRA_ITEMS, MAX_ITEMS))
    data[key] = str(grown)
    for index in range(max(total, 0), min(grown, MAX_ITEMS)):
        # Neue Zeilen sehen aus wie die ersten: „Pflichtpunkt“ ist vorbelegt.
        data[f"{ITEMS_PREFIX}-{index}-is_required"] = "on"
    return data


def _edit(request, checklist):
    more = request.method == "POST" and request.POST.get("action") == "more"
    data = None
    if request.method == "POST":
        data = _more_rows(request.POST) if more else request.POST
    before = {name: getattr(checklist, name) for name in ChecklistForm.Meta.fields}
    form = ChecklistForm(data, instance=checklist)
    formset = ChecklistItemFormSet(data, instance=checklist, prefix=ITEMS_PREFIX)
    to_confirm = []
    # Beide Prüfungen laufen, damit alle Fehler auf einmal erscheinen.
    if data is not None and not more and all([form.is_valid(), formset.is_valid()]):
        removed = formset.removed()
        if removed and request.POST.get("confirm_remove") != "1":
            to_confirm = removed
        else:
            _save(request, checklist, form, formset, removed, before)
            return redirect("administration_checklists")
    return render(
        request,
        "core/administration_checklist_form.html",
        {
            "form": form,
            "formset": formset,
            "checklist": checklist,
            # „Weitere Punkte“ ist kein Speicherversuch: noch keine Fehler zeigen.
            "errors_hidden": more,
            "to_confirm": to_confirm,
        },
    )


@transaction.atomic
def _save(request, checklist, form, formset, removed, before) -> None:
    created = checklist.pk is None
    checklist = form.save()
    rows = formset.ordered_forms_to_save()
    added = changed = 0
    for index, row in enumerate(rows, start=1):
        item = row.instance
        position = index * POSITION_STEP
        is_new = item.pk is None
        # Reines Neunummerieren zählt nicht als geänderter Prüfpunkt.
        touched = is_new or bool(row.changed_data)
        if touched or row.initial.get("position") != position:
            item.checklist = checklist
            item.position = position
            item.save()
        added += is_new
        changed += touched and not is_new
    if removed:
        ids = [item.pk for item in removed]
        checklist.items.filter(pk__in=ids).delete()
        _forget_in_draft(checklist, ids)

    fields = list(form.changed_data)
    if added or changed or removed:
        fields.append("items")
    if created or fields:
        flags = ("is_active", "requires_personal_login")
        metadata = {"fields": fields, "items_added": added, "items_changed": changed, "items_removed": len(removed)}
        if not created:
            # Titel und Beschreibung sind Freitext und stehen nur als Feldname im Audit.
            metadata["changes"] = structure_changes(
                {name: before[name] for name in flags}, {name: getattr(checklist, name) for name in flags}
            )
        action = "checklist.template_created" if created else "checklist.template_updated"
        audit(request.user, checklist.station, action, checklist, metadata)
    messages.success(request, _("Checkliste gespeichert."))
    if checklist.is_active and not rows:
        messages.warning(request, _("Die Checkliste hat noch keinen Prüfpunkt. Bitte mindestens einen eintragen."))


def _forget_in_draft(checklist, ids) -> None:
    """Entfernte Prüfpunkte aus dem gemeinsamen Zwischenstand nehmen (kein Nachweis)."""
    keys = {str(pk) for pk in ids}
    for draft in ChecklistDraft.objects.select_for_update().filter(checklist=checklist, station=checklist.station):
        kept = {key: value for key, value in (draft.item_results or {}).items() if key not in keys}
        # update(): Die Frist des Zwischenstands zählt ab der letzten Eingabe der Besatzung.
        ChecklistDraft.objects.filter(pk=draft.pk).update(item_results=kept)
