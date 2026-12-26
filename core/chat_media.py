"""Verschlüsselte Bilder und Videos im Chat (docs/adr/0003-chat-medien-und-push.md).

Gemeinsamer Dienst für Token-API und Web. Der Server prüft nur Größe, Person,
Unterhaltung und Frist; Art und Inhalt des Blocks kennt er nicht.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet, Sum
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.translation import gettext_noop as _

from .messaging import conversation_peer_available
from .models import (
    ChatGroup,
    ChatMedia,
    ChatMessage,
    GroupMessage,
    PrivateConversation,
    PrivateMessage,
    Station,
)
from .rate_limit import consume

if TYPE_CHECKING:
    from django.contrib.auth.models import User

TAG_BYTES = 16
MAX_BYTES = 8 * 1024 * 1024 + TAG_BYTES
MAX_PER_MESSAGE = 1
# Nie gesendete Blöcke: Frist und Höchstzahl je Person. So kann niemand mit
# Uploads ohne Nachricht den Speicher der Wache belegen.
UNBOUND_LIFETIME = timedelta(hours=24)
MAX_UNBOUND_PER_USER = 10
RATE_WINDOW_SECONDS = 60
UPLOADS_PER_MINUTE = 20
# Ein Verlauf zeigt bis zu 80 Nachrichten; die allgemeine Grenze von 120 wäre zu eng.
DOWNLOADS_PER_MINUTE = 240

CONTENT_TYPE = "application/octet-stream"
_SCOPE_RE = re.compile(r"(private|group):([1-9][0-9]{0,17})")
_UNBOUND = Q(station_message__isnull=True, private_message__isnull=True, group_message__isnull=True)
_HIDDEN = Q(station_message__is_hidden=True) | Q(private_message__is_hidden=True) | Q(group_message__is_hidden=True)


class ChatMediaError(Exception):
    """Abgelehnt; HTTP-Status und Text gehen so an den Client."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def media_enabled(station: Station) -> bool:
    return station.chat_enabled and station.chat_media_enabled


def _require_enabled(station: Station, *, status: int = 404) -> None:
    if not media_enabled(station):
        raise ChatMediaError(status, _("Bilder und Videos im Chat sind für diese Wache nicht eingeschaltet."))


def _require_rate(bucket: str, user: User, limit: int) -> None:
    if not consume(bucket, f"user:{user.pk}", limit=limit, window_seconds=RATE_WINDOW_SECONDS):
        raise ChatMediaError(429, _("Zu viele Anfragen. Bitte später erneut versuchen."))


def resolve_scope(raw: str, user: User, station: Station) -> dict[str, Any]:
    """``station``, ``private:<id>`` oder ``group:<id>`` – nur Unterhaltungen, die die Person lesen darf."""
    if raw == ChatMedia.Scope.STATION:
        return {"scope": raw}
    match = _SCOPE_RE.fullmatch(raw)
    if match is None:
        raise ChatMediaError(422, _("Unterhaltung (scope) ist ungültig."))
    pk = int(match[2])
    if match[1] == ChatMedia.Scope.PRIVATE:
        conversation = (
            PrivateConversation.objects.filter(pk=pk, station=station)
            .filter(Q(user_low=user) | Q(user_high=user))
            .first()
        )
        if conversation is not None:
            return {"scope": match[1], "conversation": conversation}
    else:
        group = ChatGroup.objects.filter(pk=pk, station=station, members__user=user).first()
        if group is not None:
            return {"scope": match[1], "group": group}
    raise ChatMediaError(404, _("Nicht gefunden."))


def _read_ciphertext(request: HttpRequest) -> bytes:
    """Körper lesen; die Länge steht vorher fest, nie mehr als ``MAX_BYTES`` im Speicher."""
    if request.content_type != CONTENT_TYPE:
        raise ChatMediaError(415, _("Content-Type application/octet-stream erwartet."))
    raw_length = request.META.get("CONTENT_LENGTH") or ""
    if not re.fullmatch(r"[0-9]{1,18}", raw_length):
        raise ChatMediaError(411, _("Content-Length fehlt."))
    length = int(raw_length)
    if length > MAX_BYTES:
        raise ChatMediaError(413, _("Die Datei ist zu groß (höchstens 8 MiB)."))
    if length <= TAG_BYTES:
        raise ChatMediaError(422, _("Die Datei ist leer oder unvollständig."))
    try:
        data = request.read(length)
    except OSError as exc:  # UnreadablePostError: Verbindung beim Hochladen abgebrochen
        raise ChatMediaError(400, _("Die Datei ist unvollständig angekommen.")) from exc
    if len(data) != length:
        raise ChatMediaError(400, _("Die Datei ist unvollständig angekommen."))
    return data


def _delete(media: QuerySet[ChatMedia]) -> int:
    """Zeilen erst sperren: Eine gerade gesendete Datei fällt dann nicht mehr unter den Filter."""
    pks = list(media.select_for_update().values_list("pk", flat=True))
    return ChatMedia.objects.filter(pk__in=pks).delete()[0] if pks else 0


