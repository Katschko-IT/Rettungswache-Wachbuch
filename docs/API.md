# API für Mobile- und Drittclients

Stand: 20. August 2026 · Server **0.16.x** · OpenAPI **1.2.2**.

Versionierte JSON-API unter `/api/v1/` für den AGPL-Client [Wachbuch-Client](https://github.com/Katschko-IT/Wachbuch-Client) und kontrollierte Drittclients.

## Grundsätze

- selbst gehostete Clients ohne Browser-Session
- stabile Verträge unter `/api/v1/`
- widerrufbare App-Tokens (`wb_…`, Klartext nur einmal)
- stationsbezogene Rechte über die bestehende Mitgliedschaft
- Rollen- und Modulregeln werden serverseitig erzwungen
- kanonische strukturierte JSON-Fehler mit Korrelations-ID
- keine Patienten-, Einsatz-, Alarmierungs-, ePCR- oder Personalaktendaten

## Authentifizierung

```http
Authorization: Token <geheim>
```

`Bearer <geheim>` wird ebenfalls akzeptiert.

### Token erzeugen

Bevorzugt wird ein App-Token unter **Mein Konto → App-Tokens** (`/konto/api/`). Alternativ steht `POST /api/v1/token/` beziehungsweise `/api/v1/anmeldung/` zur Verfügung.

```json
{ "username": "user@example.org", "password": "…", "label": "Android App" }
```

Die Antwort enthält das Token einmalig. Bei Konten mit verpflichtender MFA erzwingt der Server die MFA-Regeln auch am Token-Endpunkt. Relevante Fehlercodes sind `mfa_required` und `mfa_setup_required`; der Client darf diese nicht als generischen Serverfehler behandeln.

Passwortwechsel oder expliziter Widerruf deaktivieren aktive App-Tokens entsprechend den Serverregeln.

### Token widerrufen

`DELETE /api/v1/token/` (Alias `DELETE /api/v1/anmeldung/`) deaktiviert **nur** das in `Authorization` vorgelegte Token. Der native Client ruft den Endpunkt beim Logout best-effort auf und räumt den lokalen Speicher danach in jedem Fall. Ohne Authorization antwortet der Server mit `401 auth_required`.

## Kanonischer Fehlervertrag

Fehlerantworten verwenden:

```json
{
  "ok": false,
  "error": {
    "code": "validation_error",
    "message": "…",
    "correlation_id": "…"
  }
}
```

Kanonische Codes: `validation_error`, `auth_required`, `forbidden`, `no_active_membership` (Token gültig, Mitgliedschaft entzogen – Client meldet ab), `mfa_required`, `mfa_setup_required`, `not_found`, `conflict`, `payload_too_large`, `unsupported_media_type`, `rate_limit`, `server_error`.

## Endpunkte v1

| Methode | Pfad | Zweck |
| --- | --- | --- |
| GET | `/api/v1/` | Discovery + Capabilities |
| GET | `/api/v1/openapi.yaml` | OpenAPI-Schema |
| POST | `/api/v1/token/`, `/anmeldung/` | App-Token gegen Login, MFA-Regeln gelten |
| DELETE | `/api/v1/token/`, `/anmeldung/` | Vorliegendes App-Token widerrufen |
| GET | `/api/v1/status/` | Auth-/Mitgliedschaftsstatus |
| GET | `/api/v1/me/` | Nutzer, Rolle, Station, Module |
| GET | `/api/v1/uebersicht/` | Dashboard + Wachalltag-Zähler |
| GET/POST | `/api/v1/handovers/` | Übergaben lesen/anlegen |
| GET | `/api/v1/handovers/<id>/` | Übergabe-Detail |
| POST | `/api/v1/handovers/<id>/status/` | Übergabestatus |
| GET/POST | `/api/v1/uebergaben/` … | Deutsche Handovers-Aliase |
| GET | `/api/v1/handovers/<id>/acks/` | Quittierungen lesen |
| POST | `/api/v1/handovers/<id>/ack/` | Pro Benutzer idempotent quittieren |
| GET/POST | `/api/v1/defects/` | Mängel lesen/anlegen |
| GET/PATCH | `/api/v1/defects/<id>/` | Mangel + Verlauf/Fotos lesen bzw. Metadaten ändern |
| POST | `/api/v1/defects/<id>/status/` | Mangelstatus ändern |
| GET/POST | `/api/v1/defects/<id>/attachments/` | Mängelfotos lesen/hochladen |
| GET | `/api/v1/attachments/<id>/` | Authentifiziertes Foto herunterladen |
| GET/POST | `/api/v1/assets/` | Fahrzeug-/Gerätestatus und Stammdaten |
| POST | `/api/v1/assets/<asset_id>/status/` | Status/Notiz ändern |
| GET/POST | `/api/v1/inventory/` | Schlüssel-/Poolgeräte |
| POST | `/api/v1/inventory/<item_id>/checkout/` | Ausgeben |
| POST | `/api/v1/inventory/<item_id>/checkin/` | Zurückgeben |
| GET/POST | `/api/v1/kalender/` | Termine (laufende und kommende, mit `description`) |
| GET/POST | `/api/v1/kaffeekasse/` | Kasse; `scope` = `station` (nur Kassenwart, Wachensaldo) oder `own` (eigene Buchungen); `monthly_fee_euros` und `own` (offen, Guthaben, Monate) für jede Person; POST nur Kassenwart (optional `method` für Einzahlungen) |
| POST | `/api/v1/kaffeekasse/bezahlt/` | „Ich habe bezahlt“: eigene Zahlung (`method` = `cash`/`transfer`/`paypal`/`wero`, `amount_euros`, optional `note`); Antwort enthält den neuen Stand (`own`, `payment`) |
| GET | `/api/v1/checklisten/` | Checklisten mit Prüfpunkten (`item_details`: Kennung, Text, Pflicht, Einheit, Grenzwerte), letztem Lauf, Zwischenstand und Fälligkeit |
| POST | `/api/v1/checklisten/<id>/erledigt/` | Lauf abschließen mit `item_results`; mit `is_draft: true` Zwischenstand speichern |
| POST | `/api/v1/checklisten/<id>/abschluss/` | Client-Alias des Abschlusses |
| GET/POST/PUT | `/api/v1/checklisten/<id>/zwischenstand/` | gemeinsamen Zwischenstand der Wache lesen (GET) oder ersetzen (POST und PUT gleichbedeutend) |
| GET/PUT/DELETE | `/api/v1/checklisten/<id>/schedule/` | tägliche/wöchentliche/monatliche Wiederholung |
| GET | `/api/v1/reports/` | leichte Stationsauswertung |

Die vollständige, maschinenlesbare Beschreibung ist `core/api/openapi_v1.yaml` und wird unter `/api/v1/openapi.yaml` ausgeliefert.

## Wachalltag-Datenmodell

### Übergaben: Offene Punkte der Vorschicht und Rückbestätigung

Jede Übergabe in Liste und Detail enthält `open_for_next_shift` (ja/nein).
`GET /api/v1/handovers/` liefert zusätzlich auf oberster Ebene
`open_from_previous_shift` mit `handovers` (offene, für die Folgeschicht
markierte Übergaben) und `vehicle_defects` (offene Mängel der letzten
24 Stunden an Fahrzeugen mit Fahrzeugübernahme im selben Zeitraum, nur bei
aktivem Fuhrparkmodul). `GET /api/v1/handovers/<id>/` liefert ebenfalls
`open_from_previous_shift` (ohne die geöffnete Übergabe selbst) sowie
`responses` mit den append-only Rückbestätigungen (`kind`: `understood` oder
`question`, `kind_label`, `note`, `by`, `display_name`, `at`).

### Übergaben: Nachtrag vom Papierbogen

Seit 0.28 enthält jede Übergabe in Liste, Detail und Übersicht
`is_paper_backfill` (ja/nein) und `occurred_at` (Ereigniszeit laut
Papierbogen, ISO 8601, sonst `null`). `created_at` bleibt die Erfassung im
Wachbuch. Clients zeigen einen Nachtrag gekennzeichnet an, etwa
„Nachtrag vom Papierbogen · Ereignis <Zeit> · erfasst <Zeit>“.

`POST /api/v1/handovers/` nimmt beide Felder an:

- `occurred_at` ist mit `is_paper_backfill: true` Pflicht, liegt nicht in der
  Zukunft und höchstens 365 Tage zurück; sonst 422 mit `fields.occurred_at`.
- `occurred_at` ist Text (ISO 8601) oder `null`, `is_paper_backfill` ein
  Wahrheitswert. Andere JSON-Typen (Zahl, Liste, Objekt) ergeben ebenfalls 422
  mit dem Feld in `fields`.
- Die Ereigniszeit gilt auf die Minute; Sekunden werden abgeschnitten (wie im
  Formular der Weboberfläche).
- Ohne `is_paper_backfill` wird `occurred_at` nicht gespeichert.
- Ein Nachtrag löst keinen Web-Push aus.
- Das Dienstkonto des Wachenterminals kann keinen Nachtrag anlegen (422 mit
  Hinweis in `fields.__all__`).

### Mängel

Mängel besitzen Titel, Beschreibung, Bezug zu Fahrzeug/Gerät, Priorität, Kategorie, Zuständigkeit, Frist und Status. Seit 0.28 ist der Titel beim Anlegen (`POST /api/v1/defects/`) optional: Ohne Titel bildet der Server wie das Mangelformular „Kategorie: Bezug“ in der Wachensprache. Änderungen erzeugen stationsbezogene Ereignisse/Audit-Einträge. Ein identischer Statuswechsel erzeugt keinen zweiten Status-Event.

`GET /api/v1/defects/` sortiert fachlich: offen → in Bearbeitung → wartend →
erledigt, innerhalb davon dringend → wichtig → normal, dann nach Frist. Die
Liste ist paginiert:

| Parameter | Bedeutung |
| --- | --- |
| `limit` | Einträge pro Seite, 1–200, Standard 100 |
| `offset` | Startposition, Standard 0 |
| `active=1` | erledigte Mängel ausblenden |
| `status`, `priority`, `overdue=1` | Filter wie bisher |
| `asset` (auch `asset_ref`) | Mängel zu genau einem Bezug (seit 0.28): Schlüssel `vehicle:<id>`, `device:<id>`, `asset:<id>`, Kurzname eines Fahrzeugs oder Geräts, `asset_id` aus „Geräte & Fahrzeuge“ oder der Bezug als Text. Text zählt nur bei exakt gleichem Wortlaut (Groß-/Kleinschreibung und Leerraum egal), nie als Teilstring: „RTW 1“ findet nicht „RTW 10“. Verknüpfte Mängel (`vehicle`, `medical_device`) zählen unabhängig vom Text. Ist der Text exakt ein Name eines Fahrzeugs oder Geräts (etwa der Rufname allein, wenn er eindeutig ist), zählen auch dessen verknüpfte Mängel, wie beim Hinweis „bereits gemeldet“ im Mangelformular. Immer nur die eigene Wache. |

Antwort: `{"ok": true, "count": <Gesamtzahl>, "results": [...], "next": <Pfad oder null>, "previous": <Pfad oder null>}`.
`next`/`previous` sind relative Pfade mit allen Filtern; Clients folgen ihnen,
statt selbst Offsets zu berechnen.

### Fotos

Mängelfotos sind authentifiziert und stationsisoliert. Erlaubt sind JPEG, PNG, WebP und PDF. Der Server prüft MIME/Format, Signatur und die tatsächliche Decodierbarkeit, bevor Daten persistiert werden. Jedes Bild wird aus den Bildpunkten neu als JPEG geschrieben, ohne EXIF, GPS, Kameradaten, XMP oder Kommentare; lässt es sich nicht neu schreiben, wird es abgelehnt (415) statt im Original gespeichert. Das gilt seit 0.28 auch für Anhänge an Übergaben, Pinnwand und Neuigkeiten im Web. Grenzen (Web und API gleich):

- maximal **5 MiB je Datei** (Server); der offizielle Client verkleinert Fotos vorab auf höchstens 2 MiB
- maximal **25 Megapixel je Bild**
- maximal **8 Anhänge je Mangel**
- maximal **12 MiB Gesamtgröße je Mangel**

Die Binärdaten werden als Base64 in JSON transportiert; der HTTP-Request ist dadurch rund ein Drittel größer als die Datei. Wachbuch erlaubt standardmäßig **10 MiB** Request-Body (`DATA_UPLOAD_MAX_MEMORY_SIZE`); ein vorgeschalteter Reverse Proxy muss mindestens 8 MiB zulassen. Lehnt der Proxy vorher ab, liefert er oft HTML statt JSON – Clients werten dann den Statuscode (413) aus.

Die Limits schützen vor manipulierten/defekten Dateien, Dekompressionsrisiken und ungebremstem Datenbankwachstum. Fotos dürfen keine Patienten-/Einsatzdaten enthalten.

### Assets und Inventar

Fahrzeuge/Geräte besitzen einen operationalen Status (`ready`, `limited`, `workshop`, `oob`) mit Ereignisverlauf. Schlüssel und Poolgeräte werden transaktional ausgegeben/zurückgenommen; eine bestehende Ausgabe wird nicht still überschrieben.

### Quittierungen und Checklisten

Eine Übergabe kann pro Benutzer einmal quittiert werden. Wiederkehrende Checklisten unterstützen täglich, wöchentlich und monatlich. Nach Abschluss wird die konfigurierte Kadenz bis zur ersten Fälligkeit in der Zukunft fortgeschrieben; lange Rückstände bleiben dadurch nicht künstlich weiter überfällig. Ein Nachtrag vom Papierbogen, dessen Ereigniszeit vor dem laufenden Zyklus liegt, schreibt die Fälligkeit nicht fort. Sonst rechnet der Nachtrag von seiner Ereigniszeit aus weiter, nicht von jetzt: Die Fälligkeit springt auf den ersten Termin nach dem Bogen und kann in der Vergangenheit liegen. Zyklen nach dem Bogen ohne eigenen Lauf bleiben so überfällig (`overdue: true`).

Checklisten-Läufe (seit 0.28) prüfen Web und App mit derselben Logik (`core/checklists_service.py`):

- `item_results` ist ein Objekt mit der Kennung des Prüfpunkts aus `item_details` als Schlüssel und je `status` (`ok`, `not_ok`, `na`), `value` (Messwert, Zahl oder Text mit Dezimalkomma) und `reason`. Ein Abschluss ohne Ergebnisse ist ein Fehler 400 (`validation_error`, Liste in `errors`). Pflichtpunkte brauchen ein Ergebnis, „entfällt“ eine Begründung, Messpunkte bei `ok`/`not_ok` einen Messwert. Beim Abschluss wird ein Wert außerhalb der Grenzwerte `not_ok` mit automatischer Begründung; 0 ist ein echter Grenzwert. Ein Zwischenstand speichert Status und Begründung so, wie sie gesendet wurden; ausgewertet wird erst der Messwert beim Abschluss. NaN, Infinity, Werte über 999999,99, fremde Kennungen, Einträge ohne Objekt und Schalter, die nicht `true`/`false` (oder `1`/`0`) sind, sind ebenfalls ein 400.
- Jedes gespeicherte Ergebnis enthält eine Kopie des Prüfpunkts (Text, Einheit, Grenzwerte, Pflicht). Spätere Änderungen an der Checkliste ändern alte Läufe nicht.
- Ein Lauf wird einmal gespeichert (append-only) und löscht den Zwischenstand. Für „nicht in Ordnung“ entsteht ein Mangel mit Rückverweis auf den Lauf; gibt es für denselben Prüfpunkt noch einen offenen Mangel aus dieser Checkliste, verweist das Ergebnis auf ihn (`defects_linked`) statt einen zweiten anzulegen.
- Der Zwischenstand gehört der Wache: Die nächste Person setzt ihn fort. Speichern ersetzt ihn vollständig.
- Nachtrag vom Papierbogen: `is_paper_backfill: true` mit `occurred_at` (nicht in der Zukunft, höchstens 365 Tage zurück).
- Das Dienstkonto „Wachenterminal“ schließt keine Checklisten mit `requires_personal_login` ab und trägt keine Papierbögen nach.

### Reports

`/reports/` liefert nur leichte Stationsorganisation: offene/überfällige Mängel, überfällige Checks, Asset-Einsatzklarquote, ausgegebene Pools und unquittierte aktive Übergaben. Die Auswertung ist nicht für individuelle Leistungsbewertung vorgesehen.

**Veraltet: `defects_by_owner` (seit 0.26.1).** Das Feld zählte offene Mängel
je zuständiger Person. Das sind Leistungsdaten über Beschäftigte und liegen
außerhalb der Produktgrenze. Der Server liefert das Feld nur noch als leere
Liste (`"defects_by_owner": []`), damit ältere Clients nicht brechen.
Ältere App-Versionen zeigen unter der Überschrift zu den Mängeln je Person
dann „Keine Mängel“, auch wenn Mängel offen sind – maßgeblich ist die Zahl
`open_defects`. Die App (Wachbuch-Client ab 1.1) zeigt den
Abschnitt nicht mehr. Clients sollen das Feld nicht mehr
auswerten und den Abschnitt entfernen. Das Feld entfällt in einer späteren
API-Version. Eine Auswertung je Person gibt es nicht, auch nicht als
Ersatzfeld.

## Scopes

Bestehende Scopes bleiben bewusst kompatibel:

`read:me`, `read:handovers`, `write:handovers`, `read:calendar`, `write:calendar`, `read:coffee`, `write:coffee`, `read:checklists`, `write:checklists`.

Wachalltag-Ressourcen nutzen aktuell die passenden Handovers-/Checklists-Scopes plus Rollen- und Stationsprüfung. Ein Scope ersetzt niemals die fachliche Rollenprüfung.

## Rate-Limits

Angemeldete Anfragen werden pro Person gezählt, nicht pro IP (alle Handys im
Wachen-WLAN teilen sich hinter NAT eine Adresse). Nur Anmeldung und
Token-Ausgabe zählen zusätzlich nach Client-IP. Eine `429`-Antwort enthält
`Retry-After` in Sekunden.

`POST /api/v1/token/` (Alias `/anmeldung/`) hat zwei Grenzen je Minute: 30
Anfragen je Adresse (IPv6: je /64-Netz), gleich mit welchem Benutzernamen, und
10 je Adresse und Benutzername. Die Grenze je Adresse wird zuerst geprüft; eine
abgelehnte Anfrage erreicht weder die Passwortprüfung noch den zweiten Zähler.
Apps melden sich einmal je Gerät an, eine Wache hinter einer gemeinsamen
Adresse erreicht die Grenze im Alltag nicht.

## Retry-Regeln für Clients

Clients dürfen GETs sowie nachweislich idempotente Operationen erneut senden. Nicht-idempotente Mutationen wie Token-Erzeugung, Mangelanlage, Foto-Upload, Asset-/Inventar-Stammdaten oder Checklistenabschluss dürfen bei verlorener Antwort **nicht automatisch wiederholt** werden. Checkout/Checkin, identische Statussetzung und Quittierung besitzen serverseitige Idempotenz-/Zustandsregeln.

## Offline-Lesen

Maßgeblich ist [`CLIENT-OFFLINE-CONTRACT.md`](CLIENT-OFFLINE-CONTRACT.md): Der offizielle Client darf nur die dort freigegebenen Antworten (eigene Mitgliedschaft, Aufgaben, Checklisten, Übergabeliste ohne Inhalt) verschlüsselt, an Server+Token gebunden und höchstens 24 Stunden zwischenspeichern; für Admin, Kassenwart und Auditor gar nicht. Cache-Fallback ist nur bei echten Netzwerkfehlern zulässig. `401`/`403` dürfen niemals durch alte Offline-Daten verdeckt werden.

## Betrieb

- TLS vor dem App-Port
- Authorization-Header nicht loggen
- Korrelations-ID für Support/Fehleranalyse verwenden
- Reverse Proxy für Uploads auf mindestens 12 MiB Request-Body konfigurieren (Foto bis 5 MiB plus Formular; die mitgelieferten nginx-Vorlagen setzen `client_max_body_size 12M`, Caddy 20 MB)
- Push-Endpunkte folgen der serverseitigen HTTPS-/Port-/Host-Allowlist
- `/healthz/` bleibt außerhalb der Produkt-API
- Backup/Restore vor Pilot-/Produktivbetrieb testen

Siehe auch [`CLIENT.md`](CLIENT.md), [`ARCHITECTURE.md`](ARCHITECTURE.md), [`ASVS-L2.md`](ASVS-L2.md) und `core/api/openapi_v1.yaml`.


## Benachrichtigungen (ab 0.24.0)

| Methode | Pfad | Zweck |
| --- | --- | --- |
| `GET` | `/api/v1/benachrichtigungen/` | persönlicher Posteingang: `unread_count`, `results[]` mit `id`, `kind`, `key`, `title`, `body`, `url`, `created_at`, `read`; optional `?kinds=vehicle_ready,coffee_due` (kommagetrennt, ab 0.28): nur diese Arten, unbekannte werden ignoriert |
| `POST` | `/api/v1/benachrichtigungen/<id>/gelesen/` | als gelesen markieren (nur eigene) |
| `POST` | `/api/v1/benachrichtigungen/gelesen/` | ab 0.28: alle ungelesenen Hinweise der Arten aus `kinds` (JSON-Liste oder kommagetrennt) als gelesen markieren; ohne bekannte Art `400` |
| `GET` | `/api/v1/dienstanweisungen/` | ab 0.28: eigene Lesepflichten (in Kraft, mit Textstand, Zielgruppe nach Rolle und Funktion): `id`, `doc_number`, `title`, `revision` (`id`, `version`), `ack_due_date`, `overdue`, `acknowledged`, `acknowledged_at`, `in_target_group`, `url` (Webseite der Dienstanweisung); `?offen=1` nur noch nicht bestätigte. Keine anderen Personen, keine Quote |
| `POST` | `/api/v1/dienstanweisungen/<id>/quittieren/` | ab 0.28: aktuelle Version bestätigen, wie im Web (nur „In Kraft“, nur eigenes Konto, nie Wachenterminal oder Auditor); speichert Person, Version und Zeit, keine IP-Adresse und keinen Browser; optional `{"revision": <id>}` (ganze Zahl, sonst `400`) – gibt es inzwischen eine neuere Version, `409`. Antwort `201` (neu) oder `200` (schon bestätigt) |
| `GET` | `/api/v1/fahrzeuge/sperren/` | laufende Desinfektionssperren der Fahrzeuge, die die Person besetzt: `vehicle_id`, `call_sign`, `locked_until` (ISO 8601), `key`, `title`, `body` – die App plant daraus eine lokale Erinnerung |
| `POST`/`DELETE` | `/api/v1/push/geraete/` | APNs-/FCM-Token an- bzw. abmelden (`platform`, `token`, optional `app_version`) |

Alle Endpunkte brauchen den Scope `read:me`. Fahrzeuge werden nie automatisch
freigegeben; der Hinweis fordert die Besatzung zur Prüfung und Freigabe auf.

Arten im Posteingang: `vehicle_ready`, `coffee_due`, `system_health` (nur
Master-Admins), `mpg_training_missing`, `deadline_due` (Fristen-Erinnerungen
und Wochenübersicht) und `sop_due` (Lesefrist einer Dienstanweisung). Eine App,
die nur einige Arten anzeigt, fragt mit `kinds` genau diese ab; so verdrängen
ungelesene Fristen-Erinnerungen keine Hinweise, die die App kennt.
Native Push-Zustellung: [`PUSH-RELAY.md`](PUSH-RELAY.md).
