"""Versioned JSON API for E2EE messaging (Wachenchat, private 1:1, Secure Mail).

The server stores and forwards ciphertext envelopes only and never decrypts.
The wire format matches the web client exactly (``A256GCM+ECDH-ES``):
CEK/AES-256-GCM message body plus per-recipient ECDH-P256 + HKDF-SHA256 key
wraps. See ``core/messaging.py`` and ``docs/CRYPTO-BSI.md``.
"""

from __future__ import annotations

from datetime import timedelta
from functools import wraps

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext_noop as _noop
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .. import chat_service, chat_threads
from ..access import CONTENT_ROLES
from ..account_service import password_attempt_allowed
from ..auth_session import STEP_UP_MAX_AGE_SECONDS
from ..chat_identity import IdentityError, Kdf, save_identity
from ..chat_media import (
    RATE_WINDOW_SECONDS,
    ChatMediaError,
    media_response,
    readable_media,
    store_upload,
    upload_payload,
)
from ..chat_service import person_name
from ..errors import ERROR_CODE_NOT_FOUND, ERROR_CODE_VALIDATION
from ..messaging import (
    key_fingerprint,
    ordered_pair,
    parse_user_ids,
    public_keys_for_users,
    serialize_message_for_client,
    station_content_users,
    user_can_access_conversation,
    validate_encrypted_payload,
)
from ..mfa import user_has_confirmed_mfa
from ..models import (
    PrivateConversation,
    SecureMail,
    SecureMailRecipient,
    UserCryptoIdentity,
)
from ..services import audit
from .views import (
    API_VERSION,
    _json_error,
    _parse_json,
    _scope_allowed,
    api_rate_limit,
    api_token_required,
)


def _require_chat_module(request):
    if not request.membership.station.chat_enabled:
        return _json_error(request, "Modul ist nicht aktiviert.", status=404)
    return None


def _require_content_role(request):
    if request.membership.role not in CONTENT_ROLES:
        return _json_error(request, "Rolle hat keinen Zugriff auf Nachrichten.", status=403)
    return None


def _send(request, body, **conversation):
    if body is None:
        return _json_error(request, "JSON-Körper erwartet.")
    try:
        message = chat_service.send_message(body, user=request.user, station=request.membership.station, **conversation)
    except chat_service.ChatError as exc:
        return _json_error(request, exc.message, status=exc.status)
    except ChatMediaError as exc:
        return _media_error(request, exc)
    return JsonResponse({"ok": True, "id": message.pk}, status=201)


def _chat_error(request, error):
    response = _json_error(request, error.message, status=error.status)
    if error.status == 429:
        response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


def _history(request, **thread):
    """Neueste Nachrichten oder mit ``?before=<id>`` ältere; ``results`` und ``has_more``."""
    return chat_service.history(request.user, request.membership.station, before=request.GET.get("before"), **thread)


def _media_error(request, error):
    # Für 410 und 411 gibt es keinen eigenen Fehlercode; der HTTP-Status sagt es.
    code = {410: ERROR_CODE_NOT_FOUND, 411: ERROR_CODE_VALIDATION}.get(error.status)
    response = _json_error(request, error.message, status=error.status, code=code)
    if error.status == 429:
        response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


# --- Crypto identity --------------------------------------------------------


def _allow_key_change(request, body, replaced: bool) -> None:
    """App-Tokens gelten Monate: Allein damit darf niemand einen Schlüssel austauschen.

    Neue Passphrase für denselben Schlüssel: frisches Token oder aktuelles Passwort.
    Anderer Schlüssel: immer das aktuelle Passwort; mit zweitem Faktor nur im Web.
    """
    if replaced and user_has_confirmed_mfa(request.user):
        raise IdentityError(
            _noop("Mit zweitem Faktor geht das nur im Browser unter Mein Konto → Chat-Schlüssel."), "denied"
        )
    if not replaced and timezone.now() - request.api_token.created_at <= timedelta(seconds=STEP_UP_MAX_AGE_SECONDS):
        return
    password = body.get("current_password")
    if not isinstance(password, str) or not password:
        raise IdentityError(_noop("Bitte dein aktuelles Anmelde-Passwort eingeben."), "denied")
    if not password_attempt_allowed(request.user):
        raise IdentityError(_noop("Zu viele Versuche. Bitte später erneut versuchen."), "denied")
    if not request.user.check_password(password):
        raise IdentityError(_noop("Das aktuelle Passwort stimmt nicht."), "denied")


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def identity(request):
    """GET own key bundle (for unlock) / POST register or replace identity."""
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        body = _parse_json(request)
        if not body:
            return _json_error(request, "JSON-Körper erwartet.")
        try:
            save_identity(
                request.user,
                request.membership.station,
                body,
                default_iterations=600_000,
                allow_change=lambda replaced: _allow_key_change(request, body, replaced),
            )
        except IdentityError as exc:
            status = {"exists": 409, "conflict": 409, "denied": 403}.get(exc.reason, 422)
            return _json_error(request, exc.message, status=status)
        return JsonResponse({"ok": True})

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    obj = UserCryptoIdentity.objects.filter(user=request.user).first()
    kdf_new = Kdf.ARGON2ID.value
    if not obj:
        return JsonResponse({"ok": True, "configured": False, "kdf": None, "kdf_new": kdf_new})
    if obj.kdf == Kdf.ARGON2ID and request.GET.get("kdf") != "argon2id":
        # App 1.3 rechnete sonst mit PBKDF2 und meldete „Falsche Passphrase“.
        return _json_error(request, "Bitte die App aktualisieren.", status=409)
    return JsonResponse(
        {
            "ok": True,
            "configured": True,
            "user_id": request.user.id,
            "kdf": obj.kdf,
            "kdf_new": kdf_new,
            "public_jwk": obj.public_jwk,
            "wrapped_private_jwk": obj.wrapped_private_jwk,
            "kdf_salt": obj.kdf_salt,
            "kdf_iterations": obj.kdf_iterations,
            "fingerprint": key_fingerprint(obj.public_jwk),
        }
    )


