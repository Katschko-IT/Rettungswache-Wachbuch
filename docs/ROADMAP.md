# Roadmap

Stand: 20. Dezember 2026 · aktuelle Version 0.28.2 (Staffeta). Diese Datei ersetzt den Stand vom 3. August 2026. Sie führt `PRODUKT-FAHRPLAN.md`, `FUNKTIONSMATRIX-20261019.md`, `WAVE-3-READINESS.md` und `ROADMAP-OFFENE-BAUSTELLEN.md` zusammen; diese werden archiviert. Sicherheits- und Betriebsmaßnahmen stehen weiter in `REMEDIATION-ROADMAP-2026-08.md`; ihr Status ändert sich nur mit Beleg (AGENTS.md §§ 2, 5, 7). Der Wettbewerbsvergleich steht in [`KONKURRENZANALYSE.md`](KONKURRENZANALYSE.md); Funktionsvorschläge mit Bewertung: [`FUNKTIONSVORSCHLAEGE.md`](FUNKTIONSVORSCHLAEGE.md); UX-Plan: [`UX-PLAN.md`](UX-PLAN.md).

## Vision

Wachwerk ist die quelloffene, selbst betriebene Wachenorganisation für Rettungswachen. Es arbeitet auch ohne Internet und hilft bei MPG-, Hygiene- und Arbeitsschutznachweisen. Es speichert keine Patienten-, Einsatz-, Alarmierungs-, Gesundheits- oder Leistungsdaten.

## Grundsätze

1. **Produktgrenze vor Funktionsumfang** (AGENTS.md § 1). Jeder PR enthält eine Grenzprüfung, auch für Messziele und Auswertungen.
2. **Pilot vor Breite.** Was der Pilot braucht, kommt vor neuen Modulen. Während der 12 Pilotwochen gilt ein Feature-Freeze: nur Fehlerbehebung und Wünsche aus dem Pilot.
3. **Nachweise, die eine Begehung bestehen:** append-only, mit Person, Zeit und Ergebnis. Nachweise werden nie per CASCADE gelöscht. Objekte werden außer Betrieb genommen statt gelöscht.
4. **Inselbetrieb:** Die Kernabläufe funktionieren ohne Internet. Externe Dienste (E-Mail, Push-Relay, Healthcheck-Ping, Updates) sind abschaltbar und stehen in VVT und DSFA.
5. **Kein fünftes Prüfkonzept:** Tagesaufgaben, Checklisten, Fahrzeugübernahme und Funktionskontrolle laufen schrittweise in einem Prüflauf zusammen. Läufe mit Nachweischarakter laufen nie über das Terminal-Dienstkonto.
6. **Messen ohne Leistungsdaten:** keine Dauer je Person, keine Aktivitätsquote je Person. Bedienziele werden nur in moderierten Tests oder per anonymer Umfrage gemessen.
7. **Keine neue Upload-Art und keine schwere Abhängigkeit ohne ADR.** Druckansicht (`@media print`) statt PDF-Bibliothek, CSV statt XLSX.
8. **Kleine, abnehmbare Schnitte:** ein menschlicher Maintainer mit KI-Unterstützung. Geplant werden etwa 3–4 abnahmefähige Personenwochen (PW) je Monat, mit 25 % Puffer für Pilotbetreuung und Sicherheitsupdates. Den Takt bestimmen Abnahme und externe Freigaben, nicht die Programmierzeit.
9. **Wachwerk liefert keine medizinischen oder fachlichen Mustertexte** und keine fertigen Rechtstexte. Vorlagen werden per Import und Export zwischen Wachen geteilt.

## Erreicht bis 0.26.0

- **Wachalltag:** Übergaben mit Revisionen und Quittierung, Tagesaufgaben und Wochenbogen, Checklisten, Mängel mit Foto und Frist, Ausstattung und Pool, Kalender mit Feiertagen und Müll-ICS, Pinnwand, Neuigkeiten mit Lesebestätigung, Wiki, Kaffeekasse mit GiroCode, Geburtstage.
- **Fachmodule:** Fuhrpark (Übernahme, Desinfektion, Einwirkzeit-Sperre, Fristen); Medizinprodukte nach MPBetreibV 2025 (Bestandsverzeichnis, MP-Buch-Grundstock, STK/MTK, Funktionskontrolle mit Sperre, Einweisungen, QR); Lager (Chargen, FEFO, Kühlware, Rückrufsperre); Dienstanweisungen mit Version, SHA-256 und Lesequittung.
- **An der Wache:** Wachen-Display, Touch-Terminal mit Sperrbildschirm und Wachen-Code.
- **Sicherheit:** TOTP, Passkeys, QR-Login, MFA-Pflicht, append-only Audit, CSP ohne `unsafe-inline`, Rate-Limit (R-011), Log-Redaktion.
- **Betrieb:** `install.sh` (local/lan/domain), Auto-Update mit Rollback, tägliche Dumps mit Restore-Probe, Housekeeping, Hetzner-Härtung mit `wachwerk-health` und GPG-Offsite (nur Hetzner-Weg), Images für amd64/arm64, öffentliche Demo.
- **App** (Flutter, 1.0.0+12): Wachalltag-Kern, E2EE-Chat, verschlüsselter Lesecache, Kopplung am Terminal.
- **Weiter offen** (anders als bisher teils angegeben): R-010 Backup-Rolle [~], R-016 Monitoring [ ], R-017 Offsite und Restore-Nachweis [ ] (für Pi/LAN fehlt Offsite ganz), R-015 Pentest [ ], R-018 Barrierefreiheit [ ], R-019 Last [ ].

