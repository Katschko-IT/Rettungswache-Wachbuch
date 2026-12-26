"""Account security endpoints: Passkeys, Web-Push, calendar feed tokens."""

from __future__ import annotations

import io
import json
import secrets

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import password_reset
from .access import CONTENT_ROLES, get_membership, membership_required, station_module_required
from .account_service import HINT_COOKIE, HINT_COOKIE_DAYS, is_text, personal_account_only
from .api.views import generate_api_token
from .auth_session import STEP_UP_MAX_AGE_SECONDS, is_auth_fresh, stale_auth_redirect
from .mfa import mfa_enabled, mfa_required, user_has_confirmed_mfa, user_has_totp
from .models import (
    ApiToken,
    CalendarEvent,
    CalendarFeedToken,
    Membership,
    PushSubscription,
    WebAuthnCredential,
)
from .public_url import public_origin
from .push import forget_previous_owner, push_endpoint_allowed, vapid_public_key, web_push_enabled
from .services import audit
from .webauthn_auth import (
    PasskeyAlreadyRegistered,
    PasskeyUserNotVerified,
    authentication_options,
    bytes_to_base64url,
    registration_options_for,
    user_has_passkey,
    verify_and_store_registration,
    verify_authentication,
    webauthn_enabled,
)

MFA_MAX_FAILURES = 8
_MAX_BIGINT_PK = 2**63 - 1


def _json_body(request):
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except UnicodeDecodeError, json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _storable_text(value: object) -> bool:
    """Nur Text, der sich als UTF-8 ohne Nullzeichen speichern lässt."""
    return isinstance(value, str) and is_text(value) and "\x00" not in value


def _parse_token_id(raw: object) -> int | None:
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit() or len(raw) > 19:
        return None
    value = int(raw)
    if value < 1 or value > _MAX_BIGINT_PK:
        return None
    return value


def _stale_json():
    return JsonResponse(
        {"ok": False, "error": "Bitte erneut anmelden, um den zweiten Faktor zu ändern."},
        status=403,
    )


def _mfa_failure(request):
    failures = int(request.session.get("mfa_failures", 0)) + 1
    request.session["mfa_failures"] = failures
    if failures >= MFA_MAX_FAILURES:
        request.session.pop("mfa_pending_user_id", None)
        request.session.pop("mfa_next", None)
        request.session.pop("mfa_failures", None)
        request.session.pop("webauthn_auth_challenge", None)
        return True
    return False


def _ics_escape(value):
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def _ics_datetime(value):
    return timezone.localtime(value).strftime("%Y%m%dT%H%M%S")


def build_station_calendar_ics(station, events):
    from .holidays import station_agenda

    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Wachbuch//DE",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(station.name)}",
    ]
    agenda = station_agenda(station, events, past_days=30, future_days=400)
    for item in agenda:
        if item.kind == "holiday" and item.all_day:
            day = timezone.localtime(item.starts_at).strftime("%Y%m%d")
            next_day = timezone.localtime(item.ends_at).strftime("%Y%m%d")
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:wachbuch-holiday-{day}@rettungswache-wachbuch",
                    f"DTSTAMP:{stamp}",
                    f"DTSTART;VALUE=DATE:{day}",
                    f"DTEND;VALUE=DATE:{next_day}",
                    f"SUMMARY:{_ics_escape(item.title)}",
                    f"DESCRIPTION:{_ics_escape(item.description)}",
                    "TRANSP:TRANSPARENT",
                    "END:VEVENT",
                ]
            )
            continue
        uid_prefix = "wachbuch-waste" if item.kind == "waste" else "wachbuch-event"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid_prefix}-{item.source_pk}@rettungswache-wachbuch",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{_ics_datetime(item.starts_at)}",
                f"DTEND:{_ics_datetime(item.ends_at)}",
                f"SUMMARY:{_ics_escape(item.title)}",
                f"DESCRIPTION:{_ics_escape(item.description)}",
                "END:VEVENT",
            ]
        )
    lines.extend(["END:VCALENDAR", ""])
    return "\r\n".join(lines)


@require_GET
def passkey_login_options(request):
    if not webauthn_enabled():
        raise Http404
    options, options_json = authentication_options(user=None)
    request.session["webauthn_login_challenge"] = bytes_to_base64url(options.challenge)
    return HttpResponse(options_json, content_type="application/json")


