# Architektur – Staffeta (Rettungswache-Wachbuch)

*Stand: 18. Dezember 2026 · Version: 0.28.2 (`+ main` auf dem Weg zu 0.29)*

## 1. Zweck und Grenzen

**Staffeta** ist ein selbst gehosteter **modularer Monolith** auf Basis von **Django** und **PostgreSQL** für die interne Organisation von Rettungswachen. Die fachliche und technische Logik liegt derzeit in der Django-App `core`; ihre schrittweise Aufteilung in klar abgegrenzte Module beschreibt [`ADR-0001`](adr/0001-modulgrenzen-fuer-core.md).

### Zweck des Systems

- **Wachalltag:** Schichtübergaben mit Revisionen und Lesebestätigung, Tages-, Wochen- und Monatsaufgaben, Checklisten mit gemeinsamen Prüfläufen, Mängel mit Foto und Frist, Geräte & Schlüssel, Kalender (mit Feiertagen und Müllabfuhr-ICS), Pinnwand, Neuigkeiten, Wachen-Wiki, Kaffeekasse und Geburtstage.
- **Fachmodule:** Fuhrpark (Fahrzeugzustand, Fahrzeugübernahme, Desinfektion nach Stufen mit Einwirkzeit-Sperre), Medizingeräte nach MPBetreibV (Bestandsverzeichnis, STK/MTK/DGUV-Fristen, Funktionskontrollen, Einweisungen), Lager & Material (Chargen, FEFO, Kühlware, Rückrufsperre), Dienstanweisungen mit Versionierung und Lesebestätigung, Arbeitssicherheit (Unterweisungen), Wachen-Display und Touch-Terminal.
- **Inselbetrieb:** Alle Kernabläufe funktionieren ohne Internetzugang im lokalen Wachennetz. Externe Dienste (E-Mail, Web-Push, Push-Relay, Wetter, Verkehr, Feeds) sind abschaltbar und standardmäßig aus oder leer.
- **Datenhoheit:** Betrieb per Docker Compose auf eigenem Server oder Raspberry Pi im Wachen-LAN; serverseitig gerendertes HTML mit lokalen CSS-/JS-Assets und Schriften (Atkinson Hyperlegible Next unter `core/static/core/fonts/`), ohne CDN-Abhängigkeiten.

### Bewusste Produkt- und Systemgrenzen

- **Keine Einsatz-, Alarmierungs-, Patienten- oder Leistungsdaten (`AGENTS.md` § 1):** Keine Felder für Patienten, Diagnosen, Einsatznummern, FMS-Statusziffern, Dienstpläne, Personalverfügbarkeit oder Leistungsauswertungen je Person.
- **Keine allgemeinen Datei-Uploads:** Nur profil- und anhangsgebundene JPEG-Bilder (EXIF/GPS/XMP werden beim Speichern aus den Bildpunkten neu geschrieben, `core/attachments.py`, `core/image_privacy.py`, `core/avatars.py`) sowie der rein speicherbasierte CSV-Stammdaten-Import (`core/masterdata_import.py`).
- **Keine eingebettete KI, kein Tracking, keine Telemetrie:** Nur technisch notwendige oder ausdrücklich gewählte Cookies (`DATENKATALOG.md`).
- **Kein Offline-Schreiben im Mobil-Client:** Der Web-Client (PWA) zeigt ohne Netz eine Offline-Seite (`/offline/`); Schreibvorgänge erfordern Verbindung zum Wachenserver (`OFFLINE-BETRIEB.md`). Für den Serverausfall existiert die Papier-Rückfallebene (`/papier/`).

---

## 2. Dienste, Container, Netze und Vertrauensgrenzen

Alle produktiven Dienste laufen in einem gemeinsamen Docker-Compose-Projekt (`docker-compose.yml`). Je nach Betriebsart (`local`, `lan`, `domain`) und Profilen (`https`, `ops`, `demo`, `signal`) sind optionale Dienste aktiv.

```mermaid
flowchart TD
    Internet["Internet / Wachen-LAN"]
    Caddy["caddy (Profil https)<br/>TLS-Proxy :80 / :443"]
    Web["web (Gunicorn / Django)<br/>127.0.0.1:8090 -> :8000"]
    Migrate["migrate (Einmal-Job)<br/>Migration + Rollenrechte"]
    Housekeeping["housekeeping<br/>Stündliche Bereinigung"]
    DemoCleaner["demo-cleaner (Profil demo)<br/>Sandbox-Bereinigung"]
    Redis["redis<br/>Flüchtiger Cache (kein Persist)"]
    DB["db (PostgreSQL 17.12)<br/>Getrennte DB-Rollen"]
    FeedWorker["feed-worker<br/>RSS/CSV + Müll-ICS"]
    NotifyWorker["notify-worker<br/>Einwirkzeit + Fristen + Meldungen"]
    PushWorker["push-worker<br/>Web-Push + Push-Relay"]
    Backup["backup / backup-init / restore-test<br/>pg_dump + GnuPG + Probe"]
    Signal["signal (Profil signal, abgekündigt)<br/>signal-cli-rest-api"]
    HostHealth["Host: wachwerk-health<br/>Schreibt status.json"]
    ExtEgress["Externe HTTPS-Ziele<br/>Feeds, Push, Relay, SMTP, Wetter/Verkehr"]

    Internet -->|HTTPS| Caddy
    Caddy -->|web-ingress| Web
    Web -->|app-db| DB
    Web -->|app-db| Redis
    Migrate -->|app-db| DB
    Housekeeping -->|app-db| DB
    DemoCleaner -->|app-db| DB
    NotifyWorker -->|app-db| DB
    NotifyWorker -->|app-db| Redis
    FeedWorker -->|worker-db| DB
    PushWorker -->|worker-db| DB
    Backup -->|backup-db| DB
    Web -->|signal-api| Signal
    NotifyWorker -->|signal-api| Signal
    FeedWorker -->|egress| ExtEgress
    PushWorker -->|egress| ExtEgress
    NotifyWorker -->|egress SMTP| ExtEgress
    Signal -->|egress| ExtEgress
    HostHealth -.->|"Bind-Mount :ro (/run/wachwerk-health)"| Web
    HostHealth -.->|"Bind-Mount :ro (/run/wachwerk-health)"| NotifyWorker
```

