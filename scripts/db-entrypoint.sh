#!/bin/sh
# Start des db-Images (Dockerfile.backup, Ziel "db").
#
# Jede PostgreSQL-Hauptversion hat ihr eigenes Datenvolume; nach einem
# Wechsel hängt das der vorherigen nur lesbar unter /var/lib/postgresql-alt
# (docker-compose.yml; bis PostgreSQL 17 gibt es keinen Vorgänger und die
# Sperre tut nichts). Ohne sie legte das offizielle Image in einem
# leeren neuen Volume stillschweigend eine leere Datenbank an – die Anwendung
# liefe, alle Einträge schienen verschwunden, und neue landeten neben den
# alten Daten. Die Daten überträgt `wachbuch update` (scripts/wachbuch,
# migrate_pg_major); nur dieser Schritt setzt WACHBUCH_DB_MIGRATION=1.
set -eu

old="${WACHBUCH_OLD_PGDATA:-/var/lib/postgresql-alt}"
new="${PGDATA:?PGDATA fehlt}"

if [ ! -s "$new/PG_VERSION" ] && [ "${WACHBUCH_DB_MIGRATION:-}" != 1 ] && [ -d "$old" ]; then
    # Bis PostgreSQL 17 liegt PG_VERSION oben im Volume, ab 18 unter
    # <Version>/docker. Ist das Volume nicht lesbar, wird nichts angelegt.
    if ! found=$(find "$old" -maxdepth 3 -name PG_VERSION -type f 2>&1); then
        printf 'Fehler: %s nicht lesbar (%s) – keine neue Datenbank angelegt.\n' "$old" "$found" >&2
        exit 1
    fi
    found=$(printf '%s\n' "$found" | head -n 1)
    if [ -n "$found" ]; then
        old_major=$(tr -cd '0-9' <"$found")
        cat >&2 <<MSG
Fehler: In dieser Installation liegen Daten von PostgreSQL ${old_major:-?}; die Datenbank
für PostgreSQL ${PG_MAJOR:-?} ist noch leer. Es wird keine leere Datenbank angelegt.

Die Daten überträgt das Update: wachbuch update VERSION
(Sicherung, neue Datenbank, Einspielen, Prüfung; die bisherige Datenbank bleibt
als Rückweg erhalten). Zurück zur vorherigen Version: wachbuch update ALTE_VERSION.
Siehe docs/OPERATIONS.md, Abschnitt 'PostgreSQL-Hauptversion wechseln'.
MSG
        exit 1
    fi
fi

exec docker-entrypoint.sh "$@"
