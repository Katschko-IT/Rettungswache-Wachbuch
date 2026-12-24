# Fahrplan: Testbetrieb zum Abhaken

Stand: 24. Dezember 2026. Ergänzt [`ROADMAP.md`](ROADMAP.md) um den Testbetrieb über
`cloud.staffeta.de` und die Verteilung der Apps. Befunde des Reviews:
[`REVIEW-2026-12-24.md`](REVIEW-2026-12-24.md).

**Nur Testkonten und erfundene Daten.** Die Roadmap verlangt vor der Erreichbarkeit aus
dem Internet einen Pentest (R-015); der steht aus. Dieser Test weicht davon ab und zählt
nicht als Pilot.

Tag 1 bis 3 reichen für einen Test mit Browser, Wachenterminal und Wachen-Display.
Die Apps kommen danach dazu und halten den Start nicht auf.

## Tag 1 – Server steht und ist erreichbar

- [ ] Beide Pull Requests zusammenführen, wenn die Prüfungen grün sind
- [ ] Server 0.29.0 veröffentlichen: Tag `v0.29.0` setzen, Images abwarten
- [ ] DNS-Eintrag `cloud.staffeta.de` auf den öffentlichen Server
- [ ] Lenovo: Ubuntu aktuell, Docker, LAN-Kabel, „nach Stromausfall einschalten“ im BIOS
- [ ] Festplatten-Kennwort getrennt aufbewahren; eine zweite Person kennt es
- [ ] Staffeta mit `--mode proxy` installieren, Tailscale und Caddy einrichten

Anleitung: [`TESTBETRIEB-TAILSCALE.md`](TESTBETRIEB-TAILSCALE.md), Schritte 1 bis 5.
Fertig, wenn `https://cloud.staffeta.de/healthz/` antwortet.

## Tag 2 – Wache einrichten

- [ ] Ersteinrichtung mit dem Einrichtungscode, Master-Admin anlegen
- [ ] Zweiten Faktor für jeden Master-Admin einrichten (für alle anderen empfohlen)
- [ ] **Verwaltung → Einrichtung** von oben nach unten abarbeiten
- [ ] E-Mail-Versand eintragen und **Test-E-Mail senden**, bis sie wirklich ankommt
- [ ] Je Rolle ein Testkonto mit eigener E-Mail-Adresse: Mitglied, Schichtleitung,
      Kassenwart, Auditor
- [ ] Nicht gebrauchte Module ausschalten

## Tag 3 – Bildschirme in der Wache

- [ ] Wachen-Code festlegen
- [ ] Touch-Bildschirm als Wachenterminal einrichten
      ([`WACHENTERMINAL-UBUNTU.md`](WACHENTERMINAL-UBUNTU.md)) oder ein Tablet anmelden
- [ ] Wachen-Display auf Fernseher oder zweitem Bildschirm öffnen
- [ ] Lenovo einmal neu starten: Kennwort mit der USB-Tastatur eingeben, danach muss
      alles von selbst kommen
- [ ] Sicherung auf ein zweites Gerät kopieren und eine Wiederherstellung proben
- [ ] Abnahmeliste am Ende von `TESTBETRIEB-TAILSCALE.md` abhaken

**Gäste** nutzen das Wachenterminal mit dem Wachen-Code (Alltagsmodus). Von zu Hause gibt
es keinen Zugang ohne Konto; Gäste von außen bekommen ein Testkonto.

## Ab Tag 4 – Android-App

- [ ] Signierschlüssel erzeugen, offline sichern, in der GitHub-Umgebung `android-direct`
      hinterlegen
- [ ] Workflow „Android Direct Release“ starten
- [ ] Staffeta in die Synchronisierung von app.katschko.de aufnehmen, bis
      `/staffeta/version.json` erreichbar ist
- [ ] Alte Test-App entfernen, neue installieren, Kamera, Chat, Bild und Video ausprobieren
- [ ] Ein Update von einer Version auf die nächste auf zwei Handys verschiedener Hersteller

Anleitung: `docs/UPDATES.md` im Client-Repository.

**Push** braucht zusätzlich ein Firebase-Projekt und das Push-Relay (`docs/PUSH.md` im
Client-Repository). Ohne Push zeigt die App neue Nachrichten, solange sie offen ist.

## Parallel – Webseite und Demo

