import json
import logging
from datetime import date, timedelta
from urllib.parse import quote, urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, connection, transaction
from django.db.models import Case, IntegerField, OuterRef, Prefetch, Subquery, Value, When
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .access import (
    CONTENT_ROLES,
    get_membership,
    membership_required,
    pending_registrations_for_station,
    station_module_required,
    users_awaiting_station_access,
)
from .account_service import login_two_factor_hint, personal_account_only
from .account_views import _ics_escape
from .api.wachalltag import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS_PER_HANDOVER,
)
from .attachments import read_upload, read_uploads
from .checklists_views import checklist_complete, checklists  # noqa: F401 (urls nutzen views.*)
from .errors import (
    ERROR_CODE_FORBIDDEN,
    ERROR_CODE_NOT_FOUND,
    ERROR_CODE_RATE_LIMIT,
    ERROR_CODE_SERVER_ERROR,
    ERROR_CODE_VALIDATION,
    RESPONSE_CORRELATION_HEADER,
    correlation_id_for_request,
    is_api_request,
    json_error,
    label_for_code,
    log_exception,
)
from .form_once import once_per_form
from .forms import (
    BirthdayForm,
    CalendarEventForm,
    HandoverEditForm,
    HandoverForm,
    HandoverResponseForm,
    HandoverStatusForm,
    MasterAdminCreateUserForm,
    MembershipAssignmentForm,
    MembershipEditForm,
    PinboardNoteForm,
    StationSettingsForm,
    StationTaskForm,
    TaskDayStartForm,
    TotpConfirmForm,
)
from .mfa import (
    confirm_device,
    mfa_enabled,
    mfa_required,
    pending_device,
    provisioning_uri,
    totp_plaintext,
)
from .models import (
    AuditEvent,
    BirthdayPreference,
    CalendarEvent,
    FeedItem,
    FeedSource,
    HandoverAttachment,
    HandoverEntry,
    Membership,
    PinboardAttachment,
    PinboardNote,
    Station,
    StationTask,
    TotpDevice,
    WebAuthnCredential,
)
from .password_reset_views import reset_panel
from .services import (
    OwnHandoverError,
    acknowledge_handover,
    archive_pinboard_note,
    audit,
    change_handover_status,
    clear_birthday_on_exit,
    create_handover,
    create_pinboard_note,
    respond_to_handover,
    revoke_api_tokens_for_user,
    set_pinboard_pin,
    structure_changes,
    update_handover_content,
    update_pinboard_note,
)
from .task_board import (
    TaskDayError,
    day_board,
    ensure_default_station_tasks,
    month_board,
    parse_task_date,
    task_day,
    toggle_task_completion,
    week_board,
)
from .wachalltag_models import ChecklistSchedule, Defect, HandoverAck, HandoverResponse, InventoryItem, StationAsset
from .waste_sync import store_station_waste

logger = logging.getLogger(__name__)


def _health_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()


def _health_cache() -> None:
    # Mit Redis hängen Sitzungen, Rate-Limits und der Demo-Start am Cache; ohne
    # Redis ist er prozesslokal und die Prüfung gelingt immer.
    cache.set("healthz", "ok", timeout=30)
    if cache.get("healthz") != "ok":
        raise RuntimeError("Cache liefert den geschriebenen Wert nicht zurück")


def healthz(request: HttpRequest) -> JsonResponse:
    """Lebenszeichen für Docker, Caddy und wachwerk-health: Datenbank und Cache."""
    checks = {}
    for name, check in (("database", _health_database), ("cache", _health_cache)):
        try:
            check()
            checks[name] = "ok"
        except Exception as exc:
            logger.warning("healthz: %s nicht erreichbar (%s)", name, type(exc).__name__)
            checks[name] = "error"
    healthy = all(value == "ok" for value in checks.values())
    if not healthy:
        # Der Healthcheck fragt alle 15 Sekunden: kein Fehlerereignis je Abfrage.
        request._error_event_recorded = True  # type: ignore[attr-defined]  # dynamisches Flag für core/diagnostics.py
    return JsonResponse(
        {"status": "ok" if healthy else "error", "version": settings.APP_VERSION, "checks": checks},
        status=200 if healthy else 503,
    )


def _render_error(request: HttpRequest, *, status: int, code: str, template_name: str) -> HttpResponse:
    """Rendert eine Fehlerseite oder liefert JSON fuer API-Anfragen."""
    if is_api_request(request):
        return json_error(request, code, status=status)
    correlation_id = correlation_id_for_request(request)
    context = {
        "status_code": status,
        "error_code": code,
        "correlation_id": correlation_id,
        "error_label": label_for_code(code),
    }
    response = render(request, template_name, context, status=status)
    response[RESPONSE_CORRELATION_HEADER] = correlation_id
    return response


def bad_request(request, exception=None):
    return _render_error(
        request,
        status=400,
        code=ERROR_CODE_VALIDATION,
        template_name="errors/400.html",
    )


def permission_denied(request, exception=None):
    return _render_error(
        request,
        status=403,
        code=ERROR_CODE_FORBIDDEN,
        template_name="errors/403.html",
    )


def csrf_failure(request, reason=""):
    """Abgelaufenes Formular (CSRF): eigene Seite statt Djangos Rohtext."""
    if is_api_request(request):
        return json_error(request, ERROR_CODE_FORBIDDEN, status=403)
    back = request.META.get("HTTP_REFERER", "")
    if not url_has_allowed_host_and_scheme(back, {request.get_host()}, require_https=request.is_secure()):
        back = reverse("landing")
    correlation_id = correlation_id_for_request(request)
    response = render(
        request,
        "errors/403_csrf.html",
        {
            "status_code": 403,
            "error_code": ERROR_CODE_FORBIDDEN,
            "correlation_id": correlation_id,
            "error_label": _("Seite veraltet"),
            "back_url": back,
        },
        status=403,
    )
    response[RESPONSE_CORRELATION_HEADER] = correlation_id
    return response


def page_not_found(request, exception=None):
    return _render_error(
        request,
        status=404,
        code=ERROR_CODE_NOT_FOUND,
        template_name="errors/404.html",
    )


def rate_limited(request, exception=None):
    return _render_error(
        request,
        status=429,
        code=ERROR_CODE_RATE_LIMIT,
        template_name="errors/429.html",
    )


def server_error(request):
    correlation_id = log_exception(request, message="handler500")
    if is_api_request(request):
        return json_error(request, ERROR_CODE_SERVER_ERROR, status=500)
    response = render(
        request,
        "errors/500.html",
        {
            "status_code": 500,
            "error_code": ERROR_CODE_SERVER_ERROR,
            "correlation_id": correlation_id,
            "error_label": label_for_code(ERROR_CODE_SERVER_ERROR),
        },
        status=500,
    )
    response[RESPONSE_CORRELATION_HEADER] = correlation_id
    return response


def _static_url(path):
    return staticfiles_storage.url(path)


@require_GET
def web_manifest(request):
    icons = [
        {
            "src": _static_url("core/icons/icon-192.png"),
            "sizes": "192x192",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": _static_url("core/icons/icon-512.png"),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "any",
        },
        {
            "src": _static_url("core/icons/icon-maskable-512.png"),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "maskable",
        },
    ]
    shortcut_icon = [{"src": _static_url("core/icons/icon-192.png"), "sizes": "192x192"}]
    shortcuts = [
        {"name": "Übersicht", "url": reverse("dashboard"), "icons": shortcut_icon},
        {"name": "Übergaben", "url": reverse("handover_list"), "icons": shortcut_icon},
        {"name": "Tagesaufgaben", "url": reverse("tasks_today"), "icons": shortcut_icon},
    ]
    payload = {
        "name": settings.APP_NAME,
        "short_name": settings.APP_NAME,
        "description": "Mobiles Wachbuch für die interne Organisation einer Rettungswache.",
        "lang": "de",
        "start_url": reverse("dashboard"),
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        # Unterlage und Blatt des Tag-Themas (core/static/core/tokens.css).
        "background_color": "#e9eee8",
        "theme_color": "#ffffff",
        "icons": icons,
        "shortcuts": shortcuts,
        "categories": ["productivity", "utilities"],
    }
    return JsonResponse(payload)


@require_GET
@never_cache
def service_worker(request):
    shell_assets = [
        _static_url("core/app.css"),
        _static_url("core/accessibility.css"),
        _static_url("core/demo.css"),
        _static_url("core/public.css"),
        _static_url("core/app.js"),
        _static_url("core/fonts.css"),
        _static_url("core/tokens.css"),
        _static_url("core/modules.css"),
        _static_url("core/ui.js"),
        _static_url("core/boundary_guard.js"),
        _static_url("core/icons.svg"),
        _static_url("core/fonts/atkinson-hyperlegible-next-latin-400-normal.woff2"),
        _static_url("core/fonts/atkinson-hyperlegible-next-latin-600-normal.woff2"),
        _static_url("core/fonts/atkinson-hyperlegible-next-latin-700-normal.woff2"),
        _static_url("core/icons/icon-192.png"),
        _static_url("core/icons/icon-512.png"),
    ]
    response = render(
        request,
        "core/service_worker.js",
        {
            "sw_version": settings.APP_VERSION,
            "offline_url": reverse("offline"),
            "shell_assets": json.dumps(shell_assets),
        },
        content_type="application/javascript; charset=utf-8",
    )
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    # Der Browser holt diese Datei neben jedem Seitenaufruf. Wechselt gerade die Sitzung
    # (Rollenwechsel in der Demo, neues Passwort), kommt sie mit dem alten Cookie; Django
    # würde dann das neue Sitzungs-Cookie löschen. Ohne Sitzung fasst es das Cookie nicht an.
    del request.session
    return response


