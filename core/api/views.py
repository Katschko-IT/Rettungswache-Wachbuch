"""Versioned JSON API for future open-source iOS/Android clients.

Auth style follows Paperless-ngx / Nextcloud app passwords:
Authorization: Token <secret>
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Callable
from datetime import timedelta
from functools import cmp_to_key, wraps

from django.conf import settings
from django.contrib.auth import authenticate
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from coffee.forms import CoffeeEntryForm, CoffeePaymentForm
from coffee.models import CoffeeEntry, CoffeeParticipant
from coffee.services import (
    NOT_CHARGED as COFFEE_NOT_CHARGED,
)
from coffee.services import (
    ensure_fees as coffee_ensure_fees,
)
from coffee.services import (
    fund_for as coffee_fund_for,
)
from coffee.services import (
    member_status as coffee_member_status,
)
from coffee.services import (
    month_start as coffee_month_start,
)
from coffee.services import (
    normalize_iban as coffee_normalize_iban,
)
from coffee.services import (
    payment_methods as coffee_payment_methods,
)
from coffee.services import (
    recent_self_report as coffee_recent_self_report,
)
from coffee.services import (
    station_today as coffee_station_today,
)
from coffee.services import (
    transfer_text as coffee_transfer_text,
)

from ..access import CONTENT_ROLES, get_membership
from ..chat_media import media_enabled
from ..errors import (
    ERROR_CODE_AUTH_REQUIRED,
    ERROR_CODE_CONFLICT,
    ERROR_CODE_FORBIDDEN,
    ERROR_CODE_NO_ACTIVE_MEMBERSHIP,
    ERROR_CODE_NOT_FOUND,
    ERROR_CODE_PAYLOAD_TOO_LARGE,
    ERROR_CODE_RATE_LIMIT,
    ERROR_CODE_SERVER_ERROR,
    ERROR_CODE_UNSUPPORTED_MEDIA_TYPE,
    ERROR_CODE_VALIDATION,
    json_error,
    log_exception,
)
from ..forms import CalendarEventForm, HandoverForm, HandoverStatusForm, PinboardNoteForm
from ..middleware import rate_limit_ip
from ..models import (
    ApiToken,
    CalendarEvent,
    Checklist,
    ChecklistDraft,
    HandoverEntry,
    Membership,
    PinboardNote,
)
from ..rate_limit import consume
from ..services import audit, change_handover_status, create_handover, create_pinboard_note
from ..version import APP_VERSION

API_VERSION = "v1"
TOKEN_PREFIX = "wb_"  # noqa: S105 – Präfix zum Erkennen von API-Tokens, kein Geheimnis


# Rate Limiting Configuration for API Endpoints
API_RATE_LIMITS = {
    "token": {"limit": 10, "window_seconds": 60},  # 10 requests per minute
    # Token-Ausgabe je Adresse, unabhängig vom Benutzernamen (siehe obtain_token).
    "token_address": {"limit": 30, "window_seconds": 60},
    "handovers_list": {"limit": 100, "window_seconds": 60},  # 100 requests per minute
    "handovers_create": {"limit": 30, "window_seconds": 60},  # 30 requests per minute
    "overview": {"limit": 60, "window_seconds": 60},  # 60 requests per minute
    "me": {"limit": 60, "window_seconds": 60},  # 60 requests per minute
    "account": {"limit": 60, "window_seconds": 60},  # eigenes Konto (core/api/account.py)
    "account_avatar": {"limit": 10, "window_seconds": 60},  # Bilder dekodieren kostet Rechenzeit
    "attachments": {"limit": 20, "window_seconds": 60},  # 20 uploads per minute
    # Offene Unterhaltungen fragen alle 3 Sekunden (20 je Minute und Fenster); der
    # eigene Zähler lässt Platz für sechs Fenster und den übrigen Anfragen ihre Grenze.
    "chat_state": {"limit": 120, "window_seconds": 60},
    "default": {"limit": 120, "window_seconds": 60},  # 120 requests per minute
}


def api_rate_limit(bucket: str, get_key: Callable | None = None):
    """Decorator to apply rate limiting to API endpoints.

    Args:
        bucket: The rate limit bucket name
        get_key: Function to extract rate limit key from request (default: IP address)
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(request, *args, **kwargs):
            # Get rate limit configuration
            config = API_RATE_LIMITS.get(bucket, API_RATE_LIMITS["default"])
            limit = config["limit"]
            window_seconds = config["window_seconds"]

            # Angemeldete Anfragen pro Person zählen: Hinter NAT teilen sich
            # alle Handys einer Wache eine IP.
            if get_key:
                raw_key = get_key(request)
            elif getattr(request, "user", None) is not None and request.user.is_authenticated:
                raw_key = f"user:{request.user.pk}"
            else:
                raw_key = rate_limit_ip(request)

            if not consume(bucket, raw_key, limit=limit, window_seconds=window_seconds):
                response = _json_error(
                    request,
                    "Zu viele Anfragen. Bitte später erneut versuchen.",
                    status=429,
                    code=ERROR_CODE_RATE_LIMIT,
                )
                response["Retry-After"] = str(window_seconds)
                return response

            return view_func(request, *args, **kwargs)

        wrapped_view._api_rate_limited = True
        return wrapped_view

    return decorator


DEFAULT_TOKEN_TTL_DAYS = 90
TOKEN_LAST_USED_RESOLUTION = timedelta(minutes=1)
WRITE_ROLES = {Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN}
# Stände und Buchungen anderer Personen: nur der Kassenwart (docs/KAFFEEKASSE.md).
CASHIER_ROLES = {Membership.Role.CASHIER}
DEFAULT_MOBILE_SCOPES = [
    "read:me",
    "write:me",
    "read:handovers",
    "write:handovers",
    "read:calendar",
    "write:calendar",
    "read:coffee",
    "write:coffee",
    "read:checklists",
    "write:checklists",
    "read:chat",
    "write:chat",
    "read:pinboard",
    "write:pinboard",
    "read:tasks",
    "write:tasks",
]


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_token() -> tuple[str, str, str]:
    """Return (raw_token, token_hash, display_prefix)."""
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return raw, hash_api_token(raw), raw[:11]


def default_token_expiry():
    return timezone.now() + timedelta(days=DEFAULT_TOKEN_TTL_DAYS)


