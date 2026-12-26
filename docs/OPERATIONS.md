# Betrieb

## Endpunkte

- Anwendung: `http://127.0.0.1:${HTTP_PORT:-8090}/` (öffentliche Projektseite)
- Übersicht (nach Login): `/uebersicht/`
- Healthcheck: `/healthz/` (JSON mit `status` und `version`)
- Datenschutz/Cookies: `/datenschutz/`
- Anmeldung: `/anmelden/` (optional TOTP unter `/anmelden/mfa/` und `/konto/mfa/`)
- Stationsverwaltung: `/einstellungen/`
- Teamfreigaben: `/team/`
- technische Verwaltung: `/django-admin/`

Der Standard-Port ist nicht öffentlich gebunden. `HTTP_BIND_ADDRESS=0.0.0.0`
sollte nur in einem kontrollierten Netz hinter einem Reverse-Proxy verwendet
werden. Für jeden TLS-Betrieb muss `SECURE_COOKIES=true` gesetzt sein; `false`
ist nur für lokalen HTTP-Zugriff über Loopback vorgesehen.

## Standardbefehle

Im Installationsordner (`/opt/wachbuch` bzw. `~/wachbuch`, siehe
[DEPLOYMENT.md](DEPLOYMENT.md)); `docker compose` liest dort `.env` mit
`COMPOSE_FILE`/`COMPOSE_PROFILES`:

```bash
./staffeta status
./staffeta logs web
docker compose logs --since 30m web migrate notify-worker feed-worker backup
./staffeta update
docker compose exec -T housekeeping python manage.py housekeeping
curl -fsS http://127.0.0.1:8090/healthz/
```

Die Testsuite läuft nicht im Produktionscontainer (die App-Rolle darf keine
Testdatenbank anlegen), sondern lokal bzw. in der CI.

