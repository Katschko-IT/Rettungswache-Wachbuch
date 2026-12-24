# Review-Remediation-Roadmap

Stand: 10. August 2026. Grundlage: technische, Sicherheits-, Design- und Integrationsreviews bis Server `0.16.x` / Client `0.6.x`. Diese Roadmap ist die operative Quelle für Folgeagenten. Sie ersetzt keine externe Sicherheits-, Datenschutz- oder Barrierefreiheitsprüfung.

## Statuslegende

- `[x]` umgesetzt und durch vorhandene Regressionstests/CI abgesichert
- `[~]` wesentliche Teile umgesetzt, externe/manuelle Abnahme oder Restarbeit offen
- `[ ]` offen

## Zielzustand

Das Wachbuch erreicht einen reproduzierbar getesteten Pilotstand mit klarer Produktgrenze, sicherer Webausgabe, belastbaren Betriebsprozessen, zugänglichen Kernabläufen und nachvollziehbarer Lieferkette. Produktionsfreigabe erfolgt erst, wenn die technischen Gates grün sind und `GO-LIVE-CHECKLIST.md` sowie die externen Wave-3-Abnahmen abgeschlossen sind.

## Reihenfolge

```text
Wave 0  Sofortige Web-Sicherheitsfehler
Wave 1  Code-, UX- und Dokumentationshärtung
Wave 2  Betrieb, Lieferkette und asynchrone Verarbeitung
Wave 3  Unabhängige Abnahme und Produktionsfreigabe
Wave 4  Stärkeres E2EE-Vertrauensmodell
```

## Wave 0 – P0 Web-Sicherheit

### [~] R-001 CSP-kompatible verschlüsselte Post

Empfängerauswahl und JSON-Einbettung wurden CSP-kompatibel auf DOM-APIs/`json_script` umgestellt. Offen bleibt die vollständige manuelle Browser-/Screenreader-Abnahme des gesamten E2EE-Flows.

### [x] R-002 Sichere JSON-Einbettung

Betroffene Chat-/Post-Templates und die Push-Einstellungen verwenden Djangos
`json_script`; unsichere `|safe`-JSON-Sinks wurden entfernt und Benutzerwerte
werden nicht als HTML interpretiert.

### [x] R-003 Sicherheitsregressionstests

`core/test_security_regressions.py` prüft JSON-Sinks, CSP, Script-Reihenfolge, Navigation und Redirect-Schutz. Die Gates laufen in der regulären CI.

### [x] R-021 MFA-Durchsetzung, Push-Endpoint-Allowlist, CSP-Kaffeekasse

Umgesetzt und in den 0.16-Integrationsstand übernommen:

- Token-Ausgabe respektiert die MFA-Pflicht und unterscheidet `mfa_required` / `mfa_setup_required`.
- Push-Subscriptions akzeptieren nur HTTPS/443 ohne Credentials und nur Hosts aus `PUSH_ALLOWED_ENDPOINT_HOSTS` bzw. zulässige Host-Suffixe.
- IBAN-Kopie-Handler liegt in `core/static/core/app.js`; kein CSP-blockiertes Inline-Skript.
- MFA-Fehlercodes sind Teil des kanonischen API-Fehlervertrags.

**Restgrenze:** Web-MFA-Setup/Durchsetzung weiterhin separat im manuellen Auth-Review prüfen.

## Wave 1 – Anwendung und UX

### [x] R-004 E2EE-Versprechen an Bedrohungsmodell angleichen

UI- und Sicherheitsdokumentation unterscheiden Schutz gespeicherter Daten von einem aktiv kompromittierten Server/Webclient. Stärkeres Vertrauensmodell bleibt R-020.

### [~] R-005 Aufgaben-Race-Conditions schließen

Initialisierung und Abschluss/Wiedereröffnung verwenden Datenbanksperren. Parallele Last-/Resilienzabnahme bleibt Teil R-019.

### [x] R-006 Scheme-relative Redirects blockieren

