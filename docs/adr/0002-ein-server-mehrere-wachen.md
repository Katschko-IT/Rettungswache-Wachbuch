# ADR-0002: Ein Server, mehrere Wachen

- **Status:** Vorgeschlagen (Entscheidung offen – trifft der Betreiber)
- **Datum:** 18. Dezember 2026
- **Bezug:** [`ROADMAP.md`](../ROADMAP.md) (Version 0.29, Teil D; offene Entscheidung Nr. 14), [`REMEDIATION-ROADMAP-2026-08.md`](../REMEDIATION-ROADMAP-2026-08.md) (R-010, R-016, R-017, R-019), [`PUSH-RELAY.md`](../PUSH-RELAY.md)

> **Hinweis:** Diese ADR ist eine **Entscheidungsvorlage** und trifft bewusst keine Festlegung. Die Entscheidung liegt beim Betreiber (offene Entscheidung Nr. 14 in [`ROADMAP.md`](../ROADMAP.md), vor Version 1.0).

## Kontext und Ist-Stand

Heute ist Staffeta für den Betrieb **genau einer Wache je Installation** ausgelegt. Das spiegelt sich sowohl in der Bereitstellung als auch in einzelnen Modellen und Betriebsskripten wider:

### Bereitstellung und Betrieb

- **Compose-Stack je Wache:** [`docker-compose.yml`](../../docker-compose.yml) definiert einen festen Projektnamen (`name: rettungswache-wachbuch`), feste Standard-Host-Ports (`HTTP_PORT:-8090`, `HTTPS_PORT:-443`, `HTTP_REDIRECT_PORT:-80`) und acht dauerhaft laufende Standarddienste (`db`, `redis`, `web`, `feed-worker`, `notify-worker`, `push-worker`, `housekeeping`, `backup`) plus die einmalig laufenden Dienste `migrate` und `backup-init`. Optionale Profile ergänzen `caddy` (`https`), `restore-test` (`ops`), `demo-cleaner` (`demo`) und bislang `signal` (`signal`, entfällt laut Roadmap 0.29 Teil A).
- **Verwaltungsskript:** [`scripts/wachbuch`](../../scripts/wachbuch) (auch über den Link `staffeta`) verwaltet genau einen Installationsordner mit eigener `compose.yml`, `.env` und `./backups` (`status`, `logs`, `backup`, `restore`, `update`, `auto-update`).
- **Gemeinsame Geheimnisse je Installation:** Eine `.env` enthält `DJANGO_SECRET_KEY`, `CRYPTO_MASTER_KEY`, `PUSH_RELAY_TOKEN`, Datenbankpasswörter sowie optionale SMTP- und VAPID-Schlüssel ([`docker-compose.yml`](../../docker-compose.yml), [`core/management/commands/rotate_crypto_key.py`](../../core/management/commands/rotate_crypto_key.py)).

### Datenmodell und Wachenbindung

- **Wache und Mitgliedschaft:** [`core/models.py`](../../core/models.py) führt `Station` und `Membership` mit zwei Eindeutigkeitsbedingungen:
  - `unique_station_membership`: je Benutzerkonto und Wache genau ein Eintrag (`fields=["user", "station"]`).
  - `unique_active_membership`: je Benutzerkonto höchstens **eine aktive** Mitgliedschaft über alle Wachen (`UniqueConstraint(fields=["user"], condition=Q(is_active=True))`).
- **Bindung im Anwendungscode:** [`core/access.py`](../../core/access.py) löst die Mitgliedschaft über `get_membership(user)` (`.first()` ohne Wachenauswahl) auf und setzt sie über `membership_required` an `request.membership`. Modulschalter prüft `station_module_required`. Registrierungs- und Zuordnungslisten (`pending_registrations_for_station`, `users_awaiting_station_access`) filtern explizit auf die eigene Wache. Die nicht verhandelbare Invariante steht in [`AGENTS.md`](../../AGENTS.md) § 4.
- **Installationsweite Singletons (`pk=1`):** Mehrere Modelle setzen im Code und im Docstring ausdrücklich „Eine Installation ist genau eine Wache“ voraus:
  - `SiteProfile` ([`core/site_profile.py`](../../core/site_profile.py)): Impressum (§ 5 DDG), Datenschutz-Kontakt (Art. 13 DSGVO), `hosting_provider`, `supervisory_authority` und `mfa_required`.
  - `InstallationSetup` ([`core/models.py`](../../core/models.py), [`core/setup_wizard.py`](../../core/setup_wizard.py)): Einrichtungszustand mit genau einer `station`; wird auch von [`core/feedback.py`](../../core/feedback.py) zur Zuordnung von Rückmeldungen genutzt.
  - `IntegrationConfig` ([`core/integration_models.py`](../../core/integration_models.py)): SMTP-Einstellungen, `health_alert_email` und bislang `signal_number`.
  - *Bereits wachenbezogen:* `DataProtectionOfficer` ([`core/privacy_models.py`](../../core/privacy_models.py)) besitzt bereits einen Fremdschlüssel auf `Station`.