### Dienste und Container (`docker-compose.yml`)

| Dienst | Image / Quelle | Aufgabe | DB-Rolle | Netze | Healthcheck & Laufzeitmerkmale |
|---|---|---|---|---|---|
| `db` | `rettungswache-wachbuch-db` (`Dockerfile.backup`, Ziel `db`, `postgres:17.12-alpine`) | PostgreSQL 17 mit `config/postgresql.conf`, Rollen-Init (`scripts/init-db.sh`) und Startschutz (`scripts/db-entrypoint.sh`) | `rwsth_owner` (`POSTGRES_USER`) | `app-db`, `worker-db`, `backup-db` | `pg_isready`, `shm_size: 256mb`, kein Host-Port, Volume `postgres-data` |
| `redis` | `redis:8.8.3-alpine` (Pin per Digest) | Flüchtiger Cache und Rate-Limit-Zähler (`--save "" --appendonly no --maxmemory 256mb`) | – | `app-db` | `redis-cli ping`, `no-new-privileges:true` |
| `migrate` | `rettungswache-wachbuch` (`Dockerfile`) | Einmal-Job (`scripts/migrate.sh`): `migrate`, `bootstrap_project`, `grant_database_access`, optional `load_demo_data` / `disable_shared_demo_accounts` | `rwsth_owner` | `app-db` | `restart: "no"`, `read_only`, `cap_drop: ALL` |
| `web` | `rettungswache-wachbuch` (`Dockerfile`) | Gunicorn (`scripts/start-web.sh`, `config/gunicorn.py`, 2 Worker × 4 Threads) mit Django und WhiteNoise | `rwsth_app` | `app-db`, `web-ingress`, `signal-api` | HTTP `GET /healthz/` (`Host: localhost`), Bind `127.0.0.1:8090:8000`, `read_only`, User `app` (10001) |
| `feed-worker` | `rettungswache-wachbuch` | `scripts/start-worker.sh` → `sync_feeds --watch --interval 900` (inkl. `sync_waste_calendar` alle 6 h); eigener `FEED_WORKER_SECRET_KEY`, ohne Redis | `rwsth_feed` | `worker-db`, `egress` | Heartbeat `/tmp/feed_worker.alive` (< 180 s), `read_only`, `cap_drop: ALL` |
| `notify-worker` | `rettungswache-wachbuch` | `notify_crew --watch --interval 30`: Desinfektions-Einwirkzeiten, Kaffeekasse (alle 15 min), Host-Health-Meldungen, Signal-Postausgang, Fristen-Erinnerungen + Wochenübersicht (`WorkerJobState`, Ruhezeit 22:00–06:00) | `rwsth_app` | `app-db`, `signal-api`, `egress` | Heartbeat `/tmp/notify_crew.alive` (< 180 s), beendet sich nach 10 Fehlern (`NOTIFY_MAX_FAILURES`), `read_only` |
| `push-worker` | `rettungswache-wachbuch` | `scripts/start-push-worker.sh` → `push_worker --watch --interval 15 --batch-size 25`: Web-Push und Push-Relay aus `PushOutbox`; eigener `PUSH_WORKER_SECRET_KEY`, ohne Redis | `rwsth_push` | `worker-db`, `egress` | Heartbeat `/tmp/push_worker.alive` (< 300 s), `read_only`, `cap_drop: ALL` |
| `housekeeping` | `rettungswache-wachbuch` | `housekeeping --watch --interval 3600`: stündliche Bereinigung abgelaufener Sitzungen, Axes-Protokolle, Fehlerereignisse, QR-Anmeldungen, Push-Outbox, Feed-Einträge, Rückmeldungen, Rate-Limits, Checklisten-Zwischenstände, Bilder und Videos im Chat, gemeldete Chatnachrichten | `rwsth_app` | `app-db` | Heartbeat `/tmp/housekeeping.alive` (< 180 s), `read_only`, `cap_drop: ALL` |
| `backup-init` | `rettungswache-wachbuch-backup` (`Dockerfile.backup`, Ziel `backup`) | Einmal-Container (`user: 0:0`, nur `CHOWN`/`FOWNER`): setzt Rechte `0700` für `BACKUP_UID`/`BACKUP_GID` (70:70) auf `/backups` und best-effort `/offsite` | – | – | `restart: "no"` |
| `backup` | `rettungswache-wachbuch-backup` | `scripts/backup-loop.sh`: tägliche `pg_dump`-Läufe (UID/GID 70, ohne `gosu`), Ringbereinigung, optionale GnuPG-Verschlüsselung nach `/offsite` | `rwsth_backup` | `backup-db` | `read_only`, `GNUPGHOME=/tmp/gnupg`, Schlüssel `:ro /run/backup-gpg`, `cap_drop: ALL` |
| `restore-test` | `rettungswache-wachbuch-backup` (Profil `ops`) | Einmal-Container (`scripts/restore-test.sh` mit `RESTORE_OWNER=1`): spielt jüngsten Dump nach `rwsth_restore_test` ein und prüft Migrationen/Stationen | `rwsth_owner` | `backup-db` | `restart: "no"`, `/backups:ro`, `read_only`, `cap_drop: ALL` |
| `demo-cleaner` | `rettungswache-wachbuch` (Profil `demo`) | `purge_demo_sandboxes --watch --interval 60`: löscht beendete/abgelaufene Demo-Wachen inklusive append-only Tabellen | `rwsth_owner` | `app-db` | Heartbeat `/tmp/demo_cleaner.alive` (< 180 s), `read_only`, `cap_drop: ALL` |
| `caddy` | `caddy:2.11.7-alpine` (Profil `https`) | Optionaler TLS-Proxy (`deploy/caddy/Caddyfile`): `tls internal` (`lan`) oder Let's Encrypt (`domain`), `max_size 20MB`, setzt `X-Forwarded-Proto`/`-For` | – | `web-ingress` | Bind auf IPv4 `:80`/`:443`, `read_only`, nur `NET_BIND_SERVICE` |
| `signal` | `bbernhard/signal-cli-rest-api:0.101` (Profil `signal`) | Optionaler Signal-Versand als verknüpftes Gerät (`MODE=native`, Volume `signal-data`), kein Host-Port. **Abgekündigt am 18.12.2026**, entfällt in 0.29 Teil A ([`ROADMAP.md`](ROADMAP.md), [`SIGNAL.md`](SIGNAL.md)) | – | `signal-api`, `egress` | Braucht `no-new-privileges:false` sowie `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID`, `SETUID` für `s6-overlay` |