Security-Middleware neutralisiert `Location: //…`; Regressionstest und CI sind vorhanden. Direkte Zielvalidierung mit `url_has_allowed_host_and_scheme` bleibt Best Practice bei künftigen View-Refactorings.

### [~] R-007 Vier globale Navigationsziele

Mobile/Desktop-Hauptnavigation folgt `Übersicht`, `Übergaben`, `Kalender`, `Mehr`. Reale Nutzerabnahme bleibt Wave 3.

### [~] R-008 Fokus und mobile Wochenansicht

Fokusindikator, Forced-Colors-Fallback, ausreichende Zielgrößen und mobile Wochenliste sind implementiert. 400-%-Zoom/Screenreader-Abnahme bleibt R-018.

### [x] R-009 Zugänglicher Entsperrdialog statt `window.prompt`

Der Entsperrflow verwendet einen eigenen zugänglichen Dialog mit beschriftetem Eingabefeld, Fehlerstatus, Anzeigen/Verbergen, Abbrechen, Fokusmanagement und Session-Lock. `window.prompt` wurde aus diesem Kernpfad entfernt. Regressionstests sichern den Flow ab.

### [x] R-014 Fehlerseiten und API-Konsistenz

Umgesetzt:

- zentrale strukturierte JSON-Fehlerantworten
- stabile Fehlercodes einschließlich MFA-Codes
- Korrelations-ID in API-Antworten/Logging
- eigene Fehlerhandler statt Stacktrace-Ausgabe an Clients
- Client kann neuen Vertrag und Legacy-Fehler lesen

Kanonischer Vertrag ist in `docs/API.md` und `core/api/openapi_v1.yaml` dokumentiert.

### [x] R-022 Web-Design-Parität mit Client (BOS/öffentlicher Dienst)

Web-PWA übernimmt die kanonischen Client-Design-Tokens (Blau-Identität,
Prioritäts-/Statusfarben, 48px Touch-Ziele, ruhige Flächen mit Rand statt
schwerer Schatten). Orientierung: Rettungsdienst / Feuerwehr / Polizei /
öffentlicher Dienst – feldlesbar, nicht marketinglastig. Manuelle
Umgesetzt in PR #62 (CI Django/Docker grün). Browser-/Kontrastabnahme bleibt Teil R-018.

## Wave 2 – Betrieb und Lieferkette

### [~] R-010 Least-Privilege-Backuprolle

Dauerhafte Rolle `rwsth_backup` besitzt nur die für Dumps notwendigen Leserechte; Web läuft als `rwsth_app`. Restore mit Owner-Rechten ist explizit/kurzlebig. Offen bleiben verschlüsseltes Offsite-Ziel und regelmäßig nachgewiesener Restore (R-017).

### [x] R-011 Gemeinsames Rate Limiting und Proxy-Vertrauen

DB-basiertes `RateLimit`-Model mit `select_for_update`, gehashte Schlüssel über `RATELIMIT_KEY_SALT` und explizites `TRUSTED_PROXY` für `X-Forwarded-For`. Regressionstests verhindern triviale Proxy-/Worker-Umgehung.

### [~] R-012 CI-/Supply-Chain-Gates

Vorhanden sind u. a. Python-Compile, JavaScript-Syntax, Django-Migrationscheck, `check --deploy`, Tests und isolierter PostgreSQL/Docker-Pfad. Clientseitig existieren Flutter-/Android-/iOS-/Dependency-Security-Gates und SBOM-Artefakte. Die Server-CI installiert nun ausschließlich `requirements.lock` mit verpflichtender SHA256-Hash-Verifikation; ein fehlender oder nicht passender Lock-Eintrag bricht den Job ab. Der Docker-Builder nutzt denselben Lockfile-Pfad und verweigert Installationen ohne passende Hashes.

Noch offen/zu vertiefen:

1. Ruff Format/Lint mit dokumentierter Baseline. Der erste abgegrenzte Gate-Schritt
   ist umgesetzt: Ruff wird aus `requirements-ci.lock` mit SHA256-Hashes
   installiert. Seit Dezember 2026 (nach 0.28.2) stehen die Regeln nur noch in
   `ruff.toml` (CI und pre-commit gleich, pre-commit ohne black/isort/flake8):
   E4/E7/E9, `F`, `W`, Bugbear (`B`), Bandit-Sicherheitsregeln (`S`, SAST im
   Servercode; Tests nur davon ausgenommen), Django (`DJ` ohne DJ008/DJ012),
   pyupgrade (`UP`), `C4`, `PIE`, `PLE`, `T10`/`T20` und weitere fehlerfreie
   Gruppen. Altbestand bereinigt (u. a. `fields = "__all__"` im Admin-Formular
   der Desinfektionsmittel, Ausnahmeketten, stummes `except … pass`); jede
   verbleibende Ausnahme steht mit Begründung im Code oder in `ruff.toml`.
   Zusätzlich laufen mypy mit django-stubs (`mypy.ini`, 35 Altmodule als
   schrumpfende Liste, Vertrag in `core/test_quality_gates.py`) und die
   Testabdeckung mit Mindestwert 88 % (`.coveragerc`, 0.29 C). Die Tests für
   Wachalltag-API und Lager erhöhen die Abdeckung von Zeilen und Zweigen unter
   SQLite von 87,96 % auf 88,70 % (2.618 Tests, 80 übersprungen, vier erwartete
   Fehlschläge im Lager). Der Anwendungsbetrieb bleibt unverändert. Offen:
   `ruff format`, Importsortierung (`I`), `SIM`/`PL`/`RUF`/`DTZ`, strikteres
   mypy und Ruff auch für `scripts/`.
2. Ein reproduzierbarer Python-Dependency-Scan ist umgesetzt: `pip-audit` wird
   als CI-Werkzeug über `requirements-audit.lock` mit SHA256-Hashes installiert und
   mit `--strict` gegen die CI-Umgebung ausgeführt. Container-Scan sowie
   CodeQL/SAST, Secret-Scanning und SBOM-/Provenance-Artefakte bleiben getrennte
   Folge-Gates; dieser Schritt behauptet deren Abdeckung nicht.
3. Der CI-Docker-Job scannt das gebaute Server-Image nun mit einer auf Commit-SHA
   fixierten Trivy-Action auf HIGH/CRITICAL-Schwachstellen. Ungefixte Findings
   werden nicht als behoben behauptet, sondern bleiben wegen der begrenzten
   Aussagekraft des Upstream-Fixes explizit ausgenommen.
4. CodeQL/SAST und Secret Scan: CodeQL ist umgesetzt (`.github/workflows/codeql.yml`,
   Python, JavaScript und Workflows, Abfragesatz `security-extended`, bei jedem
   PR, auf `main` und wöchentlich). Funde sperren den Merge erst mit einer
   Regel für Code-Scanning-Ergebnisse im Branch-Schutz. Secret Scanning und
   Push Protection sind im Repository noch ausgeschaltet (Einstellung unter
   Settings → Code security; für öffentliche Repositorys kostenlos).
5. Server-SBOM + Build-Provenance: umgesetzt im Workflow (Dezember 2026).
   `publish-image.yml` und `refresh-images.yml` veröffentlichen App-, Backup- und
   db-Image mit BuildKit-SBOM (SPDX) und SLSA-Provenance (`mode=max`) im
   Image-Index, signieren den Index-Digest schlüssellos mit cosign, legen eine
   GitHub-Attestation (Build-Provenance) an und prüfen die Signatur im selben
   Job mit `cosign verify` gegen die Workflow-Identität
   (`.github/actions/sign-image`). Beleg steht aus, bis der erste Tag-Lauf grün
   ist; danach Prüfbefehle in `docs/OPERATIONS.md` („Images prüfen“).
   `[~]` 0.29 C – `staffeta update` und `auto-update` prüfen vor dem Umschalten
   die Signaturen (Skripttests mit Attrappen in `core.test_docker_install`).
   cosign läuft als Container `ghcr.io/sigstore/cosign/cosign:v3.1.5` per Digest.
   Offen bleiben die Probe gegen veröffentlichte, signierte Images (nach dem
   nächsten Tag- oder Neubau-Lauf) und die Festlegung des SBOM-Scanners per Digest.