def _json_error(request, message, status=400, code=None, **extra):
    """Liefert eine kanonische JSON-Fehlerantwort mit Korrelations-ID.

    Bestehende Aufrufer verwenden ``message`` als Klartext. Der ``code``
    wird aus dem HTTP-Statuscode abgeleitet, wenn er fehlt.
    """
    status_to_code = {
        400: ERROR_CODE_VALIDATION,
        401: ERROR_CODE_AUTH_REQUIRED,
        403: ERROR_CODE_FORBIDDEN,
        404: ERROR_CODE_NOT_FOUND,
        409: ERROR_CODE_CONFLICT,
        413: ERROR_CODE_PAYLOAD_TOO_LARGE,
        415: ERROR_CODE_UNSUPPORTED_MEDIA_TYPE,
        422: ERROR_CODE_VALIDATION,
        429: ERROR_CODE_RATE_LIMIT,
    }
    resolved_code = code or status_to_code.get(status, "server_error")
    return json_error(
        request,
        resolved_code,
        message=message,
        status=status,
        extra=extra or None,
    )


def _api_get_or_404(request, model, **kwargs):
    """Return (obj, None) or (None, JsonResponse 404) for API clients."""
    obj = model.objects.filter(**kwargs).first()
    if obj is None:
        return None, _json_error(request, "Nicht gefunden.", status=404)
    return obj, None


def _parse_json(request):
    """JSON-Objekt aus dem Request-Körper; alles andere (Liste, Zahl, kaputt) ist None."""
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except UnicodeDecodeError, json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _token_rate_limit_key(request):
    """Rate-limit key for the /token/ endpoint: client IP plus attempted username.

    openapi_v1.yaml documents /token/ as an ``application/json`` POST, in which
    case ``request.POST`` is empty and the username only exists in the JSON
    body. Read the JSON body too so the per-account bucket is honoured for both
    JSON and form-encoded clients; otherwise the key collapses to IP-only and
    the documented per-username limiting silently disappears.
    """
    username = (request.POST.get("username") or "").strip()
    if not username:
        body = _parse_json(request)
        if isinstance(body, dict):
            username = str(body.get("username") or "").strip()
    return f"{rate_limit_ip(request)}|{username}"


def _extract_bearer_token(request):
    header = request.META.get("HTTP_AUTHORIZATION", "")
    if not header:
        return None
    parts = header.split(None, 1)
    if len(parts) != 2:
        return None
    scheme, value = parts[0].lower(), parts[1].strip()
    if scheme in {"token", "bearer"} and value:
        return value
    return None


def resolve_api_token(raw_token: str):
    if not raw_token or len(raw_token) > 200:
        return None
    digest = hash_api_token(raw_token)
    token = (
        ApiToken.objects.select_related("user").filter(token_hash=digest, is_active=True, user__is_active=True).first()
    )
    if token is None:
        # Constant-time-ish miss path
        hmac.compare_digest(digest, "0" * 64)
        return None
    if token.expires_at and token.expires_at <= timezone.now():
        return None
    return token


DEMO_NO_APP_ACCESS = "In der Demo gibt es keine App-Zugänge."


def _is_demo_account(user) -> bool:
    """Konto einer Demo-Wache der öffentlichen Demo.

    App-Tokens überdauern die Sitzung, und Token-Anfragen laufen an der
    Demo-Middleware vorbei (Änderungs-/Upload-Grenzen, gesperrte Bereiche).
    """
    from ..demo_sandbox import sandbox_enabled, sandbox_for_user

    return sandbox_enabled() and sandbox_for_user(user) is not None


def api_token_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        raw = _extract_bearer_token(request)
        if not raw:
            return _json_error(request, "Authentifizierung erforderlich.", status=401)
        token = resolve_api_token(raw)
        if token is None:
            return _json_error(request, "Ungültiges oder widerrufenes API-Token.", status=401)
        membership = get_membership(token.user)
        if membership is None:
            return _json_error(request, "Kein aktiver Wachenzugang.", status=403, code=ERROR_CODE_NO_ACTIVE_MEMBERSHIP)
        if _is_demo_account(token.user):
            return _json_error(request, DEMO_NO_APP_ACCESS, status=403)
        from ..mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa

        if mfa_enabled() and mfa_required(membership.station) and not user_has_confirmed_mfa(token.user):
            return _json_error(
                request,
                "MFA ist verpflichtend. Bitte zuerst die Zwei-Faktor-Anmeldung unter /konto/mfa/ einrichten.",
                status=403,
                code="mfa_setup_required",
            )
        if not getattr(view, "_api_rate_limited", False):
            default_limit = API_RATE_LIMITS["default"]
            if not consume(
                "default",
                f"user:{token.user.pk}",
                limit=default_limit["limit"],
                window_seconds=default_limit["window_seconds"],
            ):
                response = _json_error(
                    request,
                    "Zu viele Anfragen. Bitte später erneut versuchen.",
                    status=429,
                    code=ERROR_CODE_RATE_LIMIT,
                )
                response["Retry-After"] = str(default_limit["window_seconds"])
                return response
        # „Zuletzt genutzt“ minutengenau: Ein Schreibzugriff pro Lese-Anfrage
        # erzeugt bei vielen Handys einer Wache nur Sperren ohne Mehrwert.
        now = timezone.now()
        if token.last_used_at is None or now - token.last_used_at >= TOKEN_LAST_USED_RESOLUTION:
            ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
        request.user = token.user
        request.membership = membership
        request.api_token = token
        return view(request, *args, **kwargs)

    return wrapped


def _scope_allowed(token: ApiToken, scope: str) -> bool:
    scopes = token.scopes or []
    return scope in scopes


@csrf_exempt
@require_GET
@api_rate_limit("default")
def api_root(request):
    return JsonResponse(
        {
            "ok": True,
            "name": getattr(settings, "APP_NAME", "Wachbuch"),
            "app_version": APP_VERSION,
            "api_version": API_VERSION,
            "authentication": ["Token", "Bearer"],
            "docs": "/api/v1/openapi.yaml",
            "endpoints": {
                "token": "/api/v1/token/",
                "token_revoke": "/api/v1/token/",
                "anmeldung": "/api/v1/anmeldung/",
                "me": "/api/v1/me/",
                "me_profile": "/api/v1/me/profil/",
                "me_avatar": "/api/v1/me/profilbild/",
                "me_password": "/api/v1/me/passwort/",
                "status": "/api/v1/status/",
                "uebersicht": "/api/v1/uebersicht/",
                "handovers": "/api/v1/handovers/",
                "uebergaben": "/api/v1/uebergaben/",
                "kalender": "/api/v1/kalender/",
                "kaffeekasse": "/api/v1/kaffeekasse/",
                "checklisten": "/api/v1/checklisten/",
                "aufgaben": "/api/v1/aufgaben/",
                "chat": "/api/v1/chat/",
                "chat_media": "/api/v1/chat/media/",
                "chat_overview": "/api/v1/chat/overview/",
                "chat_state": "/api/v1/chat/state/",
                "chat_identity": "/api/v1/chat/identity/",
                "post": "/api/v1/post/",
                "pinnwand": "/api/v1/pinnwand/",
                "openapi": "/api/v1/openapi.yaml",
            },
            "mobile_clients": {
                "status": "unified",
                "repo": "https://github.com/Katschko-IT/Wachbuch-Client",
                "notes": "Widerrufbare App-Tokens (wb_…) plus deutsche Alias-Pfade aus PR#12.",
            },
        }
    )


