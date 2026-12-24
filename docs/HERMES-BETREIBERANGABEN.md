# Anleitung für Hermes: Betreiberangaben eintragen

Ziel: Impressum, Datenschutz und Kontakt auf Webseite, Folien, Testserver und
Demo aus **einer** Datei füllen. Du füllst sie aus, der Betreiber bestätigt sie.

## Regeln

1. **Nie raten.** Jede Angabe kommt vom Betreiber. Nichts aus Git-Verlauf,
   Kontodaten, alten Seiten oder dem Internet übernehmen.
2. Unklar oder unbekannt: Feld leer lassen und nachfragen.
3. **Keine Geheimnisse** in diese Datei: keine Passwörter, Schlüssel, Tokens
   oder privaten Adressen, die nicht veröffentlicht werden sollen. Alles darin
   wird öffentlich.
4. `betreiber.json` **nicht committen**. Das Repository ist öffentlich. Ein
   Impressum, das einmal darin steht, bleibt im Verlauf, auch nach dem Löschen.
   Auch `_site/` und `_praesentation/` nicht committen.
5. **Veröffentlichen erst nach ausdrücklicher Freigabe** des Betreibers.
6. Rechtstexte nicht selbst bewerten. Die Software prüft nur, ob Felder gefüllt
   und richtig geschrieben sind.

## 1. Datei anlegen

Im Ordner des Server-Repositorys:

```bash
cp deploy/betreiber.example.json betreiber.json
chmod 600 betreiber.json
git check-ignore betreiber.json   # muss „betreiber.json“ ausgeben
```

## 2. Betreiber fragen

| Feld | Frage an den Betreiber |
| --- | --- |
| `public_site` | bleibt `true`: Webseite, Testserver und Demo stehen im Internet |
| `operator_name` | Wer betreibt die Seiten, Person oder Organisation? |
| `legal_form`, `represented_by` | Nur Organisation: Welche Rechtsform, wer vertritt sie? |
| `street`, `postal_code`, `city`, `country` | Welche Anschrift soll öffentlich im Impressum stehen? Kein Postfach. Land leer = Deutschland |
| `email` | Welche E-Mail-Adresse soll öffentlich stehen? |
| `phone` | Soll eine Telefonnummer dazu? Falls nein: Gibt es einen anderen schnellen Kontaktweg? |
| `register_entry`, `vat_id` | Gibt es einen Registereintrag oder eine Umsatzsteuer-Identifikationsnummer? Nie die Steuernummer |
| `content_responsible`, `impressum_extra` | Sind weitere Angaben Pflicht, etwa bei redaktionellen Inhalten? |
| `privacy_email` | Eigene Adresse für Datenschutzfragen? Leer = `email` |
| `supervisory_authority` | Welche Datenschutz-Aufsichtsbehörde ist zuständig? |
| `server_location`, `hosting_provider` | Wo steht der Server, wer betreibt das Rechenzentrum (Name und Sitz)? |
| `website_hosting` | Liegt die Webseite auf dem eigenen Server (`server`) oder bei GitHub (`github_pages`)? |
| `website_log_days` | Schreibt der Webserver Zugriffsprotokolle? Wie viele Tage bleiben sie? `0` = keine |
| `website_url`, `demo_url`, `app_url`, `repository_url` | Vorgaben stimmen? Was noch nicht antwortet, leer lassen |
| `contact_hint` | Möchtest du ein bis zwei Sätze zum Kontakt? |

Alle Werte stehen in Anführungszeichen, nur `public_site` nicht. Mehr zu jedem
Feld: [`BETREIBERANGABEN.md`](BETREIBERANGABEN.md).

Stehen Webseite, Testserver und Demo an verschiedenen Orten, je Ort eine Kopie
mit passendem `server_location` und `hosting_provider` anlegen. Namen wie
`betreiber.json` in getrennten Ordnern **außerhalb** des Repositorys verwenden.