### Netze und Datenbank-Rollen (Least Privilege)

| Netz | Typ | Angeschlossene Dienste | Zweck |
|---|---|---|---|
| `web-ingress` | Bridge | `caddy`, `web` | HTTP-Weiterleitung vom TLS-Proxy an Gunicorn (`web:8000`) |
| `app-db` | `internal: true` | `db`, `redis`, `migrate`, `web`, `notify-worker`, `housekeeping`, `demo-cleaner` | Anwendungszugriff auf PostgreSQL und Redis ohne Internetzugang |
| `worker-db` | `internal: true` | `db`, `feed-worker`, `push-worker` | Isolierter DB-Zugriff für Worker mit ausgehendem Netz, ohne Redis-Zugang |
| `backup-db` | `internal: true` | `db`, `backup`, `restore-test` | Ausschließlich Dump und Restore-Probe |
| `signal-api` | `internal: true` | `web`, `notify-worker`, `signal` | Interne REST-API von `signal-cli-rest-api` ohne Anmeldung und ohne Host-Port |
| `egress` | Bridge | `feed-worker`, `notify-worker`, `push-worker`, `signal` | Ausgehende HTTPS-/SMTP-Verbindungen (Feeds, Push-Dienste, Relay, SMTP, Signal) |

Die Datenbankrechte vergibt `core/management/commands/grant_database_access.py` bei jedem Start von `migrate` neu:

- **`rwsth_owner` (`POSTGRES_USER`):** Schema-Migrationen (`migrate`), `restore-test`, `demo-cleaner`, Altdatenbereinigung (`cleanup_legacy_data`) und Aufbewahrung mit Eigentümerrechten (`apply_retention`). Im Normalbetrieb von keinem Web- oder Worker-Dienst genutzt.
- **`rwsth_app` (`APP_DB_USER`):** Reguläre CRUD-Rechte für `web`, `notify-worker` und `housekeeping`, jedoch explizites `REVOKE UPDATE, DELETE` auf 17 append-only Tabellen (`core_coffeeentry`, `core_coffeecashmovement`, `core_auditevent`, `core_handoverrevision`, `core_handoverresponse`, `core_checklistcompletion`, `core_stockmovement`, `core_maintenancelog`, `core_deviceroutinecheck`, `core_devicetrainingrecord`, `core_vehiclehandover`, `core_disinfectionprotocol`, `core_sopreceipt`, `core_soprevision`, `core_safetyformrevision`, `core_safetysession`, `core_safetyrecord`).
- **`rwsth_feed` (`FEED_DB_USER`):** `SELECT`/`UPDATE` nur auf Statusspalten von `core_feedsource`, CRUD auf `core_feeditem` und `core_wastecollection` sowie `SELECT` auf fünf Spalten von `core_station` (`id`, `name`, `is_active`, `waste_calendar_enabled`, `waste_calendar_url`).
- **`rwsth_push` (`PUSH_DB_USER`):** `SELECT`/`UPDATE` auf `core_pushoutbox`, `SELECT`/`DELETE` auf `core_pushsubscription` und `core_mobilepushdevice`, `SELECT` auf `core_station` sowie `INSERT` in `core_auditevent` (lesen nur die Spalte `id`, die das Einfügen zurückgibt).
- **`rwsth_backup` (`BACKUP_DB_USER`):** Ausschließlich `SELECT` und `pg_read_all_data`.

### Vertrauensgrenzen und Schutzinvarianten

