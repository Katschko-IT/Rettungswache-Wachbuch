# ADR-0001: Modulgrenzen für `core`

- **Status:** Angenommen
- **Datum:** 18. Dezember 2026
- **Bezug:** [`ROADMAP.md`](../ROADMAP.md) (Version 0.29, Teil B), [`ARCHITECTURE.md`](../ARCHITECTURE.md)

## Kontext

Die gesamte Fach- und Betriebslogik von Staffeta liegt seit Projektbeginn in einer einzigen Django-App `core`. Mit dem Funktionsausbau bis Version `0.28.2` ist diese App stark gewachsen (gemessen am Stand `0.28.2` + `main` vom 18. Dezember 2026):

- **Umfang von `core/` gesamt:** 374 Python-Dateien mit 94.718 Zeilen
  - Produktivcode (ohne Tests und Migrationen): 163 Dateien, 46.351 Zeilen
  - Tests (`core/tests.py` und `core/test_*.py`): 124 Dateien, 42.349 Zeilen
  - Zusammen ohne Migrationen: 287 Dateien, 88.700 Zeilen
  - Migrationen (`core/migrations/0001_initial.py` bis `0083_safety_module.py`, inklusive dreier Parallel-/Merge-Migrationen bei `0017`, `0019` und `0022`): 86 Migrationen (87 `.py`-Dateien inklusive `__init__.py`), 6.018 Zeilen
- **Datenmodell:** 98 Django-Modelle in einer einzigen App `core` – davon 46 Modelle direkt in `core/models.py` (1.884 Zeilen) und 52 Modelle verteilt auf 16 weitere Module (15 `*_models.py`-Dateien sowie `core/site_profile.py`).
- **Große Sammeldateien:** `core/models.py` (1.884 Z.), `core/views.py` (1.687 Z.), `core/forms.py` (1.414 Z.), `core/masterdata_import.py` (2.084 Z.), `core/data_catalog.py` (1.593 Z.), `core/api/views.py` (1.383 Z.), `core/tests.py` (3.146 Z.).
- **Schutz- und Nachweisgrenzen:** 27 Nachweis-Modelle in `core/evidence.py` (`EVIDENCE_MODELS`, alle per `PROTECT` verknüpft) sowie 16 append-only Tabellen mit `REVOKE UPDATE, DELETE` für die Anwendungsrolle `rwsth_app` in `core/management/commands/grant_database_access.py`.

Diese Monostruktur bremst die Weiterentwicklung spürbar:

1. **Hohe Kopplung:** Querverbindungen zwischen Fachbereichen (z. B. zwischen Checklisten, Fuhrpark, Medizingeräten, Mängeln und Benachrichtigungen) entstehen ungeprüft durch direkte Modell- und View-Importe innerhalb derselben App.
2. **Langsame Reviews und Tests:** Änderungen in einem Fachbereich berühren häufig zentrale Dateien (`core/models.py`, `core/views.py`, `core/forms.py`, `core/urls.py`).
3. **Lineare Migrationskette:** Alle 86 Migrationen laufen über ein gemeinsames `app_label` (`core`), sodass parallele Datenmodelländerungen häufiger zu Migrationskonflikten führen.
4. **Fehlende maschinelle Prüfung:** Modulgrenzen existieren bislang nur als Dateinamen-Konvention (`fleet_*`, `mpg_*`, `warehouse_*`, `safety_*`, `wiki_*`), nicht als in der CI geprüfter Import-Vertrag.

## Entscheidung

`core` wird schrittweise in einen **modularen Monolithen** mit klaren Django-Apps auf vier Ebenen aufgeteilt. Die Anwendung bleibt ein gemeinsames Python-/Django-Projekt mit einer gemeinsamen PostgreSQL-Datenbank und einem gemeinsamen Container-Deployment.

### Zielbild: Ebenen und Apps

```mermaid
flowchart TD
    E3["Ebene 3: Oberflächen & Betrieb<br/>(terminal · api · operations · demo)"]
    E2["Ebene 2: Fachmodule<br/>(wachalltag · calendar · checklists · fleet · mpg · warehouse · orga · wiki · coffee · safety · chat)"]
    E1["Ebene 1: Querschnitt<br/>(accounts · notifications · defects)"]
    E0["Ebene 0: Kern<br/>(core)"]

    E3 --> E2
    E3 --> E1
    E3 --> E0
    E2 --> E1
    E2 --> E0
    E1 --> E0
```