## Sofort – 0.26.1 „Schaden begrenzen“ (Zielfenster Mitte November 2026, ca. 1,5 PW, ohne Schemaumbau)

**Stand:** umgesetzt in 0.26.1 (2026-10-30), siehe [CHANGELOG](../CHANGELOG.md). Zusätzlich: Status nur noch über das Fahrzeug-Cockpit, km-Plausibilität, STK/MTK-Ergebnis ohne Vorauswahl, Quittierungsliste nur für die Wachleitung. Offen für 0.27: AdBlue „nicht vorhanden“ für Fahrzeuge ohne AdBlue, Bereinigung alter Audit-Einträge und SOP-Altbestände (IP/Browser).

| Baustein | Aufwand |
|---|---|
| Erregernamen nicht mehr in `vehicle.status_note`; Display und Fahrzeugseite zeigen nur „Desinfektion bis HH:MM“ | S |
| Feld „Bemerkungen / Transportgrund“ heißt „Bemerkung (keine Patienten- oder Einsatzangaben)“, mit Hinweis | S |
| Formulare für Fahrzeugübernahme und Funktionskontrolle ohne Vorauswahl (Ja/Nein als Pflicht, km-Feld leer mit „zuletzt …“) | S–M |
| Status 3/4 und die Unterscheidung 1/2 in den Formularen nicht mehr anbieten | S |
| Lesebestätigung speichert keine neue IP und keinen User-Agent mehr | S |
| `defects_by_owner` aus der API-Statistik entfernen | S |

## 0.27 „Pilotfähig“ (Zielfenster Ende Februar 2027, ca. 11 PW)

**Stand:** abgeschlossen in 0.27.0 (2026-11-02), siehe [CHANGELOG](../CHANGELOG.md). Alle 9 Bausteine für den Start des Pilots sind umgesetzt.

| Reihenfolge | Baustein | Aufwand | Status |
|---|---|---|---|
| 1 | Django-Tests gegen PostgreSQL in der CI; Pflicht für alle folgenden Migrationen | 1 PW | erledigt (Paket A) |
| 2 | Produktgrenze Fuhrpark vollständig: fünf Zustände unter „Fahrzeugzustand“ (Einsatzbereit, Eingeschränkt, Desinfektion, Werkstatt, Außer Dienst); Desinfektionsstufen aus dem Plan, sichtbar nur für Hygiene und die durchführende Person; einmalige Bereinigung der Altdaten mit Löschprotokoll (Ausnahme von append-only per Betreiberentscheid) | 2 PW | erledigt (Paket C1/C2) |
| 3 | Nachweise geschützt: PROTECT und „außer Betrieb nehmen“ für Fahrzeug, Gerät, Mittel und Dienstanweisung; Einweisungen append-only mit Sicht „gültige Einweisung“; fehlende Einweisung warnt die Person selbst und die MPG-Beauftragten, eine harte Sperre ist je Wache einschaltbar; Funktionskontrolle mit Rückfrage und Storno als neuer Datensatz | 1,5 PW | erledigt (Paket B1/B2) |
| 4 | Desinfektion nach Plan, klein: Stufe → Mittel → Freigaberegel („nach Antrocknen“ oder „nach Einwirkzeit“). Bestehende Wachen behalten ihr Verhalten, bis die Hygienebeauftragten die Regel bestätigt haben; neue Wachen fragt der Assistent | 1 PW | erledigt (Paket C1/C2) |
| 5 | Betrieb Pi und LAN: `wachwerk-health` mit lokalem Banner und Alarm über Posteingang, E-Mail oder Signal; verschlüsselte Offsite-Kopie (USB-Rotation oder NAS); Restore-Probe mit echten Daten; RPO/RTO in DSGVO-TOM; USV in die Hardware-Empfehlung (R-016/R-017 für diesen Weg) | 1,5 PW | erledigt (Paket D1/D2) |
| 6 | Datenschutz- und Mitbestimmungsunterlagen: Datenkatalog je aktivem Modul (Felder, Rollen, Zugriffe, Auswertungen, Fristen); verbindliche Löschfristen für die Daten des Pilots; Datenflüsse an Dritte; Varianten BetrVG, LPVG und MAVO/MVG-EKD, KDG/DSG-EKD; kirchliche Aufsicht im Assistenten | 1 PW | erledigt (Paket E1/E2) |
| 7 | Stammdaten-Import als CSV (Artikel, Lagerorte, Medizingeräte, Fahrzeuge) mit Vorlage, Vorschau, Trockenlauf und Transaktion; Konten nur als Einladungen, nie mit Admin-Rolle; Altbestand gekennzeichnet; Datei wird nach dem Import gelöscht | 1,5 PW | erledigt (Paket F1/F2) |
| 8 | Papier-Rückfallebene: Druckansicht leerer Formulare aus der Konfiguration, Fristenliste der Woche, Telefonbuch | 0,5 PW | erledigt (Paket G) |
| 9 | UX für den Pilot: Glossar zuerst; Fokus nicht verdecken; Rücksprung mit Anker nach „Erledigt“; Sperrbildschirm 800×480; „Gelesen – quittieren“ oben | 1 PW | erledigt (Paket H1/H2) |