6. Browser-Smoke-Test, CSP-Konsole und Axe-Core
7. Django-Suite gegen PostgreSQL in Version und Konfiguration des db-Images
   (Job `django-postgres`) mit Update vom letzten Release mit Musterdaten –
   umgesetzt in 0.27. Die Migration von null mit den Rollenrechten prüft
   weiterhin der Docker-Job über den Dienst `migrate`.

Actions und Images weiterhin auf unveränderliche SHAs/Digests pinnen.

### [x] R-013 Push-Outbox

Externe Push-Aufrufe laufen nicht mehr im Gunicorn-Fachrequest. `PushOutbox` speichert deduplizierte Jobs; der Worker verarbeitet Retry/Backoff, entfernt ungültige 404/410-Subscriptions und besitzt begrenzte Aufbewahrung/Cleanup. Betriebsmonitoring der Queue bleibt R-016.

## 0.16 Wachalltag – Integrationsstatus

### [x] Persistente Demo-Parität

Server und Client besitzen denselben produktiven Kernvertrag für:

- Mängel + Ereignis-/Audit-Verlauf
- authentifizierte Mängelfotos
- Fahrzeug-/Gerätestatus
- Schlüssel-/Pool-Ausgabe
- Übergabe-Quittierung
- wiederkehrende Checklisten
- leichte Stationsauswertung
- token-/servergebundenes Offline-Lesen im Client

### [x] Mobile Source of Truth

`Katschko-IT/Wachbuch-Client` ist die kanonische Flutter-/iOS-/Android-Quelle. Der historische `clients/wachbuch-mobile/`-Spiegel im Server-Repo darf nicht zurückpubliziert werden; das frühere Force-Publish-Skript ist deaktiviert.

### [x] Request-Wiederholung / Datenintegrität

Nicht-idempotente Client-Mutationen wie Token-Erzeugung, Mangelanlage, Foto-Upload, Asset-/Inventar-Stammdaten und Checklistenabschluss werden nicht automatisch erneut gesendet. Sichere Reads bzw. serverseitig idempotente Zustandsoperationen dürfen Retry verwenden.

### [~] Post-Merge-Hardening

PR #54 schließt zwei in der Nachkontrolle gefundene Edge Cases:

- stark überfällige wiederkehrende Checks werden nach Abschluss entlang ihrer Kadenz bis zur ersten zukünftigen Fälligkeit fortgeschrieben
- Bilder werden zusätzlich zu MIME/Signatur mit Pillow vollständig validiert und auf 25 Megapixel begrenzt
- Owner-Zuordnung verlangt aktiven Django-User plus aktive Stationsmitgliedschaft

Status erst nach grünem finalem PR-Head auf `[x]` setzen.

### [x] R-023 Review-Findings 2026-08-20

Ursache: Vibe-P0-P3-Commits auf `main` (gebrochene CI, unauthentisierte Metriken)
plus offene Invarianten aus dem Dual-Repo-Review.

Umgesetzt:

- Vibe-Commits `9bfb3d8`/`a36936b` zurückgenommen (Dockerfile slim-bookworm, kein
  `/metrics/`, kein django-ratelimit neben R-011).
- **S1** Registrierungsliste, Ablehnung, Freigabe-Dropdown und Zähler bleiben an
  `request.membership.station` gebunden.
- **S2** Audit-Diffs für Zahlungs-/URL-Freitexte speichern nur `changed`.
- **S4** Müllkalender-Hosts brauchen `FEED_ALLOWED_HOSTS` (Form + Fetch).
- **C2** `DELETE /api/v1/token/` widerruft das vorgelegte App-Token.

Nachweise: `makemigrations --check`, 264 Django-Tests (darunter die neuen
Negativtests), `check --deploy` ohne neue Fehler, GitHub-Job `django` und
`docker` auf dem PR-Head grün. Client-Logout liegt im parallelen Client-PR.