- **Datenbankrechte ohne Row-Level-Security:** [`core/management/commands/grant_database_access.py`](../../core/management/commands/grant_database_access.py) vergibt getrennte Datenbankrollen (`rwsth_app`, `rwsth_feed`, `rwsth_backup`, `rwsth_push`) und sperrt `UPDATE`/`DELETE` auf 16 append-only Tabellen für `rwsth_app` (`REVOKE UPDATE, DELETE`). Die Backup-Rolle besitzt `pg_read_all_data` über die gesamte Datenbank. Eine Mandantentrennung auf Datenbankebene (PostgreSQL Row-Level-Security) existiert nicht.

### Nachweis der Isolation

- **Umfassender Routentest vorhanden:** [`core/test_station_isolation.py`](../../core/test_station_isolation.py) sammelt alle URL-Routen rekursiv über `get_resolver()` ein und klassifiziert 301 Einträge disjunkt:
  - `WEB_OBJECT_ROUTES`: 88
  - `API_OBJECT_ROUTES`: 23
  - `WEB_LIST_ROUTES`: 53
  - `API_LIST_ROUTES`: 20
  - `AUSNAHMEN`: 117 (begründete öffentliche, persönliche, Token- oder wachenlokale Routen)
- Neue Routen lassen `test_all_routes_classified_and_disjoint` sofort fehlschlagen, bis sie geprüft oder begründet ausgenommen werden. Für Objektrouten prüft der Test mit zwei Wachen (A und B) Abweisung (`302`/`403`/`404`) sowie unveränderten Datenbankstand in Wache B; für Listen-, Druck- und Exportrouten prüft er auf Abwesenheit von Kanarienzeichen der Wache B. Zusätzlich sind der Django-Admin für Wachen-Admins und das Kalender-Abo-Token getrennt getestet.
- **Grenze des Tests:** Der Test prüft die *Anwendungsschicht* auf Basis von `request.membership.station`. Er ersetzt weder eine Datenbank-Isolation gegen Programmierfehler (z. B. vergessenes `.filter(station=...)` in Roh-SQL oder neuen Hintergrund-Jobs) noch einen Betriebstest mit paralleler Last.

### Vorhandene Befehle für Backup, Restore, Export und Löschung

| Aufgabe | Vorhandener Stand | Bezug je Wache? |
| --- | --- | --- |
| Backup | [`scripts/wachbuch`](../../scripts/wachbuch) (`cmd_backup`), [`scripts/backup-loop.sh`](../../scripts/backup-loop.sh): `pg_dump --format custom --no-owner --no-acl` | **Nein** – sichert immer die gesamte Datenbank. |
| Restore / Test | [`scripts/wachbuch`](../../scripts/wachbuch) (`cmd_restore` mit `DROP SCHEMA public CASCADE`), [`scripts/restore-test.sh`](../../scripts/restore-test.sh) (`rwsth_restore_test`) | **Nein** – ersetzt bzw. prüft immer die gesamte Datenbank. |
| Datenkatalog | [`core/management/commands/data_catalog.py`](../../core/management/commands/data_catalog.py) (`--station <kurzname>`) | **Ja** (nur Metadaten, kein Inhalts-Export). |
| Fachliche Exporte | Einzelne CSV-Exporte in [`core/urls.py`](../../core/urls.py): `warehouse_export_fefo`, `fleet_export_csv`, `sop_export_audit`, `coffee_export`, `checklist_runs_export` | **Ja** je Bereich, aber **kein** vollständiger Gesamtexport je Wache. |
| Aufbewahrung / Löschung | [`core/management/commands/apply_retention.py`](../../core/management/commands/apply_retention.py) ([`core/services.py`](../../core/services.py): `apply_retention`) und [`core/management/commands/housekeeping.py`](../../core/management/commands/housekeeping.py) | **Nein** – löscht global nach Frist über alle Wachen; `RETENTION_AUDIT_DAYS` erfordert Owner-Rechte. |
| Vollständiges Löschen einer Wache | [`core/demo_sandbox.py`](../../core/demo_sandbox.py) (`purge_stations`) / [`purge_demo_sandboxes.py`](../../core/management/commands/purge_demo_sandboxes.py) | **Nur für Demo-Wachen** (löscht auch append-only Zeilen mit Owner-Rechten); nicht für produktive Wachen freigegeben. |