@csrf_exempt
@require_GET
@api_token_required
def member_keys(request):
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    users = station_content_users(request.membership.station)
    return JsonResponse({"ok": True, "members": public_keys_for_users(users)})


# --- Station chat (Wachenchat) ---------------------------------------------


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def station_chat(request):
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        return _send(request, _parse_json(request))

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    try:
        page = _history(request)
    except chat_service.ChatError as exc:
        return _chat_error(request, exc)
    return JsonResponse({"ok": True, "api_version": API_VERSION, **page})


# --- Private 1:1 chat -------------------------------------------------------


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def private_home(request):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        body = _parse_json(request) or {}
        try:
            peer_id = int(body.get("peer_id"))
        except TypeError, ValueError, OverflowError:
            return _json_error(request, "Bitte einen Kollegen wählen.", status=422)
        peer = station_content_users(station).filter(pk=peer_id).first()
        if peer is None:
            return _json_error(request, "Nicht gefunden.", status=404)
        try:
            low, high = ordered_pair(request.user.id, peer.id)
        except DjangoValidationError as exc:
            return _json_error(request, " ".join(exc.messages), status=422)
        conversation, _ = PrivateConversation.objects.get_or_create(station=station, user_low_id=low, user_high_id=high)
        return JsonResponse(
            {
                "ok": True,
                "id": conversation.pk,
                "peer_keys": public_keys_for_users([request.user, peer]),
            },
            status=201,
        )

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    conversations = (
        PrivateConversation.objects.filter(station=station)
        .filter(Q(user_low=request.user) | Q(user_high=request.user))
        .select_related("user_low", "user_high")
        .order_by("-updated_at")[:50]
    )
    results = []
    for item in conversations:
        other = item.other_user(request.user)
        results.append(
            {
                "id": item.pk,
                "other_id": other.id,
                "other_name": person_name(other),
                "updated_at": item.updated_at.isoformat(),
            }
        )
    colleagues = public_keys_for_users(station_content_users(station).exclude(pk=request.user.pk))
    return JsonResponse({"ok": True, "results": results, "colleagues": colleagues})


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def private_thread(request, pk):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    conversation = PrivateConversation.objects.filter(pk=pk, station=station).first()
    if conversation is None or not user_can_access_conversation(request.user, conversation):
        return _json_error(request, "Nicht gefunden.", status=404)
    other = conversation.other_user(request.user)
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        return _send(request, _parse_json(request), conversation=conversation)

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    try:
        page = _history(request, conversation=conversation)
    except chat_service.ChatError as exc:
        return _chat_error(request, exc)
    return JsonResponse(
        {
            "ok": True,
            "other": {"id": other.id, "name": person_name(other)},
            "peer_keys": public_keys_for_users([request.user, other]),
            **page,
        }
    )


# --- Bilder und Videos (docs/adr/0003-chat-medien-und-push.md) ---------------


def _own_rate_limit(view):
    """Der Mediendienst zählt App und Web gemeinsam; die allgemeine Grenze entfällt hier."""
    view._api_rate_limited = True
    return view