### [x] R-024 CSP-/Registrierungs-Nachzügler 2026-08-20

Ursache: Review-Nachkontrolle nach R-023. `connect-src https:` erlaubte beliebige
HTTPS-Origins; Push-JSON lag ohne `json_script` im Template; Registrierungen
ohne Wunschwache erschienen in keiner Ablehnungsliste, aber im Freigabe-Dropdown
jeder Station.

Umgesetzt:

- Push-Konfiguration über Djangos `json_script:"push-config"`.
- `connect-src` nur `'self'` plus Hosts aus `PUSH_ALLOWED_ENDPOINT_HOSTS`.
- Wunschwache ist Pflicht; Pending ohne Station bleibt stationsübergreifend unsichtbar.

Nachweise: `makemigrations --check`, 269 Django-Tests (1 skipped),
`check --deploy` ohne neue Fehler, GitHub-Jobs `django` und `docker` auf dem
PR-Head grün.

### [~] R-025 Zwei-Repo-Review und Debugging 2026-10-22

Ursache: Die Fachmodule aus 0.23.0 (MPG, Lager, Fuhrpark, Orga, „Mehr“) kamen
direkt auf `main`, ohne CI-Lauf. Der Django-Testclient ignoriert die CSP, daher
blieben Inline-Skripte, `on…=`-Handler und `style`-Attribute unbemerkt, die der
Browser unter `script-src 'self'; style-src 'self'` blockiert. Dazu rote
CI-Gates (Ruff, i18n, sechs Tests) und zwei Brüche im Client-API-Vertrag.

Umgesetzt (Details: [`REVIEW-2026-10-22.md`](REVIEW-2026-10-22.md)):

- CSP-konforme Templates: Verhalten über `data-*` in `core/static/core/ui.js`,
  Gestaltung in `modules.css`; Regressionstest `core/test_csp_templates.py`.
- Scanner leiten nur noch auf dieselbe Origin; Kamera per Permissions-Policy
  nur auf den drei Scanner-Seiten (`camera=(self)`).
- Display-SSE: begrenzte Laufzeit, Widerruf beendet laufende Streams.
- Fahrzeug-Auto-Freigabe atomar und auditiert.
- Tests netzwerkdicht (`core/test_runner.py`), Geocoding fällt nur bei
  Nichterreichbarkeit auf Standardkoordinaten zurück.
- API: Fehlercodes für 409/413/415, Token-Widerruf ohne aktive Mitgliedschaft,
  PDF-Anhänge über die API.
- i18n-Katalog vollständig (DE/EN), zerstückelte Sätze als `blocktranslate`.
- Client: Kaffeekasse/Checklisten lesen die echten Serverfelder.

Nachweise: 935 Django-Tests grün (2 skipped), Ruff-Baseline, `node --check`,
i18n-Check, `makemigrations --check`, `check --deploy`; Browserlauf
(Playwright/Chromium) ohne CSP-Verstöße auf allen Modulseiten; Client
`flutter analyze` ohne Befund, 314 Flutter-Tests grün.

Offen bis `[x]`: GitHub-Jobs `django`/`docker` auf dem PR-Head, manuelle
Prüfung der Scanner auf einem echten Gerät über HTTPS.

### [~] R-026 Gesamtreview und Fertigstellung 2026-10-24

Ursache: Vier unabhängige Prüfungen (Server-Sicherheit, Docker/Installation,
Client↔Server-Vertrag, UI/UX) auf Server 0.24.0 und Client 1.0.0+12. Details
und Befundliste: [`REVIEW-2026-10-24.md`](REVIEW-2026-10-24.md).

Umgesetzt (Server-Fixes, Branch `fix/review-2026-10-24`):

- S1 `MFA_REQUIRED` wird für Web-Sitzungen per Middleware durchgesetzt; auch die
  Terminal-Kopplung gibt ohne zweiten Faktor kein App-Token aus.
- S2 Dienstkonto „Wachenterminal“ ist kein Leser von Neuigkeiten und kann
  nicht quittieren.