## Optionen

Zur Wahl stehen drei Betriebsmodelle für den Betrieb mehrerer Wachen auf zentraler Infrastruktur:

- **Option A:** Gemeinsame Datenbank und gemeinsame Laufzeit mit Wachenbindung in der Anwendung (Mandantenfähigkeit in einem Stack).
- **Option B:** Eine eigene Datenbank und ein eigener Compose-Stack je Wache auf demselben Server (eigenes Projekt je Wache).
- **Option C:** Mischform – getrennter Stack und eigene Datenbank je **Träger** (Verantwortlichem); mehrere Wachen desselben Trägers teilen sich dort eine Datenbank mit Wachenbindung.

### Option A: Gemeinsame Datenbank mit Wachenbindung

Eine einzige Staffeta-Installation (ein `db`-, `redis`-, `web`- und Worker-Set) verwaltet mehrere produktive Wachen als Zeilen in `core_station`.

- **Datentrennung und Restrisiko:** Logische Trennung auf Anwendungsebene über `request.membership.station`, heute belegt durch [`core/test_station_isolation.py`](../../core/test_station_isolation.py). Restrisiko bleibt **hoch gegenüber B**, weil ein einziger Fehler in einer Abfrage, einem Hintergrund-Job, einer Caching-Schlüsselbildung oder einem globalen Singleton Daten zwischen Wachen mischen kann. Zudem teilen sich alle Wachen `CRYPTO_MASTER_KEY`, `DJANGO_SECRET_KEY`, `PUSH_RELAY_TOKEN`, `SiteProfile` und `IntegrationConfig` (z. B. SMTP-Absender, `mfa_required`). PostgreSQL Row-Level-Security existiert nicht.
- **Backup, Restore, Export und Löschung je Wache:** Heute **nicht unterstützt**. `pg_dump`/`cmd_restore` erfassen immer alle Wachen; das Zurückspielen einer einzelnen Wache setzt ein neues Export-/Import-Werkzeug oder eine getrennte Wiederherstellung mit selektiver Rückführung voraus. `apply_retention` und `housekeeping` löschen global statt mit wachenbezogenen Fristen (wichtig bei unterschiedlichen Freigaben nach Entscheidung Nr. 4). Für die Löschung einer einzelnen Wache beim Ausstieg müsste ein produktiver Ablauf analog zu `purge_stations` ([`core/demo_sandbox.py`](../../core/demo_sandbox.py)) inkl. Behandlung von append-only Tabellen und Backup-Auslaufzeiten neu entworfen und abgenommen werden. Ein vollständiger Gesamtexport je Wache fehlt ebenfalls.
- **Updates und Ausfallrisiko:** Ein Update aktualisiert alle Wachen gleichzeitig – geringer Wartungsaufwand, aber ein fehlerhaftes Update oder ein DB-Ausfall trifft **alle Wachen auf einmal** (gemeinsamer Ausfallbereich). Auch Wartungsfenster und unterschiedliche Freigabezeitpunkte (z. B. Feature-Freeze einer Pilotwache) lassen sich nicht trennen.
- **Rollen über mehrere Wachen (Träger-Ansicht):** Technisch am direktesten umsetzbar, aber **nicht sofort verfügbar**: `unique_active_membership` ([`core/models.py`](../../core/models.py)) und `get_membership()` ([`core/access.py`](../../core/access.py)) lassen heute nur eine aktive Mitgliedschaft pro Konto zu. Für eine Träger-Ansicht sind außerdem ein Wachenumschalter, eine angepasste Sitzungs-/Token-Bindung und ein eigenes Security-Review nötig ([`ROADMAP.md`](../ROADMAP.md), „Später“).
- **Betrieb und Kosten:** Niedrigster Grundverbrauch an RAM, CPU und Speicherplatz (nur ein Satz der 8 Standarddienste; [`HETZNER.md`](../HETZNER.md) nennt rund 4–6 € je Monat für einen einzelnen kleinen Server als Richtwert für die Demo, reale Mehrwachen-Werte sind noch nicht gemessen). Geringster Aufwand für Zertifikate, Monitoring und `staffeta update`.
- **Auftragsverarbeitung (AVV, Verantwortlicher je Wache):** Bei rechtlich getrennten Trägern entsteht eine komplexe Konstellation: **ein** zentraler Betreiber verarbeitet Daten mehrerer Verantwortlicher in derselben Datenbank mit gemeinsamen Geheimnissen (`SiteProfile` kann heute nur einen Anbieter/Verantwortlichen abbilden). Erfordert AVV je Verantwortlichem, dokumentierte Mandantentrennung in den TOM ([`DSGVO-TOM.md`](../DSGVO-TOM.md)), VVT-Anpassung ([`VVT-TEMPLATE.md`](../VVT-TEMPLATE.md)) sowie getrennte Auskunfts-, Export- und Löschprozesse. Bei kirchlichen Trägern (KDG / DSG-EKD) können zusätzlich abweichende Aufsichtsbehörden und Prüfpflichten kollidieren ([`ROADMAP.md`](../ROADMAP.md), „Abhängigkeiten“).
- **Last (`R-019`):** Alle Wachen teilen sich `max_connections = 50`, `shared_buffers = 128MB` ([`config/postgresql.conf`](../../config/postgresql.conf)) sowie `GUNICORN_WORKERS=2`/`GUNICORN_THREADS=4` ([`docker-compose.yml`](../../docker-compose.yml)) und je einen Worker (`notify-worker`, `push-worker`, `feed-worker`, `housekeeping`). Lastspitzen einer Wache (z. B. Schichtwechsel, große CSV-Importe, E-Mail-/Push-Wellen) beeinflussen alle anderen. Ein Lasttest existiert noch nicht ([`REMEDIATION-ROADMAP-2026-08.md`](../REMEDIATION-ROADMAP-2026-08.md), R-019 `[ ]`).