- [ ] Hermes füllt die Betreiberangaben aus ([`HERMES-BETREIBERANGABEN.md`](HERMES-BETREIBERANGABEN.md));
      Impressum und Datenschutz selbst lesen und freigeben. Gibt es einen
      Datenschutzbeauftragten, vorher melden: Dafür fehlt auf der Webseite noch ein Feld
- [ ] `staffeta.de` auf die neue Webseite umstellen ([`site/README.md`](../site/README.md)); der
      DNS-Eintrag besteht schon, das Zertifikat prüfen
- [ ] Danach die alte Adresse bei GitHub Pages zum Wegweiser machen
- [ ] DNS-Eintrag `demo.staffeta.de` anlegen
- [ ] Demo als **eigene Installation mit eigener Datenbank** aufsetzen, nie auf dem
      Testserver der Wache ([`DEMO.md`](DEMO.md))
- [ ] Erst öffentlich schalten, wenn Impressum und Datenschutz vollständig sind

## Parallel – iPhone

Bis die App da ist: Safari → `cloud.staffeta.de` → Teilen → „Zum Home-Bildschirm“.

- [ ] Apple-Developer-Konto, App-ID mit Push, Zertifikat, Profil und API-Schlüssel
- [ ] Exportangabe zur Verschlüsselung klären (Review APPSEC-12)
- [ ] Workflow „TestFlight“, danach Neuinstallation, Push, Kamera und Chat auf einem
      echten iPhone

## Was im Test jede Rolle einmal macht

| Wer | Probieren |
| --- | --- |
| Gast am Wachenterminal | Entsperren, Übergabe lesen, Tagesaufgabe abhaken, Mangel melden, sperren lassen |
| Mitglied | Übergabe schreiben, Checkliste, Mangel mit Foto, Chat mit Bild, Profilbild, Passwort ändern, „Passwort vergessen?“ |
| Schichtleitung | Mangel zuweisen, Übergabe quittieren, Gruppe anlegen |
| Kassenwart | Zahlung bestätigen, Kassensturz |
| Auditor | Audit und Prüfbericht ansehen |
| Master-Admin | Person einladen, Rolle ändern, Einmalpasswort ausgeben, Modul ausschalten |

Alles davon am Touch-Bildschirm auch einmal **ohne Tastatur** und einmal mit Handschuhen.

**Chat:** Die Passphrase mit dem Knopf „Passphrase vorschlagen“ erzeugen, aufschreiben und nicht das Anmelde-Passwort
nehmen. Wer sie vergisst, verliert die alten Nachrichten. Zwei Personen vergleichen einmal
ihre Sicherheitsnummern. Für wirklich Privates die installierte App nehmen, nicht den
Browser: Wer den Server verändert, könnte im Browser mitlesen. Auf Computern, die den Chat
schon vor 0.29.0 benutzt haben, einmal alle Browserdaten löschen. Eine Nachricht erreicht höchstens 80 Personen.

**Aufschreiben:** Was hat gefehlt, was war schwer zu finden, wo hat ein Tipp zu viel
gestört? Besonders bei „Übergabe schreiben“ und „Mangel melden“; davon hängt die neue
Startseite ab.

## Sofort anhalten, wenn

- jemand Daten einer anderen Person oder Rolle sieht,
- echte Patienten-, Einsatz- oder Personaldaten eingetragen wurden,
- die Sicherung seit mehr als zwei Tagen fehlt.

`sudo tailscale serve --tcp=8090 off` auf dem Lenovo trennt den Zugang von außen sofort.

## Nach den ersten Testtagen

1. Fehler aus dem Test beheben.
2. **Neue Bedienung (Weg A):** Leiste mit Heute, Übergaben, Aufgaben, Chat und Mehr; kurze
   Startseite. Vorher Entwürfe für Fahrzeuge, Lager, Medizingeräte und Konto.
3. App: „Offen für die nächste Schicht“, Rückfragen zu Übergaben (APP-08), Uhrzeit an
   Chatnachrichten, übersetzte Fehlertexte (APP-12).
4. Vor einer zweiten Wache auf demselben Server: serverweite Einstellungen von denen der
   Wache trennen.

## Vor echten Daten

Unverändert nach [`ROADMAP.md`](ROADMAP.md) und [`GO-LIVE-CHECKLIST.md`](GO-LIVE-CHECKLIST.md):
Mitbestimmung und Datenschutz, Pentest (R-015), Abnahme der Verschlüsselung (R-020),
Barrierefreiheit (R-018), Last (R-019), Offsite-Nachweis (R-017), danach mindestens
12 Wochen Pilot. Google Play und App Store erst danach.