- S3 Admins koppeln keine Handys für Personen mit (Pflicht-)MFA.
- S4 Fehlversuche am Terminal werden unter Zeilensperre gezählt.
- S5 Client-IP hinter dem Proxy aus dem rechten `X-Forwarded-For`-Eintrag,
  auch für django-axes; API-Rate-Limits pro Person, `Retry-After`.
- S6 Web-Abschluss einer Checkliste schaltet das Intervall weiter.
- S7 Web-Upload an Mängeln mit denselben Grenzen wie die API.
- S8/S9 Nicht-Objekt-JSON und unmögliche Datumswerte liefern 4xx statt 500.
- S10 Terminal-Bezeichnungen nicht mehr als Freitext im Audit.
- S11 Mängel fachlich sortiert und paginiert (vorher konnten 200 erledigte
  Mängel alle offenen aus der App verdrängen).
- S12/S13 Kalender mit laufenden Terminen und `description`, Kaffeekasse mit
  `scope`.

Nachweise: `core/test_review_2026_10_24.py` (24 Regressionstests), volle
Suite 1031 Tests grün, Ruff-Baseline, `makemigrations --check`.

Ebenfalls umgesetzt: Client-Fixes C1–C11, Docker-Installation mit einem
Befehl, Verkehrslage je Wache, Redesign „Wachbuch Klar 2“ (Web und App),
Ende-zu-Ende-Test gegen die Docker-Installation (Browser 23/23; dabei die
blockierte Kontoaktivierung gefunden und behoben).

Offen bis `[x]`: GitHub-Jobs auf dem PR-Head, veröffentlichtes Release mit
Images auf GHCR, Abnahme auf echter Hardware (Pi, Handy im Wachen-WLAN).

## Wave 3 – Pilot- und Produktionsabnahme

### [ ] R-015 Externe ASVS-L2-Prüfung und Penetrationstest

Schwerpunkte: Rollen-/Stationsisolation, Auth/MFA/Passkeys, API-Tokens, SSRF, PWA-/Mobile-Cache, Upload, E2EE-Schnittstellen, CSP und Admin-Grenzen.

### [~] R-016 Monitoring und Incident-Probe

Health, Fehlerquote, Queue/Worker, DB, Backupalter, Zertifikate, Speicher und ungewöhnliche Auth-Fehler alarmieren. Incident-Runbook praktisch üben.

Stand 0.27 (Paket D1): `wachwerk-health` prüft im Internet, im Wachen-Netz und auf dem Pi Erreichbarkeit, Dienste (inkl. notify-worker), Fehlerquote, Backupalter, Offsite-Kopie, Wiederherstellungsprobe, Platte und Updates. Meldung über Banner, Posteingang der Master-Admins, E-Mail, Signal und optional `PING_URL`; Statusdatei nur lesend in `web`/`notify-worker` (`core/host_health.py`, `docs/BETRIEB-PI-LAN.md`). Belegt durch `core.test_hetzner_scripts`, `core.test_lan_scripts`, `core.test_host_health`. Umgesetzt (Unveröffentlicht): ungewöhnliche Auth-Fehler (`core/host_health.py`, `auth_health_problems` / `notify_auth_health`) über `django-axes` und ausgeschöpfte API-Token-Ratenbegrenzungen mit konfigurierbaren Schwellenwerten, ohne Benutzernamen oder IP-Adressen in den Meldungen. Offen: geübtes Incident-Runbook, Ausfallprobe auf echter Pi-Hardware (`docs/PI-ABNAHME.md` §8a); `web`/`proxy`/`db` ohne Internet nur lokal sichtbar und nicht Teil des 15-Minuten-Ziels (offene Betreiberentscheidung, Alternative Fehlerseite im `proxy`; `docs/BETRIEB-PI-LAN.md`, „Offene Fragen“).

### [ ] R-017 Verschlüsseltes Offsite-Backup und Restore-Nachweis

RPO/RTO festlegen; automatisierter Restore in isolierter Umgebung; Ergebnis und Backupalter sichtbar. Lokales Kurzzeit-Backup allein reicht nicht.

### [~] R-018 Barrierefreiheitsabnahme