### Option B: Eine Datenbank je Wache auf einem Server (Compose-Projekt je Wache)

Jede Wache erhält auf demselben Host ein eigenes Installationsverzeichnis mit eigenem Compose-Projektnamen (`COMPOSE_PROJECT_NAME` bzw. `-p`), eigener `.env`, eigenen Volumes (`postgres-data`, `backups-data`, …) und eigener Datenbank; ein gemeinsamer vorgeschalteter Reverse-Proxy verteilt den HTTPS-Verkehr nach Subdomain/Hostname.

- **Datentrennung und Restrisiko:** **Stärkste technische Trennung.** Getrennte PostgreSQL-Datenbanken, getrennte Docker-Netze (`app-db`, `worker-db`, `backup-db`), eigene Schlüssel (`DJANGO_SECRET_KEY`, `CRYPTO_MASTER_KEY`, `PUSH_RELAY_TOKEN`), eigenes `SiteProfile` und eigene `IntegrationConfig`. Ein Anwendungsfehler in einer Abfrage kann keine Daten einer anderen Wache erreichen. Verbleibendes Risiko ist der gemeinsam genutzte Host (OS-Kernel, Docker-Daemon, Root-Zugriff, gemeinsame Hardware/Platte).
- **Backup, Restore, Export und Löschung je Wache:** Funktioniert **out of the box** mit den bestehenden Werkzeugen (`scripts/wachbuch`, `scripts/backup-loop.sh`, `scripts/restore-test.sh`). Eine einzelne Wache lässt sich unabhängig sichern, verschlüsseln (eigener GPG-Empfänger möglich), zurückspielen oder per `uninstall --purge` vollständig inklusive aller append-only Zeilen löschen, ohne andere Wachen zu berühren. Für die Datenübergabe beim Ausstieg bleibt ein Gesamtexport zusätzlich zur Sicherung wünschenswert (nicht zwingend blockierend, da ein eigener DB-Dump existiert).
- **Updates und Ausfallrisiko:** Gestaffelte Updates und gezielte Rollbacks je Wache sind möglich (z. B. Pilotwache vor den übrigen oder eingefrorener Stand während eines Feature-Freeze). Ein Anwendungs- oder DB-Fehler trifft nur die betroffene Wache; ein Host-, Kernel- oder Speicher-Ausfall trifft weiterhin alle Stacks auf demselben Server.
- **Rollen über mehrere Wachen (Träger-Ansicht):** Nicht direkt möglich, weil Konten (`auth_user`) und Datenbanken getrennt sind. Eine trägerübergreifende Sicht oder einheitliche Anmeldung erforderte perspektivisch föderierte Anmeldung (z. B. OpenID Connect / SSO, [`ROADMAP.md`](../ROADMAP.md) „Später“) und eine eigene Lese-/Aggregationsschicht ohne Durchgriff auf andere Datenbanken.
- **Betrieb und Kosten:** Deutlich höherer **Grundverbrauch** je Wache: jeder Stack startet aktuell 8 dauerhafte Dienste (`db`, `redis`, `web`, `feed-worker`, `notify-worker`, `push-worker`, `housekeeping`, `backup`). Die Standardwerte von [`config/postgresql.conf`](../../config/postgresql.conf) sind zwar klein (z. B. `shared_buffers = 128MB`), dennoch summieren sich PostgreSQL-, Python-/Gunicorn- und Worker-Prozesse sowie Container-RAM je Wache (konkrete Messwerte stehen noch aus, R-019). Der Verwaltungsaufwand (N `.env`-Dateien, N Update-Läufe, N Backup-Ziele, N Gesundheitsprüfungen) wächst linear mit der Wachenzahl und braucht Automatisierung (Skripting/Ansible) sowie ein angepasstes `wachwerk-health`.
- **Auftragsverarbeitung (AVV, Verantwortlicher je Wache):** Klarste Abgrenzung unter den drei Optionen. Jede Wache entspricht exakt dem heutigen `SiteProfile`-Modell (ein Verantwortlicher, eine Aufsichtsbehörde, eigene externe Anbindungen und eigene Löschfristen). AVV mit dem Server-Betreiber und ggf. dem Hoster lässt sich sauber je Wache bzw. Träger abschließen; unterschiedliche Datenschutzregime (DSGVO/LDSG vs. KDG/DSG-EKD) beeinflussen sich technisch nicht.
- **Last (`R-019`):** Lastspitzen sind auf Datenbank-, Redis- und Gunicorn-Ebene natürlich begrenzt (jede Wache hat eigene Verbindungsgrenzen und Worker). Konkurrenz entsteht nur noch auf Host-Ebene (CPU, RAM, Disk-I/O, insbesondere wenn viele tägliche `pg_dump`-Läufe oder Updates gleichzeitig laufen).

