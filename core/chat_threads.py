"""Stand, Übersicht, Lesestände, Löschen, Melden und Sperren im Chat (ADR-0005).

Gemeinsamer Dienst für Token-API und Web. ``thread`` ist überall das Ergebnis
von ``find_thread``: leer für den Wachenchat, sonst ``conversation`` oder
``group``. Wer eine Unterhaltung nicht lesen darf, bekommt ``404``.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from django.db import transaction
from django.db.models import Count, F, OuterRef, Q, QuerySet, Subquery, Value
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext_noop as _

from .chat_delivery import discard_private_push
from .chat_media import RATE_WINDOW_SECONDS, ChatMediaError, resolve_scope
from .chat_service import (
    HISTORY_LIMIT,
    ChatError,
    feed_item,
    find_message,
    person_name,
    thread_messages,
    visible_messages,
)
from .messaging import ordered_pair, parse_user_ids, station_content_users
from .models import (
    ChatBlock,
    ChatGroup,
    ChatGroupMember,
    ChatMedia,
    ChatMessage,
    ChatReadState,
    ChatReport,
    GroupMessage,
    Membership,
    PrivateConversation,
    PrivateMessage,
    Station,
    UserCryptoIdentity,
)
from .rate_limit import consume
from .services import audit

if TYPE_CHECKING:
    from django.contrib.auth.models import User

UNREAD_MAX = 99
REPORT_TEXT_MAX = 2000
REPORTS_PER_MINUTE = 10
# Feld in ChatMedia und Bereich in ChatReport je Nachrichtentabelle.
MESSAGE_SCOPES = {ChatMessage: "station", PrivateMessage: "private", GroupMessage: "group"}


def find_thread(raw: object, *, user: User, station: Station) -> dict[str, Any]:
    """``station``, ``private:<id>`` oder ``group:<id>`` als Angaben für ``visible_messages`` und ``send_message``."""
    try:
        thread = resolve_scope(raw if isinstance(raw, str) else "", user, station)
    except ChatMediaError as exc:
        raise ChatError(exc.message, status=exc.status) from exc
    del thread["scope"]
    return thread


# --- Stand ----------------------------------------------------------------------


def _people(station: Station, *, conversation: PrivateConversation | None = None, group: ChatGroup | None = None):
    if conversation is not None:
        return [conversation.user_low_id, conversation.user_high_id]
    users = station_content_users(station)
    if group is not None:
        users = users.filter(chat_group_memberships__group=group)
    return list(users.order_by("pk").values_list("pk", flat=True))


def thread_cursor(station: Station, thread: dict[str, Any]) -> str:
    """Ändert sich mit jeder neuen oder verschwundenen Nachricht, mit Mitgliedern und Schlüsseln.

    Die neuesten Nummern statt nur der höchsten: Zwei gleichzeitig gespeicherte
    Nachrichten können in umgekehrter Reihenfolge sichtbar werden. Die Zahl der
    ausgeblendeten zeigt an, dass eine ältere Nachricht verschwunden ist.
    """
    newest = list(visible_messages(station, **thread).values_list("pk", flat=True)[:HISTORY_LIMIT])
    hidden = thread_messages(station, **thread).filter(is_hidden=True).order_by().count()
    people = _people(station, **thread)
    keys = list(
        UserCryptoIdentity.objects.filter(user__in=people).order_by("user_id").values_list("user_id", "public_jwk")
    )
    return salted_hmac(
        "core.chat_threads.cursor", json.dumps([newest, hidden, people, keys], sort_keys=True), algorithm="sha256"
    ).hexdigest()[:32]


# --- Übersicht und Lesestand ------------------------------------------------------


def _summarized(
    threads: QuerySet[Any], model: Any, field: str, user: User, read_states: QuerySet[ChatReadState], since: Any
) -> list[Any]:
    """``threads`` mit ``unread`` und ``last`` (neueste sichtbare Nachricht oder ``None``).

    Was vor ``since`` geschrieben wurde, zählt nie als ungelesen: Wer neu
    dazukommt, kann es nicht entschlüsseln.
    """
    visible = model.objects.filter(is_hidden=False, **{field: OuterRef("pk")})
    unread = (
        visible.exclude(author=user)
        .filter(created_at__gt=OuterRef("read_until"))
        .order_by()
        .values(field)
        .annotate(total=Count("pk"))
        .values("total")
    )
    # SQLite: Greatest mit NULL ist NULL.
    read = Subquery(read_states.values("read_until")[:1])
    rows = list(
        threads.annotate(since=since)
        .annotate(read_until=Coalesce(Greatest(read, F("since")), F("since")))
        .annotate(
            last_id=Subquery(visible.order_by("-created_at", "-pk").values("pk")[:1]),
            unread=Coalesce(Subquery(unread), 0),
        )
    )
    messages = model.objects.select_related("author").in_bulk([row.last_id for row in rows if row.last_id])
    for row in rows:
        row.last = messages.get(row.last_id)
    return rows


def overview(membership: Membership) -> list[dict[str, Any]]:
    """Alle Unterhaltungen der Person, zuletzt benutzte zuerst.

    ``blocked`` nennt nur die eigene Sperre: Wer gesperrt wurde, erfährt es nicht.
    """
    user, station = membership.user, membership.station
    states = ChatReadState.objects.filter(user=user, station=station)
    blocked = set(ChatBlock.objects.filter(station=station, blocker=user).values_list("blocked_id", flat=True))
    found: list[tuple[datetime, dict[str, Any]]] = []

    def add(scope: str, title: str, updated_at: datetime, row: Any, *, is_blocked: bool = False) -> None:
        found.append(
            (
                updated_at,
                {
                    "scope": scope,
                    "title": title,
                    "updated_at": updated_at.isoformat(),
                    "unread": min(row.unread, UNREAD_MAX),
                    "last_message": feed_item(row.last, user) if row.last else None,
                    "blocked": is_blocked,
                },
            )
        )

    for row in _summarized(
        Station.objects.filter(pk=station.pk).only("pk"),
        ChatMessage,
        "station",
        user,
        states.filter(conversation__isnull=True, group__isnull=True),
        Value(membership.created_at),
    ):
        add("station", "Wachenchat", row.last.created_at if row.last else membership.created_at, row)
    for row in _summarized(
        PrivateConversation.objects.filter(station=station)
        .filter(Q(user_low=user) | Q(user_high=user))
        .select_related("user_low", "user_high"),
        PrivateMessage,
        "conversation",
        user,
        states.filter(conversation=OuterRef("pk")),
        F("created_at"),
    ):
        other = row.other_user(user)
        add(f"private:{row.pk}", person_name(other), row.updated_at, row, is_blocked=other.pk in blocked)
    joined = ChatGroupMember.objects.filter(user=user, group=OuterRef("pk")).values("added_at")
    for row in _summarized(
        ChatGroup.objects.filter(station=station, pk__in=ChatGroupMember.objects.filter(user=user).values("group")),
        GroupMessage,
        "group",
        user,
        states.filter(group=OuterRef("pk")),
        Subquery(joined[:1]),
    ):
        add(f"group:{row.pk}", row.name, row.updated_at, row)
    return [item for _updated_at, item in sorted(found, key=lambda pair: pair[0], reverse=True)]


def mark_read(raw_message_id: object, *, user: User, station: Station, thread: dict[str, Any]) -> None:
    """Lesestand bis zu dieser Nachricht vorrücken, nie zurück."""
    # Auch gelöscht gültig: Sie kann verschwinden, während jemand sie liest.
    read_until = find_message(thread_messages(station, **thread), raw_message_id).created_at
    state, created = ChatReadState.objects.get_or_create(
        user=user,
        station=station,
        conversation=thread.get("conversation"),
        group=thread.get("group"),
        defaults={"read_until": read_until},
    )
    if not created:
        ChatReadState.objects.filter(pk=state.pk, read_until__lt=read_until).update(read_until=read_until)


# --- Löschen ------------------------------------------------------------------------


@transaction.atomic
def delete_message(raw_message_id: object, *, user: User, station: Station, thread: dict[str, Any]) -> None:
    """Eigene Nachricht für alle entfernen: Inhalt, Umschläge und Datei werden geleert.

    Die leere Zeile bleibt, damit ein wiederholtes Senden sie nicht neu anlegt.
    """
    own = thread_messages(station, **thread).filter(author=user)
    message = find_message(own.select_for_update(of=("self",), no_key=True), raw_message_id)
    content = ["ciphertext", "nonce", "key_wraps"]
    if isinstance(message, ChatMessage):
        content.append("body")
    if message.is_hidden and not any(getattr(message, name) for name in content):
        return
    for name in content:
        setattr(message, name, {} if name == "key_wraps" else "")
    message.is_hidden = True
    message.save(update_fields=[*content, "is_hidden"])
    ChatMedia.objects.filter(**{f"{MESSAGE_SCOPES[type(message)]}_message": message}).delete()
    audit(user, station, "chat.message_deleted", message, {"fields": [*content, "is_hidden"]})


# --- Sperren --------------------------------------------------------------------------


def set_block(raw_user_id: object, blocked: object, *, user: User, station: Station) -> None:
    """Einzelchat mit einer Person sperren oder freigeben. Bewusst ohne Audit."""
    if not isinstance(blocked, bool):
        raise ChatError(_("Angabe „blocked“ fehlt."))
    try:
        (peer_id,) = parse_user_ids([raw_user_id])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ChatError(_("Person ist ungültig.")) from exc
    if peer_id == user.pk:
        raise ChatError(_("Dich selbst kannst du nicht blockieren."))
    own = ChatBlock.objects.filter(station=station, blocker=user, blocked_id=peer_id)
    # Freigeben geht auch, wenn die Person die Wache inzwischen verlassen hat.
    if not blocked and own.delete()[0]:
        return
    if not station_content_users(station).filter(pk=peer_id).exists():
        raise ChatError(_("Nicht gefunden."), status=404)
    if not blocked:
        return
    ChatBlock.objects.get_or_create(station=station, blocker=user, blocked_id=peer_id)
    low, high = ordered_pair(user.pk, peer_id)
    conversation = PrivateConversation.objects.filter(station=station, user_low_id=low, user_high_id=high).first()
    if conversation is not None:
        discard_private_push(conversation)


# --- Melden -----------------------------------------------------------------------------


def _report_text(value: object) -> str:
    if value is None:
        return ""
    text = value.strip() if isinstance(value, str) else None
    # Nullzeichen und halbe Unicode-Zeichen nimmt die Datenbank nicht an.
    if text is None or "\0" in text or any("\ud800" <= char <= "\udfff" for char in text):
        raise ChatError(_("Der Text der Meldung ist ungültig."))
    if len(text) > REPORT_TEXT_MAX:
        raise ChatError(_("Der Text der Meldung ist zu lang (höchstens 2.000 Zeichen)."))
    return text


def report_message(body: dict[str, Any], *, user: User, station: Station, thread: dict[str, Any]) -> ChatReport:
    """Nachricht einer anderen Person an die Verwaltung melden; je Person und Nachricht einmal.

    ``text`` ist der auf dem Gerät entschlüsselte Wortlaut und nicht überprüfbar.
    """
    message = find_message(visible_messages(station, **thread), body.get("message_id"))
    if message.author_id == user.pk:
        raise ChatError(_("Eigene Nachrichten kannst du löschen, nicht melden."))
    reason, text = body.get("reason"), _report_text(body.get("text"))
    if not isinstance(reason, str) or not reason:
        raise ChatError(_("Bitte einen Grund wählen."))
    if reason not in ChatReport.Reason.values:
        # Ein unbekannter Grund (neuere App) darf keine Meldung verhindern.
        reason = ChatReport.Reason.OTHER
    if not consume("chat_report", f"user:{user.pk}", limit=REPORTS_PER_MINUTE, window_seconds=RATE_WINDOW_SECONDS):
        raise ChatError(_("Zu viele Anfragen. Bitte später erneut versuchen."), status=429)
    with transaction.atomic():
        report, created = ChatReport.objects.get_or_create(
            reporter=user,
            scope=MESSAGE_SCOPES[type(message)],
            message_id=message.pk,
            defaults={
                "station": station,
                "reported_id": message.author_id,
                "message_created_at": message.created_at,
                "reason": reason,
                "text": text,
            },
        )
        if created:
            audit(user, station, "chat.message_reported", report, {"fields": ["reason", "text"]})
    return report


@transaction.atomic
def close_report(report: ChatReport, user: User) -> None:
    done = ChatReport.objects.filter(pk=report.pk, handled_at__isnull=True).update(
        handled_at=timezone.now(), handled_by=user
    )
    if done:
        audit(user, report.station, "chat.report_closed", report, {"fields": ["handled_at"]})


def purge_chat_reports(now: datetime | None = None) -> int:
    """Erledigte Meldungen nach 30, alle nach 180 Tagen löschen (``housekeeping``)."""
    now = now or timezone.now()
    return ChatReport.objects.filter(
        Q(handled_at__lte=now - timedelta(days=ChatReport.DONE_RETENTION_DAYS))
        | Q(created_at__lte=now - timedelta(days=ChatReport.RETENTION_DAYS))
    ).delete()[0]
