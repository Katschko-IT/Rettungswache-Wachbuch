"""Eigenes Konto in der App: Name, E-Mail, Profilbild und Passwort.

- ``GET|PATCH        /api/v1/me/profil/``     eigene Angaben und Stand des zweiten Faktors
  (andere E-Mail nur mit ``current_password``)
- ``GET|POST|DELETE  /api/v1/me/profilbild/`` eigenes Profilbild
- ``POST             /api/v1/me/passwort/``   Passwort ändern (aktuelles Passwort Pflicht)

Alles wirkt nur auf das Konto des Tokens; Fachregeln in ``core/account_service.py``.
Der zweite Faktor ist hier nur lesbar: Ein gestohlenes Token darf ihn nicht
abschalten. ``/api/v1/me/`` bleibt unverändert, weil Clients es offline
zwischenspeichern (docs/CLIENT-OFFLINE-CONTRACT.md, dort ohne E-Mail).
"""

from __future__ import annotations

import base64
import binascii

from django.contrib.auth.forms import PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from .. import account_service
from ..account_forms import ProfileForm
from ..avatars import ALLOWED_CONTENT_TYPES, MAX_UPLOAD_BYTES, process_avatar_upload
from ..models import UserProfile
from . import views as base
from .wachalltag import _body, _scope