1. **Netz- und Proxy-Grenze:** `web` bindet ausschließlich an `127.0.0.1:8090` (Loopback) und akzeptiert TLS-terminierte Weiterleitungen von einem vorgeschalteten Reverse-Proxy (`Caddy` oder eigenes nginx mit `TRUSTED_PROXY=true`). `core/middleware.py` (`ClientIPMiddleware`, `axes_client_ip`) wertet bei `TRUSTED_PROXY=true` den rechten Eintrag aus `X-Forwarded-For` aus; IPv6-Rate-Limits zählen je `/64`-Präfix.
2. **Container-Härtung:** Alle Anwendungs- und Backup-Container laufen als Nicht-Root-User, mit schreibgeschütztem Root-Dateisystem (`read_only: true`, `/tmp` als `tmpfs`), `cap_drop: ALL` und `no-new-privileges:true` (einzige Ausnahme ist das abgekündigte Profil `signal`).
3. **Host → Container (`wachwerk-health`):** Die Host-Überwachung (`deploy/hetzner/wachwerk-health.sh` bzw. `deploy/lan/setup-monitoring.sh`) schreibt per systemd-Timer alle 5 Minuten `status.json` in `WACHWERK_HEALTH_DIR`, den Compose ausschließlich lesend (`:ro`) in `web` und `notify-worker` einbindet (`/run/wachwerk-health`). `core/host_health.py` liest mit `O_NOFOLLOW` höchstens 64 KiB, validiert strikt Codes (`[a-z_]{1,20}`), Zeiten und Zahlen und löst nie Aktionen aus. Sichtbar nur für Master-Admins echter Wachen auf `/system/` (nie in der öffentlichen Demo, am Wachenterminal oder auf dem Wachen-Display). Fällt `notify-worker` aus, startet der Host einmalig `notify_crew` ohne `--watch`.
4. **Stations- und Rollengrenze (`core/access.py`):** Jede fachliche Abfrage ist an `request.membership.station` gebunden. Auditoren sehen keine fachlichen Freitexte (auch Zahlungsfelder stehen im Audit nur als `changed`). Das Dienstkonto „Wachenterminal“ (`core/terminal.py`) besitzt kein Passwort und kein App-Token und ist strikt auf Alltagsbereiche beschränkt (keine Medizingeräte, Fahrzeugübernahme, Lesebestätigungen oder Verwaltung).
5. **Nachweis-Schutz (`core/evidence.py`):** Alle 27 Nachweis-Modelle (`EVIDENCE_MODELS`) hängen ausschließlich per `PROTECT` an ihren Bezugsobjekten; Objekte mit Nachweisen werden außer Betrieb genommen, aus dem Gebrauch genommen oder außer Kraft gesetzt, nie gelöscht (`core/test_evidence_protection.py`).
6. **Anwendungs- und Kryptogrenzen:** Strenge Content-Security-Policy ohne `unsafe-inline` und ohne `unsafe-eval` (`core/middleware.py`, geprüft durch `core/test_csp_templates.py`), CSRF-Schutz, Passwort-Hashing mit `Argon2id`, TOTP- und SMTP-Geheimnisse at rest mit `AES-256-GCM` (`core/crypto_at_rest.py`), clientseitige `AES-256-GCM` + ECDH-P-256-Verschlüsselung für E2EE-Chat und sichere Post. Bei der Web-PWA bleiben der ausgelieferte Webclient und der Anwendungsserver Teil des Vertrauensmodells (`SECURITY-PRIVACY.md`).

---

## 3. Datenflüsse

### Anmeldung und Sitzungen

- **Passwort-Anmeldung (`core/auth_views.py`, `PasswordLoginView`):** Prüft Benutzername/Passwort gegen `Argon2id` und `django-axes` (Sperre nach 5 Fehlversuchen für 1 Stunde auf `(username, ip_address)`). Bei aktivem zweitem Faktor folgt `/anmelden/mfa/` (`totp` oder WebAuthn-Passkey); bei `MFA_REQUIRED=true` erzwingt `MfaEnforcementMiddleware` die Einrichtung vor weiteren Seiten.
- **Passkey-Direktanmeldung (`core/account_views.py`, `core/webauthn_auth.py`):** Anmeldung ohne Passwort über WebAuthn-Challenge in der Sitzung; der Passkey muss PIN oder Biometrie geprüft haben. Als zweiter Faktor nach dem Passwort genügt der Besitz.
- **QR-Anmeldung (`core/qr_login.py`, `core/qr_login_views.py`):** `/anmelden/qr/` erzeugt eine kurzlebige Anfrage (Standard 120 s); das Secret liegt nur im URL-Fragment des QR-Codes, der Server speichert einen Hash. Ein bereits angemeldetes Mitarbeitergerät derselben Wache bestätigt mit frischer Anmeldung, TOTP oder Passkey.
- **Wachenterminal (`core/terminal.py`, `core/terminal_views.py`):** Registriertes Gerät trägt das HttpOnly-Cookie `rwsth_terminal` (SHA-256-Hash in `StationTerminal`). Entsperren über den vierstelligen Wachen-Code startet unter dem Dienstkonto „Wachenterminal“ mit gestufter Sperrfrist (1 min, 5 min, 30 min, 24 h) und automatischer Abmeldung nach `TERMINAL_IDLE_SECONDS` (Standard 120 s).
- **Django-Admin (`config/urls.py`):** `admin_login` leitet auf die reguläre Anmeldung um, sodass der zweite Faktor nie umgangen wird.
- **Sitzungsspeicher (`config/settings.py`):** Mit `REDIS_URL` läuft `SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"` (dauerhaft in PostgreSQL, Lese-Cache über Redis mit `JSONSerializer`); ohne Redis nutzt Django den Datenbank-Backend-Speicher direkt.

### App-API (`/api/v1/`)

- **Einstieg (`core/api/urls.py`, `core/api/views.py`, `core/api/openapi_v1.yaml`):** Versionierte JSON-API für den nativen Flutter-Client (`Wachbuch-Client`) mit `Authorization: Token wb_…` oder `Bearer wb_…`. Der Server speichert nur den SHA-256-Hash (`ApiToken`), Standardgültigkeit 90 Tage, minutengenaue Aktualisierung von `last_used_at`.
- **Token-Ausgabe und -Widerruf:**
  - `POST /api/v1/token/` (bzw. `/api/v1/anmeldung/`): Benutzername + Passwort; bei aktivem MFA abgelehnt (`mfa_required`, Token dann unter `/konto/api/` erzeugen).
  - `POST /api/v1/token/kopplung/`: Tauscht einen 120 s gültigen Einmalcode aus der Terminal- oder Web-Kopplung (`core/terminal.py`) in ein App-Token.
  - `DELETE /api/v1/token/`: Widerruft genau das übermittelte Token.