@csrf_exempt
@require_GET
@api_rate_limit("default")
def openapi_spec(request):
    from pathlib import Path

    path = Path(__file__).resolve().parent / "openapi_v1.yaml"
    return HttpResponse(path.read_text(encoding="utf-8"), content_type="application/yaml; charset=utf-8")


@csrf_exempt
@require_POST
@api_rate_limit("token")
def pairing_exchange(request):
    """Kopplung am Wachenterminal: Einmalcode aus dem QR → App-Token.

    Der Code entsteht nur in einer angemeldeten Sitzung (Terminal-PIN oder
    Web), gilt 120 Sekunden und genau einmal (core/terminal.py).
    """
    from ..terminal import consume_pairing, terminal_enabled

    if not terminal_enabled():
        return _json_error(request, "Kopplung ist auf diesem Server nicht aktiviert.", status=404)
    body = _parse_json(request) or {}
    membership = consume_pairing(str(body.get("code") or ""))
    if membership is None:
        return _json_error(request, "Kopplungscode ist ungültig oder abgelaufen.", status=401)
    user = membership.user
    if _is_demo_account(user):
        return _json_error(request, DEMO_NO_APP_ACCESS, status=403)
    from ..mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa

    if mfa_enabled() and mfa_required(membership.station) and not user_has_confirmed_mfa(user):
        return _json_error(
            request,
            "MFA ist verpflichtend. Bitte zuerst die Zwei-Faktor-Anmeldung unter /konto/mfa/ einrichten.",
            status=403,
            code="mfa_setup_required",
        )
    label = str(body.get("label") or "Mobile App (Terminal-Kopplung)").strip()[:120]
    expires_at = default_token_expiry()
    raw, token_hash, prefix = generate_api_token()
    token = ApiToken.objects.create(
        user=user,
        label=label,
        token_prefix=prefix,
        token_hash=token_hash,
        scopes=list(DEFAULT_MOBILE_SCOPES),
        expires_at=expires_at,
    )
    audit(
        user,
        membership.station,
        "api.token_created",
        token,
        {
            "fields": ["label", "scopes", "expires_at"],
            "via": "terminal.pairing",
        },
    )
    return JsonResponse(
        {
            "ok": True,
            "token": raw,
            "token_prefix": prefix,
            "api_version": API_VERSION,
            "expires_in": DEFAULT_TOKEN_TTL_DAYS * 24 * 3600,
            "expires_at": expires_at.isoformat(),
            "has_membership": True,
            "station": membership.station.name,
            "role": membership.role,
        }
    )


@csrf_exempt
@require_http_methods(["POST", "DELETE"])
def token_endpoint(request):
    """POST mints a token; DELETE revokes the token presented in Authorization."""
    if request.method == "DELETE":
        return revoke_current_token(request)
    return obtain_token(request)


@csrf_exempt
@require_POST
# Zuerst je Adresse: Mit wechselnden Benutzernamen bekäme sonst jede Anfrage
# einen frischen Zähler (und eine eigene Zeile in RateLimit).
@api_rate_limit("token_address", get_key=rate_limit_ip)
@api_rate_limit("token", get_key=_token_rate_limit_key)
def obtain_token(request):
    """Paperless-style token exchange: username + password → API token."""
    body = _parse_json(request)
    if body is None:
        # also accept form-encoded like Paperless
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        label = (request.POST.get("label") or "Mobile App").strip()[:120]
    else:
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        label = str(body.get("label") or "Mobile App").strip()[:120]
    if not username or not password:
        return _json_error(request, "Benutzername und Passwort erforderlich.")
    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active:
        return _json_error(request, "Anmeldung fehlgeschlagen.", status=401)
    membership = get_membership(user)
    if membership is None:
        return _json_error(request, "Kein aktiver Wachenzugang.", status=403, code=ERROR_CODE_NO_ACTIVE_MEMBERSHIP)
    if _is_demo_account(user):
        # Z. B. ein in der Demo angelegtes Teammitglied mit Passwort.
        return _json_error(request, DEMO_NO_APP_ACCESS, status=403)
    from ..mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa

    if user_has_confirmed_mfa(user):
        return _json_error(
            request,
            "Für dieses Konto ist MFA aktiv. Bitte ein App-Token unter /konto/api/ erzeugen.",
            status=403,
            code="mfa_required",
        )
    if mfa_enabled() and mfa_required(membership.station):
        return _json_error(
            request,
            "MFA ist verpflichtend. Bitte zuerst die Zwei-Faktor-Anmeldung unter /konto/mfa/ einrichten.",
            status=403,
            code="mfa_setup_required",
        )
    from axes.utils import reset as axes_reset

    axes_reset(username=username)
    expires_at = default_token_expiry()
    raw, token_hash, prefix = generate_api_token()
    token = ApiToken.objects.create(
        user=user,
        label=label or "Mobile App",
        token_prefix=prefix,
        token_hash=token_hash,
        scopes=list(DEFAULT_MOBILE_SCOPES),
        expires_at=expires_at,
    )
    audit(
        user,
        membership.station,
        "api.token_created",
        token,
        {
            "fields": ["label", "scopes", "expires_at"],
            "via": "api.token",
        },
    )
    return JsonResponse(
        {
            "ok": True,
            "token": raw,
            "token_prefix": prefix,
            "api_version": API_VERSION,
            "expires_in": DEFAULT_TOKEN_TTL_DAYS * 24 * 3600,
            "expires_at": expires_at.isoformat(),
            "has_membership": True,
            "station": membership.station.name,
            "role": membership.role,
        }
    )