@require_GET
def privacy_notice(request):
    session_cookie_age = int(getattr(settings, "SESSION_COOKIE_AGE", 1209600))
    csrf_cookie_age = int(getattr(settings, "CSRF_COOKIE_AGE", 31449600))

    from .data_flows import get_data_flows

    flows = get_data_flows()
    active_flows = [flow for flow in flows if flow.is_active]
    disabled_flows = [flow for flow in flows if not flow.is_active]

    return render(
        request,
        "core/privacy.html",
        {
            "data_flows": flows,
            "active_data_flows": active_flows,
            "disabled_data_flows": disabled_flows,
            "has_active_data_flows": bool(active_flows),
            "session_cookie": getattr(settings, "SESSION_COOKIE_NAME", "sessionid"),
            "session_cookie_name": getattr(settings, "SESSION_COOKIE_NAME", "sessionid"),
            "session_cookie_secure": bool(getattr(settings, "SESSION_COOKIE_SECURE", False)),
            "session_cookie_httponly": bool(getattr(settings, "SESSION_COOKIE_HTTPONLY", True)),
            "session_cookie_samesite": getattr(settings, "SESSION_COOKIE_SAMESITE", "Lax")
            or "nicht gesetzt (Browserstandard)",
            "session_cookie_age": session_cookie_age,
            "session_exact_hours": session_cookie_age // 3600
            if session_cookie_age and session_cookie_age % 3600 == 0
            else None,
            "session_expire_at_browser_close": bool(getattr(settings, "SESSION_EXPIRE_AT_BROWSER_CLOSE", False)),
            "csrf_use_sessions": bool(getattr(settings, "CSRF_USE_SESSIONS", False)),
            "csrf_cookie": getattr(settings, "CSRF_COOKIE_NAME", "csrftoken"),
            "csrf_cookie_name": getattr(settings, "CSRF_COOKIE_NAME", "csrftoken"),
            "csrf_cookie_secure": bool(getattr(settings, "CSRF_COOKIE_SECURE", False)),
            "csrf_cookie_httponly": bool(getattr(settings, "CSRF_COOKIE_HTTPONLY", False)),
            "csrf_cookie_samesite": getattr(settings, "CSRF_COOKIE_SAMESITE", "Lax")
            or "nicht gesetzt (Browserstandard)",
            "csrf_cookie_age": csrf_cookie_age,
            "csrf_exact_days": csrf_cookie_age // 86400 if csrf_cookie_age and csrf_cookie_age % 86400 == 0 else None,
        },
    )


@require_GET
def legal_notice(request):
    """Impressum (§ 5 DDG) aus den Betreiberangaben des Einrichtungsassistenten."""
    from .site_profile import SiteProfile

    return render(request, "core/impressum.html", {"profile": SiteProfile.current()})


@require_GET
def offline(request):
    return render(request, "core/offline.html")


@require_POST
def demo_login(request):
    from .demo import demo_mode_enabled

    if not demo_mode_enabled():
        raise Http404
    from .demo_sandbox import sandbox_enabled, start_demo

    if sandbox_enabled():
        return start_demo(request)
    user = User.objects.filter(username="demo-admin", is_active=True).first()
    if user is None:
        raise Http404
    from django.contrib.auth import login

    user.backend = "django.contrib.auth.backends.ModelBackend"
    login(request, user)
    return redirect("dashboard")


def _ics_datetime(value):
    return timezone.localtime(value).strftime("%Y%m%dT%H%M%S")


@membership_required(CONTENT_ROLES)
@station_module_required("calendar_enabled")
@require_GET
def calendar_event_ics(request, pk):
    event = get_object_or_404(
        CalendarEvent,
        pk=pk,
        station=request.membership.station,
    )
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    uid = f"wachbuch-event-{event.pk}@rettungswache-wachbuch"
    description = _ics_escape(event.description or "")
    body = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Wachbuch//DE",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_ics_datetime(event.starts_at)}",
            f"DTEND:{_ics_datetime(event.ends_at)}",
            f"SUMMARY:{_ics_escape(event.title)}",
            f"DESCRIPTION:{description}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    filename = f"{slugify(event.title) or 'termin'}.ics"
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f"attachment; filename=\"{filename}\"; filename*=UTF-8''{quote(filename)}"
    return response


@require_GET
def landing(request):
    """Öffentliche Projektseite — Fachfunktionen erst nach Login und Mitgliedschaft."""
    if request.user.is_authenticated:
        membership = get_membership(request.user)
        if membership:
            if membership.role == Membership.Role.AUDITOR:
                return redirect("audit_log")
            return redirect("dashboard")
        return redirect("access")
    from .demo_sandbox import demo_notice
    from .demo_stats import active_for_landing
    from .setup_wizard import setup_pending

    return render(
        request,
        "core/landing.html",
        {
            "setup_pending": setup_pending(),
            "demo_notice": demo_notice(request),
            "demo_active": active_for_landing(),
        },
    )


@require_GET
def install_guide(request):
    """Öffentliche, leicht verständliche Installationsanleitung."""
    return render(request, "core/install_guide.html")


@require_GET
def vorfuehrung(request):
    """Öffentliche Vorführung ohne Fachdaten; bleibt auch nach Login erreichbar."""
    return render(request, "core/vorfuehrung.html")


@require_GET
def access(request):
    """Freigabehinweis für angemeldete Nutzer ohne aktive Mitgliedschaft."""
    if not request.user.is_authenticated:
        login_url = reverse("login")
        query = urlencode({"next": request.get_full_path()})
        return redirect(f"{login_url}?{query}")
    membership = get_membership(request.user)
    if membership:
        if membership.role == Membership.Role.AUDITOR:
            return redirect("audit_log")
        return redirect("dashboard")
    return render(request, "core/access.html")


DASHBOARD_PROFILES = {
    Station.Profile.RESCUE: {
        "eyebrow": _lazy("Rettungsdienst"),
        "handover_title": _lazy("Für die nächste Schicht"),
        "handover_link": _lazy("Alle Übergaben"),
        "asset_label": _lazy("Fahrzeuge/Geräte"),
        "task_label": _lazy("Wachaufgaben"),
        "cards": ("defects", "assets", "loans", "checklists", "tasks"),
    },
    Station.Profile.FIRE: {
        "eyebrow": _lazy("Feuerwehr"),
        "handover_title": _lazy("Für den nächsten Dienst"),
        "handover_link": _lazy("Alle Dienstübergaben"),
        "asset_label": _lazy("Einsatzmittel"),
        "task_label": _lazy("Wachdienst-Aufgaben"),
        "cards": ("defects", "assets", "checklists", "tasks"),
    },
    Station.Profile.POLICE: {
        "eyebrow": _lazy("Polizei"),
        "handover_title": _lazy("Für die nächste Dienstübergabe"),
        "handover_link": _lazy("Alle Dienstübergaben"),
        "asset_label": _lazy("Fahrzeuge/Geräte"),
        "task_label": _lazy("Dienststellen-Aufgaben"),
        "cards": ("defects", "assets", "loans", "checklists", "tasks"),
    },
    Station.Profile.GENERAL: {
        "eyebrow": _lazy("Organisationseinheit"),
        "handover_title": _lazy("Für die nächste Übergabe"),
        "handover_link": _lazy("Alle Übergaben"),
        "asset_label": _lazy("Geräte/Fahrzeuge"),
        "task_label": _lazy("Organisationsaufgaben"),
        "cards": ("defects", "assets", "loans", "checklists", "tasks"),
    },
}


def dashboard_profile(station):
    return DASHBOARD_PROFILES.get(station.organization_profile, DASHBOARD_PROFILES[Station.Profile.GENERAL])