def store_upload(request: HttpRequest, *, user: User, station: Station) -> ChatMedia:
    _require_enabled(station)
    _require_rate("chat_media_upload", user, UPLOADS_PER_MINUTE)
    target = resolve_scope(request.GET.get("scope", ""), user, station)
    conversation = target.get("conversation")
    if conversation is not None and not conversation_peer_available(conversation, user, station):
        raise ChatMediaError(422, _("Diese Person kann hier keine Nachrichten mehr empfangen."))
    data = _read_ciphertext(request)
    with transaction.atomic():
        # Uploads einer Wache nacheinander, damit parallele das Kontingent nicht
        # überschreiten. NO KEY sperrt keine anderen Einträge der Wache.
        Station.objects.select_for_update(no_key=True).only("pk").get(pk=station.pk)
        own = ChatMedia.objects.filter(_UNBOUND, station=station, uploader=user).order_by("-created_at")
        surplus = list(own.values_list("pk", flat=True)[MAX_UNBOUND_PER_USER - 1 :])
        if surplus:
            _delete(ChatMedia.objects.filter(_UNBOUND, pk__in=surplus))
        used = ChatMedia.objects.filter(station=station).aggregate(total=Sum("size"))["total"] or 0
        if used + len(data) > settings.CHAT_MEDIA_QUOTA_MB * 1024 * 1024:
            raise ChatMediaError(409, _("Der Speicher für Bilder und Videos dieser Wache ist voll."))
        return ChatMedia.objects.create(
            station=station,
            uploader=user,
            data=data,
            size=len(data),
            expires_at=timezone.now() + timedelta(days=settings.CHAT_MEDIA_RETENTION_DAYS),
            **target,
        )


def claim_media(
    media_ids: object,
    *,
    user: User,
    station: Station,
    conversation: PrivateConversation | None = None,
    group: ChatGroup | None = None,
) -> ChatMedia | None:
    """Datei für eine neue Nachricht sperren und prüfen; nur in einer Transaktion aufrufen."""
    if media_ids is None or media_ids == []:
        return None
    invalid = ChatMediaError(
        422, _("Die Datei passt nicht zu dieser Nachricht oder ist abgelaufen. Bitte neu auswählen.")
    )
    if not isinstance(media_ids, list) or len(media_ids) > MAX_PER_MESSAGE or not isinstance(media_ids[0], str):
        raise invalid
    _require_enabled(station, status=422)
    try:
        media_id = uuid.UUID(media_ids[0])
    except ValueError:
        raise invalid from None
    if conversation is not None:
        scope = ChatMedia.Scope.PRIVATE
    elif group is not None:
        scope = ChatMedia.Scope.GROUP
    else:
        scope = ChatMedia.Scope.STATION
    now = timezone.now()
    media = (
        ChatMedia.objects.select_for_update()
        .defer("data")
        .filter(
            _UNBOUND,
            pk=media_id,
            station=station,
            uploader=user,
            scope=scope,
            conversation=conversation,
            group=group,
            expires_at__gt=now,
            created_at__gt=now - UNBOUND_LIFETIME,
        )
        .first()
    )
    if media is None:
        raise invalid
    return media


def bind_media(media: ChatMedia, message: ChatMessage | PrivateMessage | GroupMessage) -> None:
    field = f"{media.scope}_message"
    setattr(media, field, message)
    media.save(update_fields=[field])


def readable_media(media_id: uuid.UUID, *, user: User, station: Station) -> ChatMedia:
    """Datei einer sichtbaren Nachricht aus einer Unterhaltung, die die Person jetzt lesen darf."""
    _require_enabled(station)
    _require_rate("chat_media_download", user, DOWNLOADS_PER_MINUTE)
    media = (
        ChatMedia.objects.filter(pk=media_id, station=station)
        .exclude(_UNBOUND)
        .exclude(_HIDDEN)
        .filter(
            Q(scope=ChatMedia.Scope.STATION)
            | Q(conversation__user_low=user)
            | Q(conversation__user_high=user)
            | Q(group__in=ChatGroup.objects.filter(members__user=user))
        )
        .first()
    )
    if media is None:
        raise ChatMediaError(404, _("Nicht gefunden."))
    if media.expires_at <= timezone.now() or not media.size:
        raise ChatMediaError(410, _("Die Datei ist abgelaufen."))
    return media


def media_response(media: ChatMedia) -> HttpResponse:
    response = HttpResponse(bytes(media.data), content_type=CONTENT_TYPE)
    response["Content-Disposition"] = "attachment"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def upload_payload(media: ChatMedia) -> dict[str, object]:
    return {"ok": True, "id": str(media.pk), "expires_at": media.expires_at.isoformat()}


def purge_chat_media(now=None) -> int:
    """Abgelaufene Blöcke leeren, nie gesendete und ausgeblendete löschen (``housekeeping``)."""
    now = now or timezone.now()
    with transaction.atomic():
        removed = _delete(
            ChatMedia.objects.filter(_UNBOUND).filter(
                Q(created_at__lte=now - UNBOUND_LIFETIME) | Q(expires_at__lte=now)
            )
        )
        # Über IDs statt Join: FOR UPDATE geht nicht auf die leere Seite eines OUTER JOIN.
        hidden = list(ChatMedia.objects.filter(_HIDDEN).values_list("pk", flat=True))
        if hidden:
            removed += ChatMedia.objects.filter(pk__in=hidden).delete()[0]
        removed += ChatMedia.objects.filter(expires_at__lte=now, size__gt=0).update(data=b"", size=0)
    return removed