@api_rate_limit("default")
def revoke_current_token(request):
    """Deactivate only the presented app token. Logout remains possible offline.

    Bewusst ohne Mitgliedschaftsprüfung: Auch wer keinen aktiven Wachenzugang
    mehr hat, muss sein eigenes Token beim Abmelden widerrufen können.
    """
    raw = _extract_bearer_token(request)
    if not raw:
        return _json_error(request, "Authentifizierung erforderlich.", status=401)
    token = resolve_api_token(raw)
    if token is None:
        return _json_error(request, "Ungültiges oder widerrufenes API-Token.", status=401)
    membership = get_membership(token.user)
    updated = ApiToken.objects.filter(pk=token.pk, is_active=True).update(is_active=False)
    if updated:
        audit(
            token.user,
            membership.station if membership else None,
            "api.token_revoked",
            token.user,
            {
                "fields": ["is_active"],
                "via": "api.token",
                "token_prefix": token.token_prefix,
            },
        )
    return JsonResponse({"ok": True, "revoked": True})


@csrf_exempt
@require_GET
@api_token_required
@api_rate_limit("me")
def me(request):
    if not _scope_allowed(request.api_token, "read:me"):
        return _json_error(request, "Scope read:me fehlt.", status=403)
    membership = request.membership
    station = membership.station
    return JsonResponse(
        {
            "ok": True,
            "api_version": API_VERSION,
            "user": {
                "id": request.user.id,
                "username": request.user.username,
                "first_name": request.user.first_name,
                "last_name": request.user.last_name,
            },
            "membership": {
                "role": membership.role,
                "role_label": membership.get_role_display(),
                "station": {
                    "id": station.id,
                    "name": station.name,
                    "slug": station.slug,
                    "modules": {
                        "calendar": station.calendar_enabled,
                        "chat": station.chat_enabled,
                        "chat_media": media_enabled(station),
                        "chat_plus": station.chat_enabled,
                        "task_board": station.tasks_enabled,
                        "tasks": station.tasks_enabled,
                        "coffee": station.coffee_enabled,
                        "feeds": station.feeds_enabled,
                        "birthdays": station.birthdays_enabled,
                        "holidays": station.holidays_enabled,
                        "holiday_state": station.holiday_state,
                        "weather": station.weather_enabled,
                        "checklists": station.checklists_enabled,
                        "pinboard": station.pinboard_enabled,
                    },
                },
            },
            "token": {
                "id": request.api_token.id,
                "label": request.api_token.label,
                "prefix": request.api_token.token_prefix,
                "scopes": request.api_token.scopes,
                "expires_at": request.api_token.expires_at.isoformat() if request.api_token.expires_at else None,
            },
        }
    )


def _person(user):
    return {
        "id": user.pk,
        "username": user.username,
        "display_name": user.get_full_name() or user.username,
    }


def _handover_response_json(response):
    return {
        "id": response.pk,
        "handover_id": response.handover_id,
        "kind": response.kind,
        "kind_label": str(response.get_kind_display()),
        "note": response.note,
        "by": response.user.username,
        "display_name": response.user.get_full_name() or response.user.username,
        "at": response.created_at.isoformat(),
    }


def _previous_shift_open_json(previous_open):
    return {
        "handovers": [
            {
                "id": item.pk,
                "title": item.title,
                "category": item.category,
                "priority": item.priority,
                "status": item.status,
                "updated_at": item.updated_at.isoformat(),
            }
            for item in previous_open["handovers"]
        ],
        "vehicle_defects": [
            {
                "id": defect.pk,
                "title": defect.title,
                "priority": defect.priority,
                "status": defect.status,
                "vehicle_id": defect.vehicle_id,
                "vehicle_call_sign": defect.vehicle.call_sign if defect.vehicle_id and defect.vehicle else "",
                "created_at": defect.created_at.isoformat(),
            }
            for defect in previous_open["vehicle_defects"]
        ],
    }


def _handover_json(item, *, detail=False, responses=None, previous_open=None):
    from ..paper_backfill import iso_utc

    data = {
        "id": item.pk,
        "title": item.title,
        "category": item.category,
        "priority": item.priority,
        "status": item.status,
        "open_for_next_shift": item.open_for_next_shift,
        "updated_at": item.updated_at.isoformat(),
    }
    # Nachtrag vom Papierbogen: Ereigniszeit laut Bogen, sonst null (0.28).
    data["is_paper_backfill"] = item.is_paper_backfill
    data["occurred_at"] = iso_utc(item.occurred_at) if item.is_paper_backfill else None
    if detail:
        data["details"] = item.details
        data["created_at"] = item.created_at.isoformat()
        data["author"] = _person(item.author) if item.author_id else None
        data["version"] = item.version
        if responses is not None:
            data["responses"] = [_handover_response_json(response) for response in responses]
        if previous_open is not None:
            data["open_from_previous_shift"] = _previous_shift_open_json(previous_open)
    return data


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
@api_rate_limit("handovers_list")
def handovers_list(request):
    if request.method == "POST":
        return handover_create(request)
    if not _scope_allowed(request.api_token, "read:handovers"):
        return _json_error(request, "Scope read:handovers fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf Übergaben.", status=403)
    from ..shift_band import previous_shift_open_items

    station = request.membership.station
    qs = (
        HandoverEntry.objects.filter(station=station)
        .exclude(status=HandoverEntry.Status.DONE)
        .order_by("-updated_at", "-pk")
    )
    limit = _bounded_int(request.GET.get("limit"), default=50, minimum=1, maximum=200)
    offset = _bounded_int(request.GET.get("offset"), default=0, minimum=0, maximum=10**6)
    total = qs.count()
    results = [_handover_json(item) for item in qs[offset : offset + limit]]
    return JsonResponse(
        {
            "ok": True,
            "api_version": API_VERSION,
            "count": total,
            "results": results,
            "open_from_previous_shift": _previous_shift_open_json(previous_shift_open_items(station)),
            "next": _page_path(request, offset + limit, limit) if offset + limit < total else None,
            "previous": _page_path(request, max(0, offset - limit), limit) if offset > 0 else None,
        }
    )


def _bounded_int(raw, *, default, minimum, maximum):
    try:
        value = int(raw)
    except TypeError, ValueError:
        return default
    return min(max(value, minimum), maximum)


def _page_path(request, offset, limit):
    query = request.GET.copy()
    query["offset"] = str(offset)
    query["limit"] = str(limit)
    return f"{request.path}?{query.urlencode()}"


@csrf_exempt
@require_GET
def api_status(request):
    """Auth-optional status for clients (German alias: /status/)."""
    raw = _extract_bearer_token(request)
    authenticated = False
    has_membership = False
    station_name = None
    role = None
    if raw:
        token = resolve_api_token(raw)
        if token is not None:
            authenticated = True
            membership = get_membership(token.user)
            if membership is not None:
                has_membership = True
                station_name = membership.station.name
                role = membership.role
    elif request.user.is_authenticated:
        authenticated = True
        membership = get_membership(request.user)
        if membership is not None:
            has_membership = True
            station_name = membership.station.name
            role = membership.role
    payload = {
        "ok": True,
        "api_version": API_VERSION,
        "app_version": APP_VERSION,
        "authenticated": authenticated,
        "has_membership": has_membership,
    }
    if station_name is not None:
        payload["station"] = station_name
        payload["role"] = role
    return JsonResponse(payload)