MAX_BASE64_CHARS = ((MAX_UPLOAD_BYTES + 2) // 3) * 4 + 64


def _write_error(request):
    """Fehlerantwort, wenn dieses Token das Konto nicht ändern darf, sonst None."""
    if error := _scope(request, "write:me"):
        return error
    if account_service.is_shared_account(request.user):
        return base._json_error(request, _("Dieses Konto wird gemeinsam genutzt und lässt sich nicht ändern."), 403)
    return None


def _is_text(value) -> bool:
    """Text, der sich speichern lässt; JSON erlaubt auch halbe Unicode-Zeichen wie ``\\ud800``."""
    if not isinstance(value, str):
        return False
    try:
        value.encode()
    except UnicodeEncodeError:
        return False
    return True


def _form_error(request, errors, message):
    return base._json_error(request, message, status=422, fields=errors)


def _too_many_attempts(request):
    response = base._json_error(request, _("Zu viele Versuche. Bitte in 15 Minuten erneut versuchen."), status=429)
    response["Retry-After"] = str(account_service.PASSWORD_WINDOW_SECONDS)
    return response


def _avatar_json(user):
    updated_at = (
        UserProfile.objects.filter(user=user, avatar__isnull=False).values_list("avatar_updated_at", flat=True).first()
    )
    return {
        "exists": updated_at is not None,
        "updated_at": updated_at.isoformat() if updated_at else None,
        "url": reverse("api_v1_me_avatar"),
    }


def _profile_json(request):
    user = request.user
    return {
        "ok": True,
        "user": {
            "id": user.pk,
            "username": user.get_username(),
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
        },
        "avatar": _avatar_json(user),
        "two_factor": {
            **account_service.two_factor_state(user, request.membership.station),
            "manage_url": reverse("mfa_setup"),
        },
        "can_edit": base._scope_allowed(request.api_token, "write:me") and not account_service.is_shared_account(user),
        "can_change_password": user.has_usable_password(),
    }


@csrf_exempt
@require_http_methods(["GET", "PATCH"])
@base.api_token_required
@base.api_rate_limit("account")
def profile(request):
    if request.method == "GET":
        return _scope(request, "read:me") or JsonResponse(_profile_json(request))
    if error := _write_error(request):
        return error
    body = _body(request)
    if not body:
        return base._json_error(request, _("Keine Angaben zum Ändern."), status=400)
    allowed = [*ProfileForm.Meta.fields, "current_password"]
    problems = {name: [_("Dieses Feld lässt sich hier nicht ändern.")] for name in body if name not in allowed}
    problems.update({name: [_("Bitte Text angeben.")] for name in allowed if name in body and not _is_text(body[name])})
    if problems:
        return _form_error(request, problems, _("Bitte die Angaben prüfen."))
    data = {name: getattr(request.user, name) for name in ProfileForm.Meta.fields} | body
    form = ProfileForm(data, instance=request.user)
    if not form.is_valid():
        if form.has_error("current_password", "rate_limited"):
            return _too_many_attempts(request)
        return _form_error(request, form.errors, _("Bitte die Angaben prüfen."))
    account_service.save_profile(request.user, form, request.membership.station)
    return JsonResponse(_profile_json(request))


@csrf_exempt
@require_http_methods(["GET", "POST", "DELETE"])
@base.api_token_required
@base.api_rate_limit("account")
def avatar(request):
    station = request.membership.station
    if request.method == "GET":
        if error := _scope(request, "read:me"):
            return error
        profile = UserProfile.objects.filter(user=request.user).first()
        if profile is None or not profile.has_avatar:
            return base._json_error(request, _("Kein Profilbild hinterlegt."), status=404)
        response = HttpResponse(bytes(profile.avatar), content_type=profile.avatar_content_type or "image/jpeg")
        response["Cache-Control"] = "private, no-store"
        return response
    if error := _write_error(request):
        return error
    if request.method == "DELETE":
        account_service.clear_avatar(request.user, station)
        return JsonResponse({"ok": True, "avatar": _avatar_json(request.user)})
    return _upload_avatar(request, station)


@base.api_rate_limit("account_avatar")
def _upload_avatar(request, station):
    body = _body(request) or {}
    content_type = str(body.get("content_type") or "").lower()
    if content_type == "image/jpg":
        content_type = "image/jpeg"
    if content_type not in ALLOWED_CONTENT_TYPES:
        return base._json_error(request, _("Erlaubt sind JPEG, PNG oder WebP."), status=415)
    encoded = body.get("data_base64")
    if not isinstance(encoded, str) or not encoded:
        return base._json_error(request, _("Bilddaten fehlen."), status=422)
    if len(encoded) > MAX_BASE64_CHARS:
        return base._json_error(request, _("Das Bild darf höchstens 2 MB groß sein."), status=413)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except binascii.Error, ValueError:
        return base._json_error(request, _("Bilddaten sind kein gültiges Base64."), status=422)
    try:
        data, stored_type = process_avatar_upload(SimpleUploadedFile("profilbild", raw, content_type))
    except ValidationError as exc:
        status = {"too_large": 413, "unsupported": 415}.get(exc.code or "", 422)
        return base._json_error(request, " ".join(exc.messages), status=status)
    account_service.save_avatar(request.user, data, stored_type, station)
    return JsonResponse({"ok": True, "avatar": _avatar_json(request.user)}, status=201)


@csrf_exempt
@require_POST
@base.api_token_required
@base.api_rate_limit("account")
def password(request):
    if error := _write_error(request):
        return error
    body = _body(request) or {}
    current, new = body.get("current_password"), body.get("new_password")
    if not (_is_text(current) and current and _is_text(new) and new):
        return base._json_error(request, _("Aktuelles und neues Passwort sind erforderlich."), status=400)
    if not account_service.password_attempt_allowed(request.user):
        return _too_many_attempts(request)
    form = PasswordChangeForm(request.user, {"old_password": current, "new_password1": new, "new_password2": new})
    if not form.is_valid():
        fields = {}
        if "old_password" in form.errors:
            fields["current_password"] = form.errors["old_password"]
        if new_errors := form.errors.get("new_password2") or form.errors.get("new_password1"):
            fields["new_password"] = new_errors
        return _form_error(request, fields, _("Das Passwort wurde nicht geändert."))
    # Das Gerät, das gerade ändert, bleibt angemeldet; alle anderen nicht.
    revoked = account_service.change_password(form, request.membership.station, keep_token=request.api_token)
    return JsonResponse({"ok": True, "token_kept": True, "revoked_tokens": revoked})
