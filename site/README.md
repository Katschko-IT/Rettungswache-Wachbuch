# Webseite staffeta.de

Statische Seiten in Deutsch und Englisch: Start, Funktionen, Kontakt, Impressum
und Datenschutz. HTML und CSS, ohne JavaScript, ohne Cookies, ohne fremde
Dienste. Die Seiten beschreiben den tatsächlichen Stand und sind keine
Produktionsfreigabe.

## Aufbau

| Pfad | Inhalt |
| --- | --- |
| `vorlagen/de/`, `vorlagen/en/` | Texte je Seite, beide Sprachen mit gleichem Aufbau |
| `vorlagen/rahmen.de.html`, `rahmen.en.html` | Kopf und Fuß |
| `vorlagen/404.html`, `wegweiser.html`, `folie-kontakt.html` | Fehlerseite, Hinweisseite für GitHub Pages, Kontaktfolie |
| `styles.css`, `assets/` | Gestaltung; `assets/design/` ist eine Kopie, siehe `scripts/sync_design_assets.py` |
| `build.py` | baut die Seiten, nur Python-Standardbibliothek |
| `tests/check_site.py` | prüft das gebaute Ergebnis |

In den Vorlagen setzt `{{name}}` einen Wert ein und maskiert ihn immer.
`{{#name}} … {{/name}}` steht nur da, wenn der Wert gefüllt ist,
`{{^name}} … {{/name}}` nur, wenn er leer ist.

## Bauen

Alle Betreiberangaben kommen aus `betreiber.json`
([Felder](../docs/BETREIBERANGABEN.md)). In den Vorlagen stehen keine.

```bash
python3 site/build.py --file betreiber.json --check       # nur prüfen
python3 site/build.py --file betreiber.json --out _site   # fertige Webseite
```

Fehlt eine Pflichtangabe, nennt der Befehl die Felder, endet mit Fehler und
lässt einen vorhandenen Ausgabeordner, wie er ist. So kann kein halbes
Impressum online gehen. Danach druckt er eine Liste, die der Betreiber vor dem
Veröffentlichen selbst prüft.

## Auf dem eigenen Server veröffentlichen

Erst nach Freigabe durch den Betreiber. `_site/` enthält alles, was auf den
Server gehört. Alle Verweise sind relativ und funktionieren auch in einem
Unterordner; nur die Fehlerseite braucht den Pfad aus `website_url`.

```bash
# vom eigenen Rechner, <server> durch den Zugang ersetzen
rsync -r --delete --chmod=D755,F644 _site/ <server>:/srv/staffeta-website/
```

Vorher den alten Stand auf dem Server sichern, zum Beispiel mit
`sudo cp -a /srv/staffeta-website /srv/staffeta-website.alt`. Zurück geht es mit
dieser Kopie. Beim ersten Mal die beiden Blöcke aus
[`deploy/website/Caddyfile`](../deploy/website/Caddyfile) übernehmen, prüfen und
neu laden:

```bash
caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
```

Die Vorlage leitet `www.staffeta.de` um, setzt strenge Sicherheits-Header und
schreibt kein Zugriffsprotokoll. Wer ein Protokoll einschaltet oder einen Dienst
davorsetzt (zum Beispiel ein CDN), muss zuerst die Datenschutz-Seite anpassen.
Die Demo hat ihren eigenen Block in
[`deploy/demo/Caddyfile`](../deploy/demo/Caddyfile) und ist eine eigene
Installation ([`docs/DEMO.md`](../docs/DEMO.md)). Ist die Demo noch nicht
erreichbar, `demo_url` leer lassen: Dann fehlt der Knopf, und die Installation
wird zum Hauptknopf.

## GitHub Pages

Die Webseite steht auf dem eigenen Server. GitHub Pages soll keine zweite
Webseite mit eigenem Impressum sein. Deshalb gilt:

- Ein Push auf `main` prüft und baut nur. Er veröffentlicht nichts; der bisherige
  Stand auf GitHub Pages bleibt, bis jemand den Workflow von Hand startet.
- **Wegweiser** (Vorgabe): „Deploy GitHub Pages“ von Hand starten, Inhalt
  `wegweiser`. Dann stehen auf der alten Adresse nur noch kurze Hinweisseiten,
  die zu `staffeta.de` weiterleiten. Der Workflow bricht ab, solange dort
  Impressum und Datenschutz nicht antworten.
- **Webseite**: nur wenn GitHub Pages der echte Ort der Webseite ist, also
  `website_hosting` = `github_pages`. Die Angaben liegen dann im Secret
  `BETREIBER_JSON`. Sonst bricht der Workflow ab.

Jede Seite nennt mit `canonical` und `hreflang` die Adresse aus `website_url`.
In Settings → Pages muss **GitHub Actions** als Quelle stehen. Eine `CNAME`-Datei
gibt es nicht.

## Inhalte und Richtlinien

- HTML/CSS ohne JavaScript, CDN oder Analytics.
- Lokale Schrift Atkinson Hyperlegible Next unter `assets/design/fonts/`, mit
  Lizenztext.
- Designregeln aus `docs/DESIGN-SYSTEM.md`.
- Funktionsaussagen aus README, Architektur, Betriebs- und Sicherheitsdokumentation.
- Keine Demo-Werbeaufmachung und keine erfundenen Rechts-/Zertifizierungszusagen.
  Einzige Ausnahme: der Knopf „Live-Demo ausprobieren“ (`pub-live`) zur
  öffentlichen Demo unter <https://demo.staffeta.de/> mit dem Hinweis zu den
  Zugangsdaten (`pub-live-note`) im Kopfbereich.
- Auf der Startseite steht wenig: ein Hauptknopf, ein Tag auf der Wache, die
  Grenzen, die Installation. Alles Weitere steht auf der Funktionen-Seite.
- Servergetrenntes Handy, Client-Outbox und Synchronisierung sind nicht implementiert.

## Screenshots

Die WebP-Bilder unter `assets/design/screens/` stammen aus der lokal gestarteten App
mit synthetischen Konten und einer getrennten Testdatenbank. Es sind keine Montagen
oder fremden Bildschirmbilder. Personen, Wachen und Vorgänge sind frei erfunden.
Anmeldetoken, QR-Geheimnisse, Einladungslinks und die Testdatenbank werden nicht
veröffentlicht. Aufnahme- und Browserprüfprotokolle werden lokal aufbewahrt.

## Lokale Prüfung

```bash
python3 site/tests/check_site.py
python3 site/build.py --vorschau --out _vorschau   # erfundene Angaben, nicht veröffentlichen
python3 -m http.server --bind 127.0.0.1 --directory _vorschau 8899
```

Zusätzlich im Browser Desktop und echte 390-CSS-Pixel-Breite prüfen: Layout,
Tastatur-/Touchbedienung, lokale Assets, Links und Konsolenfehler. Eine
Browseremulation ersetzt keine Abnahme auf realen Geräten.