@csrf_exempt
@require_GET
@api_token_required
@api_rate_limit("overview")
def overview(request):
    """Dashboard summary (German alias: /uebersicht/)."""
    if not _scope_allowed(request.api_token, "read:me"):
        return _json_error(request, "Scope read:me fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf die Übersicht.", status=403)
    station = request.membership.station
    handovers = {"open_count": 0, "urgent_count": 0, "items": []}
    if _scope_allowed(request.api_token, "read:handovers"):
        open_qs = HandoverEntry.objects.filter(station=station).exclude(status=HandoverEntry.Status.DONE)
        handovers = {
            "open_count": open_qs.count(),
            "urgent_count": open_qs.filter(priority=HandoverEntry.Priority.URGENT).count(),
            "items": [_handover_json(item) for item in open_qs.order_by("-updated_at")[:5]],
        }
    return JsonResponse(
        {
            "ok": True,
            "api_version": API_VERSION,
            "station": {"id": station.id, "name": station.name, "slug": station.slug},
            "role": request.membership.role,
            "role_label": request.membership.get_role_display(),
            "modules": {
                "calendar": station.calendar_enabled,
                "chat": station.chat_enabled,
                "chat_media": media_enabled(station),
                # Funktionen aus ADR-0005; Server vor 0.30 kennen den Schalter nicht.
                "chat_plus": station.chat_enabled,
                # Aufgaben lesen und abhaken nach ADR-0007 (core/api/tasks.py).
                "task_board": station.tasks_enabled,
                "tasks": station.tasks_enabled,
                "coffee": station.coffee_enabled,
                "feeds": station.feeds_enabled,
                "birthdays": station.birthdays_enabled,
                "holidays": station.holidays_enabled,
                "holiday_state": station.holiday_state,
                "weather": station.weather_enabled,
                "checklists": station.checklists_enabled,
                "pinboard": station.pinboard_enabled,
            },
            "handovers": handovers,
        }
    )


def handover_create(request):
    if not _scope_allowed(request.api_token, "write:handovers"):
        return _json_error(request, "Scope write:handovers fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle darf keine Übergaben anlegen.", status=403)
    body = _parse_json(request)
    if body is None:
        return _json_error(request, "JSON-Körper erwartet.")
    from ..paper_backfill import can_backfill, json_backfill_type_errors

    # Falsche JSON-Typen (Zahl, Liste, Objekt) gibt das Formular nicht sauber
    # zurück; sie werden vorher mit 422 und Feldfehler abgewiesen.
    type_errors = json_backfill_type_errors(body)
    if type_errors:
        return _json_error(request, "Eingaben sind ungültig.", status=422, fields=type_errors)
    # Das Dienstkonto des Wachenterminals trägt nichts nach (422 mit Hinweis).
    form = HandoverForm(body, allow_backfill=can_backfill(request.user))
    if not form.is_valid():
        return _json_error(
            request,
            "Eingaben sind ungültig.",
            status=422,
            fields=form.errors,
        )
    handover = create_handover(form, request.membership)
    return JsonResponse({"ok": True, **_handover_json(handover, detail=True)}, status=201)


@csrf_exempt
@require_GET
@api_token_required
def handover_detail(request, pk):
    if not _scope_allowed(request.api_token, "read:handovers"):
        return _json_error(request, "Scope read:handovers fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf Übergaben.", status=403)
    from ..shift_band import previous_shift_open_items
    from ..wachalltag_models import HandoverResponse

    station = request.membership.station
    handover, err = _api_get_or_404(request, HandoverEntry, pk=pk, station=station)
    if err:
        return err
    responses = list(HandoverResponse.objects.filter(handover=handover, station=station).select_related("user"))
    previous_open = previous_shift_open_items(station, exclude_handover_id=handover.pk)
    return JsonResponse(
        {
            "ok": True,
            **_handover_json(handover, detail=True, responses=responses, previous_open=previous_open),
        }
    )


