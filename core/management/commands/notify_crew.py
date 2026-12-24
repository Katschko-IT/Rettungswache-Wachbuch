"""Benachrichtigt Besatzungen, sobald Desinfektions-Einwirkzeiten ablaufen.

Läuft als eigener Dienst (``notify-worker``) mit der App-Datenbankrolle. Der
Push-Worker behält seine eingeschränkten Rechte und versendet nur die hier
geschriebenen Outbox-Zeilen.

Im selben Durchlauf: Erinnerungen der Kaffeekasse, Meldungen der
Host-Überwachung an die Master-Admins (``core.host_health``; Störung, behoben,
Überwachung schweigt sowie auffällige Anmeldefehler) und danach Fristen-Erinnerungen
und Wochenübersicht (``core.deadline_reminders.run_scheduled_reminders``:
höchstens einmal je Stunde bzw. einmal je ISO-Kalenderwoche ab Montag 06:00
Ortszeit, nie zwischen 22:00 und 06:00, Stand in der Datenbank). Ein Fehler
bei der Host-Überwachung oder bei den Fristen-Erinnerungen hält die übrigen
Meldungen nie auf und zählt nicht als Fehlversuch des Dienstes.

In den Pausen zwischen den Durchläufen verschickt der Dienst alle paar Sekunden
Einmalpasswörter und Hinweise zum eigenen Konto (``core.password_reset``).

Ohne ``--watch`` (einmaliger Lauf, z. B. als Ersatzweg von ``wachwerk-health``
mit Zeitlimit, wenn der notify-worker nicht läuft) gibt es nie die Meldung
„Überwachung meldet sich nicht“ und keine Fristen-Erinnerungen: Der Lauf soll
die Störungsmeldung zustellen und nicht seine Zeit mit allen Wachen, der
Wochenübersicht und SMTP verbrauchen. Von Hand: ``send_deadline_reminders``.

Betrieb im Container:

- Nach jedem erfolgreichen Durchlauf schreibt der Befehl einen Zeitstempel in
  die Heartbeat-Datei (``--heartbeat-file`` bzw. ``NOTIFY_HEARTBEAT_FILE``),
  dazu eine Zeile mit dem letzten Lauf der Fristen-Erinnerungen und der Woche
  der letzten Wochenübersicht. Der Compose-Healthcheck prüft das Alter dieser
  Datei.
- Schlägt der Durchlauf mehrfach hintereinander fehl (z. B. Datenbank nicht
  erreichbar), beendet sich der Befehl mit einem Fehlercode, damit Docker ihn
  neu startet und der Fehler sichtbar wird, statt still weiterzulaufen.
"""

from __future__ import annotations

import logging
import os
import signal
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from coffee.services import remind_open_fees
from core.crew_notifications import notify_ready_vehicles
from core.deadline_reminders import run_scheduled_reminders, schedule_status
from core.host_health import STALE_AFTER, notify_auth_health, notify_host_health
from core.password_reset import deliver_account_mail

logger = logging.getLogger(__name__)

ACCOUNT_MAIL_SECONDS = 5


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def write_heartbeat(path: str, extra: str = "") -> None:
    """Schreibt den Zeitstempel atomar, damit der Healthcheck nie halbe Dateien liest."""
    target = Path(path)
    temporary = target.with_name(f".{target.name}.tmp")
    lines = [timezone.now().isoformat()] + ([extra] if extra else [])
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temporary, target)


def reminder_heartbeat_line() -> str:
    """Letzter Lauf der Fristen-Erinnerungen und Woche der letzten Wochenübersicht."""
    try:
        status = schedule_status()
    except Exception:
        logger.exception("notify_crew: Stand der Fristen-Erinnerungen nicht lesbar")
        return ""
    reminders, digest = status["reminders"], status["digest"]
    last_run = reminders.last_success_at.isoformat() if reminders.last_success_at else "-"
    return f"deadline_reminders={last_run} weekly_digest={digest.week or '-'}"


def send_account_mail() -> bool:
    """Einmalpasswörter und Konto-Hinweise; False: erst im nächsten Durchlauf wieder."""
    try:
        return deliver_account_mail()
    except Exception as exc:
        # Ohne Traceback: Er könnte eine E-Mail-Adresse enthalten.
        logger.error("notify_crew: Konto-E-Mails fehlgeschlagen (%s)", exc.__class__.__name__)
        return False


