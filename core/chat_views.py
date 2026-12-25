"""Wachenchat und Gruppen im Web, Ende-zu-Ende-verschlüsselt im Browser.

Der Server liefert Chiffrat und prüft Rechte wie die Token-API
(``core/chat_service.py``). Keine Seite und keine Antwort darf im
Seitencache bleiben, deshalb überall ``no-store``.
"""

from __future__ import annotations

import json
from functools import wraps

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as _noop
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import chat_service, chat_threads
from .access import CONTENT_ROLES, membership_required, station_module_required
from .messaging import public_keys_for_users, station_content_users
from .models import ChatMedia, ChatMessage, ChatReport, Membership
from .services import audit

MODERATORS = {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}


def _is_json(request) -> bool:
    return request.headers.get("Content-Type", "").startswith("application/json")


# --- Übersicht, Stand und Aktionen (docs/adr/0005-chat-schneller-und-bequemer.md) ---


def _json_view(view):
    """Adresse für chat.js und chat_list.js: gleiche Rechte und Fehler wie in der Token-API."""

    @wraps(view)
    def wrapped(request):
        try:
            data = view(request)
        except chat_service.ChatError as exc:
            return JsonResponse({"ok": False, "error": _(exc.message)}, status=exc.status)
        return JsonResponse({"ok": True, **(data or {})})

    return membership_required(CONTENT_ROLES)(station_module_required("chat_enabled")(never_cache(wrapped)))


def _find_thread(request, scope):
    return chat_threads.find_thread(scope, user=request.user, station=request.membership.station)