@csrf_exempt
@require_POST
@api_token_required
def handover_set_status(request, pk):
    if not _scope_allowed(request.api_token, "write:handovers"):
        return _json_error(request, "Scope write:handovers fehlt.", status=403)
    if request.membership.role not in WRITE_ROLES:
        return _json_error(request, "Rolle darf den Status nicht ändern.", status=403)
    handover, err = _api_get_or_404(request, HandoverEntry, pk=pk, station=request.membership.station)
    if err:
        return err
    body = _parse_json(request) or {}
    form = HandoverStatusForm(body, instance=handover)
    if not form.is_valid():
        return _json_error(
            request,
            "Status ungültig.",
            status=422,
            fields=form.errors,
        )
    updated = change_handover_status(handover, form.cleaned_data["status"], request.membership)
    return JsonResponse({"ok": True, **_handover_json(updated, detail=True)})


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def calendar_api(request):
    station = request.membership.station
    if not station.calendar_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:calendar"):
            return _json_error(request, "Scope write:calendar fehlt.", status=403)
        if request.membership.role not in WRITE_ROLES:
            return _json_error(request, "Rolle darf keine Termine anlegen.", status=403)
        body = _parse_json(request)
        if body is None:
            return _json_error(request, "JSON-Körper erwartet.")
        form = CalendarEventForm(body)
        if not form.is_valid():
            return _json_error(
                request,
                "Termin ist ungültig.",
                status=422,
                fields=form.errors,
            )
        try:
            with transaction.atomic():
                event = form.save(commit=False)
                event.station = station
                event.created_by = request.user
                event.full_clean()
                event.save()
                audit(
                    request.user,
                    station,
                    "calendar.created",
                    event,
                    {
                        "fields": ["title", "description", "starts_at", "ends_at"],
                    },
                )
        except DjangoValidationError as exc:
            return _json_error(
                request,
                "Termin ist ungültig.",
                status=422,
                fields=getattr(exc, "message_dict", {"__all__": exc.messages}),
            )
        return JsonResponse(
            {
                "ok": True,
                "id": event.pk,
                "title": event.title,
                "starts_at": event.starts_at.isoformat(),
                "ends_at": event.ends_at.isoformat() if event.ends_at else None,
            },
            status=201,
        )

    if not _scope_allowed(request.api_token, "read:calendar"):
        return _json_error(request, "Scope read:calendar fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf den Kalender.", status=403)
    # Laufende Termine gehören dazu: maßgeblich ist das Ende, nicht der Beginn.
    events = CalendarEvent.objects.filter(station=station, ends_at__gte=timezone.now()).order_by("starts_at")[:30]
    return JsonResponse(
        {
            "ok": True,
            "results": [
                {
                    "id": event.pk,
                    "title": event.title,
                    "description": event.description,
                    "starts_at": event.starts_at.isoformat(),
                    "ends_at": event.ends_at.isoformat() if event.ends_at else None,
                }
                for event in events
            ],
        }
    )


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def coffee_api(request):
    station = request.membership.station
    if not station.coffee_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:coffee"):
            return _json_error(request, "Scope write:coffee fehlt.", status=403)
        if request.membership.role not in CASHIER_ROLES:
            return _json_error(request, "Rolle darf die Kasse nicht buchen.", status=403)
        body = _parse_json(request)
        if body is None:
            return _json_error(request, "JSON-Körper erwartet.")
        form = CoffeeEntryForm(body, station=station)
        if not form.is_valid():
            return _json_error(
                request,
                "Buchung ist ungültig.",
                status=422,
                fields=form.errors,
            )
        with transaction.atomic():
            entry = CoffeeEntry.objects.create(station=station, created_by=request.user, **form.entry_kwargs())
            audit(
                request.user,
                station,
                "coffee.entry_created",
                entry,
                {
                    "fields": ["member", "amount_cents", "reason", "method"],
                },
            )
        return JsonResponse(
            {
                "ok": True,
                "id": entry.pk,
                "member": _person(entry.member),
                "amount_euros": entry.amount_euros,
                "reason": entry.reason,
                "created_at": entry.created_at.isoformat(),
            },
            status=201,
        )

    if not _scope_allowed(request.api_token, "read:coffee"):
        return _json_error(request, "Scope read:coffee fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf die Kaffeekasse.", status=403)
    qs = CoffeeEntry.objects.filter(station=station).select_related("member")
    if request.membership.role not in CASHIER_ROLES:
        qs = qs.filter(member=request.user)
    total = qs.aggregate(total=Sum("amount_cents"))["total"] or 0
    results = [
        {
            "id": entry.pk,
            "member": _person(entry.member),
            "amount_euros": entry.amount_euros,
            "reason": entry.reason,
            "created_at": entry.created_at.isoformat(),
        }
        for entry in qs.order_by("-created_at")[:50]
    ]
    # scope sagt dem Client, ob der Saldo die Wache oder nur die eigenen Buchungen meint.
    scope = "station" if request.membership.role in CASHIER_ROLES else "own"
    return JsonResponse(
        {
            "ok": True,
            "balance_euros": total / 100,
            "scope": scope,
            "results": results,
            **_coffee_own_payload(request, station),
        }
    )


def _coffee_own_payload(request, station):
    """Eigener Monatsstand und Zahlungswege – für jede Person, unabhängig von scope."""
    fund = coffee_fund_for(station)
    coffee_ensure_fees(station)
    own = coffee_member_status(station, request.user)
    current = coffee_month_start(coffee_station_today(station))
    participant = CoffeeParticipant.objects.filter(station=station, user=request.user).first()
    suggested = own.open_cents or fund.monthly_fee_cents
    return {
        "monthly_fee_euros": fund.monthly_fee_cents / 100,
        "own": {
            "participant": participant is not None,
            "open_euros": own.open_cents / 100,
            "credit_euros": own.credit_cents / 100,
            "months": [
                {"month": m.period.strftime("%Y-%m"), "status": m.status, "open_euros": m.remaining_cents / 100}
                for m in own.recent(current, 12)
                if m.status != COFFEE_NOT_CHARGED
            ],
        },
        # Für „Ich habe bezahlt“ und die Überweisung in der App.
        "payment": {
            "methods": [str(method) for method in coffee_payment_methods(station)],
            "suggested_euros": suggested / 100,
            "iban": coffee_normalize_iban(station.iban) if station.iban else "",
            "bic": station.bic,
            "account_holder": (fund.account_holder or station.name) if station.iban else "",
            "transfer_text": coffee_transfer_text(station, request.user),
            "paypal_me_url": station.paypal_me_url,
            "wero_link": station.wero_link,
            "note": station.payment_note,
        },
    }


@csrf_exempt
@require_POST
@api_token_required
def coffee_paid_api(request):
    """„Ich habe bezahlt“ aus der App – wie das Kreuz in der Mappe (nur eigene Zahlung)."""
    station = request.membership.station
    if not station.coffee_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    if not _scope_allowed(request.api_token, "write:coffee"):
        return _json_error(request, "Scope write:coffee fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf die Kaffeekasse.", status=403)
    body = _parse_json(request)
    if body is None:
        return _json_error(request, "JSON-Körper erwartet.")
    form = CoffeePaymentForm(
        {"method": body.get("method"), "amount_eur": body.get("amount_euros"), "note": body.get("note") or ""},
        methods=coffee_payment_methods(station),
    )
    if not form.is_valid():
        return _json_error(request, "Zahlung ist ungültig.", status=422, fields=form.errors)
    method = form.cleaned_data["method"]
    note = form.cleaned_data["note"]
    reason = _("Selbst eingetragen: %(method)s") % {"method": CoffeeEntry.Method(method).label}
    if note:
        reason = f"{reason} – {note}"
    reason = reason[:200]
    with transaction.atomic():
        # Wiederholt die App die Anfrage (wackliges Netz), gilt die erste Buchung.
        entry = coffee_recent_self_report(
            station,
            request.user,
            amount_cents=form.amount_cents(),
            method=method,
            reason=reason,
        )
        duplicate = entry is not None
        if not duplicate:
            entry = CoffeeEntry.objects.create(
                station=station,
                member=request.user,
                amount_cents=form.amount_cents(),
                reason=reason,
                kind=CoffeeEntry.Kind.PAYMENT,
                method=method,
                created_by=request.user,
            )
            audit(request.user, station, "coffee.payment_reported", entry, {"fields": ["amount_cents", "method"]})
    return JsonResponse(
        {"ok": True, "id": entry.pk, "duplicate": duplicate, **_coffee_own_payload(request, station)},
        status=201,
    )


def _checklist_item_json(item):
    return {
        "id": item.pk,
        "text": item.text,
        "position": item.position,
        "required": bool(item.is_required),
        "unit": item.measurement_unit,
        "min": None if item.min_value is None else str(item.min_value),
        "max": None if item.max_value is None else str(item.max_value),
        "measurement": item.has_measurement,
    }


