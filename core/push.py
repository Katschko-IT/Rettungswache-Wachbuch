"""Web Push helpers for urgent handover alerts.

The handover transaction writes one ``PushOutbox`` row per active subscription
in the same DB transaction; a separate worker (``push_worker``) performs the
external HTTP call with retry, backoff and idempotency. The Gunicorn request
never opens a network connection to a push service.
"""

from __future__ import annotations

import json
import logging
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils.crypto import salted_hmac

logger = logging.getLogger(__name__)


def push_endpoint_allowed(endpoint):
    """Validate a browser push subscription endpoint against the HTTPS allowlist.

    Rejects non-HTTPS URLs, credentials in the URL, non-443 ports and hosts
    outside ``settings.PUSH_ALLOWED_ENDPOINT_HOSTS`` so stored endpoints cannot
    be abused for SSRF by the push worker.
    """
    if not endpoint:
        return False
    try:
        parsed = urlparse(endpoint)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if not host or parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    if parsed.port not in {None, 443}:
        return False
    allowed = getattr(settings, "PUSH_ALLOWED_ENDPOINT_HOSTS", set())
    for entry in allowed:
        if entry.startswith("."):
            if host.endswith(entry.lower()) or host == entry[1:].lower():
                return True
        elif host == entry:
            return True
    return False


def web_push_enabled():
    return (
        bool(getattr(settings, "WEB_PUSH_ENABLED", False))
        and bool(getattr(settings, "VAPID_PUBLIC_KEY", ""))
        and bool(getattr(settings, "VAPID_PRIVATE_KEY", ""))
    )


def vapid_public_key():
    return getattr(settings, "VAPID_PUBLIC_KEY", "") or ""


def _build_payload(handover):
    url = reverse("handover_detail", args=[handover.pk])
    return json.dumps(
        {
            "title": "Dringende Übergabe",
            "body": handover.title[:120],
            "url": url,
        }
    )


def _enqueue_outbox_rows(handover, actor):
    """Write one ``PushOutbox`` row per subscription in the current transaction.

    Must be called inside a ``transaction.atomic`` block so the outbox row is
    only persisted when the handover write commits. Returns the number of
    outbox rows created.
    """
    from .models import PushOutbox, PushSubscription

    payload = _build_payload(handover)
    # Nur aktive Mitglieder der Wache: ein Abo überlebt das Ausscheiden, der Versand nicht.
    subscriptions = (
        PushSubscription.objects.filter(
            station=handover.station,
            user__is_active=True,
            user__station_memberships__station=handover.station,
            user__station_memberships__is_active=True,
        )
        .exclude(user=actor)
        .distinct()
    )
    rows = [
        PushOutbox(
            station=handover.station,
            user=item.user,
            subscription=item,
            payload=payload,
        )
        for item in subscriptions
    ]
    if rows:
        PushOutbox.objects.bulk_create(rows)
    return len(rows)


@transaction.atomic
def notify_urgent_handover(handover, actor):
    """Schedule Web-Push notifications for an urgent handover via the outbox.

    No external network call happens here. The caller must already run inside
    a transaction (the handover service does); when that transaction commits,
    the worker can pick up the outbox rows.
    """
    if not web_push_enabled():
        return 0
    if handover.priority != handover.Priority.URGENT:
        return 0
    try:
        from .models import PushOutbox  # noqa: F401
    except Exception as exc:  # pragma: no cover - import guard
        logger.warning("Web-Push-Outbox nicht verfuegbar: %s", exc)
        return 0
    return _enqueue_outbox_rows(handover, actor)


def forget_previous_owner(rows, user, station):
    """Browser oder App-Gerät gehört jetzt ``user``: den Eintrag der vorigen Person löschen.

    Umschreiben genügt nicht: Offene Meldungen hängen am Eintrag und kämen sonst
    mit fremdem Titel bei der neuen Person an. So verwirft sie der Push-Worker.
    """
    rows.exclude(user=user, station=station).delete()


@transaction.atomic
def discard_push_for_user(user, station=None, *, reason="account or membership inactive"):
    """Offene Zustellungen verwerfen und Abos samt App-Geräten der Person entfernen.

    Läuft beim Deaktivieren und nach einem Passwortwechsel im Web-Prozess: Die DB-Rolle des push-workers darf
    Konten und Mitgliedschaften nicht lesen und kann das vor dem Versand nicht
    selbst prüfen. Ohne ``station`` für alle Wachen.
    """
    from .models import MobilePushDevice, PushOutbox, PushSubscription

    scope = {"user": user}
    if station is not None:
        scope["station"] = station
    PushOutbox.objects.filter(status=PushOutbox.Status.PENDING, **scope).update(
        status=PushOutbox.Status.DISCARDED, error_message=reason
    )
    PushSubscription.objects.filter(**scope).delete()
    MobilePushDevice.objects.filter(**scope).delete()


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="discard_push_for_inactive_user")
def discard_push_for_inactive_user(sender, instance, created, raw=False, **kwargs):
    if not raw and not created and not instance.is_active:
        discard_push_for_user(instance)


@receiver(post_save, sender="core.Membership", dispatch_uid="discard_push_for_inactive_membership")
def discard_push_for_inactive_membership(sender, instance, created, raw=False, **kwargs):
    if not raw and not created and not instance.is_active:
        discard_push_for_user(instance.user, instance.station)


@receiver(post_delete, sender="core.Membership", dispatch_uid="discard_push_for_deleted_membership")
def discard_push_for_deleted_membership(sender, instance, **kwargs):
    """Gelöschte Mitgliedschaft (Django-Admin): Abos hängen an Person und Wache, nicht an ihr."""
    discard_push_for_user(instance.user_id, instance.station_id)


def browser_check(request, membership) -> dict | None:
    """Angaben, mit denen ein Browser sein Push-Abo nach Anmeldung oder Passwortwechsel erneuert.

    ``owner`` steht für Person und Wache: ``app.js`` merkt sich beim Aktivieren,
    wem das Abo gehört, und meldet es nie von selbst für ein anderes Konto an.
    ``check`` ändert sich mit jeder Anmeldung und jedem Passwort, damit der
    Browser nur dann fragt. Beides sind Prüfwerte ohne lesbare Angaben.
    """
    from .access import CONTENT_ROLES
    from .auth_session import get_auth_time
    from .password_reset import session_change_due

    if membership is None or membership.role not in CONTENT_ROLES or not web_push_enabled():
        return None
    if session_change_due(request):
        return None

    def digest(value: str) -> str:
        return salted_hmac("core.push.browser_check", value, algorithm="sha256").hexdigest()[:24]

    owner = f"{membership.user_id}:{membership.station_id}"
    session = f"{owner}:{request.user.get_session_auth_hash()}:{get_auth_time(request)}"
    return {"owner": digest(owner), "check": digest(session)}