@require_POST
def passkey_login_verify(request):
    if not webauthn_enabled():
        raise Http404
    challenge = request.session.get("webauthn_login_challenge")
    body = _json_body(request)
    if not challenge or not body or "credential" not in body:
        return JsonResponse({"ok": False, "error": "Ungültige Anfrage."}, status=400)
    try:
        user = verify_authentication(json.dumps(body["credential"]), challenge)
    except PasskeyUserNotVerified:
        error = (
            "Dieser Passkey hat weder PIN noch Biometrie geprüft. Bitte mit Benutzername und Passwort anmelden; "
            "der Passkey dient dann als zweiter Faktor."
        )
        return JsonResponse({"ok": False, "error": error}, status=400)
    except Exception:
        return JsonResponse({"ok": False, "error": "Passkey konnte nicht geprüft werden."}, status=400)
    if not getattr(user, "is_active", False):
        return JsonResponse({"ok": False, "error": "Passkey konnte nicht geprüft werden."}, status=400)
    request.session.pop("webauthn_login_challenge", None)
    request.session["auth_method"] = "passkey"
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    redirect_to = reverse("landing")
    if mfa_enabled() and mfa_required() and not user_has_confirmed_mfa(user):
        redirect_to = reverse("mfa_setup")
    return JsonResponse({"ok": True, "redirect": redirect_to})


@require_GET
def passkey_mfa_options(request):
    if not webauthn_enabled() or not mfa_enabled():
        raise Http404
    pending_id = request.session.get("mfa_pending_user_id")
    if not pending_id:
        return JsonResponse({"ok": False, "error": "Keine ausstehende Anmeldung."}, status=400)
    user = get_object_or_404(User, pk=pending_id, is_active=True)
    if not user_has_passkey(user):
        return JsonResponse({"ok": False, "error": "Kein Passkey hinterlegt."}, status=400)
    options, options_json = authentication_options(user=user)
    request.session["webauthn_auth_challenge"] = bytes_to_base64url(options.challenge)
    return HttpResponse(options_json, content_type="application/json")


@require_POST
def passkey_mfa_verify(request):
    if not webauthn_enabled() or not mfa_enabled():
        raise Http404
    pending_id = request.session.get("mfa_pending_user_id")
    challenge = request.session.get("webauthn_auth_challenge")
    body = _json_body(request)
    if not pending_id or not challenge or not body or "credential" not in body:
        return JsonResponse({"ok": False, "error": "Ungültige Anfrage."}, status=400)
    user = get_object_or_404(User, pk=pending_id, is_active=True)
    try:
        verified = verify_authentication(json.dumps(body["credential"]), challenge, expected_user=user)
    except Exception:
        locked = _mfa_failure(request)
        error = "Zu viele Fehlversuche." if locked else "Passkey ungültig."
        return JsonResponse({"ok": False, "error": error}, status=400)
    if not password_reset.finish_first_factor(request, verified):
        for key in ("mfa_pending_user_id", "mfa_next", "mfa_failures", "webauthn_auth_challenge"):
            request.session.pop(key, None)
        return JsonResponse(
            {"ok": False, "error": _("Das Passwort gilt nicht mehr. Bitte erneut anmelden.")}, status=400
        )
    request.session["auth_method"] = "passkey"
    login(request, verified, backend="django.contrib.auth.backends.ModelBackend")
    next_url = request.session.pop("mfa_next", None) or reverse("landing")
    if password_reset.session_change_due(request):
        next_url = password_reset.change_url()
    request.session.pop("mfa_pending_user_id", None)
    request.session.pop("mfa_failures", None)
    request.session.pop("webauthn_auth_challenge", None)
    return JsonResponse({"ok": True, "redirect": next_url})


@require_GET
@personal_account_only
def passkey_register_options(request):
    if not webauthn_enabled() or not request.user.is_authenticated:
        raise Http404
    if not is_auth_fresh(request, STEP_UP_MAX_AGE_SECONDS):
        return _stale_json()
    options, options_json = registration_options_for(request.user)
    request.session["webauthn_register_challenge"] = bytes_to_base64url(options.challenge)
    return HttpResponse(options_json, content_type="application/json")


@require_POST
@personal_account_only
def passkey_register_verify(request):
    if not webauthn_enabled() or not request.user.is_authenticated:
        raise Http404
    if not is_auth_fresh(request, STEP_UP_MAX_AGE_SECONDS):
        return _stale_json()
    challenge = request.session.get("webauthn_register_challenge")
    body = _json_body(request)
    if not challenge or not body or "credential" not in body:
        return JsonResponse({"ok": False, "error": "Ungültige Anfrage."}, status=400)
    try:
        credential = verify_and_store_registration(
            request.user,
            json.dumps(body["credential"]),
            challenge,
            device_name=body.get("device_name", "")[:120],
        )
    except PasskeyAlreadyRegistered:
        return JsonResponse({"ok": False, "error": "Dieser Passkey ist bereits registriert."}, status=409)
    except Exception:
        return JsonResponse({"ok": False, "error": "Registrierung fehlgeschlagen."}, status=400)
    request.session.pop("webauthn_register_challenge", None)
    membership = get_membership(request.user)
    station = membership.station if membership else None
    audit(
        request.user,
        station,
        "webauthn.registered",
        credential,
        {
            "fields": ["credential_id"],
        },
    )
    return JsonResponse({"ok": True})