def _checklist_draft_json(draft):
    if draft is None:
        return None
    return {
        "id": draft.pk,
        "note": draft.note,
        "item_results": draft.item_results,
        "created_at": draft.created_at.isoformat(),
        "updated_at": draft.updated_at.isoformat(),
        "updated_by": _person(draft.updated_by)["display_name"],
    }


def _checklist_run_json(run, *, created=(), linked=()):
    return {
        "ok": True,
        "id": run.pk,
        "checklist": run.checklist_id,
        "is_draft": False,
        "item_results": run.item_results,
        "defects_created": [defect.pk for defect in created],
        "defects_linked": [defect.pk for defect in linked],
        "completed_by": _person(run.completed_by),
        "created_at": run.created_at.isoformat(),
        "occurred_at": run.occurred_at.isoformat() if run.occurred_at else None,
        "is_paper_backfill": run.is_paper_backfill,
    }


def _checklist_access_error(request, *, write):
    station = request.membership.station
    if not station.checklists_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    scope = "write:checklists" if write else "read:checklists"
    if not _scope_allowed(request.api_token, scope):
        return _json_error(request, f"Scope {scope} fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        message = "Rolle darf Checklisten nicht abschließen." if write else "Rolle hat keinen Zugriff auf Checklisten."
        return _json_error(request, message, status=403)
    return None


def _terminal_refusal(request, checklist, *, backfill=False):
    """Das Dienstkonto „Wachenterminal“ schließt keine Läufe mit Nachweischarakter ab und trägt nichts nach."""
    from ..terminal import is_service_user

    if (checklist.requires_personal_login or backfill) and is_service_user(request.user):
        return _json_error(
            request,
            _("Checklisten mit Nachweischarakter sind am Wachenterminal gesperrt. Bitte persönlich anmelden."),
            status=403,
        )
    return None


@csrf_exempt
@require_GET
@api_token_required
def checklists_api(request):
    from ..checklists_service import latest_runs

    station = request.membership.station
    if error := _checklist_access_error(request, write=False):
        return error
    lists = list(Checklist.objects.filter(station=station, is_active=True).prefetch_related("items"))
    latest = latest_runs(lists)
    drafts = {
        draft.checklist_id: draft
        for draft in ChecklistDraft.objects.filter(station=station, checklist__in=lists).select_related("updated_by")
    }
    results = []
    for checklist in lists:
        last = latest.get(checklist.id)
        items = list(checklist.items.all())
        results.append(
            {
                "id": checklist.id,
                "title": checklist.title,
                "description": checklist.description,
                # Bisheriges Feld für ältere Apps: nur die Texte.
                "items": [item.text for item in items],
                "item_details": [_checklist_item_json(item) for item in items],
                "requires_personal_login": checklist.requires_personal_login,
                "last_completed_at": last.effective_at.isoformat() if last else None,
                "last_completed_by": _person(last.completed_by)["display_name"] if last else None,
                "last_completed_paper_backfill": bool(last and last.is_paper_backfill),
                "draft": _checklist_draft_json(drafts.get(checklist.id)),
            }
        )
    return JsonResponse({"ok": True, "results": results})


def _checklist_body(request, checklist):
    """Gemeinsames Einlesen für Abschluss und Zwischenstand: (Ergebnisse roh, Notiz, Fehlerantwort)."""
    from ..checklists_service import ChecklistInputError, checklist_items, raw_results_from_json

    body = _parse_json(request)
    if body is None:
        return None, None, None, _json_error(request, _("Der Inhalt muss ein JSON-Objekt sein."), status=400)
    items = checklist_items(checklist)
    payload = body.get("item_results", body.get("results"))
    try:
        raw = raw_results_from_json(items, payload)
    except ChecklistInputError as exc:
        return None, None, None, _json_error(request, str(exc), status=400, errors=[str(exc)])
    note = body.get("note")
    if note is not None and not isinstance(note, str):
        message = _("„note“ muss Text sein.")
        return None, None, None, _json_error(request, message, status=400, errors=[message])
    return body, items, (raw, (note or "")[:300]), None


def _save_checklist_draft(request, checklist, items, raw, note):
    from ..checklists_service import save_draft, validate_results

    item_results, errors = validate_results(items, raw, final=False)
    if errors:
        return _json_error(request, "; ".join(errors), status=400, errors=errors)
    draft = save_draft(
        station=request.membership.station,
        checklist=checklist,
        user=request.user,
        item_results=item_results,
        note=note,
        via="api",
    )
    return JsonResponse(
        {"ok": True, "is_draft": True, "checklist": checklist.pk, "draft": _checklist_draft_json(draft)}
    )


@csrf_exempt
@require_POST
@api_token_required
def checklist_complete_api(request, pk):
    """Lauf abschließen (oder mit ``is_draft: true`` den Zwischenstand speichern)."""
    from ..checklists_service import (
        ChecklistInputError,
        backfill_errors,
        finalize_run,
        parse_backfill_time,
        parse_flag,
        validate_results,
    )

    station = request.membership.station
    if error := _checklist_access_error(request, write=True):
        return error
    checklist, err = _api_get_or_404(request, Checklist, pk=pk, station=station, is_active=True)
    if err:
        return err
    body, items, parsed, error = _checklist_body(request, checklist)
    if error:
        return error
    raw, note = parsed
    try:
        is_draft = parse_flag(body.get("is_draft"), "is_draft")
        is_backfill = parse_flag(body.get("is_paper_backfill"), "is_paper_backfill")
    except ChecklistInputError as exc:
        return _json_error(request, str(exc), status=400, errors=[str(exc)])
    if error := _terminal_refusal(request, checklist, backfill=is_backfill):
        return error
    if is_draft:
        return _save_checklist_draft(request, checklist, items, raw, note)

    item_results, errors = validate_results(items, raw, final=True)
    occurred_at = None
    if is_backfill:
        occurred_at, readable = parse_backfill_time(body.get("occurred_at"))
        if not readable:
            errors.append(_("Bitte einen gültigen Ereigniszeitpunkt angeben."))
        else:
            errors.extend(backfill_errors(occurred_at))
    if errors:
        return _json_error(request, "; ".join(errors), status=400, errors=errors)
    result = finalize_run(
        station=station,
        checklist=checklist,
        user=request.user,
        item_results=item_results,
        note=note,
        is_paper_backfill=is_backfill,
        occurred_at=occurred_at,
        via="api",
    )
    return JsonResponse(
        _checklist_run_json(result.completion, created=result.created_defects, linked=result.linked_defects),
        status=201,
    )


@csrf_exempt
@require_http_methods(["GET", "POST", "PUT"])
@api_token_required
def checklist_draft_api(request, pk):
    """Gemeinsamer Zwischenstand einer Checkliste: lesen (GET) oder ersetzen (POST/PUT)."""
    station = request.membership.station
    if error := _checklist_access_error(request, write=request.method != "GET"):
        return error
    checklist, err = _api_get_or_404(request, Checklist, pk=pk, station=station, is_active=True)
    if err:
        return err
    if request.method == "GET":
        draft = ChecklistDraft.objects.filter(station=station, checklist=checklist).select_related("updated_by").first()
        return JsonResponse({"ok": True, "checklist": checklist.pk, "draft": _checklist_draft_json(draft)})
    if error := _terminal_refusal(request, checklist):
        return error
    _body, items, parsed, error = _checklist_body(request, checklist)
    if error:
        return error
    raw, note = parsed
    return _save_checklist_draft(request, checklist, items, raw, note)


def _pinboard_json(note):
    return {
        "id": note.pk,
        "title": note.title,
        "body": note.body,
        "category": note.category,
        "is_pinned": note.is_pinned,
        "author": _person(note.author) if note.author_id else None,
        "created_at": note.created_at.isoformat(),
        "updated_at": note.updated_at.isoformat(),
    }


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def pinboard_api(request):
    station = request.membership.station
    if not station.pinboard_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:pinboard"):
            return _json_error(request, "Scope write:pinboard fehlt.", status=403)
        if request.membership.role not in CONTENT_ROLES:
            return _json_error(request, "Rolle darf keine Aushänge anlegen.", status=403)
        body = _parse_json(request)
        if body is None:
            return _json_error(request, "JSON-Körper erwartet.")
        form = PinboardNoteForm(body)
        if not form.is_valid():
            return _json_error(request, "Aushang ist ungültig.", status=422, fields=form.errors)
        note = create_pinboard_note(
            station=station,
            author=request.user,
            title=form.cleaned_data["title"],
            body=form.cleaned_data["body"],
            category=form.cleaned_data["category"],
        )
        return JsonResponse({"ok": True, **_pinboard_json(note)}, status=201)

    if not _scope_allowed(request.api_token, "read:pinboard"):
        return _json_error(request, "Scope read:pinboard fehlt.", status=403)
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf die Pinnwand.", status=403)
    qs = (
        PinboardNote.objects.filter(station=station, is_archived=False)
        .select_related("author")
        .order_by("-is_pinned", "-updated_at")[:100]
    )
    results = [_pinboard_json(note) for note in qs]
    return JsonResponse(
        {
            "ok": True,
            "api_version": API_VERSION,
            "count": len(results),
            "results": results,
        }
    )


@csrf_exempt
@require_GET
@api_rate_limit("default")
def check_update(request):
    """Check if a new version is available for the client.

    This endpoint allows clients to check if there's a newer version available.
    It returns version information, changelog, and download URL if applicable.

    Query Parameters:
    - current_version: The current version of the client
    - platform: The platform (web, android, ios)

    Returns:
    - has_update: Whether a newer version is available
    - latest_version: The latest version available
    - changelog: List of changes since the current version
    - download_url: URL to download the latest version (if applicable)
    - force_update: Whether the update is mandatory (only together with has_update)
    """
    from ..models import AppVersion

    current_version = request.GET.get("current_version", "")
    platform = request.GET.get("platform", "web")

    try:
        # Only versions that are already released. The highest version wins, not
        # the latest date: a hotfix for an old branch must not hide a newer one.
        # version_code and id only break ties (e.g. "1.0.0+1" and "1.0.0+2").
        version_key = cmp_to_key(_compare_versions)
        published = list(
            AppVersion.objects.filter(platform=platform, is_active=True, release_date__lte=timezone.localdate())
        )
        latest_version_obj = max(
            published,
            key=lambda row: (version_key(row.version), row.version_code or 0, row.pk),
            default=None,
        )

        if latest_version_obj is None:
            return JsonResponse(
                {
                    "ok": True,
                    "has_update": False,
                    "message": "No version information available for this platform",
                    "current_version": current_version,
                    "platform": platform,
                }
            )

        # A client only needs an update when the published latest version is
        # strictly newer. Comparing version order (not text) prevents telling a
        # client that is already newer than the published build to "update",
        # i.e. downgrade (release-109 regression).
        has_update = _compare_versions(current_version, latest_version_obj.version) < 0

        # A forced version or minimum stays binding when a normal version follows.
        min_required_version = max((row.min_required_version for row in published), key=version_key)
        force_update = has_update and (
            any(row.is_forced and _compare_versions(current_version, row.version) < 0 for row in published)
            or (bool(min_required_version) and _compare_versions(current_version, min_required_version) < 0)
        )

        return JsonResponse(
            {
                "ok": True,
                "has_update": has_update,
                "current_version": current_version,
                "latest_version": latest_version_obj.version,
                "version_code": latest_version_obj.version_code,
                "platform": platform,
                "release_date": latest_version_obj.release_date.isoformat(),
                "changelog": latest_version_obj.parsed_changelog,
                "download_url": latest_version_obj.download_url,
                "force_update": force_update,
                "min_required_version": min_required_version,
            }
        )
    except Exception:
        log_exception(request, message="check_update_failed")
        return _json_error(
            request,
            "Update-Check fehlgeschlagen.",
            status=500,
            code=ERROR_CODE_SERVER_ERROR,
        )


def _compare_versions(v1: str, v2: str) -> int:
    """Compare two version strings (handles SemVer build metadata and prereleases).

    Returns:
    - 1 if v1 > v2
    - 0 if v1 == v2
    - -1 if v1 < v2
    """

    def split_version(v: str) -> tuple[tuple[int, ...], str]:
        without_build = (v or "").strip().split("+", 1)[0]
        core, _sep, pre = without_build.partition("-")
        parts = []
        for part in core.split("."):
            try:
                parts.append(int(part))
            except ValueError:
                parts.append(0)
        return tuple(parts), pre

    v1_parts, v1_pre = split_version(v1)
    v2_parts, v2_pre = split_version(v2)

    # Pad with zeros to make equal length
    max_len = max(len(v1_parts), len(v2_parts))
    v1_parts = v1_parts + (0,) * (max_len - len(v1_parts))
    v2_parts = v2_parts + (0,) * (max_len - len(v2_parts))

    if v1_parts != v2_parts:
        return 1 if v1_parts > v2_parts else -1
    # Same numeric core: a prerelease sorts below the final release.
    if v1_pre == v2_pre:
        return 0
    if not v1_pre:
        return 1
    if not v2_pre:
        return -1
    return 1 if v1_pre > v2_pre else -1