class Command(BaseCommand):
    help = "Prüft abgelaufene Einwirkzeiten und benachrichtigt die Besatzung."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")
        parser.add_argument("--interval", type=int, default=30)
        parser.add_argument(
            "--heartbeat-file",
            default=os.getenv("NOTIFY_HEARTBEAT_FILE", ""),
            help="Datei, die nach jedem erfolgreichen Durchlauf aktualisiert wird.",
        )
        parser.add_argument(
            "--max-failures",
            type=int,
            default=_env_int("NOTIFY_MAX_FAILURES", 10),
            help="Fehlversuche in Folge, nach denen sich der Befehl mit Fehler beendet.",
        )

    def handle(self, *args, **options):
        interval = max(int(options["interval"]), 5)
        max_failures = max(int(options["max_failures"]), 1)
        heartbeat_file = options["heartbeat_file"]
        stop = {"flag": False}
        failures = 0
        started = False
        # Kaffeekasse: Monatsbeiträge buchen und einmal im Monat erinnern –
        # das genügt alle 15 Minuten.
        coffee_due_at = 0.0

        def _handle_signal(signum, _frame):  # pragma: no cover - signal path
            stop["flag"] = True

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)
        # „Überwachung meldet sich nicht“ erst, wenn der Dienst selbst so lange
        # läuft: Nach einem Neustart des Servers ist die Statusdatei noch alt,
        # bis der Timer wieder lief.
        loop_started_at = time.monotonic()

        while True:
            # Verbindungen, die die Datenbank inzwischen getrennt hat, nicht
            # wiederverwenden (lang laufender Prozess ohne Request-Zyklus).
            close_old_connections()
            try:
                count = notify_ready_vehicles()
                if time.monotonic() >= coffee_due_at:
                    count += remind_open_fees()
                    coffee_due_at = time.monotonic() + 15 * 60
                try:
                    count += notify_host_health(
                        allow_stale_alert=time.monotonic() - loop_started_at >= STALE_AFTER.total_seconds(),
                    )
                except Exception:
                    logger.exception("notify_crew: Meldung der Host-Überwachung fehlgeschlagen")
                try:
                    count += notify_auth_health()
                except Exception:
                    logger.exception("notify_crew: Prüfung der Anmeldefehler fehlgeschlagen")
                if options["watch"]:
                    # Fristen-Erinnerungen (stündlich) und Wochenübersicht (je
                    # ISO-Woche); der Zeitplan steht in der Datenbank.
                    try:
                        count += run_scheduled_reminders()
                    except Exception:
                        logger.exception("notify_crew: Fristen-Erinnerungen fehlgeschlagen")
            except Exception as exc:
                failures += 1
                logger.exception("notify_crew Durchlauf fehlgeschlagen (%s/%s): %s", failures, max_failures, exc)
                close_old_connections()
                if failures >= max_failures or not options["watch"]:
                    raise CommandError(f"notify_crew: {failures} Fehlversuch(e) in Folge, zuletzt: {exc}") from exc
            else:
                if failures:
                    logger.warning("notify_crew wieder erfolgreich nach %s Fehlversuch(en)", failures)
                if options["watch"] and (failures or not started):
                    self.stdout.write(f"notify_crew: Datenbank erreichbar, Prüfung läuft (Intervall {interval} s)")
                started = True
                failures = 0
                if heartbeat_file:
                    write_heartbeat(heartbeat_file, reminder_heartbeat_line())
                if count:
                    self.stdout.write(f"notify_crew: {count} Benachrichtigungen angelegt")
            if not options["watch"] or stop["flag"]:
                return
            # In Sekundenschritten warten, damit SIGTERM sofort beendet
            # (sonst schickt docker compose stop nach 10 s SIGKILL).
            mail_works = True
            for second in range(interval):
                if stop["flag"]:
                    return
                # Wer sein Passwort vergessen hat, wartet vor dem Bildschirm.
                if mail_works and second % ACCOUNT_MAIL_SECONDS == 0:
                    mail_works = send_account_mail()
                time.sleep(1)