### Option C: Mischform (Stack und Datenbank je Träger; mehrere Wachen innerhalb eines Trägers)

Rechtlich getrennte **Träger** erhalten jeweils einen eigenen Compose-Stack und eine eigene Datenbank (wie Option B). Mehrere Wachen **desselben** Trägers (z. B. Rettungswache Nord/Süd/Ost eines Trägers) laufen gemeinsam in dessen Datenbank mit Wachenbindung (wie Option A).

*(Hinweis: Eine technisch andere Mischform – ein gemeinsamer PostgreSQL-Cluster mit je eigener Datenbank pro Wache, aber eigenen `web`/Worker-Containern – spart primär DB-Prozesse, entfernt aber die Host-/Cluster-Grenze bei DB-Upgrades und erfordert Umbauten an `scripts/wachbuch` und `grant_database_access.py`. Sie wird hier nicht weiter vertieft, bleibt aber als Variante denkbar.)*

- **Datentrennung und Restrisiko:** Starke physische Trennung **zwischen** verschiedenen Verantwortlichen/Trägern; logische Trennung **innerhalb** eines Trägers über `request.membership.station` und [`core/test_station_isolation.py`](../../core/test_station_isolation.py). Ein Anwendungsfehler kann im schlechtesten Fall Wachen desselben Trägers berühren, nicht aber fremde Träger.
- **Backup, Restore, Export und Löschung je Wache:** Je **Träger** vollständig über `scripts/wachbuch` abgedeckt (eigene Dumps, eigene Verschlüsselung, eigener Restore, eigenes `uninstall --purge`). Je **einzelner Wache** innerhalb eines Trägers gelten dieselben Lücken wie in Option A (kein selektives Restore, kein Einzel-Retention-Lauf, kein produktives Einzel-Löschen ohne Erweiterung).
- **Updates und Ausfallrisiko:** Gestaffelte Updates und Rollbacks je Träger möglich; innerhalb eines Trägers werden alle Wachen gemeinsam aktualisiert. Ein DB-Fehler oder Ausfall bleibt auf den betroffenen Träger begrenzt.
- **Rollen über mehrere Wachen (Träger-Ansicht):** Genau dort sinnvoll, wo sie fachlich gewünscht ist – **innerhalb eines Trägers**. Erfordert wie Option A die Ablösung von `unique_active_membership`, einen Wachenumschalter und ein eigenes Security-Review. Trägerübergreifende Rollen bleiben bewusst ausgeschlossen.
- **Betrieb und Kosten:** Günstiger als Option B, sobald Träger mehrere Wachen betreiben; teurer als Option A bei vielen kleinen Einzelträgern. Verwaltungsaufwand skaliert mit der Zahl der **Träger**, nicht mit der Zahl der Wachen.
- **Auftragsverarbeitung (AVV, Verantwortlicher je Wache):** Passt am besten zur Realität „ein Verantwortlicher / eine Aufsichtsbehörde je Träger“. `SiteProfile` und `IntegrationConfig` bilden den Träger ab; AVV, Löschfristen und Mitbestimmung (Betriebsrat, Personalrat oder MAV) gelten je Träger-Stack einheitlich, ohne fremde Träger zu berühren.
- **Last (`R-019`):** Ressourcen- und Verbindungsgrenzen lassen sich je Träger bemessen; Lastspitzen eines Trägers belasten andere Träger nur über den gemeinsamen Host. Innerhalb größerer Träger bleiben die Anforderungen aus Option A (Worker-Durchsatz, DB-Tuning, Lasttest R-019).