Begonnen (0.28): Der CI-Job `a11y` (`tests/a11y/run-axe.js`) prüft die
Hauptseiten jeder Rolle mit axe-core (WCAG 2.0/2.1/2.2 A und AA) hell, dunkel
und mit dem Umschalter der App und schlägt bei Funden der Schwere critical oder
serious fehl; dazu das Wand-Display bei 1920x1080 und 1280x720 und das
Mangelformular bei 390x844 ohne seitliches Scrollen. Das ersetzt die folgenden
manuellen Prüfungen nicht:

- Tastatur und 400-%-Zoom
- Reflow bei 320 CSS-Pixel
- NVDA/JAWS unter Windows
- VoiceOver auf iPhone/iPad
- Kontrast, Fokus, Fehler, Auth/MFA, Tabellen, Dialoge
- reale Nutzer aus dem Wachbetrieb

### [ ] R-019 Last- und Resilienztest

Gunicorn/DB-Grenzen, große Teams, Chat-/Auditwachstum, Feedfehler, langsame Pushziele, parallele Fachmutationen, Neustart während Migration und Wiederanlauf nach DB-Ausfall prüfen.

## Wave 4 – stärkeres E2EE-Vertrauensmodell

### [~] R-027 Review und Testbetrieb 2026-12-24

Review beider Repositories in fünf Durchgängen; Befunde und Stand in
[`REVIEW-2026-12-24.md`](REVIEW-2026-12-24.md). Nachweis: Regressionstests je Befund,
Changelog 0.29.0 und Client 1.3.0.

Offen:

- APP-08 (Rückfragen zu Übergaben in der App), APP-12 (übersetzte Fehlertexte),
  APPSEC-12 (Exportangabe bei Apple, Betreiber)
- Ausnahme für Pillow in `.github/pip-audit-ignores.toml` endet am 22. Januar 2027
- Geräteabnahme: Updater, Push, Kamera und Video auf echten Android- und iOS-Geräten
- Testbetrieb nach [`FAHRPLAN-TESTBETRIEB.md`](FAHRPLAN-TESTBETRIEB.md); R-015 bleibt
  Voraussetzung für echte Daten

### [~] R-020 Schlüsselverifikation und unabhängiger Client

Teilweise umgesetzt (Fingerprint-/Sicherheitsnummern sichtbar), Rest offen:

- **umgesetzt** – sichtbare Schlüssel-Fingerprints im Chat (R-020 Teil 1) und
  eine Sicherheitsnummer im Web-Crypto-Setup (R-020 Teil 3). Vergleich „Nummern
  gleich = Schlüssel echt" ist damit möglich.
- **umgesetzt (0.29.0, App 1.3.0)** – Sicherheitsnummer mit QR-Code im gleichen Format in
  Web und App, Warnung und Sendesperre bei geändertem Schlüssel, Hinweis an Konto und
  Kollegen ([ADR 0004](adr/0004-schluesselvertrauen-im-chat.md)).
- **offen** – nachvollziehbares Schlüsselverzeichnis, Absendersignatur für Nachrichten.
- **offen** – signierter nativer Client mit reproduzierbaren Builds.
- **offen** – Migration/Backup-Beschreibung bei Schlüsselwechsel.
- **offen/extern** – unabhängige Abnahme (siehe `docs/WAVE-3-READINESS.md`).

Erst nach diesen Restpunkten darf ein Schutzversprechen gegen einen aktiv
böswilligen Serverbetreiber erwogen werden.

## Bekannter Backlog (nicht blockierend, dokumentiert)

- **Redis scheinbar ungenutzt / Volume ohne Funktion:** `docker-compose.yml`
  deklariert ein Named Volume `redis-data`, der `redis`-Service läuft aber
  bewusst nicht-persistent (`--save "" --appendonly "no"`). Das Volume hat
  damit keine Funktion und sollte entfernt **oder** mit Begründung versehen
  werden. Zusätzlich ist der diskrete `REDIS_HOST/PORT/DB/PASSWORD`-Fallback in
  `config/settings.py` nur ein Local-Dev-Pfad; in Compose wird `REDIS_URL`
  direkt gesetzt, sodass der Fallback im Betrieb nicht greift.