**App (eigener Takt, Zielfenster Dezember 2026, ca. 1,5 PW):** Zweig `fertigstellung-2026-10-24` zusammenführen (Offline-Vertrag mit 24 h, kein Cache für admin, cashier und auditor, Schlüssel beim Abmelden sperren, 401/403 zentral, Klar 2) und als App 1.1 veröffentlichen. Das behebt Datenschutzfehler bei schon verteilten Apps und hängt nicht vom Server-Release ab.

**Messbare Ziele 0.27 (alle erreicht):**
- Ein Test prüft die Auswahlwerte von Fahrzeug und Desinfektion. Kein Feld, kein Status und keine Anzeige hat noch Einsatz- oder Erregerbezug; Altdaten sind nachweislich bereinigt.
- Kein Nachweis lässt sich durch Löschen eines Objekts entfernen (Negativtests für alle Nachweis-Tabellen).
- 300 Artikel und 40 Medizingeräte sind in unter 30 Minuten importiert.
- Ein simulierter Dienstausfall auf dem Pi wird in unter 15 Minuten gemeldet; ein Restore aus der Offsite-Kopie ist belegt.
- Alle Migrationen laufen in der CI grün gegen PostgreSQL.

### Startkriterien für den Pilot (Gate, frühestens März 2027)

- Vereinbarung mit Betriebsrat, Personalrat oder MAV unterschrieben; DSFA-Vorprüfung und VVT liegen vor.
- Löschfristen für die Daten des Pilots verbindlich; Datenflüsse an Dritte dokumentiert oder abgeschaltet.
- Betrieb nur im LAN/Pi ohne Erreichbarkeit aus dem Internet, bis R-015 abgeschlossen ist.
- Pilot-Umfang festgelegt: E2EE-Chat aus, solange R-001/R-020 nicht abgenommen sind.
- Restore mit echten Daten erfolgreich; Papier-Rückfallebene ausgedruckt.
- Ansprechperson, Supportzeiten und Ausstiegsweg (Export) schriftlich vereinbart.

## 0.28 „Prüfen“ (Zielfenster Mai 2027, während des Pilots, ca. 10 PW)

**Stand:** abgeschlossen in 0.28.0 (2026-11-09), siehe [CHANGELOG](../CHANGELOG.md); App 1.2 bringt die Funktionen aufs Telefon. Technisch belegt sind die Erinnerung 30 Tage vorher (automatisch im notify-worker, auch nach einem Ausfall nachgeholt) und axe-core in der CI (0 Funde critical/serious, hell und dunkel). Die Ziele zur Quote je Punkt (Kennzahl auf der Checklistenseite) und zum Bedientest „Mangel mit Foto in höchstens 3 Taps“ werden im Pilot gemessen.

**Ziel:** Prüfungen haben ein Ergebnis je Punkt, Mängel entstehen ohne doppelte Erfassung, und niemand verpasst eine Frist.

- Kleines Funktionsmodell: MPG-Beauftragte/r, Hygiene bzw. Desinfektor:in, Material, Fuhrpark, Sicherheit; als Zuordnung zur Mitgliedschaft. (1 PW)
- Checklisten mit Ergebnis je Punkt (in Ordnung, nicht in Ordnung, entfällt mit Grund), Pflichtpunkten, Messwert mit Grenzwerten (damit ist das Temperaturprotokoll von Hand abgedeckt) und Zwischenstand. „Nicht in Ordnung“ legt einen Mangel mit Rückverweis an, das Foto läuft über den vorhandenen Weg. Feste Wiederholmuster statt RFC 5545. Läufe mit Nachweischarakter sind am Terminal gesperrt. (3,5 PW)
- „Mangel in drei Tipps“: Foto aufnehmen, Kategorie und Priorität als Chips, Bezug als Auswahl, Hinweis „bereits gemeldet“. (1 PW)
- Fristen-Erinnerungen bei 30, 7 und 0 Tagen (STK zum Monatsende, MTK zum Jahresende, HU, UVV, Charge, Mangel, Dienstanweisung, Prüfung), abonnierbar je Funktion; montags eine Wochenübersicht; lokal ohne Internet, E-Mail und Signal optional. (2 PW)
- Lesepflicht mit Frist, Zielgruppe und Erinnerung nur an Offene; die Leitung sieht die Quote, Namen nur nach Vereinbarung. (1 PW)
- Nachträge von Papier: Ereigniszeit und Erfassungszeit, sichtbar gekennzeichnet. (0,5 PW)
- Wand-Display als festes 16:9-Raster nur im Kiosk über den Display-Link, ohne Emojis; Screenshot-Test 1920×1080 und 1280×720. (1 PW)

**Messbare Ziele 0.28:**
- In der Pilotwache haben mindestens 90 % der Checklisten-Läufe ein Ergebnis je Punkt (Summe für die Wache).
- Für 100 % der fälligen STK, MTK, HU und UVV geht 30 Tage vorher eine Erinnerung raus; keine Frist läuft ohne vorherige Erinnerung ab.
- Moderierter Bedientest mit 5 Personen: „Mangel mit Foto“ in höchstens 3 Taps.
- axe-core (Playwright) in der CI: 0 Funde der Schwere critical oder serious, hell und dunkel.

## Jetzt – Als Nächstes – 0.29 „Ein Kanal, klare Module“ (Zielfenster Mai 2027, ca. 12 PW)

**Ziel:** Benachrichtigungen kommen nur noch über eigene Wege (Posteingang, Web-Push, eigene App für iOS und Android); Signal ist entfernt. Die Django-App `core` bekommt feste Modulgrenzen, die ersten Module ziehen um. Lieferkette und Prüfungen werden zu Ende gebaut, ein zentraler Server für mehrere Wachen ist vorbereitet, aber nicht gebaut.