@membership_required(CONTENT_ROLES)
def dashboard(request):
    station = request.membership.station
    now = timezone.now()
    active = prioritized_handovers(station)
    events = []
    if station.calendar_enabled:
        from .holidays import is_upcoming_agenda_item, station_agenda

        qs = (
            CalendarEvent.objects.filter(station=station, ends_at__gte=now)
            .select_related("created_by")
            .order_by("starts_at")
        )
        agenda = station_agenda(station, qs, past_days=0, future_days=400)
        events = [item for item in agenda if is_upcoming_agenda_item(item, now=now)][:5]
    task_progress = None
    if station.tasks_enabled:
        ensure_default_station_tasks(station)
        task_progress = day_board(station)

    # Ein kleiner, stationsisolierter Lageblock: vorhandene Wachalltag-Daten
    # werden sichtbar gemacht, ohne neue Daten oder einen zweiten Workflow einzuführen.
    active_defects = Defect.objects.filter(station=station).exclude(status=Defect.Status.DONE)
    asset_attention = StationAsset.objects.filter(station=station).exclude(status=StationAsset.Status.READY)
    inventory_loans = InventoryItem.objects.filter(station=station, holder__isnull=False)
    due_checklists = (
        ChecklistSchedule.objects.filter(
            station=station,
            checklist__is_active=True,
            due_next__isnull=False,
            due_next__lte=now,
        )
        if station.checklists_enabled
        else ChecklistSchedule.objects.none()
    )
    operations = {
        "defects_count": active_defects.count(),
        "urgent_defects_count": active_defects.filter(priority=Defect.Priority.URGENT).count(),
        "asset_attention_count": asset_attention.count(),
        "inventory_loans_count": inventory_loans.count(),
        "due_checklists_count": due_checklists.count(),
        "task_total": task_progress["total"] if task_progress else 0,
        "task_done": task_progress["done_count"] if task_progress else 0,
    }
    profile = dashboard_profile(station)
    urgent_count = active.filter(priority=HandoverEntry.Priority.URGENT).count()
    asset_title = _("Ausstattung") if (station.fleet_enabled or station.mpg_enabled) else profile["asset_label"]
    # key: (Ziel, Einzahl, Mehrzahl, Untertitel, Wert, Ton bei Handlungsbedarf oder None = nur Info)
    card_definitions = {
        "defects": (
            "defects_web",
            _("Mangel"),
            _("Mängel"),
            _("offen"),
            operations["defects_count"],
            "danger" if operations["urgent_defects_count"] else "warning",
        ),
        # Mit Fuhrpark-/MPG-Modul haben Fahrzeuge und Medizingeräte eigene
        # Karten; die Gerätekarte meint dann nur noch die übrige Ausstattung.
        "assets": (
            "assets_inventory_web",
            asset_title,
            asset_title,
            _("nicht bereit"),
            operations["asset_attention_count"],
            "warning",
        ),
        "loans": (
            "assets_inventory_web",
            _("Inventar"),
            _("Inventar"),
            _("ausgegeben"),
            operations["inventory_loans_count"],
            None,
        ),
        "checklists": (
            "checklists",
            _("Checkliste"),
            _("Checklisten"),
            _("fällig oder überfällig"),
            operations["due_checklists_count"],
            "warning",
        ),
    }
    cards = []
    for key in profile["cards"]:
        if key not in card_definitions or (key == "checklists" and not station.checklists_enabled):
            continue
        url_name, singular, plural, subtitle, value, tone = card_definitions[key]
        cards.append(
            {
                "key": key,
                "href": reverse(url_name),
                "title": singular if value == 1 else plural,
                "subtitle": subtitle,
                "value": value,
                "attention": tone is not None and bool(value),
                "tone": tone or "info",
            }
        )
    # Fachmodule (Fahrzeuge, Medizingeräte, Material, Dienstanweisungen) melden
    # ihren Handlungsbedarf hier, damit die Übersicht das ganze Lagebild zeigt.
    from .module_overview import module_attention_cards
    from .shift_band import dashboard_band, unacknowledged_handovers, vehicle_readiness

    # Eine Fahrzeugliste für Karte, Schichtband und Bereitschaftszeilen.
    vehicles = None
    if station.fleet_enabled:
        from .fleet_models import Vehicle

        vehicles = list(Vehicle.objects.filter(station=station, is_active=True))
    cards.extend(module_attention_cards(station, request.user, request.membership, vehicles=vehicles))
    attention_items = []
    if urgent_count:
        attention_items.append(
            {
                "key": "handovers",
                "href": f"{reverse('handover_list')}?ansicht=dringend",
                "title": _("Dringende Übergabe") if urgent_count == 1 else _("Dringende Übergaben"),
                "subtitle": _("für die nächste Schicht"),
                "value": urgent_count,
                "tone": "danger",
            }
        )
    # Übergaben anderer, die diese Person noch nicht als gelesen quittiert hat:
    # der Kern des Schichtwechsels, bisher nur auf der Detailseite sichtbar.
    unacknowledged = unacknowledged_handovers(station, request.user)
    if unacknowledged:
        cards.insert(
            0,
            {
                "key": "handover_acks",
                "href": reverse("handover_list"),
                "title": _("Übergabe") if unacknowledged == 1 else _("Übergaben"),
                "subtitle": _("von dir noch nicht quittiert"),
                "value": unacknowledged,
                "attention": True,
                "tone": "warning",
            },
        )
    attention_items += sorted(
        (card for card in cards if card["attention"]),
        key=lambda card: 0 if card["tone"] == "danger" else 1,
    )
    # Der Ton als Wort für den Stempel (Status nie nur über Farbe).
    for item in attention_items:
        item["tone_label"] = (
            HandoverEntry.Priority.URGENT.label if item["tone"] == "danger" else HandoverEntry.Priority.IMPORTANT.label
        )
    calm_items = [card for card in cards if not card["attention"]]
    from .notification_models import UserNotification

    my_notifications = list(
        UserNotification.objects.filter(user=request.user, station=station, read_at__isnull=True)[:5]
    )
    context = {
        "my_notifications": my_notifications,
        "dashboard_profile": profile,
        "attention_items": attention_items,
        "calm_items": calm_items,
        "shift_band": dashboard_band(station, now=now, vehicles=vehicles),
        "vehicle_readiness": vehicle_readiness(vehicles) if vehicles else [],
        "open_handovers": active[:5],
        "open_count": active.count(),
        "urgent_count": urgent_count,
        "events": events,
        "calendar_enabled": station.calendar_enabled,
        "checklists_enabled": station.checklists_enabled,
        "tasks_enabled": station.tasks_enabled,
        "task_progress": task_progress,
        "operations": operations,
        "two_factor_hint": login_two_factor_hint(request, station),
    }
    return render(request, "core/dashboard.html", context)