| Ebene | App | Inhalt (heute in `core`) |
|---|---|---|
| **0 – Kern** | `core` (bleibt) | `Station`, `Membership`, `UserProfile`, `AuditEvent`, `RateLimit`, `InstallationSetup`, `AppVersion`, `DataProtectionOfficer`, `SiteProfile`, `IntegrationConfig`; dazu `evidence.py`, `access.py`, Middleware, Fehlerbehandlung (`errors.py`), Sprache (`i18n.py`), Verschlüsselung im Ruhezustand (`crypto_at_rest.py`), Einrichtungsstand |
| **1 – Querschnitt** | `accounts` | TOTP, WebAuthn-Passkeys, QR-Anmeldung, API-Tokens, Registrierung, Einladungen und Aktivierung |
| | `notifications` | Posteingang (`UserNotification`), Web-Push (`PushSubscription`, `PushOutbox`), App-Geräte (`MobilePushDevice`), Fristen-Erinnerungen, `WorkerJobState` (Signal-Modelle entfallen in 0.29 Teil A) |
| | `defects` | Mängel (`Defect`), Mangelverlauf (`DefectEvent`) und Anhänge (`DefectAttachment`) |
| **2 – Fachmodule** | `wachalltag` | Übergaben mit Revisionen, Lesebestätigungen und Anhängen; Tagesaufgaben; Pinnwand; Neuigkeiten; Geräte & Schlüssel; Bestandspflege |
| | `calendar` | Kalendertermine, Müllabfuhr, Feiertage, Geburtstage, ICS-Feed |
| | `checklists` | Checklisten, Prüfläufe, Zwischenstände und Prüfintervalle |
| | `fleet` | Fuhrpark, Fahrzeuge, Fahrzeugübernahme, Desinfektionsstufen und -protokolle mit Einwirkzeit |
| | `mpg` | Medizingeräte, MP-Buch, Prüfungen (STK/MTK/DGUV), Funktionskontrollen, Einweisungen |
| | `warehouse` | Lagerorte, Artikel, Chargen (FEFO), Kühlware, Lagerbewegungen und Rückrufe |
| | `orga` | Dienstanweisungen mit Versionen und Lesebestätigung, Telefonbuch/Kontakte |
| | `wiki` | Wachen-Wiki mit Artikeln und Revisionen |
| | `coffee` | Kaffeekasse mit Kassenbuch, Teilnehmenden und Kassenbewegungen |
| | `safety` | Arbeitssicherheit mit Unterweisungen, Revisionen, Terminen und Teilnahmebestätigungen |
| | `chat` | E2EE-Wachenchat, Gruppenchat, Privatchat, sichere Post und Schlüsselidentitäten |
| **3 – Oberflächen & Betrieb** | `terminal` | Wachen-Display, Display-Links, Wachenterminal, Sperrbildschirm, Wetter, Verkehr, Feeds |
| | `api` | Versionierte Token-API (`/api/v1/`, ohne eigene Modelle) |
| | `operations` | Diagnose, Fehlerereignisse, Host-Health, Datenkatalog, Datenflüsse, Stammdaten-Import, Altdatenbereinigung, Hilfe, Rückmeldungen |
| | `demo` | Demo-Daten und Demo-Sandbox (`DemoSandbox`, `DemoDailyStat`) |

### Verbindliche Kommunikationsregeln

1. **Abhängigkeiten nur nach unten:** Höhere Ebenen dürfen tiefere Ebenen importieren (`3 → 2 → 1 → 0`), niemals umgekehrt.
2. **Schmale Modulschnittstellen:** Fachmodule auf Ebene 2 kommunizieren miteinander ausschließlich über `services.py` des angesprochenen Moduls – niemals über dessen `views.py`, `forms.py` oder interne Hilfsfunktionen.
3. **Keine Fachimporte in `notifications`:** `notifications` (Ebene 1) importiert keine Fachmodule. Fachmodule melden ihre Fristquellen beim App-Start über eine Registrierung in `apps.py`.
4. **Isolation von `demo`:** Kein anderes Modul importiert `demo`.
5. **Erhalt aller Invarianten (`AGENTS.md` § 4):** Jede fachliche Abfrage bleibt an `request.membership.station` gebunden; Auditoren erhalten keine fachlichen Freitexte; `core/evidence.py` bleibt die zentrale Prüfstelle für `PROTECT`-Beziehungen; append-only Tabellen behalten ihre `REVOKE UPDATE, DELETE`-Regeln; das Dienstkonto „Wachenterminal“ bleibt auf Alltagsbereiche beschränkt.

## Umzugsweg

Der Umbau erfolgt inkrementell – **genau ein Modul je Pull Request**, strikt getrennt von fachlichen Änderungen (`AGENTS.md` § 5):

1. **Kein Tabellenumbau (`SeparateDatabaseAndState`):**
   - Jedes umziehende Modell behält explizit `Meta.db_table = "core_<modellname>"`.
   - Keine Datenbanktabelle wird umbenannt, kopiert oder neu befüllt; es entstehen keine langen Sperren gegen `lock_timeout=30s` oder `statement_timeout=60s` (`config/postgresql.conf`).
   - Der Umzug erfolgt über zwei koordinierte State-Migrationen: Die aufnehmende App legt das Modell nur im Migrationszustand (`SeparateDatabaseAndState` mit `state_operations`) an, die abgebende App (`core`) entfernt es nur im Zustand (mit einer `dependencies`-Kante auf `<app>.0001_initial`). Fremdschlüssel anderer Modelle wechseln nur im Migrationszustand ihr Ziel.