@csrf_exempt
@require_POST
@api_token_required
@_own_rate_limit
def media_upload(request):
    if not _scope_allowed(request.api_token, "write:chat"):
        return _json_error(request, "Scope write:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    try:
        media = store_upload(request, user=request.user, station=request.membership.station)
    except ChatMediaError as exc:
        return _media_error(request, exc)
    return JsonResponse(upload_payload(media), status=201)


@csrf_exempt
@require_GET
@api_token_required
@_own_rate_limit
def media_download(request, pk):
    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    try:
        media = readable_media(pk, user=request.user, station=request.membership.station)
    except ChatMediaError as exc:
        return _media_error(request, exc)
    return media_response(media)


# --- Stand, Übersicht, Lesen, Löschen, Melden, Sperren (docs/adr/0005-chat-schneller-und-bequemer.md) ---


def _chat_access(token_scope):
    """Modul, Token-Bereich und Rolle prüfen; ``ChatError`` wird zur Fehlerantwort."""

    def decorator(view):
        @wraps(view)
        def wrapped(request):
            error = _require_chat_module(request)
            if error is None and not _scope_allowed(request.api_token, token_scope):
                error = _json_error(request, f"Scope {token_scope} fehlt.", status=403)
            error = error or _require_content_role(request)
            if error:
                return error
            try:
                response = view(request)
            except chat_service.ChatError as exc:
                return _chat_error(request, exc)
            response["Cache-Control"] = "private, no-store"
            return response

        return wrapped

    return decorator


def _body(request):
    body = _parse_json(request)
    if body is None:
        raise chat_service.ChatError("JSON-Körper erwartet.", status=400)
    return body


def _thread(request, raw):
    return chat_threads.find_thread(raw, user=request.user, station=request.membership.station)


@csrf_exempt
@require_GET
@api_token_required
@api_rate_limit("chat_state")
@_chat_access("read:chat")
def state(request):
    thread = _thread(request, request.GET.get("scope"))
    return JsonResponse({"ok": True, "cursor": chat_threads.thread_cursor(request.membership.station, thread)})


@csrf_exempt
@require_GET
@api_token_required
@_chat_access("read:chat")
def overview(request):
    return JsonResponse({"ok": True, "results": chat_threads.overview(request.membership)})


@csrf_exempt
@require_POST
@api_token_required
@_chat_access("write:chat")
def read(request):
    body = _body(request)
    chat_threads.mark_read(
        body.get("message_id"),
        user=request.user,
        station=request.membership.station,
        thread=_thread(request, body.get("scope")),
    )
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
@api_token_required
@_chat_access("write:chat")
def delete(request):
    body = _body(request)
    chat_threads.delete_message(
        body.get("message_id"),
        user=request.user,
        station=request.membership.station,
        thread=_thread(request, body.get("scope")),
    )
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
@api_token_required
@_chat_access("write:chat")
def report(request):
    body = _body(request)
    chat_threads.report_message(
        body,
        user=request.user,
        station=request.membership.station,
        thread=_thread(request, body.get("scope")),
    )
    return JsonResponse({"ok": True}, status=201)


@csrf_exempt
@require_POST
@api_token_required
@_chat_access("write:chat")
def block(request):
    body = _body(request)
    chat_threads.set_block(
        body.get("user_id"), body.get("blocked"), user=request.user, station=request.membership.station
    )
    return JsonResponse({"ok": True})


# --- Secure Mail ------------------------------------------------------------


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def mail_inbox(request):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        body = _parse_json(request)
        if body is None:
            return _json_error(request, "JSON-Körper erwartet.")
        recipient_ids = body.get("recipient_ids") or []
        if not isinstance(recipient_ids, list) or not recipient_ids:
            return _json_error(request, "Bitte Empfänger wählen.", status=422)
        try:
            recipient_ids = sorted(parse_user_ids(recipient_ids))
        except TypeError, ValueError, OverflowError:
            return _json_error(request, "Empfänger ungültig.", status=422)
        if request.user.id in recipient_ids:
            return _json_error(request, "Eigenversand ist nicht vorgesehen.", status=422)
        allowed = set(station_content_users(station).filter(pk__in=recipient_ids).values_list("id", flat=True))
        if set(recipient_ids) != allowed:
            return _json_error(request, "Empfänger gehören nicht zur Wache.", status=422)
        required = set(recipient_ids) | {request.user.id}
        try:
            payload = validate_encrypted_payload(body, required_recipient_ids=required)
        except DjangoValidationError as exc:
            return _json_error(request, " ".join(exc.messages), status=422)
        with transaction.atomic():
            mail = SecureMail.objects.create(
                station=station,
                sender=request.user,
                ciphertext=payload["ciphertext"],
                nonce=payload["nonce"],
                key_wraps=payload["key_wraps"],
                algo=payload["algo"],
            )
            SecureMailRecipient.objects.bulk_create(
                [SecureMailRecipient(mail=mail, user_id=user_id) for user_id in recipient_ids]
            )
            audit(
                request.user,
                station,
                "secure_mail.created",
                mail,
                {
                    "fields": ["ciphertext", "recipients"],
                    "recipient_count": len(recipient_ids),
                },
            )
        return JsonResponse({"ok": True, "id": mail.pk}, status=201)

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    received = (
        SecureMail.objects.filter(station=station, recipients__user=request.user)
        .select_related("sender")
        .distinct()
        .order_by("-created_at")[:40]
    )
    sent = (
        SecureMail.objects.filter(station=station, sender=request.user)
        .select_related("sender")
        .order_by("-created_at")[:40]
    )

    def _meta(mail):
        return {
            "id": mail.pk,
            "sender": {"id": mail.sender_id, "name": person_name(mail.sender)},
            "created_at": mail.created_at.isoformat(),
        }

    colleagues = public_keys_for_users(station_content_users(station).exclude(pk=request.user.pk))
    return JsonResponse(
        {
            "ok": True,
            "received": [_meta(mail) for mail in received],
            "sent": [_meta(mail) for mail in sent],
            "colleagues": colleagues,
        }
    )


@csrf_exempt
@require_GET
@api_token_required
def mail_detail(request, pk):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    mail = SecureMail.objects.filter(pk=pk, station=station).first()
    if mail is None:
        return _json_error(request, "Nicht gefunden.", status=404)
    is_recipient = SecureMailRecipient.objects.filter(mail=mail, user=request.user).exists()
    if mail.sender_id != request.user.id and not is_recipient:
        return _json_error(request, "Nicht gefunden.", status=404)
    if is_recipient:
        SecureMailRecipient.objects.filter(mail=mail, user=request.user, read_at__isnull=True).update(
            read_at=timezone.now()
        )
    envelope = serialize_message_for_client(mail, request.user.id)
    envelope["author_name"] = person_name(mail.sender)
    recipients = [
        {
            "id": recipient.user_id,
            "name": person_name(recipient.user),
            "read": bool(recipient.read_at),
        }
        for recipient in mail.recipients.select_related("user")
    ]
    return JsonResponse({"ok": True, "envelope": envelope, "recipients": recipients})


# --- Group chat -------------------------------------------------------------


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def groups(request):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        body = _parse_json(request) or {}
        try:
            group = chat_service.create_group(
                request.membership, name=body.get("name"), member_ids=body.get("member_ids")
            )
        except chat_service.ChatError as exc:
            return _json_error(request, exc.message, status=exc.status)
        return JsonResponse({"ok": True, "id": group.pk}, status=201)

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    results = [
        {
            "id": group.pk,
            "name": group.name,
            "member_count": group.member_count,
            "updated_at": group.updated_at.isoformat(),
        }
        for group in chat_service.own_groups(request.user, station)
    ]
    return JsonResponse({"ok": True, "results": results})


@csrf_exempt
@require_http_methods(["GET", "POST"])
@api_token_required
def group_detail(request, pk):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    group = chat_service.own_group(pk, user=request.user, station=station)
    if group is None:
        return _json_error(request, "Nicht gefunden.", status=404)
    if request.method == "POST":
        if not _scope_allowed(request.api_token, "write:chat"):
            return _json_error(request, "Scope write:chat fehlt.", status=403)
        role_error = _require_content_role(request)
        if role_error:
            return role_error
        return _send(request, _parse_json(request), group=group)

    if not _scope_allowed(request.api_token, "read:chat"):
        return _json_error(request, "Scope read:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    try:
        page = _history(request, group=group)
    except chat_service.ChatError as exc:
        return _chat_error(request, exc)
    return JsonResponse(
        {
            "ok": True,
            "id": group.pk,
            "name": group.name,
            "is_manager": chat_service.is_group_manager(group, request.membership),
            "members": chat_service.group_member_keys(group),
            **page,
        }
    )


@csrf_exempt
@require_http_methods(["POST"])
@api_token_required
def group_members(request, pk):
    station = request.membership.station
    module_error = _require_chat_module(request)
    if module_error:
        return module_error
    if not _scope_allowed(request.api_token, "write:chat"):
        return _json_error(request, "Scope write:chat fehlt.", status=403)
    role_error = _require_content_role(request)
    if role_error:
        return role_error
    group = chat_service.own_group(pk, user=request.user, station=station)
    if group is None:
        return _json_error(request, "Nicht gefunden.", status=404)
    body = _parse_json(request) or {}
    try:
        chat_service.change_group_members(group, request.membership, add=body.get("add"), remove=body.get("remove"))
    except chat_service.ChatError as exc:
        return _json_error(request, exc.message, status=exc.status)
    return JsonResponse({"ok": True, "members": chat_service.group_member_keys(group)})
