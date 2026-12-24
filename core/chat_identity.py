"""Chat-Schlüssel eines Kontos ablegen: ein Weg für Web und Token-API (ADR-0004).

Drei Fälle: erster Schlüssel, neue Passphrase für denselben Schlüssel (nur der
Umschlag ändert sich) und Ersetzen durch einen anderen Schlüssel. Beim Ersetzen
erfahren das Konto selbst und alle, die ihm schreiben können, davon. Der Server
sieht nie eine Passphrase und kann sie deshalb nicht prüfen.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from django.contrib.auth.models import User
from django.db import transaction
from django.urls import reverse
from django.utils.crypto import get_random_string
from django.utils.translation import gettext_noop as _

from .crew_notifications import _enqueue_channels
from .messaging import is_p256_public_jwk, station_content_users
from .models import ChatGroup, Station, UserCryptoIdentity, UserProfile
from .notification_models import UserNotification
from .password_reset import queue_notice
from .password_reset_models import AccountMail
from .services import audit

MIN_ITERATIONS = 100_000
MAX_ITERATIONS = 1_000_000

# Auf dem Sperrbildschirm: kein Name und keine Gruppe.
PUSH_TITLE = "Sicherheit im Chat"
PUSH_BODY = "Es gibt einen neuen Hinweis zur Verschlüsselung."


class IdentityError(Exception):
    """Abgelehnt; ``reason`` ist ``invalid``, ``exists`` oder ``denied``."""

    def __init__(self, message: str, reason: str = "invalid") -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason


def _iterations(value: object, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, float) and not math.isfinite(value):
        raise IdentityError(_("KDF-Iterationen ungültig."))
    try:
        number = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError) as exc:
        raise IdentityError(_("KDF-Iterationen ungültig.")) from exc
    if not MIN_ITERATIONS <= number <= MAX_ITERATIONS:
        raise IdentityError(_("KDF-Iterationen ungültig."))
    return number


def _fields(body: dict[str, Any], default_iterations: int) -> dict[str, Any]:
    public_jwk, wrapped, salt = (body.get(name) for name in ("public_jwk", "wrapped_private_jwk", "kdf_salt"))
    iterations = _iterations(body.get("kdf_iterations"), default_iterations)
    if not is_p256_public_jwk(public_jwk):
        raise IdentityError(_("Öffentlicher Schlüssel ungültig."))
    if not isinstance(wrapped, str) or not 32 <= len(wrapped) <= 8000:
        raise IdentityError(_("Privater Schlüsselumschlag ungültig."))
    if not isinstance(salt, str) or not 16 <= len(salt) <= 128:
        raise IdentityError(_("Salt ungültig."))
    return {
        "public_jwk": {"kty": "EC", "crv": "P-256", "x": public_jwk["x"], "y": public_jwk["y"]},  # type: ignore[index]
        "wrapped_private_jwk": wrapped,
        "kdf_salt": salt,
        "kdf_iterations": iterations,
    }


def save_identity(
    user: User,
    station: Station | None,
    body: dict[str, Any],
    *,
    default_iterations: int,
    allow_change: Callable[[bool], None],
) -> None:
    """Schlüssel anlegen, neu umschließen oder ersetzen.

    ``allow_change(replaced)`` läuft nur bei vorhandenem Schlüssel und wirft
    ``IdentityError``, wenn die Anmeldung dafür nicht reicht.
    """
    fields = _fields(body, default_iterations)
    current = UserCryptoIdentity.objects.filter(user=user).first()
    replaced = False
    if current is not None:
        if not body.get("replace"):
            raise IdentityError(_("Schlüssel existieren bereits."), "exists")
        replaced = any(current.public_jwk.get(name) != fields["public_jwk"][name] for name in ("x", "y"))
        # „Passphrase ändern“ darf den Schlüssel nie austauschen, auch nicht bei
        # zwei gleichzeitig offenen Fenstern.
        if replaced and body.get("rewrap"):
            raise IdentityError(_("Dein Schlüssel wurde inzwischen ersetzt. Bitte neu laden."), "exists")
        allow_change(replaced)
    elif body.get("rewrap"):
        raise IdentityError(_("Du hast noch keinen Chat-Schlüssel."), "exists")
    with transaction.atomic():
        # Unter der Sperre noch einmal lesen: Hat ein anderes Gerät den Schlüssel
        # gerade angelegt oder ersetzt, ginge er sonst ohne Hinweis verloren.
        User.objects.select_for_update(no_key=True).only("pk").get(pk=user.pk)
        latest = UserCryptoIdentity.objects.filter(user=user).first()
        if (latest and latest.public_jwk) != (current and current.public_jwk):
            raise IdentityError(_("Dein Schlüssel wurde inzwischen ersetzt. Bitte neu laden."), "exists")
        identity, _created = UserCryptoIdentity.objects.update_or_create(user=user, defaults=fields)
        UserProfile.for_user(user)
        changed = ["wrapped_private_jwk"] if current is not None and not replaced else ["public_jwk"]
        audit(user, station, "crypto.keys_upserted", identity, {"fields": changed})
        if replaced:
            audit(user, station, "crypto.keys_replaced", identity, {"fields": ["public_jwk"]})
            _notify_replaced(user)


def _stations(user: User) -> list[Station]:
    memberships = user.station_memberships.filter(is_active=True, station__chat_enabled=True)
    return [membership.station for membership in memberships.select_related("station")]


def _notify_replaced(user: User) -> None:
    # Eigene Kennung je Vorgang: Jeder Austausch ist eine neue Nachricht.
    event = get_random_string(12)
    name = user.first_name or user.username
    told: set[int] = set()
    for station in _stations(user):
        contacts = station_content_users(station).filter(crypto__isnull=False).exclude(pk__in=told)
        for person in contacts.exclude(pk=user.pk):
            told.add(person.pk)
            _notify(
                person,
                station,
                f"chat_key:{user.pk}:{event}",
                title="Chat-Schlüssel ersetzt",
                body=f"{name[:80]} hat einen neuen Chat-Schlüssel. Vergleicht die Sicherheitsnummer persönlich oder "
                "am Telefon, bevor ihr Vertrauliches schreibt.",
                url=reverse("chat"),
            )
        if user.pk not in told:
            told.add(user.pk)
            _notify(
                user,
                station,
                f"chat_key:{user.pk}:{event}",
                title="Dein Chat-Schlüssel wurde ersetzt",
                body="Warst du das nicht? Ändere sofort dein Passwort und sage deinen Kollegen Bescheid. Schreib nichts "
                "Vertrauliches, bis es geklärt ist.",
                url=reverse("crypto_setup"),
            )
    queue_notice(user, AccountMail.Kind.CHAT_KEY_REPLACED, user.email)


def notify_group_members(group: ChatGroup, added: list[User], people: list[User]) -> None:
    """Alle in der Gruppe erfahren, wer dazugekommen ist. ``people`` ist der neue Stand."""
    names = ", ".join((user.first_name or user.username) for user in added)
    if len(names) > 120:
        names = names[:119] + "…"
    event = get_random_string(12)
    for person in people:
        _notify(
            person,
            group.station,
            f"chat_group:{group.pk}:{event}",
            title="Neu in einer Chat-Gruppe",
            body=f"In der Gruppe „{group.name}“ neu dabei: {names}. Neue Nachrichten sind für alle in der Gruppe lesbar.",
            url=reverse("chat_group_thread", args=[group.pk]),
        )


def _notify(person: User, station: Station, key: str, *, title: str, body: str, url: str) -> None:
    note = UserNotification.objects.create(
        user=person,
        station=station,
        dedupe_key=key,
        kind=UserNotification.Kind.CHAT_SECURITY,
        title=title,
        body=body[:300],
        url=url,
    )
    _enqueue_channels(note, {"title": PUSH_TITLE, "body": PUSH_BODY, "url": url})