**Pilot und Feature-Freeze:** Startet der Pilot vor dem Abschluss, gehen A, C und D vor; die Umzüge aus B pausieren während der 12 Pilotwochen (Grundsatz 2).

**Entschieden am 18.12.2026:** Signal entfällt. Gründe: Signal hat keine offizielle Bot-Schnittstelle (`signal-cli` als verknüpftes Gerät am Wachen-Handy), ein zusätzlicher Container mit eigenen Schlüsseln und Telefonnummern als zusätzliche personenbezogene Daten. Die eigene App liefert dieselben Hinweise ohne Telefonnummern.

### A – Benachrichtigungen über die eigene App, Signal raus (ca. 6,5 PW)

Reihenfolge: erst Relay und App-Push, dann Signal abschalten. Bis App-Push bei der Pilotwache belegt ist, bleibt Signal im Code; ausgeliefert wird 0.29 ohne Signal.

- [~] **Push-Relay in Betrieb** (Entscheidung Nr. 11, vorgezogen): kleiner zustandsloser Dienst nach dem Vertrag in [`PUSH-RELAY.md`](PUSH-RELAY.md); FCM HTTP v1 für Android und APNs (Token-Anmeldung) für iOS; Token je Wache, Rate-Limit je Token, keine Speicherung über die Zustellung hinaus, Protokolle ohne Titel und Text. Eigenes Repository [`Katschko-IT/staffeta-push-relay`](https://github.com/Katschko-IT/staffeta-push-relay) (AGPL-3.0, CI, CodeQL, 94 % Tests, gehärtetes Container-Image, Branch-Schutz) steht bereit; **offen:** Live-Betrieb mit echten APNs-/FCM-Zugangsdaten. (2 PW)
- [ ] **App-Push in der Flutter-App** (App-Takt): Empfang auf Android (FCM) und iOS (APNs), Gerät nach der Anmeldung als `MobilePushDevice` registrieren, beim Abmelden und bei 404/410 löschen; Tippen öffnet die mitgeschickte Adresse; Schalter „Benachrichtigungen“ in der App; Datenschutzhinweis und Data Safety aktualisieren. Android ohne Google-Dienste behält Posteingang und lokale Erinnerungen; UnifiedPush erst bei Bedarf. (2 PW)
- [x] **Ersatz für die Signal-Fälle auf dem Server:** Über Posteingang, Web-Push und App-Relay erhalten Teilnehmende mit offenem Beitrag weiterhin nur ihre persönliche Monatserinnerung. Das Ergebnis des Kassensturzes geht bei eingeschalteter Gruppenmeldung an aktive Teilnehmende der Kaffeekasse, ohne Namen und Beträge Einzelner (`#216`). Demo-Wachen erhalten die Kassensturz-Meldung nicht. Alarme von `wachwerk-health` gehen per E-Mail und App an die Admins. (1 PW)
- [ ] **Signal entfernen:** Dienst `signal` (Profil, Netz `signal-api`, Image `bbernhard/signal-cli-rest-api`), `core/signal_messenger.py`, `signal_views.py`, Vorlagen, Einstellungen (`SIGNAL_API_URL`, `SIGNAL_NUMBER`), Diagnose, Einrichtungsassistent, Anbindungen, Hilfe, Demo, Datenkatalog und Datenflüsse. Migration löscht `SignalContact` und `SignalOutbox` (Telefonnummern) sowie die Felder `signal_group_reminder`, `signal_group_counts` und `signal_number`; VVT und DSFA ohne Signal. `staffeta update` entfernt den alten Container und fragt vor dem Löschen der `signal-cli`-Daten (Schlüssel des verknüpften Geräts); die Update-Hinweise sagen, dass das verknüpfte Gerät am Wachen-Handy zu entfernen ist (Signal → Einstellungen → Verknüpfte Geräte). Update-Probe von 0.28.2 mit eingerichtetem Signal in der CI. `docs/SIGNAL.md` wird zur Abschaltanleitung. (1,5 PW)

### B – Django-App `core` aufteilen (Schritt 1, ca. 3 PW; Rest bis 1.0)

Heute liegt alles in einer App: rund 88 000 Zeilen in 286 Python-Dateien, 98 Modelle, 87 Migrationen. Das bremst Reviews, Tests und jede Änderung am Datenmodell. Ziel ist ein modularer Monolith mit festen Grenzen, kein Umbau in Microservices.

**Zielbild:** Ebenen mit Abhängigkeiten nur nach unten. Fachmodule sprechen miteinander nur über das `services.py` des anderen Moduls, nie über dessen Views oder Formulare.

| Ebene | App | Inhalt (heute in `core`) |
|---|---|---|
| 0 Kern | `core` (bleibt) | Wache und Mitgliedschaft, Profil, Audit, Rate-Limit, Einrichtungsstand, Nachweis-Verzeichnis (`evidence.py`), Zugriffsgrenzen (`access.py`), Middleware, Fehler, Sprache, Verschlüsselung im Ruhezustand |
| 1 Querschnitt | `accounts` | TOTP, Passkeys, QR-Anmeldung, API-Token, Registrierung und Aktivierung |
| | `notifications` | Posteingang, Web-Push, App-Geräte, Push-Outbox, Fristen-Erinnerungen; Fachmodule melden ihre Fristen über eine Registrierung in `apps.py`, damit `notifications` keine Fachmodule importiert |
| | `defects` | Mängel mit Verlauf und Anhängen (heute aus Fuhrpark, Medizinprodukten und Checklisten angelegt) |
| 2 Fachmodule | `wachalltag` | Übergaben mit Revisionen und Quittierung, Tagesaufgaben, Pinnwand, Neuigkeiten |
| | `calendar` | Kalender, Müllabfuhr, Feiertage, Geburtstage, ICS-Feed |
| | `checklists` | Checklisten und gemeinsamer Prüflauf |
| | `fleet` | Fuhrpark, Übernahme, Desinfektion und Einwirkzeit |
| | `mpg` | Medizinprodukte, MP-Buch, Prüfungen, Einweisungen |
| | `warehouse` | Lager, Chargen, Kühlware, Rückrufe |
| | `orga` | Dienstanweisungen mit Version und Lesebestätigung |
| | `wiki`, `coffee`, `safety`, `chat` | Wiki, Kaffeekasse, Arbeitssicherheit, E2EE-Chat und sichere Post |
| 3 Oberflächen und Betrieb | `terminal` | Wachen-Display, Touch-Terminal, Wetter, Verkehr, Feeds |
| | `api` | Token-API v1 (ohne eigene Modelle) |
| | `operations` | Diagnose, Host-Health, Datenkatalog, Datenflüsse, Stammdatenimport, Altdatenbereinigung, Hilfe, Rückmeldungen |
| | `demo` | Demo-Daten und Sandbox; kein anderes Modul importiert `demo` |

- [x] 0.29 B3 – [Wachen-Wiki](WIKI.md) als eigene Django-App (`#223`, `#225`).
- [x] 0.29 B4 – [Arbeitssicherheit](ARBEITSSICHERHEIT.md) als eigene Django-App (`#224`, `#225`).
- [ ] 0.29 B5 – Kaffeekasse (`coffee`) als eigene Django-App (nach dem Entfernen der Signal-Felder).

**Umzugsweg je Modul (ein Modul je PR):**

- Modelle wandern mit `SeparateDatabaseAndState`: `db_table` bleibt `core_…`, keine Tabelle wird umbenannt oder kopiert. Fremdschlüssel anderer Modelle werden nur im Migrationszustand umgehängt.
- `django_content_type` und Berechtigungen per Datenmigration auf das neue `app_label`, damit Rechte, Admin-Protokoll und Verweise im Audit gültig bleiben; Audit-Einträge selbst bleiben unverändert (append-only).
- URL-Namen, Vorlagenpfade und API-Antworten bleiben gleich; Tests ziehen mit ins Modul.
- Pflicht je PR: `makemigrations --check`, volle Suite auf SQLite und PostgreSQL, Update-Probe vom letzten Release mit Musterdaten, Backup und Restore-Probe. Kein Umzug zusammen mit fachlichen Änderungen (AGENTS.md § 5).
- Grenzen prüft die CI mit einem Import-Vertrag (import-linter, nur Entwicklungswerkzeug, ADR): erst der Ist-Stand als Ausnahmeliste, die nur kürzer wird.

**In 0.29:** [`ADR-0001: Modulgrenzen für core`](adr/0001-modulgrenzen-fuer-core.md) (`#211`, [x]), neue [`ARCHITECTURE.md`](ARCHITECTURE.md) (`#211`, [x]), Import-Vertrag in der CI (`import-linter`, [x]) und der Umzug der Blattmodule `wiki` (`#223`/`#225`, [x]), `safety` (`#224`/`#225`, [x]) und `coffee` ([ ], nach dem Entfernen der Signal-Felder). **Danach bis 1.0**, je Release einige Module: `warehouse`, `orga`, `defects`, `mpg`, `fleet`, `checklists`, `wachalltag`, `calendar`, `chat`, `terminal`, `notifications`, `accounts`, `operations`, `demo`. Abschluss vor dem Feature-Freeze zu 1.0; Gesamtaufwand ca. 7 PW. Danach optional die Migrationen von `core` zusammenfassen.

### C – Lieferkette und Prüfungen abschließen (R-012, ca. 1,5 PW) – umgesetzt

Seit Dezember 2026 umgesetzt: Ruff mit Sicherheits-, Bugbear- und Django-Regeln in CI und pre-commit, mypy ohne Altbestand, Testabdeckung mit Mindestwert 88 %, CodeQL, signierte Images mit SBOM und Build-Provenance.

- [x] `staffeta update` und `auto-update` prüfen die cosign-Signatur der neuen Images sowie Fremd-Image-Digests und Release-Dateien (`#235`). (1 PW)
- [x] Secret Scanning mit Push Protection sowie GitHub-Ruleset `Protect main` (ID `30042237`, alle 8 Pflicht-Checks inkl. CodeQL) aktiv.
- [x] `ruff format` und Importsortierung (`I`) als eigener Formatierungs-PR ohne Logikänderung (`#248`); `SIM`, `DTZ` und Ruff für `scripts/` aktiv.
- [x] mypy-Altbestand auf `0` Module abgebaut; Mindestwert der Testabdeckung auf 88 % gesetzt.
- [x] Scanner-Image der SBOM per Digest festlegen.

### D – Zentraler Server für mehrere Wachen vorbereiten (ca. 1 PW, kein Bau) – umgesetzt

Heute läuft je Wache eine Installation. Das Datenmodell bindet schon jede fachliche Abfrage an `request.membership.station`; mehrere Wachen auf einem Server sind deshalb möglich, aber nicht belegt.

- [x] **Isolationstest über alle Routen** (`#213`, `core/test_station_isolation.py`): zwei Wachen mit Musterdaten; für jede URL und jeden API-Endpunkt mit Wachenbezug wird geprüft, dass keine Daten der anderen Wache erscheinen oder sich ändern lassen. Neue Routen fallen ohne Eintrag durch.
- [x] **ADR „Ein Server, mehrere Wachen“** (`#220`): [`ADR-0002`](adr/0002-ein-server-mehrere-wachen.md) (Status: Vorgeschlagen) – gemeinsame Datenbank mit Wachenbindung, je Wache eine Datenbank oder Mischform; Backup, Restore, Export und Löschung je Wache; Rollen über mehrere Wachen (Träger-Ansicht unter „Später“); Betreiber und Auftragsverarbeitung (AVV); Last (R-019). Entscheidung Nr. 14.
- Das Push-Relay ist der erste zentral betriebene Dienst; seine Betriebserfahrung (Monitoring, Updates, Vorfälle) fließt in die ADR ein.

**Messbare Ziele 0.29:**
- Eine Testbenachrichtigung erreicht ein Android- und ein iOS-Gerät über das Relay; Abmelden in der App stoppt die Zustellung.
- Kein Signal-Code, -Container oder -Datensatz mehr; die Update-Probe von 0.28.2 mit eingerichtetem Signal ist in der CI grün.
- `wiki`, `coffee` und `safety` sind eigene Apps ohne umbenannte Tabelle; der Import-Vertrag läuft in der CI.
- Der Isolationstest deckt alle Routen mit Wachenbezug ab.
- Updates installieren nur signierte Images.

## 0.30 „Nachweisen und Material“ (Zielfenster September 2027, ca. 11 PW)

Bisher als 0.29 geplant; verschoben, weil 0.29 Signal ablöst und die Modulgrenzen legt. Inhalt unverändert.

**Ziel:** Das MP-Buch ist vollständig, Begehungen sind vorbereitet, Fahrzeuge sind sichtbar vollständig beladen.

- MP-Buch nach § 13 MPBetreibV 2025 vollständig: Inbetriebnahme und Funktionsprüfung am Betriebsort, beauftragte Person, Funktionsstörungen und Bedienungsfehler, Vorkommnis nur als Metadaten, Sicherheitsmitteilung (FSCA) je Typ und Seriennummer mit Sperre bis zur Erledigung, Software-Update als Anlass zur Wiederholungseinweisung, Fristart IT-Sicherheitsüberprüfung, Herstelleranschrift; Gerätestandort und Fahrzeugzuordnung strukturiert mit Verlauf (§ 14 Abs. 2 Nr. 4). (2,5 PW)
- [x] Prüfbericht als Druckansicht (MP-Buch, Bestandsverzeichnis, Desinfektionsnachweise, Fristen, Lesequote als Summe) mit Stand, Seitenzahlen und SHA-256-Prüfsumme über den Export (`#228`); keine PDF-Bibliothek. (1 PW)
- Fahrzeugübernahme auf den gemeinsamen Prüflauf, Fahrzeugseite aufgeteilt (Status und Fristen; eine Primäraktion „Übernahme starten“, die anderen Aktionen sekundär); die Tagesaufgabe „Fahrzeugcheck“ hakt sich selbst ab. Grundlage im Text: DGUV V70 § 36, MPBetreibV § 4 Abs. 6. (2 PW)
- Soll-Beladung je Lagerort (Fahrzeug, Koffer, Fach), Schritt „Beladung prüfen“ in der Übernahme, der nur Abweichungen zeigt; Nachfüllliste nach FEFO. Nur Bestand, kein Verbrauch je Einsatz. (3 PW)
- [x] Übergabe mit offenen Punkten für die Folgeschicht („Von der Vorschicht offen“) und Rückbestätigung „verstanden / Rückfrage“ (`#231`); Mängel aus der Übernahme gehen an die Ablösung. (1,5 PW)
- [x] Hinweis zur Grenze in Freitexten: lokale Musterprüfung (`core/static/core/boundary_guard.js`), warnt nur, speichert keine Treffer. (1 PW)

**Messbare Ziele 0.30:**
- Fehlmengen sind nach der Übernahme für 100 % der Fahrzeuge sichtbar.
- Prüfbericht für ein Jahr in unter 1 Minute erstellt; bei einer Probebegehung mit der Pilotwache vollständig.
- Moderierter Bedientest: Fahrzeugübernahme mit höchstens 1 Navigations-Tap; Dauer nur im Test gemessen, nicht im Betrieb.

## 1.0 „Produktionsfreigabe“ (Zielfenster Q4 2027, nicht vor 12 Wochen Pilot und Feature-Freeze)

- Externer Pentest bzw. ASVS-L2-Prüfung (R-015) vor jeder Erreichbarkeit aus dem Internet.
- Barrierefreiheit nach WCAG 2.2 AA intern (R-018), mit Screenreader, 400 % Zoom und Handschuhen am Terminal. Externe BITV-Abnahme und Barrierefreiheitserklärung für öffentliche Träger.
- Lasttest (R-019), Incident-Übung, Monitoring für alle Betriebsarten (R-016), Offsite-Restore belegt (R-017).
- Lieferkette (R-012): Rest aus 0.29 abgeschlossen (Signaturprüfung im Update, Secret Scanning, Formatierung); Aufteilung von `core` abgeschlossen.
- Abnahme auf echter Pi-Hardware (800×480 und Touch Display 2), mit USV.
- Löschkonzept endgültig je Datenart, Audit-Purge geregelt.
- Ausstieg und Fortführung: vollständiger Export aller Nachweise, Supportfenster je Version, Sicherheitskontakt, möglichst ein Co-Maintainer.
- `GO-LIVE-CHECKLIST.md` vollständig mit Belegen; Dokumentation aufgeräumt.

**Messbare Ziele 1.0:**
- Pilot über mindestens 12 Wochen ohne Datenverlust; Restore-Probe wöchentlich grün.
- SUS mindestens 70 in einer anonymen Umfrage der Pilotwache (keine Messung von Aktivität je Person).
- Keine offenen Pentest-Funde der Stufen kritisch oder hoch.
- Eine Referenzwache stimmt der Nennung zu.

## 1.1 „Arbeitsschutz“ (2028, nur mit Vereinbarung, Reihenfolge nach Pilotbedarf)

- Unterweisungen: Thema, Dienstanweisung mit Version, Anlass, unterweisende Person, Bestätigung im eigenen Konto, Jahresfrist; die Leitung sieht je Person „fällig/ok“, keine Ergebnisse; Teilnehmerliste zum Unterschreiben als Druckansicht. (2,5 PW) Schritt 1 vorgezogen (Dezember 2026): Modul „Arbeitssicherheit“ mit Formularvorlagen, Terminen, Bestätigung im eigenen Konto, Fristen und Teilnehmerliste als Druckansicht; `docs/ARBEITSSICHERHEIT.md`. Offen bleibt Entscheidung Nr. 10.
- Führerscheinkontrolle ohne Scan (Klassen, Ablauf C1/C1E, „kontrolliert am / durch“); Hinweise nur an die Person und die Leitung. Bei Bedarf des Pilots vorziehbar. (1 PW)
- Prüfpflichtige Arbeitsmittel (DGUV V3, Feuerlöscher, Leitern, PSA, Tragestuhl) mit Intervall, prüfender Stelle, Ergebnis und Plakettennummer; Protokoll als Referenznummer, PDF-Upload nur nach ADR. (1,5 PW)
- QR-Objektkarten für alle Objekte mit Etikettenbogen als Druckansicht. (1,5 PW)
- BtM-Flankierung: „Plombe unversehrt“ und aktuelle Siegelnummer ohne Verlauf, Fristen für die Monats- und Halbjahresprüfung, BtM-Artikel im Lager gesperrt; nur nach Abstimmung mit ÄLRD und Apotheke. (1 PW)
- Reinigungs- und Desinfektionsplan, aus dem Aufgaben entstehen; Gefahrstoffverzeichnis (GefStoffV § 6 Abs. 12).
- App: QR-Scanner und App-Links öffnen Objektkarte und Übernahme (Web-Oberfläche in der App); native Fachmodule erst bei Bedarf.

## Später (nach Bedarf aus Pilot und Referenzwachen)

- Fortbildungskonto mit Landesprofil, nur Teilnahme und Stunden.
- Offline-Schreiben in der App für Übernahme und Prüfläufe, nach Entscheidung der acht Fragen in `CLIENT-OFFLINE-CONTRACT.md` § 11.
- Träger-Ansicht mit mehreren Mitgliedschaften und SSO über OpenID Connect; nur mit eigenem Security-Review der Stationsbindung.
- Temperatur-Sensor über ein lokales Gateway; nur Aufzeichnung neben einem Datenlogger mit eigenem Alarm.
- Geführter Lagercheck mit Regal-Sperre und Freigabe.
- Meldung von Beinaheunfällen im Arbeitsschutz an der Wache, nach Datenschutz- und Mitbestimmungsprüfung.
- Vorlagen-Austausch als JSON, XLSX-Import (nach ADR), Wartungsbuch nur für Sonderfahrten, Import aus Herstellerportalen (nur Bereitschaftsdaten), Mehrsprachigkeit.
- **PostgreSQL 18:** kein Image-Update, sondern ein Umzug der Daten. Der Schritt in `staffeta update` ist gebaut und mit echten Containern von 17.12 auf 18.7 durchgespielt (Sicherung mit 17, eigenes Volume, Einspielen in 18, Prüfung, altes Volume als Rückweg; `docs/OPERATIONS.md`, „PostgreSQL-Hauptversion wechseln“). Umgeschaltet wird erst, wenn eine Version mit diesem Skript überall läuft und es einen Weg für den Raspberry Pi gibt (dort kein `wachbuch`, Update per `git pull`). Entwurf: Branch `agent/claude/postgres-18-einschalten`. PostgreSQL 17 wird bis November 2029 gepflegt; Dependabot schlägt Hauptversionen nicht vor.

## Bewusst nicht (Produktgrenze)

- Patientendaten, Einsatz- und Dispositionsdaten, Einsatzstatus (FMS 1–4), Alarmierung, Alarm-Display, Personalverfügbarkeit.
- BtM-Bestandsbuch mit Abgängen, klinisches CIRS mit Einsatzbezug.
- Verbandbuch, Impf- und Masernstatus, G26, Tauglichkeit, arbeitsmedizinische Vorsorge (der Eintrag „G26“ aus Phase 5 ist gestrichen).
- Arbeitszeit, Dienstplan, Dienstbörse, Import „wer ist heute im Dienst“; Ranglisten, Quiz-Ergebnisse, Leistungsauswertungen je Person, Bearbeitungsdauer je Person, Aktivitätsquoten, Standortstempel.
- Allgemeine Datei-Uploads, mitgelieferte medizinische Inhalte oder Rechtstexte, Zahlungsabwicklung, Banking-APIs.
- Primäre Sicherheitsüberwachung der Kühlkette, Hydrantenkarten, volles CalDAV.

## Offene Entscheidungen

Ebenfalls am 30.10.2026 entschieden: Bis zum Funktionsmodell (0.28) sehen die Art bzw. Stufe einer Desinfektion nur die durchführende Person sowie Schichtleitung und Admin; alle anderen sehen „Desinfektion“ mit Datum und Mittel. 0.27 kommt in einzelnen PRs je Paket, die bei grüner CI gemergt werden; Version 0.27.0 und CHANGELOG folgen am Ende. Die App 1.1 läuft parallel.

| # | Frage | Bis wann |
|---|---|---|
| 1 | Ausnahme von append-only für die Bereinigung der Altdaten (Umfang, Protokoll, Backups) | **Entschieden 30.10.2026:** einmalige Bereinigung per Befehl mit Trockenlauf – alte Fahrzeugstatus 2/3/4 in Audit-Einträgen neutralisieren, IP/Browser aus alten Lesebestätigungen entfernen, ein Bereinigungsprotokoll im Audit-Log; Backups behalten den alten Stand bis zu ihrem Ablauf |
| 2 | Pilot-Umfang: E2EE-Chat an oder aus (R-001, R-020). **Teil entschieden 18.12.2026:** Signal entfällt mit 0.29; Benachrichtigungen über Posteingang, Web-Push und die eigene App | 0.27 (Pilot), 0.29 (dauerhaft) |
| 3 | Freigaberegeln der Desinfektion als Standard für bestehende Installationen (Hygiene) | 0.27 |
| 4 | Aufbewahrungsfristen je Datenart | 0.27 verbindlich für den Pilot, 1.0 endgültig |
| 5 | Betrieb aus dem Internet vor dem Pentest | 0.27 (Vorschlag: nein) |
| 6 | Funktionsmodell (`ROLLENMODELL-RETTUNGSWACHE.md` § 5) | vor 0.28 |
| 7 | QR-Login für Nutzer mit MFA | 0.28 |
| 8 | Ausrichtung: nur Rettungsdienst oder mehrere BOS (`organization_profile`) | 0.28 |
| 9 | Neue Upload-Arten (PDF-Protokolle, XLSX) als ADR | vor 1.1 |
| 10 | Genügt die Bestätigung im eigenen Konto als Unterschrift (Unterweisung, BetrSichV-Prüfungen)? Juristisch klären; bis dahin Liste zum Unterschreiben | vor 1.1 |
| 11 | Wer betreibt das Push-Relay? Vorschlag: Katschko-IT als Herausgeber der App, weil die Schlüssel für APNs und FCM dem Herausgeber gehören; Auftragsverarbeitung klären | **vor 0.29** (vorgezogen von 1.0) |
| 12 | Offline-Umfang der App (8 Fragen, BYOD/MDM) | nach 1.0 |
| 13 | Lokale KI (RAG) gegenüber der Aussage „kein KI-System“ | nach 1.0 |
| 14 | Zentraler Server für mehrere Wachen: gemeinsame Datenbank mit Wachenbindung oder je Wache eine; wer betreibt ihn (AVV)? | [ADR-0002](adr/0002-ein-server-mehrere-wachen.md) in 0.29 (Vorgeschlagen), Entscheidung vor 1.0 |

## Abhängigkeiten

- **Pilotwache:** Ansprechperson, Testgeräte, WLAN in der Fahrzeughalle, Startdatum, Probebegehung. Ohne Pilot gibt es keine Messung.
- **Mitbestimmung je Trägerart:** Betriebsrat (BetrVG § 87 Abs. 1 Nr. 1, 6, 7), Personalrat (LPVG/BPersVG, Dienstvereinbarung) oder Mitarbeitervertretung bei kirchlichen Trägern (MAVO bzw. MVG-EKD; § 118 Abs. 2 BetrVG). Mehrere Monate Vorlauf einplanen. Voraussetzung für den Pilot, für Unterweisungen, Führerscheinkontrolle und Fortbildung.
- **Datenschutz:** DSGVO/BDSG oder kirchliches Recht (KDG, DSG-EKD) mit der zuständigen Aufsicht; DSFA-Vorprüfung, VVT, Löschkonzept, RPO/RTO, Datenflüsse an Dritte.
- **Fachliche Freigaben:** Hygienebeauftragte für Stufen und Freigaberegeln; MPG-Beauftragte für MP-Buch und Einweisungssperre; ÄLRD und Apotheke für die BtM-Flankierung.
- **Externe Prüfungen:** Pentest (R-015), Barrierefreiheit (R-018), Last (R-019); Budget und Anbieter vor 0.30 festlegen.
- **Hardware:** Pi mit SSD und USV, zweites Backup-Medium, Touch-Display 800×480 und 720×1280, Wand-TV 1080p.
- **App-Verteilung:** Konto für Play Store, TestFlight oder F-Droid, Keystore, Data Safety. Für 0.29 zusätzlich: Firebase-Projekt (FCM) und APNs-Schlüssel des Herausgebers, Betrieb des Push-Relays.
- **Kapazität:** Bei ausfallendem Maintainer greift der Fortführungsplan. Ohne Co-Maintainer bleibt die Zahl der Pilotwachen bei einer.