"""Push outbox worker.

Polls the ``PushOutbox`` table and delivers pending pushes via ``pywebpush``.
The worker never blocks the request that wrote the outbox row; it owns the
external network call, retry/backoff, and cleanup of dead subscriptions.

Design:

- One claim per loop iteration via ``SELECT ... FOR UPDATE SKIP LOCKED`` so
  multiple workers (or restarts) never deliver the same row twice.
- The outbox id is sent as the ``X-Idempotency-Key`` header so push providers
  (FCM/Mozilla/Apple) can deduplicate retries.
- Hard 404/410 responses drop the underlying subscription permanently.
- Network and 5xx errors keep the row pending and schedule the next attempt
  with exponential backoff (1m, 5m, 15m, 1h, 6h). After ``MAX_ATTEMPTS``
  attempts the row is marked ``discarded`` and a final failure audit is
  written. Use ``cleanup_pushoutbox`` to remove old sent/discarded rows.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import signal
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from core.management.commands.notify_crew import write_heartbeat
from core.models import PushOutbox, PushSubscription
from core.services import audit

try:
    from pywebpush import WebPushException, webpush
except Exception:  # pragma: no cover - import guard
    WebPushException = Exception
    webpush = None

logger = logging.getLogger(__name__)


class RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Rejects all HTTP redirects (301, 302, 303, 307, 308) to prevent SSRF and redirect loops."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"HTTP redirect {code} denied", headers, fp)

    def http_error_302(self, req, fp, code, msg, headers):
        raise urllib.error.HTTPError(req.full_url, code, f"HTTP redirect {code} denied", headers, fp)

    http_error_301 = http_error_302
    http_error_303 = http_error_302
    http_error_307 = http_error_302
    http_error_308 = http_error_302


def _resolve_public_ips(host: str, allow_loopback: bool = False) -> list[str]:
    """Resolve a host to IP addresses and ensure they are globally routable.

    Prevents SSRF to internal, private, or link-local networks.
    Loopback is only allowed when allow_loopback is True (settings.DEBUG or test suite).
    """
    try:
        resolved = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except Exception as exc:
        raise ValueError(f"Host '{host}' konnte nicht aufgeloest werden: {exc}") from exc
    addresses = list(dict.fromkeys(item[4][0] for item in resolved if isinstance(item[4][0], str)))
    if not addresses:
        raise ValueError(f"Host '{host}' lieferte keine IP-Adressen.")
    for addr in addresses:
        ip = ipaddress.ip_address(addr)
        if allow_loopback and ip.is_loopback:
            continue
        if not ip.is_global:
            raise ValueError(f"Host '{host}' ({addr}) ist keine globale oeffentliche IP-Adresse.")
    return addresses


def _claim_suffix(row: PushOutbox) -> str:
    return f":claimed:{row.pk.hex}"


def _claimed_dedupe_key(row: PushOutbox) -> str:
    """Beanspruchte Chat-Zeile gibt ihren offenen Dedupe-Platz für neue Meldungen frei.

    Der Schlüssel bleibt als Präfix erhalten, damit Verwerfen weiter greift; nur
    die Eindeutigkeit unter ``status=pending`` endet mit der Reservierung.
    """
    if not row.dedupe_key:
        return row.dedupe_key
    suffix = _claim_suffix(row)
    if row.dedupe_key.endswith(suffix):
        return row.dedupe_key
    return f"{row.dedupe_key}{suffix}"


def _original_dedupe_key(row: PushOutbox) -> str:
    if not row.dedupe_key:
        return row.dedupe_key
    suffix = _claim_suffix(row)
    if row.dedupe_key.endswith(suffix):
        return row.dedupe_key[: -len(suffix)]
    return row.dedupe_key


def _claim_batch(now, batch_size: int, lease_seconds: int = 300) -> list[PushOutbox]:
    """Atomically claim up to ``batch_size`` due outbox rows.

    Uses ``SELECT ... FOR UPDATE SKIP LOCKED`` on PostgreSQL so parallel
    workers (or restarts) never deliver the same row twice.
    Bumps next_attempt_at into the future to serve as a lease so concurrent
    workers skip them, and commits immediately before network I/O.
    """
    with transaction.atomic():
        vendor = connection.vendor
        qs = PushOutbox.objects.filter(
            status=PushOutbox.Status.PENDING,
            next_attempt_at__lte=now,
        ).order_by("next_attempt_at")
        if vendor == "postgresql":
            rows = list(qs.select_for_update(skip_locked=True)[:batch_size])
        else:
            rows = list(qs.select_for_update()[:batch_size])
        claimed = []
        lease_until = now + timedelta(seconds=lease_seconds)
        for row in rows:
            dedupe_key = _claimed_dedupe_key(row)
            updated = PushOutbox.objects.filter(pk=row.pk, status=PushOutbox.Status.PENDING).update(
                next_attempt_at=lease_until,
                dedupe_key=dedupe_key,
            )
            if updated:
                row.next_attempt_at = lease_until
                row.dedupe_key = dedupe_key
                claimed.append(row)
        return claimed


def _still_pending(outbox: PushOutbox) -> bool:
    return PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).exists()


def _discard(outbox: PushOutbox, error_message: str, **fields) -> bool:
    values = {
        "status": PushOutbox.Status.DISCARDED,
        "error_message": error_message,
        **fields,
    }
    with transaction.atomic():
        updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(**values)
    if updated:
        for name, value in values.items():
            setattr(outbox, name, value)
    return bool(updated)


def _mark_sent(outbox: PushOutbox) -> bool:
    now = timezone.now()
    with transaction.atomic():
        updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(
            status=PushOutbox.Status.SENT,
            sent_at=now,
            error_message="",
        )
    if updated:
        outbox.status = PushOutbox.Status.SENT
        outbox.sent_at = now
        outbox.error_message = ""
    return bool(updated)


def _mark_superseded(outbox: PushOutbox, original_key: str, attempts: int, last_attempt_at) -> bool:
    values = {
        "status": PushOutbox.Status.DISCARDED,
        "error_message": "superseded",
        "attempts": attempts,
        "last_attempt_at": last_attempt_at,
    }
    if outbox.dedupe_key:
        values["dedupe_key"] = original_key
    with transaction.atomic():
        updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(**values)
    if updated:
        for name, value in values.items():
            setattr(outbox, name, value)
    return bool(updated)


def _schedule_retry(outbox: PushOutbox, error_message: str) -> bool:
    now = timezone.now()
    delay = outbox.next_backoff_seconds
    attempts = outbox.attempts + 1
    discard = attempts >= PushOutbox.MAX_ATTEMPTS
    status = PushOutbox.Status.DISCARDED if discard else PushOutbox.Status.PENDING
    next_attempt_at = now if discard else now + timedelta(seconds=delay)
    message = error_message[:2000]
    original_key = _original_dedupe_key(outbox)
    has_key = bool(outbox.dedupe_key)
    values = {
        "attempts": attempts,
        "last_attempt_at": now,
        "error_message": message,
        "status": status,
        "next_attempt_at": next_attempt_at,
    }
    if has_key:
        values["dedupe_key"] = original_key

    superseded = False
    updated = 0
    with transaction.atomic():
        if not discard and has_key and original_key != outbox.dedupe_key:
            newer_exists = (
                PushOutbox.objects.filter(status=PushOutbox.Status.PENDING, dedupe_key=original_key)
                .exclude(pk=outbox.pk)
                .exists()
            )
            if newer_exists:
                superseded = True
                updated = _mark_superseded(outbox, original_key, attempts, now)
            else:
                try:
                    with transaction.atomic():
                        updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(
                            **values
                        )
                except IntegrityError:
                    # Ein gleichzeitiges Einreihen war schneller: Die neuere Zeile meldet dasselbe.
                    superseded = True
                    updated = _mark_superseded(outbox, original_key, attempts, now)
                else:
                    if updated:
                        for name, value in values.items():
                            setattr(outbox, name, value)
        else:
            updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(**values)
            if updated:
                for name, value in values.items():
                    setattr(outbox, name, value)
        if updated and not superseded and discard:
            _write_discard_audit(outbox)
    return bool(updated)


def _write_discard_audit(outbox: PushOutbox) -> None:
    """Emit a push.outbox_failed audit when a row is given up."""
    try:
        # Eigener Sicherungspunkt: Ein Datenbankfehler beim Audit bricht unter
        # PostgreSQL sonst die ganze Transaktion ab. Der Status ginge still
        # verloren, und die Zeile käme für immer wieder an die Reihe.
        with transaction.atomic():
            audit(
                actor=None,
                station=outbox.station,
                action="push.outbox_failed",
                obj=outbox,
                metadata={
                    "attempts": outbox.attempts,
                    "user_id": outbox.user_id,
                },
            )
    except Exception:  # pragma: no cover - audit is best effort
        logger.exception("Audit fuer PushOutbox fehlgeschlagen")


def _mark_failed(outbox: PushOutbox, error_message: str) -> None:
    """Mark the row as failed (no retry) and write an audit event."""
    now = timezone.now()
    attempts = outbox.attempts + 1
    message = error_message[:2000]
    with transaction.atomic():
        updated = PushOutbox.objects.filter(pk=outbox.pk, status=PushOutbox.Status.PENDING).update(
            attempts=attempts,
            last_attempt_at=now,
            error_message=message,
            status=PushOutbox.Status.FAILED,
        )
        if updated:
            outbox.attempts = attempts
            outbox.last_attempt_at = now
            outbox.error_message = message
            outbox.status = PushOutbox.Status.FAILED
            _write_discard_audit(outbox)


def _deliver_relay(outbox: PushOutbox) -> None:
    """Native App-Push über das konfigurierte Push-Relay (APNs/FCM beim Relay).

    Vertrag: docs/PUSH-RELAY.md. Übertragen werden nur Plattform, Geräte-Token
    und der kurze organisatorische Nachrichtentext.
    """
    from core.notification_models import MobilePushDevice

    if not _still_pending(outbox):
        return
    relay_url = getattr(settings, "PUSH_RELAY_URL", "")
    relay_token = getattr(settings, "PUSH_RELAY_TOKEN", "")
    device = MobilePushDevice.objects.filter(pk=outbox.device_id).first() if outbox.device_id else None
    if device is None:
        _discard(outbox, "device vanished")
        return
    if not relay_url or not relay_token:
        _schedule_retry(outbox, "push relay not configured")
        return

    parsed = urllib.parse.urlsplit(relay_url)
    allow_loopback = bool(getattr(settings, "DEBUG", False) or getattr(settings, "PUSH_RELAY_ALLOW_LOOPBACK", False))
    if parsed.scheme != "https" and not (allow_loopback and parsed.scheme == "http"):
        _schedule_retry(outbox, "relay URL must use https")
        return
    host = parsed.hostname
    if not host:
        _schedule_retry(outbox, "invalid relay URL hostname")
        return
    try:
        _resolve_public_ips(host, allow_loopback=allow_loopback)
    except ValueError as exc:
        _schedule_retry(outbox, f"relay address disallowed: {exc}")
        return

    payload = outbox.payload if isinstance(outbox.payload, dict) else json.loads(outbox.payload)
    body = json.dumps(
        {
            "platform": device.platform,
            "token": device.token,
            "title": str(payload.get("title", ""))[:120],
            "body": str(payload.get("body", ""))[:300],
            "url": str(payload.get("url", ""))[:200],
        }
    ).encode("utf-8")
    request = urllib.request.Request(  # noqa: S310 – PUSH_RELAY_URL ist laut settings.py nur https://
        relay_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {relay_token}",
            "X-Idempotency-Key": str(outbox.id),
        },
    )
    if not _still_pending(outbox):
        return
    opener = urllib.request.build_opener(RejectRedirectHandler)
    try:
        with opener.open(request, timeout=10) as response:
            status_code = getattr(response, "status", 200)
    except urllib.error.HTTPError as exc:
        if exc.code in {404, 410}:
            # Token beim Anbieter ungültig: Gerät entfernen, Zeile behalten.
            with transaction.atomic():
                _discard(outbox, f"device token gone ({exc.code})", device=None)
                device.delete()
            return
        _schedule_retry(outbox, f"relay HTTP {exc.code}")
        return
    except Exception as exc:  # network or unexpected
        _schedule_retry(outbox, f"{type(exc).__name__}: {exc}"[:2000])
        return
    if 200 <= status_code < 300:
        _mark_sent(outbox)
    else:
        _schedule_retry(outbox, f"relay HTTP {status_code}")


def _deliver(outbox: PushOutbox) -> None:
    """Send one outbox row. Network I/O is performed outside any DB transaction."""
    if not _still_pending(outbox):
        return
    if outbox.device_id:
        _deliver_relay(outbox)
        return
    if webpush is None:
        logger.warning("pywebpush nicht verfuegbar")
        _mark_failed(outbox, "pywebpush not installed")
        return

    subscription = (
        PushSubscription.objects.filter(pk=outbox.subscription_id).first() if outbox.subscription_id else None
    )
    if subscription is None:
        _discard(outbox, "subscription vanished")
        return

    subscription_info = {
        "endpoint": subscription.endpoint,
        "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
    }
    vapid_claims = {
        "sub": f"mailto:{getattr(settings, 'VAPID_ADMIN_EMAIL', 'ops@localhost')}",
    }
    headers = {"X-Idempotency-Key": str(outbox.id)}
    payload = outbox.payload if isinstance(outbox.payload, str) else json.dumps(outbox.payload)
    if not _still_pending(outbox):
        return
    try:
        webpush(
            subscription_info=subscription_info,
            data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims=vapid_claims,
            headers=headers,
            timeout=10,
        )
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        if status_code in {404, 410}:
            # Mark the outbox first so the subscription cascade does not
            # silently drop the forensic row.
            with transaction.atomic():
                _discard(outbox, f"subscription gone ({status_code})", subscription=None)
                subscription.delete()
            return
        _schedule_retry(outbox, str(exc) or "WebPushException")
        return
    except Exception as exc:  # network or unexpected
        _schedule_retry(outbox, f"{type(exc).__name__}: {exc}"[:2000])
        return

    _mark_sent(outbox)


def process_once(batch_size: int = 25) -> int:
    """Claim and process one batch without holding locks during delivery."""
    now = timezone.now()
    claimed = _claim_batch(now, batch_size)
    if not claimed:
        return 0
    processed = 0
    for outbox in claimed:
        try:
            _deliver(outbox)
            processed += 1
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("PushOutbox %s crashed: %s", outbox.id, exc)
            _mark_failed(outbox, f"worker crash: {exc}")
            processed += 1
    return processed


class Command(BaseCommand):
    help = "Verarbeitet die PushOutbox und sendet Web-Push asynchron."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=15)
        parser.add_argument("--batch-size", type=int, default=25)
        parser.add_argument(
            "--once",
            action="store_true",
            help="Nur einen Durchlauf ausfuehren und dann beenden.",
        )
        parser.add_argument(
            "--heartbeat-file",
            default=os.getenv("PUSH_HEARTBEAT_FILE", ""),
            help="Datei, die nach jedem erfolgreichen Durchlauf aktualisiert wird (Healthcheck).",
        )

    def handle(self, *args, **options):
        interval = max(int(options["interval"]), 1)
        batch_size = max(int(options["batch_size"]), 1)
        once = bool(options["once"]) or not options["watch"]

        stop = {"flag": False}

        def _handle_signal(signum, _frame):  # pragma: no cover - signal path
            logger.info("push_worker: Signal %s erhalten, beende nach aktuellem Loop", signum)
            stop["flag"] = True

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        heartbeat_file = options["heartbeat_file"]
        while True:
            # Nach einem Neustart der Datenbank die tote Verbindung verwerfen,
            # sonst scheitert jeder weitere Durchlauf.
            close_old_connections()
            try:
                count = process_once(batch_size=batch_size)
                # Lebenszeichen nur nach Erfolg: Ein Worker, der die Datenbank
                # nicht erreicht, wird "unhealthy" statt still weiterzulaufen.
                if heartbeat_file:
                    write_heartbeat(heartbeat_file)
                if count:
                    self.stdout.write(f"push_worker: {count} Eintraege verarbeitet")
            except Exception as exc:
                logger.exception("push_worker Loop-Fehler: %s", exc)
            if once or stop["flag"]:
                return
            # In Sekundenschritten warten, damit SIGTERM sofort wirkt.
            for _second in range(interval):
                if stop["flag"]:
                    return
                time.sleep(1)