@require_POST
@personal_account_only
def passkey_delete(request, pk):
    if not webauthn_enabled() or not request.user.is_authenticated:
        raise Http404
    credential = get_object_or_404(WebAuthnCredential, pk=pk, user=request.user)
    stale = stale_auth_redirect(request, reverse("mfa_setup"))
    if stale:
        return stale
    with transaction.atomic():
        User.objects.select_for_update().only("pk").get(pk=request.user.pk)
        if mfa_enabled() and mfa_required() and not user_has_totp(request.user):
            remaining = WebAuthnCredential.objects.filter(user=request.user).exclude(pk=pk).count()
            if remaining == 0:
                messages.error(request, _("Mindestens ein zweiter Faktor muss erhalten bleiben."))
                return redirect("mfa_setup")
        membership = get_membership(request.user)
        audit(
            request.user,
            membership.station if membership else None,
            "webauthn.deleted",
            credential,
            {
                "fields": ["credential_id"],
            },
        )
        credential.delete()
    messages.success(request, _("Passkey wurde entfernt."))
    return redirect("mfa_setup")


@require_POST
def mfa_hint_later(request):
    """„Später“: Der Hinweis nach der Anmeldung ruht in diesem Browser. „Mein Konto“ empfiehlt weiter."""
    response = redirect("landing")
    if request.user.is_authenticated:
        response.set_cookie(
            HINT_COOKIE,
            "1",
            max_age=HINT_COOKIE_DAYS * 24 * 60 * 60,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=request.is_secure(),
        )
    return response


