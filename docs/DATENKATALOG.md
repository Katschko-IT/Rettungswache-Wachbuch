# Datenkatalog

Erzeugt – nicht von Hand ändern. Quelle: `core/data_catalog.py`; neu erzeugen mit `python manage.py data_catalog --write`.

Dieser Referenzkatalog nennt alle Module mit den Standardfristen. Für eine Wache (Anlage 1 der Vereinbarung) erzeugt der Betreiber die Fassung mit den dort aktiven Modulen und den eingestellten Fristen:

```bash
docker compose exec -T web python manage.py data_catalog --station auto > datenkatalog.md
```

Die Fristen in diesem Katalog sind die technisch umgesetzten. Verbindliche Fristen legt das Löschkonzept fest (docs/LOESCHKONZEPT.md); dort steht auch der Vorschlag für den Pilot.

## Übersicht

| Modul | Schalter | Personenbezug | Auswertungen mit Personenbezug | Fristen |
| --- | --- | --- | --- | --- |
| [Konten, Anmeldung und Rollen](#modul-konto) | immer aktiv | ja | 2 | Konto, Technische Tabelle, QR-Anmeldung, Zugangsschlüssel, Lücke, Einmalpasswort, Auftrag für eine Konto-E-Mail |
| [Sitzungen und Anmeldeschutz](#modul-anmeldeschutz) | immer aktiv | ja | 0 | Sitzung, Sperrzähler, Anmeldeprotokoll, Rate-Limit-Zähler |
| [Wache, Betreiber und Datenschutzkontakt](#modul-wache) | immer aktiv | ja | 0 | Einstellung, Technische Tabelle |
| [Audit, Fehler und Verwaltungsprotokoll](#modul-audit) | immer aktiv | ja | 1 | Audit, Fehlerereignis, Lücke, Technische Tabelle |
| [Übergaben](#modul-uebergaben) | immer aktiv | ja | 4 | Nachweis, Anhang |
| [Neuigkeiten mit Lesebestätigung](#modul-neuigkeiten) | immer aktiv | ja | 0 | Organisationsdaten, Anhang |
| [Wachen-Wiki](#modul-wiki) | immer aktiv | ja | 1 | Organisationsdaten, Nachweis |
| [Mängel](#modul-maengel) | immer aktiv | ja | 5 | Nachweis, Anhang |
| [Geräte, Status und Ausgabe](#modul-geraete) | immer aktiv | ja | 2 | Organisationsdaten, Nachweis |
| [Kalender](#modul-kalender) | `Station.calendar_enabled` | ja | 0 | Lücke, Zugangsschlüssel |
| [Müllkalender](#modul-muellkalender) | `Station.waste_calendar_enabled` | Freitext möglich | 0 | Abholtermine |
| [Geburtstage (freiwillig)](#modul-geburtstage) | `Station.birthdays_enabled` | ja | 1 | Freiwillige Angabe |
| [Kaffeekasse (freiwillig)](#modul-kaffeekasse) | `Station.coffee_enabled` | ja | 5 | Nachweis, Organisationsdaten |
| [Tagesaufgaben](#modul-aufgaben) | `Station.tasks_enabled` | ja | 4 | Organisationsdaten, Erledigt-Vermerk |
| [Checklisten und Prüfintervalle](#modul-checklisten) | `Station.checklists_enabled` | ja | 6 | Organisationsdaten, Nachweis, Checklisten-Zwischenstand |
| [Meldungen, Verkehr und Wetter](#modul-lage) | `Station.feeds_enabled` | Freitext möglich | 0 | Einstellung, Meldungen |
| [Pinnwand](#modul-pinnwand) | `Station.pinboard_enabled` | ja | 0 | Lücke, Anhang |
| [Wachenchat, Privatnachrichten und Post (E2EE)](#modul-chat) | `Station.chat_enabled` | ja | 1 | Konto, Lücke, Bilder und Videos im Chat, Gemeldete Chatnachricht |
| [Benachrichtigungen und Push](#modul-benachrichtigungen) | immer aktiv | ja | 0 | Lücke, Gerätebindung, Push-Warteschlange, Technische Tabelle |
| [Medizinprodukte (MPBetreibV)](#modul-mpg) | `Station.mpg_enabled` | ja | 3 | Organisationsdaten, Nachweis |
| [Lager und Material](#modul-lager) | `Station.warehouse_enabled` | ja | 2 | Organisationsdaten, Nachweis |
| [Fuhrpark](#modul-fuhrpark) | `Station.fleet_enabled` | ja | 2 | Organisationsdaten, Einstellung, Nachweis |
| [Dienstanweisungen und Telefonbuch](#modul-orga) | `Station.orga_enabled` | ja | 2 | Organisationsdaten, Nachweis |
| [Arbeitssicherheit](#modul-safety) | `Station.safety_enabled` | ja | 0 | Organisationsdaten, Nachweis |
| [Papier-Rückfallebene](#modul-papier) | immer aktiv | keine eigenen Tabellen | 1 | – |
| [Wachen-Display](#modul-display) | `Station.display_enabled` | ja | 0 | Zugangsschlüssel |
| [Wachenterminal](#modul-terminal) | Einstellung TERMINAL_ENABLED | ja | 0 | Zugangsschlüssel, Einstellung, Kopplungscode |
| [Öffentliche Demo](#modul-demo) | Einstellung DEMO_SANDBOX | nein | 0 | Demo-Besuch, Technische Tabelle |
| [Rückmeldungen](#modul-feedback) | Einstellung FEEDBACK_ENABLED | ja | 0 | Rückmeldung |

## Rollen

| Rolle | Bedeutung |
| --- | --- |
| Inhaltsrollen | Mitglied, Schichtleitung, Kassenwart und Master-Admin einer Wache |
| Mitglied | Rolle `member` |
| Schichtleitung | Rolle `shift_lead` |
| Kassenwart | Rolle `cashier`, nur für die Kaffeekasse |
| Master-Admin | Rolle `admin`, Verwaltung der Wache |
| Auditor | Rolle `auditor`, liest nur das Audit-Protokoll, keine fachlichen Freitexte |
| die Person selbst | nur die eigenen Einträge |
| Wachenterminal (Dienstkonto) | gemeinsames Gerät an der Wache, Rolle Mitglied, nur Alltagsbereiche (docs/PI-WACHENTERMINAL.md) |
| Wachen-Display | Bildschirm mit Display-Link, ohne Anmeldung |
| öffentlich | ohne Anmeldung erreichbar |
| Superuser (Django-Admin) | technischer Betrieb unter `/django-admin/`, ohne Bindung an eine Wache |
| System | Hintergrunddienste (housekeeping, worker, Abgleich), keine Person |

## Zugriffswege

| Weg | Bedeutung |
| --- | --- |
| Web | Weboberfläche nach Anmeldung, immer an die eigene Wache gebunden |
| App (API) | App-Zugang über `/api/v1/` mit persönlichem App-Token |
| Wachenterminal | Alltagsmodus am registrierten Terminal unter dem Dienstkonto; geprüft gegen `core/terminal.py` (OPEN_MODE_PATHS) |
| Display | Wachen-Display sowie Sperrbildschirm und Startseite des Wachenterminals: nur Titel, Zählwerte und Ampeln, ohne Anmeldung sichtbar; geprüft gegen die Abfragen von `core/display.py` |
| öffentliche Seite | Impressum, Datenschutz und Anmeldung ohne Konto |
| Export/Datei | CSV-, ICS- oder Druckausgabe |
| E-Mail | Versand über den eingetragenen SMTP-Server (nur wenn eingerichtet) |
| Push | Benachrichtigung an Browser oder App (nur wenn eingerichtet) |
| Django-Admin | aus `admin.site` abgeleitet: Superuser lesen oder ändern ohne Bindung an eine Wache |

## Arten von Feldern

Die Art leitet sich aus dem Datenmodell ab. „Person (Konto)“ ist ein Verweis auf ein Benutzerkonto; „Kontakt/Name“ sind Namen, Telefonnummern, Bankverbindungen oder E-Mail-Adressen als Text; „persönliche Angabe“ sind weitere freiwillige Angaben zu einer Person; „Freitext“ kann alles enthalten, was Menschen eintippen; „Netzwerk/Gerät“ sind IP-Adressen, Browserkennungen oder Geräteadressen; „Geheimnis/Prüfwert“ sind Hashes und Schlüssel, die niemand im Klartext liest. Auswahlfelder werden ohne ihre Werte aufgeführt. Die Spalte Bezeichnung zeigt nur ausdrücklich gesetzte Bezeichnungen.

## Nachweis und Löschschutz

„Nachweis: ja“ heißt: Die Tabelle belegt, wer wann was getan, geprüft oder quittiert hat. Wie lange sie bleibt und ob Staffeta selbst etwas löscht, steht in „Frist technisch“. „append-only (Anwendung)“: Staffeta verweigert jede Änderung und jedes Löschen einer Zeile, Korrekturen sind neue Einträge. „und Datenbankrechte“: zusätzlich darf die Datenbankrolle der App die Tabelle weder ändern noch löschen (PostgreSQL nach `grant_database_access`). „Löschschutz“ sagt, was mit dem Nachweis geschieht, wenn ein verknüpfter Eintrag gelöscht wird, etwa ein Gerät im Django-Admin.

<a id="modul-konto"></a>

## Konten, Anmeldung und Rollen

Anmeldung, Zwei-Faktor-Schutz, Rollen je Wache und App-Zugänge.

- Schalter: immer aktiv
- Bereiche: `/konto/`, `/team/`, `/anmelden/`, `/registrieren/`, `/aktivieren/`, `/abmelden/`, `/sprache/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Teamliste mit Namen, Rollen und Zwei-Faktor-Stand | `team` | Master-Admin | **ja** |  |
| Offene Einladungen mit Namen | `team_invites` | Master-Admin | **ja** |  |

### auth.Group

Django-Gruppen (in Staffeta ungenutzt)

- Lesen: Superuser (Django-Admin)
- Schreiben: Superuser (Django-Admin)
- Zugriffswege: Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `name` |  | Freitext |  |
| `permissions` |  | Verweis |  |

### auth.Permission

Django-Rechte für den Django-Admin

- Lesen: Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `name` |  | Freitext |  |
| `content_type` |  | Verweis |  |
| `codename` |  | Wert |  |

### auth.User

Benutzerkonto: Anmeldename, Name, E-Mail, Passwort-Hash

- Lesen: die Person selbst, Master-Admin, Auditor, Wachen-Display, Superuser (Django-Admin)
- Schreiben: die Person selbst, Master-Admin, Superuser (Django-Admin)
- Zugriffswege: Web, App (API), Display, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Andere Inhaltsrollen sehen Vor- und Nachnamen dort, wo Einträge einer Person zugeordnet sind; der Auditor sieht Namen im Audit-Protokoll; Display und Sperrbildschirm zeigen am Geburtstag Vorname und Anfangsbuchstaben (nur mit Einwilligung).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `password` |  | Geheimnis/Prüfwert |  |
| `last_login` |  | Zeitpunkt |  |
| `is_superuser` |  | Wert |  |
| `username` |  | Kontakt/Name |  |
| `first_name` |  | Kontakt/Name |  |
| `last_name` |  | Kontakt/Name |  |
| `email` |  | Kontakt/Name |  |
| `is_staff` |  | Wert |  |
| `is_active` |  | Wert |  |
| `date_joined` |  | Zeitpunkt |  |
| `groups` |  | Verweis |  |
| `user_permissions` |  | Verweis |  |

### core.AccountMail

Aufträge für E-Mails zum eigenen Konto: Einmalpasswort, Hinweis auf neues Passwort oder neue Adresse

- Lesen: System
- Schreiben: öffentlich, die Person selbst, Master-Admin
- Zugriffswege: E-Mail
- Nachweis: nein
- Frist technisch: mit dem Versand gelöscht, meist nach Sekunden; unzustellbare nach 20 Minuten (Passwort vergessen) bzw. 24 Stunden (Hinweise)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Enthält kurz die Eingabe aus „Passwort vergessen?“ oder die bisherige E-Mail-Adresse, nie das Einmalpasswort.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `kind` |  | Auswahl |  |
| `user` |  | Person (Konto) |  |
| `address` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `attempts` |  | Wert |  |
| `next_attempt_at` |  | Zeitpunkt |  |

### core.ApiToken

App-Zugänge (nur Hash und Präfix gespeichert)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: gilt bis Ablauf oder Widerruf; widerrufene und abgelaufene Einträge bleiben ohne technische Löschung
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `label` |  | Freitext |  |
| `token_prefix` |  | Kennung | erste Zeichen zur Wiedererkennung, kein Geheimnis |
| `token_hash` |  | Geheimnis/Prüfwert |  |
| `scopes` |  | strukturierte Angaben |  |
| `is_active` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `last_used_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |

### core.EmployeeActivation

Einladungen zur Kontoaktivierung (nur Hash)

- Lesen: Master-Admin
- Schreiben: Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `token_hash` |  | Geheimnis/Prüfwert |  |
| `role` |  | Auswahl |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |
| `used_at` |  | Zeitpunkt |  |
| `revoked_at` |  | Zeitpunkt |  |

### core.Membership

Rolle einer Person in einer Wache, Funktionen, Abo der Fristen-Erinnerungen

- Lesen: die Person selbst, Master-Admin
- Schreiben: die Person selbst, Master-Admin
- Zugriffswege: Web, App (API), Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Die eigene Rolle sieht jede Person; die Teamliste nur der Master-Admin. Rolle, Zugang und Funktionen setzt der Master-Admin; das Wachenterminal-Konto bekommt keine Funktion. Welche Bereiche der Fristen-Erinnerungen eine Person bekommt und ob zusätzlich per E-Mail (Standard aus), stellt nur die Person selbst unter Mein Konto → Erinnerungen ein.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `role` |  | Auswahl |  |
| `is_mpg_lead` | MPG-Beauftragte/r (§ 13 MPBetreibV) | Wert |  |
| `is_hygiene_lead` | Hygiene / Desinfektor:in | Wert |  |
| `is_material_lead` | Material / Lager | Wert |  |
| `is_fleet_lead` | Fuhrpark | Wert |  |
| `is_safety_lead` | Sicherheit / Arbeitsschutz | Wert |  |
| `remind_fleet` | Erinnerungen: Fahrzeuge | Wert |  |
| `remind_mpg` | Erinnerungen: Medizinprodukte | Wert |  |
| `remind_material` | Erinnerungen: Material | Wert |  |
| `remind_sop` | Erinnerungen: Dienstanweisungen | Wert |  |
| `remind_tasks` | Erinnerungen: Aufgaben und Prüfungen | Wert |  |
| `reminder_email` | Erinnerungen zusätzlich per E-Mail | Wert |  |
| `is_active` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |

### core.OneTimePassword

Einmalpasswort nach „Passwort vergessen?“ (nur Hash)

- Lesen: System
- Schreiben: die Person selbst, Master-Admin, System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: gilt 30 Minuten; gelöscht, sobald ein eigenes Passwort gesetzt ist, sonst nach Ablauf (`housekeeping`). Steht das eigene Passwort nach der Anmeldung noch aus, bleibt der Vermerk bis dahin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Den Klartext sieht nur die Person in ihrer E-Mail. Verschickt der Server keine E-Mails oder fehlt eine eigene Adresse, sieht ihn einmalig der Master-Admin, um ihn persönlich weiterzugeben (Audit).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `code_hash` |  | Geheimnis/Prüfwert |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |
| `used_at` |  | Zeitpunkt |  |
| `change_due` |  | Wert |  |

### core.QrLoginRequest

Anmeldung per QR-Code (Hashes, Status, Herkunft)

- Lesen: System
- Schreiben: die Person selbst, System
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: abgeschlossene oder abgelaufene Vorgänge nach 24 Stunden (`housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `secret_hash` |  | Geheimnis/Prüfwert |  |
| `manual_code_hash` |  | Geheimnis/Prüfwert |  |
| `browser_session_hash` |  | Geheimnis/Prüfwert |  |
| `browser_nonce_hash` |  | Geheimnis/Prüfwert |  |
| `station` |  | Verweis |  |
| `origin` |  | Netzwerk/Gerät | Adresse des anfragenden Browsers |
| `state` |  | Auswahl |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |
| `approved_at` |  | Zeitpunkt |  |
| `consumed_at` |  | Zeitpunkt |  |
| `approved_by` |  | Person (Konto) |  |
| `approved_session_hash` |  | Geheimnis/Prüfwert |  |
| `attempts` |  | Wert |  |
| `check_word` |  | Wert |  |

### core.QrTotpUse

Schutz gegen doppelt benutzte TOTP-Codes

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: abgeschlossene oder abgelaufene Vorgänge nach 24 Stunden (`housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `time_step` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |

### core.RegistrationRequest

Selbstregistrierung mit Wunschwache und Notiz

- Lesen: Master-Admin
- Schreiben: öffentlich, Master-Admin
- Zugriffswege: Web, öffentliche Seite
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `preferred_station` |  | Verweis |  |
| `note` |  | Freitext |  |
| `status` |  | Auswahl |  |
| `created_at` |  | Zeitpunkt |  |
| `reviewed_at` |  | Zeitpunkt |  |
| `reviewed_by` |  | Person (Konto) |  |

### core.TotpDevice

Zwei-Faktor-Schlüssel (TOTP), verschlüsselt gespeichert

- Lesen: die Person selbst
- Schreiben: die Person selbst, Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Der Master-Admin kann den zweiten Faktor zurücksetzen, aber nicht lesen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `secret` |  | Geheimnis/Prüfwert |  |
| `is_confirmed` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `confirmed_at` |  | Zeitpunkt |  |

### core.UserProfile

Sprache und Profilbild

- Lesen: Inhaltsrollen, die Person selbst, Wachenterminal (Dienstkonto)
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Profilbilder sehen Inhaltsrollen derselben Wache und das Wachenterminal (nur Anzeige).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `language` |  | Wert |  |
| `avatar` |  | Datei/Bild | für Inhaltsrollen und am Wachenterminal sichtbar |
| `avatar_content_type` |  | Wert |  |
| `avatar_updated_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.WebAuthnCredential

Passkeys (öffentlicher Schlüssel, Gerätename)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `credential_id` |  | Kennung | Kennung des Passkeys, kein Geheimnis |
| `public_key` |  | Schlüssel (öffentlich) |  |
| `sign_count` |  | Wert |  |
| `device_name` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `last_used_at` |  | Zeitpunkt |  |

<a id="modul-anmeldeschutz"></a>

## Sitzungen und Anmeldeschutz

Sitzungen, Sperre nach Fehlversuchen und Begrenzung der Anfragen.

- Schalter: immer aktiv

### axes.AccessAttempt

Fehlgeschlagene Anmeldungen je Benutzername und IP-Adresse (Sperrzähler)

- Lesen: Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: Django-Admin (lesen, ändern, löschen)
- Nachweis: nein
- Frist technisch: django-axes entfernt den Zähler nach erfolgreicher Anmeldung und nach Ablauf der Sperrzeit (1 Stunde) beim nächsten Anmeldeversuch
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user_agent` |  | Netzwerk/Gerät |  |
| `ip_address` |  | Netzwerk/Gerät |  |
| `username` |  | Kontakt/Name |  |
| `http_accept` |  | Netzwerk/Gerät |  |
| `path_info` |  | Wert | aufgerufene Anmeldeadresse |
| `attempt_time` |  | Zeitpunkt |  |
| `get_data` |  | Freitext | Abfrageparameter des Anmeldeversuchs |
| `post_data` |  | Freitext | Formulardaten des Anmeldeversuchs ohne Passwort |
| `failures_since_start` |  | Wert |  |

### axes.AccessAttemptExpiration

Ablaufzeit der Sperre

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: django-axes entfernt den Zähler nach erfolgreicher Anmeldung und nach Ablauf der Sperrzeit (1 Stunde) beim nächsten Anmeldeversuch
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `access_attempt` |  | Verweis |  |
| `expires_at` |  | Zeitpunkt |  |

### axes.AccessFailureLog

Protokoll fehlgeschlagener Anmeldungen

- Lesen: Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: Django-Admin (lesen, ändern, löschen)
- Nachweis: nein
- Frist technisch: 30 Tage (LOGIN_LOG_RETENTION_DAYS, `housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user_agent` |  | Netzwerk/Gerät |  |
| `ip_address` |  | Netzwerk/Gerät |  |
| `username` |  | Kontakt/Name |  |
| `http_accept` |  | Netzwerk/Gerät |  |
| `path_info` |  | Wert | aufgerufene Anmeldeadresse |
| `attempt_time` |  | Zeitpunkt |  |
| `locked_out` |  | Wert |  |

### axes.AccessLog

Anmeldeprotokoll: Benutzername, IP-Adresse, Browser, Zeit

- Lesen: Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: Django-Admin (lesen, ändern, löschen)
- Nachweis: nein
- Frist technisch: 30 Tage (LOGIN_LOG_RETENTION_DAYS, `housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user_agent` |  | Netzwerk/Gerät |  |
| `ip_address` |  | Netzwerk/Gerät |  |
| `username` |  | Kontakt/Name |  |
| `http_accept` |  | Netzwerk/Gerät |  |
| `path_info` |  | Wert | aufgerufene Anmeldeadresse |
| `attempt_time` |  | Zeitpunkt |  |
| `logout_time` |  | Zeitpunkt |  |
| `session_hash` |  | Geheimnis/Prüfwert |  |

### core.RateLimit

Zähler gegen zu viele Anfragen (nur Hash des Schlüssels)

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: abgelaufene Zähler stündlich (`housekeeping`); gespeichert ist nur ein Hash
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `bucket` |  | Wert |  |
| `key_hash` |  | Geheimnis/Prüfwert |  |
| `window_start` |  | Zeitpunkt |  |
| `count` |  | Wert |  |

### sessions.Session

Angemeldete Sitzungen (Inhalt verschlüsselt signiert)

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: läuft nach 12 Stunden ab; abgelaufene Sitzungen löscht `housekeeping` stündlich
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `session_key` |  | Geheimnis/Prüfwert |  |
| `session_data` |  | Geheimnis/Prüfwert |  |
| `expire_date` |  | Zeitpunkt |  |

<a id="modul-wache"></a>

## Wache, Betreiber und Datenschutzkontakt

Stammdaten der Wache, Impressum und Datenschutzinformation, Modulschalter.

- Schalter: immer aktiv
- Bereiche: `/einstellungen/`, `/datenschutz/`, `/impressum/`, `/setup/`
- Hinweis: Stammdaten-Import (`/einstellungen/import/`, nur Master-Admin): Die CSV-Datei wird nur im Arbeitsspeicher gelesen und nie gespeichert; im Audit stehen nur Art, Anzahl, Kodierung, Trennzeichen und Prüfsumme der Datei (docs/STAMMDATEN-IMPORT.md).

### core.AppVersion

Aktuelle App-Versionen für die Update-Prüfung

- Lesen: öffentlich
- Schreiben: Superuser (Django-Admin)
- Zugriffswege: App (API), Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `platform` | Plattform | Auswahl |  |
| `version` | Version | Wert |  |
| `version_code` | Versionscode | Wert |  |
| `is_active` | Aktiv | Wert |  |
| `release_date` | Veröffentlichungsdatum | Zeitpunkt |  |
| `download_url` | Download-URL | Link |  |
| `changelog` | Änderungsprotokoll | Freitext |  |
| `is_forced` | Erzwungenes Update | Wert |  |
| `min_required_version` | Mindestversion | Wert |  |
| `created_at` | Erstellt am | Zeitpunkt |  |
| `updated_at` | Aktualisiert am | Zeitpunkt |  |

### core.DataProtectionOfficer

Kontakt der Datenschutzbeauftragten

- Lesen: öffentlich, Master-Admin, Superuser (Django-Admin)
- Schreiben: Master-Admin, Superuser (Django-Admin)
- Zugriffswege: öffentliche Seite, Wachenterminal, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Öffentlich nur, wenn „in der Datenschutzinformation veröffentlichen“ gesetzt ist; interne Notizen nie.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` | Wache | Verweis |  |
| `display_name` | Name / Bezeichnung | Kontakt/Name |  |
| `organization` | Organisation / externer Dienstleister | Freitext |  |
| `email` | E-Mail | Kontakt/Name |  |
| `phone` | Telefon | Kontakt/Name |  |
| `postal_address` | Postanschrift | Kontakt/Name |  |
| `is_external` | Extern bestellt | Wert |  |
| `is_primary` | Hauptkontakt | Wert |  |
| `is_active` | Aktiv | Wert |  |
| `publish_in_privacy_notice` | Auf Datenschutzseite veröffentlichen | Wert |  |
| `internal_notes` | Interne Notiz | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.InstallationSetup

Abschluss der Ersteinrichtung

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `singleton` |  | Wert |  |
| `completed_at` |  | Zeitpunkt |  |
| `station` |  | Verweis |  |
| `completed_by` |  | Person (Konto) |  |
| `bootstrap_fingerprint` |  | Geheimnis/Prüfwert |  |
| `created_at` |  | Zeitpunkt |  |

### core.IntegrationConfig

Anbindungen: SMTP-Zugang, Empfänger für Störungsmeldungen

- Lesen: Master-Admin
- Schreiben: Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Das SMTP-Passwort liegt verschlüsselt in der Datenbank und wird nie angezeigt; Änderungen stehen ohne Werte im Audit. Werte aus der Datei .env haben Vorrang.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `singleton` |  | Wert |  |
| `email_host` | SMTP-Server | Freitext |  |
| `email_port` | SMTP-Port | Wert |  |
| `email_security` | Verschlüsselung | Auswahl |  |
| `email_user` | Benutzername | Freitext |  |
| `email_password` |  | Geheimnis/Prüfwert |  |
| `email_from` | Absenderadresse | Kontakt/Name |  |
| `health_alert_email` | Weitere Empfänger für Störungsmeldungen | Freitext |  |
| `updated_at` |  | Zeitpunkt |  |
| `updated_by` |  | Person (Konto) |  |

### core.SiteProfile

Betreiberangaben für Impressum und Datenschutzinformation

- Lesen: öffentlich
- Schreiben: Master-Admin
- Zugriffswege: öffentliche Seite, Wachenterminal
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `singleton` |  | Wert |  |
| `operator_name` | Anbieter (Name oder Organisation) | Kontakt/Name | öffentlich im Impressum; bei Einzelpersonen ein Name |
| `legal_form` | Rechtsform | Freitext |  |
| `represented_by` | Vertreten durch | Kontakt/Name | öffentlich im Impressum |
| `street` | Straße und Hausnummer | Freitext |  |
| `postal_code` | Postleitzahl | Wert |  |
| `city` | Ort | Wert |  |
| `country` | Land | Wert |  |
| `email` | E-Mail | Kontakt/Name |  |
| `phone` | Telefon | Kontakt/Name |  |
| `register_entry` | Registereintrag | Freitext |  |
| `vat_id` | Umsatzsteuer-ID | Wert |  |
| `content_responsible` | Inhaltlich verantwortlich | Kontakt/Name | öffentlich im Impressum |
| `impressum_extra` | Weitere Angaben im Impressum | Freitext |  |
| `public_site` | Öffentlich im Internet erreichbar | Wert |  |
| `privacy_email` | Kontakt für Datenschutzfragen | Kontakt/Name |  |
| `hosting_provider` | Hosting-Anbieter | Freitext |  |
| `server_location` | Serverstandort | Auswahl |  |
| `supervisory_authority` | Zuständige Datenschutz-Aufsichtsbehörde | Freitext |  |
| `mfa_required` | Zwei-Faktor-Anmeldung für alle Konten | Wert |  |
| `updated_at` |  | Zeitpunkt |  |
| `updated_by` |  | Person (Konto) |  |

### core.Station

Wache: Name, Adresse, Modulschalter, Zahlungsangaben der Kaffeekasse

- Lesen: Inhaltsrollen, Superuser (Django-Admin)
- Schreiben: Master-Admin, Superuser (Django-Admin)
- Zugriffswege: Web, App (API), Display, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Der Auditor sieht nur den Namen der Wache. Zahlungsangaben (IBAN, BIC, Verwendungszweck) sehen Inhaltsrollen auf der Seite Kaffeekasse. „Namen bei Lesebestätigungen anzeigen“ (Standard aus) schaltet nur der Master-Admin, wenn eine Vereinbarung mit der Beschäftigtenvertretung das erlaubt; die Änderung steht im Audit.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `name` |  | Freitext |  |
| `slug` |  | Wert |  |
| `organization_profile` | Organisationsprofil | Auswahl |  |
| `is_active` |  | Wert |  |
| `calendar_enabled` | Kalender aktiviert | Wert |  |
| `birthdays_enabled` | Geburtstage aktiviert | Wert |  |
| `coffee_enabled` | Kaffeekasse aktiviert | Wert |  |
| `feeds_enabled` | Externe Meldungen aktiviert | Wert |  |
| `tasks_enabled` | Tagesaufgaben aktiviert | Wert |  |
| `chat_enabled` | Wachenchat aktiviert | Wert |  |
| `chat_media_enabled` | Bilder und Videos im Chat aktiviert | Wert |  |
| `pinboard_enabled` | Pinnwand aktiviert | Wert |  |
| `holidays_enabled` | Feiertage im Kalender | Wert |  |
| `holiday_state` | Bundesland für Feiertage | Auswahl |  |
| `checklists_enabled` | Checklisten aktiviert | Wert |  |
| `mpg_enabled` | MPG & Medizingeräte aktiviert | Wert |  |
| `mpg_training_required` | Einweisungspflicht bei Medizingeräten prüfen | Wert |  |
| `warehouse_enabled` | Lager & Materialwirtschaft aktiviert | Wert |  |
| `fleet_enabled` | Fuhrpark & Fahrzeuge aktiviert | Wert |  |
| `display_enabled` | Wachen-Display aktiviert | Wert |  |
| `orga_enabled` | Organisation & Desk aktiviert | Wert |  |
| `safety_enabled` | Arbeitssicherheit aktiviert | Wert |  |
| `safety_trainings_enabled` | Unterweisungen aktiviert | Wert |  |
| `safety_names_agreed` | Namen offener Unterweisungen anzeigen | Wert |  |
| `waste_calendar_enabled` | Muellkalender aktiviert | Wert |  |
| `waste_calendar_url` | Muellkalender-ICS-URL | Link |  |
| `more_order` | Reihenfolge der Bereiche unter Mehr | Freitext |  |
| `nav_order` | Reihenfolge der Hauptnavigation | Freitext |  |
| `paypal_me_url` | PayPal.me-Link | Link |  |
| `wero_link` | Wero-Link | Link |  |
| `iban` | IBAN | Kontakt/Name | Zahlungsangabe der Kaffeekasse |
| `bic` | BIC | Wert | Zahlungsangabe der Kaffeekasse |
| `payment_note` | Zahlungshinweis | Freitext |  |
| `employee_count` | Mitarbeiterzahl | Wert |  |
| `street` | Straße und Hausnummer | Freitext |  |
| `postal_code` | Postleitzahl | Wert |  |
| `city` | Ort | Wert |  |
| `latitude` | Breitengrad | Wert | auf 4 Nachkommastellen gerundet, Standort der Wache |
| `longitude` | Längengrad | Wert | auf 4 Nachkommastellen gerundet, Standort der Wache |
| `timezone_name` | Zeitzone | Wert |  |
| `task_day_start` | Beginn des Aufgabentags | Wert |  |
| `weather_enabled` | Wettervorhersage aktiviert | Wert |  |
| `traffic_enabled` | Verkehrslage (Baustellen und Sperrungen) | Wert |  |
| `traffic_roads` | Autobahnen und Bundesstraßen | Wert |  |
| `traffic_radius_km` | Umkreis in km | Wert |  |
| `traffic_warning_areas` | Gebiete für Bevölkerungswarnungen | Freitext |  |
| `traffic_local_sources` | Kommunale Quellen Steinhagen und Kreis Gütersloh | Wert |  |
| `sop_receipt_names_agreed` | Namen bei Lesebestätigungen von Dienstanweisungen anzeigen | Wert |  |

<a id="modul-audit"></a>

## Audit, Fehler und Verwaltungsprotokoll

Nachvollziehbarkeit von Änderungen und Betrieb ohne fachliche Freitexte.

- Schalter: immer aktiv
- Bereiche: `/audit/`, `/system/`, `/django-admin/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Audit-Protokoll mit Person, Zeit, Aktion und geänderten Feldern | `audit_log` | Auditor, Master-Admin | **ja** |  |
| Prüfbericht für Begehungen als Druckansicht | `audit_report` | Auditor, Master-Admin | nein | MP-Buch, Bestandsverzeichnis, Desinfektionen, Fristen und Lesequoten je Dienstanweisung. Keine Personenlisten. Auditoren sehen Objekt-IDs ohne fachliche Freitexte, Stufe und Einwirkzeit nur für Master-Admins (Entscheidung D2). |
| Fehlerereignisse ohne Personenbezug | `error_events` | Master-Admin | nein |  |
| Supportbericht (Fehlercodes, Version, ohne Personen) | `support_export` | Master-Admin | nein | Felder siehe SUPPORT_EXPORT_FIELDS in core/diagnostics_export.py |

### admin.LogEntry

Änderungsprotokoll des Django-Admin

- Lesen: Superuser (Django-Admin)
- Schreiben: Superuser (Django-Admin)
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `action_time` |  | Zeitpunkt |  |
| `user` |  | Person (Konto) |  |
| `content_type` |  | Verweis |  |
| `object_id` |  | Freitext |  |
| `object_repr` |  | Freitext | Bezeichnung des geänderten Objekts |
| `action_flag` |  | Auswahl |  |
| `change_message` |  | Freitext | Beschreibung der Änderung im Django-Admin |

### contenttypes.ContentType

Technische Liste der Datentypen

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `app_label` |  | Wert |  |
| `model` |  | Wert |  |

### core.AuditEvent

Audit: wer hat wann was an welchem Objekt geändert

- Lesen: Auditor, Master-Admin, Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: Web, Django-Admin (lesen)
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: unbegrenzt, solange RETENTION_AUDIT_DAYS = 0 (Standard); sonst löscht `apply_retention` mit den Rechten des Datenbank-Eigentümers
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Append-only. Enthält Feldnamen und Statuswerte, keine fachlichen Freitexte. Einzige Ausnahme: die einmalige Altdaten-Bereinigung `cleanup_legacy_data` (0.27, Eigentümerrechte) schreibt frühere Einsatzphasen in Einträgen zum Fahrzeugzustand um und hält das je Wache im Audit fest.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `actor` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `action` |  | Wert |  |
| `object_type` |  | Wert |  |
| `object_id` |  | Wert |  |
| `metadata` |  | strukturierte Angaben | Feldnamen, Statuswerte, vereinzelt Benutzernamen; keine fachlichen Freitexte |
| `created_at` |  | Zeitpunkt |  |

### core.ErrorEvent

Fehlerereignisse (Route, Kategorie, Status, Version)

- Lesen: Master-Admin
- Schreiben: System
- Zugriffswege: Web, Export/Datei
- Nachweis: nein
- Frist technisch: 30 Tage (ERROR_EVENT_RETENTION_DAYS, `housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `occurred_at` |  | Zeitpunkt |  |
| `correlation_id` |  | Freitext |  |
| `route_name` |  | Freitext |  |
| `category` |  | Auswahl |  |
| `http_status` |  | Wert |  |
| `app_version` |  | Wert |  |
| `station` |  | Verweis |  |

<a id="modul-uebergaben"></a>

## Übergaben

Informationen von Schicht zu Schicht mit Quittierung.

- Schalter: immer aktiv
- Bereiche: `/uebergaben/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Lesebestätigungen, Rückbestätigungen und Änderungsverlauf einer Übergabe mit Namen und Zeit | `handover_detail` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** | für alle Inhaltsrollen und am Wachenterminal sichtbar |
| Lesebestätigungen mit Namen und Zeit (App) | `api_v1_handover_acks` | Inhaltsrollen | **ja** |  |
| Autorin oder Autor sowie Rückbestätigungen mit Namen und Zeit (App) | `api_v1_handover_detail` | Inhaltsrollen | **ja** |  |
| Autorin oder Autor sowie Rückbestätigungen mit Namen und Zeit (App, deutscher Alias) | `api_v1_uebergabe_detail` | Inhaltsrollen | **ja** |  |

### core.HandoverAck

Lesebestätigung: Person und Zeit

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `handover` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.HandoverAttachment

Anhänge (Bild ohne Metadaten oder PDF)

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Löschung zusammen mit dem Vorgang laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `handover` |  | Verweis |  |
| `station` |  | Verweis |  |
| `filename` |  | Freitext |  |
| `content_type` |  | Wert |  |
| `data` |  | Datei/Bild |  |
| `size` |  | Wert |  |
| `uploaded_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.HandoverEntry

Übergabe: Titel, Text, Kategorie, Priorität, Status, Autor, Markierung für Folgeschicht

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal, Display, Django-Admin (lesen)
- Nachweis: ja
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Display: nur die Zahl dringender offener Übergaben, ohne Nachträge vom Papierbogen. Status und Bearbeitung: Schichtleitung und Master-Admin; jede Änderung bleibt als Version in core.HandoverRevision erhalten. Nachtrag vom Papierbogen: „Ereigniszeitpunkt (Papierbogen)“ nur mit Häkchen, nicht in der Zukunft und höchstens 365 Tage zurück; das bisherige Zeitfeld bleibt die Erfassung. Nicht am Wachenterminal. Das Audit nennt nur Häkchen und Ereigniszeit.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `category` |  | Auswahl |  |
| `priority` |  | Auswahl |  |
| `status` |  | Auswahl |  |
| `title` |  | Freitext |  |
| `details` |  | Freitext |  |
| `author` |  | Person (Konto) |  |
| `version` |  | Wert |  |
| `open_for_next_shift` | Offen für die Folgeschicht | Wert |  |
| `is_paper_backfill` | Nachtrag vom Papierbogen | Wert |  |
| `occurred_at` | Ereigniszeitpunkt (Papierbogen) | Zeitpunkt | Zeit laut Papierbogen, nur bei einem Nachtrag gesetzt (Datenbank-Bedingung) |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |
| `completed_at` |  | Zeitpunkt |  |

### core.HandoverResponse

Rückbestätigung der Folgeschicht: Art (verstanden/Rückfrage), optionaler Kurztext bei Rückfrage, Person und Zeit

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Das Wachenterminal kann keine Rückbestätigung erfassen. Der Text einer Rückfrage erscheint nicht im Audit-Log.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `handover` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `kind` |  | Auswahl |  |
| `note` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |

### core.HandoverRevision

Versionen einer Übergabe (Schnappschuss, Person)

- Lesen: Inhaltsrollen
- Schreiben: System
- Zugriffswege: Web, Django-Admin (lesen)
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `handover` |  | Verweis |  |
| `version` |  | Wert |  |
| `snapshot` |  | strukturierte Angaben |  |
| `changed_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-neuigkeiten"></a>

## Neuigkeiten mit Lesebestätigung

Mitteilungen der Wachleitung, die alle quittieren.

- Schalter: immer aktiv
- Bereiche: `/neuigkeiten/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Lesestand einer Neuigkeit als Anzahl („3 von 8 haben gelesen“) | `news_detail` | Inhaltsrollen, Wachenterminal (Dienstkonto) | nein | keine Namen; bei sehr kleinen Wachen lässt die Zahl Rückschlüsse zu |

### core.NewsAcknowledgement

Quittierung: Person und Zeit

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Lesestatus, kein Nachweis. Andere sehen nur die Anzahl. Das Wachenterminal kann nicht quittieren.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `post` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.NewsAttachment

Anhänge (Bild ohne Metadaten oder PDF)

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Löschung zusammen mit dem Vorgang laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `post` |  | Verweis |  |
| `station` |  | Verweis |  |
| `filename` |  | Freitext |  |
| `content_type` |  | Wert |  |
| `data` |  | Datei/Bild |  |
| `size` |  | Wert |  |
| `uploaded_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.NewsPost

Neuigkeit: Titel, Text, Autor

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, Wachenterminal, Display
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `body` |  | Freitext |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `archived_at` |  | Zeitpunkt |  |

<a id="modul-wiki"></a>

## Wachen-Wiki

Wissen der Wache mit Versionsverlauf.

- Schalter: immer aktiv
- Bereiche: `/wiki/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Versionsverlauf eines Artikels mit Vorname der bearbeitenden Person | `wiki_detail` | Inhaltsrollen | **ja** |  |

### wiki.WikiArticle

Artikel: Titel, Text, Autor

- Lesen: Inhaltsrollen
- Schreiben: Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` | Wache | Verweis |  |
| `slug` | Slug | Wert |  |
| `title` | Titel | Freitext |  |
| `body` | Text | Freitext |  |
| `is_archived` | Archiviert | Wert |  |
| `current_revision_number` | Aktuelle Revisionsnummer | Wert |  |
| `created_by` | Erstellt von | Person (Konto) |  |
| `created_at` | Erstellt am | Zeitpunkt |  |
| `updated_at` | Aktualisiert am | Zeitpunkt |  |

### wiki.WikiRevision

Versionen mit bearbeitender Person

- Lesen: Inhaltsrollen
- Schreiben: System
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `article` | Artikel | Verweis |  |
| `number` | Revisionsnummer | Wert |  |
| `title` | Titel | Freitext |  |
| `body` | Text | Freitext |  |
| `edited_by` | Bearbeitet von | Person (Konto) |  |
| `created_at` | Erstellt am | Zeitpunkt |  |
| `app_version` | Softwareversion | Wert |  |

<a id="modul-maengel"></a>

## Mängel

Mängel an Fahrzeugen, Geräten und Gebäude mit Frist und Verlauf.

- Schalter: immer aktiv
- Bereiche: `/maengel/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Mängelliste mit Vorname der zuständigen Person | `defects_web` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** |  |
| Verlauf und Anhänge eines Mangels mit Vorname der handelnden Person | `defect_detail_web` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** |  |
| Mängelliste mit Benutzername der zuständigen Person (App) | `api_v1_defects` | Inhaltsrollen | **ja** |  |
| Mangel mit Verlauf und Anhängen, jeweils mit Benutzername (App) | `api_v1_defect_detail` | Inhaltsrollen | **ja** |  |
| Anhänge eines Mangels mit Benutzername der hochladenden Person (App) | `api_v1_defect_attachments` | Inhaltsrollen | **ja** |  |

### core.Defect

Mangel: Titel, Beschreibung, Priorität, Status, zuständige Person, Bezug (Text, Fahrzeug oder Medizingerät)

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Bearbeitung möglich; Statuswechsel stehen im Verlauf core.DefectEvent. Der Bezug verweist auf ein Fahrzeug oder Medizingerät der Wache (keine Personen); ein Gerätemangel sperrt das Gerät. Das Wachenterminal wählt keine Medizingeräte.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `description` |  | Freitext |  |
| `asset_ref` |  | Freitext |  |
| `priority` |  | Auswahl |  |
| `status` |  | Auswahl |  |
| `owner` |  | Person (Konto) |  |
| `due_at` |  | Zeitpunkt |  |
| `category` |  | Auswahl |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |
| `closed_at` |  | Zeitpunkt |  |
| `vehicle` |  | Verweis |  |
| `medical_device` |  | Verweis |  |
| `source_checklist_run` | Aus Checklisten-Lauf | Verweis | Lauf, der den Mangel angelegt hat |
| `source_item_id` | Prüfpunkt (Kennung) | Wert |  |
| `source_item_text` | Prüfpunkt (Text zum Zeitpunkt des Laufs) | Freitext | Kopie des Prüfpunkts aus der Checkliste, kein Eintrag der Person |

### core.DefectAttachment

Fotos zum Mangel (Metadaten entfernt)

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Löschung zusammen mit dem Vorgang laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `defect` |  | Verweis |  |
| `station` |  | Verweis |  |
| `filename` |  | Freitext |  |
| `content_type` |  | Wert |  |
| `data` |  | Datei/Bild |  |
| `size` |  | Wert |  |
| `uploaded_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.DefectEvent

Verlauf: Statuswechsel mit Person

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: System
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `defect` |  | Verweis |  |
| `station` |  | Verweis |  |
| `kind` |  | Auswahl |  |
| `from_status` |  | Wert |  |
| `to_status` |  | Wert |  |
| `actor` |  | Person (Konto) |  |
| `metadata` |  | strukturierte Angaben |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-geraete"></a>

## Geräte, Status und Ausgabe

Einsatzbereitschaft von Geräten und Ausgabe von Gegenständen (Funk, Schlüssel).

- Schalter: immer aktiv
- Bereiche: `/geraete/`, `/auswertung/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Ausgabeliste: wer hat welchen Gegenstand | `assets_inventory_web` | Inhaltsrollen | **ja** |  |
| Ausgabeliste mit Namen (App) | `api_v1_inventory` | Inhaltsrollen | **ja** |  |
| Kennzahlen der Wache; je Person nur die eigenen Quittierungen | `wachalltag_reports_web` | Inhaltsrollen | nein |  |
| Kennzahlen der Wache (App) | `api_v1_reports` | Inhaltsrollen | nein |  |

### core.AssetEvent

Statusverlauf mit Person

- Lesen: Inhaltsrollen
- Schreiben: System
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `asset` |  | Verweis |  |
| `station` |  | Verweis |  |
| `from_status` |  | Wert |  |
| `to_status` |  | Wert |  |
| `note` |  | Freitext |  |
| `actor` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.InventoryEvent

Ausgabe und Rückgabe mit Person

- Lesen: Inhaltsrollen
- Schreiben: System
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `item` |  | Verweis |  |
| `station` |  | Verweis |  |
| `action` |  | Auswahl |  |
| `actor` |  | Person (Konto) |  |
| `holder` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.InventoryItem

Ausgabegegenstand mit aktueller Inhaberin oder aktuellem Inhaber

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anlegen: Schichtleitung und Master-Admin. Ausgabe und Rückgabe (Inhaberin oder Inhaber) tragen alle Inhaltsrollen ein.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `item_id` |  | Wert |  |
| `label` |  | Freitext |  |
| `kind` |  | Auswahl |  |
| `holder` |  | Person (Konto) |  |
| `checked_out_at` |  | Zeitpunkt |  |
| `note` |  | Freitext |  |
| `updated_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.StationAsset

Gerät mit Status und Notiz

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin, System
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anlegen und Statuswechsel: Schichtleitung und Master-Admin. Bei Medizingeräten übernimmt Staffeta den Status aus dem Modul Medizinprodukte.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `asset_id` |  | Wert |  |
| `label` |  | Freitext |  |
| `kind` |  | Auswahl |  |
| `status` |  | Auswahl |  |
| `note` |  | Freitext |  |
| `updated_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-kalender"></a>

## Kalender

Termine der Wache, auch als Kalender-Abo.

- Schalter: `Station.calendar_enabled`
- Bereiche: `/kalender/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Kalender als ICS-Datei | `calendar_feed_ics` | Inhaltsrollen | nein |  |
| Kalender-Abo über geheimen Link (ohne Anmeldung) | `calendar_feed_token_ics` | öffentlich | nein | Termine der Wache ohne Personen; der Link wirkt wie ein Passwort |
| Einzeltermin als ICS-Datei | `calendar_event_ics` | Inhaltsrollen | nein |  |

### core.CalendarEvent

Termin: Titel, Beschreibung, Zeit, Autor

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API), Wachenterminal, Display, Export/Datei, Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `description` |  | Freitext |  |
| `starts_at` |  | Zeitpunkt |  |
| `ends_at` |  | Zeitpunkt |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.CalendarFeedToken

Geheime Links für Kalender-Abos

- Lesen: Schichtleitung, Master-Admin
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: gilt bis Ablauf oder Widerruf; widerrufene und abgelaufene Einträge bleiben ohne technische Löschung
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `token` |  | Geheimnis/Prüfwert |  |
| `label` |  | Freitext |  |
| `created_by` |  | Person (Konto) |  |
| `is_active` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `last_used_at` |  | Zeitpunkt |  |

<a id="modul-muellkalender"></a>

## Müllkalender

Abholtermine aus einer ICS-Adresse der Gemeinde.

- Schalter: `Station.waste_calendar_enabled`

### core.WasteCollection

Abholtermin: Titel und Zeit

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: System
- Zugriffswege: Web, Display, Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: werden bei jedem Abgleich des Müllkalenders ersetzt
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `starts_at` |  | Zeitpunkt |  |
| `ends_at` |  | Zeitpunkt |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-geburtstage"></a>

## Geburtstage (freiwillig)

Freiwillige Anzeige von Tag und Monat, nie das Geburtsjahr.

- Schalter: `Station.birthdays_enabled`
- Bereiche: `/geburtstage/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Liste der freigegebenen Geburtstage mit Namen | `birthdays` | Inhaltsrollen | **ja** |  |

### core.BirthdayPreference

Tag und Monat mit Einwilligung und Widerruf

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: die Person selbst
- Zugriffswege: Web, Display, Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: beim Widerruf sofort entfernt (Geburtstag: Tag und Monat geleert)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Display und Sperrbildschirm des Terminals: Vorname und Anfangsbuchstabe am Tag selbst.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `day` |  | persönliche Angabe | freiwillig, nur mit Einwilligung |
| `month` |  | persönliche Angabe | freiwillig, nur mit Einwilligung |
| `is_visible` |  | Wert |  |
| `consented_at` |  | Zeitpunkt |  |
| `withdrawn_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-kaffeekasse"></a>

## Kaffeekasse (freiwillig)

Gemeinschaftskasse mit Monatsbeiträgen und Kassenbuch (docs/KAFFEEKASSE.md).

- Schalter: `Station.coffee_enabled`
- Bereiche: `/kaffeekasse/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Mappe: Stand aller Teilnehmenden | `coffee_book` | Kassenwart | **ja** |  |
| Buchungen aller Teilnehmenden | `coffee_ledger` | Kassenwart | **ja** |  |
| Teilnehmendenliste | `coffee_participants` | Kassenwart, Master-Admin | **ja** |  |
| Export aller Buchungen als CSV | `coffee_export` | Kassenwart | **ja** |  |
| Buchungen aller Teilnehmenden mit vollem Namen (App) | `api_v1_kaffeekasse` | Kassenwart | **ja** | andere Inhaltsrollen erhalten nur ihre eigenen Buchungen |

### coffee.CoffeeCashMovement

Kassenbewegung und Kassensturz mit Person

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, Export/Datei
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Append-only. Einkäufe können alle Inhaltsrollen erfassen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `pot` |  | Auswahl |  |
| `kind` |  | Auswahl |  |
| `amount_cents` |  | Wert |  |
| `reason` |  | Freitext |  |
| `counted_cents` |  | Wert |  |
| `expected_cents` |  | Wert |  |
| `witness` |  | Person (Konto) |  |
| `created_by` |  | Person (Konto) |  |
| `correction_of` |  | Verweis |  |
| `created_at` |  | Zeitpunkt |  |

### coffee.CoffeeEntry

Buchung: Person, Betrag, Art, Monat, erfasst von

- Lesen: die Person selbst, Kassenwart
- Schreiben: Kassenwart, die Person selbst
- Zugriffswege: Web, App (API), Export/Datei, Django-Admin (lesen)
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Append-only. Jede Person sieht ihre eigenen Buchungen, der Kassenwart alle.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `member` |  | Person (Konto) |  |
| `amount_cents` |  | Wert |  |
| `reason` |  | Freitext |  |
| `kind` |  | Auswahl |  |
| `method` |  | Auswahl |  |
| `period` |  | Zeitpunkt |  |
| `created_by` |  | Person (Konto) |  |
| `correction_of` |  | Verweis |  |
| `created_at` |  | Zeitpunkt |  |

### coffee.CoffeeFund

Einstellungen der Kasse (Beitrag, Kontoinhaber, Erinnerungen)

- Lesen: Inhaltsrollen
- Schreiben: Kassenwart, Master-Admin
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `station` |  | Verweis |  |
| `monthly_fee_cents` | Monatsbeitrag in Cent | Wert |  |
| `reminder_day` | Erinnerung ab Tag | Wert |  |
| `account_holder` | Kontoinhaber für Überweisungen | Kontakt/Name |  |
| `email_reminder` | Monatliche Erinnerung per E-Mail | Wert |  |
| `notify_counts` | Kassensturz-Ergebnis an Teilnehmende melden | Wert |  |
| `updated_at` |  | Zeitpunkt |  |
| `updated_by` |  | Person (Konto) |  |

### coffee.CoffeeParticipant

Teilnahme mit Zeitraum und E-Mail-Wunsch

- Lesen: die Person selbst, Kassenwart, Master-Admin
- Schreiben: Kassenwart, Master-Admin, die Person selbst
- Zugriffswege: Web, E-Mail
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Austritt setzt nur das Ende der Teilnahme: ab dem Folgemonat kein Beitrag mehr. Die bisherigen Buchungen (coffee.CoffeeEntry, coffee.CoffeeCashMovement) bleiben als Kassennachweis erhalten (append-only).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `since` | Beitrag ab Monat | Zeitpunkt |  |
| `until` | Beitrag bis Monat | Zeitpunkt |  |
| `email_reminders` | Erinnerung per E-Mail | Wert |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-aufgaben"></a>

## Tagesaufgaben

Wiederkehrende Aufgaben der Wache mit Erledigt-Vermerk.

- Schalter: `Station.tasks_enabled`
- Bereiche: `/aufgaben/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Tagesansicht mit Vorname der erledigenden Person und Uhrzeit, auch bei Nachträgen | `tasks_today` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** |  |
| Wochenansicht mit erledigender Person | `tasks_week` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** |  |
| Monatsansicht mit Vorname der erledigenden Person und Uhrzeit, auch bei Nachträgen | `tasks_month` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** |  |
| Aufgaben eines Tages, einer Woche oder eines Monats mit Vorname der erledigenden Person und Zeit (App) | `api_v1_tasks` | Inhaltsrollen | **ja** |  |

### core.StationTask

Aufgabe mit Wiederholung

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API), Wachenterminal, Display, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `band` |  | Auswahl |  |
| `weekday` |  | Auswahl |  |
| `color` |  | Wert |  |
| `repeat` |  | Auswahl |  |
| `repeat_interval` |  | Wert |  |
| `weekdays` |  | Wert |  |
| `month_day` |  | Wert |  |
| `month_week` |  | Auswahl |  |
| `start_date` |  | Zeitpunkt |  |
| `end_date` |  | Zeitpunkt |  |
| `due_date` |  | Zeitpunkt |  |
| `notes` |  | Freitext |  |
| `sort_order` |  | Wert |  |
| `is_active` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.StationTaskCompletion

Erledigt-Vermerk: Person, Tag, Uhrzeit, Kennzeichen „nachgetragen“, Notiz

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal, Display, Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; „Wieder öffnen“ löscht den Vermerk (Audit station_task.reopened)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Kein Nachweis. Display: nur Zählwerte. Am Wachenterminal erledigte Aufgaben tragen das Dienstkonto, keine Person.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `task` |  | Verweis |  |
| `station` |  | Verweis |  |
| `work_date` |  | Zeitpunkt |  |
| `completed_by` |  | Person (Konto) |  |
| `completed_at` |  | Zeitpunkt |  |
| `is_late_entry` | Nachgetragen | Wert |  |
| `note` |  | Freitext |  |

<a id="modul-checklisten"></a>

## Checklisten und Prüfintervalle

Checklisten mit Abschluss und Fälligkeit.

- Schalter: `Station.checklists_enabled`
- Bereiche: `/checklisten/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Letzter Lauf und offener Zwischenstand je Checkliste mit Vorname und Zeit | `checklists` | Inhaltsrollen, Wachenterminal (Dienstkonto) | **ja** | Schichtleitung und Master-Admin sehen dazu den Anteil der Läufe mit Ergebnis je Punkt (30 Tage, Summe der Wache, keine Werte je Person) |
| Letzter Lauf und offener Zwischenstand je Checkliste mit vollem Namen und Zeit (App) | `api_v1_checklisten` | Inhaltsrollen | **ja** |  |
| Zwischenstand einer Checkliste mit vollem Namen der letzten Bearbeitung (App) | `api_v1_checkliste_zwischenstand` | Inhaltsrollen | **ja** |  |
| Verlauf der Läufe einer Checkliste mit Vorname, Zeit und Zahl der Ergebnisse | `checklist_history` | Inhaltsrollen | **ja** | nicht am Wachenterminal |
| Ein Lauf mit Vorname, Ergebnis, Messwert, Grenzwerten und Begründung je Prüfpunkt | `checklist_run_detail` | Inhaltsrollen | **ja** | nicht am Wachenterminal |
| Läufe eines Zeitraums als CSV mit vollem Namen, Ergebnis, Messwert, Grenzwerten und Begründung je Prüfpunkt (z. B. Temperaturprotokoll) | `checklist_runs_export` | Schichtleitung, Master-Admin | **ja** | Zellen, die mit = + - @ oder Tab/Zeilenumbruch beginnen, bekommen ein Apostroph vorangestellt |

### core.Checklist

Checkliste mit Beschreibung

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Master-Admin, Superuser (Django-Admin)
- Zugriffswege: Web, App (API), Wachenterminal, Export/Datei, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anlegen und Bearbeiten (auch „Erfordert persönliche Anmeldung“) unter Verwaltung → Checklisten, nur Master-Admin; die App zeigt Checklisten nur an. Nicht löschen, sondern „In Gebrauch“ abwählen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `title` |  | Freitext |  |
| `description` |  | Freitext |  |
| `is_active` |  | Wert |  |
| `requires_personal_login` | Erfordert persönliche Anmeldung | Wert |  |
| `created_at` |  | Zeitpunkt |  |

### core.ChecklistCompletion

Lauf: Person, Zeit, Notiz, Ergebnis und Messwert je Prüfpunkt mit Begründung

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal, Export/Datei, Django-Admin (lesen)
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Append-only: ein Lauf entsteht mit einem INSERT. Nachtrag vom Papierbogen mit Ereigniszeit und Eingabezeit. Läufe mit Nachweischarakter und Nachträge nicht über das Dienstkonto Wachenterminal; Verlauf, Einzellauf und Export nicht am Wachenterminal.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `checklist` |  | Verweis |  |
| `completed_by` |  | Person (Konto) |  |
| `note` |  | Freitext |  |
| `item_results` | Ergebnisse je Prüfpunkt | Freitext | Ergebnis und Messwert je Prüfpunkt mit Begründung (Freitext bis 500 Zeichen) und Kopie des Prüfpunkts |
| `is_paper_backfill` | Nachtrag vom Papierbogen | Wert |  |
| `occurred_at` | Ereigniszeitpunkt (Papierbogen) | Zeitpunkt |  |
| `created_at` |  | Zeitpunkt |  |

### core.ChecklistDraft

Zwischenstand: Ergebnisse je Prüfpunkt, Notiz, wer ihn angelegt und zuletzt bearbeitet hat

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: nein
- Frist technisch: der Abschluss des Laufs löscht ihn; sonst nach 30 Tagen ohne Änderung (`housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Kein Nachweis und veränderbar: höchstens einer je Checkliste und Wache, die Besatzung setzt ihn gemeinsam fort.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `checklist` |  | Verweis |  |
| `created_by` |  | Person (Konto) |  |
| `updated_by` |  | Person (Konto) |  |
| `item_results` | Ergebnisse je Prüfpunkt | Freitext | Ergebnis und Messwert je Prüfpunkt mit Begründung (Freitext bis 500 Zeichen) und Kopie des Prüfpunkts |
| `note` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.ChecklistItem

Punkte einer Checkliste

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Master-Admin, Superuser (Django-Admin)
- Zugriffswege: Web, App (API), Wachenterminal, Export/Datei, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anlegen, Bearbeiten und Entfernen unter Verwaltung → Checklisten, nur Master-Admin. Jeder Lauf speichert eine Kopie von Text, Einheit, Grenzwerten und Pflicht.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `checklist` |  | Verweis |  |
| `text` |  | Freitext |  |
| `position` |  | Wert |  |
| `is_required` | Pflichtpunkt | Wert |  |
| `measurement_unit` | Einheit (z. B. °C, bar) | Wert |  |
| `min_value` | Untergrenze | Wert |  |
| `max_value` | Obergrenze | Wert |  |

### core.ChecklistSchedule

Prüfintervall und nächste Fälligkeit

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API), Wachenterminal
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Die Seite /checklisten/intervalle/ hängt nicht am Modulschalter.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `checklist` |  | Verweis |  |
| `station` |  | Verweis |  |
| `interval` |  | Auswahl |  |
| `due_next` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-lage"></a>

## Meldungen, Verkehr und Wetter

Öffentliche Meldungen aus eingetragenen Quellen.

- Schalter: `Station.feeds_enabled`
- Bereiche: `/lage/`

### core.FeedItem

Meldung aus einer Quelle

- Lesen: Inhaltsrollen
- Schreiben: System
- Zugriffswege: Web, Django-Admin (lesen)
- Nachweis: nein
- Frist technisch: 90 Tage nach dem letzten Abruf (RETENTION_FEED_DAYS, `housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `source` |  | Verweis |  |
| `external_id` |  | Freitext |  |
| `title` |  | Freitext |  |
| `summary` |  | Freitext |  |
| `url` |  | Link |  |
| `published_at` |  | Zeitpunkt |  |
| `starts_on` |  | Zeitpunkt |  |
| `ends_on` |  | Zeitpunkt |  |
| `first_imported_at` |  | Zeitpunkt |  |
| `last_seen_at` |  | Zeitpunkt |  |

### core.FeedSource

Quelle: Name, Adresse, Abrufstatus

- Lesen: Inhaltsrollen
- Schreiben: Superuser (Django-Admin)
- Zugriffswege: Web, Django-Admin (lesen, anlegen, ändern, löschen)
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `name` |  | Freitext |  |
| `url` |  | Link |  |
| `kind` |  | Auswahl |  |
| `locality` |  | Wert |  |
| `attribution` |  | Freitext |  |
| `is_enabled` |  | Wert |  |
| `last_success_at` |  | Zeitpunkt |  |
| `last_error_at` |  | Zeitpunkt |  |
| `last_error` |  | Freitext |  |

<a id="modul-pinnwand"></a>

## Pinnwand

Aushänge der Wache.

- Schalter: `Station.pinboard_enabled`
- Bereiche: `/pinnwand/`

### core.PinboardAttachment

Anhänge (Bild ohne Metadaten oder PDF)

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, Wachenterminal
- Nachweis: ja, append-only (Anwendung)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Löschung zusammen mit dem Vorgang laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `note` |  | Verweis |  |
| `station` |  | Verweis |  |
| `filename` |  | Freitext |  |
| `content_type` |  | Wert |  |
| `data` |  | Datei/Bild |  |
| `size` |  | Wert |  |
| `uploaded_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.PinboardNote

Aushang: Titel, Text, Kategorie, Autor

- Lesen: Inhaltsrollen, Wachenterminal (Dienstkonto), Wachen-Display
- Schreiben: Inhaltsrollen, Wachenterminal (Dienstkonto)
- Zugriffswege: Web, App (API), Wachenterminal, Display
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anpinnen: Schichtleitung und Master-Admin. Archivierte Aushänge bleiben gespeichert. Display: nur Titel angepinnter Aushänge.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `author` |  | Person (Konto) |  |
| `title` |  | Freitext |  |
| `body` |  | Freitext |  |
| `category` |  | Auswahl |  |
| `is_pinned` |  | Wert |  |
| `is_archived` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-chat"></a>

## Wachenchat, Privatnachrichten und Post (E2EE)

Nachrichten unter Kolleginnen und Kollegen, Ende-zu-Ende-verschlüsselt (docs/SECURITY-PRIVACY.md).

- Schalter: `Station.chat_enabled`
- Bereiche: `/chat/`, `/post/`, `/konto/crypto/`, `/verwaltung/chat-meldungen/`
- Hinweis: Der Server speichert verschlüsselte Inhalte; der ausgelieferte Webclient und der Server bleiben Teil des Vertrauensmodells. Für die Empfängerauswahl sehen alle Inhaltsrollen die Mitglieder der Wache mit Namen. Eine Gruppe sehen nur ihre Mitglieder, auch Master-Admins nur als Mitglied; Gruppenname und Mitgliederliste sind nicht verschlüsselt.

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Gemeldete Chatnachrichten mit Wortlaut, meldender und gemeldeter Person | `administration_chat_reports` | Master-Admin | **ja** | Nur was eine Person bewusst gemeldet hat; der Wortlaut kommt von ihrem Gerät und ist unbewiesen. |

### core.ChatBlock

Sperre einer Person im Einzelchat

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Sieht nur, wer gesperrt hat; Freigeben löscht den Eintrag. Kein Eintrag im Audit.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `blocker` |  | Person (Konto) |  |
| `blocked` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.ChatGroup

Gruppe: Name und anlegende Person

- Lesen: die Person selbst
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `name` |  | Freitext |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.ChatGroupMember

Gruppenmitglieder

- Lesen: die Person selbst
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `group` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `added_at` |  | Zeitpunkt |  |

### core.ChatMedia

Bild oder kurzes Video zu einer Nachricht (verschlüsselt, Größe, Person, Zeit)

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: Datei nach 30 Tagen (CHAT_MEDIA_RETENTION_DAYS, `housekeeping`), nie gesendete nach 24 Stunden, beim Ausblenden der Nachricht sofort; danach bleiben nur Zuordnung und Zeiten bei der Nachricht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Nur wenn „Bilder und kurze Videos im Chat“ eingeschaltet ist (Standard: aus). Abrufen können nur Personen, die die Unterhaltung lesen dürfen. Der Server kennt weder Art noch Inhalt. Ausblenden einer Nachricht im Wachenchat und Löschen einer eigenen Nachricht löschen auch die Datei.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `uploader` |  | Person (Konto) |  |
| `scope` |  | Auswahl |  |
| `conversation` |  | Verweis |  |
| `group` |  | Verweis |  |
| `station_message` |  | Verweis |  |
| `private_message` |  | Verweis |  |
| `group_message` |  | Verweis |  |
| `data` |  | verschlüsselt | Bild oder Video; der Schlüssel steht nur in der verschlüsselten Nachricht |
| `size` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |

### core.ChatMessage

Wachenchat-Nachricht (verschlüsselt, Autor, Zeit)

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Ausblenden: Schichtleitung und Master-Admin.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `author` |  | Person (Konto) |  |
| `body` |  | Freitext | nur bei unverschlüsselten Altnachrichten; neue Nachrichten stehen verschlüsselt in ciphertext |
| `ciphertext` |  | verschlüsselt |  |
| `nonce` |  | verschlüsselt |  |
| `key_wraps` |  | verschlüsselt |  |
| `algo` |  | Wert |  |
| `is_encrypted` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `is_hidden` |  | Wert |  |
| `client_id` |  | Wert |  |
| `reply_to` |  | Verweis |  |

### core.ChatReadState

Lesestand: bis zu welcher Nachricht eine Person eine Unterhaltung gelesen hat

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Sieht nur die Person selbst: nicht die anderen im Chat, nicht die Verwaltung, nicht das Audit. Gespeichert ist der Zeitpunkt der Nachricht, nicht der des Lesens.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `conversation` |  | Verweis |  |
| `group` |  | Verweis |  |
| `read_until` |  | Zeitpunkt |  |

### core.ChatReport

Meldung einer Nachricht: Grund, Wortlaut vom Gerät, meldende und gemeldete Person

- Lesen: Master-Admin
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: 30 Tage nach dem Erledigen, spätestens 180 Tage nach der Meldung (`housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Einziger Weg, auf dem Chatinhalt lesbar auf den Server kommt, und nur wenn eine Person ihn bewusst abschickt. Dateien gehen nicht mit. Löschen der Nachricht entfernt die Meldung nicht.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `reporter` |  | Person (Konto) |  |
| `reported` |  | Person (Konto) |  |
| `scope` |  | Auswahl |  |
| `message_id` |  | Wert |  |
| `message_created_at` |  | Zeitpunkt |  |
| `reason` |  | Auswahl |  |
| `text` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `handled_at` |  | Zeitpunkt |  |
| `handled_by` |  | Person (Konto) |  |

### core.GroupMessage

Gruppennachricht (verschlüsselt)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `group` |  | Verweis |  |
| `author` |  | Person (Konto) |  |
| `ciphertext` |  | verschlüsselt |  |
| `nonce` |  | verschlüsselt |  |
| `key_wraps` |  | verschlüsselt |  |
| `algo` |  | Wert |  |
| `is_hidden` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `client_id` |  | Wert |  |
| `reply_to` |  | Verweis |  |

### core.PrivateConversation

Privater Verlauf zwischen zwei Personen

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `user_low` |  | Person (Konto) |  |
| `user_high` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.PrivateMessage

Privatnachricht (verschlüsselt)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `conversation` |  | Verweis |  |
| `author` |  | Person (Konto) |  |
| `ciphertext` |  | verschlüsselt |  |
| `nonce` |  | verschlüsselt |  |
| `key_wraps` |  | verschlüsselt |  |
| `algo` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `is_hidden` |  | Wert |  |
| `client_id` |  | Wert |  |
| `reply_to` |  | Verweis |  |

### core.SecureMail

Post (verschlüsselt) mit Absender

- Lesen: die Person selbst
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `sender` |  | Person (Konto) |  |
| `ciphertext` |  | verschlüsselt |  |
| `nonce` |  | verschlüsselt |  |
| `key_wraps` |  | verschlüsselt |  |
| `algo` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |

### core.SecureMailRecipient

Empfänger und Lesezeit

- Lesen: die Person selbst
- Schreiben: System
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `mail` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `read_at` |  | Zeitpunkt |  |

### core.UserCryptoIdentity

Schlüsselpaar (privater Schlüssel nur verschlüsselt)

- Lesen: Inhaltsrollen, die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: solange das Konto besteht; Deaktivieren oder Löschen durch Master-Admin bzw. Superuser
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Den öffentlichen Schlüssel sehen Inhaltsrollen derselben Wache.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `public_jwk` |  | Schlüssel (öffentlich) |  |
| `wrapped_private_jwk` |  | verschlüsselt |  |
| `kdf` |  | Auswahl |  |
| `kdf_salt` |  | Geheimnis/Prüfwert |  |
| `kdf_iterations` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-benachrichtigungen"></a>

## Benachrichtigungen und Push

Hinweise im Posteingang, Push an Browser und App.

- Schalter: immer aktiv
- Bereiche: `/benachrichtigungen/`, `/hinweise/`

### core.MobilePushDevice

App-Gerät für Push (Plattform, Geräte-Token, App-Version)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: App (API)
- Nachweis: nein
- Frist technisch: beim Abmelden des Geräts, bei Passwortwechsel, Ende des Zugangs oder wenn der Push-Dienst die Adresse als ungültig meldet
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `platform` |  | Auswahl |  |
| `token` |  | Geheimnis/Prüfwert | Geräte-Token für Apple oder Google |
| `app_version` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `last_seen_at` |  | Zeitpunkt |  |

### core.PushOutbox

Warteschlange für Push-Nachrichten

- Lesen: System
- Schreiben: System
- Zugriffswege: Push
- Nachweis: nein
- Frist technisch: versendete oder verworfene Nachrichten nach 30 Tagen (`housekeeping`)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `subscription` |  | Verweis |  |
| `device` |  | Verweis |  |
| `payload` |  | strukturierte Angaben |  |
| `dedupe_key` |  | Wert |  |
| `status` |  | Auswahl |  |
| `attempts` |  | Wert |  |
| `last_attempt_at` |  | Zeitpunkt |  |
| `next_attempt_at` |  | Zeitpunkt |  |
| `created_at` |  | Zeitpunkt |  |
| `sent_at` |  | Zeitpunkt |  |
| `error_message` |  | Freitext |  |

### core.PushSubscription

Browser-Push-Abo (Adresse beim Browserhersteller, Schlüssel, Browser)

- Lesen: die Person selbst
- Schreiben: die Person selbst
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: beim Abmelden des Geräts, bei Passwortwechsel, Ende des Zugangs oder wenn der Push-Dienst die Adresse als ungültig meldet
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `user` |  | Person (Konto) |  |
| `station` |  | Verweis |  |
| `endpoint` |  | Netzwerk/Gerät | Push-Adresse beim Browserhersteller |
| `p256dh` |  | Geheimnis/Prüfwert | Schlüssel des Push-Abos |
| `auth` |  | Geheimnis/Prüfwert | Schlüssel des Push-Abos |
| `user_agent` |  | Netzwerk/Gerät |  |
| `created_at` |  | Zeitpunkt |  |

### core.UserNotification

Persönlicher Hinweis: Titel, Text, Link, gelesen

- Lesen: die Person selbst
- Schreiben: System
- Zugriffswege: Web, App (API), Push, E-Mail
- Nachweis: nein
- Frist technisch: keine technische Löschung (siehe docs/LOESCHKONZEPT.md, Lücken)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Fristen-Erinnerungen und Wochenübersicht (Arten deadline_due, sop_due) gehen an Schichtleitung, Master-Admin und Personen mit passender Funktion nach eigenem Abo, Lesefristen persönlich an die offenen Personen der Zielgruppe; nie an Auditor oder Wachenterminal. Sie nennen Gerät, Fahrzeug, Charge, Mangel oder Dienstanweisung, aber keine anderen Personen. Per E-Mail nur nach eigener Wahl der Person. Zeitgesteuert nur zwischen 06:00 und 22:00 Uhr (Ruhezeit). Technische Hinweise zum Server (Art system_health, Host-Überwachung) erhalten nur Master-Admins echter Wachen: übersetzte Codes, Zeiten und Zahlen, keine Inhalte aus Staffeta. Neben Posteingang und Push gehen sie, wenn E-Mail eingerichtet ist, an die E-Mail-Adresse der Master-Admins und an HEALTH_ALERT_EMAIL (docs/BETRIEB-PI-LAN.md).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `kind` |  | Auswahl |  |
| `title` |  | Freitext |  |
| `body` |  | Freitext |  |
| `url` |  | Freitext |  |
| `dedupe_key` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `read_at` |  | Zeitpunkt |  |

### core.WorkerJobState

Zeitplan des notify-workers: letzter Lauf der Fristen-Erinnerungen, Woche der letzten Wochenübersicht

- Lesen: Master-Admin
- Schreiben: System
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht
- Hinweis: Nur Zeitpunkte und Anzahlen, keine Personen; der Master-Admin echter Wachen sieht den Stand unter System (ohne Anzahl, nicht in der öffentlichen Demo).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `name` |  | Wert |  |
| `last_started_at` |  | Zeitpunkt |  |
| `last_finished_at` |  | Zeitpunkt |  |
| `last_failed_at` |  | Zeitpunkt |  |
| `last_period` |  | Wert |  |
| `last_count` |  | Wert |  |

<a id="modul-mpg"></a>

## Medizinprodukte (MPBetreibV)

Bestandsverzeichnis, Prüffristen, Funktionskontrollen und Einweisungen.

- Schalter: `Station.mpg_enabled`
- Bereiche: `/mpg/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Letzte Prüfungen und Funktionskontrollen mit Namen | `mpg_dashboard` | Inhaltsrollen | **ja** |  |
| Einweisungen und Kontrollen eines Geräts mit Namen | `mpg_device_detail` | Inhaltsrollen | **ja** |  |
| Einweisungsmatrix aller Mitglieder mit Quote je Person | `mpg_geraetepass` | Inhaltsrollen | **ja** | für alle Inhaltsrollen sichtbar |
| Bestandsverzeichnis als CSV (ohne Personen) | `mpg_export_bestandsverzeichnis` | Inhaltsrollen | nein |  |

### core.DeviceRoutineCheck

Funktionskontrolle mit Person und Ergebnis

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Nachtrag vom Papierbogen: „Ereigniszeitpunkt (Papierbogen)“ nur mit Häkchen, nicht in der Zukunft und höchstens 365 Tage zurück; das bisherige Zeitfeld bleibt die Erfassung. Nicht am Wachenterminal. Das Audit nennt nur Häkchen und Ereigniszeit. Als Person speichert ein Nachtrag, wer ihn erfasst (Anzeige „erfasst von …“); das Kürzel laut Bogen steht nur auf dem Original. Ein Nachtrag prüft deshalb keine Geräteeinweisung. Ein nachgetragenes „Nein“ sperrt das Gerät nur, wenn keine neuere Kontrolle vorliegt. Das 5-Minuten-Storno zählt ab der Erfassung.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `device` |  | Verweis |  |
| `performed_by` |  | Person (Konto) | bei einem Nachtrag vom Papierbogen die Person, die ihn erfasst hat |
| `checked_at` |  | Zeitpunkt | Erfassung im Wachbuch; danach richtet sich das 5-Minuten-Storno |
| `passed` | Funktionskontrolle bestanden | Wert |  |
| `battery_ok` | Akkus / Energieversorgung einsatzklar | Wert |  |
| `visual_ok` | Sichtprüfung / Zubehör vollständig | Wert |  |
| `function_ok` | Selbsttest / Funktionsprüfung OK | Wert |  |
| `notes` | Feststellungen / Notiz | Freitext |  |
| `is_cancellation` | Storno-Eintrag | Wert |  |
| `cancels_check` | Stornierte Funktionskontrolle | Verweis |  |
| `is_paper_backfill` | Nachtrag vom Papierbogen | Wert |  |
| `occurred_at` | Ereigniszeitpunkt (Papierbogen) | Zeitpunkt | Zeit laut Papierbogen, nur bei einem Nachtrag gesetzt (Datenbank-Bedingung) |

### core.DeviceTrainingRecord

Einweisung: Person, einweisende Person, Datum

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `device` |  | Verweis |  |
| `trainee` |  | Person (Konto) |  |
| `instructor` | Einweiser / Gerätebeauftragter (§ 11 MPBetreibV) | Kontakt/Name | Name der einweisenden Person als Text |
| `trained_at` | Schulungsdatum | Zeitpunkt |  |
| `valid_until` | Gültig bis | Zeitpunkt |  |
| `notes` | Bemerkung | Freitext |  |
| `created_at` |  | Zeitpunkt |  |

### core.MaintenanceLog

STK/MTK/DGUV-Prüfung mit prüfender Stelle

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `device` |  | Verweis |  |
| `station` |  | Verweis |  |
| `kind` | Prüfungsart | Auswahl |  |
| `performed_at` | Prüfungsdatum | Zeitpunkt |  |
| `performed_by` | Prüfer / Medizintechnik-Fachbetrieb | Kontakt/Name | Name der prüfenden Person oder Firma als Text |
| `passed` | Bestanden (Keine Sicherheitsmängel) | Wert |  |
| `next_due_date` | Nächste Fälligkeit | Zeitpunkt |  |
| `findings` | Prüfbefund / Festgestellte Mängel | Freitext |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### core.MedicalDevice

Medizingerät mit Fristen und Status

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: Schichtleitung, Master-Admin, System
- Zugriffswege: Web, Display, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Stammdaten, Bearbeitung möglich. Anlegen, Bearbeiten und Freigabe: Schichtleitung und Master-Admin; Anlegen auch über den Stammdaten-Import (Master-Admin, setzt „Aus Altbestand übernommen am“). Den Status ändern alle Inhaltsrollen über Funktionskontrollen und Mängelmeldungen; Prüfungen setzen die Fristen neu. Nicht löschen, sondern außer Betrieb nehmen (Schichtleitung und Master-Admin); die Nachweise bleiben.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `slug` |  | Wert |  |
| `name` | Gerätebezeichnung | Freitext |  |
| `category` | Gerätekategorie | Auswahl |  |
| `risk_class` | Risikoklasse | Auswahl |  |
| `manufacturer` | Hersteller | Freitext |  |
| `model_type` | Typ / Modell | Freitext |  |
| `serial_number` | Seriennummer | Freitext |  |
| `inventory_number` | Inventarnummer / Barcode | Wert |  |
| `udi_di` | UDI-DI (GTIN) | Wert |  |
| `ce_notified_body` | CE-Kennnummer (z. B. 0123) | Wert |  |
| `year_of_manufacture` | Baujahr | Wert |  |
| `acquired_at` | Anschaffungsdatum | Zeitpunkt |  |
| `decommissioned_at` | Außerbetriebnahme | Zeitpunkt | Datum der Außerbetriebnahme; das Gerät bleibt mit seinen Nachweisen erhalten |
| `legacy_imported_at` | Aus Altbestand übernommen am | Zeitpunkt | nur beim Stammdaten-Import gesetzt; frühere Prüfungen liegen auf Papier |
| `location` | Standort / Fahrzeug | Freitext |  |
| `current_status` | Betriebsstatus | Auswahl |  |
| `status_note` | Status-Bemerkung | Freitext |  |
| `requires_training` | Einweisungspflichtig gem. § 11 MPBetreibV | Wert |  |
| `is_anlage_1` | Anlage 1 MPBetreibV (STK-Pflicht) | Wert |  |
| `is_anlage_2` | Anlage 2 MPBetreibV (MTK-Pflicht) | Wert |  |
| `stk_interval_months` | STK-Intervall (Monate) | Wert |  |
| `mtk_interval_months` | MTK-Intervall (Monate) | Wert |  |
| `dguv_interval_months` | DGUV V3 Intervall (Monate) | Wert |  |
| `next_stk_date` | Nächste STK | Zeitpunkt |  |
| `next_mtk_date` | Nächste MTK | Zeitpunkt |  |
| `next_dguv_date` | Nächste DGUV V3 | Zeitpunkt |  |
| `last_routine_check` | Letzter Funktionscheck | Zeitpunkt | nach Zeit laut Bogen, wenn die neueste Kontrolle ein Nachtrag ist |
| `manual_url` | Online-Bedienungsanleitung | Link |  |
| `notes` | Hinweise / Medizinproduktebuch-Notizen | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

<a id="modul-lager"></a>

## Lager und Material

Artikel, Chargen, Bestände und Bewegungen (FEFO, Kühlware, Rückruf).

- Schalter: `Station.warehouse_enabled`
- Bereiche: `/lager/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Letzte Bewegungen mit Namen | `warehouse_dashboard` | Inhaltsrollen | **ja** |  |
| Bewegungen eines Artikels mit Namen | `warehouse_item_detail` | Inhaltsrollen | **ja** |  |
| Verfallsliste als CSV (ohne Personen) | `warehouse_export_fefo` | Inhaltsrollen | nein |  |
| Nachbestellvorschlag (ohne Personen) | `warehouse_reorder_proposal` | Inhaltsrollen | nein |  |

### core.ItemBatch

Charge mit Verfall und Rückruf

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, Display, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Stammdaten der Charge; Rückruf und Entnahme aus der Kühlung ändern sie. Die Bewegungen stehen in core.StockMovement.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `item` |  | Verweis |  |
| `station` |  | Verweis |  |
| `batch_number` | Chargennummer (Lot) | Wert |  |
| `manufacturer_exp_date` | Hersteller-MHD (aufgedruckt) | Zeitpunkt |  |
| `out_of_fridge_date` | Datum der Kühlkettenunterbrechung | Zeitpunkt |  |
| `calculated_exp_date` | Effektives Verfallsdatum | Zeitpunkt |  |
| `is_recalled` | Charge zurückgerufen / gesperrt | Wert |  |
| `recall_reason` | Rückrufgrund | Freitext |  |
| `created_at` |  | Zeitpunkt |  |

### core.MedicalItem

Artikel mit Mindestbestand

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, Display, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Anlegen: Schichtleitung und Master-Admin, auch über den Stammdaten-Import (Master-Admin).

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `slug` |  | Wert |  |
| `name` | Artikelbezeichnung | Freitext |  |
| `category` |  | Auswahl |  |
| `unit` | Einheit | Auswahl |  |
| `pzn` | PZN (Pharmazentralnummer) | Wert |  |
| `gtin` | GTIN / EAN | Wert |  |
| `min_stock` | Mindestbestand Wache | Wert |  |
| `target_stock` | Sollbestand Wache | Wert |  |
| `requires_cooling` | Kühlpflichtig (2–8 °C) | Wert |  |
| `room_temp_max_days` | Max. Tage bei Raumtemperatur | Wert |  |
| `notes` | Dosierung / Lagerhinweise | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.StockItem

Bestand je Lagerort

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: Inhaltsrollen
- Zugriffswege: Web, Display, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Display: nur Summe für den Mindestbestand.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `item` |  | Verweis |  |
| `batch` |  | Verweis |  |
| `location` |  | Verweis |  |
| `quantity` | Menge | Wert |  |
| `updated_at` |  | Zeitpunkt |  |

### core.StockMovement

Bewegung: Menge, Art, Person

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Append-only. Nur Bestand, kein Verbrauch je Einsatz. Der Stammdaten-Import bucht den Anfangsbestand als „Übernahme Altbestand“ mit der importierenden Person.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `item` |  | Verweis |  |
| `batch` |  | Verweis |  |
| `source_location` | Von Lagerort | Verweis |  |
| `target_location` | Nach Lagerort | Verweis |  |
| `quantity` | Menge | Wert |  |
| `kind` | Buchungsart | Auswahl |  |
| `actor` |  | Person (Konto) |  |
| `note` | Grund / Beleg | Freitext |  |
| `created_at` |  | Zeitpunkt |  |

### core.StorageLocation

Lagerort

- Lesen: Inhaltsrollen
- Schreiben: System, Master-Admin
- Zugriffswege: Web, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Die Standardlagerorte legt Staffeta beim ersten Aufruf des Lagers an; weitere Lagerorte legt der Master-Admin unter Verwaltung → Lagerorte oder über den Stammdaten-Import an. Nicht löschbar.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `slug` |  | Wert |  |
| `name` | Lagerort-Bezeichnung | Freitext |  |
| `kind` |  | Auswahl |  |
| `is_cold_storage` | Kühlpflichtiger Lagerort (Kühlschrank) | Wert |  |
| `parent` | Übergeordneter Lagerort | Verweis |  |
| `description` |  | Freitext |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-fuhrpark"></a>

## Fuhrpark

Fahrzeuge, Fristen, Übernahme und Desinfektion.

- Schalter: `Station.fleet_enabled`
- Bereiche: `/fuhrpark/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Letzte Desinfektionen mit Namen | `fleet_dashboard` | Inhaltsrollen | **ja** | ohne Stufe, Einwirkzeit und Bemerkung, für alle Rollen (Entscheidung D2) |
| Übernahmen und Desinfektionen eines Fahrzeugs mit Namen | `fleet_vehicle_detail` | Inhaltsrollen | **ja** | Stufe, Einwirkzeit und Bemerkung einer Desinfektion nur für die durchführende Person, Schichtleitung und Master-Admin (Entscheidung D2) |
| Fahrzeugliste als CSV (ohne Personen) | `fleet_export_csv` | Inhaltsrollen | nein |  |

### core.DisinfectantMaster

Desinfektionsmittel

- Lesen: Inhaltsrollen
- Schreiben: System, Master-Admin, Superuser (Django-Admin)
- Zugriffswege: Web, Export/Datei, Django-Admin (lesen, anlegen, ändern)
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Das Standardmittel legt Staffeta beim ersten Aufruf des Fuhrparks an; weitere Mittel pflegt der Master-Admin unter Verwaltung → Desinfektionsmittel. Nicht löschen, sondern „In Gebrauch“ abwählen; ein Mittel bleibt immer in Gebrauch.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `name` | Handelsname | Freitext |  |
| `manufacturer` | Hersteller | Freitext |  |
| `spectrum` | Wirkspektrum | Freitext |  |
| `default_exposure_minutes` | Standard-Einwirkzeit (Minuten) | Wert |  |
| `is_vah_listed` | VAH-gelistet | Wert |  |
| `is_active` | In Gebrauch | Wert | nicht löschen, sondern aus dem Gebrauch nehmen |

### core.DisinfectionLevel

Stufe des Desinfektionsplans: Name, Mittel, Freigaberegel, Einwirkzeit, Bestätigung

- Lesen: Inhaltsrollen
- Schreiben: System, Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Kein Nachweis. Die Standardstufen legt Staffeta an (Migration und erster Aufruf des Fuhrparks). Mittel, Freigaberegel und Einwirkzeit bestätigen Schichtleitung, Master-Admin und Mitglieder mit der Funktion Hygiene im Desinfektionsplan. Die Namen der Stufen sehen alle Inhaltsrollen in der Auswahl des Protokolls; welche Stufe eine Desinfektion hatte, sehen nur die durchführende Person, Schichtleitung und Master-Admin (Entscheidung D2). Nicht löschen, sondern „In Verwendung“ abwählen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `name` | Stufe | Wert | Umfang oder Wirkbereich, nie ein Erreger (Prüfung beim Speichern) |
| `disinfectant` | Desinfektionsmittel | Verweis |  |
| `release_rule` | Freigabe | Auswahl |  |
| `exposure_minutes` | Einwirkzeit (Minuten) | Wert |  |
| `is_active` | In Verwendung | Wert |  |
| `rule_confirmed_at` | Bestätigt am | Zeitpunkt |  |
| `rule_confirmed_by` | Bestätigt von | Person (Konto) | bestätigt die Stufe im Desinfektionsplan |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.DisinfectionProtocol

Desinfektion: Fahrzeug, Mittel, Stufe, Person, Beginn, Einwirkzeit

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Entscheidung D2: Stufe, Einwirkzeit, Sperre und Bemerkung sehen nur die durchführende Person, Schichtleitung und Master-Admin; alle anderen Inhaltsrollen sehen „Desinfektion“ mit Datum, Mittel und Person. Display, Sperrbildschirm, Wachenterminal, App und CSV nennen nie eine Stufe. Nachtrag vom Papierbogen: „Ereigniszeitpunkt (Papierbogen)“ nur mit Häkchen, nicht in der Zukunft und höchstens 365 Tage zurück; das bisherige Zeitfeld bleibt die Erfassung. Nicht am Wachenterminal. Das Audit nennt nur Häkchen und Ereigniszeit. Als Person speichert ein Nachtrag, wer ihn erfasst (Anzeige „erfasst von …“); das Kürzel laut Bogen steht nur auf dem Original. Bei einem Nachtrag ist „Beginn Desinfektion“ die Erfassung; der Beginn laut Bogen steht in der Ereigniszeit, und für Nachträge gilt dieselbe Sichtbarkeit (Entscheidung D2). Der Bogen nennt keine Stufe: Bei einem Nachtrag ist sie freiwillig, die Einwirkzeit ergibt sich aus „Frei ab“ laut Bogen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `vehicle` |  | Verweis |  |
| `performed_by` |  | Person (Konto) | bei einem Nachtrag vom Papierbogen die Person, die ihn erfasst hat |
| `disinfectant` |  | Verweis |  |
| `level` | Stufe | Verweis | nur für die durchführende Person, Schichtleitung und Master-Admin sichtbar (Entscheidung D2); bei einem Nachtrag vom Papierbogen freiwillig (der Bogen nennt keine Stufe) |
| `started_at` | Beginn Desinfektion | Zeitpunkt | Erfassung im Wachbuch; bei einem Nachtrag steht der Beginn laut Bogen in der Ereigniszeit |
| `exposure_minutes` | Einwirkzeit (Minuten) | Wert | nur für die durchführende Person, Schichtleitung und Master-Admin sichtbar (Entscheidung D2) |
| `lock_timer_applied` | Einwirkzeit-Sperre angewendet | Wert | nur für die durchführende Person, Schichtleitung und Master-Admin sichtbar (Entscheidung D2) |
| `notes` | Bemerkung (keine Patienten- oder Einsatzangaben) | Freitext | nur für die durchführende Person, Schichtleitung und Master-Admin sichtbar (Entscheidung D2); Bemerkungen von vor Migration 0067 (Feld „Transportgrund“) leert der einmalige Befehl `cleanup_legacy_data` |
| `is_paper_backfill` | Nachtrag vom Papierbogen | Wert |  |
| `occurred_at` | Ereigniszeitpunkt (Papierbogen) | Zeitpunkt | Zeit laut Papierbogen, nur bei einem Nachtrag gesetzt (Datenbank-Bedingung) |

### core.Vehicle

Fahrzeug mit Fahrzeugzustand, Füllständen und Fristen

- Lesen: Inhaltsrollen, Wachen-Display
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API), Display, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Stammdaten, Bearbeitung möglich. Anlegen und Bearbeiten: Schichtleitung und Master-Admin. Fahrzeugzustand, Kilometerstand und Füllstände ändern alle Inhaltsrollen über Zustandswechsel, Übernahme, Desinfektion und Mängelmeldung. Nicht löschen, sondern außer Betrieb nehmen (Schichtleitung und Master-Admin); Übernahmen und Desinfektionen bleiben.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `slug` |  | Wert |  |
| `call_sign` | Funkrufname (OPTA) | Freitext |  |
| `license_plate` | Amtliches Kennzeichen | Wert |  |
| `vehicle_type` |  | Auswahl |  |
| `chassis_manufacturer` | Fahrgestell | Freitext |  |
| `body_manufacturer` | Kofferaufbau | Freitext |  |
| `year_of_manufacture` | Baujahr | Wert |  |
| `tactical_status` | Fahrzeugzustand | Auswahl |  |
| `status_note` | Status-Bemerkung | Freitext |  |
| `current_mileage` | Kilometerstand (km) | Wert |  |
| `fuel_level_percent` | Kraftstoff (%) | Wert |  |
| `has_adblue` | AdBlue vorhanden | Wert |  |
| `adblue_level_percent` | AdBlue (%) | Wert |  |
| `o2_pressure_bar` | Sauerstoffdruck (bar) | Wert |  |
| `next_hu_date` | Nächste Hauptuntersuchung (§ 29 StVZO) | Zeitpunkt |  |
| `next_sp_date` | Nächste Sicherheitsprüfung (SP) | Zeitpunkt |  |
| `next_uvv_date` | Nächste UVV-Prüfung (DGUV V70) | Zeitpunkt |  |
| `next_stretcher_service_date` | Tragentisch-Wartung (10g / DIN EN 1789) | Zeitpunkt |  |
| `last_disinfection` | Letzte Desinfektion | Zeitpunkt | nach Beginn laut Bogen, wenn die neueste Desinfektion ein Nachtrag ist |
| `disinfection_locked_until` | Desinfektions-Sperre aktiv bis | Zeitpunkt |  |
| `is_active` | Im aktiven Wachdienst | Wert | aus: außer Betrieb genommen; Übernahmen und Desinfektionen bleiben erhalten |
| `notes` | Fahrzeugakte / Besonderheiten | Freitext |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.VehicleHandover

Fahrzeugübernahme: Person, Kilometerstand, Füllstände, Prüfpunkte

- Lesen: Inhaltsrollen
- Schreiben: Inhaltsrollen
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Nachtrag vom Papierbogen: „Ereigniszeitpunkt (Papierbogen)“ nur mit Häkchen, nicht in der Zukunft und höchstens 365 Tage zurück; das bisherige Zeitfeld bleibt die Erfassung. Nicht am Wachenterminal. Das Audit nennt nur Häkchen und Ereigniszeit. Als Person speichert ein Nachtrag, wer ihn erfasst (Anzeige „erfasst von …“); das Kürzel laut Bogen steht nur auf dem Original. Ein Nachtrag zählt niemanden zur Besatzung für Benachrichtigungen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `vehicle` |  | Verweis |  |
| `crew_member` |  | Person (Konto) | bei einem Nachtrag vom Papierbogen die Person, die ihn erfasst hat |
| `performed_at` |  | Zeitpunkt | Erfassung im Wachbuch |
| `mileage` | Kilometerstand | Wert |  |
| `fuel_percent` | Tankfüllstand (%) | Wert |  |
| `adblue_percent` | AdBlue (%) | Wert |  |
| `o2_pressure_bar` | Sauerstoffdruck (bar) | Wert |  |
| `btm_seal_intact` | BTM-Plombe unversehrt | Wert |  |
| `medical_devices_checked` | Medizingeräte-Selbsttests OK | Wert |  |
| `vehicle_clean` | Patientenraum & Fahrerkabine sauber | Wert |  |
| `notes` | Feststellungen / Bemerkung | Freitext |  |
| `is_paper_backfill` | Nachtrag vom Papierbogen | Wert |  |
| `occurred_at` | Ereigniszeitpunkt (Papierbogen) | Zeitpunkt | Zeit laut Papierbogen, nur bei einem Nachtrag gesetzt (Datenbank-Bedingung) |

<a id="modul-orga"></a>

## Dienstanweisungen und Telefonbuch

Dienstanweisungen mit Version und Lesequittung, Telefonbuch der Wache.

- Schalter: `Station.orga_enabled`
- Bereiche: `/orga/`

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Quittierungsliste einer Dienstanweisung mit Namen | `sop_detail` | Schichtleitung, Master-Admin | **ja** | Namen nur mit Vereinbarung (Station: „Namen bei Lesebestätigungen anzeigen“, Standard aus); ohne Vereinbarung nur Anzahl und Quote der Zielgruppe. Bei einer Zielgruppe von ein oder zwei Personen lässt auch die Quote auf Einzelne schließen (docs/MITBESTIMMUNG-VORLAGE.md) |
| Quittierungsnachweis als CSV mit Namen | `sop_export_audit` | Schichtleitung, Master-Admin | **ja** | Namen nur mit Vereinbarung; ohne Vereinbarung nur Anzahl der Lesebestätigungen je Version |

### core.SOPDocument

Dienstanweisung: Nummer, Titel, Status, Fristen, Zielgruppe nach Rolle und Funktion

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, App (API), Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Stammdaten, Bearbeitung möglich; die Texte stehen versioniert in core.SOPRevision. Nicht löschen, sondern außer Kraft setzen; Versionen und Quittierungen bleiben.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `slug` |  | Wert |  |
| `doc_number` | Dokumentennummer | Wert |  |
| `title` | Titel der Dienstanweisung | Freitext |  |
| `category` |  | Auswahl |  |
| `status` |  | Auswahl |  |
| `current_version` | Aktuelle Version | Wert |  |
| `valid_from` | Gültig ab | Zeitpunkt |  |
| `review_due_date` | Nächste Überprüfung (QM) | Zeitpunkt |  |
| `ack_due_date` | Lesefrist bis | Zeitpunkt |  |
| `target_role` | Zielgruppe (Rolle) | Wert |  |
| `target_function` | Zielgruppe (Funktion) | Wert |  |
| `requires_acknowledgment` | Pflichtquittierung für Personal | Wert |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `updated_at` |  | Zeitpunkt |  |

### core.SOPReceipt

Lesequittung: Person, Version, Zeit

- Lesen: die Person selbst, Schichtleitung, Master-Admin
- Schreiben: die Person selbst
- Zugriffswege: Web, App (API), Export/Datei
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Mitglieder sehen nur ihren eigenen Stand (auch in der App). Namen sieht die Leitung nur mit Vereinbarung. Nicht am Wachenterminal und nicht für Auditoren.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `sop` |  | Verweis |  |
| `revision` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `acknowledged_at` | Quittiert am | Zeitpunkt |  |
| `ip_address` | IP-Adresse | Netzwerk/Gerät | seit 0.26.1 nicht mehr befüllt; Altwerte entfernt der einmalige Befehl `cleanup_legacy_data`; Sicherungen behalten sie bis zum Ablauf |
| `user_agent` | Browser / Gerät | Netzwerk/Gerät | seit 0.26.1 nicht mehr befüllt; Altwerte entfernt der einmalige Befehl `cleanup_legacy_data`; Sicherungen behalten sie bis zum Ablauf |

### core.SOPRevision

Version mit Text, Prüfsumme und Freigabe

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `sop` |  | Verweis |  |
| `version_label` | Versionsnummer | Wert |  |
| `content_markdown` | Volltext / Anweisungsinhalt | Freitext |  |
| `content_hash` | SHA-256 Prüfsumme | Wert | SHA-256 des Dokumenttexts, kein Geheimnis |
| `change_summary` | Änderungsbegründung / Changelog | Freitext |  |
| `approved_by` | Freigegeben durch (ÄLRD / Wachleitung) | Person (Konto) |  |
| `effective_date` | Inkrafttreten | Zeitpunkt |  |
| `created_at` |  | Zeitpunkt |  |

### core.StationContact

Telefonbuch: Einrichtung, Ansprechperson, Nummern

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web, Export/Datei
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `name` | Einrichtung / Name | Kontakt/Name | Einrichtung oder Person |
| `contact_person` | Ansprechpartner / Funktion | Kontakt/Name |  |
| `category` |  | Auswahl |  |
| `phone_primary` | Hauptrufnummer | Kontakt/Name |  |
| `phone_secondary` | Notfalltelefon / Direktwahl | Kontakt/Name |  |
| `notes` | Zuständigkeit / Erreichbarkeit | Freitext |  |
| `is_speed_dial` | In Schnellwahlleiste anzeigen | Wert |  |
| `order_rank` | Sortierung | Wert |  |

<a id="modul-safety"></a>

## Arbeitssicherheit

Formularvorlagen und Unterweisungen mit Terminen, Nachweisen und Fristen.

- Schalter: `Station.safety_enabled`
- Bereiche: `/arbeitssicherheit/`

### safety.SafetyForm

Formularvorlage: Titel, Rechtsgrundlage, Wiederholung, Status

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: keine automatische Löschung; bleibt, bis die Wache den Eintrag nicht mehr braucht
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Stammdaten; der Wortlaut steht versioniert in safety.SafetyFormRevision. Nicht löschen, sondern außer Kraft setzen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `kind` |  | Auswahl |  |
| `title` | Titel | Freitext |  |
| `legal_basis` | Rechtsgrundlage | Freitext |  |
| `interval_months` | Wiederholung nach Monaten | Wert |  |
| `requires_oral_part` | Mündlicher Teil erforderlich | Wert |  |
| `status` |  | Auswahl |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### safety.SafetyFormRevision

Version einer Formularvorlage mit Text und Feldliste

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `form` |  | Verweis |  |
| `version` |  | Wert |  |
| `content` |  | Freitext |  |
| `fields` |  | strukturierte Angaben |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

### safety.SafetyRecord

Nachweis: Person, Version, Antworten und Zeit der Bestätigung

- Lesen: die Person selbst, Schichtleitung, Master-Admin
- Schreiben: die Person selbst
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Mitglieder sehen nur ihre eigenen Nachweise. Frist: 5 Jahre empfohlen, vom Betreiber festzulegen. Nicht am Wachenterminal und nicht für Auditoren.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `form` |  | Verweis |  |
| `revision` |  | Verweis |  |
| `user` |  | Person (Konto) |  |
| `session` |  | Verweis |  |
| `answers` |  | strukturierte Angaben |  |
| `confirmed_at` |  | Zeitpunkt |  |

### safety.SafetySession

Termin einer mündlichen Unterweisung: Datum und unterweisende Person

- Lesen: Inhaltsrollen
- Schreiben: Schichtleitung, Master-Admin
- Zugriffswege: Web
- Nachweis: ja, append-only (Anwendung und Datenbankrechte)
- Löschschutz: verknüpfte Einträge lassen sich nicht löschen, solange dieser Nachweis besteht (PROTECT)
- Frist technisch: keine automatische Löschung; Web und App bieten kein Löschen an; Aufbewahrung laut Löschkonzept
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Frist: 5 Jahre empfohlen, vom Betreiber festzulegen.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `form` |  | Verweis |  |
| `revision` |  | Verweis |  |
| `held_on` | Durchgeführt am | Zeitpunkt |  |
| `instructor` |  | Person (Konto) |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |

<a id="modul-papier"></a>

## Papier-Rückfallebene

Druckansichten für den Ausfall des Wachbuchs: leere Formulare, Fristenliste und Telefonbuch (docs/OFFLINE-BETRIEB.md).

- Schalter: immer aktiv
- Bereiche: `/papier/`
- Hinweis: Keine eigenen Tabellen; liest nur Daten der Module Fuhrpark, Medizinprodukte, Lager, Dienstanweisungen und Checklisten (Zugriffsweg Export/Datei). Kein Zugang für Auditoren und nicht am Wachenterminal. Ausgefüllte Blätter sind Nachweise auf Papier und bleiben bei der Wachleitung.

**Auswertungen und Personenlisten**

| Ausgabe | URL-Name | Rollen | Personenbezug | Hinweis |
| --- | --- | --- | --- | --- |
| Fristen der Woche: Fahrzeuge, Medizingeräte, Dienstanweisungen, Material (ohne Personen) | `paper_deadlines` | Inhaltsrollen | nein |  |
| Telefonbuch zum Ausdrucken mit Ansprechpersonen und Rufnummern | `paper_phonebook` | Inhaltsrollen | **ja** | Kontakte wie im Telefonbuch der Wache; keine Konten |
| Leere Checklisten zum Abhaken | `paper_checklists` | Inhaltsrollen | nein |  |
| Leeres Blatt Fahrzeugübernahme je Fahrzeug | `paper_vehicle_handover` | Inhaltsrollen | nein |  |
| Leeres Desinfektionsblatt je Fahrzeug, ohne Spalten für Stufe, Einwirkzeit und Bemerkung | `paper_disinfection` | Inhaltsrollen | nein | Entscheidung D2; das Blatt liegt offen im Fahrzeug |
| Leere Funktionskontrolle der Medizingeräte je Standort | `paper_device_checks` | Inhaltsrollen | nein |  |

<a id="modul-display"></a>

## Wachen-Display

Anzeige für einen Monitor in der Wache über einen Display-Link.

- Schalter: `Station.display_enabled`
- Bereiche: `/display/`, `/einstellungen/display/`

### core.DisplayToken

Display-Link (nur Hash) mit Anzeigeauswahl

- Lesen: Master-Admin
- Schreiben: Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: gilt bis Ablauf oder Widerruf; widerrufene und abgelaufene Einträge bleiben ohne technische Löschung
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `label` | Bezeichnung | Wert |  |
| `token_hash` |  | Geheimnis/Prüfwert |  |
| `layout_config` | Bildschirm-Konfiguration | strukturierte Angaben |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |
| `revoked_at` |  | Zeitpunkt |  |
| `last_used_at` |  | Zeitpunkt |  |

<a id="modul-terminal"></a>

## Wachenterminal

Gemeinsames Touch-Gerät an der Wache mit Wachen-Code (docs/PI-WACHENTERMINAL.md).

- Schalter: Einstellung TERMINAL_ENABLED
- Bereiche: `/terminal/`, `/team/terminal/`

### core.StationTerminal

Registriertes Terminal (nur Hash), Fehlversuche, letzte Nutzung

- Lesen: Master-Admin
- Schreiben: Master-Admin, System
- Zugriffswege: Web, Wachenterminal
- Nachweis: nein
- Frist technisch: gilt bis Ablauf oder Widerruf; widerrufene und abgelaufene Einträge bleiben ohne technische Löschung
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `label` |  | Wert |  |
| `token_hash` |  | Geheimnis/Prüfwert |  |
| `created_by` |  | Person (Konto) |  |
| `created_at` |  | Zeitpunkt |  |
| `last_used_at` |  | Zeitpunkt |  |
| `revoked_at` |  | Zeitpunkt |  |
| `failed_attempts` |  | Wert |  |
| `locked_until` |  | Zeitpunkt |  |

### core.StationTerminalCode

Wachen-Code (nur Hash) und Dienstkonto

- Lesen: Master-Admin
- Schreiben: Master-Admin
- Zugriffswege: Web
- Nachweis: nein
- Frist technisch: solange die Installation besteht; Änderung durch Master-Admin
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `code_hash` |  | Geheimnis/Prüfwert |  |
| `service_user` |  | Person (Konto) |  |
| `set_by` |  | Person (Konto) |  |
| `updated_at` |  | Zeitpunkt |  |

### core.TerminalPairing

Einmaliger Code zum Koppeln eines Handys

- Lesen: System
- Schreiben: die Person selbst, System
- Zugriffswege: Web, App (API)
- Nachweis: nein
- Frist technisch: gilt 120 Sekunden; abgelaufene Codes löscht die nächste Kopplung nach einem Tag
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `membership` |  | Verweis |  |
| `code_hash` |  | Geheimnis/Prüfwert |  |
| `created_at` |  | Zeitpunkt |  |
| `expires_at` |  | Zeitpunkt |  |
| `used_at` |  | Zeitpunkt |  |

<a id="modul-demo"></a>

## Öffentliche Demo

Zeitlich begrenzte Demo-Wache je Besuch.

- Schalter: Einstellung DEMO_SANDBOX
- Bereiche: `/demo/`, `/demo-einstieg/`

### core.DemoDailyStat

Tageszähler der Demo ohne Personenbezug

- Lesen: Superuser (Django-Admin)
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: ohne Personenbezug; bleibt, solange die Installation besteht

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `day` |  | Zeitpunkt |  |
| `started` |  | Wert |  |
| `tour_completed` |  | Wert |  |
| `feedback` |  | Wert |  |

### core.DemoSandbox

Demo-Besuch mit eigener Demo-Wache

- Lesen: System
- Schreiben: System
- Zugriffswege: nur intern
- Nachweis: nein
- Frist technisch: beim Abmelden, nach 30 Minuten ohne Aktivität oder spätestens nach 120 Minuten (DEMO_SANDBOX_IDLE_MINUTES, DEMO_SANDBOX_MAX_MINUTES)
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `station` |  | Verweis |  |
| `token` |  | Geheimnis/Prüfwert |  |
| `created_at` |  | Zeitpunkt |  |
| `last_seen_at` |  | Zeitpunkt |  |
| `ended_at` |  | Zeitpunkt |  |
| `ready_at` |  | Zeitpunkt |  |

<a id="modul-feedback"></a>

## Rückmeldungen

Rückmeldungen über ein öffentliches Formular, Name und E-Mail freiwillig.

- Schalter: Einstellung FEEDBACK_ENABLED
- Bereiche: `/feedback/`, `/einstellungen/feedback/`

### core.Feedback

Rückmeldung mit Text, Bewertung, freiwillig Name und E-Mail

- Lesen: Master-Admin
- Schreiben: öffentlich, Master-Admin
- Zugriffswege: öffentliche Seite, Web
- Nachweis: nein
- Frist technisch: 365 Tage (FEEDBACK_RETENTION_DAYS, `housekeeping`); vorher von Hand löschbar
- Frist festgelegt: laut freigegebenem Löschkonzept: [festlegen]
- Hinweis: Lesen nur der Master-Admin der Betreiber-Wache.

| Feld | Bezeichnung | Art | Hinweis |
| --- | --- | --- | --- |
| `id` |  | Wert |  |
| `created_at` |  | Zeitpunkt |  |
| `kind` | Art | Auswahl |  |
| `message` | Nachricht | Freitext |  |
| `role` | Ich bin | Auswahl |  |
| `rating` | Bewertung | Wert |  |
| `name` | Name | Kontakt/Name | freiwillig |
| `email` | E-Mail für eine Antwort | Kontakt/Name |  |
| `from_demo` |  | Wert |  |
| `status` |  | Auswahl |  |

## Daten auf Endgeräten

| Name | Art | Zweck und Dauer |
| --- | --- | --- |
| `rwsth_session` | Cookie, HttpOnly | Anmeldung; 12 Stunden |
| `rwsth_csrf` | Cookie, HttpOnly | Schutz vor gefälschten Formularen; 364 Tage |
| `wachbuch_language` | Cookie, HttpOnly | gewählte Sprache; 365 Tage; gesetzt beim Sprachwechsel und bei der Anmeldung, wenn im Profil eine Sprache hinterlegt ist |
| `wb_mfa_hint` | Cookie, HttpOnly | Hinweis auf den zweiten Faktor mit „Später“ weggelegt; 180 Tage; Wert immer 1, ohne Angabe zur Person |
| `wb_theme` | Cookie, per JavaScript lesbar | helle oder dunkle Darstellung; 365 Tage |
| `rwsth_terminal` | Cookie, HttpOnly | Gerätegeheimnis eines registrierten Wachenterminals; 5 Jahre; nur auf Terminals |
| `wb_terminal_size` | Cookie, per JavaScript lesbar | Darstellungsgröße in Prozent; 365 Tage; ohne Angabe zur Person; nur auf Terminals |
| `rwsth_display` | Cookie, HttpOnly | Display-Link; 365 Tage; nur auf Display-Geräten |
| `rwsth-installed`, `rwsth-install-dismissed` | localStorage | Hinweis zur Installation als App ausgeblendet |
| `wachbuch-push` | localStorage | nur bei eingeschaltetem Web-Push: Prüfwerte, für welches Konto dieser Browser Push erneuert und wann er zuletzt gefragt hat |
| `staffeta-chat-trust-…` | localStorage | nur bei eingeschaltetem Chat: je Konto die Konto-IDs der Kollegen mit bekannter oder bestätigter Sicherheitsnummer und wer in einer Unterhaltung mitliest; keine Namen, Texte oder Schlüssel; bleibt beim Abmelden, damit ein ausgetauschter Schlüssel auffällt |
| `staffeta-chat-media-notice-…` | localStorage | Hinweis zu Bildern und Videos im Chat gelesen; Wert immer 1 |
| `staffeta-chat-background-…` | localStorage | je Konto der Name des gewählten Hintergrundbilds im Chat; nur nach eigener Auswahl |
| privater Chat-Schlüssel | sessionStorage | nur bei eingeschaltetem Chat; im Speicher liegt nur eine Hälfte, die andere im offenen Fenster (window.name); „Sperren“ und Abmelden löschen beide |
| Service Worker | Browser-Cache | Programmdateien, Offline-Seite und zuletzt aufgerufene Seiten für die Anzeige ohne Netz, nie Chat und Post; Abmelden leert den Cache; auf Wachenterminals gesperrt |
| App | Gerät | App-Token im sicheren Speicher; Lesecache ab App 1.1 laut docs/CLIENT-OFFLINE-CONTRACT.md |

## Außerhalb der Datenbank

| Ort | Inhalt | Frist |
| --- | --- | --- |
| Sicherungen (Backup-Volume, `./backups`) | vollständige Datenbank | 7 Tage (BACKUP_RETENTION_DAYS in scripts/backup-loop.sh) |
| Docker-Protokolle | Ausgaben der Dienste, darunter das Zugriffsprotokoll von Gunicorn mit Absenderadresse, Pfad und Browserkennung; Aktivierungslinks geschwärzt (core/gunicorn_logging.py) | nur Größe: 3 × 10 MB je Dienst (docker-compose.yml), keine Zeitgrenze |
| Proxy-Protokolle (Caddy oder eigener Proxy) | Zugriffe mit IP-Adresse | laut Betreiber |
| Offsite-Kopie | verschlüsselte Sicherung | laut Betreiber (docs/OPERATIONS.md) |
| Statusdatei der Host-Überwachung (`/var/lib/wachwerk-health/status.json`, nur lesend in web und notify-worker) | nur Codes, Zeiten und Zahlen der letzten Prüfung, ohne Personen, Texte, Hostnamen oder Geheimnisse | bei jedem Lauf überschrieben (alle 5 Minuten) |
| Ausgedruckte Blätter der Papier-Rückfallebene | ausgefüllt: Namenskürzel, Zeiten und Ergebnisse | laut Betreiber (docs/OFFLINE-BETRIEB.md) |

Externe Dienste und Datenflüsse an Dritte: docs/DATENFLUESSE.md.