- **Schutz:** Rate-Limits je Bucket/IP bzw. Benutzer, Demo-Sandbox-Konten sind ausgeschlossen (`DEMO_NO_APP_ACCESS`), aktive Mitgliedschaft (`request.membership`) und `MFA_REQUIRED` werden bei jedem Token-Aufruf geprüft. Das Deaktivieren einer Mitgliedschaft widerruft in derselben Transaktion die App-Tokens des Kontos.

### Web-Push und Push-Relay

```mermaid
sequenceDiagram
    participant AppWeb as "web / notify-worker"
    participant DB as "PostgreSQL (PushOutbox)"
    participant Worker as "push-worker (rwsth_push)"
    participant BrowserPush as "Browser-Push-Dienst (FCM/Mozilla/Apple/WNS)"
    participant Relay as "Push-Relay (HTTPS)"

    AppWeb->>DB: Transaktion schreibt PushOutbox-Zeilen
    loop Alle 15 s (Stapel bis 25)
        Worker->>DB: SELECT ... FOR UPDATE SKIP LOCKED
        alt Browser-Subscription (Web-Push)
            Worker->>BrowserPush: POST via pywebpush (VAPID, X-Idempotency-Key)
            BrowserPush-->>Worker: 2xx (sent) / 404|410 (Abo löschen) / 5xx (Backoff)
        else App-Gerät (MobilePushDevice)
            Worker->>Relay: POST PUSH_RELAY_URL (Bearer Token, X-Idempotency-Key)
            Relay-->>Worker: 2xx (sent) / 404|410 (Gerät löschen) / Fehler (Backoff)
        end
        Worker->>DB: Status aktualisieren (sent / pending / discarded + Audit)
    end
```