@membership_required(CONTENT_ROLES)
@require_http_methods(["GET", "POST"])
def push_settings(request):
    if not web_push_enabled():
        raise Http404
    station = request.membership.station
    subscriptions = PushSubscription.objects.filter(user=request.user, station=station)
    if request.method == "POST":
        body = _json_body(request)
        if body is None and request.POST.get("action") == "unsubscribe":
            subscriptions.delete()
            messages.success(request, _("Push-Benachrichtigungen deaktiviert."))
            return redirect("push_settings")
        if body is None:
            return JsonResponse({"ok": False, "error": "Ungültige Anfrage."}, status=400)
        endpoint = body.get("endpoint", "")
        if not _storable_text(endpoint):
            return JsonResponse({"ok": False, "error": "Unvollständige Subscription."}, status=400)
        if body.get("action") == "unsubscribe":
            # Mit Adresse nur dieser Browser; andere Geräte melden sich sonst selbst wieder an.
            (subscriptions.filter(endpoint=endpoint[:500]) if endpoint else subscriptions).delete()
            return JsonResponse({"ok": True})
        if body.get("action") == "status":
            # Nur das eigene Abo: Fremde Adressen sehen aus wie unbekannte.
            return JsonResponse({"ok": True, "registered": subscriptions.filter(endpoint=endpoint[:500]).exists()})
        keys = body.get("keys")
        p256dh = keys.get("p256dh") if isinstance(keys, dict) else None
        auth = keys.get("auth") if isinstance(keys, dict) else None
        if not endpoint or not _storable_text(p256dh) or not p256dh or not _storable_text(auth) or not auth:
            return JsonResponse({"ok": False, "error": "Unvollständige Subscription."}, status=400)
        if not push_endpoint_allowed(endpoint):
            return JsonResponse(
                {"ok": False, "error": "Push-Endpunkt ist nicht in der HTTPS-Allowlist."},
                status=400,
            )
        forget_previous_owner(PushSubscription.objects.filter(endpoint=endpoint[:500]), request.user, station)
        PushSubscription.objects.update_or_create(
            endpoint=endpoint[:500],
            defaults={
                "user": request.user,
                "station": station,
                "p256dh": p256dh[:200],
                "auth": auth[:100],
                "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300],
            },
        )
        return JsonResponse({"ok": True})
    active = subscriptions.exists()
    return render(
        request,
        "core/push_settings.html",
        {
            "push_config": {
                "vapidPublicKey": vapid_public_key(),
                "subscribeUrl": reverse("push_settings"),
            },
            "push_active": active,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("calendar_enabled")
@require_GET
def calendar_feed_ics(request):
    station = request.membership.station
    events = CalendarEvent.objects.filter(station=station).order_by("starts_at")
    body = build_station_calendar_ics(station, events)
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'inline; filename="wachbuch-kalender.ics"'
    return response


@require_GET
def calendar_feed_token_ics(request, token):
    feed = get_object_or_404(
        CalendarFeedToken.objects.select_related("station"),
        token=token,
        is_active=True,
        station__calendar_enabled=True,
        station__is_active=True,
        # Demo-Wachen veröffentlichen keine Kalendertexte ohne Anmeldung.
        station__demo_sandbox__isnull=True,
    )
    feed.last_used_at = timezone.now()
    feed.save(update_fields=["last_used_at"])
    events = CalendarEvent.objects.filter(station=feed.station).order_by("starts_at")
    body = build_station_calendar_ics(feed.station, events)
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'inline; filename="wachbuch-kalender.ics"'
    return response


@membership_required({Membership.Role.SHIFT_LEAD, Membership.Role.ADMIN})
@station_module_required("calendar_enabled")
@require_http_methods(["GET", "POST"])
def calendar_feed_manage(request):
    station = request.membership.station
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            with transaction.atomic():
                feed = CalendarFeedToken.objects.create(
                    station=station,
                    token=secrets.token_urlsafe(32),
                    label=(request.POST.get("label") or "").strip()[:120] or "Kalender-Abo",
                    created_by=request.user,
                )
                # Nie den Link selbst und keine Bezeichnung (Freitext) ins Audit.
                audit(request.user, station, "calendar.feed_created", feed, {"fields": ["label"]})
            messages.success(request, _("Abo-Link wurde erzeugt."))
        elif action == "revoke":
            token_id = _parse_token_id(request.POST.get("token_id"))
            if token_id is not None:
                with transaction.atomic():
                    feed = (
                        CalendarFeedToken.objects.select_for_update()
                        .filter(station=station, pk=token_id, is_active=True)
                        .first()
                    )
                    if feed is not None:
                        feed.is_active = False
                        feed.save(update_fields=["is_active"])
                        audit(request.user, station, "calendar.feed_revoked", feed, {"fields": ["is_active"]})
            messages.success(request, _("Abo-Link wurde widerrufen."))
        return redirect("calendar_feed_manage")
    tokens = CalendarFeedToken.objects.filter(station=station).select_related("created_by")
    return render(request, "core/calendar_feed.html", {"tokens": tokens})


@require_http_methods(["GET", "POST"])
def api_tokens_manage(request):
    """Create/revoke app tokens for native clients (Paperless/Nextcloud style)."""
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse('api_tokens_manage')}")
    membership = get_membership(request.user)
    if membership is None:
        messages.error(request, _("API-Tokens brauchen einen aktiven Wachenzugang."))
        return redirect("account_home")
    plaintext = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            from .api.views import DEFAULT_MOBILE_SCOPES, default_token_expiry

            raw, token_hash, prefix = generate_api_token()
            token = ApiToken.objects.create(
                user=request.user,
                label=(request.POST.get("label") or "Mobile App")[:120],
                token_prefix=prefix,
                token_hash=token_hash,
                scopes=list(DEFAULT_MOBILE_SCOPES),
                expires_at=default_token_expiry(),
            )
            audit(
                request.user,
                membership.station,
                "api.token_created",
                token,
                {
                    "fields": ["label", "scopes", "expires_at"],
                    "via": "account",
                },
            )
            plaintext = raw
            messages.success(request, _("App-Token erzeugt. Bitte jetzt kopieren – es wird nur einmal angezeigt."))
        elif action == "revoke":
            token_id = _parse_token_id(request.POST.get("token_id"))
            updated = (
                ApiToken.objects.filter(
                    user=request.user,
                    pk=token_id,
                    is_active=True,
                ).update(is_active=False)
                if token_id is not None
                else 0
            )
            if updated:
                audit(
                    request.user,
                    membership.station,
                    "api.token_revoked",
                    request.user,
                    {
                        "fields": ["is_active"],
                    },
                )
                messages.success(request, _("App-Token wurde widerrufen."))
        if plaintext is None:
            return redirect("api_tokens_manage")
    tokens = ApiToken.objects.filter(user=request.user).order_by("-created_at")
    setup_url = public_origin(request)
    return render(
        request,
        "core/api_tokens.html",
        {
            "tokens": tokens,
            "plaintext_token": plaintext,
            "api_root": "/api/v1/",
            "mobile_setup_url": setup_url,
        },
    )


@require_GET
def mobile_setup_qr(request):
    """PNG QR with the public server origin for the mobile client camera scan."""
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse('mobile_setup_qr')}")
    from .terminal import local_cert_fingerprint
    from .terminal_views import connect_link

    if local_cert_fingerprint():  # noqa: SIM108
        # Lokales Zertifikat (z. B. Raspberry Pi): Fingerabdruck mitgeben.
        setup_url = connect_link(request)
    else:
        setup_url = public_origin(request)
    import qrcode

    image = qrcode.make(setup_url, box_size=6, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return HttpResponse(buffer.getvalue(), content_type="image/png")