def prioritized_handovers(station):
    return (
        HandoverEntry.objects.filter(station=station)
        .exclude(status=HandoverEntry.Status.DONE)
        .select_related("author")
        .annotate(
            priority_rank=Case(
                When(priority=HandoverEntry.Priority.URGENT, then=Value(0)),
                When(priority=HandoverEntry.Priority.IMPORTANT, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            ),
            status_rank=Case(
                When(status=HandoverEntry.Status.OPEN, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            ),
        )
        .order_by("priority_rank", "status_rank", "-updated_at")
    )


def page_for(request, queryset, per_page=20):
    return Paginator(queryset, per_page).get_page(request.GET.get("seite"))


def upcoming_birthdays(station):
    today = timezone.localdate()
    preferences = list(
        BirthdayPreference.objects.filter(
            station=station,
            is_visible=True,
            day__isnull=False,
            month__isnull=False,
            user__is_active=True,
            user__station_memberships__station=station,
            user__station_memberships__is_active=True,
        )
        .select_related("user")
        .distinct()
    )

    def next_date(item):
        for year in range(today.year, today.year + 5):
            try:
                candidate = date(year, item.month, item.day)
            except ValueError:
                continue
            if candidate >= today:
                return candidate
        return date.max

    return sorted(preferences, key=next_date)


@membership_required(CONTENT_ROLES)
def handover_list(request):
    from .shift_band import previous_shift_open_items

    station = request.membership.station
    latest_response = Subquery(
        HandoverResponse.objects.filter(handover=OuterRef("pk"), station=station)
        .order_by("-created_at", "-id")
        .values("kind")[:1]
    )
    scope = request.GET.get("ansicht", "aktiv")
    if scope == "archiv":
        handovers = (
            HandoverEntry.objects.filter(
                station=station,
                status=HandoverEntry.Status.DONE,
            )
            .select_related("author")
            .annotate(latest_response_kind=latest_response)
            .order_by("-completed_at", "-updated_at")
        )
        previous_open = None
    else:
        scope = "dringend" if scope == "dringend" else "aktiv"
        handovers = prioritized_handovers(station).annotate(latest_response_kind=latest_response)
        if scope == "dringend":
            handovers = handovers.filter(priority=HandoverEntry.Priority.URGENT)
            previous_open = None
        else:
            previous_open = previous_shift_open_items(station)
    return render(
        request,
        "core/handover_list.html",
        {
            "page_obj": page_for(request, handovers),
            "scope": scope,
            "previous_open": previous_open,
        },
    )


@membership_required(CONTENT_ROLES)
@require_http_methods(["GET", "POST"])
@once_per_form("handover_list")
def handover_create(request):
    from .demo_sandbox import tour_form_initial
    from .paper_backfill import can_backfill

    # Am Wachenterminal kein Nachtrag vom Papierbogen (AGENTS.md §4).
    form = HandoverForm(
        request.POST or None,
        initial=tour_form_initial(request),
        allow_backfill=can_backfill(request.user),
    )
    if request.method == "POST" and form.is_valid():
        uploads, upload_error = read_uploads(request.FILES.getlist("attachments"))
        if upload_error:
            messages.error(request, upload_error)
        else:
            handover = create_handover(form, request.membership)
            for upload in uploads:
                HandoverAttachment.objects.create(
                    handover=handover,
                    station=request.membership.station,
                    filename=upload.name,
                    content_type=upload.content_type,
                    data=upload.data,
                    size=upload.size,
                    uploaded_by=request.user,
                )
            messages.success(request, _("Übergabe wurde angelegt."))
            return redirect("handover_detail", pk=handover.pk)
    return render(request, "core/handover_form.html", {"form": form})


@membership_required(CONTENT_ROLES)
@require_http_methods(["GET", "POST"])
def handover_detail(request, pk):
    from .shift_band import previous_shift_open_items
    from .terminal import is_service_user

    station = request.membership.station
    handover = get_object_or_404(
        HandoverEntry.objects.select_related("author").prefetch_related("revisions__changed_by"),
        pk=pk,
        station=station,
    )
    # Lesebestätigungen und Rückbestätigungen sind persönlich: nicht für das Wachenterminal (AGENTS.md §4).
    can_ack = not is_service_user(request.user)
    # Die eigene Übergabe quittieren und bestätigen die anderen – eine Selbstquittung sagt nichts.
    is_author = handover.author_id == request.user.pk
    response_form = HandoverResponseForm(auto_id="response_%s")
    if request.method == "POST" and request.POST.get("action") == "acknowledge":
        if not can_ack:
            raise PermissionDenied
        try:
            _ack, created = acknowledge_handover(handover, request.user)
        except OwnHandoverError:
            messages.info(request, _("Deine eigene Übergabe quittieren die Kolleginnen und Kollegen."))
            return redirect("handover_detail", pk=pk)
        messages.success(request, _("Als gelesen quittiert.") if created else _("Bereits quittiert."))
        return redirect("handover_detail", pk=pk)
    if request.method == "POST" and request.POST.get("action") == "respond":
        if not can_ack:
            raise PermissionDenied
        if is_author:
            messages.info(request, _("Deine eigene Übergabe bestätigt die Folgeschicht."))
            return redirect("handover_detail", pk=pk)
        response_form = HandoverResponseForm(request.POST, auto_id="response_%s")
        if response_form.is_valid():
            response = respond_to_handover(
                handover,
                kind=response_form.cleaned_data["kind"],
                note=response_form.cleaned_data["note"],
                user=request.user,
            )
            if response.kind == HandoverResponse.Kind.QUESTION:
                messages.success(request, _("Rückfrage gespeichert."))
            else:
                messages.success(request, _("Als verstanden bestätigt."))
            return redirect("handover_detail", pk=pk)
    if request.method == "POST" and request.POST.get("action") == "upload":
        if handover.attachments.count() >= MAX_ATTACHMENTS_PER_HANDOVER:
            messages.error(request, _("Mehr Anhänge sind nicht möglich."))
        else:
            # Prüft Typ, Größe und Inhalt; Bilder ohne Metadaten (EXIF, GPS).
            upload, upload_error = read_upload(request.FILES.get("attachment"))
            if upload_error:
                messages.error(request, upload_error)
            else:
                with transaction.atomic():
                    attachment = HandoverAttachment.objects.create(
                        handover=handover,
                        station=station,
                        filename=upload.name,
                        content_type=upload.content_type,
                        data=upload.data,
                        size=upload.size,
                        uploaded_by=request.user,
                    )
                    audit(
                        request.user,
                        station,
                        "handover.attachment_added",
                        handover,
                        {
                            "attachment_id": attachment.pk,
                            "size": upload.size,
                        },
                    )
                messages.success(request, _("Anhang wurde hinzugefügt."))
                return redirect("handover_detail", pk=pk)
    can_change_status = request.membership.role in {
        Membership.Role.SHIFT_LEAD,
        Membership.Role.ADMIN,
    }
    acks = list(HandoverAck.objects.filter(handover=handover).select_related("user"))
    responses = list(HandoverResponse.objects.filter(handover=handover, station=station).select_related("user"))
    return render(
        request,
        "core/handover_detail.html",
        {
            "handover": handover,
            "previous_open": previous_shift_open_items(station, exclude_handover_id=handover.pk),
            "acks": acks,
            "responses": responses,
            "response_form": response_form,
            "can_respond": can_ack and not is_author,
            "has_acked": any(ack.user_id == request.user.pk for ack in acks),
            "user_acknowledged": any(ack.user_id == request.user.pk for ack in acks),
            "is_author": is_author,
            "can_ack": can_ack and not is_author and all(ack.user_id != request.user.pk for ack in acks),
            "status_form": HandoverStatusForm(instance=handover),
            "can_change_status": can_change_status,
            "can_edit_content": can_change_status,
            # Ohne den Dateiinhalt: Die Liste zeigt nur Name und Größe.
            "attachments": handover.attachments.select_related("uploaded_by").defer("data"),
            "max_attachments": MAX_ATTACHMENTS_PER_HANDOVER,
            "max_upload_mb": MAX_ATTACHMENT_BYTES // (1024 * 1024),
        },
    )


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def handover_edit(request, pk):
    handover = get_object_or_404(HandoverEntry, pk=pk, station=request.membership.station)
    form = HandoverEditForm(request.POST or None, instance=handover)
    if request.method == "POST" and form.is_valid():
        update_handover_content(handover, form.cleaned_data, request.membership)
        messages.success(request, _("Übergabe wurde korrigiert (neue Revision)."))
        return redirect("handover_detail", pk=pk)
    return render(
        request,
        "core/handover_edit.html",
        {
            "form": form,
            "handover": handover,
        },
    )


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@require_POST
def handover_status(request, pk):
    handover = get_object_or_404(HandoverEntry, pk=pk, station=request.membership.station)
    form = HandoverStatusForm(request.POST, instance=handover)
    if form.is_valid():
        change_handover_status(handover, form.cleaned_data["status"], request.membership)
        messages.success(request, _("Status wurde aktualisiert."))
    else:
        messages.error(request, _("Status konnte nicht aktualisiert werden."))
    return redirect("handover_detail", pk=pk)


@membership_required(CONTENT_ROLES)
@station_module_required("calendar_enabled")
def calendar_view(request):
    station = request.membership.station
    can_create = request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}
    from .holidays import station_agenda

    qs = CalendarEvent.objects.filter(
        station=station,
        ends_at__gte=timezone.now() - timedelta(days=1),
    ).select_related("created_by")
    agenda = station_agenda(station, qs)
    return render(
        request,
        "core/calendar.html",
        {
            "page_obj": page_for(request, agenda, 20),
            "can_create": can_create,
            "holidays_enabled": station.holidays_enabled,
            "waste_enabled": station.waste_calendar_enabled,
        },
    )


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@station_module_required("calendar_enabled")
@require_http_methods(["GET", "POST"])
def calendar_create(request):
    form = CalendarEventForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            event = form.save(commit=False)
            event.station = request.membership.station
            event.created_by = request.user
            event.full_clean()
            event.save()
            audit(
                request.user,
                request.membership.station,
                "calendar.created",
                event,
                {"fields": ["title", "description", "starts_at", "ends_at"]},
            )
        messages.success(request, _("Termin wurde angelegt."))
        return redirect("calendar")
    return render(request, "core/calendar_form.html", {"form": form})


@membership_required(CONTENT_ROLES)
@station_module_required("birthdays_enabled")
def birthdays(request):
    return render(
        request,
        "core/birthdays.html",
        {
            "birthdays": upcoming_birthdays(request.membership.station),
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("birthdays_enabled")
@require_http_methods(["GET", "POST"])
def birthday_settings(request):
    preference, _created = BirthdayPreference.objects.get_or_create(
        user=request.user,
        station=request.membership.station,
    )
    form = BirthdayForm(request.POST or None, instance=preference)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save()
            audit(
                request.user,
                request.membership.station,
                "birthday.preference_changed",
                saved,
                {"fields": ["day", "month", "is_visible"]},
            )
        messages.success(request, _("Geburtstagseinstellung wurde gespeichert."))
        return redirect("birthdays")
    return render(
        request,
        "core/birthday_settings.html",
        {
            "form": form,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("feeds_enabled")
def feeds(request):
    feed_type = "verkehr" if request.GET.get("typ") == "verkehr" else "meldungen"
    kind = FeedSource.Kind.CLOSURE_CSV if feed_type == "verkehr" else FeedSource.Kind.NEWS_RSS
    items = FeedItem.objects.filter(
        source__kind=kind,
        source__is_enabled=True,
    ).select_related("source")
    return render(
        request,
        "core/feeds.html",
        {
            "page_obj": page_for(request, items, 25),
            "feed_type": feed_type,
            "sources": FeedSource.objects.filter(is_enabled=True, kind=kind),
        },
    )


def _parse_work_date(raw_value, station):
    """Gewählter Tag; ohne oder mit ungültiger Angabe der laufende Aufgabentag."""
    return parse_task_date(raw_value) or task_day(station)


@membership_required(CONTENT_ROLES)
@station_module_required("tasks_enabled")
def tasks_today(request):
    station = request.membership.station
    ensure_default_station_tasks(station)
    work_date = _parse_work_date(request.GET.get("tag"), station)
    board = day_board(station, work_date)
    can_manage = request.membership.role in {
        Membership.Role.SHIFT_LEAD,
        Membership.Role.ADMIN,
    }
    return render(
        request,
        "core/tasks_today.html",
        {
            "board": board,
            "can_manage": can_manage,
            "switch_day": work_date,
            "prev_date": work_date - timedelta(days=1),
            "next_date": work_date + timedelta(days=1),
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("tasks_enabled")
def tasks_week(request):
    station = request.membership.station
    ensure_default_station_tasks(station)
    pivot = _parse_work_date(request.GET.get("woche"), station)
    board = week_board(station, pivot)
    can_manage = request.membership.role in {
        Membership.Role.SHIFT_LEAD,
        Membership.Role.ADMIN,
    }
    return render(
        request,
        "core/tasks_week.html",
        {
            "board": board,
            "can_manage": can_manage,
            "switch_day": pivot,
            "prev_week": board["monday"] - timedelta(days=7),
            "next_week": board["monday"] + timedelta(days=7),
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("tasks_enabled")
def tasks_month(request):
    station = request.membership.station
    ensure_default_station_tasks(station)
    pivot = _parse_work_date(request.GET.get("monat"), station)
    return render(
        request,
        "core/tasks_month.html",
        {
            "board": month_board(station, pivot),
            "switch_day": pivot,
            "can_manage": request.membership.role in {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN},
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("tasks_enabled")
@require_POST
def task_toggle(request, pk):
    station = request.membership.station
    task = get_object_or_404(StationTask, pk=pk, station=station, is_active=True)
    work_date = _parse_work_date(request.POST.get("tag"), station)
    mark_done = request.POST.get("erledigt") == "1"
    try:
        completion = toggle_task_completion(
            task=task,
            membership=request.membership,
            work_date=work_date,
            mark_done=mark_done,
        )
    except TaskDayError:
        messages.error(request, _("Diese Aufgabe gilt nicht für den gewählten Tag."))
    else:
        if completion and completion.is_late_entry:
            messages.success(
                request,
                _("Aufgabe wurde für %(day)s nachgetragen.") % {"day": date_format(work_date, "D, d.m.Y")},
            )
        elif mark_done:
            messages.success(request, _("Aufgabe wurde als erledigt markiert."))
        else:
            messages.success(request, _("Aufgabe wurde wieder geöffnet."))
    next_url = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(next_url)
    return redirect("tasks_today")


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@station_module_required("tasks_enabled")
@require_http_methods(["GET", "POST"])
def tasks_manage(request):
    station = request.membership.station
    ensure_default_station_tasks(station)
    today = task_day(station)
    before = station.task_day_start
    form = TaskDayStartForm(request.POST or None, instance=station)
    if request.method == "POST" and form.is_valid():
        if form.has_changed():
            with transaction.atomic():
                # Nur dieses Feld: Gleichzeitig gespeicherte Einstellungen bleiben.
                station.save(update_fields=["task_day_start"])
                audit(
                    request.user,
                    station,
                    "station.settings_updated",
                    station,
                    {
                        "fields": ["task_day_start"],
                        "changes": structure_changes(
                            {"task_day_start": f"{before:%H:%M}"},
                            {"task_day_start": f"{station.task_day_start:%H:%M}"},
                        ),
                    },
                )
        messages.success(request, _("Beginn des Aufgabentags wurde gespeichert."))
        return redirect("tasks_manage")
    page_obj = page_for(request, StationTask.objects.filter(station=station), 40)
    return render(
        request,
        "core/tasks_manage.html",
        {
            "page_obj": page_obj,
            "tasks": [(task, task.get_urgency(today)) for task in page_obj],
            "day_form": form,
        },
    )


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@station_module_required("tasks_enabled")
@require_http_methods(["GET", "POST"])
def task_create(request):
    form = StationTaskForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            task = form.save(commit=False)
            task.station = request.membership.station
            task.full_clean()
            task.save()
            audit(
                request.user,
                request.membership.station,
                "station_task.created",
                task,
                {
                    "fields": ["title", "band", "weekday", "notes", "is_active"],
                },
            )
        messages.success(request, _("Aufgabe wurde angelegt."))
        return redirect("tasks_manage")
    return render(
        request,
        "core/task_form.html",
        {
            "form": form,
            "page_title": "Aufgabe anlegen",
        },
    )


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@station_module_required("tasks_enabled")
@require_http_methods(["GET", "POST"])
def task_edit(request, pk):
    task = get_object_or_404(StationTask, pk=pk, station=request.membership.station)
    form = StationTaskForm(request.POST or None, instance=task)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save(commit=False)
            saved.full_clean()
            saved.save()
            audit(
                request.user,
                request.membership.station,
                "station_task.updated",
                saved,
                {
                    "fields": form.changed_data,
                },
            )
        messages.success(request, _("Aufgabe wurde gespeichert."))
        return redirect("tasks_manage")
    return render(
        request,
        "core/task_form.html",
        {
            "form": form,
            "page_title": "Aufgabe bearbeiten",
            "task": task,
        },
    )


@membership_required(CONTENT_ROLES)
@require_POST
def notification_read(request, pk):
    """Persönlichen Hinweis als erledigt markieren (nur eigene Nachrichten)."""
    from .notification_models import UserNotification

    UserNotification.objects.filter(
        pk=pk,
        user=request.user,
        station=request.membership.station,
        read_at__isnull=True,
    ).update(read_at=timezone.now())
    return redirect("dashboard")


@membership_required()
def more(request):
    return render(request, "core/more.html")


@membership_required({Membership.Role.ADMIN})
def team(request):
    station = request.membership.station
    members = Membership.objects.filter(station=station).select_related("user")
    pending_registrations = pending_registrations_for_station(station)
    # Eine Demo-Wache sieht keine Konten der Installation (auch nicht deren Anzahl).
    in_demo = getattr(request, "demo_sandbox", None) is not None
    pending_count = 0 if in_demo else users_awaiting_station_access(station).count()
    # Der Einrichtungsschritt „Zweiter Faktor“ führt hierher: Hier steht, wen er meint.
    without_mfa = set()
    if mfa_enabled() and not in_demo:
        from .administration_state import admins_without_mfa

        without_mfa = set(admins_without_mfa(station).values_list("pk", flat=True))
    return render(
        request,
        "core/team.html",
        {
            "page_obj": page_for(request, members, 25),
            "pending_count": pending_count,
            "pending_registrations": pending_registrations,
            "without_mfa": without_mfa,
        },
    )


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def team_user_create(request):
    """Master-Admin creates a user account and grants station membership."""
    form = MasterAdminCreateUserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        station = request.membership.station
        try:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=form.cleaned_data["username"],
                    password=form.cleaned_data["password1"],
                    first_name=form.cleaned_data.get("first_name") or "",
                    last_name=form.cleaned_data.get("last_name") or "",
                    email=form.cleaned_data.get("email") or "",
                )
                from .models import UserProfile

                UserProfile.for_user(user)
                membership = Membership.objects.create(
                    user=user,
                    station=station,
                    role=form.cleaned_data["role"],
                )
                audit(
                    request.user,
                    station,
                    "membership.user_created",
                    membership,
                    {
                        "fields": ["user", "role", "is_active", *(["email"] if user.email else [])],
                    },
                )
        except IntegrityError:
            form.add_error("username", "Dieses Konto konnte nicht angelegt werden.")
        else:
            messages.success(
                request,
                f"Benutzer {user.username} angelegt und freigegeben. Bitte Startpasswort persönlich übergeben.",
            )
            return redirect("team")
    return render(request, "core/team_user_create.html", {"form": form})


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def team_create(request):
    form = MembershipAssignmentForm(request.POST or None, station=request.membership.station)
    person = request.GET.get("person", "")
    # Vorauswahl aus „Offene Registrierungen“: nur Konten, die ohnehin zur Wahl stehen.
    if person.isdecimal() and len(person) < 12 and form.fields["user"].queryset.filter(pk=person).exists():
        form.initial["user"] = int(person)
    if request.method == "POST" and form.is_valid():
        station = request.membership.station
        user = form.cleaned_data["user"]
        role = form.cleaned_data["role"]
        try:
            with transaction.atomic():
                membership = Membership.objects.select_for_update().filter(user=user, station=station).first()
                if membership is None:
                    membership = Membership.objects.create(
                        user=user,
                        station=station,
                        role=role,
                    )
                    action = "membership.created"
                    success = "Mitgliedschaft wurde freigegeben."
                elif membership.is_active:
                    form.add_error("user", "Dieses Konto besitzt bereits eine aktive Mitgliedschaft.")
                    membership = None
                else:
                    membership.role = role
                    membership.is_active = True
                    membership.save(update_fields=["role", "is_active"])
                    action = "membership.reactivated"
                    success = "Mitgliedschaft wurde erneut freigegeben."
                if membership is not None:
                    audit(request.user, station, action, membership, {"fields": ["user", "role", "is_active"]})
                    from .models import RegistrationRequest

                    RegistrationRequest.objects.filter(
                        user=user,
                        status=RegistrationRequest.Status.PENDING,
                        preferred_station=station,
                    ).update(
                        status=RegistrationRequest.Status.APPROVED,
                        reviewed_at=timezone.now(),
                        reviewed_by=request.user,
                    )
        except IntegrityError:
            form.add_error("user", "Dieses Konto kann derzeit nicht freigegeben werden.")
            membership = None
        if membership is not None and not form.errors:
            messages.success(request, success)
            return redirect("team")
    return render(
        request,
        "core/team_form.html",
        {
            "form": form,
        },
    )


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def membership_update(request, pk):
    membership = get_object_or_404(Membership, pk=pk, station=request.membership.station)
    form = MembershipEditForm(request.POST or None, membership=membership)
    if request.method == "POST" and form.is_valid():
        new_role = form.cleaned_data["role"]
        new_active = form.cleaned_data["is_active"]
        removes_admin = (
            membership.role == Membership.Role.ADMIN
            and membership.is_active
            and (new_role != Membership.Role.ADMIN or not new_active)
        )
        if membership.user_id == request.user.id and removes_admin:
            form.add_error("role", "Die eigene Master-Admin-Rolle kann hier nicht entzogen werden.")
        from .terminal import is_service_user

        service_account = is_service_user(membership.user)
        if service_account and new_role != Membership.Role.MEMBER:
            # Das Dienstkonto des Wachenterminals bleibt immer einfaches Mitglied.
            form.add_error("role", "Das Wachenterminal-Konto bleibt Mitglied.")
        if service_account and any(form.cleaned_data.get(field) for field in Membership.FUNCTION_FIELDS):
            # … und übernimmt keine Funktion (AGENTS.md § 4).
            form.add_error(None, _("Das Wachenterminal-Konto kann keine Funktion übernehmen."))
        with transaction.atomic():
            if not form.errors:
                membership = Membership.objects.select_for_update().get(pk=membership.pk)
                if removes_admin:
                    admin_ids = list(
                        Membership.objects.select_for_update()
                        .filter(
                            station=membership.station,
                            role=Membership.Role.ADMIN,
                            is_active=True,
                        )
                        .values_list("pk", flat=True)
                    )
                    if len(admin_ids) <= 1:
                        form.add_error("role", "Mindestens ein aktiver Admin muss erhalten bleiben.")
            if not form.errors:
                before = {
                    "role": membership.role,
                    "is_active": membership.is_active,
                    "is_mpg_lead": membership.is_mpg_lead,
                    "is_hygiene_lead": membership.is_hygiene_lead,
                    "is_material_lead": membership.is_material_lead,
                    "is_fleet_lead": membership.is_fleet_lead,
                    "is_safety_lead": membership.is_safety_lead,
                }
                was_active = membership.is_active
                membership.role = form.cleaned_data["role"]
                membership.is_active = form.cleaned_data["is_active"]
                membership.is_mpg_lead = form.cleaned_data.get("is_mpg_lead", False)
                membership.is_hygiene_lead = form.cleaned_data.get("is_hygiene_lead", False)
                membership.is_material_lead = form.cleaned_data.get("is_material_lead", False)
                membership.is_fleet_lead = form.cleaned_data.get("is_fleet_lead", False)
                membership.is_safety_lead = form.cleaned_data.get("is_safety_lead", False)
                fields_to_update = [
                    "role",
                    "is_active",
                    "is_mpg_lead",
                    "is_hygiene_lead",
                    "is_material_lead",
                    "is_fleet_lead",
                    "is_safety_lead",
                ]
                membership.save(update_fields=fields_to_update)
                if before["role"] != membership.role or before["is_active"] != membership.is_active:
                    from .qr_login import revoke_open_requests_for_user

                    revoke_open_requests_for_user(membership.user)
                if was_active and not membership.is_active:
                    still_active = (
                        Membership.objects.filter(user_id=membership.user_id, is_active=True)
                        .exclude(pk=membership.pk)
                        .exists()
                    )
                    if not still_active:
                        revoke_api_tokens_for_user(membership.user)
                    clear_birthday_on_exit(membership.user, membership.station, request.user)
                audit(
                    request.user,
                    request.membership.station,
                    "membership.updated",
                    membership,
                    {
                        "fields": fields_to_update,
                        "changes": structure_changes(
                            before,
                            {
                                "role": membership.role,
                                "is_active": membership.is_active,
                                "is_mpg_lead": membership.is_mpg_lead,
                                "is_hygiene_lead": membership.is_hygiene_lead,
                                "is_material_lead": membership.is_material_lead,
                                "is_fleet_lead": membership.is_fleet_lead,
                                "is_safety_lead": membership.is_safety_lead,
                            },
                        ),
                    },
                )
                messages.success(request, _("Mitgliedschaft wurde aktualisiert."))
        if not form.errors:
            return redirect("team")
    return render(
        request,
        "core/membership_form.html",
        {
            "form": form,
            "edited_membership": membership,
            "password_reset": reset_panel(request.user, membership),
            "member_has_mfa": (
                TotpDevice.objects.filter(user=membership.user, is_confirmed=True).exists()
                or WebAuthnCredential.objects.filter(user=membership.user).exists()
            ),
        },
    )


@membership_required({Membership.Role.ADMIN})
@require_POST
def membership_mfa_reset(request, pk):
    """Zwei-Faktor einer Person zurücksetzen (z. B. Handy verloren); nur Admins, mit Audit."""
    membership = get_object_or_404(Membership, pk=pk, station=request.membership.station)
    from .auth_session import stale_auth_redirect
    from .mfa import disable_all_mfa
    from .qr_login import revoke_open_requests_for_user

    target = membership.user
    if (target.is_superuser or target.is_staff) and not request.user.is_superuser and target.pk != request.user.pk:
        # Wie beim Passwort (admin_reset_problem): nicht für die Server-Verwaltung.
        messages.error(request, _("Für dieses Konto ist das nicht möglich."))
        return redirect("membership_update", pk=membership.pk)
    # Entfernt auch Passkeys: wie beim eigenen Konto nur mit frischer Anmeldung.
    stale = stale_auth_redirect(request, reverse("membership_update", args=[membership.pk]))
    if stale:
        return stale
    with transaction.atomic():
        fields = []
        if TotpDevice.objects.filter(user=membership.user).exists():
            fields.append("totp")
        if WebAuthnCredential.objects.filter(user=membership.user).exists():
            fields.append("webauthn")
        disable_all_mfa(membership.user)
        revoke_open_requests_for_user(membership.user)
        if fields:
            audit(request.user, request.membership.station, "mfa.reset", membership, {"fields": fields})
    if fields:
        messages.success(request, _("Zwei-Faktor-Anmeldung wurde zurückgesetzt."))
    else:
        messages.info(request, _("Für diese Person ist kein zweiter Faktor eingerichtet."))
    return redirect("membership_update", pk=membership.pk)


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def presentation_settings(request):
    """Bereiche in die Leiste holen bzw. unter 'Mehr' belassen und sortieren."""
    from .navigation import CATALOG, PINNED, nav_config, parse_order_more

    station = request.membership.station
    error = ""
    if request.method == "POST":
        order = [part.strip() for part in (request.POST.get("order") or "").split(",") if part.strip()]
        order = [key for key in order if key in CATALOG]
        if not order:
            order = list(CATALOG.keys())
        # Doppelte Schlüssel aus einer veränderten Anfrage zählen nur einmal.
        order = list(dict.fromkeys(order))
        primary = [key for key in order if key in PINNED or request.POST.get(f"inbar_{key}")]
        # Alles, was nicht oben steht, erscheint unter „Mehr“ – in derselben
        # Reihenfolge wie in der Liste.
        below = [key for key in order if key not in primary]
        before = {"nav_order": station.nav_order, "more_order": station.more_order}
        station.nav_order = ",".join(primary)
        station.more_order = ",".join(parse_order_more(",".join(below)))
        if len(station.nav_order) <= (Station._meta.get_field("nav_order").max_length or 0):
            changed = [name for name, value in before.items() if getattr(station, name) != value]
            with transaction.atomic():
                station.save(update_fields=["nav_order", "more_order"])
                if changed:
                    audit(request.user, station, "station.presentation_updated", station, {"fields": changed})
            messages.success(request, _("Darstellung gespeichert."))
            return redirect("presentation_settings")
        # Die Auswahl bleibt im Formular stehen; gespeichert ist nichts.
        error = _("Das sind zu viele Bereiche für die Leiste. Bitte einige Häkchen entfernen.")

    config = nav_config(station)
    by_key = {option["key"]: option for option in config["options"]}
    rows = [by_key[key] for key in config["sequence"] if key in by_key]
    rows += [option for option in config["options"] if not option["selected"]]
    if error:
        # Die Leiste dieser Seite zeigt weiter den gespeicherten Stand.
        station.nav_order, station.more_order = before["nav_order"], before["more_order"]

    return render(request, "core/presentation.html", {"rows": rows, "error": error})


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def legal_settings(request):
    """Impressum, Datenschutz-Information und 2FA-Pflicht pflegen."""
    from .forms import SiteProfileForm
    from .privacy_models import DataProtectionOfficer
    from .site_profile import SiteProfile

    station = request.membership.station
    profile = SiteProfile.current() or SiteProfile(
        operator_name=station.name, street=station.street, postal_code=station.postal_code, city=station.city
    )
    dpo = DataProtectionOfficer.objects.filter(station=station, is_primary=True).first()
    initial = {"dpo_name": dpo.display_name, "dpo_email": dpo.email, "dpo_phone": dpo.phone} if dpo else {}
    form = SiteProfileForm(request.POST or None, instance=profile, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            saved = form.save(commit=False)
            saved.updated_by = request.user
            saved.save()
            name, email = form.cleaned_data.get("dpo_name"), form.cleaned_data.get("dpo_email")
            if name and email:
                dpo = dpo or DataProtectionOfficer(station=station, is_primary=True, publish_in_privacy_notice=True)
                dpo.display_name, dpo.email, dpo.phone = name, email, form.cleaned_data.get("dpo_phone") or ""
                dpo.save()
            elif dpo:
                dpo.delete()
            audit(request.user, station, "legal.updated", saved, {"fields": sorted(form.changed_data)})
        messages.success(request, _("Impressum und Datenschutzangaben gespeichert."))
        return redirect("legal_settings")
    return render(request, "core/legal_settings.html", {"form": form})


@membership_required({Membership.Role.ADMIN})
@require_http_methods(["GET", "POST"])
def station_settings(request):
    station = request.membership.station
    if request.method == "POST":
        post_data = request.POST.copy()
        post_data.setdefault("organization_profile", station.organization_profile)
        post_data.setdefault("holiday_state", getattr(station, "holiday_state", "NW") or "NW")
        post_data.setdefault("timezone_name", station.timezone_name)
        # Fehlen die Koordinatenfelder ganz (ältere Formulare), bleiben die
        # gespeicherten Werte erhalten; ein leeres Feld löscht sie bewusst.
        for coord_field in ("latitude", "longitude"):
            current = getattr(station, coord_field, None)
            if current is not None:
                post_data.setdefault(coord_field, str(current))
        from .demo_sandbox import without_outbound_modules

        if without_outbound_modules(request, post_data):
            messages.info(
                request,
                _("Wetter und Verkehrslage bleiben in der Demo aus: Dafür müsste der Server fremde Dienste abfragen."),
            )
    else:
        post_data = None
    form = StationSettingsForm(post_data, request.FILES or None, instance=station)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            # Nur echte Modellfelder protokollieren; Upload-Felder wie die
            # ICS-Datei existieren nicht auf der Station.
            model_fields = set(form._meta.fields)
            changed_fields = [field for field in form.changed_data if field in model_fields]
            if hasattr(form, "_geocoded_coords"):
                for coord_field in ("latitude", "longitude"):
                    if coord_field not in changed_fields:
                        changed_fields.append(coord_field)
            # form.initial keeps values from before ModelForm._post_clean mutated instance.
            before = {field: form.initial.get(field, getattr(station, field, None)) for field in changed_fields}
            saved = form.save()
            after = {field: getattr(saved, field) for field in changed_fields}
            audit(
                request.user,
                station,
                "station.settings_updated",
                saved,
                {
                    "fields": changed_fields,
                    "changes": structure_changes(before, after),
                },
            )
            upload = form.cleaned_data.get("waste_calendar_file")
            imported = None
            if upload:
                if not saved.waste_calendar_enabled:
                    saved.waste_calendar_enabled = True
                    saved.save(update_fields=["waste_calendar_enabled"])
                imported = store_station_waste(saved, upload.read())
        messages.success(request, _("Einstellungen wurden gespeichert."))
        if "chat_enabled" in changed_fields and not saved.chat_enabled:
            messages.info(request, _("Der Chat ist aus. Die Nachrichten bleiben gespeichert."))
        if imported is not None:
            messages.success(request, _("Müllkalender übernommen: %(count)s Termine.") % {"count": imported})
        return redirect("station_settings")
    from .feedback import can_read_feedback

    return render(
        request,
        "core/station_settings.html",
        {
            "form": form,
            "groups": form.groups(),
            "can_read_feedback": can_read_feedback(request),
        },
    )


@membership_required({Membership.Role.AUDITOR, Membership.Role.ADMIN})
def audit_log(request):
    from .audit_labels import annotate

    events = AuditEvent.objects.filter(station=request.membership.station).select_related("actor")
    page = page_for(request, events, 30)
    page.object_list = annotate(page.object_list)
    hint = login_two_factor_hint(request, request.membership.station)
    return render(request, "core/audit_log.html", {"page_obj": page, "two_factor_hint": hint})


@require_http_methods(["GET", "POST"])
def mfa_verify(request):
    if not mfa_enabled():
        return redirect("login")
    pending_id = request.session.get("mfa_pending_user_id")
    if not pending_id:
        return redirect("login")
    user = get_object_or_404(User, pk=pending_id, is_active=True)
    from .mfa import user_has_totp
    from .webauthn_auth import user_has_passkey, webauthn_enabled

    has_totp = user_has_totp(user)
    has_passkey = webauthn_enabled() and user_has_passkey(user)
    if not has_totp and not has_passkey:
        request.session.pop("mfa_pending_user_id", None)
        return redirect("login")
    form = TotpConfirmForm(request.POST or None) if has_totp else None
    if has_totp and request.method == "POST" and form.is_valid():
        device = TotpDevice.objects.filter(user=user, is_confirmed=True).first()
        failures = int(request.session.get("mfa_failures", 0))
        from .mfa import login_totp_attempt_allowed, verify_login_totp

        if not login_totp_attempt_allowed(user):
            request.session.pop("mfa_pending_user_id", None)
            request.session.pop("mfa_next", None)
            request.session.pop("mfa_failures", None)
            messages.error(request, _("Zu viele Fehlversuche. Bitte in einigen Minuten erneut anmelden."))
            return redirect("login")
        if device and verify_login_totp(device, form.cleaned_data["token"]):
            from django.contrib.auth import login

            from . import password_reset

            if not password_reset.finish_first_factor(request, user):
                for key in ("mfa_pending_user_id", "mfa_next", "mfa_failures"):
                    request.session.pop(key, None)
                messages.error(request, _("Das Passwort gilt nicht mehr. Bitte erneut anmelden."))
                return redirect("login")
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            next_url = request.session.pop("mfa_next", None) or reverse("landing")
            if password_reset.session_change_due(request):
                next_url = password_reset.change_url()
            request.session.pop("mfa_pending_user_id", None)
            request.session.pop("mfa_failures", None)
            return redirect(next_url)
        failures += 1
        request.session["mfa_failures"] = failures
        if failures >= 8:
            request.session.pop("mfa_pending_user_id", None)
            request.session.pop("mfa_next", None)
            request.session.pop("mfa_failures", None)
            messages.error(request, _("Zu viele Fehlversuche. Bitte erneut anmelden."))
            return redirect("login")
        form.reject(_("Code ungültig oder abgelaufen."))
    return render(
        request,
        "registration/mfa_verify.html",
        {
            "form": form,
            "has_totp": has_totp,
            "has_passkey": has_passkey,
        },
    )


@require_http_methods(["GET", "POST"])
@personal_account_only
def mfa_setup(request):
    if not mfa_enabled():
        raise Http404
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?{urlencode({'next': reverse('mfa_setup')})}")
    from .webauthn_auth import webauthn_enabled

    existing = TotpDevice.objects.filter(user=request.user, is_confirmed=True).first()
    passkeys = list(WebAuthnCredential.objects.filter(user=request.user)) if webauthn_enabled() else []
    if request.method == "GET" and (existing or passkeys):
        return render(
            request,
            "registration/mfa_manage.html",
            {
                "device": existing,
                "passkeys": passkeys,
                "webauthn_enabled": webauthn_enabled(),
                "mfa_required": mfa_required(),
            },
        )
    if existing:
        # Ein bestätigter Faktor wird nie überschrieben; ersetzen heißt erst abschalten.
        return redirect("mfa_setup")
    # Auch der erste Faktor: Sonst könnte jemand an einem offen gelassenen PC den
    # eigenen Code hinterlegen und die Person aus ihrem Konto aussperren.
    from .auth_session import stale_auth_redirect

    stale = stale_auth_redirect(request, reverse("mfa_setup"))
    if stale:
        return stale
    device = pending_device(request.user)
    form = TotpConfirmForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if confirm_device(device, form.cleaned_data["token"]):
            _audit_mfa(request, "mfa.totp_confirmed")
            messages.success(request, _("Zwei-Faktor-Authentifizierung ist aktiv."))
            return redirect("mfa_setup")
        form.reject(_("Code ungültig. Bitte erneut scannen und prüfen."))
        device = TotpDevice.objects.get(pk=device.pk)
    return _totp_setup_page(
        request,
        device,
        form,
        {
            "webauthn_enabled": webauthn_enabled(),
            "passkeys": passkeys,
            "mfa_required": mfa_enabled() and mfa_required(),
        },
    )


def _totp_setup_page(request, device, form, context):
    secret = totp_plaintext(device)
    uri = provisioning_uri(device)
    response = render(
        request,
        "registration/mfa_setup.html",
        {
            **context,
            "form": form,
            "secret": secret,
            "secret_groups": [secret[i : i + 4] for i in range(0, len(secret), 4)],
            "provisioning_uri": uri,
            "qr_data_uri": _qr_data_uri(uri),
        },
    )
    # Enthält das TOTP-Geheimnis: nie zwischenspeichern.
    response["Cache-Control"] = "no-store, max-age=0"
    response["Referrer-Policy"] = "same-origin"  # no-referrer liesse Chrome Origin: null senden (CSRF)
    return response


SESSION_NEW_TOTP = "mfa_new_totp_secret"


@require_http_methods(["GET", "POST"])
@personal_account_only
def mfa_authenticator(request):
    """Authenticator-App ergänzen (neben Passkeys) oder auf ein neues Handy übertragen.

    Der bisherige Faktor gilt, bis der erste Code des neuen Geräts stimmt. So
    geht der Wechsel auch bei verpflichtendem zweiten Faktor ohne Admin.
    """
    if not mfa_enabled():
        raise Http404
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?{urlencode({'next': reverse('mfa_authenticator')})}")
    from .auth_session import stale_auth_redirect
    from .crypto_at_rest import encrypt_secret
    from .mfa import new_totp_secret, user_has_confirmed_mfa, user_has_totp, verify_totp

    if not user_has_confirmed_mfa(request.user):
        return redirect("mfa_setup")
    stale = stale_auth_redirect(request, reverse("mfa_authenticator"))
    if stale:
        return stale
    replacing = user_has_totp(request.user)
    if request.method == "GET" or SESSION_NEW_TOTP not in request.session:
        # Verschlüsselt in der Sitzung auf dem Server, bis der Code bestätigt ist.
        request.session[SESSION_NEW_TOTP] = encrypt_secret(new_totp_secret())
    device = TotpDevice(user=request.user, secret=request.session[SESSION_NEW_TOTP])
    form = TotpConfirmForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if verify_totp(device, form.cleaned_data["token"]):
            with transaction.atomic():
                TotpDevice.objects.update_or_create(
                    user=request.user,
                    defaults={"secret": device.secret, "is_confirmed": True, "confirmed_at": timezone.now()},
                )
                _audit_mfa(request, "mfa.totp_replaced" if replacing else "mfa.totp_confirmed")
            del request.session[SESSION_NEW_TOTP]
            messages.success(
                request,
                _("Das neue Gerät gilt ab jetzt. Der alte Eintrag in der Authenticator-App ist ungültig.")
                if replacing
                else _("Authenticator-App wurde hinzugefügt."),
            )
            return redirect("mfa_setup")
        form.reject(_("Code ungültig. Bitte erneut scannen und prüfen."))
    return _totp_setup_page(request, device, form, {"managing": True, "replacing": replacing})


def _audit_mfa(request, action):
    membership = get_membership(request.user)
    audit(request.user, membership.station if membership else None, action, request.user)


def _qr_data_uri(payload: str) -> str:
    import base64
    import io

    import qrcode

    image = qrcode.make(payload, box_size=6, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


@require_POST
@personal_account_only
def mfa_disable(request):
    if not mfa_enabled() or not request.user.is_authenticated:
        return redirect("login")
    from .auth_session import stale_auth_redirect
    from .mfa import disable_all_mfa, disable_device
    from .webauthn_auth import user_has_passkey, webauthn_enabled

    with transaction.atomic():
        User.objects.select_for_update().only("pk").get(pk=request.user.pk)
        only_totp = request.POST.get("factor") == "totp"
        keeps_factor = only_totp and webauthn_enabled() and user_has_passkey(request.user)
        if mfa_required() and not keeps_factor:
            messages.error(request, _("MFA ist für diese Installation vorgeschrieben."))
            return redirect("mfa_setup")

        stale = stale_auth_redirect(request, reverse("mfa_setup"))
        if stale:
            return stale
        if only_totp:
            disable_device(request.user)
            _audit_mfa(request, "mfa.totp_removed")
            messages.success(request, _("Authenticator-App wurde entfernt."))
            return redirect("mfa_setup")
        disable_all_mfa(request.user)
        _audit_mfa(request, "mfa.disabled")
        messages.success(request, _("Zwei-Faktor-Authentifizierung wurde deaktiviert."))
        return redirect("more")


# --- Pinnwand (digitale Aushaenge) -----------------------------------------

PINBOARD_MANAGE_ROLES = {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}


@membership_required(CONTENT_ROLES)
@station_module_required("pinboard_enabled")
def pinboard(request):
    station = request.membership.station
    notes = (
        PinboardNote.objects.filter(station=station, is_archived=False)
        .select_related("author")
        .prefetch_related(Prefetch("attachments", queryset=PinboardAttachment.objects.defer("data")))
        .order_by("-is_pinned", "-updated_at")
    )
    can_manage = request.membership.role in PINBOARD_MANAGE_ROLES
    return render(
        request,
        "core/pinboard.html",
        {
            "page_obj": page_for(request, notes),
            "can_manage": can_manage,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("pinboard_enabled")
@require_http_methods(["GET", "POST"])
@once_per_form("pinboard")
def pinboard_create(request):
    form = PinboardNoteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        uploads, upload_error = read_uploads(request.FILES.getlist("attachments"))
        if upload_error:
            messages.error(request, upload_error)
            return render(request, "core/pinboard_form.html", {"form": form, "page_title": "Aushang anlegen"})
        note = create_pinboard_note(
            station=request.membership.station,
            author=request.user,
            title=form.cleaned_data["title"],
            body=form.cleaned_data["body"],
            category=form.cleaned_data["category"],
        )
        for upload in uploads:
            PinboardAttachment.objects.create(
                note=note,
                station=request.membership.station,
                filename=upload.name,
                content_type=upload.content_type,
                data=upload.data,
                size=upload.size,
                uploaded_by=request.user,
            )
        messages.success(request, _("Aushang wurde angelegt."))
        return redirect("pinboard")
    return render(
        request,
        "core/pinboard_form.html",
        {
            "form": form,
            "page_title": "Aushang anlegen",
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("pinboard_enabled")
@require_http_methods(["GET", "POST"])
def pinboard_edit(request, pk):
    note = get_object_or_404(PinboardNote, pk=pk, station=request.membership.station, is_archived=False)
    if not (request.membership.role in PINBOARD_MANAGE_ROLES or note.author_id == request.user.id):
        raise PermissionDenied
    form = PinboardNoteForm(request.POST or None, instance=note)
    if request.method == "POST" and form.is_valid():
        update_pinboard_note(
            note,
            actor=request.user,
            title=form.cleaned_data["title"],
            body=form.cleaned_data["body"],
            category=form.cleaned_data["category"],
        )
        messages.success(request, _("Aushang wurde aktualisiert."))
        return redirect("pinboard")
    return render(
        request,
        "core/pinboard_form.html",
        {
            "form": form,
            "page_title": "Aushang bearbeiten",
        },
    )


@membership_required(PINBOARD_MANAGE_ROLES)
@station_module_required("pinboard_enabled")
@require_POST
def pinboard_pin(request, pk):
    note = get_object_or_404(PinboardNote, pk=pk, station=request.membership.station, is_archived=False)
    set_pinboard_pin(note, actor=request.user, pinned=not note.is_pinned)
    return redirect("pinboard")


@membership_required(CONTENT_ROLES)
@station_module_required("pinboard_enabled")
@require_POST
def pinboard_archive(request, pk):
    note = get_object_or_404(PinboardNote, pk=pk, station=request.membership.station, is_archived=False)
    if not (request.membership.role in PINBOARD_MANAGE_ROLES or note.author_id == request.user.id):
        raise PermissionDenied
    archive_pinboard_note(note, actor=request.user)
    messages.success(request, _("Aushang wurde archiviert."))
    return redirect("pinboard")
