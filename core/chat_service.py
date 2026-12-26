"""Wachenchat, Einzelchats und Gruppen: ein gemeinsamer Weg für Token-API und Web.

Rechte und Empfänger stehen nur hier. Die Aufrufer prüfen vorher Modulschalter
und Rolle; jede Abfrage bekommt die Wache der aktiven Mitgliedschaft. Der Server
sieht nur Chiffrat, siehe ``core/messaging.py``.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, QuerySet
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_noop as _

from .avatars import initials_for
from .chat_backgrounds import background_choices
from .chat_delivery import deliver_message, discard_group_push
from .chat_identity import notify_group_members
from .chat_media import RATE_WINDOW_SECONDS, ChatMediaError
from .messaging import (
    conversation_blockers,
    conversation_peer_available,
    is_storable_text,
    parse_user_ids,
    public_keys_for_users,
    serialize_message_for_client,
    station_content_users,
    validate_encrypted_payload,
)
from .models import (
    ChatGroup,
    ChatGroupMember,
    ChatMessage,
    ChatReport,
    GroupMessage,
    Membership,
    PrivateConversation,
    PrivateMessage,
    Station,
    UserCryptoIdentity,
    UserProfile,
)
from .services import audit

if TYPE_CHECKING:
    from django.contrib.auth.models import User

HISTORY_LIMIT = 80
TEXT_MAX = 2000
GROUP_NAME_MAX = 120
MAX_CURSOR = 2**63 - 1


class ChatError(Exception):
    """Abgelehnt; Status und Text gehen so an die App, das Web meldet Eingabefehler mit 400."""

    def __init__(self, message: str, *, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def person_name(user: User | None) -> str:
    return (user.first_name or user.username) if user else ""


# --- Verlauf ------------------------------------------------------------------


def thread_messages(
    station: Station, *, conversation: PrivateConversation | None = None, group: ChatGroup | None = None
) -> QuerySet[Any]:
    """Alle Nachrichten einer Unterhaltung, auch ausgeblendete; ohne Angabe der Wachenchat."""
    rows: QuerySet[Any]
    if conversation is not None:
        rows = PrivateMessage.objects.filter(conversation=conversation, conversation__station=station)
    elif group is not None:
        rows = GroupMessage.objects.filter(group=group, group__station=station)
    else:
        rows = ChatMessage.objects.filter(station=station)
    return rows.order_by("-created_at", "-pk")


def visible_messages(
    station: Station, *, conversation: PrivateConversation | None = None, group: ChatGroup | None = None
) -> QuerySet[Any]:
    """Sichtbare Nachrichten einer Unterhaltung, neueste zuerst; ohne Angabe der Wachenchat."""
    rows = thread_messages(station, conversation=conversation, group=group)
    return rows.filter(is_hidden=False).select_related("author")


def find_message(rows: QuerySet[Any], raw: object) -> Any:
    """Nachricht mit dieser Nummer in ``rows``; Fremdes und Unbekanntes antwortet gleich."""
    if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,40}", raw):
        raw = int(raw)
    if not isinstance(raw, int) or isinstance(raw, bool):
        raise ChatError(_("Nachricht (ID) ist ungültig."))
    message = rows.filter(pk=raw).first() if 0 < raw <= MAX_CURSOR else None
    if message is None:
        raise ChatError(_("Nicht gefunden."), status=404)
    return message


def feed_item(message: Any, viewer: User) -> dict[str, Any]:
    data = serialize_message_for_client(message, viewer.pk)
    data["author_name"] = person_name(message.author)
    data["is_own"] = message.author_id == viewer.pk
    data["reply_to"] = message.reply_to_id
    return data


def history_page(
    station: Station,
    *,
    before: object = None,
    conversation: PrivateConversation | None = None,
    group: ChatGroup | None = None,
) -> tuple[list[Any], bool]:
    """Die neuesten Nachrichten oder die vor ``before``, älteste zuerst, und ob es noch ältere gibt."""
    rows = visible_messages(station, conversation=conversation, group=group)
    if before is not None:
        # Auch eine inzwischen gelöschte Nachricht bleibt ein gültiger Startpunkt.
        start = find_message(thread_messages(station, conversation=conversation, group=group), before)
        rows = rows.filter(created_at__lte=start.created_at).exclude(created_at=start.created_at, pk__gte=start.pk)
    page = list(rows[: HISTORY_LIMIT + 1])
    return page[HISTORY_LIMIT - 1 :: -1], len(page) > HISTORY_LIMIT


def history(viewer: User, station: Station, **thread: Any) -> dict[str, Any]:
    """Verlauf für die Token-API; Angaben wie ``history_page``."""
    rows, has_more = history_page(station, **thread)
    return {"results": [feed_item(item, viewer) for item in rows], "has_more": has_more}


def _web_items(rows: list[Any], viewer: User) -> list[dict[str, Any]]:
    """Nachrichten wie in ``history``, dazu Initialen und Profilbild für die Webseite."""
    # Nur die IDs: Die Bilder selbst blieben sonst bei jedem Nachladen im Speicher.
    with_avatar = set(
        UserProfile.objects.filter(user_id__in={item.author_id for item in rows}, avatar__isnull=False)
        .exclude(avatar=b"")
        .values_list("user_id", flat=True)
    )
    return [
        {
            **feed_item(item, viewer),
            "initials": initials_for(item.author),
            "has_avatar": item.author_id in with_avatar,
        }
        for item in rows
    ]


def page_context(membership: Membership) -> str:
    return f"{membership.station_id}:{membership.user_id}"


def thread_context(members: list[dict[str, Any]], membership: Membership, **thread: Any) -> dict[str, Any]:
    """Gemeinsamer Inhalt der drei Verlaufsseiten (``templates/core/_chat_thread.html``)."""
    viewer = membership.user
    rows, has_more = history_page(membership.station, **thread)
    feed = _web_items(rows, viewer)
    return {
        "feed": feed,
        "feed_json": json.dumps(feed),
        "has_more": has_more,
        "members_json": json.dumps(members),
        "has_keys": UserCryptoIdentity.objects.filter(user=viewer).exists(),
        "viewer_id": viewer.pk,
        "page_context": page_context(membership),
        "text_max": TEXT_MAX,
        "backgrounds": background_choices(),
        "report_reasons": ChatReport.Reason.choices,
    }


def _number(raw: str | None) -> int:
    return min(int(raw), MAX_CURSOR) if raw and raw.isascii() and raw.isdigit() and len(raw) < 20 else 0


def updates_response(
    request: HttpRequest, members: list[dict[str, Any]], membership: Membership, **thread: Any
) -> JsonResponse:
    """Neues seit ``?nach=<id>`` oder mit ``?before=<id>`` die Seite davor.

    ``ids`` nennt alles Sichtbare ab ``?ab=<id>`` (älteste geladene Nachricht),
    damit Gelöschtes verschwindet; ohne ``ab`` nur die neuesten. ``context``
    ändert sich, wenn in einem anderen Fenster Wache oder Konto gewechselt
    wurde; die offene Seite sperrt sich dann.
    """
    station = membership.station
    before, oldest = _number(request.GET.get("before")), _number(request.GET.get("ab"))
    data: dict[str, Any] = {"ok": True, "context": page_context(membership)}
    if before:
        try:
            rows, data["has_more"] = history_page(station, before=before, **thread)
        except ChatError as exc:
            return _error(gettext(exc.message))
    else:
        visible = visible_messages(station, **thread)
        after = _number(request.GET.get("nach"))
        if after:
            rows = list(visible.filter(pk__gt=after)[:HISTORY_LIMIT])[::-1]
        else:
            rows, data["has_more"] = history_page(station, **thread)
        start = thread_messages(station, **thread).filter(pk=oldest).first() if oldest else None
        ids = visible.values_list("pk", flat=True)
        data["ids"] = list(ids.filter(created_at__gte=start.created_at) if start else ids[:HISTORY_LIMIT])
        data["members"] = members
    data["results"] = _web_items(rows, membership.user)
    response = JsonResponse(data)
    response["Cache-Control"] = "private, no-store"
    return response


# --- Senden ---------------------------------------------------------------------


def _require_unblocked(conversation: PrivateConversation, user: User) -> None:
    blockers = conversation_blockers(conversation)
    if user.pk in blockers:
        raise ChatError(_("Du hast diese Person blockiert. Gib sie frei, um ihr zu schreiben."), status=403)
    if blockers:
        raise ChatError(_("Die Nachricht kann nicht zugestellt werden."), status=403)


def send_message(
    body: dict[str, Any],
    *,
    user: User,
    station: Station,
    conversation: PrivateConversation | None = None,
    group: ChatGroup | None = None,
) -> ChatMessage | PrivateMessage | GroupMessage:
    """Umschläge genau für die Empfänger der Unterhaltung verlangen und speichern.

    ``body`` ist das JSON aus App oder Web: Chiffrat und, falls gewünscht,
    ``media_ids``, ``client_id`` und ``reply_to``. Schickt ein Gerät dieselbe
    ``client_id`` noch einmal, kommt die schon gespeicherte Nachricht zurück.
    Wirft ``ChatError`` oder, wenn die Datei nicht passt, ``ChatMediaError``.
    """
    thread = thread_messages(station, conversation=conversation, group=group)
    client_id = _client_id(body.get("client_id"))
    # Zuerst: Empfänger, Sperre oder Datei können sich seit dem ersten Versuch geändert haben.
    known = _already_sent(thread, user, client_id)
    if known is not None:
        return known
    if conversation is not None:
        _require_unblocked(conversation, user)
        if not conversation_peer_available(conversation, user, station):
            raise ChatError(_("Diese Person kann hier keine Nachrichten mehr empfangen."), status=403)
        required = {user.pk, conversation.other_user(user).pk}
    else:
        members = group_member_users(group) if group is not None else list(station_content_users(station))
        required = set(UserCryptoIdentity.objects.filter(user__in=members).values_list("user_id", flat=True))
        if user.pk not in required:
            raise ChatError(_("Eigene Schlüssel fehlen. Bitte zuerst Schlüssel einrichten."), status=409)
    try:
        payload = validate_encrypted_payload(body, required_recipient_ids=required)
    except ValidationError as exc:
        raise ChatError(" ".join(exc.messages)) from exc
    reply_to_id = _reply_to(thread, body.get("reply_to"))
    try:
        with transaction.atomic():
            if conversation is not None:
                # Auch wenn die Sperre erst nach der ersten Prüfung kam: Die kurze
                # Transaktion prüft erneut, ohne zusätzliche Zeilensperren zu setzen.
                _require_unblocked(conversation, user)
            return deliver_message(
                user=user,
                station=station,
                payload=payload,
                media_ids=body.get("media_ids"),
                conversation=conversation,
                group=group,
                client_id=client_id,
                reply_to_id=reply_to_id,
            )
    except IntegrityError, ChatMediaError:
        # Derselbe Versuch lief gleichzeitig und war schneller; er hat auch die Datei gebunden.
        known = _already_sent(thread, user, client_id)
        if known is None:
            raise
        return known


def _client_id(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(value)  # type: ignore[arg-type]
    except (AttributeError, TypeError, ValueError) as exc:
        raise ChatError(_("Kennung der Nachricht (client_id) ist ungültig.")) from exc


def _already_sent(thread: QuerySet[Any], user: User, client_id: uuid.UUID | None) -> Any:
    return thread.filter(author=user, client_id=client_id).first() if client_id is not None else None


def _reply_to(thread: QuerySet[Any], value: object) -> int | None:
    if value is None:
        return None
    try:
        return find_message(thread.filter(is_hidden=False), value).pk
    except ChatError as exc:
        raise ChatError(_("Die Nachricht, auf die du antwortest, gibt es hier nicht mehr.")) from exc


def _error(message: str, status: int = 400) -> JsonResponse:
    return JsonResponse({"ok": False, "error": message}, status=status)


def send_response(
    request: HttpRequest, *, conversation: PrivateConversation | None = None, group: ChatGroup | None = None
) -> JsonResponse:
    """JSON-Nachricht aus der Webseite (Sitzung und CSRF-Schutz) senden."""
    membership: Membership = request.membership  # type: ignore[attr-defined]
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
    except UnicodeDecodeError, json.JSONDecodeError:
        body = None
    if not isinstance(body, dict):
        return _error(gettext("Ungültige Anfrage."))
    try:
        message = send_message(
            body, user=membership.user, station=membership.station, conversation=conversation, group=group
        )
    except ChatError as exc:
        return _error(gettext(exc.message))
    except ChatMediaError as exc:
        response = _error(gettext(exc.message), exc.status)
        if exc.status == 429:
            response["Retry-After"] = str(RATE_WINDOW_SECONDS)
        return response
    return JsonResponse({"ok": True, "id": message.pk})


# --- Gruppen ----------------------------------------------------------------------


def own_groups(user: User, station: Station) -> QuerySet[ChatGroup]:
    mine = ChatGroupMember.objects.filter(user=user).values("group")
    return (
        ChatGroup.objects.filter(station=station, pk__in=mine)
        .annotate(member_count=Count("members"))
        .order_by("-updated_at")[:50]
    )


def own_group(pk: int, *, user: User, station: Station) -> ChatGroup | None:
    """Gruppe der eigenen Wache, in der die Person jetzt Mitglied ist."""
    return ChatGroup.objects.filter(
        pk=pk, station=station, pk__in=ChatGroupMember.objects.filter(user=user).values("group")
    ).first()


def group_member_users(group: ChatGroup) -> list[User]:
    return list(station_content_users(group.station).filter(chat_group_memberships__group=group))


def group_member_keys(group: ChatGroup) -> list[dict[str, Any]]:
    return public_keys_for_users(group_member_users(group))


def is_group_manager(group: ChatGroup, membership: Membership) -> bool:
    return group.created_by_id == membership.user_id or membership.role == Membership.Role.ADMIN


def _member_ids(values: object) -> set[int]:
    if not isinstance(values, list):
        raise ChatError(_("Mitglieder ungültig."))
    try:
        return parse_user_ids(values)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ChatError(_("Mitglieder ungültig.")) from exc


def _require_station_people(user_ids: set[int], station: Station) -> None:
    if user_ids != set(station_content_users(station).filter(pk__in=user_ids).values_list("id", flat=True)):
        raise ChatError(_("Mitglieder gehören nicht zur Wache."))


def create_group(membership: Membership, *, name: object, member_ids: object) -> ChatGroup:
    user, station = membership.user, membership.station
    if not is_storable_text(name):
        raise ChatError(_("Bitte einen Gruppennamen angeben."))
    title = name.strip()
    if not 1 <= len(title) <= GROUP_NAME_MAX:
        raise ChatError(_("Bitte einen Gruppennamen angeben."))
    people = _member_ids(member_ids or []) | {user.pk}
    _require_station_people(people, station)
    with transaction.atomic():
        group = ChatGroup.objects.create(station=station, name=title, created_by=user)
        ChatGroupMember.objects.bulk_create([ChatGroupMember(group=group, user_id=uid) for uid in sorted(people)])
        audit(user, station, "chat_group.created", group, {"fields": ["name"], "member_count": len(people)})
    return group


def change_group_members(
    group: ChatGroup, membership: Membership, *, add: object = None, remove: object = None
) -> None:
    """Mitglieder ändern: die anlegende Person und Master-Admins; alle anderen nur sich selbst entfernen."""
    manager = is_group_manager(group, membership)
    denied = ChatError(_("Nur Ersteller oder Admin dürfen Mitglieder verwalten."), status=403)
    if not manager and (add or not remove):
        raise denied
    add_ids, remove_ids = _member_ids(add or []), _member_ids(remove or [])
    if not manager and remove_ids != {membership.user_id}:
        raise denied
    if add_ids:
        _require_station_people(add_ids, group.station)
    # Die anlegende Person bleibt immer in der Gruppe.
    remove_ids.discard(group.created_by_id)
    with transaction.atomic():
        new_ids = {uid for uid in sorted(add_ids) if ChatGroupMember.objects.get_or_create(group=group, user_id=uid)[1]}
        if remove_ids:
            ChatGroupMember.objects.filter(group=group, user_id__in=remove_ids).delete()
            discard_group_push(group, remove_ids)
        group.updated_at = timezone.now()
        group.save(update_fields=["updated_at"])
        audit(
            membership.user,
            group.station,
            "chat_group.members_changed",
            group,
            {"fields": ["members"], "added": len(add_ids), "removed": len(remove_ids)},
        )
        if new_ids:
            people = group_member_users(group)
            notify_group_members(group, [person for person in people if person.pk in new_ids], people)