- **Web-Push (`core/push.py`, `core/management/commands/push_worker.py`):** Browser-Endpunkte werden gegen `PUSH_ALLOWED_ENDPOINT_HOSTS` validiert (HTTPS, Port 443, keine Zugangsdaten; dieselbe Liste steuert CSP `connect-src`). `web` und `notify-worker` schreiben Outbox-Zeilen innerhalb der jeweiligen Transaktion und öffnen für Push nie selbst eine Verbindung. `push-worker` holt Stapel via `SELECT ... FOR UPDATE SKIP LOCKED`, sendet per `pywebpush` (VAPID, `X-Idempotency-Key`), löscht Abos bei HTTP 404/410 und wiederholt bei Netz-/5xx-Fehlern mit Backoff (`60 s`, `5 min`, `15 min`, `1 h`, `6 h`, nach `MAX_ATTEMPTS = 10` Status `discarded` + Audit `push.outbox_failed`). Statuswechsel schreibt er nur für noch `pending` Zeilen und prüft dies unmittelbar vor dem Netzaufruf erneut; beim Beanspruchen gibt eine Chat-Zeile ihren `dedupe_key` für eine während des Versands geschriebene Nachricht frei.
- **Push-Relay (`docs/PUSH-RELAY.md`, `core/management/commands/push_worker.py`):** Die App registriert ihr Gerät über `POST`/`DELETE /api/v1/push/geraete/` (`MobilePushDevice`). `notify-worker` (`core/crew_notifications.py`, `core/deadline_reminders.py`) und `web` (neue Chatnachrichten, `core/chat_delivery.py`) reihen Relay-Zeilen nur ein, wenn `PUSH_RELAY_URL` gesetzt ist. `push-worker` prüft `https://`, globale IP-Auflösung und `RejectRedirectHandler` und überträgt `platform`, `token`, `title`, `body` und `url` mit `Authorization: Bearer <PUSH_RELAY_TOKEN>` und `X-Idempotency-Key`. *Stand:* Die Serverschnittstelle im Server-Code ist umgesetzt; das Relay-Repository [`Katschko-IT/staffeta-push-relay`](https://github.com/Katschko-IT/staffeta-push-relay) (CI, CodeQL, Image-Definition) ist veröffentlicht. Der Live-Betrieb mit APNs-/FCM-Zugangsdaten und die Flutter-App-Einbindung sind noch offener Teil von Roadmap 0.29 Teil A.

### Feeds und externe Lagedaten

- **`feed-worker` (`core/feed_sync.py`, `core/waste_sync.py`):** Ruft alle 15 Minuten aktivierte `FeedSource`-Quellen (RSS/CSV) und alle 6 Stunden Müllkalender-ICS-URLs ab (`sync_waste_calendar`, frisch eingetragene URLs zwischendurch). Beide erzwingen `FEED_ALLOWED_HOSTS`, `https://`, Port 443, DNS-Pinning ausschließlich auf global routbare IP-Adressen, deaktivierte Weiterleitungen und Größenlimits (`FEED_MAX_BYTES = 2 MB`, `WASTE_CALENDAR_MAX_BYTES = 1 MB`).
- **Wetter und Verkehrslage (`core/weather.py`, `core/traffic.py`):** Optional je Wache aktivierbar (Standard aus). Abruf direkt durch `web` mit fest einkodierten HTTPS-Allowlists (Open-Meteo / Nominatim bzw. `verkehr.autobahn.de`, `warnung.bund.de` und optional Steinhagen / Kreis Gütersloh), kurzen Timeouts, Größenlimits und Cache.

### Backup, Restore und Update

- **Backup (`scripts/backup-loop.sh`):** Erzeugt täglich `pg_dump --format custom --no-owner --no-acl` in `/backups` (`backups-data`), dünnt nach `BACKUP_RETENTION_DAYS` aus und verschlüsselt für `BACKUP_OFF_TARGET` optional asymmetrisch per GnuPG (AES-256) mit öffentlichen Schlüsseln aus `:ro /run/backup-gpg` im `tmpfs` (`GNUPGHOME=/tmp/gnupg`). Scheitert die Verschlüsselung, wird nie Klartext ausgelagert.
- **Restore-Probe und Wiederherstellung (`scripts/restore-test.sh`, `scripts/wachbuch`):** `restore-test` prüft den neuesten Dump gegen eine temporäre Datenbank `rwsth_restore_test`. `./staffeta restore <DATEI>` erstellt zunächst ein Sicherheits-Backup, stoppt Anwendung und Worker, ersetzt das Schema `public` in einer Transaktion durch den Dump und führt `migrate` sowie `grant_database_access` erneut aus.
- **Update & Rollback (`scripts/wachbuch`):** `./staffeta update` bzw. `auto-update` zieht neue Compose-/Caddy-/CLI-Dateien und Images bei laufender Anwendung, sichert die laufenden Images mit Rollback-Tag, hält Web/Worker an, erstellt ein Backup inklusive Kopie in `./backups/` und startet mit `up -d --wait`. Schlägt der Start fehl, werden Dateien, Version und Images zurückgerollt; wurden bereits Migrationen eingespielt (`django_migrations`), spielt das Skript automatisch genau das vor dem Update erzeugte Backup wieder ein. Der Ablauf für einen späteren PostgreSQL-Hauptversionswechsel (17 → 18 mit eigenem Volume und Startschutz in `scripts/db-entrypoint.sh`) ist in `scripts/wachbuch` implementiert, aber noch nicht aktiviert (`OPERATIONS.md`).

### Stammdaten-Import (CSV)

Master-Admins können Artikel, Lagerorte, Medizingeräte und Fahrzeuge per CSV importieren (`core/masterdata_import.py`). Die Datei (max. 1 MB) wird ausschließlich im Arbeitsspeicher gelesen, gegen eine vorgeladene Stations-Sicht geprüft, in einer zurückgerollten `transaction.atomic()` als Trockenlauf ausgewertet, als signierte Vorschau (SHA-256, 1 h gültig) bestätigt und schließlich atomar unter `FOR NO KEY UPDATE` der Wache mit genau einem Audit-Eintrag (Anzahl und SHA-256) eingespielt.

---

## 4. Modulkarte von `core` heute und Zielbild

Gemessen am Stand `0.28.2` + `main` (18. Dezember 2026) umfasst `core/` insgesamt **374 Python-Dateien mit 94.718 Zeilen**:

- **Produktivcode:** 163 Dateien, 46.351 Zeilen
- **Tests (`core/tests.py` und `core/test_*.py`):** 124 Dateien, 42.349 Zeilen
- **Migrationen (`0001_initial.py` bis `0083_safety_module.py`):** 86 Migrationsdateien (87 `.py`-Dateien inkl. `__init__.py`), 6.018 Zeilen
- **Modelle:** 98 Django-Modelle (46 in `core/models.py`, 52 in 16 weiteren Modulen über `core/apps.py` bzw. `core/models.py`)

### Dateigruppen im Produktivcode von `core/`

| Fachbereich (Ziel-App laut ADR-0001) | Zugehörige Dateien in `core/` | Dateien | Zeilen |
|---|---|---:|---:|
| **Kern (`core`)** | `models.py`, `services.py`, `forms.py`, `views.py`, `urls.py`, `admin.py`, `apps.py`, `version.py`, `access.py`, `context.py`, `middleware.py`, `errors.py`, `rate_limit.py`, `evidence.py`, `retire_views.py`, `audit_labels.py`, `crypto_at_rest.py`, `csv_safety.py`, `attachments.py`, `avatars.py`, `image_privacy.py`, `i18n.py`, `i18n_views.py`, `navigation.py`, `checks.py`, `gunicorn_logging.py`, `logging_redaction.py`, `mail_backend.py`, `site_profile.py`, `privacy_models.py`, `setup_views.py`, `setup_wizard.py`, `module_overview.py`, `module_views.py`, `showcase_views.py`, `templatetags/js_i18n.py`, `__init__.py`, `templatetags/__init__.py` | 38 | 10.145 |
| **Konten & Anmeldung (`accounts`)** | `account_views.py`, `auth_session.py`, `auth_views.py`, `mfa.py`, `webauthn_auth.py`, `qr_login.py`, `qr_login_views.py` | 7 | 1.945 |
| **Benachrichtigungen & Anbindungen (`notifications`, inkl. auslaufend `signal`)** | `notification_models.py`, `crew_notifications.py`, `deadline_reminders.py`, `reminder_views.py`, `push.py`, `signal_messenger.py`, `signal_views.py`, `integration_models.py`, `integration_forms.py`, `integration_views.py`, `integrations.py` | 11 | 2.264 |
| **Wachalltag, Mängel & Checklisten (`wachalltag` / `defects` / `checklists`)** | `wachalltag_models.py`, `wachalltag_web.py`, `wachalltag_media.py`, `defect_refs.py`, `checklists_models.py`, `checklists_service.py`, `checklists_views.py`, `task_board.py`, `shift_band.py`, `news.py`, `news_views.py`, `community_views.py`, `paper.py`, `paper_backfill.py`, `paper_urls.py`, `paper_views.py` | 16 | 4.156 |
| **Kalender & Müllabfuhr (`calendar`)** | `holidays.py`, `waste_sync.py` | 2 | 538 |
| **Fuhrpark & Hygiene (`fleet`)** | `fleet_models.py`, `fleet_forms.py`, `fleet_views.py`, `disinfection_plan.py` | 4 | 1.882 |
| **Medizinprodukte (`mpg`)** | `mpg_models.py`, `mpg_forms.py`, `mpg_views.py`, `device_status.py` | 4 | 1.683 |
| **Lager & Material (`warehouse`)** | `warehouse_models.py`, `warehouse_forms.py`, `warehouse_views.py` | 3 | 1.146 |
| **Dienstanweisungen & Kontakte (`orga`)** | `orga_models.py`, `orga_forms.py`, `orga_views.py` | 3 | 1.055 |
| **Wiki, Kaffeekasse, Arbeitssicherheit & E2EE-Chat (`wiki` / `coffee` / `safety` / `chat`)** | `wiki_models.py`, `wiki_forms.py`, `wiki_services.py`, `wiki_urls.py`, `wiki_views.py`, `coffee_models.py`, `coffee.py`, `coffee_views.py`, `safety_models.py`, `safety_forms.py`, `safety_presets.py`, `safety_views.py`, `messaging.py`, `secure_views.py` | 14 | 4.188 |
| **Display, Terminal & Außenquellen (`terminal`)** | `display_models.py`, `display.py`, `display_views.py`, `terminal_models.py`, `terminal.py`, `terminal_views.py`, `lockscreen.py`, `feed_sync.py`, `weather.py`, `traffic.py` | 10 | 3.618 |
| **Token-API v1 (`api`)** | `api/__init__.py`, `api/urls.py`, `api/views.py`, `api/wachalltag.py`, `api/chat.py`, `api/notifications.py`, `api/sop.py` | 7 | 3.481 |
| **Betrieb, Diagnose & Import (`operations`)** | `diagnostics_models.py`, `diagnostics.py`, `diagnostics_export.py`, `diagnostics_views.py`, `host_health.py`, `data_catalog.py`, `data_flows.py`, `masterdata_import.py`, `masterdata_import_views.py`, `legacy_cleanup.py`, `help.py`, `help_views.py`, `feedback_models.py`, `feedback.py` | 14 | 6.264 |
| **Demo-Sandbox (`demo`)** | `demo_models.py`, `demo.py`, `demo_modules.py`, `demo_sandbox.py`, `demo_stats.py`, `templatetags/demo_stats_tags.py` | 6 | 2.096 |
| **Management-Befehle & Worker (`management/commands`)** | `management/__init__.py`, `management/commands/__init__.py`, `_watch.py`, `apply_retention.py`, `bootstrap_project.py`, `cleanup_legacy_data.py`, `cleanup_pushoutbox.py`, `create_terminal.py`, `data_catalog.py`, `demo_stats.py`, `disable_shared_demo_accounts.py`, `grant_database_access.py`, `grant_station_admin.py`, `housekeeping.py`, `load_demo_data.py`, `notify_crew.py`, `purge_demo_sandboxes.py`, `purge_error_events.py`, `push_worker.py`, `qr_login_cleanup.py`, `rotate_crypto_key.py`, `send_deadline_reminders.py`, `sync_feeds.py`, `sync_waste_calendar.py` | 24 | 1.890 |
| **Summe Produktivcode** | | **163** | **46.351** |
| **Tests** | `core/tests.py`, `core/test_*.py` | **124** | **42.349** |
| **Migrationen** | `core/migrations/__init__.py` und `0001`–`0083` (86 Migrationen) | **87** | **6.018** |
| **Gesamt `core/`** | | **374** | **94.718** |

Das Zielbild der Aufteilung in 4 Ebenen und 19 Apps sowie der schrittweise Umzugsweg ohne Tabellenumbenennung (`SeparateDatabaseAndState` + `import-linter`) sind in [`ADR-0001`](adr/0001-modulgrenzen-fuer-core.md) und [`ROADMAP.md`](ROADMAP.md) (Version 0.29, Teil B) festgelegt.

---

## 5. Betrieb, Signaturen und Monitoring

- **Updates und Auto-Update (`scripts/wachbuch`, `OPERATIONS.md`):**
  - `./staffeta update` und `./staffeta auto-update an` (Modi `sicherheit` für wöchentliche Sicherheits-Neubauten der aktuellen `WACHBUCH_VERSION` oder `alle` für Minor-Updates derselben Hauptversion).
  - Der Workflow `.github/workflows/refresh-images.yml` baut jeden Montag das aktuelle Release und seine Vorgängerversion neu (OS-Paketupdates), prüft per Sicherheitsscan und Starttest und veröffentlicht für `linux/amd64` und `linux/arm64`.
  - Installationen ohne Internetzugang können einen eigenen Spiegel über `WACHBUCH_REGISTRY` nutzen.
- **Lieferkette und Image-Signaturen (`publish-image.yml`, `refresh-images.yml`, `OPERATIONS.md`):**
  - Die Workflows signieren alle drei Container-Images (`rettungswache-wachbuch`, `-backup`, `-db`) schlüssellos über Sigstore `cosign` (GitHub-OIDC), erzeugen GitHub-Build-Provenance-Attestations und hängen BuildKit-SBOM (SPDX) sowie SLSA-Provenance an.
  - Die manuelle Prüfung per `cosign verify`, `gh attestation verify` und `docker buildx imagetools inspect` ist dokumentiert; die automatische Signaturprüfung innerhalb von `staffeta update` ist Bestandteil von Roadmap 0.29 Teil C.
- **Monitoring und Diagnose:**
  - **Container-Healthchecks:** `/healthz/` (prüft Datenbank und Cache und liefert `status` sowie `version` aus `core/version.py`) sowie altersgeprüfte Heartbeat-Dateien für `feed-worker`, `notify-worker`, `push-worker`, `housekeeping` und `demo-cleaner`.
  - **Korrelations-ID und Fehlerereignisse (`core/middleware.py`, `core/diagnostics*.py`):** Jeder Request erhält `X-Correlation-ID`; 5xx-Fehler werden als bereinigte `ErrorEvent`-Datensätze ohne Personen- oder Inhaltsdaten gespeichert und lassen sich unter `/system/fehler/` einsehen oder als Supportbericht exportieren. Protokolle nutzen `ActivationRedactingFormatter` (`core/logging_redaction.py`) und `RedactingGunicornLogger` (`config/gunicorn.py`).
  - **Host-Überwachung (`wachwerk-health`):** Prüft alle 5 Minuten auf dem Host Erreichbarkeit, Dienste, Fehlerquote, Backup-Alter, Offsite-Kopie, Restore-Probe, Updates und Speicherplatz und meldet Störungen über `/run/wachwerk-health/status.json` an `/system/` und den Posteingang der Master-Admins (sowie optional per E-Mail an `HEALTH_ALERT_EMAIL` und optional `PING_URL`).

---

## 6. Technologie-Stack (Ist-Stand)

| Bereich | Komponente | Version / Umsetzung | Quelle |
|---|---|---|---|
| **Laufzeit** | Python | `3.15.1` (`python:3.15.1-slim-trixie`) | `Dockerfile` |
| **Web-Framework** | Django | `6.1.4` | `requirements.txt` |
| **WSGI-Server** | Gunicorn | `26.2.0` (`gthread`, 2 Worker × 4 Threads) | `requirements.txt`, `config/gunicorn.py` |
| **Static Assets** | WhiteNoise | `6.12.0` (`CompressedManifestStaticFilesStorage`) | `requirements.txt`, `config/settings.py` |
| **Datenbank** | PostgreSQL | `17.12` (`postgres:17.12-alpine`, `psycopg[binary] 3.3.10`) | `Dockerfile.backup`, `requirements.txt` |
| **Cache** | Redis | `8.8.3` (`redis:8.8.3-alpine`, `django-redis 7.0.0`, `JSONSerializer`) | `docker-compose.yml`, `requirements.txt` |
| **TLS-Proxy** | Caddy | `2.11.7` (`caddy:2.11.7-alpine`, optionales Profil `https`) | `docker-compose.yml`, `deploy/caddy/Caddyfile` |
| **Sicherheit & Auth** | Argon2id, Cryptography, WebAuthn, TOTP, Axes | `argon2-cffi 25.1.0`, `cryptography 50.0.2`, `webauthn 3.0.1`, `pyotp 2.12.5`, `django-axes 8.3.1` | `requirements.txt`, `config/settings.py` |
| **Feeds, Bilder, Push** | Pillow, feedparser, urllib3, certifi, pywebpush, qrcode | `Pillow 13.0.0`, `feedparser 6.0.14`, `urllib3 2.8.0`, `certifi 2026.11.20`, `pywebpush 2.5.0`, `qrcode 8.2` | `requirements.txt` |
| **Web-Oberfläche** | Django-Templates, CSS, Vanilla JS | Lokale Assets unter `core/static/core/` und `templates/`, lokale Schrift Atkinson Hyperlegible Next, PWA (`manifest.webmanifest`, `service-worker.js`) | `DESIGN-SYSTEM.md`, `config/urls.py` |

---

## 7. Weiterführende Dokumentation

| Dokument | Inhalt |
|---|---|
| [`ADR-0001: Modulgrenzen für core`](adr/0001-modulgrenzen-fuer-core.md) | Entscheidung zu Ebenen, Umzugsweg (`SeparateDatabaseAndState`) und Import-Vertrag |
| [`ADR-0006: Argon2id für die Chat-Passphrase`](adr/0006-argon2id-fuer-die-chat-passphrase.md) | Verfahren für den Schlüsselumschlag, Umstellung beim Entsperren, TLS-Vorgaben der Caddy-Vorlagen |
| [`ADR-0007: Aufgaben in Web und App`](adr/0007-aufgaben-in-web-und-app.md) | Vertrag der Aufgaben-API, gemeinsames Häkchen, Scopes, Wiederholung nach Wochentag im Monat |
| [`ROADMAP.md`](ROADMAP.md) | Produktfahrplan, Version 0.29 („Ein Kanal, klare Module“) und Ausblick bis 1.0 |
| [`SECURITY-PRIVACY.md`](SECURITY-PRIVACY.md) | Privacy by Design, Nachweisschutz, Anbindungen und technische Baseline |
| [`OPERATIONS.md`](OPERATIONS.md) | Betrieb, Worker, Backup/Restore, Updates, Signaturen, PostgreSQL-Wechsel, Fehlerkanone |
| [`PUSH-RELAY.md`](PUSH-RELAY.md) | Vertrag zwischen Wachenserver und Push-Relay für iOS/Android |
| [`DATENFLUESSE.md`](DATENFLUESSE.md) & [`DATENKATALOG.md`](DATENKATALOG.md) | Externe Datenflüsse, Tabellen, Felder, Rollen und Aufbewahrungsfristen |
| [`API.md`](API.md) & [`CLIENT.md`](CLIENT.md) | Versionierte Token-API (`/api/v1/`) und Mobile-Client-Anbindung |
| [`BETRIEB-PI-LAN.md`](BETRIEB-PI-LAN.md) & [`PI-WACHENTERMINAL.md`](PI-WACHENTERMINAL.md) | Host-Überwachung, Offsite-Backup im LAN und Touch-Terminal |
| [`ASVS-L2.md`](ASVS-L2.md) & [`GO-LIVE-CHECKLIST.md`](GO-LIVE-CHECKLIST.md) | Sicherheitsabnahme und Freigabekriterien |
