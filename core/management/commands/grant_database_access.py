import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

# Spalten, die sync_waste_calendar braucht (Filter, Sortierung, Abruf).
WASTE_STATION_COLUMNS = ("id", "name", "is_active", "waste_calendar_enabled", "waste_calendar_url")


class Command(BaseCommand):
    help = "Vergibt minimale Laufzeitrechte nach den Migrationen."

    def handle(self, *args, **options):
        app_role = checked_role("APP_DB_USER")
        feed_role = checked_role("FEED_DB_USER")
        backup_role = checked_role("BACKUP_DB_USER")
        push_role = checked_role("PUSH_DB_USER", default="rwsth_push")
        owner = checked_role("POSTGRES_USER", default="rwsth_owner")
        database = checked_role("POSTGRES_DB", default="rwsth")
        # Ältere Volumes wurden vor Einführung einzelner Rollen (z. B. rwsth_push)
        # initialisiert; init-db.sh läuft nur beim ersten Start. Fehlende Rollen
        # deshalb hier idempotent anlegen, sonst scheitern die GRANTs.
        role_passwords = (
            (app_role, "APP_DB_PASSWORD"),
            (feed_role, "FEED_DB_PASSWORD"),
            (backup_role, "BACKUP_DB_PASSWORD"),
            (push_role, "PUSH_DB_PASSWORD"),
        )
        statements = [ensure_role_statement(role, os.getenv(password_env, "")) for role, password_env in role_passwords]
        statements += [
            "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC",
            "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC",
            f"GRANT CONNECT ON DATABASE {database} TO {app_role}, {feed_role}, {backup_role}, {push_role}",
            f"GRANT USAGE ON SCHEMA public TO {app_role}, {feed_role}, {backup_role}, {push_role}",
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {app_role}",
            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {app_role}",
            # Append-only (AGENTS.md § 4). Diese Tabellen werden in der App nie
            # geändert und nie mit FOR UPDATE gesperrt; Löschen (Demo-Reset,
            # Fristen) läuft mit Eigentümerrechten. Eine Anweisung, damit
            # core/test_review_final_core.py sie lesen kann.
            f"REVOKE UPDATE, DELETE ON core_coffeeentry, core_coffeecashmovement, core_auditevent, "
            f"core_handoverrevision, core_handoverresponse, core_checklistcompletion, core_stockmovement, "
            f"core_maintenancelog, core_deviceroutinecheck, core_devicetrainingrecord, "
            f"core_vehiclehandover, core_disinfectionprotocol, core_sopreceipt, core_soprevision, "
            f"core_safetyformrevision, core_safetysession, core_safetyrecord FROM {app_role}",
            f"GRANT SELECT, UPDATE (last_success_at, last_error_at, last_error) ON core_feedsource TO {feed_role}",
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON core_feeditem TO {feed_role}",
            f"GRANT USAGE, SELECT ON SEQUENCE core_feeditem_id_seq TO {feed_role}",
            # Müllkalender (sync_waste_calendar im feed-worker): nur diese
            # Spalten der Wache, nicht IBAN, Adresse oder Signal-Gruppe.
            f"GRANT SELECT ({', '.join(WASTE_STATION_COLUMNS)}) ON core_station TO {feed_role}",
            f"GRANT SELECT, INSERT, DELETE ON core_wastecollection TO {feed_role}",
            f"GRANT USAGE, SELECT ON SEQUENCE core_wastecollection_id_seq TO {feed_role}",
            f"GRANT SELECT, UPDATE ON core_pushoutbox TO {push_role}",
            f"GRANT SELECT, DELETE ON core_pushsubscription TO {push_role}",
            f"GRANT SELECT, DELETE ON core_mobilepushdevice TO {push_role}",
            f"GRANT SELECT ON core_station TO {push_role}",
            # INSERT … RETURNING id braucht das Leserecht auf id, nur darauf.
            f"GRANT INSERT, SELECT (id) ON core_auditevent TO {push_role}",
            f"GRANT USAGE, SELECT ON SEQUENCE core_auditevent_id_seq TO {push_role}",
            f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {backup_role}",
            f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {backup_role}",
            f"GRANT pg_read_all_data TO {backup_role}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {app_role}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            f"GRANT USAGE, SELECT ON SEQUENCES TO {app_role}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public GRANT SELECT ON TABLES TO {backup_role}",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA public "
            f"GRANT USAGE, SELECT ON SEQUENCES TO {backup_role}",
        ]
        with connection.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
        self.stdout.write(self.style.SUCCESS("Datenbank-Laufzeitrechte sind gesetzt."))


DOLLAR_TAG = "$rwsth_role$"


def sql_literal(value):
    """SQL-Stringliteral (standard_conforming_strings ist seit PG 9.1 Standard)."""
    if "\x00" in value:
        raise CommandError("Passwort enthält ein NUL-Zeichen.")
    return "'" + value.replace("'", "''") + "'"


def ensure_role_statement(role, password):
    """Legt eine fehlende Rolle an; bestehende Rollen und Passwörter bleiben unverändert.

    Ohne Passwort entsteht eine NOLOGIN-Rolle, damit die GRANTs gelingen; der
    zugehörige Dienst kann sich dann erst nach dem Setzen eines Passworts anmelden.
    """
    if DOLLAR_TAG in password:
        raise CommandError("Passwort enthält eine nicht erlaubte Zeichenfolge.")
    login = f"LOGIN PASSWORD {sql_literal(password)}" if password else "NOLOGIN"
    return (
        f"DO {DOLLAR_TAG} BEGIN "
        f"IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = {sql_literal(role)}) THEN "
        f"CREATE ROLE {role} {login}; "
        f"END IF; END {DOLLAR_TAG}"
    )


def checked_role(name, default=None):
    value = os.getenv(name, default or "")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise CommandError(f"{name} ist kein erlaubter SQL-Bezeichner.")
    return value