## Vergleichsübersicht

| Kriterium | (A) Gemeinsame DB | (B) Eigener Stack & DB je Wache | (C) Mischform (je Träger) |
| --- | --- | --- | --- |
| Datentrennung | Logisch (Anwendung); kein RLS | Physisch je Wache (eigene DB, eigene Keys) | Physisch je Träger, logisch im Träger |
| Restrisiko bei Bug in Query/Cache | Alle Wachen betroffen | Auf eine Wache begrenzt | Auf einen Träger begrenzt |
| Backup/Restore je Wache | Heute **nein** (Umbau nötig) | **Ja** (mit bestehenden Skripten) | Je Träger **ja**, je Einzelwache **nein** |
| Löschung/Retention je Wache | Heute **nein** (global) | **Ja** (`uninstall --purge`, eigene Fristen) | Je Träger **ja**, je Einzelwache **nein** |
| Updates & Ausfallbereich | Alle Wachen gleichzeitig | Gestaffelt je Wache | Gestaffelt je Träger |
| Träger-Ansicht (Mehrwachen-Rollen) | Möglich nach Umbau + Review | Nur über SSO/Föderation | Im Träger möglich nach Umbau + Review |
| RAM/CPU & Betriebsaufwand | Am niedrigsten | Hoch (8 Dienste je Wache), skaliert linear | Mittel (skaliert mit Trägerzahl) |
| AVV / Verantwortlicher | Komplex (mehrere Verantwortliche in 1 DB) | Sauber (1 Verantwortlicher je Stack) | Sauber (1 Verantwortlicher je Träger-Stack) |
| Anpassungsaufwand im Code | Hoch (Singletons, Backup, Retention, Export) | Niedrig (Multi-Projekt/Proxy/Monitoring) | Mittel (beide Teile, kleinerer Scope) |

## Was in jedem Fall vorher nötig ist (Checkliste)

Unabhängig von der gewählten Option müssen folgende Punkte geklärt bzw. umgesetzt sein, bevor mehrere produktive Wachen auf einem zentralen Server betrieben werden:

- [ ] **Last- und Resilienztest (`R-019`):** Messungen für RAM-/CPU-Bedarf, PostgreSQL-Verbindungen (`max_connections`), Worker-Durchsatz, große Teams, Chat-/Audit-Wachstum und parallele Fachmutationen ([`REMEDIATION-ROADMAP-2026-08.md`](../REMEDIATION-ROADMAP-2026-08.md)).
- [ ] **Externer Pentest (`R-015`):** Pflicht vor jeder Erreichbarkeit aus dem Internet ([`ROADMAP.md`](../ROADMAP.md), 1.0).
- [ ] **Monitoring und Incident-Runbook (`R-016`):** Überwachung über mehr als eine Instanz bzw. mehr als eine Wache (inkl. Queue-Alter, Backup-Alter, Zertifikate, Speicher, ungewöhnliche Auth-Fehler) und geübter Störungsablauf.
- [ ] **Verschlüsseltes Offsite-Backup und Restore-Nachweis (`R-017`):** Dokumentierte RPO/RTO-Werte und regelmäßige, belegte Wiederherstellungsproben.
- [x] **Signierte Updates (`0.29 Teil C`):** `staffeta update` und `auto-update` prüfen seit #217 die cosign-Signatur der Images vor dem Umschalten (`check_update_signatures` in [`scripts/wachbuch`](../../scripts/wachbuch)).
- [ ] **Rechts- und Vertragsrahmen:** Geklärte Betreiberrolle, AVV-Muster (ggf. mit Hoster als Unterauftragsverarbeiter), VVT ([`VVT-TEMPLATE.md`](../VVT-TEMPLATE.md)), TOM ([`DSGVO-TOM.md`](../DSGVO-TOM.md)) und Zuständigkeiten bei Sicherheitsvorfällen; Berücksichtigung kirchlicher Träger (KDG / DSG-EKD).
- [ ] **Zusätzlich bei Option A (oder C für mehrere Wachen eines Trägers):**
  - [ ] Entkopplung der `pk=1`-Singletons (`SiteProfile`, `InstallationSetup`, `IntegrationConfig`, Zuordnung von `Feedback` in [`core/feedback.py`](../../core/feedback.py)).
  - [ ] Wachenbezogene Konzepte und Befehle für `apply_retention`, `housekeeping`, vollständigen Datenexport und produktives Löschen einer einzelnen Wache (inkl. append-only Tabellen und Backup-Fristen).
  - [ ] Sicherheitsbewertung gemeinsamer Geheimnisse (`CRYPTO_MASTER_KEY`, `PUSH_RELAY_TOKEN`, `DJANGO_SECRET_KEY`) und Entscheidung über PostgreSQL Row-Level-Security als zweite Verteidigungslinie.
  - [ ] Für Träger-Rollen: Ablösung von `unique_active_membership`, Wachenumschalter in Web und API sowie eigenes Security-Review ([`ROADMAP.md`](../ROADMAP.md), „Später“).
  - [ ] Dauerhafte Pflege von [`core/test_station_isolation.py`](../../core/test_station_isolation.py) als Pflichtprüfung in der CI.
- [ ] **Zusätzlich bei Option B (oder C für mehrere Stacks auf einem Host):**
  - [ ] Parametrisierung von Projektname (`COMPOSE_PROJECT_NAME`), Host-Ports/Reverse-Proxy-Routing, `.env` und Volumes statt festem `name: rettungswache-wachbuch` in [`docker-compose.yml`](../../docker-compose.yml) (bzw. Standard-Compose-Vorlage für Mehr-Stack-Betrieb).
  - [ ] Host-Ressourcenplanung (RAM, Disk-I/O, zeitlich versetzte `pg_dump`-Läufe und Auto-Updates) und konsolidierte Health-Überwachung für N Stacks (`wachwerk-health`).

## Was das Push-Relay als erster zentraler Dienst lehrt

Das Push-Relay ([`PUSH-RELAY.md`](../PUSH-RELAY.md), [`DATENFLUESSE.md`](../DATENFLUESSE.md)) ist **noch nicht in Betrieb**; es liegt bislang nur als Schnittstellenvertrag und Worker-Client im Server-Code vor (`core/management/commands/push_worker.py`, Entscheidung Nr. 11 offen). **Reale Betriebserfahrungen liegen deshalb noch nicht vor** und sollten vor der Entscheidung zu Nr. 14 ergänzt werden.

Bereits aus dem Entwurf und der Einordnung als erster zentraler Dienst lassen sich jedoch übertragbare Leitlinien ableiten:

1. **Ein zentraler Dienst erzwingt eine klare Betreiber- und AVV-Rolle:** Beim Relay ist eine zentrale Stelle nötig, weil APNs-/FCM-Schlüssel dem App-Herausgeber gehören. Für den Wachenserver gilt umgekehrt: Zentralisierung sollte nur dort stattfinden, wo der betriebliche oder fachliche Nutzen die zusätzliche AVV- und Haftungskomplexität trägt.
2. **Mandantenbezogene Zugangsdaten und Rate-Limits von Anfang an:** Das Relay verlangt ein zufälliges `PUSH_RELAY_TOKEN` je Wache sowie Rate-Limits je Token. Analog braucht ein zentraler Server getrennte Geheimnisse, Grenzen und Nachweise je Wache bzw. Träger.
3. **Minimale Daten und inhaltsfreie Betriebsprotokolle:** Das Relay speichert nichts über die Zustellung hinaus und protokolliert ohne Titel und Text. Zentrale Infrastruktur für mehrere Wachen (Proxy-Logs, Monitoring, Fehlerereignisse) muss demselben Prinzip folgen, damit Betriebslogs keine Wachendaten mischen.
4. **Eigenständige Betriebsdisziplin:** Die Roadmap fordert für das Relay ein eigenes Repository, eigene CI und signierte Images (`0.29 Teil A`). Auch ein zentraler Wachenbetrieb erfordert verbindliche Update-, Monitoring- und Vorfallabläufe, bevor weitere Wachen aufgeschaltet werden (vgl. [`ROADMAP.md`](../ROADMAP.md), „Abhängigkeiten“: ohne Co-Maintainer bleibt die Zahl der Pilotwachen bei einer).
5. **Saubere Rückfallebene bei Ausfall:** Ohne Relay bleiben Posteingang und lokale Erinnerungen der App nutzbar. Zentral betriebene Wachenserver haben diese Rückfallebene **nicht** für den Online-Betrieb – deshalb bleibt die Papier-Rückfallebene ([`ROADMAP.md`](../ROADMAP.md), 0.27 Baustein 8) und der mögliche Rückzug auf einen eigenen Stack je Wache wichtig.

## Begründete Tendenz (keine Entscheidung)

> **Ausdrücklich als Tendenz, nicht als Entscheidung markiert.** Die Entscheidung Nr. 14 bleibt offen.

Auf Basis des heutigen Codebestands spricht vieles dafür, **Option A vorerst nicht als Startmodell** zu wählen, solange Singletons (`pk=1`), wachenbezogenes Backup/Restore/Löschen, ein Gesamtexport und `R-019` offen sind. Für eine kleine Zahl rechtlich getrennter Wachen bietet **Option B** die klarste Datentrennung, die einfachste AVV-Abgrenzung und nutzt die bestehenden Betriebs- und Sicherungswerkzeuge ohne tiefen Eingriff in das Datenmodell. Sobald ein einzelner Träger mehrere Wachen auf zentraler Infrastruktur bündeln und perspektivisch eine Träger-Ansicht nutzen möchte, legt **Option C** den passenden Rahmen fest, ohne verschiedene Verantwortliche in derselben Datenbank zu mischen. Option A wird erst dann tragfähig, wenn eine größere Zahl Wachen einheitlich betrieben wird und die oben genannten Vorarbeiten (inklusive Pentest, Lasttest und Betriebserfahrung aus dem Push-Relay) abgeschlossen sind.

## Folgen der Entscheidung Nr. 14

- **Bis zur Entscheidung:** Keine Umsetzung eines zentralen Mehrwachen-Servers in 0.29; das Produkt bleibt bei „eine Installation je Wache“. [`core/test_station_isolation.py`](../../core/test_station_isolation.py) sichert die logische Trennung weiter für jede neue Route ab.
- **Nach der Entscheidung (vor 1.0):**
  - Bei **Option B:** Ausarbeitung einer Mehr-Stack-Betriebsanleitung (Compose-Projekte, Reverse-Proxy, versetzte Backups, gesammeltes `wachwerk-health`), Test der Ressourcengrenzen (R-019).
  - Bei **Option C:** Kombination aus Mehr-Stack-Betrieb je Träger und gezielter Umsetzung der Vorarbeiten für Option A (Singletons, Einzel-Export/Retention, ggf. Träger-Rollen mit Security-Review).
  - Bei **Option A:** Eigenes Umsetzungs- und Sicherheitskonzept (inkl. Entscheidung über RLS, Datenexport, Einzel-Restore, Löschweg für produktive Wachen und Trennung der Geheimnisse) sowie angepasste AVV-/TOM-/VVT-Vorlagen.
- **Aktualisierung nach Push-Relay-Betrieb:** Sobald das Push-Relay (0.29 Teil A, Entscheidung Nr. 11) im Betrieb läuft, werden die realen Erfahrungen zu Monitoring, Updates und Vorfällen in dieser ADR ergänzt.
