"""E2EE crypto setup, private chat, and secure internal mail."""

from __future__ import annotations

import json

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_noop as _noop
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import chat_service
from .access import CONTENT_ROLES, get_membership, membership_required, station_module_required
from .auth_session import STEP_UP_MAX_AGE_SECONDS, is_auth_fresh, stale_auth_redirect
from .avatars import initials_for
from .chat_identity import IdentityError, kdf_for_web, save_identity
from .chat_media import (
    RATE_WINDOW_SECONDS,
    ChatMediaError,
    media_response,
    readable_media,
    store_upload,
    upload_payload,
)
from .messaging import (
    conversation_blockers,
    key_fingerprint,
    ordered_pair,
    parse_user_ids,
    public_keys_for_users,
    serialize_message_for_client,
    station_content_users,
    user_can_access_conversation,
    validate_encrypted_payload,
)
from .models import (
    PrivateConversation,
    SecureMail,
    SecureMailRecipient,
    UserCryptoIdentity,
)
from .services import audit


def _json_body(request):
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
        return data if isinstance(data, dict) else None
    except UnicodeDecodeError, json.JSONDecodeError:
        return None


def _require_crypto(user):
    return UserCryptoIdentity.objects.filter(user=user).first()


@require_http_methods(["GET", "POST"])
def crypto_setup(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={reverse('crypto_setup')}")
    if request.method == "POST" and request.headers.get("Content-Type", "").startswith("application/json"):
        body = _json_body(request)
        if not body:
            return JsonResponse({"ok": False, "error": gettext("Ungültige Anfrage.")}, status=400)
        membership = get_membership(request.user)
        try:
            save_identity(
                request.user,
                membership.station if membership else None,
                body,
                default_iterations=210_000,
                allow_change=lambda replaced: _require_fresh_login(request),
            )
        except IdentityError as exc:
            status = {"conflict": 409, "denied": 403}.get(exc.reason, 400)
            return JsonResponse({"ok": False, "error": gettext(exc.message)}, status=status)
        return JsonResponse({"ok": True})
    if request.method == "GET" and request.GET.get("aendern") == "1":
        stale = stale_auth_redirect(
            request,
            f"{reverse('crypto_setup')}?aendern=1",
            message=gettext("Zur Sicherheit bitte erneut anmelden, um den Chat-Schlüssel zu ändern."),
        )
        if stale:
            return stale
    identity = _require_crypto(request.user)
    return render(
        request,
        "core/crypto_setup.html",
        {
            "identity": identity,
            "has_keys": identity is not None,
            "fingerprint": key_fingerprint(identity.public_jwk) if identity else None,
            "can_change": is_auth_fresh(request, STEP_UP_MAX_AGE_SECONDS),
            "own_names": [request.user.first_name, request.user.last_name, request.user.get_username()],
        },
    )


def _require_fresh_login(request) -> None:
    """Eine offen gelassene Sitzung darf keinen Schlüssel austauschen."""
    if not is_auth_fresh(request, STEP_UP_MAX_AGE_SECONDS):
        raise IdentityError(
            _noop("Zur Sicherheit bitte neu anmelden. Danach kannst du den Chat-Schlüssel 15 Minuten lang ändern."),
            "denied",
        )


@require_GET
def crypto_bundle(request):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "Nicht angemeldet."}, status=401)
    identity = _require_crypto(request.user)
    kdf_new = kdf_for_web(request.user, identity)
    if not identity:
        return JsonResponse({"ok": False, "configured": False, "kdf": None, "kdf_new": kdf_new})
    return JsonResponse(
        {
            "ok": True,
            "configured": True,
            "user_id": request.user.id,
            "public_jwk": identity.public_jwk,
            "wrapped_private_jwk": identity.wrapped_private_jwk,
            "kdf": identity.kdf,
            "kdf_new": kdf_new,
            "kdf_salt": identity.kdf_salt,
            "kdf_iterations": identity.kdf_iterations,
        }
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@require_GET
def station_member_keys(request):
    users = station_content_users(request.membership.station)
    return JsonResponse(
        {
            "ok": True,
            "members": public_keys_for_users(users),
        }
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def private_chat_home(request):
    station = request.membership.station
    identity = _require_crypto(request.user)
    conversations = (
        PrivateConversation.objects.filter(station=station)
        .filter(Q(user_low=request.user) | Q(user_high=request.user))
        .select_related("user_low", "user_high")
        .order_by("-updated_at")[:50]
    )
    peers = []
    for item in conversations:
        other = item.other_user(request.user)
        peers.append(
            {
                "id": item.pk,
                "other_id": other.id,
                "other_name": other.first_name or other.username,
                "initials": initials_for(other),
                "updated_at": item.updated_at,
            }
        )
    colleagues = []
    keyed = {
        row["user_id"]: row["has_keys"]
        for row in public_keys_for_users(station_content_users(station).exclude(pk=request.user.pk))
    }
    for user in station_content_users(station).exclude(pk=request.user.pk):
        colleagues.append(
            {
                "id": user.id,
                "label": user.first_name or user.username,
                "has_keys": keyed.get(user.id, False),
            }
        )
    if request.method == "POST":
        data = (_json_body(request) or {}) if request.content_type == "application/json" else request.POST
        try:
            peer_id = int(data.get("peer_id"))
        except TypeError, ValueError, OverflowError:
            messages.error(request, "Bitte einen Kollegen wählen.")
            return redirect("private_chat_home")
        peer = get_object_or_404(
            station_content_users(station),
            pk=peer_id,
        )
        try:
            low, high = ordered_pair(request.user.id, peer.id)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("private_chat_home")
        conversation, _ = PrivateConversation.objects.get_or_create(
            station=station,
            user_low_id=low,
            user_high_id=high,
        )
        return redirect("private_chat_thread", pk=conversation.pk)
    return render(
        request,
        "core/private_chat_home.html",
        {
            "peers": peers,
            "colleagues": colleagues,
            "has_keys": identity is not None,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def private_chat_thread(request, pk):
    station = request.membership.station
    conversation = get_object_or_404(PrivateConversation, pk=pk, station=station)
    if not user_can_access_conversation(request.user, conversation):
        raise Http404
    identity = _require_crypto(request.user)
    other = conversation.other_user(request.user)
    if request.method == "POST" and request.headers.get("Content-Type", "").startswith("application/json"):
        if not identity:
            return JsonResponse({"ok": False, "error": "Bitte zuerst Schlüssel einrichten."}, status=400)
        return chat_service.send_response(request, conversation=conversation)

    return render(
        request,
        "core/private_chat_thread.html",
        {
            **chat_service.thread_context(
                public_keys_for_users([request.user, other]), request.membership, conversation=conversation
            ),
            "is_blocked": request.user.pk in conversation_blockers(conversation),
            "conversation": conversation,
            "other": other,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@require_GET
def private_chat_updates(request, pk):
    station = request.membership.station
    conversation = get_object_or_404(PrivateConversation, pk=pk, station=station)
    if not user_can_access_conversation(request.user, conversation):
        raise Http404
    return chat_service.updates_response(
        request,
        public_keys_for_users([request.user, conversation.other_user(request.user)]),
        request.membership,
        conversation=conversation,
    )


def _media_error(error):
    response = JsonResponse({"ok": False, "error": gettext(error.message)}, status=error.status)
    if error.status == 429:
        response["Retry-After"] = str(RATE_WINDOW_SECONDS)
    return response


@membership_required(CONTENT_ROLES)
@require_POST
def chat_media_upload(request):
    """Verschlüsselte Datei hochladen – wie ``POST /api/v1/chat/media/``, mit Sitzung und CSRF-Schutz."""
    try:
        media = store_upload(request, user=request.user, station=request.membership.station)
    except ChatMediaError as exc:
        return _media_error(exc)
    return JsonResponse(upload_payload(media), status=201)


@membership_required(CONTENT_ROLES)
@require_GET
def chat_media_download(request, pk):
    try:
        media = readable_media(pk, user=request.user, station=request.membership.station)
    except ChatMediaError as exc:
        return _media_error(exc)
    return media_response(media)


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_http_methods(["GET", "POST"])
def secure_mail_inbox(request):
    station = request.membership.station
    identity = _require_crypto(request.user)
    received = (
        SecureMail.objects.filter(station=station, recipients__user=request.user)
        .select_related("sender")
        .distinct()[:40]
    )
    sent = SecureMail.objects.filter(station=station, sender=request.user).select_related("sender")[:40]
    colleagues = public_keys_for_users(station_content_users(station).exclude(pk=request.user.pk))
    if request.method == "POST" and request.headers.get("Content-Type", "").startswith("application/json"):
        if not identity:
            return JsonResponse({"ok": False, "error": "Bitte zuerst Schlüssel einrichten."}, status=400)
        body = _json_body(request)
        if not body:
            return JsonResponse({"ok": False, "error": "Ungültige Anfrage."}, status=400)
        recipient_ids = body.get("recipient_ids") or []
        if not isinstance(recipient_ids, list) or not recipient_ids:
            return JsonResponse({"ok": False, "error": "Bitte Empfänger wählen."}, status=400)
        try:
            recipient_ids = sorted(parse_user_ids(recipient_ids))
        except TypeError, ValueError, OverflowError:
            return JsonResponse({"ok": False, "error": "Empfänger ungültig."}, status=400)
        if request.user.id in recipient_ids:
            return JsonResponse({"ok": False, "error": "Eigenversand ist nicht vorgesehen."}, status=400)
        allowed = set(station_content_users(station).filter(pk__in=recipient_ids).values_list("id", flat=True))
        if set(recipient_ids) != allowed:
            return JsonResponse({"ok": False, "error": "Empfänger gehören nicht zur Wache."}, status=400)
        required = set(recipient_ids) | {request.user.id}
        try:
            payload = validate_encrypted_payload(body, required_recipient_ids=required)
        except ValidationError as exc:
            return JsonResponse({"ok": False, "error": " ".join(exc.messages)}, status=400)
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
        return JsonResponse({"ok": True, "id": mail.pk, "redirect": reverse("secure_mail_detail", args=[mail.pk])})

    return render(
        request,
        "core/secure_mail_inbox.html",
        {
            "received": received,
            "sent": sent,
            "colleagues_json": json.dumps(colleagues),
            "has_keys": identity is not None,
            "viewer_id": request.user.id,
        },
    )


@membership_required(CONTENT_ROLES)
@station_module_required("chat_enabled")
@never_cache
@require_GET
def secure_mail_detail(request, pk):
    station = request.membership.station
    mail = get_object_or_404(SecureMail, pk=pk, station=station)
    is_recipient = SecureMailRecipient.objects.filter(mail=mail, user=request.user).exists()
    if mail.sender_id != request.user.id and not is_recipient:
        # Master-Admin and others must not read foreign mail.
        raise Http404
    if is_recipient:
        SecureMailRecipient.objects.filter(mail=mail, user=request.user, read_at__isnull=True).update(
            read_at=timezone.now()
        )
    envelope = serialize_message_for_client(mail, request.user.id)
    recipients = list(SecureMailRecipient.objects.filter(mail=mail).select_related("user"))
    return render(
        request,
        "core/secure_mail_detail.html",
        {
            "mail": mail,
            "envelope_json": json.dumps(envelope),
            "recipients": recipients,
            "has_keys": _require_crypto(request.user) is not None,
            "viewer_id": request.user.id,
        },
    )