def _action(request):
    """JSON-Körper und die Angaben für ``chat_threads``."""
    try:
        body = json.loads(request.body.decode("utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError:
        body = None
    if not isinstance(body, dict):
        raise chat_service.ChatError(_noop("Ungültige Anfrage."), status=400)
    return body, {"user": request.user, "station": request.membership.station}


def _overview_rows(membership):
    """Übersicht der Token-API, dazu die Adresse der Seite."""
    names = {"private": "private_chat_thread", "group": "chat_group_thread"}
    rows = chat_threads.overview(membership)
    for row in rows:
        kind, _sep, pk = row["scope"].partition(":")
        if pk:
            row["url"] = reverse(names[kind], args=[pk])
        else:
            row["url"], row["title"] = reverse("chat"), _("Wachenchat")
    return rows


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_GET
def chat_list(request):
    return render(
        request,
        "core/chat_list.html",
        {
            "overview": _overview_rows(request.membership),
            "page_context": chat_service.page_context(request.membership),
        },
    )


@require_GET
@_json_view
def chat_overview(request):
    return {
        "context": chat_service.page_context(request.membership),
        "results": _overview_rows(request.membership),
    }


@require_GET
@_json_view
def chat_state(request):
    thread = _find_thread(request, request.GET.get("scope"))
    return {
        "context": chat_service.page_context(request.membership),
        "cursor": chat_threads.thread_cursor(request.membership.station, thread),
    }


@require_POST
@_json_view
def chat_read(request):
    body, who = _action(request)
    chat_threads.mark_read(body.get("message_id"), thread=_find_thread(request, body.get("scope")), **who)


@require_POST
@_json_view
def chat_delete(request):
    body, who = _action(request)
    chat_threads.delete_message(body.get("message_id"), thread=_find_thread(request, body.get("scope")), **who)


@require_POST
@_json_view
def chat_report(request):
    body, who = _action(request)
    chat_threads.report_message(body, thread=_find_thread(request, body.get("scope")), **who)


@require_POST
@_json_view
def chat_block(request):
    body, who = _action(request)
    chat_threads.set_block(body.get("user_id"), body.get("blocked"), **who)


# --- Wachenchat ---------------------------------------------------------------


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def chat(request):
    station = request.membership.station
    if request.method == "POST":
        if _is_json(request):
            return chat_service.send_response(request)
        # Ohne JavaScript käme Klartext an: verwerfen, nie speichern.
        if request.POST.get("body", "").strip():
            messages.error(
                request,
                _("Der Wachenchat ist Ende-zu-Ende-verschlüsselt. Senden geht nur mit JavaScript und Schlüssel."),
            )
            return redirect("chat")
    return render(
        request,
        "core/chat.html",
        {
            **chat_service.thread_context(public_keys_for_users(station_content_users(station)), request.membership),
            "can_moderate": request.membership.role in MODERATORS,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@require_GET
def chat_updates(request):
    members = public_keys_for_users(station_content_users(request.membership.station))
    return chat_service.updates_response(request, members, request.membership)


@membership_required(MODERATORS)
@station_module_required("chat_enabled")
@require_POST
def chat_hide(request, pk):
    message = get_object_or_404(ChatMessage, pk=pk, station=request.membership.station)
    if not message.is_hidden:
        with transaction.atomic():
            message.is_hidden = True
            message.save(update_fields=["is_hidden"])
            # Ausblenden löscht auch die Datei; die Nachricht selbst bleibt.
            ChatMedia.objects.filter(station_message=message).delete()
            audit(
                request.user,
                request.membership.station,
                "chat.message_hidden",
                message,
                {
                    "fields": ["is_hidden"],
                    "changes": {"is_hidden": {"from": False, "to": True}},
                },
            )
    if _is_json(request):
        return JsonResponse({"ok": True})
    messages.success(request, _("Nachricht wurde ausgeblendet."))
    return redirect("chat")


# --- Meldungen (Verwaltung) -----------------------------------------------------


@membership_required({Membership.Role.ADMIN})
@station_module_required("chat_enabled")
@never_cache
@require_GET
def administration_chat_reports(request):
    """Gemeldete Nachrichten der eigenen Wache, offene zuerst. Den Wortlaut sehen nur Master-Admins."""
    reports = (
        ChatReport.objects.filter(station=request.membership.station)
        .select_related("reporter", "reported", "handled_by")
        .order_by(F("handled_at").desc(nulls_first=True), "-created_at", "-pk")
    )
    return render(
        request,
        "core/administration_chat_reports.html",
        {
            "page": Paginator(reports, 50).get_page(request.GET.get("seite")),
            "done_days": ChatReport.DONE_RETENTION_DAYS,
            "days": ChatReport.RETENTION_DAYS,
        },
    )


@membership_required({Membership.Role.ADMIN})
@station_module_required("chat_enabled")
@require_POST
def administration_chat_report_close(request, pk):
    report = get_object_or_404(ChatReport, pk=pk, station=request.membership.station)
    chat_threads.close_report(report, request.user)
    messages.success(request, _("Meldung ist erledigt."))
    return redirect("administration_chat_reports")


# --- Gruppen --------------------------------------------------------------------


def _own_group_or_404(request, pk):
    group = chat_service.own_group(pk, user=request.user, station=request.membership.station)
    if group is None:
        raise Http404
    return group


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def chat_groups(request):
    station = request.membership.station
    name, selected = "", []
    if request.method == "POST":
        name, selected = request.POST.get("name", ""), request.POST.getlist("member_ids")
        try:
            group = chat_service.create_group(request.membership, name=name, member_ids=selected)
        except chat_service.ChatError as exc:
            messages.error(request, _(exc.message))
        else:
            return redirect("chat_group_thread", pk=group.pk)
    return render(
        request,
        "core/chat_groups.html",
        {
            "groups": chat_service.own_groups(request.user, station),
            "people": public_keys_for_users(station_content_users(station).exclude(pk=request.user.pk)),
            "entered_name": name,
            "selected": selected,
            "name_max": chat_service.GROUP_NAME_MAX,
        },
        status=400 if request.method == "POST" else 200,
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def chat_group_thread(request, pk):
    group = _own_group_or_404(request, pk)
    if request.method == "POST":
        return chat_service.send_response(request, group=group)
    return render(
        request,
        "core/chat_group_thread.html",
        {
            **chat_service.thread_context(chat_service.group_member_keys(group), request.membership, group=group),
            "group": group,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@require_GET
def chat_group_updates(request, pk):
    group = _own_group_or_404(request, pk)
    return chat_service.updates_response(
        request, chat_service.group_member_keys(group), request.membership, group=group
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def chat_group_members(request, pk):
    group = _own_group_or_404(request, pk)
    if request.method == "POST":
        try:
            chat_service.change_group_members(
                group,
                request.membership,
                add=request.POST.getlist("add"),
                remove=request.POST.getlist("remove"),
            )
        except chat_service.ChatError as exc:
            messages.error(request, _(exc.message))
        else:
            if chat_service.own_group(group.pk, user=request.user, station=request.membership.station) is None:
                messages.success(request, _("Du bist nicht mehr in der Gruppe."))
                return redirect("chat_groups")
            messages.success(request, _("Mitglieder wurden geändert."))
        return redirect(reverse("chat_group_members", args=[group.pk]))
    members = chat_service.group_member_keys(group)
    member_ids = [item["user_id"] for item in members]
    others = station_content_users(request.membership.station).exclude(pk__in=member_ids)
    return render(
        request,
        "core/chat_group_members.html",
        {
            "group": group,
            "members": members,
            "is_manager": chat_service.is_group_manager(group, request.membership),
            "others": public_keys_for_users(others),
        },
    )