2. **`django_content_type` und Berechtigungen:**
   - Eine Datenmigration aktualisiert `app_label` in `django_content_type` (und zugehörige `auth_permission`-Einträge) auf die neue App, damit Berechtigungen und Verweise im Django-Admin gültig bleiben.
   - Bestehende Zeilen in `core_auditevent` bleiben als append-only-Verlauf unverändert.
3. **Stabile Außenverträge:**
   - URL-Namen, URL-Pfade, Template-Pfade und JSON-API-Antworten bleiben unverändert.
   - Verweise in `core/evidence.py` (`app_label.Model`) und Tests ziehen im selben PR in die Ziel-App um. `grant_database_access.py` bleibt durch unveränderte `db_table`-Namen lauffähig.
4. **Umsetzungsreihenfolge:**
   - **Version 0.29 (Schritt 1):** Diese ADR, die aktualisierte [`ARCHITECTURE.md`](../ARCHITECTURE.md), die Einrichtung des Import-Vertrags in der CI sowie der Umzug der drei Blattmodule `wiki`, `coffee` und `safety` (nach dem Entfernen der Signal-Felder aus 0.29 Teil A).
   - **Danach bis 1.0 (vor dem Feature-Freeze):** je Release einige Module in der Reihenfolge `warehouse`, `orga`, `defects`, `mpg`, `fleet`, `checklists`, `wachalltag`, `calendar`, `chat`, `terminal`, `notifications`, `accounts`, `operations`, `demo`. Anschließend optionales Zusammenfassen historischer Alt-Migrationen von `core`.
5. **Pflichtprüfungen je Umzugs-PR:**
   - `python manage.py makemigrations --check --dry-run --settings=config.test_settings`
   - Vollständige Testsuite auf SQLite und PostgreSQL (inklusive Update-Probe vom letzten Release mit Musterdaten in der CI)
   - Backup- und Restore-Probe
   - Grüner Import-Vertrag in der CI

## Prüfung: Import-Vertrag

Die Modulgrenzen werden automatisiert in der CI über **`import-linter`** geprüft (reines Entwicklungswerkzeug in `requirements-ci.in`, keine Laufzeitabhängigkeit im Produktions-Image).

- **Schichtenvertrag:** Erzwingt die Abhängigkeitsrichtung Ebene 3 → Ebene 2 → Ebene 1 → Ebene 0 (`core`).
- **Verbotsverträge:**
  - `notifications` importiert keine Fachmodule der Ebene 2.
  - Kein Modul importiert `demo`.
  - Fachmodule auf Ebene 2 importieren keine `views` oder `forms` anderer Fachmodule.
- **Ratschen-Prinzip:** Bereits existierende Querimporte im Ist-Stand werden zu Beginn in einer expliziten Ausnahmeliste (`ignore_imports`) festgehalten. Diese Liste darf mit jedem PR nur kürzer werden; jeder neue unerlaubte Import lässt die CI fehlschlagen.

## Folgen

**Positiv:**
- Kleinere, fachlich abgegrenzte Pull Requests und fokussiertere Testläufe je App.
- Maschinell durchgesetzte Architekturregeln statt rein dokumentierter Konventionen.
- Entlastung von `core/models.py`, `core/views.py`, `core/forms.py` und der linearen Migrationskette.

**Kosten und Risiken:**
- **Übergangszeit:** Bis zum vollständigen Umzug existieren neue Apps und `core` nebeneinander; temporäre `ignore_imports`-Einträge müssen konsequent abgebaut werden.
- **Migrationsdisziplin:** `SeparateDatabaseAndState` mit `dependencies`-Kante auf `<app>.0001_initial` und `ContentType`-Migrationen erfordert sorgfältige Prüfung anhand der PostgreSQL-Update-Probe in der CI.
- **Historische Tabellennamen:** Die physischen Tabellen heißen dauerhaft `core_<modellname>`, auch wenn sie in eigenen Apps liegen. Das ist bewusst akzeptiert und reduziert Risiko sowie Ausfallzeit beim Umzug.

## Verworfene Alternativen

1. **Alles dauerhaft in `core` belassen:** Spart Migrations- und Konfigurationsaufwand, löst aber weder die Kopplung noch das Wachstum der Sammeldateien und der Migrationskette.
2. **Aufteilung in Microservices:** Erzeugt erheblichen Betriebs-, Netzwerk- und Speicher-Overhead (unvereinbar mit Zielumgebungen wie Raspberry Pi mit 1–2 GB RAM, `install.sh` und Inselbetrieb) und verhindert atomare Datenbanktransaktionen (z. B. Übergabe + `PushOutbox` + Audit oder `PROTECT`-Fremdschlüssel auf Nachweise).
3. **Physische Tabellen beim Umzug umbenennen (`ALTER TABLE RENAME`):** Verursacht unnötige Schema-Sperren beim Update, bricht explizite Tabellennamen in `grant_database_access.py`, Betriebsdokumentation und Backup-Vergleichen, ohne fachlichen Nutzen zu stiften.