- **AppVersion.parsed_changelog:** Eine Umstellung auf `cached_property` ist
  ein offener Optimierungspunkt, keine Voraussetzung der Releaseabnahme.
- **Client UpdateService:** Netzwerk-Retry bleibt als nicht blockierender
  Backlog offen; das 24-Stunden-Intervall ersetzt keine Retry-Strategie.
- **R-015 bis R-019:** Pentest, Monitoring-/Incident-Probe, Offsite-Restore,
  Accessibility und Last-/Resilienztest benötigen die externen bzw. echten
  Betriebsabnahmen aus `docs/WAVE-3-READINESS.md`.
- **Client PR67 / R-020:** App-QR, persistierte Verifikation und App-Key-Change
  sind umgesetzt, aber noch nicht extern abgenommen. Web-QR und Warnung bei
  Schlüsselwechsel kamen mit 0.29.0. Die bloße Gleichheit vom Server
  gelieferter Fingerprint-Strings ist kein unabhängiger Schlüsselnachweis.

## Nachprüfung 2026-10 – Server 0.21.0

Separate Reparatur der von Large 4 gemeldeten und durch Gemini/DeepSeek
gegengeprüften Fälle; keine pauschale Produktions- oder Sicherheitsfreigabe.
Details und Abnahmebelege: `docs/REVIEW-REMEDIATION-2026-10.md`.

- [~] L4-R1: HTTP-Weiterleitungen der Verkehrs-/NINA-Fetcher blockieren; URL-Port und Userinfo prüfen.
- [~] L4-R2: Web-Krypto-Setup weist nicht-objektförmiges JSON und nicht konvertierbare KDF-Iterationen mit 400 statt 500 zurück.
- [~] L4-R3: Upload-Fehlermeldung nennt das tatsächliche 5-MiB-Eingabelimit, ohne das 2-MiB-Bildbereinigungsziel zu ändern.
- [~] L4-R4: Ungültige RSS-Artikel-URLs/Ports verwerfen statt Quellenimport abzubrechen.
- [~] L4-R5: ICS-TZID einschließlich quoted IANA-Zone beachten; unbekannte Zone nicht still durch Ortszeit ersetzen.

## Nachprüfung 2026-12 – Server 0.28.1

Befunde eines Reviews vom 17. Dezember 2026 auf `main` (`ab82d8b`); keine
Produktions- oder Sicherheitsfreigabe. Status `[x]` erst nach grünem PR-Head
einschließlich `django-postgres`.

- [~] D12-R1 (Nachzügler zu R-011): `POST /api/v1/token/` zählt zusätzlich je Adresse (30 je Minute), bevor der Zähler je Adresse und Benutzername greift. Ursache: Der Schlüssel `Adresse|Benutzername` gab jedem neuen Namen einen frischen Zähler und eine eigene Zeile in `RateLimit`. Nachweis: `core.test_rate_limit.TokenEndpointAddressLimitTests`. Grenze: Die Web-Anmeldung (`/anmelden/`) hat weiterhin nur die Sperre je Konto und Adresse von django-axes.
- [~] D12-R2: Zeitabhängiger Test `test_alert_body_names_time_and_first_three_problems` (Fehlschlag zwischen 0:00 und 0:10 Uhr) prüft mit fester Uhrzeit; eigener Test für den Beginn am Vortag (`core.test_host_health.NotificationTests`).

## Agenten-Handoff

Bei jeder Fortsetzung zuerst `AGENTS.md`, diese Roadmap, `docs/API.md` und `docs/CLIENT.md` lesen. Keine Mobile-Änderung im historischen Server-Mirror beginnen. Sicherheits- oder Betriebsänderungen erhalten eine Roadmap-ID bzw. einen klar abgegrenzten PR mit Ursache, Risiko, Umsetzung, negativen Tests, Betriebsauswirkung, Rollback und verbleibenden Grenzen.
