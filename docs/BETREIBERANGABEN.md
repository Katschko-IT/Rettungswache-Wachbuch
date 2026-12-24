# Betreiberangaben: eine Datei für Webseite, Testserver und Demo

Impressum, Datenschutz und Kontakt stehen an drei Stellen: auf der Webseite
(`staffeta.de`), auf dem Server der Wache oder Testserver und auf der
öffentlichen Demo. Damit die Angaben überall gleich sind, gibt es **eine**
Datei: `betreiber.json`.

- Vorlage: [`deploy/betreiber.example.json`](../deploy/betreiber.example.json)
  mit leeren Werten und einer Erklärung je Feld.
- Kopie anlegen und ausfüllen: `cp deploy/betreiber.example.json betreiber.json`
- Die ausgefüllte Datei gehört **nicht** ins Repository. `.gitignore` und
  `.dockerignore` schließen `betreiber.json` aus.

> **Nur bestätigte Angaben eintragen.** Nichts schätzen und nichts aus alten
> Unterlagen übernehmen. Was unbekannt ist, bleibt leer; der Befehl unten sagt,
> was fehlt. Ob die Angaben rechtlich genügen, prüft der Betreiber – die
> Software prüft nur, ob Felder ausgefüllt und richtig geschrieben sind.

## Aufbau

- `format` ist immer `1`.
- Alle Werte sind Text in Anführungszeichen, nur `public_site` ist `true` oder
  `false`.
- Felder mit `_` am Anfang sind Erklärungen und werden nicht gelesen.
- Ein unbekannter Feldname ist ein Fehler. So geht kein Tippfehler unter.

## Felder für Server und Webseite

Die Namen sind dieselben wie unter Verwaltung → „Impressum & Datenschutz“.

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `public_site` | ja | `true`: aus dem Internet erreichbar. Für Webseite und Demo immer `true`. |
| `operator_name` | ja | Person oder Organisation, die die Seite betreibt |
| `legal_form` | bei Organisationen | Rechtsform |
| `represented_by` | bei Organisationen | vertretungsberechtigte Person(en) |
| `street` | bei `public_site` = `true` | Straße und Hausnummer, kein Postfach |
| `postal_code` | bei `public_site` = `true` | Postleitzahl |
| `city` | ja | Ort |
| `country` | nein | leer = Deutschland |
| `email` | bei `public_site` = `true` | steht öffentlich im Impressum |
| `phone` | nein, bitte prüfen | zweiter schneller Kontaktweg |
| `register_entry` | wenn vorhanden | Registergericht und Nummer |
| `vat_id` | wenn vorhanden | Umsatzsteuer-Identifikationsnummer, **nicht** die Steuernummer |
| `content_responsible` | nur bei redaktionellen Inhalten | verantwortlich für den Inhalt, Name und Anschrift |
| `impressum_extra` | nein | weitere Pflichtangaben als Text |
| `privacy_email` | nein | Kontakt für Datenschutzfragen; leer = `email` |
| `supervisory_authority` | empfohlen | zuständige Datenschutz-Aufsichtsbehörde |
| `server_location` | ja | `station` (eigener Server in der Wache), `germany`, `eu` oder `other` |
| `hosting_provider` | wenn der Server nicht in der Wache steht | Name und Sitz des Rechenzentrums |

Stehen Demo und Testserver an verschiedenen Orten, braucht jeder Server seine
eigene Kopie mit passendem `server_location` und `hosting_provider`.

## Felder nur für die Webseite

Der Server prüft sie, speichert sie aber nicht. Adressen beginnen mit
`https://`.

| Feld | Pflicht | Vorgabe |
| --- | --- | --- |
| `website_url` | ja, für die Webseite | `https://staffeta.de` |
| `demo_url` | nein | `https://demo.staffeta.de` |
| `app_url` | nein | `https://app.katschko.de/staffeta/` |
| `repository_url` | nein | Quellcode auf GitHub |
| `contact_hint` | nein | ein bis zwei Sätze, wofür und wie man sich meldet (höchstens 500 Zeichen) |
| `website_hosting` | ja, für die Webseite | leer. `server` (eigener Server) oder `github_pages` |
| `website_log_days` | bei `server` | leer. Tage, die Zugriffsprotokolle des Webservers bleiben; `0` = keine Zugriffsprotokolle, wie in `deploy/website/Caddyfile` |

Die letzten beiden Felder machen die Datenschutz-Seite wahr: Sie beschreibt den
Server, auf dem die Webseite wirklich liegt. Bei `server` nennt sie auch
`server_location` und `hosting_provider`. Liegt die Webseite woanders als der
Testserver, braucht sie eine eigene Kopie der Datei.

## Webseite und Folien bauen

```bash
python3 site/build.py --file betreiber.json --check                 # nur prüfen
python3 site/build.py --file betreiber.json --out _site             # Webseite
python3 site/build.py --file betreiber.json --praesentation --out _praesentation
```

Fehlt eine Pflichtangabe, nennt der Befehl die Felder und baut nichts. Ein
früherer Stand bleibt unverändert. Veröffentlichen: [`site/README.md`](../site/README.md).
Ablauf für den ausfüllenden Agenten:
[`HERMES-BETREIBERANGABEN.md`](HERMES-BETREIBERANGABEN.md).

## Auf einem Server übernehmen

Gilt für Testserver und Demo gleich. Der Befehl gehört zu Server-Versionen ab
0.29.0. Zuerst den Einrichtungsassistenten (`/setup/`) abschließen, sonst
bricht der Befehl ab: Der Assistent würde die Angaben überschreiben. Er
verlangt bereits Name und Ort; diese ersetzt danach `--overwrite`.

Im Installationsordner, die ausgefüllte Datei liegt daneben:

```bash
# 1. Nur prüfen: zeigt, was fehlt und was sich ändern würde
docker compose exec -T web python manage.py betreiber_uebernehmen --file - --dry-run < betreiber.json

# 2. Übernehmen
docker compose exec -T web python manage.py betreiber_uebernehmen --file - < betreiber.json

# Schon ausgefüllte Angaben ebenfalls ersetzen
docker compose exec -T web python manage.py betreiber_uebernehmen --file - --overwrite < betreiber.json
```

`--file -` liest die Datei über die Eingabe, sie muss also nicht in den
Container kopiert werden. Ohne Docker geht auch ein Pfad:
`python manage.py betreiber_uebernehmen --file betreiber.json`.

So verhält sich der Befehl:

- Er prüft nach denselben Regeln wie das Formular in den Einstellungen.
- Fehlt eine Pflichtangabe oder ist etwas falsch, ändert er **nichts** und
  nennt alle betroffenen Felder.
- Ausgefüllte Angaben bleiben ohne `--overwrite` stehen und werden aufgezählt.
- Leere Felder der Datei löschen nie etwas. Zum Leeren das Formular in den
  Einstellungen nehmen.
- Im Audit-Log steht, welche Felder sich geändert haben, nicht die Werte. Auch
  die Ausgabe nennt keine Werte.
- Die Pflicht zum zweiten Faktor und Datenschutzbeauftragte sind nicht Teil der
  Datei; beides steht in den Einstellungen.

Danach `/impressum/` und `/datenschutz/` ansehen und vom Betreiber freigeben
lassen.
