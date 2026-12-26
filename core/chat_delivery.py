"""Chatnachricht speichern, Datei binden und Empfänger per Push benachrichtigen.

Gemeinsamer Weg für Wachenchat, private Verläufe und Gruppen (App und Web).
Die Push-Meldung nennt weder Absender noch Inhalt (docs/adr/0003-chat-medien-und-push.md).
Sie wird erst nach dem Speichern eingereiht: Ein Fehler dabei hält keine
Nachricht auf. Versenden übernimmt der Push-Worker, hier öffnet sich keine
Netzverbindung.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .chat_media import bind_media, claim_media
from .crew_notifications import push_relay_enabled
from .messaging import conversation_blockers, station_content_users
from .models import (
    ChatGroup,
    ChatMessage,
    GroupMessage,
    PrivateConversation,
    PrivateMessage,
    PushOutbox,
    PushSubscription,
    Station,
)
from .notification_models import MobilePushDevice
from .services import audit

if TYPE_CHECKING:
    from django.contrib.auth.models import User

PUSH_TITLE = "Neue Nachricht"
PUSH_BODY = "Im Chat ist eine neue Nachricht eingegangen."
# Länger als die Reservierung im Push-Worker (300 s) wartet nur eine Meldung nach Fehlversuchen.
PUSH_LEASE = timedelta(seconds=300)
PUSH_RETRY_AFTER_NEW_MESSAGE = timedelta(seconds=60)


def deliver_message(
    *,
    user: User,
    station: Station,
    payload: dict[str, Any],
    media_ids: object = None,
    conversation: PrivateConversation | None = None,
    group: ChatGroup | None = None,
    client_id: uuid.UUID | None = None,
    reply_to_id: int | None = None,
) -> ChatMessage | PrivateMessage | GroupMessage:
    """Nachricht aus ``validate_encrypted_payload`` speichern; ohne Unterhaltung ist es der Wachenchat.

    Nachricht, Datei und Audit entstehen gemeinsam oder gar nicht. Wirft
    ``ChatMediaError``, wenn die Datei nicht passt, und ``IntegrityError``, wenn
    dieselbe Person ``client_id`` in dieser Unterhaltung schon benutzt hat.
    """
    envelope = {key: payload[key] for key in ("ciphertext", "nonce", "key_wraps", "algo")}
    row = {**envelope, "author": user, "client_id": client_id, "reply_to_id": reply_to_id}
    message: ChatMessage | PrivateMessage | GroupMessage
    with transaction.atomic():
        media = claim_media(media_ids, user=user, station=station, conversation=conversation, group=group)
        if conversation is not None:
            message = PrivateMessage.objects.create(conversation=conversation, **row)
            conversation.updated_at = timezone.now()
            conversation.save(update_fields=["updated_at"])
            action, key = "private_chat.message_created", f"private:{conversation.pk}"
            url = reverse("private_chat_thread", args=[conversation.pk])
        elif group is not None:
            message = GroupMessage.objects.create(group=group, **row)
            group.updated_at = timezone.now()
            group.save(update_fields=["updated_at"])
            action, key = "chat_group.message_created", f"group:{group.pk}"
            url = reverse("chat_group_thread", args=[group.pk])
        else:
            message = ChatMessage.objects.create(station=station, body="", is_encrypted=True, **row)
            action, key = "chat.message_created", f"station:{station.pk}"
            url = reverse("chat")
        fields = ["ciphertext"]
        if media is not None:
            bind_media(media, message)
            fields.append("media")
        details: dict[str, Any] = {"fields": fields}
        if isinstance(message, ChatMessage):
            details["encrypted"] = True
        audit(user, station, action, message, details)
        recipients = {int(user_id) for user_id in envelope["key_wraps"]} - {user.pk}
        transaction.on_commit(
            lambda: _enqueue_push(station, recipients, key, url=url, conversation=conversation, group=group),
            robust=True,
        )
    return message


@transaction.atomic
def _enqueue_push(
    station: Station,
    recipients: set[int],
    key: str,
    *,
    url: str,
    conversation: PrivateConversation | None = None,
    group: ChatGroup | None = None,
) -> None:
    """Je Gerät und Unterhaltung höchstens eine offene Meldung (``PushOutbox.dedupe_key``)."""
    # Kam die Sperre erst während des Sendens, bleibt das Gerät trotzdem stumm.
    if conversation is not None and conversation_blockers(conversation):
        return
    people = station_content_users(station).filter(pk__in=recipients)
    if group is not None:
        people = people.filter(chat_group_memberships__group=group)
    people = people.order_by().values("pk")
    base = {"title": PUSH_TITLE, "body": PUSH_BODY, "url": url}
    rows = []
    # Wie in crew_notifications: Zum Einreihen reichen Schalter und Adresse.
    if settings.WEB_PUSH_ENABLED:
        rows += [
            PushOutbox(
                station=station,
                user_id=user_id,
                subscription_id=pk,
                payload=base,
                dedupe_key=f"chat:{key}:web:{pk}",
            )
            for pk, user_id in PushSubscription.objects.filter(station=station, user__in=people)
            .order_by("pk")
            .values_list("pk", "user_id")
        ]
    if push_relay_enabled():
        rows += [
            PushOutbox(
                station=station,
                user_id=user_id,
                device_id=pk,
                payload=base,
                dedupe_key=f"chat:{key}:app:{pk}",
            )
            for pk, user_id in MobilePushDevice.objects.filter(station=station, user__in=people)
            .order_by("pk")
            .values_list("pk", "user_id")
        ]
    if rows:
        PushOutbox.objects.bulk_create(rows, ignore_conflicts=True)
        # Wartet die offene Meldung nach einem Ausfall noch bis zu sechs Stunden auf
        # den nächsten Versuch, bliebe auch jede neue Nachricht so lange stumm.
        now = timezone.now()
        PushOutbox.objects.filter(
            status=PushOutbox.Status.PENDING,
            dedupe_key__in=[row.dedupe_key for row in rows],
            next_attempt_at__gt=now + PUSH_LEASE,
        ).update(next_attempt_at=now + PUSH_RETRY_AFTER_NEW_MESSAGE)


def discard_private_push(conversation: PrivateConversation) -> None:
    """Noch nicht zugestellte Meldungen eines Einzelchats verwerfen (nach dem Sperren)."""
    PushOutbox.objects.filter(
        station_id=conversation.station_id,
        status=PushOutbox.Status.PENDING,
        dedupe_key__startswith=f"chat:private:{conversation.pk}:",
    ).update(status=PushOutbox.Status.DISCARDED)


def discard_group_push(group: ChatGroup, user_ids: set[int]) -> None:
    """Noch nicht zugestellte Meldungen entfernter Gruppenmitglieder verwerfen."""
    if not user_ids:
        return
    PushOutbox.objects.filter(
        station_id=group.station_id,
        user_id__in=user_ids,
        status=PushOutbox.Status.PENDING,
        dedupe_key__startswith=f"chat:group:{group.pk}:",
    ).update(status=PushOutbox.Status.DISCARDED)