## 3. Webseite bauen und zeigen

```bash
python3 site/build.py --file betreiber.json --check
python3 site/build.py --file betreiber.json --out _site
python3 -m http.server 8899 --bind 127.0.0.1 --directory _site
```

Meldet der Befehl „fehlt“, ist nichts gebaut. Fehlende Felder erfragen und
wiederholen. Danach diese Seiten ansehen und dem Betreiber zeigen:

- `http://127.0.0.1:8899/kontakt.html`, `/impressum.html`, `/datenschutz.html`
- `http://127.0.0.1:8899/en/contact.html`, `/en/imprint.html`, `/en/privacy.html`

Der Betreiber geht die Liste durch, die der Befehl am Ende ausgibt. Wichtig ist
die Datenschutz-Seite: Stimmen Standort, Anbieter und Protokolle mit dem Server
überein? Läuft ein weiterer Dienst davor? Gibt es eine Datenschutzbeauftragte
oder einen Datenschutzbeauftragten? Dafür hat die Datei kein Feld; dann erst
klären, bevor die Webseite online geht.

## 4. Folien

```bash
python3 site/build.py --file betreiber.json --praesentation --out _praesentation
```

`_praesentation/index.html` öffnen, letzte Folie prüfen.

## 5. Testserver (`cloud.staffeta.de`)

Im Installationsordner auf dem Testserver, ab Server 0.29.0 und nach dem
Einrichtungsassistenten:

```bash
docker compose exec -T web python manage.py betreiber_uebernehmen --file - --dry-run < betreiber.json
docker compose exec -T web python manage.py betreiber_uebernehmen --file - < betreiber.json
```

Der erste Befehl ändert nichts und zeigt, was fehlt. Sind Name und Ort schon aus
dem Assistenten gefüllt, nach Rückfrage `--overwrite` anhängen. Dann
`https://cloud.staffeta.de/impressum/` und `/datenschutz/` prüfen.

## 6. Demo (`demo.staffeta.de`)

Die Demo ist eine **eigene** Installation mit eigener Datenbank, nie der
Testserver ([`DEMO.md`](DEMO.md)). Im Installationsordner der Demo dieselben
zwei Befehle ausführen, mit der Datei, deren `server_location` und
`hosting_provider` zur Demo passen. Dann `https://demo.staffeta.de/impressum/`
und `/datenschutz/` prüfen.

Auf Testserver und Demo beschreibt `/datenschutz/` die Software. Die Seite nennt
selbst, was der Betreiber noch ergänzen muss, etwa Fristen für Protokolle.
Datenschutzbeauftragte trägt er unter Verwaltung → „Impressum & Datenschutz“
ein.

## 7. Veröffentlichen, erst nach Freigabe

- Webseite auf dem eigenen Server: [`site/README.md`](../site/README.md),
  Abschnitt „Auf dem eigenen Server veröffentlichen“.
- Danach die alte Adresse bei GitHub Pages zum Wegweiser machen (gleiche Datei,
  Abschnitt „GitHub Pages“). Dafür sind keine Betreiberangaben nötig.
- Nur bei `website_hosting` = `github_pages`: Inhalt der Datei als Secret
  `BETREIBER_JSON` anlegen und den Workflow mit `webseite` starten.

Nach dem Veröffentlichen prüfen:

```bash
for seite in / /kontakt.html /impressum.html /datenschutz.html /en/ /en/imprint.html /en/privacy.html; do
  curl -fsS -o /dev/null -w "%{http_code} $seite\n" "https://staffeta.de$seite"
done
curl -sI https://www.staffeta.de/ | grep -i '^location'   # https://staffeta.de/
```

Ändert sich später eine Angabe: Datei ändern, dann Schritte 3 bis 7 wiederholen.

## Rückmeldung

Dem Betreiber am Ende sagen: welche Felder gefüllt sind, welche leer blieben,
was veröffentlicht ist und was noch auf seine Freigabe wartet.