Healthchecks: `web` prüft `/healthz/` (mit `Host: localhost`, Loopback ist immer
in `ALLOWED_HOSTS`; geprüft werden Datenbank und Cache), `notify-worker`,
`housekeeping` und `demo-cleaner` das Alter ihrer Heartbeat-Datei (< 180 s),
`push-worker` das Alter seiner (< 300 s). `notify-worker` beendet sich nach zehn
Fehlversuchen in Folge (`NOTIFY_MAX_FAILURES`) mit Fehlercode, damit Docker ihn neu
startet und der Fehler in `staffeta status` sichtbar wird. Seine Heartbeat-Datei
nennt in der zweiten Zeile auch den letzten Lauf der Fristen-Erinnerungen
(siehe [Fristen-Erinnerungen und Wochenübersicht](#fristen-erinnerungen-und-wochenübersicht)).

## Benutzer und Rollen

Das erste Konto entsteht ausschließlich im Setup-Assistenten unter `/setup/`
(Einrichtungscode: `./staffeta setup-code`). Nur als Notfallzugang, wenn kein
Admin-Konto mehr nutzbar ist:

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py grant_station_admin BENUTZERNAME
```

Weitere persönliche Konten legt der Master-Admin unter `/team/anlegen/` oder per
Einladung an und setzt dort die Rolle. Gemeinschaftskonten sind nicht vorgesehen. Unter **Mehr → Zwei-Faktor
/ Passkeys** können TOTP und Passkeys eingerichtet werden; das ist freiwillig, aber empfohlen. Mit
`MFA_REQUIRED=true` wird die Einrichtung nach dem Passwort-Login erzwungen.

Passkeys brauchen `WEBAUTHN_RP_ID` (Hostname) und `WEBAUTHN_ORIGIN` (z. B.
`https://wache.example`). Web-Push braucht `WEB_PUSH_ENABLED=true` sowie
VAPID-Schluessel (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`).

## Reverse-Proxy

TLS orientiert an **BSI TR-02102-2**: bevorzugt TLS 1.3 mit AES-GCM.
Vorgaben und Abweichungen: [`CRYPTO-BSI.md`](CRYPTO-BSI.md).

Empfohlen ist der mitgelieferte Caddy (Compose-Profil `https`, eingerichtet von
`install.sh --mode lan|domain`). Für einen eigenen Proxy auf dem Host genügt mit
Caddy:

```caddy
wache.example.org {
        reverse_proxy 127.0.0.1:8090
}
```

Ein nginx-Beispiel steht in [DEPLOYMENT.md](DEPLOYMENT.md#eigener-proxy).
Der Proxy muss Formulare mit einem Foto annehmen: höchstens 5 MiB je Datei plus
Formulardaten. Die mitgelieferten nginx-Vorlagen (`deploy/pilot/`, `deploy/pi/`)
setzen deshalb seit 0.28 `client_max_body_size 12M`, Caddy erlaubt 20 MB. Ein
kleinerer Wert beantwortet „Mangel mit Foto“ mit 413, und alle Eingaben gehen
verloren. Eigene Proxys bitte genauso einstellen.
Hostname und HTTPS-Origin müssen in `ALLOWED_HOSTS` und
`CSRF_TRUSTED_ORIGINS` stehen. Der Proxy muss `X-Forwarded-Proto` setzen und
`X-Forwarded-For` überschreiben (nicht anhängen), wenn `TRUSTED_PROXY=true` gilt.
Für jeden TLS-Betrieb muss `SECURE_COOKIES=true` gesetzt sein.
Django wertet `SECURE_PROXY_SSL_HEADER` aus und erzwingt sichere Cookies, wenn
`SECURE_COOKIES=true` gesetzt ist.

## Feeds

Der Worker aktualisiert aktivierte Quellen alle 15 Minuten. Ein manueller Lauf:

```bash
docker compose exec -T feed-worker python manage.py sync_feeds
```

Neue Hosts werden zuerst in `FEED_ALLOWED_HOSTS` freigegeben. Das gilt für
RSS-/CSV-Feeds und den optionalen Muellkalender-ICS-Fallback. Quellen können
danach im Django-Admin erstellt, deaktiviert oder korrigiert werden. Fehler und
der letzte erfolgreiche Abruf stehen direkt am `FeedSource`.

Vor dem Upgrade einer 0.2-Installation müssen die Hosts aller bestehenden
Quellen aus dem Django-Admin in `FEED_ALLOWED_HOSTS` übernommen werden. Eine
leere Allowlist deaktiviert Abrufe absichtlich.

## Verkehrslage

Die Verkehrslage (Baustellen, Sperrungen, Bevölkerungswarnungen) auf dem
Wachen-Display ist je Wache unter *Einstellungen* konfigurierbar; Straßen,
Umkreis und Warngebiete auch in der Ersteinrichtung. Es gibt keine festen
Standort- oder Regionswerte:

| Einstellung | Wirkung |
| --- | --- |
| `traffic_enabled` | Schaltet die Leiste auf dem Display ein (Standard aus). |
| `traffic_roads` | Autobahnen, z. B. `A2, A33` (höchstens 6, Format `^[AB]\d{1,3}$`). Abgefragt wird `verkehr.autobahn.de`; die Autobahn GmbH liefert nur Bundesautobahnen, B-Kennungen bleiben dort in der Regel leer. Braucht Koordinaten der Wache. |
| `traffic_radius_km` | Umkreis um die Koordinaten (1–200 km, Standard 25). |
| `latitude`/`longitude` | Koordinaten der Wache; bei aktivierter Wettervorhersage aus der Anschrift ermittelt oder direkt eintragbar. Ohne Koordinaten entfällt die Autobahnquelle (kein Ersatzstandort). |
| `traffic_warning_areas` | Orts- oder Kreisnamen für BBK/NINA-Warnungen (`warnung.bund.de`, höchstens 8). Leer: Ort der Wache; ohne beides werden keine Warnungen abgerufen. Meldungen ohne Gebietsangabe werden nicht angezeigt. |
| `traffic_local_sources` | Ortsspezifische HTML-Auswertung der Gemeinde Steinhagen und des Kreises Gütersloh. Nur für Wachen dort sinnvoll, Standard aus, nur in den Einstellungen wählbar. |

Bestehende Wachen mit eingeschalteter Verkehrslage behalten beim Update
(Migration `0056`) die bisherigen Werte: `A2, A33`, 25 km, Warngebiete
„Gütersloh, Bielefeld, Steinhagen, Kreis Gütersloh“ und kommunale Quellen an.
Der frühere feste Ersatzstandort entfällt; Wachen ohne gespeicherte Koordinaten
müssen sie nachtragen, sonst bleibt die Autobahnquelle leer.

Ergebnisse werden zehn Minuten zwischengespeichert; der Cache-Schlüssel enthält
einen Hash der Konfiguration, Änderungen greifen also sofort. Fällt eine Quelle
aus, bleiben die übrigen sichtbar und die Quelle steht in `failed_sources`.
Alle Abrufe laufen über eine feste HTTPS-Allowlist (`core/traffic.py`,
`ALLOWED_HOSTS`), nur Port 443, ohne Weiterleitungen und mit Größenlimit. Die
kommunalen Quellen werten HTML aus und können bei Layoutänderungen der Seiten
leer werden.

## Fristen-Erinnerungen und Wochenübersicht

Es gibt keinen Cron auf dem Host. Der Dienst `notify-worker` (`notify_crew
--watch`, auch auf dem Raspberry Pi) plant beides selbst
(`core/deadline_reminders.py`, `run_scheduled_reminders`):

- **Erinnerungen** höchstens einmal je Stunde für alle aktiven Wachen. Je
  Eintrag und Fälligkeit geht nur die kleinste überschrittene Schwelle von
  30, 7 und 0 Tagen hinaus, die noch nicht versendet wurde. Ein Termin, der
  5 Tage vorher eingetragen wird, bekommt einmal die 7-Tage-Erinnerung. War
  der Server am Fälligkeitstag aus, wird die 0-Tage-Erinnerung nachgeholt
  (bis 30 Tage nach der Fälligkeit). Es gibt keine tägliche Wiederholung.
- **Wochenübersicht KW n** einmal je ISO-Kalenderwoche ab Montag 06:00
  Ortszeit (`TIME_ZONE`). War der Dienst am Montag aus, kommt sie beim
  nächsten Lauf derselben Woche. Sie nennt je Person nur die abonnierten
  Bereiche, auch Überfälliges, und im Posteingang höchstens 8 ganze Zeilen
  („… und N weitere Fristen“); die E-Mail enthält die ganze Liste. Eine
  Frist, die niemanden mit Abo und passender Funktion erreicht (z. B. die HU,
  wenn nur Sicherheit / Arbeitsschutz den Bereich Fahrzeuge abonniert hat),
  steht in der Übersicht der Leitung, wie bei den Erinnerungen.
- **Ruhezeit** von 22:00 bis 06:00 Ortszeit: Dann läuft keins von beiden.
  Die Schwellen wechseln um Mitternacht; die neuen Erinnerungen kommen mit dem
  ersten Lauf ab 06:00 und nicht nachts per Push, Signal oder E-Mail. Eine
  Wochenübersicht, die bis Sonntag 22:00 nicht versendet werden konnte,
  entfällt für diese Woche.

Der letzte Lauf steht in der Datenbank (Tabelle `WorkerJobState`, dort auch
die Anzahl neuer Nachrichten über alle Wachen). Ein Neustart des Dienstes löst
deshalb keinen sofortigen neuen Lauf aus; doppelte Läufe wären durch die
Schlüssel je Nachricht ohnehin wirkungslos. Ein Fehler wird protokolliert,
nach 10 Minuten erneut versucht und zählt nicht als Fehlversuch des Dienstes.
Im Durchlauf des Dienstes geht zuerst der Signal-Postausgang hinaus (z. B. eine
Störungsmeldung der Host-Überwachung), danach folgen die Fristen-Erinnerungen.
Der einmalige Lauf ohne `--watch`, den `wachwerk-health` bei ausgefallenem
notify-worker mit Zeitlimit startet, stellt nur Meldungen zu und versendet
keine Fristen-Erinnerungen. Den Stand zeigen

- die Seite **System** (`/system/`, Master-Admin echter Wachen; nicht in der
  öffentlichen Demo): letzter erfolgreicher Lauf, Woche und Zeit der letzten
  erfolgreichen Wochenübersicht und, je Schritt, ein Fehler, der nach dem
  letzten Erfolg aufgetreten ist;
- die Heartbeat-Datei des Dienstes, zweite Zeile, z. B.
  `deadline_reminders=2026-11-09T07:00:02+00:00 weekly_digest=2026-W46`
  (jeweils der letzte erfolgreiche Lauf):

```bash
docker compose exec -T notify-worker cat /tmp/notify_crew.alive
```

Von Hand (Tests, Nachholen, Fehlersuche; Doppel entstehen nicht; ohne
Ruhezeit):

```bash
docker compose exec -T notify-worker python manage.py send_deadline_reminders --dry-run
docker compose exec -T notify-worker python manage.py send_deadline_reminders --weekly-digest
```

Quellen: Medizingeräte (STK zum Monatsende, MTK zum Jahresende, DGUV V3;
ohne ausgemusterte Geräte), Fahrzeuge (HU, SP, UVV-Prüfung, Wartung
Tragentisch; ohne ausgemusterte Fahrzeuge), Chargen mit Bestand (Verfall),
offene Mängel mit Frist, Dienstanweisungen in Kraft (Lesefrist, QM-Überprüfung),
aktive Wachaufgaben mit Fälligkeitsdatum und Prüfintervalle von Checklisten
(wöchentlich: am Fälligkeitstag; monatlich: 7 Tage vorher und am
Fälligkeitstag; tägliche Checklisten stehen nur auf der Übersicht). Hygiene
hat noch keine Fristquelle.

Empfänger je Bereich: Schichtleitung und Master-Admin sowie Personen mit der
passenden Funktion (Fahrzeuge: Fuhrpark, bei der UVV-Prüfung auch Sicherheit /
Arbeitsschutz; Medizinprodukte: MPG-Beauftragte/r; Material: Material / Lager;
Aufgaben und Prüfungen: Sicherheit / Arbeitsschutz; Dienstanweisungen: nur die
Leitung). Jede Person stellt unter **Mein Konto → Erinnerungen** selbst ein,
welche ihrer Bereiche sie bekommt (Standard: alle passenden). Hat niemand der
Wache einen Bereich eingeschaltet, bekommt die Leitung ihn trotzdem. Lesefristen
gehen persönlich an die offenen Personen der Zielgruppe, Mangel-Fristen
zusätzlich an die eingetragene Bearbeitung. Nie an Auditoren, das Dienstkonto
„Wachenterminal“ oder deaktivierte Konten.

E-Mail: nur wenn `EMAIL_HOST` gesetzt ist (wie bei Kaffeekasse und
Host-Überwachung), nie in der öffentlichen Demo, und nur an Personen, die
„Erinnerungen zusätzlich per E-Mail“ selbst eingeschaltet haben (Standard aus).
Je Lauf und Person eine E-Mail an die Adresse des Kontos. SMTP-Fehler stehen im
Protokoll des notify-workers; der Eintrag im Posteingang bleibt.

## Push-Outbox

Dringende Übergaben schreiben innerhalb der Handover-Transaktion einen
`PushOutbox`-Eintrag pro aktivem Abo. Der `push-worker`-Service liest die
Tabelle, sendet über `pywebpush` und löscht das Abo bei HTTP 404/410.
Der Gunicorn-Request selbst macht **keinen** externen Netzaufruf.

Neue Chatnachrichten reihen nach dem Speichern je Gerät und Unterhaltung
höchstens eine offene Zeile ein (`dedupe_key`), ohne Absender und Inhalt, für
Browser und App. Schlägt das fehl, bleibt die Nachricht gespeichert.

Der Worker versendet nur Zeilen, die unmittelbar vor dem Netzaufruf noch
`pending` sind, und schreibt Statuswechsel nur bedingt (`status=pending`). Beim
Beanspruchen gibt eine Chat-Zeile ihren offenen Dedupe-Platz für eine während
des Versands geschriebene Nachricht frei. Nach einem Fehlversuch stellt er den
ursprünglichen Schlüssel wieder her; gibt es ihn inzwischen schon als offene
Zeile, wird die ältere als `superseded` verworfen. Beim Verlassen oder Entfernen
aus einer Gruppe werden ihre offenen Zeilen für diese Gruppe verworfen; neue
Meldungen berücksichtigen nur aktuelle Mitglieder.

Wird ein Konto oder eine Mitgliedschaft deaktiviert, verwirft die Web-App
offene Zeilen der Person (`discarded`) und löscht ihre Browser-Abos und
App-Geräte. Nach einer Reaktivierung aktiviert die Person Push neu.

Die Browser-CSP `connect-src` erlaubt nur `'self'` und die Hosts aus
`PUSH_ALLOWED_ENDPOINT_HOSTS` (Standard: FCM, Mozilla Autopush, Apple, WNS).
Ein Override dieser Variable gilt gemeinsam für das Speichern von
Subscriptions und für die CSP.

Der Container läuft mit dedizierter DB-Rolle `PUSH_DB_USER` (Least Privilege)
und eigenem `PUSH_WORKER_SECRET_KEY`. Erreichbar nur über `worker-db` und
`egress`, kein direkter App-DB-User.

### Retry und Backoff

Bei Netzwerkfehlern oder 5xx-Antworten bleibt der Eintrag `pending` und der
Worker plant den nächsten Versuch mit exponentiellem Backoff:

| Versuch | Wartezeit |
|--------:|----------:|
| 1       | 60 s      |
| 2       | 5 min     |
| 3       | 15 min    |
| 4       | 1 h       |
| 5+      | 6 h       |

Nach `MAX_ATTEMPTS = 10` Versuchen wird der Eintrag auf `discarded` gesetzt
und ein `push.outbox_failed` Audit-Event geschrieben. Die Idempotenz wird
über den HTTP-Header `X-Idempotency-Key` (UUID der Outbox-Zeile) an den
Push-Provider übertragen.

### Aufbewahrung

Abgeschlossene Zeilen (`sent`, `discarded`, `failed`) werden nach 30 Tagen
gelöscht. Aufrufbar als eigenständiger Befehl oder Bestandteil der
täglichen Retention:

```bash
docker compose exec -T web python manage.py cleanup_pushoutbox
docker compose exec -T web python manage.py cleanup_pushoutbox --days 7 --dry-run
```

Der Compose-Dienst `housekeeping` räumt die Outbox stündlich mit auf
(`python manage.py housekeeping`, siehe Abschnitt Aufbewahrung).

## Backup und Restore

### Rollenmodell (R-010, Least-Privilege)

Die Datenbank unterscheidet fünf Rollen mit klar getrennten Aufgaben:

- `rwsth_owner` (entspricht `POSTGRES_USER`): ausschließlich für Init,
  Migration, manuelle Restore-Skripte und die Passwortrotation. Wird im
  laufenden Betrieb von keinem dauerhaften Container benutzt.
- `rwsth_app` (entspricht `APP_DB_USER`): Web- und Migrationscontainer. Volle
  CRUD-Rechte auf das Schema, aber kein `UPDATE`/`DELETE` auf den
  append-only-Tabellen `core_coffeeentry`, `core_coffeecashmovement`,
  `core_auditevent`, `core_handoverrevision`, `core_checklistcompletion`,
  `core_stockmovement`, `core_maintenancelog` (STK/MTK/DGUV-Prüfungen) und
  `core_deviceroutinecheck` (Funktionskontrollen). Die App ändert diese Zeilen
  nie und sperrt sie nie mit `FOR UPDATE`. Zwischenstände von Checklisten
  liegen seit 0.28 in der veränderbaren Tabelle `core_checklistdraft`; ein
  Abschluss legt genau eine Zeile in `core_checklistcompletion` an.
- `rwsth_feed` (entspricht `FEED_DB_USER`): ausschließlich `FeedSource`-
  Status- und `FeedItem`-CRUD.
- `rwsth_push` (entspricht `PUSH_DB_USER`): `SELECT`/`UPDATE` auf der
  Push-Outbox, `SELECT`/`DELETE` auf Push-Subscriptions sowie ausschließlich
  `INSERT` in das append-only Audit-Log. Der Worker erhält keine allgemeinen
  Schema- oder Fachdatentabellenrechte.
- `rwsth_backup` (entspricht `BACKUP_DB_USER`): ausschließlich `SELECT` plus
  `pg_read_all_data`. Wird vom dauerhaften `backup`-Container für
  `pg_dump` benutzt. Kann weder `INSERT`, `UPDATE` noch `DELETE` auf
  Fach-Tabellen ausführen.

### Nachweise löschen (seit 0.27)

Nachweise hängen per `PROTECT` an ihren Objekten (`core/evidence.py`). Ein
Fahrzeug, Medizingerät, Desinfektionsmittel, eine Dienstanweisung oder ein
Benutzerkonto mit Übernahmen, Prüfungen, Kontrollen, Einweisungen, Protokollen
oder Quittierungen lässt sich nicht löschen – auch nicht im Django-Admin
(Django zeigt dann die geschützten Einträge; für Desinfektionsmittel bietet der
Admin gar kein Löschen an). Stattdessen:

- Fahrzeug und Medizingerät: „Außer Betrieb nehmen“ auf der Detailseite
  (Schichtleitung oder Admin); zurück über „Wieder in Betrieb nehmen“. Ein
  Fahrzeug steht danach auf „Außer Dienst“, ein Gerät bleibt gesperrt bis zur
  Freigabe mit Funktionskontrolle. Listen unter `/fuhrpark/ausser-betrieb/` und
  `/mpg/ausser-betrieb/`.
- Desinfektionsmittel: im Admin „In Gebrauch“ abwählen (mindestens ein Mittel
  der Wache bleibt in Gebrauch).
- Stufe des Desinfektionsplans: Protokolle hängen per `PROTECT` an ihrer
  Stufe; eine Stufe wird nicht gelöscht, sondern „In Verwendung“ abgewählt.
- Dienstanweisung: Status „Außer Kraft“; neue Quittierungen gibt es dann nicht.
- Benutzerkonto: Mitgliedschaft beenden bzw. Konto deaktivieren.

Für Prüfungen und Funktionskontrollen (wie für Audit, Kasse und Lager)
verhindert zusätzlich die Datenbank das Ändern und Löschen (`REVOKE` für die
Anwendungsrolle); löschen kann dort nur der Datenbank-Eigentümer, etwa bei der
Demo-Bereinigung (`purge_demo_sandboxes`, `load_demo_data --reset` im Dienst
`migrate`) und künftig bei Aufbewahrungsfristen. Für die übrigen Nachweise
(Übernahmen, Desinfektionsprotokolle, Quittierungen, Dienstanweisungs-Versionen)
schützen `PROTECT` und der Zeilenschutz im Code; das `REVOKE` dafür folgt nach
dem Paket Fuhrpark/Desinfektion. Kinder zuerst löschen (z. B. Quittierungen vor
Versionen, Ereignisse vor Mängeln).

### Tagesbackup

Der `backup`-Container läuft standardmaessig als PostgreSQL-UID/GID 70 und
nutzt die `rwsth_backup`-Rolle. Die Dumps liegen im persistenten Named Volume
`backups-data`. Der kurzlebige `backup-init`-Container setzt vor dem Start
mit ausschließlich `CAP_CHOWN` und `CAP_FOWNER` die Volume-Rechte auf `0700`;
der dauerhafte Backup-Prozess bleibt non-root und hat keine Capabilities.
Abweichende Images können `BACKUP_UID` und `BACKUP_GID` in `.env` anpassen.

`pg_dump` läuft mit `--no-owner --no-acl --format custom`. Der lokale
Ring bleibt im Volume `backups-data` und wird pro Durchlauf um Dumps
älter als `BACKUP_RETENTION_DAYS` ausgedünnt.

Der Abstand der Dumps ist `BACKUP_INTERVAL_SECONDS` (Standard 86400). Fehler
beenden den Dienst nicht: nach `BACKUP_RETRY_SECONDS` (Standard 3600) folgt ein
neuer Versuch. Nach einem Neustart des Containers wird erst gedumpt, wenn der
letzte Dump älter als das Intervall ist; Neustarts lösen also keine Dump-Serie aus.
Liegt der letzte Dump in der Zukunft (Uhr verstellt, Raspberry Pi ohne
Echtzeituhr), wartet der Dienst einmal `BACKUP_RETRY_SECONDS`, meldet das im
Log und sichert danach im normalen Abstand.

Sofortiges Backup mit Kopie auf den Host (`./backups/` im Installationsordner):

```bash
./staffeta backup
# ohne CLI:
docker compose exec -T backup /bin/sh /usr/local/bin/rwsth-backup-loop once
```

Wiederherstellung (fragt nach, legt vorher ein Sicherheits-Backup an – ohne
dabei alte Dumps im Volume zu löschen, auch nicht den gewählten –, hält
Anwendung und Worker an, ersetzt das Schema `public` in einer Transaktion
vollständig durch den Dump und setzt danach Migrationen und Rollenrechte neu).
Weil das ganze Schema ersetzt wird, klappt das auch mit einem Dump von vor
einem Update, dessen Migrationen neue Tabellen angelegt haben (daran scheitert
`pg_restore --clean`). Scheitert etwas, bleibt die Datenbank unverändert:

```bash
./staffeta restore backups/rwsth-20261024T120517Z.dump
```

### Aufbewahrung alter Dumps

`BACKUP_RETENTION_DAYS` (Standard `7`) steuert, wie viele Tage alte Dumps
im `backup`-Container behalten werden. Jeder Durchlauf löscht Dateien
(`rwsth-*.dump`, `rwsth-*.dump.gpg`), deren Modifikationszeit älter ist.
Der Wert `0` deaktiviert das Löschen; der lokale Ring wächst dann
unbegrenzt und muss von Hand gepflegt werden. Die Einstellung wirkt nur
auf die lokalen Dumps im Container, nicht auf das Offsite-Ziel. Die Kopien
unter `./backups/` im Installationsordner dünnen `staffeta update` und das
Auto-Update nach jedem erfolgreichen Update nach demselben Wert aus (`0` = nie).

```bash
# in .env
BACKUP_RETENTION_DAYS=14   # zwei Wochen behalten
BACKUP_RETENTION_DAYS=0    # nie automatisch loeschen
```

### Offsite-Kopie und Verschlüsselung

Der `backup`-Container ist read-only. Das Offsite-Ziel ist deshalb ein
Host-Ordner (z. B. NAS-Mount oder USB-Platte), den Compose als `/offsite`
einbindet; `BACKUP_OFF_TARGET` zeigt auf diesen Pfad im Container. Der Ordner
muss UID/GID 70 (`BACKUP_UID`/`BACKUP_GID`) gehören; `backup-init` versucht das
beim Start zu setzen (bei NFS mit `root_squash` vorher von Hand).

Wenn `BACKUP_ENCRYPT_REMOTE=true` gesetzt ist, wird jeder Dump vor der Kopie
asymmetrisch mit GnuPG für `BACKUP_GPG_RECIPIENT` (Fingerprint oder E-Mail)
verschlüsselt (AES-256). Den **öffentlichen** Schlüssel als `*.asc` in den
Host-Ordner `BACKUP_GPG_KEY_DIR` legen; er wird read-only eingebunden und beim
Start in einen Schlüsselbund im tmpfs (`GNUPGHOME=/tmp/gnupg`) importiert. Fehlt
der Schlüssel, protokolliert der Dienst einen Fehler und überspringt die
Offsite-Kopie – Klartext wird nie ausgelagert, der lokale Dump bleibt erhalten.

```bash
# in .env
BACKUP_OFFSITE_DIR=/srv/wachbuch-offsite
BACKUP_OFF_TARGET=file:///offsite
BACKUP_ENCRYPT_REMOTE=true
BACKUP_GPG_RECIPIENT=ops-backup@example.org
BACKUP_GPG_KEY_DIR=/etc/wachbuch/backup-keys   # enthält ops-backup.asc
```

```bash
sudo install -d -o 70 -g 70 -m 0700 /srv/wachbuch-offsite
./staffeta start && ./staffeta backup && ls -l /srv/wachbuch-offsite
```

Die Aufbewahrung im Offsite-Ordner regelt `BACKUP_RETENTION_DAYS` nicht; dort
gelten die Regeln des Zielsystems.

### Was gehört zur Sicherung

- die Dumps (Volume `backups-data`, Kopien in `./backups/` bzw. `/offsite`),
- die `.env` (alle Schlüssel; ohne `CRYPTO_MASTER_KEY` und `DJANGO_SECRET_KEY`
  sind verschlüsselte Felder nicht lesbar),
- bei `--mode lan` das Volume `caddy-data` (interne CA, sonst müssen Geräte eine
  neue CA importieren).

### Restore-Test

Der Restore-Test benötigt Owner-Rechte (`createdb`/`dropdb`) und wird daher
über den nur manuell gestarteten `restore-test`-Service ausgeführt. Die
Owner-Credentials werden nur diesem Einmal-Container übergeben; der dauerhafte
`backup`-Container behält ausschließlich die Read-only-Backup-Rolle.

```bash
docker compose run --rm restore-test
```

Der Restore-Test erstellt kurzzeitig `rwsth_restore_test`, spielt den
neuesten Dump ein, prüft Schlüsseltabellen und entfernt die Testdatenbank
wieder.

## Aufbewahrung (Retention)

- `RETENTION_FEED_DAYS` (Standard `90`): entfernt Feed-Einträge, deren
  `last_seen_at` älter ist. `0` deaktiviert die Feed-Löschung.
- `RETENTION_AUDIT_DAYS` (Standard `0`): Audit-Purge bleibt absichtlich aus, bis
  organisatorische Fristen freigegeben sind. Nur mit Owner-Rechten und klarer
  Freigabe setzen.
- Automatisch: Der Compose-Dienst `housekeeping` läuft in jeder Installation
  und räumt stündlich mit den Rechten der App-Rolle auf: abgelaufene
  Sitzungen, Anmeldeprotokolle (`LOGIN_LOG_RETENTION_DAYS`, Standard 30),
  Fehlerereignisse, QR-Anmeldungen, Push-Outbox, Feed-Einträge, Rückmeldungen,
  gemeldete Chatnachrichten (30 Tage nach dem Erledigen, spätestens nach 180),
  abgelaufene Zähler der Begrenzungen, Zwischenstände von Checklisten, die
  30 Tage nicht geändert wurden (`core_checklistdraft`, kein Nachweis), und
  Bilder und Videos im Chat (`CHAT_MEDIA_RETENTION_DAYS`, Standard 30, ab dem
  Hochladen; nie gesendete nach 24 Stunden). Von Hand:
  `docker compose exec -T housekeeping python manage.py housekeeping`.
- `CHAT_MEDIA_QUOTA_MB` (Standard `2048`) begrenzt die Bilder und Videos im
  Chat je Wache. Sie liegen in der Datenbank und vergrößern auch jede Sicherung.
- Audit-Purge (`RETENTION_AUDIT_DAYS`) ist bewusst nicht dabei: Er braucht
  Owner-Rechte und eine Freigabe, dann von Hand mit `apply_retention`.
- Welche Frist für welche Tabelle gilt und wo es keine Löschautomatik gibt:
  Datenkatalog (unten) und [`LOESCHKONZEPT.md`](LOESCHKONZEPT.md).

## Datenkatalog für die Wache erzeugen

Der Datenkatalog listet die Module dieser Wache mit Feldern, Rollen,
Zugriffswegen, Auswertungen und den eingestellten Fristen. Er ist Anlage 1 der
Vereinbarung mit der Interessenvertretung (`MITBESTIMMUNG-VORLAGE.md`). Der
Befehl liest nur Metadaten und Einstellungen, keine Inhalte, und schreibt
nichts in die Datenbank:

```bash
docker compose exec -T web python manage.py data_catalog --station auto > datenkatalog.md
```

`auto` wählt die einzige aktive Wache; bei mehreren den Kurznamen angeben
(`--station wache-nord`). Nach jedem Update neu erzeugen und mit der vorigen
Fassung vergleichen (`diff alt.md datenkatalog.md`): Neue Tabellen, Felder und
Auswertungen sind dann sichtbar und gehören in die Unterrichtung der
Interessenvertretung. Den Referenzkatalog aller Module im Repository erzeugt
`python manage.py data_catalog --write` (`docs/DATENKATALOG.md`; die Tests
prüfen, dass er aktuell ist).

## Einmalige Bereinigung der Altdaten (0.27)

Vom Betreiber am 30.10.2026 entschieden (Roadmap, offene Entscheidung 1): die
einzige Ausnahme von append-only. Ältere Versionen haben Daten gespeichert, die
nicht ins Wachbuch gehören. Der Befehl `cleanup_legacy_data` entfernt sie
einmalig und protokolliert das im Audit-Log.

Was bereinigt wird:

1. Audit-Einträge „Fahrzeugzustand geändert“ mit früheren Einsatzphasen
   (Status 2, 3, 4): Diese Werte werden zu „1“ (Einsatzbereit). Sind danach
   alter und neuer Wert gleich, hielt der Eintrag nur einen Wechsel der
   Einsatzphase fest und wird gelöscht. Die Codes „1“ und „6“ bleiben als
   Speicherwerte stehen; das Audit-Log zeigt sie als „Einsatzbereit“ und
   „Außer Dienst“.
2. Lesebestätigungen von Dienstanweisungen: IP-Adresse und Browser werden
   geleert (seit 0.26.1 nicht mehr erfasst).
3. Bemerkungen von Desinfektionsprotokollen, die vor dem Einspielen von
   Migration 0067 (0.26.1) begonnen wurden: Das Feld hieß bis dahin
   „Bemerkungen / Transportgrund“; die Bemerkungen werden geleert.

Nicht dieser Befehl, sondern Migration 0069 stellt den Fahrzeugzustand der
Fahrzeuge und die früheren Desinfektionsarten um (verlustfrei, je Art eine
Stufe); das läuft mit jedem Update automatisch.

Ablauf (mit Eigentümerrechten der Datenbank, wie der Dienst `migrate`):

```bash
# 1. Trockenlauf: zählt je Wache, ändert nichts
docker compose run --rm migrate python manage.py cleanup_legacy_data

# 2. Ausführen; BENUTZERNAME ist ein Superuser oder Master-Admin
docker compose run --rm migrate python manage.py cleanup_legacy_data --apply --user BENUTZERNAME
```

- Die App-Rolle darf Audit-Einträge weder ändern noch löschen (REVOKE). Mit
  `docker compose exec web …` bricht der Befehl deshalb vor jeder Änderung ab
  und nennt den richtigen Aufruf.
- Ein Superuser bereinigt alle Wachen, ein Master-Admin nur die Wachen, in
  denen er Admin ist; die übrigen erscheinen als „übersprungen“. Mit
  `--station KÜRZEL` nur eine Wache. Demo-Wachen je Besuch bleiben außen vor.
- Alles läuft in einer Transaktion. Je Wache entsteht ein Audit-Eintrag
  „Altdaten einmalig bereinigt“ mit der Zahl je Schritt, der ausführenden
  Person und der Zeit. Ein zweiter Lauf ändert nichts und schreibt keinen
  weiteren Eintrag.
- **Backups behalten den alten Stand bis zu ihrem Ablauf:** der lokale Ring
  (`BACKUP_RETENTION_DAYS`), die Kopien unter `./backups/` aus `staffeta
  update` und Offsite-Kopien. Wer ein älteres Backup zurückspielt, führt den
  Befehl danach erneut aus; die Umstellung aus Migration 0069 läuft beim
  Zurückspielen über `migrate` von selbst wieder.

## Datenbank-Passwortrotation

App-, Feed-, Backup- und Push-Rollenpasswörter rotieren (Owner-Passwort bleibt
unangetastet):

```bash
./scripts/rotate-db-passwords.sh                                  # im Repository-Checkout
WACHBUCH_DIR=/opt/wachbuch sh rotate-db-passwords.sh              # bei install.sh-Installationen
```

Das Skript setzt neue Zufallswerte in PostgreSQL und `.env`, erstellt `web`,
`notify-worker`, `housekeeping`, `feed-worker`, `backup` und `push-worker` neu
und wartet, bis sie laufen. Anschließend
`./staffeta status` prüfen. Das Owner-Passwort (`POSTGRES_PASSWORD`) nur mit
Dump/Restore und Neuinitialisierung rotieren.

Ältere Volumes ohne Rolle `rwsth_push` ergänzt `grant_database_access` beim nächsten
Start (`migrate`) automatisch. Wurde die Rolle früher mit dem alten Standardpasswort
`disabled` angelegt und `.env` enthält jetzt ein anderes `PUSH_DB_PASSWORD`, meldet
der `push-worker` Anmeldefehler; die Rotation oben gleicht Datenbank und `.env` an.

## Datenbank-Tuning

`config/postgresql.conf` (im db-Image) ist für 1–2 GB RAM ausgelegt:
`shared_buffers=128MB`, `max_connections=50`, `maintenance_work_mem=64MB`, dazu
`shm_size: 256mb` für den Container. Auf größeren Servern in `.env` anheben, ohne
eigene Datei:

```dotenv
POSTGRES_SHARED_BUFFERS=1GB          # ca. 25 % des RAM
POSTGRES_EFFECTIVE_CACHE_SIZE=3GB    # ca. 50-75 % des RAM
POSTGRES_WORK_MEM=8MB
POSTGRES_MAINTENANCE_WORK_MEM=256MB
POSTGRES_MAX_CONNECTIONS=100         # > GUNICORN_WORKERS x GUNICORN_THREADS + 10
POSTGRES_SHM_SIZE=1gb                # mindestens shared_buffers
```

Danach `./staffeta start` (der db-Container wird neu erstellt) und mit
`docker compose exec db psql -U rwsth_owner -d rwsth -c 'SHOW shared_buffers'`
prüfen. Für weitere Parameter eine eigene Konfigurationsdatei per
`compose.override.yml` einhängen:

```yaml
services:
  db:
    volumes:
      - ./postgresql.conf:/etc/postgresql/postgresql.conf:ro
```

Werte aus `.env` (`-c` auf der Kommandozeile) haben Vorrang vor der Datei.

## Krypto-Schlüsselrotation (TOTP-Secrets)

Die TOTP-Geheimnisse liegen AES-256-GCM-verschluesselt in der Datenbank. Der
Master-Key stammt Vorgabe aus `HKDF(SECRET_KEY)`. Da eine `SECRET_KEY`-Rotation
damit alle Umschläge unlesbar machen würde, kann der Master-Key unabhängig
von `SECRET_KEY` konfiguriert und rotiert werden:

- `CRYPTO_MASTER_KEY` – 32 Byte hex-codiert (z. B. `openssl rand -hex 32`).
  Wenn gesetzt, ersetzt er die `HKDF(SECRET_KEY)`-Ableitung. Wenn nicht gesetzt,
  gilt das alte Verfahren (Rueckwaertskompatibilitaet).
- `CRYPTO_PREVIOUS_MASTER_KEY` – optionaler Fallback-Schlüssel, der während
  eines Rotationsfensters **zusätzlich** zum Entschlüsseln akzeptiert wird.
  Er erlaubt das Betreiben der App mit dem neuen Key, während noch alte
  Umschläge in der Datenbank stehen.

### Rotationsablauf

```bash
# 0. Backup erstellen und App weiterhin mit dem ALTEN Key betreiben.

# 1. Den aktuell aktiven Master-Key als Hex anzeigen (fuer den Fallback):
docker compose exec -T web python manage.py rotate_crypto_key --show-current-key
#   -> <alter-key-hex>

# 2. Neuen Key erzeugen:
NEW_KEY=$(openssl rand -hex 32)

# 3. In .env eintragen (app danach neu starten):
#    CRYPTO_MASTER_KEY=$NEW_KEY
#    CRYPTO_PREVIOUS_MASTER_KEY=<alter-key-hex aus Schritt 1>

# 4. App neu starten, dann Re-Verschluesselung testen und ausfuehren:
docker compose up -d web
docker compose exec -T web python manage.py rotate_crypto_key --dry-run
docker compose exec -T web python manage.py rotate_crypto_key

# 5. Nach erfolgreicher Rotation CRYPTO_PREVIOUS_MASTER_KEY aus .env entfernen
#    und erneut neu starten. Healthcheck und TOTP-Anmeldung verifizieren.
```

`--dry-run` ändert nichts, zählt aber wie viele Datensätze neu
verschlüsselt würden. Während des Rotationsfensters (Schritt 3–4) kann die
App sowohl alte als auch neue Umschläge lesen, sodass TOTP-Anmeldungen nicht
ausfallen. Erst nach Entfernen von `CRYPTO_PREVIOUS_MASTER_KEY` (Schritt 5)
akzeptiert das System ausschließlich den neuen Key.

## Versionierung und Updates

Canonical Version steht in `core/version.py` und kann mit `APP_VERSION` in `.env`
überschrieben werden. Die Version erscheint im Footer und unter `/healthz/`.
`WACHBUCH_VERSION` in `.env` wählt die Image-Version
(`ghcr.io/katschko-it/rettungswache-wachbuch[-backup|-db]:X.Y.Z`).

### Update einer Installation

```bash
./staffeta update            # neueste Veröffentlichung
./staffeta update 0.29.0     # bestimmte Version mit signierten Images
```

**Befehlsname:** Die Verwaltung heißt `staffeta`. Die Datei im
Installationsordner heißt weiter `wachbuch` – unter diesem Namen wird sie
aktualisiert und von den Zeitplänen des Auto-Updates aufgerufen – und
`staffeta` ist ein Link darauf. Beide Namen sind gleichwertig. Installationen
bis 0.28.1 kennen nur `./wachbuch`; nach dem Update legt der erste Aufruf den
Link an.

`update` lädt `compose.yml`, Caddyfile und `wachbuch` passend zur Version,
setzt `WACHBUCH_VERSION`, zieht die Images und prüft ihre Signaturen,
während die Anwendung weiterläuft.
Erst dann hält es Anwendung und Worker an, erstellt das Backup und startet mit
`up -d --wait` neu; nach dem Backup schreibt niemand mehr, was ein Rollback
verwerfen müsste. Migrationen laufen dabei automatisch im Dienst `migrate`.
Lassen sich die Images nicht laden oder scheitert das Backup (auch die Kopie
nach `./backups/`), gehen Dateien und Version zurück und der bisherige Stand
läuft weiter; startet die neue Fassung nicht, folgt derselbe Rollback wie beim
Auto-Update (Schritt 5 unten). Nach einem erfolgreichen Update entfernt
`update` ältere Images des Wachbuchs (nur die mit dem Label
`org.opencontainers.image.source` dieses Repositorys) und startet Caddy neu,
wenn sich das Caddyfile geändert hat (Caddy liest es nur beim Start).

Die öffentliche Demo (`DEMO_SANDBOX=true`) nimmt nur feste Versionen ab
0.26.0 an; ältere Versionen kennen keine Demo-Wache je Besuch.

### Automatische Updates

```bash
./staffeta auto-update an                     # sicherheit, täglich 03:30
./staffeta auto-update an alle --zeit 04:15   # auch neue Versionen (gleiche Hauptversion)
./staffeta auto-update status                 # Einstellung und letzte Läufe
./staffeta auto-update aus
```

| Modus | Was passiert |
| --- | --- |
| `sicherheit` | bleibt bei `WACHBUCH_VERSION`, lädt die wöchentlich neu gebauten Images (Debian-/Alpine-Sicherheitsupdates). Neu gebaut werden nur die beiden neuesten Minor-Versionen; für Server im Internet deshalb `alle` |
| `alle` | wie `sicherheit`, zusätzlich neue Versionen derselben Hauptversion (z. B. 0.25 → 0.26, nie 0 → 1) |

Ablauf jedes Laufs (Protokoll: `logs/auto-update.log`):

1. Sperre gegen parallele Läufe; Entwicklungsinstallationen (`--build`,
   `WACHBUCH_SOURCE`) werden übersprungen.
2. Laufende Images unter `…-wb-rollback` sichern, dann `pull` und
   [Signaturprüfung](#images-prüfen-signatur-herkunft-sbom).
3. Nichts Neues und alle Container auf dem aktuellen Stand → Ende ohne Neustart.
4. Sonst Anwendung und Worker anhalten, Backup, dann `up --wait`. Scheitert
   das Backup oder seine Kopie nach `./backups/`, ist der Lauf ohne Änderung
   abgebrochen und die Anwendung läuft wieder.
5. Startet die neue Fassung nicht, werden Images, `compose.yml`
   (bei `--build` auch `compose.build.yml`), Caddyfile, `wachbuch` und
   `WACHBUCH_VERSION` zurückgesetzt und die vorherige Fassung gestartet.
   Django schreibt jede Migration einzeln fest: Hat die neue Version schon
   Migrationen eingespielt (Zahl der Zeilen in `django_migrations` vor und
   nach dem Start), werden vorher Anwendung und Worker angehalten und die
   Datenbank aus genau dem Backup von Schritt 4 zurückgesetzt (nie aus einer
   anderen Datei in `./backups/`) – alter Code läuft nie auf einem neueren
   Datenbankstand. Was die neue Version bis dahin geschrieben hat, sichert
   der Rollback vorher in ein eigenes Backup; das Protokoll nennt die Datei
   (einspielbar nur mit der neuen Version). Gelingt das Zurücksetzen nicht,
   bleibt die neue Version eingestellt und wird erneut gestartet; das
   Protokoll nennt die nächsten Schritte. Lassen sich Dateien oder `.env`
   nicht zurückschreiben (volle Platte), startet nichts; die Kopien bleiben
   unter `logs/rollback/`, `.env` wird nie halb geschrieben.
6. Nach Erfolg: Caddy neu starten, falls sich das Caddyfile geändert hat
   (auch nach einem Update mit einer älteren CLI), ältere eigene Images und alte
   Dumps unter `./backups/` entfernen.

Zeitplan: als root mit systemd ein Timer `wachbuch-auto-update-<id>.timer`
(`Persistent=true` holt verpasste Läufe nach), sonst ein crontab-Eintrag des
aufrufenden Nutzers. Unter macOS braucht cron Zugriff auf Docker
(Docker Desktop/Colima müssen laufen).

Neu gebaut werden die Images vom Workflow `refresh-images.yml` (montags
02:17 UTC): aktuelles Release ohne Cache, Sicherheitsscan (HIGH/CRITICAL mit
verfügbarem Fix) und Starttest als Sperre, erst dann Veröffentlichung für
amd64 und arm64. Scheitert etwas, bleiben die bisherigen Images und es entsteht
ein Issue.

### Eigener Image-Spiegel

Für einen Spiegel im Wachen-Netz in `.env`
`WACHBUCH_REGISTRY=registry.wache.lan:5000/katschko-it` setzen.
Alle drei Images mit `cosign copy` samt Original-Signaturen übertragen.
Ein einfaches `docker pull` und `docker push` lässt die Signaturen zurück.
Der Prüfcontainer braucht Lesezugriff auf den Spiegel. Er übernimmt keine
Anmeldedaten vom Host. Der Spiegel allein ermöglicht keinen Offline-Betrieb
der Updates, da auch das cosign-Image und die Sigstore-Vertrauensdaten
verfügbar sein müssen.

### Images prüfen (Signatur, Herkunft, SBOM)

Seit 0.29 signiert die Veröffentlichung jedes Image (App, Backup, db) ohne
Schlüsseldatei mit [cosign](https://docs.sigstore.dev/) über die GitHub-Anmeldung
des Workflows, legt eine Build-Provenance als GitHub-Attestation an und hängt
SBOM (SPDX) und SLSA-Provenance von BuildKit an den Image-Index. Das gilt für
`publish-image.yml` und für den wöchentlichen Neubau `refresh-images.yml`; der
Workflow prüft die Signatur direkt nach dem Signieren selbst. Images bis 0.28.2
sind erst ab ihrem nächsten wöchentlichen Neubau signiert.

`staffeta update` und beide Modi von `auto-update` prüfen nach dem Pull
für App, Backup und db jeweils den lokal ermittelten RepoDigest. Docker
startet dafür das per Digest festgelegte cosign-Image. Auf dem Host ist
keine cosign-Installation nötig. Fehlt eine passende Signatur oder scheitert
die Prüfung, bricht das Update vor der ersten Verwendung der Images mit
Fehlercode ab. Die bisherigen Container laufen weiter. Das Skript setzt
Tags, Dateien und Version zurück. Beim Auto-Update steht der Grund in
`logs/auto-update.log`.

Die Prüfung greift, sobald das installierte Skript sie enthält. Beim ersten
Wechsel von einem älteren Skript prüft man die Images noch von Hand.
Die Signaturen decken die Images ab. Das separat geladene Skript, die
Compose-Datei und das Caddyfile müssen aus einer vertrauenswürdigen Quelle
stammen.

Lokale Builds aus dem Quellcode (`--build`, etwa auf dem Raspberry Pi) und
Images ohne RepoDigest überspringt das Skript mit einem Hinweis. Ein Fehler
bei `docker image inspect` bricht das Update ab. Für eigene unsignierte
Images in einer Registry lässt sich die Prüfung für einen einzelnen Lauf
mit `STAFFETA_SIGNATUR_PRUEFEN=aus ./staffeta update` abschalten.
In `.env` gilt `STAFFETA_SIGNATUR_PRUEFEN=aus` dauerhaft, auch für nächtliche
Updates. Dann entfällt die Herkunftsprüfung für alle drei Images.

Für die manuelle Prüfung auf der Wache oder vor dem Spiegeln die folgenden
Befehle auch für die Namen mit `-backup` und `-db` ausführen.

```bash
IMAGE=ghcr.io/katschko-it/rettungswache-wachbuch:0.29.0
docker pull "$IMAGE"
DIGEST=$(docker image inspect --format '{{index .RepoDigests 0}}' "$IMAGE")

# Signatur: muss aus einem Workflow dieses Repositorys stammen
cosign verify "$DIGEST" \
  --certificate-identity-regexp '^https://github\.com/Katschko-IT/Rettungswache-Wachbuch/\.github/workflows/(publish-image|refresh-images)\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

# Herkunft: welcher Commit, welcher Workflow
gh attestation verify "oci://$IMAGE" --owner Katschko-IT

# Softwareliste (SBOM) und BuildKit-Provenance lesen
docker buildx imagetools inspect "$IMAGE" --format '{{ json .SBOM }}'
docker buildx imagetools inspect "$IMAGE" --format '{{ json .Provenance }}'
```

### Release vorbereiten

1. SemVer in `core/version.py` setzen und `CHANGELOG.md` aktualisieren.
2. Migrationshinweise und Breaking Changes dokumentieren.
3. Backup und Restore-Test ausführen.
4. Abhängigkeiten und Image-Digests kontrolliert aktualisieren.
5. Lokal bauen: `docker compose -f docker-compose.yml -f compose.build.yml build --no-cache`.
6. Images auf HIGH/CRITICAL-Schwachstellen scannen.
7. Tests ausführen (CI: SQLite und PostgreSQL inkl. Update-Probe vom letzten
   Release) und den Stack mit `up -d --wait` starten.
8. Healthcheck inkl. Versionsfeld, Anmeldung, Rollen, Tagesaufgaben und optionale
   Feeds prüfen.
9. Tag `vX.Y.Z` pushen: `publish-image.yml` prüft Tag, `core/version.py` und
   CHANGELOG, baut App-, Backup- und db-Image für amd64/arm64, taggt `X.Y.Z`,
   `X.Y` und `latest` und legt erst danach das GitHub-Release an. Ablauf im
   Einzelnen: [`RELEASE-0.26.0.md`](RELEASE-0.26.0.md).
10. Service-Worker-Caches leeren bzw. einmal ab-/anmelden, falls Shell-Assets
    geändert wurden.

### PostgreSQL-Hauptversion wechseln

**Stand:** Das Wachbuch läuft mit PostgreSQL 17 (gepflegt bis November 2029).
Der Weg auf eine neue Hauptversion ist in `staffeta update` eingebaut, aber
noch keine Version schaltet um. Voraussetzungen dafür stehen am Ende dieses
Abschnitts.

Eine neue PostgreSQL-Hauptversion (17 → 18) ist kein Image-Update: PostgreSQL
startet nicht auf dem Datenverzeichnis einer anderen Hauptversion. Jede
Hauptversion bekommt deshalb ihr eigenes Volume (`postgres-data` bis 17,
`postgres18-data` ab 18), und `./staffeta update` zieht die Daten um. Es
erkennt den Wechsel selbst und meldet ihn vor dem Anhalten:

1. Images laden, Anwendung anhalten, Backup mit der bisherigen Version
   (Kopie unter `./backups/`).
2. Alle Dienste anhalten, auch die bisherige Datenbank. Ihr Volume wird ab
   hier nicht mehr angefasst.
3. Die neue Datenbank startet leer in ihrem eigenen Volume und legt die Rollen an.
4. Das Backup aus Schritt 1 wird in einer Transaktion eingespielt; danach muss
   die Zahl der Migrationen mit dem Stand vor dem Update übereinstimmen.
5. Erst dann starten `migrate` und die Anwendung.

Scheitert ein Schritt oder startet die neue Fassung nicht, gehen Dateien,
Version und Images zurück und die bisherige Datenbank startet wieder – mit dem
Stand vom Anhalten, ohne Wiederherstellung. Hatte die neue Fassung schon
geschrieben, liegt davon vorher ein Backup unter `./backups/` (einspielbar nur
mit der neuen Version). Ein erneuter Versuch überschreibt den Inhalt der
neuen, noch unbenutzten Datenbank vollständig.

Vor einem solchen Update:

- **Platz:** Die Daten liegen danach zweimal auf der Platte (altes und neues
  Volume), dazu das Backup. Prüfen mit `docker system df -v`.
- **Auszeit:** Sie dauert so lange wie Backup und Einspielen.
- **Von Hand starten:** Das nächtliche Auto-Update spielt eine Version mit
  neuer PostgreSQL-Hauptversion nicht ein. Es meldet „Übersprungen: …
  wechselt PostgreSQL von 17 auf 18“ und wartet auf `./staffeta update X.Y.Z`.

Das db-Image legt nie eine leere Datenbank neben vorhandenen Daten an
(`scripts/db-entrypoint.sh`). Wer neue Images ohne `staffeta update` startet
(`docker compose pull && up`), bekommt deshalb einen Dienst `db`, der mit
einer Erklärung im Log (`./staffeta logs db`) nicht startet, statt einer
scheinbar leeren Wache.

**Rückweg nach einem gelungenen Wechsel.** Die bisherige Datenbank bleibt in
ihrem Volume liegen, mit dem Stand vom Update. Zurück geht es nur von Hand und
nur auf diesen Stand; alles seither Geschriebene bleibt in der neuen Datenbank
zurück. Ein Backup der neuen Datenbank lässt sich in die alte Hauptversion
nicht einspielen. `./staffeta update <alte Version>` lehnt den Schritt deshalb
ab; von Hand im Installationsordner:

```bash
./staffeta backup                    # Stand der neuen Datenbank sichern
./staffeta stop
docker compose rm -f db
V=X.Y.Z                              # Version vor dem Wechsel
B=https://raw.githubusercontent.com/Katschko-IT/Rettungswache-Wachbuch/v$V
curl -fsSL -o compose.yml "$B/docker-compose.yml"
curl -fsSL -o deploy/caddy/Caddyfile "$B/deploy/caddy/Caddyfile"
curl -fsSL -o wachbuch "$B/scripts/wachbuch" && chmod 755 wachbuch
sed -i "s/^WACHBUCH_VERSION=.*/WACHBUCH_VERSION=$V/" .env
./staffeta start
```

**Altes Volume entfernen.** Erst wenn die neue Version einige Tage läuft und
ein Backup der neuen Datenbank an einem zweiten Ort liegt:

```bash
./staffeta stop
docker compose rm -f db
docker volume ls -q | grep '_postgres-data$'       # Namen prüfen
docker volume rm <Projekt>_postgres-data
./staffeta start
```

Compose legt das Volume danach leer wieder an (wenige Kilobyte); das ist
gewollt, der Dienst `db` hängt es nur lesbar ein.

**Geprüft.** Mit Attrappen in der CI (`core/test_docker_install.py`,
Abschnitt „Wechsel der PostgreSQL-Hauptversion“; `core/test_postgres_major_upgrade.py`).
Mit echten Containern am 2. Dezember 2026 (Docker 29.5, Compose 5.1, arm64,
lokal gebaute Images, Musterdaten: 107 Tabellen, 908 Zeilen, 112 Migrationen),
Vergleich über Zeilenzahl und Prüfsumme je Tabelle:

| Lauf | Ergebnis |
|---|---|
| Update 17.12 → 18.7 | Daten in PostgreSQL 18, Prüfsummen aller Tabellen gleich |
| Update mit absichtlich defektem `migrate` | Übertragung gelingt, Start scheitert, Rollback; PostgreSQL 17 läuft mit gleichen Prüfsummen |
| zweiter Versuch nach dem Rollback | gelingt, Prüfsummen gleich |
| db-Image 18 neben Daten von 17, ohne Freigabe | startet nicht, Meldung im Log |
| Backup und Restore-Test unter 18 | erfolgreich |
| `staffeta update` zurück auf einen Stand mit 17 | abgelehnt, nichts geändert |
| Rückweg von Hand (oben, mit lokal gebauten Images statt `curl`) | PostgreSQL 17 läuft mit dem Stand vom Update |
| Update mit einem `wachbuch` ohne Umzugsschritt (0.28.1) | db-Image verweigert den Start, Rollback; es läuft wieder PostgreSQL 17 |

Nicht geprüft: große Datenbestände (Dauer, Platz), Images aus der Registry
statt lokal gebaut, die Betriebsarten `lan` und `domain`, der Raspberry Pi.

**Voraussetzungen für das Umschalten** (Entwurf: Branch
`agent/claude/postgres-18-einschalten`):

1. Eine veröffentlichte Version mit diesem `wachbuch` läuft auf allen
   Installationen. Ein Update führt das schon installierte Skript aus; ein
   Skript ohne Umzugsschritt (bis 0.28.1) kann den Wechsel nicht ausführen und
   geht nach kurzer Auszeit zurück.
2. Ein Weg für Installationen ohne `wachbuch` (Raspberry Pi,
   `docs/PI-WACHENTERMINAL.md`: `git pull` und `docker compose up --build`).
   Dort verweigert das db-Image nach dem Umschalten den Start, und einen
   Umzugsschritt gibt es noch nicht.
3. Zusammen ändern: `FROM` in `Dockerfile.backup`, das Datenvolume
   `postgres<Version>-data`, das nur lesbare Vorgänger-Volume und
   `WACHBUCH_DB_MIGRATION` im Dienst `db`; die Tests in
   `core/test_postgres_major_upgrade.py` prüfen die Zusammenstellung.
4. Den Wechsel vor dem Release noch einmal mit echten Containern durchspielen,
   mit Images aus der Registry.

### Rollback

1. Vorherige Version wieder aktivieren: `./staffeta update <alte Version>`
   (fragt nach, weil die Datenbank die neueren Migrationen behält), danach
   `./staffeta restore <Backup vor dem Update>`. Diese Reihenfolge ist wichtig:
   `restore` lässt danach `migrate` der gerade eingestellten Version laufen;
   mit der neuen Version würden die Migrationen sofort wieder eingespielt.
2. Bei scheiternder Migration nur dokumentierte Reverse-Migrationen oder
   Dump-Restore nutzen.
3. Keine Tabellen manuell „reparieren“.
4. Incident, Root Cause und erneuten Release-Versuch dokumentieren.

Bei Störungen zuerst Logs und letzten Dump sichern, dann die Ursache
reproduzierbar über Anwendung oder Migration beheben.

Siehe auch [`COMPLIANCE.md`](COMPLIANCE.md).

## Korrelations-IDs und Fehlerkanone (R-014)

Jeder Request trägt eine Korrelations-ID, die Antworten, JSON-Fehler und
Logeinträge miteinander verknüpft. Sie ist die wichtigste Information für
den Support, weil personenbezogene Daten bewusst nicht geloggt werden.

* Eingehender Header `X-Correlation-ID` wird übernommen, wenn er dem Muster
  `[A-Za-z0-9_-]{1,128}` entspricht. Andernfalls erzeugt der Server eine
  frische UUID4 (hex, 32 Zeichen).
* Die ID wird in jeder Antwort als `X-Correlation-ID` mitgesendet und auf
  `request.correlation_id` abgelegt.
* Logs (Logger `wachbuch.requests` und `wachbuch.errors`) erhalten die ID
  als strukturiertes Feld `extra={"correlation_id": ...}`. Request-Bodies,
  Formularfelder und Auth-Header werden nie geloggt.
* Fehlerseiten (HTML und JSON) zeigen die Korrelations-ID für den
  Support-Vorgang an.

### JSON-Fehlerstruktur

Alle JSON-Fehlerantworten folgen demselben Schema:

```json
{
  "ok": false,
  "error": {
    "code": "validation_error",
    "message": "Eingaben sind ungueltig.",
    "correlation_id": "8b4f1e0b..."
  },
  "fields": {"title": ["Pflichtfeld."]}
}
```

Das `fields`-Objekt ist optional und enthält Formularfehler bei
`validation_error`.

### Eindeutige Fehler-Codes

| Code | HTTP | Bedeutung |
|------|------|-----------|
| `validation_error` | 400 | Eingaben oder Formular ungueltig (auch 422 bei API). |
| `auth_required` | 401 | Anmeldung oder API-Token fehlt/ungueltig. |
| `forbidden` | 403 | Rolle oder Station erlaubt den Zugriff nicht. |
| `not_found` | 404 | Objekt, Pfad oder Modul nicht vorhanden. |
| `rate_limit` | 429 | Zu viele Anfragen (Axes, R-011). |
| `server_error` | 500 | Unerwarteter interner Fehler. |

Stabile Codes gehören zum öffentlichen API-Versprechen. Änderungen
erfordern ein neues Mapping in `core.errors.ERROR_CODES`.

### Verhalten nach Modus

* `DEBUG=true`: Django zeigt die Standard-Traceback-Seiten. Für den
  Pilotbetrieb zulässig, für Produktion aus.
* `DEBUG=false`: Eigene Templates (`templates/errors/400-500.html`) und
  kanonische JSON-Antworten werden ausgeliefert. 500-Fehler loggen den
  vollständigen Stacktrace intern, die Antwort enthält nur die
  Korrelations-ID.
