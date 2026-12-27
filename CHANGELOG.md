# Changelog

## [Unveröffentlicht]

- **Umbenennung des Server-Repositorys:** `staffeta update` prüft Signaturen
  weiterhin für den bisherigen Namen `Katschko-IT/Rettungswache-Wachbuch` und
  akzeptiert schon den künftigen Namen `Katschko-IT/Staffeta-Server`. Image-Namen
  bleiben unverändert. Vor der Umbenennung müssen alle Server diese Version
  installiert haben.

## [0.30.0] - 2026-12-24

- **Chat schneller und bequemer, Serverteil für App 1.4**
  ([`docs/adr/0005-chat-schneller-und-bequemer.md`](docs/adr/0005-chat-schneller-und-bequemer.md)):
  neue Adressen für Stand, Übersicht mit ungelesenen Nachrichten, Lesestand, Löschen, Melden
  und Blockieren. Verläufe lassen sich mit `?before=` zurückblättern, Nachrichten können auf
  eine andere antworten, und mit `client_id` kommt eine Nachricht nach verlorener Antwort
  nicht doppelt an. Der Schalter heißt `chat_plus`. App 1.3 läuft unverändert weiter.
- **Keine Lesebestätigung:** Den Lesestand sieht nur die Person selbst, nicht der Chat, nicht
  die Verwaltung und nicht das Audit. Nach dem Update gelten bisherige Nachrichten als gelesen.
- **Eigene Nachrichten löschen** leert Text, Schlüssel und Datei für alle.
- **Blockieren** gilt nur für den Einzelchat, in beide Richtungen und ohne Push. Die andere
  Person erfährt es nicht.
- **Gemeldete Chatnachrichten** stehen für Master-Admins unter Verwaltung → Inhalte. Der
  Wortlaut kommt vom Gerät der meldenden Person und ist unbewiesen; im Audit steht er nicht.
  `housekeeping` löscht erledigte Meldungen nach 30 und alle nach 180 Tagen.
- **Längere Nachrichten:** Der Server nimmt Chattexte bis 2.000 Zeichen an.
- **Chat im Web:** Nachrichten stehen sofort im Verlauf („Wird gesendet“, gesendet, „Nicht
  gesendet“ mit „Erneut senden“) und kommen beim anderen nach etwa drei Sekunden an. Neu sind
  eine Liste aller Chats mit ungelesenen Nachrichten, Tageslinien, Nachladen älterer
  Nachrichten beim Hochblättern sowie Antworten, Kopieren, Löschen, Melden und Blockieren.
- **Hintergrundbild im Chat (Web):** sechs ruhige Bilder, je für die helle und dunkle Ansicht.
  Die Auswahl bleibt im Browser; Standard ist „Ohne“ (Liste: `core/chat_backgrounds.py`).
- **Datenschutztexte im Chat** nennen jetzt gemeldete Nachrichten, den eigenen Lesestand und
  Sperren: wer sie sehen kann und wie lange eine Meldung bleibt.
- **Chat-Passphrase mit Argon2id**
  ([`docs/adr/0006-argon2id-fuer-die-chat-passphrase.md`](docs/adr/0006-argon2id-fuer-die-chat-passphrase.md)):
  Neue Schlüssel schützt Argon2id statt PBKDF2. Alte stellt das Web beim Entsperren still um;
  Schlüssel, Sicherheitsnummer und Nachrichten bleiben gleich. Hat ein Konto ein gültiges
  App-Token, stellt erst App 1.4 um. **App 1.3 öffnet umgestellte Schlüssel nicht** und wird
  aufgefordert, sich zu aktualisieren.
- **TLS in den Caddy-Vorlagen festgelegt:** TLS 1.2 und 1.3, für 1.2 nur ECDHE mit AES-GCM,
  Schlüsselaustausch `x25519mlkem768`, `secp256r1`, `secp384r1`. Ein eigener Caddy braucht
  dafür Version 2.10 (Ausweichzeile in `docs/TESTBETRIEB-TAILSCALE.md`). Der mitgelieferte
  Caddy ist neu genug.
- **`docs/CRYPTO-BSI.md` berichtigt** nach TR-02102 Version 2026-01: PBKDF2, X25519, ChaCha20
  und WireGuard sind dort nicht aufgeführt, klassischer Schlüsselaustausch allein nur bis
  Ende 2031.
- **QR „Im Browser anmelden“:** Der Sperrbildschirm des Wachenterminals zeigt neben „App
  verbinden“ einen Code zur Anmeldeseite unter `SITE_URL`, ohne Zugangsdaten. Fehlt die Adresse
  oder zeigt sie nur auf `localhost`, erscheint er nicht.
- **Darstellungsgröße am Wachenterminal:** „A−“ und „A+“ (80 bis 180 %) auf dem Sperrbildschirm
  und in der Kopfleiste. Die Größe bleibt nach Sperren und Abmelden (Cookie `wb_terminal_size`,
  nur die Prozentzahl, nur am Terminal).
- **Leisten:** Am Wachenterminal schließen Kopfleiste, Terminal-Leiste und Navigation bündig ab.
  Passt die Navigation ab Tablet-Breite nicht, hat sie einen breiten Schiebebalken. Auf dem
  Handy steht „Hilfe“ nur noch unter „Mehr“ und im Fußbereich.
- **Fotos auf dem Sperrbildschirm** in 1920 × 1080 statt 1280 × 720.
- **Aufruf per IP-Adresse:** Der mitgelieferte Caddy liefert auch dann ein Zertifikat, wenn der
  Browser keinen Namen mitsendet (`default_sni`). Dafür steht in `WACHBUCH_HOSTNAME` genau eine
  Adresse.
- **Tagesaufgaben mit eigenem Tagesbeginn:** Der Aufgabentag wechselt nicht mehr um Mitternacht,
  sondern zu einer Uhrzeit je Wache (Vorgabe 08:00, auch für bestehende Wachen; 00:00 = wie
  bisher). Schichtleitung und Master-Admin stellen sie unter „Aufgaben-Vorlage“ ein. Kalender,
  Geburtstage und Fristen bleiben beim Kalendertag.
- **„Vom Vortag nicht erledigt“:** Offene Aufgaben des vorigen Aufgabentags stehen mit Tag oben in
  der Tagesansicht und am Wachenterminal und lassen sich dort nachtragen. Übersicht und
  Wachen-Display zeigen nur die Zahl. Vergangene Tage nennen Versäumtes „nicht erledigt“.
- **„Nachgetragen“:** Wer erst nach Ende des Aufgabentags abhakt, hinterlässt dieses Kennzeichen
  mit Datum und Uhrzeit. Bestehende Einträge bleiben ohne Kennzeichen.
- **Aufgaben für App 1.4**
  ([`docs/adr/0007-aufgaben-in-web-und-app.md`](docs/adr/0007-aufgaben-in-web-und-app.md)):
  Tag, Woche und Monat lesen und abhaken unter `/api/v1/aufgaben/`. Der Schalter heißt
  `task_board`. Die Scopes `read:tasks` und `write:tasks` bekommen nur neu angemeldete Apps:
  Wer schon angemeldet ist, meldet sich dafür einmal neu an.
- **Wochenplan als Tabelle:** je tägliche Aufgabe eine Zeile, je Tag eine Spalte mit großen
  Häkchen, darunter „An diesem Tag“ mit den übrigen Aufgaben. Am Wachenterminal über die ganze
  Breite, gedruckt auf A4 quer, am Handy Tag für Tag. Der bisherige Name „Wochenbogen“ entfällt.
- **Monatsplan** (`/aufgaben/monat/`): monatliche Aufgaben und einmalige mit Termin nach Datum,
  zum Abhaken und Blättern. „Heute“, „Woche“ und „Monat“ stehen auf allen drei Seiten gleich.
- **Monatlich nach Wochentag:** Aufgaben gelten auf Wunsch am 1. bis 4. oder letzten Wochentag im
  Monat, zum Beispiel „Jeden letzten Montag im Monat“. Bei neuen Wachen steht die „Monatliche
  Fahrzeugdurchsicht“ am 1. Freitag; bestehende Aufgaben bleiben unverändert. Das Formular zeigt
  nur noch die Felder, die zur gewählten Wiederholung gehören.
- **Einmalige Aufgaben mit Frist** haben ein gemeinsames Häkchen: „Wieder öffnen“ wirkt jetzt an
  jedem ihrer Tage, nicht nur an dem Tag, an dem abgehakt wurde. Einträge vor dem ersten Termin,
  etwa aus der Zeit als tägliche Aufgabe, bleiben erhalten.
- **Vor dem Update:** Eigene Vorlagen aus `compose.override.yml` entfernen, sonst verdecken sie
  die neuen Seiten (`docs/WACHENTERMINAL-UBUNTU.md`).
- Migrationen: `0092_chat_schneller_und_bequemer` (additiv),
  `0093_chat_lesestand_beginnt_jetzt` (Lesestände, wiederholbar),
  `0094_chat_schluessel_argon2id` (Feld `kdf`, Bestand `pbkdf2-sha256`),
  `0095_aufgabentag` (additiv) und `0096_aufgaben_monatlich_nach_wochentag` (additiv).

## [0.29.0] - 2026-12-24

- **Übergabe mit offenen Punkten für die Folgeschicht (Roadmap 0.30):** Übergaben lassen sich als
  „Offen für die Folgeschicht“ markieren und erscheinen zusammen mit offenen Mängeln der letzten
  24 Stunden an Fahrzeugen mit Fahrzeugübernahme oben unter „Von der Vorschicht offen“ (Mängel
  direkt verlinkt). Die Folgeschicht kann eine Übergabe per append-only `HandoverResponse` als
  „Verstanden“ oder als „Rückfrage“ mit Kurztext bestätigen; der Rückfragetext erscheint nicht im
  Audit-Log und das Wachenterminal kann keine Rückbestätigung erfassen. Die Token-API liefert
  `open_for_next_shift`, `open_from_previous_shift` und im Detail `responses` lesend mit.
  Migration: `0086_handover_open_items_responses` (additiv).
- **Behoben (Lager, Schnellaufrüstung):** Fehlt am Zentrallager oder Kühlschrank genug Bestand
  oder gibt es kein Zentrallager, lehnt die Express-Umlagerung die Buchung ab, statt den
  Zielbestand ohne Abbuchung zu erhöhen.
- **Behoben (Lager, Umlagerung):** Zurückgerufene Chargen lassen sich auch über die normale
  Umlagerung nicht mehr umbuchen.
- **Behoben (Lager, Verbrauch):** Zurückgerufene Chargen lassen sich nicht mehr als regulärer
  Verbrauch buchen; das Ausscheiden aus dem Bestand bleibt möglich.
- **Behoben (Lager, Mengeneingabe):** Ungültige Mengen (keine Zahl, 0, negativ oder leer) beim
  Verbrauch und bei der Express-Umlagerung werden mit einer Fehlermeldung abgelehnt, statt einen
  Serverfehler auszulösen oder stillschweigend 1 zu buchen.
- **Überwachung ungewöhnlicher Anmeldefehler (R-016):** Die Überwachung meldet jetzt zusätzlich
  ungewöhnlich viele fehlgeschlagene Anmeldungen in Web und API über denselben Weg wie andere
  Störungen (Banner, Systemseite, Posteingang der Master-Admins, E-Mail und App-Push), ohne
  Benutzernamen oder IP-Adressen. Gezählt werden `django-axes`-Fehlversuche und gesperrte
  Kombinationen sowie ausgeschöpfte 1-Minuten-Fenster der API-Token-Ratenbegrenzung; die
  Schwellenwerte (`HEALTH_AUTH_FAILURES_MAX_15MIN=50`, `HEALTH_AUTH_LOCKOUTS_MAX_24H=10`,
  `HEALTH_TOKEN_RATE_LIMIT_HITS_MAX_15MIN=10`) sind über die Umgebung anpassbar und in
  `docs/BETRIEB-PI-LAN.md` begründet. Keine Migration, keine Änderung an der Anmeldung selbst.
- **Prüfbericht für Begehungen (0.30)** – Unter „Audit“ können Master-Admins und
  Auditoren MP-Buch, Bestandsverzeichnis, Desinfektionsnachweise, offene Fristen
  und Lesequoten je Dienstanweisung im Browser drucken. Der Bericht enthält
  Zeitraum, Stand, Seitenzahlen und eine SHA-256-Prüfsumme. Die Lesequoten
  bleiben ohne Namen. Auditoren sehen keine fachlichen Freitexte.

- **Strengere statische Prüfungen (R-012):** Ruff prüft zusätzlich auf wahrscheinliche Fehler,
  Sicherheitsregeln (Bandit) und Django-Regeln, mit einer gemeinsamen `ruff.toml` für CI und
  pre-commit. Neu in der CI: mypy mit django-stubs, Testabdeckung mit Mindestwert und CodeQL. Dabei
  bereinigt: Das Admin-Formular der Desinfektionsmittel nennt seine Felder ausdrücklich, und
  Fehler beim Entschlüsseln gespeicherter Geheimnisse werden nur noch für falsche Schlüssel
  übersprungen.
- **Signierte Images mit SBOM und Herkunftsnachweis (R-012):** App-, Backup- und db-Image werden bei
  jeder Veröffentlichung und beim wöchentlichen Neubau schlüssellos mit cosign signiert, bekommen eine
  GitHub-Attestation zur Build-Herkunft sowie SBOM und SLSA-Provenance im Image-Index. Prüfbefehle:
  `docs/OPERATIONS.md`, „Images prüfen“.
- **SBOM-Scanner per Digest festgelegt (R-012):** `publish-image.yml` und `refresh-images.yml`
  nennen `docker/buildkit-syft-scanner:stable-1` mit festem SHA-256-Digest statt `sbom: true`.

### Chat im Web, mit Bildern, Videos und Push

- **Wachenchat und Gruppen im Web:** Beide gibt es jetzt auch in der Web-App, Ende-zu-Ende-verschlüsselt
  und mit denselben Rechten wie in der App. Ein Menüpunkt „Chat“ führt zu Wachenchat, Gruppen,
  Einzelchats und Post. Offene Unterhaltungen laden alle 15 Sekunden nach; Entwurf und Leseposition
  bleiben. Wer eine Gruppe nicht selbst angelegt hat, kann sie verlassen.
- **Bilder und kurze Videos:** Das Gerät verkleinert, entfernt Aufnahmeort und Kameradaten und
  verschlüsselt vor dem Senden. Der Master-Admin schaltet sie je Wache ein (Standard: aus). Der Browser
  sendet Videos nur als MP4 (H.264) bis 30 Sekunden und 8 MB. Dateien laufen nach
  `CHAT_MEDIA_RETENTION_DAYS` (30 Tage) ab, nie gesendete nach 24 Stunden; `CHAT_MEDIA_QUOTA_MB` (2048)
  begrenzt den Speicher je Wache. Entscheidung: `docs/adr/0003-chat-medien-und-push.md`.
- **Push bei neuer Nachricht** für Browser und App, ohne Absender und Inhalt. Mehrere Nachrichten kurz
  nacheinander ergeben eine Meldung je Gerät und Unterhaltung.
- **Betreiber können gespeicherte Inhalte nicht lesen:** Jeder Sendeweg weist lesbaren Text ab. Neue
  Chat-Passphrasen brauchen 14 Zeichen und dürfen nicht leicht zu erraten sein; ein Knopf schlägt sechs
  zufällige Wörter vor. Die Passphrase lässt sich ändern, alte Nachrichten bleiben lesbar. Grenzen des
  Schutzes nennen `docs/SECURITY-PRIVACY.md` und ADR 0004.
- **Geänderte Schlüssel:** Der Browser merkt sich Sicherheitsnummern und sendet nach einem Wechsel erst
  nach einer Entscheidung. Konto und Kollegen bekommen einen Hinweis, das Ersetzen braucht eine frische
  Anmeldung. Die eigene Sicherheitsnummer gibt es als QR-Code im Format der App.
- **Entsperrter Schlüssel nicht mehr lesbar auf der Festplatte:** Der Browser legt nur noch eine von zwei
  Hälften ab. Nach dem Update entsperren alle den Chat einmal neu. Auf gemeinsam genutzten Computern
  einmal alle Browserdaten löschen, alte Einträge können den Schlüssel noch enthalten.
- Der Einzelchat zeigt, wenn eine Sicherheitsnummer noch nicht verglichen ist. Zu kurze alte Passphrasen
  werden beim Entsperren gemeldet. Nennt der Server eine Person doppelt oder fehlerhaft, wird nichts gesendet.
- **Empfänger stehen vor dem Senden fest:** Neue Leser werden genannt, alle Gruppenmitglieder erfahren,
  wer dazukommt. Nur gültige öffentliche Schlüssel (Punkt auf P-256) werden angenommen.
- Endgültig gescheiterte Push-Meldungen enden, statt alle fünf Minuten erneut versucht zu werden. Nach
  einem Ausfall des Push-Dienstes meldet sich der Chat nach wenigen Minuten wieder. Wechselt auf einem
  Gerät das Konto, kommen offene Meldungen der vorigen Person dort nicht mehr an.

### Verwaltung

- **Neuer Bereich „Verwaltung“** mit offenen Punkten, Einrichtungsliste und allen Einstellungen, direkt
  aus der Leiste. Jede Rolle sieht nur, was sie schon bisher durfte. Alte Adressen gelten weiter.
- **„Wer darf was“** zeigt Rechte je Rolle und Funktion, auch beim Vergeben einer Rolle.
- **Neu für Master-Admins:** Checklisten, Lagerorte und Desinfektionsmittel lassen sich im Web anlegen
  und ändern, ebenso Chat und Zeitzone der Wache.
- Änderungen an Darstellung, Display-Links und Kalender-Abos stehen im Audit. Widerrufen, Ablehnen und
  ein neuer zufälliger Wachen-Code fragen vorher nach.
- Schlägt die Test-E-Mail fehl, steht dabei, was zu prüfen ist.

### Konto, Passwort und zweiter Faktor

- **Mein Konto:** Alle können Namen, E-Mail, Profilbild, Passwort und zweiten Faktor selbst ändern. Eine
  neue E-Mail-Adresse verlangt das aktuelle Passwort, die bisherige Adresse bekommt einen Hinweis.
- **Passwort vergessen?** schickt ein Einmalpasswort an die hinterlegte E-Mail-Adresse. Es gilt
  30 Minuten und einmal; danach legt die Person ein eigenes Passwort fest. Das alte gilt bis dahin
  weiter, ein eingerichteter zweiter Faktor bleibt nötig. Master-Admins können es für Mitglieder auslösen
  oder einmal anzeigen.
- **Zwei-Faktor ist freiwillig und empfohlen.** Der Assistent wählt die Pflicht nicht mehr vor,
  `install.sh --demo` schaltet sie nicht mehr ein. Ein vorhandener Wert bleibt, eine später
  eingeschaltete Pflicht gilt auch für schon verbundene Apps.
- Ein neues Passwort beendet alle anderen Anmeldungen, App-Zugänge und Push-Anmeldungen des Kontos, auch
  wenn es im Django-Admin oder mit `manage.py changepassword` gesetzt wird.

### Wachenterminal, Touch und Display

- **Sperrbildschirm neu gestaltet:** scharfes Foto des Tages, große Uhr, darunter eine ruhige Tafel statt
  einzelner Kästen. Ein Band zeigt, wie weit der Tag ist. Wetter erscheint nur, wenn es eingerichtet ist,
  und auf 800 × 480 passen sechs Fahrzeuge in eine Zeile.
- **Wachenterminal für Ubuntu Desktop:** `deploy/lan/setup-kiosk.sh` richtet den Rechner, auf dem Staffeta
  läuft, als Touch-Bildschirm ein und wieder zurück (`docs/WACHENTERMINAL-UBUNTU.md`).
- **Ohne Tastatur bedienbar:** Beträge, Datum und Uhrzeit gehen mit der Bildschirmtastatur, auch in
  Dialogen. Wer tippt, wird nicht mitten in der Eingabe gesperrt.
- „Mit eigenem Konto anmelden“ gibt es auf dem Sperrbildschirm und im Alltagsmodus. Läuft eine
  persönliche Anmeldung unbemerkt ab, wird auch der Browser-Speicher geleert.
- Doppeltes Antippen legt Übergaben, Aushänge, Mängel und Buchungen nicht mehr doppelt an.
- Ein abgemeldetes Wachen-Display zeigt keine alten Daten mehr. Nach einem Neustart des Servers geht es am
  Terminal von selbst weiter.
- Links und QR-Codes nennen die öffentliche Adresse, auch wenn sie am Bildschirm des Servers entstehen.

### Bedienung und Aussehen

- **Nur Knöpfe sind rund:** Was etwas auslöst, ist rund und mindestens 48 px groß, die Hauptaktion 56 px,
  am Wachenterminal 64 px. Alles andere ist eckig, auch Profilbilder und Kästchen. Antippbare Zeilen und
  aufklappbare Abschnitte zeigen einen Pfeil.
- **Sehr große Schrift auf schmalen Bildschirmen:** Knöpfe brechen zwischen Wörtern um, Formulare, Tabellen
  und Kaffeekasse laufen nicht mehr seitlich hinaus.
- Handy: einzeilige Kopfzeile; Knöpfe in Listen stehen unter dem Eintrag.
- Wachenterminal: Knöpfe auf dem Sperrbildschirm sind nicht mehr abgeschnitten, das Ziffernfeld ist auch auf
  kleinen Bildschirmen ganz zu sehen. Auf dem Wachen-Display verdeckt nichts mehr den Ticker.
- Breite Tabellen lassen sich mit der Tastatur rollen und haben einen Namen für Vorleseprogramme.
- Auf der Fahrzeugseite war ein interner Kommentar als Text zu sehen.

### Demo, Webseite und Betreiberangaben

- **Betreiberangaben aus einer Datei:** `betreiber_uebernehmen` übernimmt Impressum und Datenschutzangaben aus
  `betreiber.json`, mit Probelauf und ohne Werte im Audit (`docs/BETREIBERANGABEN.md`). Webseite und
  Präsentation lesen dieselbe Datei; Kurzanleitung: `docs/HERMES-BETREIBERANGABEN.md`.
- **Webseite für `staffeta.de`** auf Deutsch und Englisch mit Kontakt, Impressum und Datenschutz, neuen Bildern
  und einer Vorlage für den eigenen Server. Fehlt eine Pflichtangabe, wird nichts gebaut. GitHub Pages
  veröffentlicht nur noch von Hand und dient als Wegweiser.
- **Demo für `demo.staffeta.de`** als eigene Installation mit eigener Datenbank. Sie zeigt offene Punkte der
  Vorschicht, Checklisten und eine Chatgruppe, erklärt den leeren Chat und nennt den Kontakt zum Betreiber.
- Mit `DEMO_MODE=true` gehen weder E-Mail noch Push hinaus, auch wenn Zugangsdaten eingetragen sind. Besucher
  können Wetter und Verkehrslage nicht einschalten.
- Das Zurücksetzen der gemeinsamen Demo scheitert nicht mehr an einem Mangel mit Demo-Fahrzeug.
- Ein gleichzeitiger Abruf von `/service-worker.js` meldet nach einem Sitzungswechsel nicht mehr ab.
- Öffentliche Seiten nennen die Android-App und die Web-App auf dem iPhone, keine iOS-App. Das Logo hat auf
  dunklem Grund keine weißen Ecken mehr.
- Präsentation mit zwölf Folien, darunter Chat, Terminal, Verwaltung und Kontakt.

### Installation und Betrieb

- **Betrieb hinter eigenem Proxy:** `install.sh --mode proxy --domain …` für einen vorhandenen
  Reverse-Proxy, zum Beispiel über Tailscale (`docs/TESTBETRIEB-TAILSCALE.md`). Der Installer warnt, wenn
  der Server am Proxy vorbei erreichbar ist.
- `rotate-db-passwords.sh` startet die Dienste mit den neuen Passwörtern.
- `staffeta update` entfernt nur noch den alten Signal-Container der eigenen Installation.
- Liegt das letzte Backup in der Zukunft, entstehen nicht mehr ununterbrochen neue.
- `curl … | sh` läuft auch dort durch, wo `sh` die bash ist. Ein abgebrochener Download führt nichts aus.
- Schwellen für Anmeldefehler, `GUNICORN_PRELOAD` und `PUSH_RELAY_URL` wirken jetzt aus der `.env`.
- CI: `pip-audit` ist ein eigener Pflichtjob; Ausnahmen gelten höchstens 30 Tage und sind begründet.
- **Beim Update:** Migrationen 0089 bis 0091. Danach muss `grant_database_access` laufen, damit die Rolle
  für Push ihr neues Leserecht bekommt.

### Korrekturen aus dem Review vom 24. Dezember

Alle Befunde stehen in `docs/REVIEW-2026-12-24.md`. Die wichtigsten:

- **Sicherheit:** Ein fremder Passkey lässt sich nicht mehr übernehmen. Die Anmeldung nur mit Passkey
  verlangt PIN oder Biometrie. „Zwei-Faktor zurücksetzen“ entfernt auch Passkeys und verlangt eine frische
  Anmeldung. Der Handy-QR lässt sich nicht für Konten der Server-Verwaltung erzeugen.
- **Lager:** Gleichzeitige Buchungen verlieren keine Abbuchungen mehr. Nachlieferungen mit bekannter
  Chargennummer erhöhen den Bestand, leere Chargen gelten nicht mehr als abgelaufen.
- **Kaffeekasse:** „Wieder aufnehmen“ berechnet den Beitrag ab dem laufenden Monat, nicht rückwirkend.
- **Prüfbericht:** Offene Fristen von vor dem Zeitraum stehen im Bericht.
- **App-Updates:** Angeboten wird die höchste veröffentlichte Version; Pflicht-Updates gelten weiter, wenn
  eine normale Version folgt.
- **Übergaben:** Die eigene Übergabe lässt sich auch über die App nicht selbst quittieren.

## [0.28.2] - 2026-12-18

Diese Version bringt Sicherheitskorrekturen (zweiter Faktor, CSV-Exporte, Token-Ausgabe je Adresse,
Django 6.1.4), die Seite „Anbindungen“, den geführten Einrichtungsassistenten, weniger Arbeitsspeicher
je Prozess und das neue Modul „Arbeitssicherheit“ (Schritt 1, nach dem Update ausgeschaltet).

Das Update führt zwei Migrationen aus (`0082_integration_config`, `0083_safety_module`). Vor dem
Einschalten der Arbeitssicherheit ist der Personalrat zu beteiligen; siehe `docs/ARBEITSSICHERHEIT.md`.

- **Geführter Einrichtungsassistent:** Die Ersteinrichtung unter `/setup/` führt jetzt Schritt für
  Schritt durch Wache, Wetter und Verkehr, Admin-Konto, Wachenterminal (falls eingeschaltet),
  Betreiber und Datenschutz, Sicherheit und Anbindungen, mit Fortschrittsanzeige, Zurück/Weiter
  und einer Zusammenfassung vor dem Abschluss. Passwörter und der Wachen-Code erscheinen dort nur
  als „festgelegt“. Neu ist der freiwillige Schritt „Anbindungen“: Der E-Mail-Versand lässt sich
  gleich mit einrichten. Geprüft und gespeichert wird weiter nur auf dem Server; ohne JavaScript
  bleibt der Assistent eine einzige Seite mit Inhaltsverzeichnis.

- **Einstellungen → Anbindungen:** Admins richten den E-Mail-Versand (SMTP-Server, Port,
  Verschlüsselung, Benutzer, Passwort, Absender) jetzt in der Oberfläche ein und prüfen ihn mit
  einer Test-E-Mail an die eigene Adresse. Auch die weiteren Empfänger für Störungsmeldungen und
  die Signal-Absendernummer lassen sich dort eintragen. Das Passwort liegt verschlüsselt in der
  Datenbank, wird nie wieder angezeigt, und jede Änderung steht ohne Werte im Audit-Log. Werte in
  der Datei `.env` haben weiter Vorrang; die Karte ist dann gesperrt. Die Seite zeigt außerdem,
  welche Dienste der Wache und welche Anbindungen auf dem Server eingerichtet sind.
  **Beim Update zu beachten:** Der Dienst `notify-worker` erhält `CRYPTO_MASTER_KEY`, damit er das
  gespeicherte Passwort lesen kann. Push-Relay und die Adresse des Signal-Dienstes bleiben in der
  `.env`.

- **Weniger Arbeitsspeicher je Prozess:** Die Bibliotheken für Passkeys, QR-Codes und Einmalcodes
  werden erst geladen, wenn eine Seite sie braucht, statt beim Start jedes Web-Workers und jedes
  Hintergrunddienstes (lokal gemessen: rund 8 MB weniger je Web-Prozess). Neu ist der Schalter
  `GUNICORN_PRELOAD`: Mit `true` lädt Gunicorn die Anwendung einmal, und die Worker teilen sich den
  Speicher. Er ist im Pi-Profil eingeschaltet und sonst aus; die Ersparnis ist auf dem Zielgerät
  noch nicht gemessen.
- **Sicherheit, zweiter Faktor:** Ein bestätigter TOTP-Faktor lässt sich nicht mehr durch erneutes
  Absenden der Einrichtung überschreiben. Zweite Faktoren abschalten, einen Passkey hinzufügen oder
  entfernen und TOTP neben einem Passkey einrichten verlangt eine Anmeldung, die höchstens
  15 Minuten alt ist; sonst folgt die Abmeldung mit der Bitte, sich erneut anzumelden. Einrichten,
  Abschalten und Entfernen stehen im Audit-Log (`mfa.totp_confirmed`, `mfa.disabled`,
  `webauthn.deleted`).
- **Sicherheit, Anmeldung mit Code:** Die Code-Prüfung beim Login zählt je Konto über alle Sitzungen
  (höchstens 10 Versuche in 15 Minuten), und jeder Code gilt nur einmal – wie bisher schon beim
  QR-Login.
- **Sicherheit, CSV-Exporte:** Fuhrpark, Bestandsverzeichnis, FEFO-Liste, Bestellvorschlag und
  Lesebestätigungen stellen Text, der wie eine Formel beginnt, ein Apostroph voran
  (`core/csv_safety.py`, `safe_csv_writer`). **Behoben:** Diese Exporte schrieben das BOM vor jede
  Zeile statt einmal an den Dateianfang.
- **Sicherheit, Push:** Dringende Übergaben gehen per Web-Push nur noch an aktive Mitglieder der
  Wache; ein Abo eines ausgeschiedenen oder gesperrten Kontos wird nicht mehr bedient.
- **Sicherheit, Profilbild:** Bilder mit mehr als 25 Millionen Bildpunkten und beschädigte Dateien
  werden mit einer Meldung im Formular abgelehnt, statt den Arbeitsspeicher zu füllen.
- **Dependabot:** Python wechselt nur noch von Hand auf eine neue Minor- oder Hauptversion; damit
  entfallen Vorschläge für Vorabversionen (z. B. 3.16.0a2).
- **Befehl `staffeta`:** Die Verwaltung im Installationsordner heißt jetzt `staffeta`
  (`./staffeta status`, `update`, `backup` …). Der bisherige Befehl `wachbuch` funktioniert
  unverändert weiter; Zeitpläne für das Auto-Update und eigene Skripte müssen nicht angepasst
  werden. Bestehende Installationen bekommen den neuen Namen nach dem Update beim ersten Aufruf
  (ein Link `staffeta` neben der Datei `wachbuch`), neue Installationen sofort. Anleitungen,
  Hilfetexte und Hinweise der Überwachung nennen den neuen Namen. Unverändert bleiben der Ordner
  (`/opt/wachbuch`), die Variablen in `.env` (`WACHBUCH_…`) und die Namen der Images.
- **Betrieb, Wechsel der PostgreSQL-Hauptversion vorbereitet:** Die Datenbank bleibt bei
  PostgreSQL 17. `staffeta update` erkennt künftig, wenn eine Version eine neue Hauptversion bringt:
  Es sichert mit der bisherigen Version, legt die neue Datenbank in einem eigenen Volume an, spielt
  das Backup in einer Transaktion ein und prüft den Migrationsstand, bevor die Anwendung startet. Das
  bisherige Volume bleibt unberührt und ist der Rückweg; das nächtliche Auto-Update überlässt einen
  solchen Wechsel einem bewussten `staffeta update`. Das db-Image legt nie eine leere Datenbank neben
  vorhandenen Daten an (`scripts/db-entrypoint.sh`). Mit echten Containern von 17.12 auf 18.7
  durchgespielt; Ergebnisse, Grenzen und die Voraussetzungen für das Umschalten:
  `docs/OPERATIONS.md`, Abschnitt „PostgreSQL-Hauptversion wechseln“.
- **Codepflege:** Die CI prüft jetzt alle Pyflakes-Regeln von Ruff (`F`), nicht mehr nur Syntax
  und undefinierte Namen. Dafür sind 123 ungenutzte Importe und 11 ungenutzte Variablen entfernt
  sowie ein doppelt gesetzter Schlüssel in der Fuhrpark-Übersicht bereinigt. Kein geändertes
  Verhalten. Migrationen bleiben unverändert (`ruff.toml`).
- **Hinweise:** ein Baustein (`.notice`; `.message`, `.alert`, `.callout` sind Aliase) mit den Stufen
  info, success, warning und danger; Komponentenkatalog in `docs/DESIGN-SYSTEM.md`. Aussehen nach dem
  Staffeta-Markencode: ganzer Rand in der Farbe des Tons, kein Seitenstreifen.
- **Checkliste:** Fortschritt „x von y Prüfpunkten beantwortet“; das Formular sperrt Doppelklicks
  (Abschlüsse sind unveränderlich).
- **Behoben:** Nach einem abgelehnten Abschluss (zum Beispiel Pflichtpunkt offen) bleiben die
  eingegebenen Antworten erhalten; ein gespeicherter Zwischenstand füllt das Formular wieder ein.
- **Arbeitssicherheit (Schritt 1):** Modul je Wache einschaltbar, nach der Installation aus. Unterpunkt
  „Unterweisungen“ mit Formularvorlagen, Versionen, Terminen für mündliche Unterweisungen, Nachweisen und
  Fristen. Zu jedem Termin gibt es eine Teilnehmerliste zum Unterschreiben als Druckansicht. Acht
  mitgelieferte Vorlagen lassen sich als Entwurf übernehmen; die Wache passt sie an und setzt
  sie in Kraft. Kein Verbandbuch, keine Unfallanzeige und keine Gesundheitsdaten. Doku:
  `docs/ARBEITSSICHERHEIT.md`.
- **Sicherheit, App-Anmeldung:** `POST /api/v1/token/` (und `/anmeldung/`) zählt Anfragen jetzt
  zusätzlich je Adresse, höchstens 30 je Minute, gleich mit welchem Benutzernamen. Bisher zählte
  der Endpunkt nur je Adresse und Benutzername: Mit wechselnden Namen lief eine Adresse unbegrenzt
  durch, und jede Anfrage legte eine Zeile in der Tabelle der Zähler an. Abgelehnte Anfragen
  (`429` mit `Retry-After`) schreiben keine weitere Zeile. Die Sperre je Konto (django-axes) und
  die Grenze je Adresse und Benutzername bleiben unverändert.
- **Tests:** Der Test zum Text der Störungsmeldung hing von der Uhrzeit ab und schlug zwischen
  0:00 und 0:10 Uhr fehl (Beginn der Störung am Vortag, die Meldung nennt dann das Datum). Er
  prüft jetzt mit fester Uhrzeit; der Fall „Vortag“ hat einen eigenen Test.
- **Python 3.15:** Das Runtime-Image baut auf `python:3.15.1-slim-trixie` (vorher 3.14.9). CI,
  Projektseite, Sicherheitsscan und Abhängigkeits-Update laufen ebenfalls mit Python 3.15; die
  Lock-Dateien sind damit neu erzeugt (keine Versionsänderung). Django unterstützt Python 3.15 ab 6.1.3.
- **Sicherheit, Django 6.1.4:** Update von 6.1.3 auf das Sicherheitsrelease vom 2. Dezember 2026
  (sieben CVEs, zwei davon von Django als hoch eingestuft, darunter eine mögliche SQL-Injection in
  `range`- und `in`-Abfragen). `requirements.txt` und `requirements.lock` sind gemeinsam angehoben;
  in der Lock-Datei ändern sich nur die Zeilen für Django. `pip-audit --strict` meldet danach keine
  bekannte Lücke mehr. Kein geändertes Verhalten, keine Migration.

## [0.28.1] - 2026-12-02

### Staffeta: neuer Markencode

Der Produktname in allen sichtbaren Texten ist jetzt **Staffeta** (vorher
„Wachwerk“). Repository, Dienst-, Datei- und Variablennamen (zum Beispiel
`WACHWERK_HEALTH_DIR`, `wachwerk-health.service`) bleiben unverändert, damit
bestehende Installationen und Skripte weiterlaufen.

0.28.1 ist die erste veröffentlichte Version seit 0.26.0: 0.26.1, 0.27.0 und
0.28.0 standen im Changelog, wurden aber nie veröffentlicht (kein Tag, kein
Release). Ein
Update von 0.26.0 bringt deshalb auch alle Änderungen dieser Abschnitte mit;
deren Upgrade-Hinweise gelten mit. Die CI prüft das Update von 0.26.0 mit
Musterdaten (Job `django-postgres`, Update-Probe).

**Upgrade-Hinweise:**

- Eine zusätzliche Migration (`0081`) ändert nur einen Hilfetext der
  Kaffeekasse. Sie läuft vorwärts und rückwärts ohne Datenverlust.
- Neue Installationen setzen `APP_NAME=Staffeta` (`.env.example`).
  Bestehende `.env`-Dateien behalten ihren Wert; wer „Wachwerk“ noch sieht,
  setzt `APP_NAME=Staffeta`.
- Meldungen des Server-Wächters an Admins heißen jetzt „Staffeta: …“.
  Bereits gespeicherte Meldungen behalten ihren alten Titel.
- README nennt den Produktnamen Staffeta; Repository-Name und Adressen
  (GitHub, Projektwebseite) bleiben unverändert.

**Design:**

- Markencode: Tinte `#14212B`, Signal-Lime `#C8E63C`, kursives „ff“ im Logo,
  neue App-Icons, Farbwerte für hell und dunkel (`docs/DESIGN-SYSTEM.md`).
- Zeitstab mit Lime-Kern in der Jetzt-Marke (App, Wandmonitor, Projektseite)
  und mit Zeichenerklärung auf der Startseite und der Projektseite.
- Wandmonitor: größere Hauptschrift (Termine, Listen, Fahrzeugnamen), Stempel,
  Skala und Quellenangaben, dickerer Fortschrittsbalken, Farben der
  Nacht-Palette. Rechnerisch nach DIN 1450 tragen Termine auf 55 Zoll bis
  ca. 3,0 m, auf 43 Zoll bis ca. 2,4 m (vorher 1,7 m); Rechnung in
  `docs/DESIGN-SYSTEM.md`, keine Messung vor Ort. Größere Schrift heißt
  weniger Zeilen je Spalte.
- Projektseite: breitere Bühne, das Desktop-Bild ist größer und wird weniger
  vom Handybild verdeckt; auf schmalen Bildschirmen steht stattdessen das
  Handy-Bild groß und mittig (vorher ein unlesbares Desktop-Bild).
- Produktbilder und Sperrbildschirm-Aufnahme neu erzeugt (Musterdaten).

**Behoben:**

- Handy: Datum und Inhalt in Listenzeilen überlappten sich (Übergaben,
  Mängel, Fuhrpark, Lager); die 24-px-Zielgröße überschrieb Layouts.
- Zeilen „Inhalt, dann Zeit“ (Mängel-Anhänge) bekamen eine 8 px breite
  Zeitspalte.
- Wandmonitor: scrollende Spalten sind per Tastatur erreichbar (axe
  `scrollable-region-focusable`), der Fokus geht bei Aktualisierung nicht
  verloren.
- Rückweg-Hinweis der Migration 0079 nannte die falsche Zielmigration.

### Korrekturen nach dem Review von 0.28 (#140)

- Checklisten-Zwischenstände sind wieder unveränderlich: jeder Stand ist ein
  neuer Datensatz. Vorher wurden Entwürfe überschrieben; mit der
  eingeschränkten Datenbankrolle der App wäre der Abschluss auf PostgreSQL
  mit einem Fehler 500 geendet.
- Mangelformular ohne Inline-Skript und ohne `|safe` (CSP `script-src 'self'`).
- Fristen-Erinnerungen laufen jetzt im Dienst `notify_crew`; vorher war der
  Befehl nirgends eingeplant. Keine Erinnerungen für ausgemusterte Geräte
  und leere Chargen.
- Messwerte `nan` und `inf` werden abgewiesen. Auditoren und das
  Terminalkonto zählen nicht mehr zur Lesequote.
- Barrierefreiheit: Fokus bleibt in Dialogen, Fehlermeldungen sind mit ihrem
  Feld verknüpft und stehen als Liste über dem Formular, das Wachenterminal
  warnt 20 Sekunden vor der Sperre und lässt sich mit „Weiter arbeiten“
  verlängern (WCAG 2.2.1), Tabellen haben Beschriftung und Spaltenköpfe.
- Design „Klar 3“: Papier-Töne, Schriftskala, Segment-Chips in der Checkliste.

### Abhängigkeiten

- `requirements.lock` und `requirements-ci.lock` passen wieder zu ihren
  Eingabedateien. Dependabot hatte nur `requirements.txt` geändert, installiert
  wird aber aus den Lock-Dateien: Django 6.1.3, certifi 2026.11.20,
  pyotp 2.12.2 und ruff 0.17.6 waren deshalb gemergt, aber nicht im Einsatz.
- psycopg 3.3.9; für die Barrierefreiheitsprüfung Playwright 1.65.1 und
  @axe-core/playwright 4.14.0.
- Die CI bricht jetzt ab, wenn eine Lock-Datei nicht zur Eingabedatei passt
  (`.github/scripts/check_lock.py`).

### Barrierefreiheit

- Vorführung: Der Knopf „Zurück“ hatte den abweichenden Screenreader-Namen
  „Vorherige Folie“. Sprachsteuerung findet einen Knopf nur über den
  sichtbaren Text (WCAG 2.5.3). Der Name ist jetzt der sichtbare Text, wie
  bei „Weiter“. Gefunden von axe-core 4.14.

## [0.28.0] - 2026-11-09

„Prüfen“: Prüfungen haben ein Ergebnis je Punkt, Mängel entstehen ohne
doppelte Erfassung, und Fristen erinnern von selbst. Dazu kommen
Lesepflicht mit Frist, Funktionen in der Wache, Nachträge vom Papierbogen,
ein festes 16:9-Wand-Display und eine automatische Barrierefreiheitsprüfung
in der CI. Passende App: Wachwerk Mobile 1.2.

**Upgrade-Hinweise:**

- `sudo /opt/wachbuch/wachbuch update` wie gewohnt; die Migrationen 0074 bis
  0080 laufen automatisch.
- Fristen-Erinnerungen versendet ab jetzt der `notify-worker` selbst (kein
  Cron nötig). Beim ersten Lauf nach dem Update geht einmalig für jede Frist
  der nächsten 30 Tage und für bis zu 30 Tage überfällige Fristen die passende
  Erinnerung hinaus. Stand: Seite System, Abschnitt Fristen-Erinnerungen.
- Damit Erinnerungen nicht nur bei Schichtleitung und Master-Admin landen,
  unter Team die Funktionen vergeben (Fuhrpark, MPG-Beauftragte/r, Material,
  Hygiene, Sicherheit). Jede Person wählt ihre Bereiche unter
  Mein Konto → Erinnerungen.
- Namen in Lesebestätigungen von Dienstanweisungen sind für die Leitung
  ausgeblendet (Standard aus). Nur nach einer Vereinbarung mit Betriebsrat,
  Personalrat oder MAV schaltet der Master-Admin sie unter Einstellungen ein.
- Alle bestehenden Prüfpunkte von Checklisten sind Pflichtpunkte. Ein
  Abschluss ohne Ergebnis je Pflichtpunkt wird abgelehnt; optionale Punkte im
  Admin bei „Pflichtpunkt“ herausnehmen.
- Eigene Reverse-Proxys müssen Formulare mit Foto annehmen:
  `client_max_body_size 12M` (die mitgelieferten nginx-Vorlagen setzen das).
- Zwischenstände von Checklisten liegen in einer eigenen Tabelle; die
  Migration übernimmt sie. Endgültige Läufe bleiben unverändert und sind
  wieder strikt append-only.

### Checklisten mit Ergebnis je Punkt

- Je Prüfpunkt „in Ordnung“, „nicht in Ordnung“ oder „entfällt“ mit
  Begründung; Pflichtpunkte; Messwerte mit Einheit und Grenzwerten (deckt das
  Temperaturprotokoll ab). Web und App prüfen nach denselben Regeln auf dem
  Server.
- Zwischenstand je Wache und Checkliste, den die Besatzung fortsetzt. Ein
  abgelehnter Abschluss zeigt alle Eingaben erneut.
- „Nicht in Ordnung“ legt einen Mangel mit Rückverweis auf den Lauf an; ein
  offener Mangel desselben Prüfpunkts wird verknüpft statt doppelt angelegt.
- Verlauf, Einzellauf und CSV-Export (Temperaturprotokoll) mit Schutz gegen
  Formeln; Kennzahl „Läufe mit Ergebnis je Punkt (30 Tage)“ als Summe der
  Wache; Schnellaktion „Alle übrigen Punkte in Ordnung“.
- Läufe mit Nachweischarakter sind am Wachenterminal gesperrt, auch in der
  App.

### Mängel in drei Tipps

- „Mangel melden“ auf der Übersicht; von Fahrzeug- oder Geräteseite genügen
  Foto und Speichern. Titel optional (Web und App-API bilden „Kategorie:
  Bezug“), Kategorie und Priorität als Chips.
- Bezug aus Fuhrpark, Medizinprodukten und „Geräte & Fahrzeuge“; ein
  Gerätemangel sperrt das Gerät. Hinweis „bereits gemeldet“ direkt am
  Bezugsfeld, nur bei genau gleichem Bezug.
- Große Handyfotos werden vor dem Hochladen verkleinert; ein Fehler beim
  Hochladen behält alle Eingaben.

### Fristen und Erinnerungen

- Erinnerungen 30, 7 und 0 Tage vor STK (Monatsende), MTK (Jahresende), HU,
  UVV, SP, Tragentisch, Charge, Mangel, Dienstanweisung und Prüfintervallen
  von Checklisten. Je Frist kommt die nächste fällige Stufe genau einmal, auch
  nach einem Ausfall.
- „Wochenübersicht KW n“ je Person mit den eigenen Bereichen, ab Montag
  06:00; Ruhezeit 22 bis 6 Uhr für Push, Signal und E-Mail.
- Funktionen in der Wache (MPG-Beauftragte/r, Hygiene, Material, Fuhrpark,
  Sicherheit); Erinnerungen je Bereich abonnierbar; optional per E-Mail.
- Ausgemusterte Geräte und Fahrzeuge, leere Chargen und abgeschaltete
  Aufgaben erinnern nicht mehr.

### Lesepflicht für Dienstanweisungen

- Frist und Zielgruppe nach Rolle oder Funktion; Erinnerung nur an Offene;
  die Leitung sieht die Quote, Namen nur nach Vereinbarung.
- Wachenterminal, Auditoren und deaktivierte Konten zählen nicht zur
  Zielgruppe; Entwürfe fordern niemanden zur Bestätigung auf.

### Nachträge vom Papierbogen

- Übergaben, Fahrzeugübernahmen, Desinfektionen, Funktionskontrollen und
  Checklisten lassen sich mit Ereigniszeit laut Bogen nachtragen (nicht in
  der Zukunft, höchstens 365 Tage zurück) und sind überall gekennzeichnet:
  „Nachtrag vom Papierbogen · Ereignis … · erfasst …“.
- Nachträge senden keinen Live-Push, das Wachenterminal kann nichts
  nachtragen, und „letzte Desinfektion“ oder Fälligkeiten rechnen nach der
  Ereigniszeit.

### Wand-Display und Barrierefreiheit

- Festes 16:9-Raster nur über den Display-Link, mittig auf jedem Bildschirm,
  ohne Emojis; lange Listen enden mit „+N weitere“, nichts wird still
  abgeschnitten.
- Neuer CI-Job: axe-core (Playwright) prüft die Hauptseiten aller Rollen hell
  und dunkel (0 Funde der Schwere critical oder serious) und die Geometrie des
  Wand-Displays bei 1920×1080 und 1280×720.
- Lesbare ausgewählte Chips im dunklen Modus, deutlicher Tastaturfokus,
  Kaffeekasse ohne blasse Monate.

### Sicherheit, Betrieb & API

- Bilder an Übergaben, Pinnwand, Neuigkeiten und Mängeln werden ohne EXIF-
  und Kameradaten gespeichert.
- Push-Worker: Schutz vor internen Zielen beim Relay, keine Weiterleitungen;
  API-Tokens mit Ablauf und MFA-Pflicht.
- `GET /api/v1/defects/?asset=` lieferte Fehler 500; der Filter passt jetzt
  exakt. Die CI prüft zusätzlich undefinierte Namen (Ruff F63, F7, F82).
- App-API: Prüfpunkte mit echten Kennungen und Zwischenstand, Lesepflichten
  abrufen und bestätigen, Benachrichtigungen nach Art, Nachtrag-Felder an
  Übergaben.
- Inline-Skripte und Stilattribute der neuen Seiten entfernt (CSP ohne
  unsafe-inline).

## [0.27.0] - 2026-11-02

„Pilotfähig“: Wachwerk 0.27 bringt alle Voraussetzungen für den Start des ersten
Wachen-Pilots. Schutz aller Nachweise vor unbeabsichtigtem Löschen, neutrale
Fahrzeugzustände ohne Einsatzbezug, Selbstüberwachung für Raspberry Pi und
Wachen-Netz mit verschlüsselter Kopie außer Haus, vollständiger Datenkatalog mit
Löschfristen, CSV-Stammdaten-Import, druckbare Papier-Rückfallebene und ein
verbindliches Glossar.

**Upgrade-Hinweise:**

- `sudo /opt/wachbuch/wachbuch update` wie gewohnt.
- Auf dem Raspberry Pi im Checkout: `git pull && sudo docker compose up -d --build`.
- Nach dem Update einmalig alte Bestände bereinigen (IP-Adressen und alte
  Desinfektionsbemerkungen aus der Zeit vor 0.26.1):
  `python manage.py cleanup_legacy_data --apply`
- Für Raspberry Pi und Wachen-Netz die Host-Überwachung einrichten oder
  aktualisieren:
  `sudo sh deploy/lan/setup-monitoring.sh`

### Paket A: PostgreSQL-Testlauf & Update-Probe in der CI

- Vollständige Testsuite läuft in GitHub Actions gegen eine echte PostgreSQL-Instanz
  (identisch zum Produktionsbetrieb), um PostgreSQL-spezifische Eigenheiten,
  Transaktionsverhalten und Sperren vor jedem Merge abzusichern.
- Automatischer Probelauf aller Migrationen und Update-Pfade zur Sicherstellung
  unterbrechungsfreier Versionswechsel.

### Paket B1 & B2: Nachweisschutz & Unveränderbarkeit

- **Schutz vor Datenverlust (`PROTECT`):** Fremdschlüssel auf Nachweise,
  Fahrzeuge, Medizingeräte, Desinfektionsmittel und Dienstanweisungen verhindern
  ein kaskadierendes Löschen (`models.PROTECT`). Kein Nachweis kann durch
  Löschen eines Bezugsobjekts entfernt werden.
- **Ausmustern statt Löschen:** Fahrzeuge und Medizingeräte werden dauerhaft
  ausgemustert („Außer Betrieb nehmen“); Dienstanweisungen werden „Außer Kraft“
  gesetzt. Alle Protokolle, Prüfungen und Nachweise bleiben revisionssicher
  erhalten.
- **MPG-Einweisungen append-only:** Einweisungen in Medizingeräte werden nur
  ergänzt, nie überschrieben. Die Ansicht „Gültige Einweisung“ zeigt den
  aktuellen Stand; eine optionale Einweisungspflicht sperrt die Funktionskontrolle
  ohne Einweisung.
- **5-Minuten-Storno:** Eigene Funktionskontrollen können innerhalb von
  5 Minuten storniert werden. Das Storno wird als neuer Datensatz angelegt; der
  ursprüngliche Nachweis bleibt unverändert im Protokoll.
- **Eingeschränkte Datenbankrechte:** Der Webdienst besitzt auf Nachweistabellen
  nur Lese- und Schreibrechte (`INSERT`), keine Berechtigung für `UPDATE` oder
  `DELETE`.

### Paket C1 & C2: Fuhrpark & Desinfektion

- **Fünf neutrale Fahrzeugzustände:** Einsatzbereit, Eingeschränkt, Desinfektion,
  Werkstatt und Außer Dienst. Keine Einsatzphasen, kein Einsatzbezug und keine
  Statusziffern mehr.
- **Bestätigte Freigaberegeln:** Desinfektionsstufen nach Wirkung (z. B.
  „Schlussdesinfektion (viruzid)“), nie nach Erregernamen. Freigabe wählbar nach
  Antrocknen oder nach Ablauf der Einwirkzeit; bestehende Wachen bestätigen die
  Regel vor der Aktivierung.
- **Option „AdBlue nicht vorhanden“:** Fahrzeuge ohne SCR-Katalysator blenden
  die AdBlue-Abfrage in der Fahrzeugübernahme vollständig aus.
- **Altdaten-Bereinigung:** Befehl `cleanup_legacy_data` bereinigt Altdaten
  (frühere IP-Adressen, veraltete Desinfektionsbemerkungen) mit nachvollziehbarem
  Löschprotokoll.

### Paket D1 & D2: Selbstüberwachung, Offsite-Backup & Betrieb

- **Selbstüberwachung (`wachwerk-health`):** Überwachung für Raspberry Pi und
  Wachen-Netz mit automatischer Störungsmeldung über Banner und Posteingang „Für
  dich“ der Master-Admins (funktioniert auch im Inselbetrieb ohne Internet).
- **Verschlüsselte Kopie außer Haus:** Feste Prüfung auf USB-Rotation mit zwei
  Sticks oder verschlüsselten Push auf Netzlaufwerk (NAS / Zweitgerät);
  Warnung bei fehlender oder veralteter Kopie (`OFFSITE_BACKUP_DIR`).
- **Wiederherstellungsprobe:** Wöchentlicher automatischer Restore-Test mit echten
  Daten.
- **RTO/RPO & USV:** Dokumentierte Grenzwerte für Recovery Time Objective (RTO)
  und Recovery Point Objective (RPO) in den TOM; USV-Empfehlung für den
  unterbrechungsfreien Betrieb an der Wache.

### Paket E1 & E2: Datenschutz & Mitbestimmung

- **Vollständiger Datenkatalog:** Dokumentation aller Datenfelder, Rollen,
  Zugriffsberechtigungen, Auswertungen und Rechtsgrundlagen je Modul.
- **Löschkonzept:** Verbindliche Löschfristen für alle Fachdaten im Pilotbetrieb.
- **Transparente Datenflüsse:** Interaktive Übersicht aller Datenflüsse direkt
  unter `/datenschutz/` mit Live-Erkennung aktiver Schnittstellen.
- **Kirchliche Aufsicht & Personalräte:** Hinweise und Textbausteine für KDG
  und DSG-EKD sowie Mustervereinbarungen für Betriebsräte (BetrVG),
  Personalräte (BPersVG/LPVG) und Mitarbeitervertretungen (MAVO, MVG-EKD).

### Paket F1 & F2: Stammdaten-Import

- **CSV-Import:** Strukturierter Stammdaten-Import für Lagerorte, Artikel,
  Anfangsbestände, Medizingeräte, Fahrzeuge und Benutzer-Einladungen.
- **Sicherheit & Vorschau:** Vorlagen zum Download, tabellarische Vorschau,
  Validierung aller Zeilen vor der Ausführung, atomare Transaktion und
  Trockenlauf.
- **Berechtigungs-Schutz:** Benutzer werden ausschließlich als Einladungen
  ohne Admin-Rolle importiert; hochgeladene Dateien werden nach der
  Verarbeitung sofort sicher gelöscht.

### Paket G: Druckbare Papier-Rückfallebene (`/papier/`)

- Druckansichten unter `/papier/` für den sicheren Notbetrieb bei Strom- oder
  Netzwerkausfall.
- Leere Prüfformulare passend zur Wachen-Konfiguration (Fahrzeugübernahme,
  Funktionskontrolle, Checklisten, Desinfektionsnachweis, Tagesaufgaben).
- Fristenliste der aktuellen Woche und Wachen-Telefonbuch; reines
  `@media print`-Styling ohne externe PDF-Bibliothek.

### Paket H1 & H2: Verbindliches Glossar & UX Welle A

- **Glossar (`docs/DESIGN-SYSTEM.md`):** Einheitliche und eindeutige Begriffe
  im gesamten System (Fahrzeugzustand statt Fahrzeugstatus, Medizingerät statt
  Asset, Dienstanweisung statt SOP, Gelesen – quittieren statt Lesequittierung).
- **UX Welle A (A1–A11):** Saubere Fokusführung bei Dialogen und Modals, kein
  Verdecken von Eingabefeldern durch Tastaturen, Rücksprung mit Anker nach
  Abschluss von Aufgaben („Erledigt“), optimierter Sperrbildschirm (800×480) für
  Wachenterminals, konsistente Platzierung von „Gelesen – quittieren“ oben.

### Sicherheit & API

- **Push-Worker Transaktions-Split & SSRF-Schutz:** Entkopplung von
  Datenbanktransaktionen und Netzwerkaufrufen; Validierung ausgehender
  Push-URLs gegen lokale und private IP-Bereiche.
- **Foto-Datenschutz:** Pillow-JPEG-Normalisierung mit vollständiger
  Entfernung von EXIF-, Kamera- und GPS-Metadaten vor der Speicherung.
- **API-Token-Sicherheit:** Durchsetzung von Zwei-Faktor-Authentifizierung (MFA)
  für administrative API-Tokens.

## 0.26.1 - 2026-10-30

„Schaden begrenzen“: Das Wachbuch speichert und zeigt nur noch, was es für die
Wache braucht. Keine Erregernamen außerhalb des Desinfektionsprotokolls, keine
Einsatzphasen, keine vorab gesetzten Häkchen in Prüfformularen, keine IP-Adressen
bei Lesebestätigungen und keine Mängelzahlen je Person mehr.

**Upgrade-Hinweise:**

- `sudo /opt/wachbuch/wachbuch update` wie gewohnt.
- Migration `0067` ändert kein Schema. Sie setzt Fahrzeuge mit den früheren
  Status 2/3/4 auf „Einsatzbereit“, macht laufende Desinfektionsbemerkungen
  neutral („Desinfektion bis HH:MM Uhr“) und leert veraltete
  Desinfektionsbemerkungen. Audit-Einträge bleiben unverändert. Der Schritt
  lässt sich nicht zurückdrehen; 0.26.0 läuft mit den geänderten Daten weiter.
- API: `defects_by_owner` in `/api/v1/reports/` liefert nur noch `[]`.
  Ältere App-Versionen zeigen dort „Keine Mängel“; maßgeblich ist
  `open_defects`.

**Fuhrpark**

- Desinfektion: Fahrzeugstatus, Wanddisplay, Sperrbildschirm, Übersicht,
  Fuhrpark-Cockpit, CSV-Export und App zeigen nur noch „Desinfektion bis
  HH:MM Uhr“. Die Art der Desinfektion (z. B. Erreger) steht ausschließlich im
  Desinfektionsprotokoll am Fahrzeug. Die Bemerkung wird in der Wachensprache
  gespeichert.
- Das Bemerkungsfeld im Desinfektionsprotokoll heißt „Bemerkung (keine
  Patienten- oder Einsatzangaben)“ und weist darauf hin, keine Patienten- oder
  Einsatzdaten einzutragen.
- Fahrzeugstatus nur noch als Verfügbarkeit: Einsatzbereit, Außer Dienst /
  nicht einsatzklar, Werkstatt; „Desinfektion“ setzt allein das Protokoll.
  Einsatzphasen (frühere Status 2/3/4) sind nicht mehr wählbar und werden vom
  Server abgewiesen. Statusnummern verschwinden aus Beschriftungen, Meldungen,
  Display und Sperrbildschirm.
- Den Status eines vorhandenen Fahrzeugs ändert nur noch das Fahrzeug-Cockpit
  (mit Desinfektionssperre und Audit). Das Bearbeiten-Formular konnte die
  Sperre bisher umgehen.
- Fahrzeugübernahme ohne Vorauswahl: Jeder Prüfpunkt wird aktiv mit Ja oder
  Nein beantwortet, der km-Stand startet leer mit „zuletzt … km“ und darf
  weder darunter noch mehr als 2.000 km darüber liegen (Tippfehler-Schutz;
  bei der ersten Übernahme eines Fahrzeugs gibt es noch keine Grenze),
  Kraftstoff und AdBlue werden per Schnellwahl gewählt, der O₂-Druck wird
  eingetragen. Ein „Nein“ führt direkt zur vorausgefüllten Mangelmeldung.
- Meldungen im Fuhrpark (Status, Desinfektion, Übernahme, Mangel, Anlegen und
  Bearbeiten) sind übersetzt und in ruhigem Ton formuliert.

**Medizinprodukte**

- Die Funktionskontrolle fragt Energieversorgung, Sichtprüfung und Selbsttest
  als Pflichtfragen Ja/Nein ohne Vorauswahl ab. Ohne Antwort auf jeden Punkt
  wird nichts gespeichert; ein „Nein“ sperrt das Gerät wie bisher bis zur
  Freigabe.
- STK, MTK und andere Prüfungen: Das Ergebnis („Bestanden“ / „Nicht
  bestanden“) ist nicht mehr vorab angehakt und muss gewählt werden. Nur ein
  bestandenes Ergebnis verschiebt die Frist am Gerät.
- Die Schnellkontrolle heißt „Alles in Ordnung – Funktion geprüft“, fragt vor
  dem Speichern nach und gibt es nur noch für einsatzklare Geräte; für
  eingeschränkte, gesperrte oder ausgemusterte Geräte bleibt die Kontrolle mit
  Details.

**Dienstanweisungen**

- Lesebestätigungen speichern keine IP-Adresse und keinen Browser mehr. Der
  CSV-Nachweis enthält diese Spalten nicht mehr; ältere Einträge bleiben
  unverändert, werden aber weder angezeigt noch exportiert. Die Zeitspalte ist
  als Ortszeit beschriftet.
- Wer wann quittiert hat (Liste und CSV-Nachweis), sehen nur noch
  Schichtleitung und Admin. Mitglieder sehen ihren eigenen Stand. Die
  Spaltenköpfe des CSV-Nachweises folgen der eingestellten Sprache.

**API und App**

- `defects_by_owner` in `/api/v1/reports/` ist abgekündigt und liefert nur
  noch eine leere Liste – offene Mängel je Person sind Leistungsdaten.
- Die App im Ordner `clients/wachbuch-mobile` (Demo und Auswertung) und die
  Demo-Landingpage zeigen keine Mängel je Person mehr.
- Screenshots auf Startseite, Vorführung und Projektseite zeigen den neuen
  Fahrzeugstatus ohne Statusnummern.

## 0.26.0 - 2026-10-29

Öffentliche Demo mit eigener Demo-Wache je Besuch, Betrieb ohne Eingriff auf
einem eigenen Server (Hetzner-Anleitung und -Skripte) und eine Gesamtreview mit
über 100 geprüften Funden. Ablauf des Releases: [docs/RELEASE-0.26.0.md](docs/RELEASE-0.26.0.md).

**Upgrade-Hinweise:**

- `sudo /opt/wachbuch/wachbuch update` (oder nachts mit `auto-update an alle`)
  macht vorher ein Backup, lädt Dateien und Images und startet neu.
- Kurze Unterbrechung beim Update: Anwendung und Worker halten vor dem
  Backup an, damit eine Rückkehr keine Einträge verliert.
- Migrationen `0058` bis `0066`: Der Code von 0.25.0 läuft mit dem neuen
  Schema nicht. Scheitert der Start, setzt `wachbuch` die Datenbank selbst auf
  das Backup von vor dem Update zurück; von Hand geht es zurück mit
  `wachbuch update 0.25.0` und danach `wachbuch restore <Backup>`.
- Neue Compose-Dienste: `housekeeping` (immer) und `demo-cleaner` (Profil
  `demo`). Neue Variablen u. a. `LOGIN_LOG_RETENTION_DAYS`,
  `DEMO_SANDBOX_MAX_WRITES`, `DEMO_SANDBOX_MAX_UPLOAD_MB`; alle haben
  Standardwerte.
- Die öffentliche Demo (`install.sh --demo`, `DEMO_SANDBOX=true`) braucht
  0.26.0 oder neuer.
- Caddy lauscht nur auf IPv4. Wer nach der vorläufigen Hetzner-Anleitung
  einen AAAA-Eintrag angelegt hat, entfernt ihn; Besucher nutzen dann IPv4.
- Server nach [docs/HETZNER.md](docs/HETZNER.md): `harden-host.sh` und
  `offsite-storagebox.sh` einmal erneut ausführen, damit Überwachung und
  Offsite-Kopie den neuen Stand bekommen.

- **Betrieb ohne Eingriff:**
  - Neuer Dienst `housekeeping` in jedem Profil: löscht stündlich abgelaufene
    Sitzungen, Anmeldeprotokolle (`LOGIN_LOG_RETENTION_DAYS`, Standard 30),
    Fehlerereignisse, QR-Anmeldungen, alte Push-Nachrichten, Feed-Einträge und
    Rückmeldungen nach ihren Fristen – ohne Cron auf dem Host. Append-only
    Daten bleiben unberührt.
  - `demo-cleaner` läuft als ein Prozess mit eigenem Healthcheck; vorher wurde
    er nie „healthy“ und ließ Installation, Update und Auto-Update scheitern.
  - `push-worker` meldet sich nur nach erfolgreichem Durchlauf gesund und
    erholt sich nach einem Neustart der Datenbank; `notify-worker` beendet sich
    bei SIGTERM sofort.
  - `/healthz/` prüft auch den Cache (Redis) und antwortet bei Ausfall mit 503.
  - Müllkalender-URLs werden automatisch abgerufen (feed-worker, alle 6
    Stunden, neue URLs innerhalb von 15 Minuten).
  - Caddy ist ohne `HTTPS_BIND_ADDRESS` auch über IPv6 erreichbar;
    `FEEDBACK_PER_IP_HOUR` und `APP_NAME` wirken jetzt auch in Compose; kein
    falsches „Control server error“ mehr beim Start von Gunicorn.
- **Updates und Releases:**
  - Rollback nach einem gescheiterten Update: Hat die neue Version schon
    migriert, wird die Datenbank aus dem Backup vor dem Update zurückgesetzt;
    alter Code läuft nie auf einem neueren Datenbankstand.
  - `wachbuch update` ist atomar (Pull-/Build-Fehler ändern nichts, Fehlstart
    führt zum Rollback, Rückfrage beim Wechsel auf eine ältere Version);
    `wachbuch restore` ersetzt das Schema vollständig in einer Transaktion.
  - Nach Updates werden ältere Images und alte Dumps unter `./backups`
    entfernt; Caddy startet neu, wenn sich das Caddyfile geändert hat.
  - `install.sh --demo` und `wachbuch update` verlangen in der öffentlichen
    Demo Version 0.26.0 oder neuer; `--demo` setzt ein zufälliges
    `DEMO_PASSWORD`. `install.sh` behält von Hand ergänzte Profile.
  - Gemeinsame Demo-Konten einer früheren Vorführ-Demo werden in der
    öffentlichen Demo gesperrt; `load_demo_data` verweigert `DEMO_SANDBOX=true`.
  - Der Einrichtungscode muss nach der Ersteinrichtung nicht mehr von Hand
    entfernt werden; der Assistent ist danach gesperrt.
  - `publish-image.yml` prüft Tag, Version und CHANGELOG, scannt die Images
    und legt das GitHub-Release erst nach allen Images an.
  - Wöchentlicher Image-Neubau wieder grün (gosu im PostgreSQL-Image vom Scan
    ausgenommen, im Backup-Image entfernt); neu gebaut werden die zwei
    neuesten Minor-Versionen. Projektseite: Pages-Deployment wieder grün,
    Seitentests laufen in der CI, Knopf „Live-Demo ausprobieren“.
- **Eigener Server im Internet** ([docs/HETZNER.md](docs/HETZNER.md)):
  - `deploy/hetzner/harden-host.sh`: Docker, SSH nur mit Schlüssel (erst wenn
    Schlüssel und sudo nachweislich funktionieren), Firewall und fail2ban auf
    dem echten SSH-Port, automatische Sicherheitsupdates auch für Docker.
  - `wachwerk-health`: prüft alle Dienste, Zertifikat, Backups, Offsite-Kopie,
    5xx-Fehler, das letzte automatische Update und die wöchentliche
    Wiederherstellungsprobe; ohne Fehlalarme während Installation und
    nächtlichem Update; startet „unhealthy“ Container neu (höchstens dreimal
    je Stunde).
  - `offsite-storagebox.sh`: GnuPG-verschlüsselte Backups auf eine Hetzner
    Storage Box, ohne Löschabgleich, mit Alarm, wenn keine neue Kopie entsteht.
  - Caddy: Zeitgrenzen gegen langsame Clients, Anfragen höchstens 20 MB, keine
    Server-Kennung.
- **Demo, die überzeugt:**
  - Der Rundgang führt Schritt für Schritt (vorausgefülltes Formular,
    automatischer Rollenwechsel, Fortschritt im Banner, Abschluss mit Blick ins
    Audit-Log und Links zu Touch-Terminal, Wand-Display und IT-Seite).
  - Musterdaten wie auf einer echten Rettungswache: RTW, NEF und KTW mit
    Funkrufnamen, Medizinprodukte mit stimmigen Prüffristen, Lager mit Chargen
    und Rückruf, Mängel, Neuigkeiten, Pinnwand, Wiki und Kaffeekasse mit
    Verlauf; ohne „[Demo]“-Marker.
  - Vorschau des Sperrbildschirms vom Touch-Terminal mit den Daten der eigenen
    Demo-Wache, ohne Terminal und ohne Dienstkonto.
  - Wachen-Display zeigt Fahrzeugstatus, Gerätefristen und Materialwarnungen;
    Neuigkeiten erscheinen wieder im Laufband.
  - Startseite der öffentlichen Demo mit „Demo starten – ohne Konto“ als
    Haupteinstieg, Vertrauenszeichen und „Gerade aktiv: N Demo-Wachen“; neue
    Seite „Für IT und Datenschutz“.
  - Audit-Log in Klartext; Fehlerseiten verweisen auf die eigene Wache;
    Auswahllisten mit echten Umlauten; Rollenbezeichnungen übersetzbar.
  - Übergaben lassen sich im Browser quittieren; Rollenwechsel zum Auditor
    öffnet das Audit-Log statt einer Fehlerseite; Formulare in anderen Tabs
    bleiben nach dem Wechsel gültig; eigene Seite bei abgelaufenen Formularen.
  - Banner auf dem Handy kompakt; gesperrte Aktionen werden nicht angeboten.
  - Demo-Start deutlich schneller, abgelaufene Demos werden stapelweise
    gelöscht; `DEMO_SANDBOX_PER_IP_HOUR` steht auf 30 (Gruppen hinter einem
    Anschluss).
  - Anonyme Demo-Kennzahlen je Tag (gestartet, Rundgang abgeschlossen,
    Rückmeldungen) im Feedback-Posteingang und per `manage.py demo_stats`.
- **Kern: schneller und robuster:**
  - Übersicht, Lager, Nachbestellung, Orga, Neuigkeiten und Pinnwand mit fester
    Zahl an Datenbankabfragen; Anhangslisten laden den Dateiinhalt nicht mehr
    mit; Übersicht und Aufgaben sperren die Wache beim Aufruf nicht mehr.
  - Kaffeekasse: „Ich habe bezahlt“ bucht bei Doppeltipp nur einmal (API:
    `duplicate: true`); CSV-Export in Ortszeit; Ziffern wie „²“ führen nicht
    mehr zu Fehler 500.
  - Lager: Materialbuchungen auch gegen Löschen gesperrt; Schlüssel,
    Funkgeräte und Pool-Geräte erscheinen nicht mehr als Lagerartikel mit
    „Kein Bestand“ (Migration 0066 entfernt alte Kopien) und lösen keine
    falschen Mindestbestand-Warnungen mehr aus.
  - Rückmeldungen: Posteingang nur für den Betreiber der Installation.
  - Passkey-Anmeldung weist gesperrte Konten ab.
  - Tabellen auf dem Handy scrollen nicht mehr seitlich.
  - Tests: Abfragezahl-Regressionen, append-only-Sperren aller Journaltabellen,
    CSP-Prüfung über ganze Templates.

- **Nach der zweiten Review behoben:**
  - Rückkehr nach einem gescheiterten Update spielt nur genau das Backup
    dieses Updates ein; scheitert das Backup oder seine Kopie, bricht das
    Update ab. Anwendung und Worker halten vor dem Backup an; was die neue
    Version bis zur Rückkehr geschrieben hat, wird vorher gesichert.
  - Volle Platte: `.env`, `compose.yml` und die übrigen Dateien werden nur
    noch über eine vollständige Kopie ersetzt und können nicht mehr leer
    werden. `wachbuch restore NAME` löscht den gewählten Dump nicht mehr.
  - `wachbuch uninstall` entfernt auch die Profile demo und signal; Rollback
    mit `--build` stellt `compose.build.yml` wieder her; `wachwerk-health`
    erwartet `housekeeping` nur, wo die Installation ihn kennt.
  - Geräte & Fahrzeuge: „Ausgeben“ und „Zurückgeben“ funktionieren auf
    PostgreSQL wieder (vorher Fehler 500); die Gegenbuchung der Kaffeekasse
    funktioniert mit der eingeschränkten Datenbankrolle.
  - Wand-Display: in der öffentlichen Demo ohne Livestream (Abfrage jede
    Minute), höchstens halb so viele Streams wie Gunicorn-Threads; Auditoren
    bekommen über die Sitzung keine Display-Daten; auf Handys passt die
    Anzeige und hat „Zurück zur Übersicht“.
  - Demo-Konten bekommen keine App-Tokens (auch nicht per Passwort eines in
    der Demo angelegten Kontos); das Upload-Limit gilt für jede Schreibweise
    von multipart; Kalender-Abo-Links sind in der Demo gesperrt; Staff- und
    Superuser-Konten behalten die MFA-Pflicht auch mit Demo-Mitgliedschaft.
  - Rundgang: „Rundgang abgeschlossen“ wird gezählt; die eigene Übergabe lässt
    sich nicht selbst quittieren; Schritt 5 kommt vorausgefüllt; danach mit
    einem Klick zurück als Master-Admin; der Rollenwechsel bleibt auf der
    Seite, wenn die Rolle sie sehen darf.
  - Lesbares Audit-Log für alle Ereignisse; englische Bezeichnungen für
    Kategorien, Dringlichkeit und Status; keine technischen Kontonamen auf
    der Team-Seite; „Müllkalender“ mit Umlaut.
  - `load_demo_data --reset` scheitert nicht mehr an Anhängen und braucht
    kein DELETE auf Lagerbewegungen.

- **Öffentlicher Betrieb abgesichert:**
  - Ein Demo-Besuch kann keine Konten der Installation mehr in seine
    Demo-Wache holen. Bisher ließen sich Konten ohne Mitgliedschaft (z. B. ein
    Notfall-Superuser) zuordnen, ihr zweiter Faktor zurücksetzen und beim
    Abmelden löschen. Gesperrt und gelöscht werden nur noch Konten, die in der
    Demo entstanden sind, nie Staff- oder Superuser-Konten.
  - In der Demo gesperrt: Freigeben bestehender Konten,
    Zwei-Faktor-Zurücksetzen, App-Zugänge und Handy-Kopplung.
  - Je Demo höchstens 400 Änderungen und 25 MB Dateien
    (`DEMO_SANDBOX_MAX_WRITES`, `DEMO_SANDBOX_MAX_UPLOAD_MB`).
  - Begrenzungen zählen IPv6-Anschlüsse je /64-Netz (Demo-Start, Feedback,
    Registrierung, Einrichtung, API).
  - Anmeldeprotokolle (django-axes) der Demo-Konten werden mit der Demo gelöscht.
  - Der Django-Admin (`/django-admin/`) meldet nur noch über die normale
    Anmeldung mit zweitem Faktor an; seine eigene Anmeldeseite umging TOTP.
  - `MFA_REQUIRED` bleibt in der öffentlichen Demo wirksam (bisher schaltete
    `DEMO_MODE` es immer ab); Demo-Besuche sind ausgenommen.

- **Öffentliche Demo mit eigener Demo-Wache je Besuch** (`DEMO_SANDBOX=true`,
  [docs/DEMO.md](docs/DEMO.md)).
  - Anmeldung mit „Demo“ / „Demo“ (Felder vorausgefüllt) oder „Demo starten“
    legt eine neue Wache mit Musterdaten an; andere Besucher sehen sie nicht.
  - Banner mit Ablaufzeit und Rollenwechsel innerhalb derselben Demo.
  - Abmelden beendet die Demo sofort; Leerlauf (30 min) und Höchstdauer
    (120 min) ebenso. Der neue Dienst `demo-cleaner` (Profil `demo`) löscht
    Demo-Wachen mit allen Konten und Einträgen, auch append-only.
  - Gesperrt in der Demo: Impressum der Installation, Display-Links,
    Terminal-Registrierung, E-Mail-Einladungen; kein E-Mail-/Signal-Versand,
    keine Registrierung. Begrenzung neuer Demos je Anschluss und insgesamt.
  - Demo-Wachen werden nie zur Standard-Wache und erscheinen nicht in der
    öffentlichen Datenschutz-Information.
  - Rundgang „Dein erster Schichtwechsel“ mit sechs Aufgaben, die sich
    automatisch abhaken; danach Verweis auf die Anleitung
    ([docs/DEMO-KONZEPT.md](docs/DEMO-KONZEPT.md) mit Recherche).
- **Feedback-Seite** (`/feedback/`, [docs/FEEDBACK.md](docs/FEEDBACK.md)):
  Wunsch, Anregung, Lob, Fehler oder Frage mit freiwilliger Rolle,
  Bewertung, Name und E-Mail; Einwilligung, keine IP-Adresse, Lockfeld und
  Begrenzung je Anschluss. Posteingang unter Einstellungen → Rückmeldungen
  für Master-Admins echter Wachen (nicht für Demo-Wachen), Löschfrist
  `FEEDBACK_RETENTION_DAYS` (365 Tage). In der öffentlichen Demo automatisch an.
- **Hardware-Empfehlungen** ([docs/HARDWARE.md](docs/HARDWARE.md), Abschnitt
  „Welcher Rechner?“ der Anleitung): Mindestanforderungen und Empfehlung,
  Beispielgeräte vom Raspberry Pi über gebrauchte Thin Clients (Fujitsu Futro
  S740, Dell Wyse 5070, HP t630) bis Lenovo ThinkCentre Tiny, Tipps für den
  Gebrauchtkauf und den Betrieb ohne Raspberry Pi.
- **Anleitung „Selbst betreiben“** (`/selbst-betreiben/`, Link im Fußbereich
  und auf der Startseite): drei Wege (Raspberry Pi in der Wache, Server im
  Internet, Testen am eigenen Rechner), Voraussetzungen, fünf Schritte,
  Raspberry-Pi-Befehle, Alltagsbefehle und „Wenn etwas hakt“.

- **E-Mail-Erinnerung der Kaffeekasse mit Überweisungs-QR.**
  - Neu: optionaler SMTP-Versand (`EMAIL_HOST` usw., Standard Port 587 mit
    STARTTLS; leere Compose-Variablen schalten TLS nicht ab).
  - Bei offenem Beitrag kommt einmal im Monat eine E-Mail mit Betrag,
    offenen Monaten, IBAN, Verwendungszweck und eingebettetem GiroCode
    (multipart/related, mit Banking-App geprüft lesbar).
  - Jede Person kann die E-Mail selbst abbestellen.
  - Der Kassenwart schickt sie aus der Mappe sofort (höchstens einmal am Tag
    je Person); dazu eine Test-E-Mail an die eigene Adresse.
  - Der `notify-worker` darf dafür ausgehend ins Netz (`egress`).
- **Kaffeekasse: Jahresübersicht.** Die Mappe des Kassenwarts zeigt ein
  ganzes Jahr (Januar bis Dezember, frühere Jahre umschaltbar):
  - wer welchen Monat bezahlt hat, wer nicht und wer befreit ist;
  - je Person „im Jahr bezahlt“ und der Stand heute;
  - eine Fußzeile „bezahlt/berechnet“ je Monat.

  Jede Person sieht ihre eigenen zwölf Monate je Jahr.
- **Signal-Benachrichtigungen** (optional, `docs/SIGNAL.md`) über
  `signal-cli-rest-api` als verknüpftes Gerät eines Signal-Kontos der Wache
  (Compose-Profil `signal`, nur im internen Netz):
  - **Einrichtung:** Admins koppeln per QR-Code und wählen die Wachengruppe.
  - **Wachengruppe:** monatliche Kaffeekassen-Erinnerung und
    Kassensturz-Ergebnis, jeweils ohne Namen.
  - **Persönlich:** Jede Person kann ihre Nummer per Code bestätigen und
    bekommt dann ihre Benachrichtigungen (Kaffeekasse, Fahrzeugfreigabe)
    zusätzlich per Signal.
  - **Versand:** über einen Postausgang im `notify-worker`, mit Wiederholung
    bei Fehlern; gesendete Nachrichten werden nach 30 Tagen gelöscht.
- **Kaffeekasse mit Monatsbeitrag** (Recherche und Konzept:
  `docs/KAFFEEKASSE.md`): die digitale „Mappe“ für Wachen, die einen festen
  Monatsbeitrag bar in die Dose zahlen.
  - Teilnehmende mit Beginn-Monat; jeder Monat wird automatisch belastet
    (Betrag festgeschrieben). Einzahlungen tilgen den ältesten offenen Monat
    zuerst, der Rest ist Guthaben.
  - **„Ich habe bezahlt“**: jede Person hakt selbst ab (bar, Überweisung,
    PayPal, Wero) – wie das Kreuz in der Mappe.
  - **Mappe** für den Kassenwart: Monatsübersicht aller Teilnehmenden, „bar
    erhalten“ mit einem Tipp, Monat befreien (Urlaub, Elternzeit), CSV-Export.
  - **Kasse für alle sichtbar**: Bestand von Dose und Konto, Einkäufe (darf
    jedes Mitglied eintragen), Kassensturz mit Soll/Ist und optional zweiter
    Person, Bargeld aufs Konto, Korrektur nur per Gegenbuchung.
  - **Erinnerung** einmal im Monat bei offenem Beitrag (Posteingang/Push,
    über den `notify-worker`), **GiroCode** zum Überweisen mit Betrag und
    Verwendungszweck.
  - **Einsicht nur für den Kassenwart**: Admins richten die Kasse ein, sehen
    aber keine Einzelstände mehr (Datenschutz, § 87 BetrVG); Buchen und
    Korrigieren ist dem Kassenwart vorbehalten (Web und API).
  - `/api/v1/kaffeekasse/` liefert zusätzlich `monthly_fee_euros` und den
    eigenen Stand (`own`).

- **Impressum, Datenschutz und Zwei-Faktor im Einrichtungsassistenten**: Der
  Assistent fragt jetzt, ob Wachwerk öffentlich im Internet erreichbar ist
  (bei einer Domain vorausgewählt), und erfasst Anbieter, Vertretung,
  Anschrift und Kontakt für das Impressum (§ 5 DDG), Datenschutzbeauftragte,
  Serverstandort, Hosting-Anbieter und Aufsichtsbehörde für die
  Datenschutzinformation (Art. 13 DSGVO) sowie die Zwei-Faktor-Pflicht für
  alle Konten. Leere Felder übernehmen Wache und Admin-Konto.
  - Neue Seite **/impressum/** (Link im Fußbereich); Admins pflegen alles unter
    Einstellungen → Impressum & Datenschutz.
  - Die Datenschutzseite nennt den Verantwortlichen, Hosting und
    Aufsichtsbehörde aus diesen Angaben.
  - **Zwei-Faktor mit Google Authenticator, Microsoft Authenticator, Aegis,
    2FAS oder der iPhone-Passwörter-App**: Einrichtung mit QR-Code,
    Schlüssel zum Abtippen und Schritt-für-Schritt-Anleitung. Admins können
    die Zwei-Faktor-Anmeldung bei verlorenem Handy im Team zurücksetzen
    (protokolliert).
- Zwei-Faktor-Einrichtung im Browser schlug immer fehl: Jeder Aufruf – auch
  das Absenden des Codes – erzeugte einen neuen Schlüssel, der Code aus der
  App passte daher nie. Der unbestätigte Schlüssel bleibt jetzt bis zur
  Bestätigung gleich.
- Neues **App-Icon**: blaues Feld im Logo-Blau mit weißem kursivem „W“
  (Web-App, Favicon der Projektseite); erzeugt mit `scripts/make_app_icons.py`.
- Das eigene **Wachwerk-Logo** steht wieder in der Kopfleiste (statt der
  rot-weißen Text-Marke).
- **Keine rot-weißen Warnstreifen** mehr: entfernt aus Kopfleiste, Logo-Feld,
  Fehlerseiten und dem Grenzen-Kasten der Start- und Vorführseite (dort jetzt
  ein ruhiger blauer Rand). Rot bleibt nur für Hinweise wie dringende Übergaben.
- Ersteinrichtung legte bei Docker-Installationen neben der beim Start
  automatisch angelegten Standardwache eine **zweite Wache** an (leere
  Zweitwache mit den Tagesaufgaben; `create_terminal`/`register-terminal.sh`
  brach mit „genau eine aktive Wache“ ab). Der Assistent übernimmt jetzt die
  einzige, noch unbenutzte Standardwache; eine benutzte Wache nie.
- Neuer Test: Jeder Compose-Dienst mit Datenbankzugriff teilt ein Netz mit `db`.
- Recherche Rollenmodell einer Rettungswache (`docs/ROLLENMODELL-RETTUNGSWACHE.md`).

## 0.25.0 - 2026-10-24

Docker-Installation für alle: `install.sh`, vorgefertigte Images, `wachbuch`-CLI.

- **Automatische Updates:** `wachbuch auto-update an [sicherheit|alle]`
  spielt nachts Updates ein – vorher Backup, bei gescheitertem Start
  automatischer Rollback auf die vorherigen Images und Dateien (über
  Sicherungs-Tags, da Docker 29 Images nach dem Pull nicht mehr per ID
  zurückholen kann). `alle` überspringt neue Hauptversionen. Der Installer
  fragt danach (`--auto-update`). Zeitplan per systemd-Timer oder crontab.
- **Wöchentlicher Neubau** des aktuellen Releases (`refresh-images.yml`) mit
  Sicherheitsscan und Starttest als Sperre; das Postgres-Image spielt dabei
  ebenfalls Alpine-Updates ein.
- `WACHBUCH_REGISTRY` für einen eigenen Image-Spiegel.

- **Installation mit einem Befehl**: `curl -fsSL …/install.sh | sh` prüft Docker,
  Compose (ab 2.20), Architektur (amd64/arm64), RAM und Ports, legt
  `/opt/wachbuch` bzw. `~/wachbuch` an, erzeugt eine `.env` mit unabhängigen
  Zufallswerten (inkl. `CRYPTO_MASTER_KEY`, `RATELIMIT_KEY_SALT`,
  Einrichtungscode) und startet alles mit `up --wait`. Betriebsarten `local`,
  `lan` (Caddy mit eigener CA) und `domain` (Let's Encrypt); wiederholbar ohne
  Verlust von Geheimnissen.
- **Vorgefertigte Images** `ghcr.io/katschko-it/rettungswache-wachbuch`,
  `-backup` und neu `-db` (PostgreSQL mit eingebautem Rollen-Init und
  `postgresql.conf`) für amd64 und arm64; kein Git-Checkout und keine
  Bind-Mounts mehr nötig. Lokaler Build über `compose.build.yml`.
- **`wachbuch`-CLI** im Installationsordner: `status`, `logs`, `backup`,
  `restore`, `update`, `setup-code`, `start`, `stop`, `uninstall`.
- Optionaler **Caddy-TLS-Proxy** im Compose-Profil `https`.
- **notify-worker** lag in keinem Netz mit der Datenbank und wirkte trotzdem
  gesund; jetzt im Netz `app-db`, gehärtet, mit Heartbeat-Healthcheck und
  Fehlercode nach wiederholten Datenbankfehlern.
- **PostgreSQL** startet auf 1–2-GB-Systemen: kleine Standardwerte
  (128MB/50/64MB), Tuning über `.env`, `shm_size` 256 MB.
- **Healthcheck** scheitert nicht mehr an einem eingeschränkten
  `ALLOWED_HOSTS` (Host `localhost`, Loopback immer erlaubt).
- **Backup**: Offsite-Ziel als Host-Ordner (`BACKUP_OFFSITE_DIR`), GnuPG im
  read-only Container (öffentlicher Schlüssel aus `BACKUP_GPG_KEY_DIR`), kein
  Klartext-Offsite ohne Schlüssel, keine Dump-Serien nach Fehlern oder Neustarts.
- `grant_database_access` legt fehlende Rollen (z. B. `rwsth_push` auf alten
  Volumes) an; Push-Rollen-Defaults einheitlich.
- `.env`-Werte, die bisher nicht ankamen, werden durchgereicht
  (`PUSH_ALLOWED_ENDPOINT_HOSTS`, `RATELIMIT_KEY_SALT`, `ERROR_EVENT_*`,
  `APP_VERSION`, `GUNICORN_*`); Gunicorn nutzt `config/gunicorn.py`.
- Doku: „In 5 Minuten installieren“ im README, `docs/DEPLOYMENT.md` neu
  (Setup-Assistent als einziger Erstadmin-Weg, korrigierte nginx-/Caddy-Beispiele,
  Traefik-/Helm-Beispiele mit nie veröffentlichtem Tag entfernt).
- CI startet alle Dienste mit `up --wait`, prüft Worker-Gesundheit, Backup und
  Restore-Probe, führt `install.sh` zweimal aus und prüft Skripte mit shellcheck.

Gesamtreview vom 24.10.2026 (Details: `docs/REVIEW-2026-10-24.md`).

- API: „zuletzt genutzt“ eines App-Tokens wird minutengenau gespeichert statt
  bei jeder Anfrage – ein Schreibzugriff weniger pro Lese-Anfrage.
- Rate-Limit: zwei gleichzeitige erste Anfragen im selben Zeitfenster
  (z. B. App lädt `me` und Übergaben parallel) endeten mit 500. Jetzt wird
  die Zeile der parallelen Anfrage nachgelesen und weitergezählt.
- Gunicorn hält Keep-alive-Verbindungen 20 s statt 2 s offen – länger als
  der Leerlauf-Timeout der App, sonst brach ein POST gelegentlich mit
  „Connection closed before full header was received“ ab.
- Kontoaktivierung im Browser repariert: Die Seite sendete
  `Referrer-Policy: no-referrer`, Browser schickten daraufhin `Origin: null`
  und die CSRF-Prüfung lehnte das Formular ab – neue Konten ließen sich nicht
  aktivieren. Jetzt `same-origin` (kein Referer an fremde Seiten).

- Sicherheit: `MFA_REQUIRED` wird jetzt durchgesetzt; das Dienstkonto
  „Wachenterminal“ kann keine Neuigkeiten mehr quittieren; Admins koppeln keine
  Handys für Personen mit Zwei-Faktor-Anmeldung; Terminal-Fehlversuche werden
  zuverlässig gezählt; Client-IP hinter dem Reverse-Proxy aus dem vom Proxy
  angehängten Eintrag (auch für die Anmeldesperre).
- API: Mängelliste fachlich sortiert (offen vor erledigt, dringend vor normal)
  und paginiert (`limit`, `offset`, `next`, `active=1`); Kalender liefert
  laufende Termine und die Beschreibung; Kaffeekasse liefert `scope`;
  Rate-Limits pro Person mit `Retry-After`; JSON ohne Objekt ergibt 400 statt 500.
- Web: Checklisten-Abschluss schaltet das Prüfintervall weiter; Anhänge an
  Mängeln mit denselben Grenzen wie in der App; unmögliche Datumswerte ergeben
  eine Fehlermeldung statt eines Serverfehlers.

Verkehrslage je Wache konfigurierbar statt fest auf Gütersloh/Steinhagen
verdrahtet (portiert aus Draft-PR #116). Autobahnen, Umkreis, Warngebiete
(BBK/NINA), kommunale Quellen und Koordinaten der Wache stehen in den
Einstellungen, Straßen, Umkreis und Warngebiete auch in der Ersteinrichtung.
Ohne Koordinaten keine Autobahnquelle, ohne Warngebiet oder Ort keine Warnungen;
Straßen werden auf `A2`/`B61`-Form geprüft (höchstens 6); der Cache-Schlüssel
enthält einen Konfigurations-Hash. Die Parser für Steinhagen und den Kreis
Gütersloh sind nur noch je Wache zuschaltbar (Standard aus). Bestehende Wachen
mit Verkehrslage behalten ihre bisherigen Werte (Migrationen 0055/0056); der
feste Ersatzstandort entfällt, fehlende Koordinaten müssen nachgetragen werden.

Abhängigkeiten und Basis-Images auf den Stand vom 24.10.2026 gebracht.

- Python-Pakete: Django 6.1.2, psycopg 3.3.6, cryptography 50.0.2,
  pywebpush 2.5.0, webauthn 3.0.1, certifi 2026.10.23, Ruff 0.17.2; alle
  Lockfiles mit Hashes per `uv pip compile` neu erzeugt.
- Images: Python 3.14.9 auf Debian 13 (`slim-trixie`), PostgreSQL 17.11,
  Redis 8.8.3. Das Backup-Image nutzt jetzt dieselbe PostgreSQL-Hauptversion
  (17) wie die Datenbank, damit Dumps mit `pg_restore` der Datenbank
  zurückspielbar sind. Die Datenbank bleibt bewusst auf Version 17; ein Sprung
  auf 18 braucht einen eigenen Upgrade-Weg für bestehende Volumes.
- GitHub Actions auf aktuelle Releases mit SHA-Pin, `setup-uv` und
  `setup-node` erstmals gepinnt, CodeQL-Upload auf v4; die CI testet mit
  Python 3.14 wie das ausgelieferte Image.
- Test `test_display_data_collects_urgent_tasks` hing an einem festen Datum und
  schlug ab dem 24.10.2026 fehl.

Ersteinrichtung für den Raspberry Pi überarbeitet.

- Der Touch-Bildschirm öffnet vor der Einrichtung direkt den Assistenten statt
  einer Textmeldung „nicht registriert“; ein nicht registriertes Gerät nach der
  Einrichtung zeigt eine Anleitung.
- Einrichtungscode statt „Bootstrap-Token“: `setup-pi.sh` erzeugt einen
  abtippbaren Code in Vierergruppen; Groß-/Kleinschreibung, Leerzeichen und
  Bindestriche werden bei der Prüfung ignoriert.
- Assistent mit optionalem Schritt *Wachenterminal*: Wachen-Code festlegen und
  dieses Gerät als Terminal einrichten (am Kiosk vorbelegt).
- Neue Abschlussseite mit den nächsten Schritten (Besatzung einladen, Terminal,
  Handys, Ausstattung, Einrichtungscode entfernen).
- Team → Wachenterminal: „Dieses Gerät als Terminal einrichten“ für den Browser,
  in dem man gerade angemeldet ist.
- Startseite und Anmeldung weisen auf eine ausstehende Ersteinrichtung hin.
- Klarere Texte ohne Fachjargon; der Benutzername `wachenterminal-…` ist für das
  Dienstkonto reserviert.
- Eigene Bildschirmtastatur für den Kiosk (QWERTZ, Umlaute, Ziffernblock für
  Zahlenfelder): erscheint nur beim Antippen eines Eingabefelds, nicht bei
  angeschlossener Tastatur oder Maus; nur am Kiosk und auf registrierten Terminals.
- Sperrbildschirm: WLAN-QR-Code („① WLAN verbinden“) neben dem App-QR, oben rechts
  (überdeckte auf 14″ die Karten); `setup-pi.sh` trägt SSID und Passwort ein.
- Kiosk-Zoom passend zur Bildschirmgröße (EDID, Ziel ≈ 110 CSS-Pixel pro Zoll;
  `KIOSK_SCALE` überschreibt).
- Neue Abhak-Liste für den ersten Pi-Aufbau (`docs/PI-ABNAHME.md`). Korrektur der
  Pi-Doku: Backups liegen im Docker-Volume `backups-data`, nicht in `backups/`;
  Befehl zum Kopieren auf einen USB-Stick ergänzt.
- Touch-Audit über 70 Seiten auf Handy, Tablet, 14″ und 22″: Modulzeilen und
  zweispaltige Formulare laufen auf dem Handy nicht mehr seitlich aus dem Bild;
  Felder, kleine Knöpfe, Sortierknöpfe, Sprachwahl, Kästchen-Zeilen und
  Tabellen-Links haben mindestens 44 px Trefferfläche; „Zurück“-Links sind Knöpfe.

## 0.24.0 - 2026-10-22

Review-, Debugging- und UX-Release nach dem Zwei-Repo-Review (R-025, Details in
`docs/REVIEW-2026-10-22.md`). Keine Produktionsfreigabe.

- Betrieb: Jede Seite lud bisher im Hintergrund die Display-Daten und hielt einen
  Livestream (Server-Thread) offen; entfernt.
- Datumsfelder in Bearbeitungsformularen erschienen leer und löschten beim
  Speichern HU-/STK-/UVV-Fristen; behoben.
- Sperr- und Exportzeiten werden in Ortszeit statt UTC angezeigt.
- Die Orga-Seite legt keine medizinischen Muster-SOPs mit Dosierungen und keine
  regional falschen Notrufnummern mehr an; der Fuhrpark erfindet keine Kennzeichen.
- Dienstanweisungen wurden als „quittiert“ angezeigt, obwohl sie es nicht waren.
- Fuhrpark: Fahrzeuge werden nach der Desinfektions-Einwirkzeit nicht mehr
  automatisch auf Status 1 gesetzt. Die Besatzung (Schichtübernahme der letzten
  24 h und die desinfizierende Person) wird benachrichtigt und gibt selbst frei.
  Neuer Dienst `notify-worker`, persönlicher Posteingang („Für dich“), Web-Push
  und App-Schnittstellen (`/api/v1/benachrichtigungen/`, `/api/v1/fahrzeuge/sperren/`,
  `/api/v1/push/geraete/`); natives Push-Relay vorbereitet (`docs/PUSH-RELAY.md`).
- Übersicht zeigt den Handlungsbedarf aller aktiven Fachmodule.
- Modulseiten nutzen ein einheitliches Komponentenvokabular (Kacheln, Tabellen,
  Hinweise, Buttons) und klare Beschreibungen.
- Neue öffentliche Startseite mit allen Modulen, Grundsätzen und Einstiegsschritten.
- Demo-Daten umfassen jetzt auch Fahrzeuge, Medizingeräte, Material und eine
  Dienstanweisung.
- Medizingeräte: Gescannte Selbsttest-Texte werden nicht mehr „ausgewertet“
  (ein „OK“ im Text galt als bestandene Kontrolle). Jeder Prüfpunkt wird von der
  prüfenden Person bestätigt. Eine bestandene Kontrolle hebt keine Sperre mehr
  auf; freigegeben wird nach Abschluss aller verknüpften Mängel durch
  Schichtleitung/Admin. Der Status im Medizinproduktebuch und unter „Geräte &
  Fahrzeuge“ ist identisch. Migration `0052_mpg_device_locks`.
- Wachenterminal: Touch-Bildschirm auf der Wache. Gesperrt läuft das
  Wachen-Display; Antippen öffnet einen runden Ziffernblock für den
  gemeinsamen vierstelligen Wachen-Code (nur an registrierten Terminals,
  stufenweise Sperre nach Fehlversuchen). Der Alltagsmodus zeigt Übergaben,
  Termine, Müllabfuhr, Wetter, Tages-, Wochen- und Monatsaufgaben und erreicht
  nur Alltagsbereiche; Einträge stehen unter dem Dienstkonto „Wachenterminal“.
  Sperren nach Inaktivität. Admins verbinden Handys der Besatzung per
  Einmal-QR mit dem persönlichen Konto (`/api/v1/token/kopplung/`). Aus, bis
  `TERMINAL_ENABLED=true`. Migration `0053_wachenterminal`.
- Sperrbildschirm im iOS-Stil: große Uhr, Glas-Karten (Wetter, Übergaben,
  Aufgaben, Termine, Müll) und Fahrzeug-Statuszeile; täglich wechselndes,
  leicht unscharfes Rettungsdienst-Foto aus 36 frei lizenzierten Bildern
  (CC0/CC BY/CC BY-SA, Wikimedia Commons; `docs/BILDNACHWEISE.md`,
  `scripts/build_lockscreen_backgrounds.py`).
- Raspberry Pi 4 als Wachen-Server: `deploy/pi/` (eigenes WLAN, lokales
  Zertifikat mit Fingerabdruck im Verbindungs-QR, TLS-Proxy, Speichergrenzen,
  Kiosk-Browser). arm64-Image jetzt mit QEMU gebaut; fehlende arm64-Hashes
  für `multidict` ergänzt. Anleitung `docs/PI-WACHENTERMINAL.md`.

- Fachmodule funktionieren unter der eigenen CSP: Modals, Scanner, Live-Suche,
  Filter, Druck und Löschrückfragen laufen über `core/static/core/ui.js`;
  Layout liegt in `core/static/core/modules.css`. Die Reihenfolge der
  Navigationsleiste greift jetzt auch im Browser.
- Scanner öffnen nur Adressen derselben Origin; Kamera nur auf den
  Scanner-Seiten erlaubt.
- Wachen-Display: Livestream endet nach fünf Minuten oder bei Widerruf.
- Fahrzeug-Auto-Freigabe nach Einwirkzeit atomar und im Audit-Log.
- Geocoding fällt bei Netzausfall sofort auf Standardkoordinaten zurück.
- API: Fehlercodes `conflict`, `payload_too_large`,
  `unsupported_media_type`; Token-Widerruf auch ohne aktive Mitgliedschaft;
  PDF-Anhänge für Mängel.
- „Mehr“: deaktivierte Module erscheinen nicht mehr (auch nicht im Quelltext),
  Texte ohne Einsatz-/Leitstellen-Versprechen.
- Englischer Katalog vollständig; zerlegte Sätze als `blocktranslate`.
- Tests laufen ohne externe Netzverbindungen (`core/test_runner.py`).
- Client-Spiegel `clients/wachbuch-mobile/` auf den aktuellen Client-Stand
  gebracht.

## 0.23.0 - 2026-10-22

Großes Modul- und Automatisierungs-Release für den Rettungsdienstbetrieb. Neue Fachmodule (Fuhrpark, Lager, MPG, Organisation, Wachen-Display), intelligente Daten-Automatisierung und komplett überarbeitetes „Mehr“-Menü. Keine Produktionsfreigabe.

- **Rettungsdienst-Fachmodule**:
  - **🚑 Fuhrpark & Hygiene**: Mobiles Fahrzeug-Cockpit mit taktischem BOS-Status (1–6), Telemetrie (Kraftstoff %, AdBlue %, O₂-Druck in bar), Express-Schichtübernahme (3 Min.), VAH-Wischdesinfektion, Mängeleskalation in Werkstattstatus sowie Fristenüberwachung (HU § 29 StVZO, UVV DGUV 70, 10g-Tragentisch nach DIN EN 1789).
  - **📦 Lager & Material (FEFO-Apotheke)**: Chargenverfolgung (Lot, PZN, GTIN), Verfallsüberwachung nach First-Expired-First-Out, dynamische Kühlketten-Regel (2–8 °C mit Out-of-Fridge Timer, z. B. 12 Wochen für Rocuronium) und sofortige Quarantäne gesperrter Chargen bei BfArM-Rückrufen.
  - **🩺 MPG & Medizingeräte**: Digitales Medizinproduktebuch nach § 13 MPBetreibV mit Risikoklassen (I bis III), automatischer STK/MTK-Fristenampel (Anlage 1 & 2), 1-Tap Funktionskontrollen, revisionssicheren Wartungsnachweisen und digitaler § 10 MPBetreibV Einweisungsmatrix (inkl. Gruppenschulungen).
  - **🏢 Organisation & Desk**: Revisionssichere Dienstanweisungen, Hygienepläne und medizinische SOPs mit Versionskontrolle (`vX.Y`), SHA-256 Integritätsprüfung und persönlicher Mitarbeiter-Lesequittierung sowie Notfall-Kurzwahlliste.
  - **🖥️ Wachen-Display**: Vollbild-Dashboard für Monitore/TV in Bereitschaftsraum und Fahrzeughalle mit Live-Uhrzeit, Wetter, aktuellen Terminen, BOS-Fahrzeugstatus, MPG-Warnungen und konfigurierbarem Live-Ticker.
- **Intelligente Software-Automatisierung**:
  - **Auto-Desinfektionsfreigabe**: Entsperrt Fahrzeuge nach Ablauf der VAH-Einwirkzeit vollautomatisch und setzt sie ohne manuellen Klick auf Status 1 (Frei Wache).
  - **Automatischer Nachbestellschein & Wachbuch-Task**: Erkennt Unterschreitungen des Mindestbestands, berechnet die Differenz zum Sollbestand, generiert einen Apotheken-Bestellschein (CSV) und legt auf Knopfdruck eine synchronisierte Tagesaufgabe im Wachbuch an.
  - **1-Scan Express-Umlagerung**: Bucht Material aus dem Zentrallager per Scan direkt auf ein Zielfahrzeug um; aktualisiert bei kühlpflichtigen Medikamenten automatisch das Out-of-Fridge Datum und das berechnete Verfallsdatum.
  - **QR-Selbsttest-Ingest (corpuls3 & Weinmann MEDUMAT)**: Liest den Prüfcode vom Gerätedisplay ein, prüft Baugruppen und Defibrillationsenergie (200 J) und dokumentiert die Funktionskontrolle ohne Formularausfüllen.
- **Wachenzentrale & Redesign des „Mehr“-Menüs**:
  - Das Menü `/mehr/` wurde von einer unstrukturierten Liste in eine moderne, responsive 4-Kategorien-Wachenzentrale mit Card-Grids umgebaut:
    1. *🚑 Einsatz & Rettungsdienst-Fachmodule*
    2. *📋 Wachbetrieb & Alltagsorganisation*
    3. *📢 Kommunikation & Wissen*
    4. *⚙️ Wachenverwaltung & Sicherheit*
  - Schnelle Live-Suche mit Client-Filterung zur sofortigen Auffindbarkeit aller 28 Module und Funktionen.
  - Kennzeichnung von Modulen mit Status-Badges („In Leiste“).
- **Einheiten-Konsistenz & Robustheit**:
  - Konsistente Ausrichtung aller physikalischen Maßeinheiten (`km`, `%`, `bar`, `Min.`, `Joule`, `mbar/hPa`, `°C`, `mm`, `d`, `PZN`, `GTIN`).
  - Crash-resistenter Kontext-Prozessor `current_membership` bei fehlerhaften Host-Headern.
- **Tests**: Über 49 Modultests für Navigation, Fuhrpark, Lager, MPG, Organisation und Dashboards erfolgreich validiert.

## 0.22.0 - 2026-10-22

Pilotstand mit bundesweiten Feiertagen, Wettermodul in den Einstellungen und bereinigter Navigationsleiste. Keine Produktionsfreigabe.

- Navigation: Monitor-Button aus der Kopfleiste entfernt; Wachen-Display bleibt unter „Mehr“ und über Display-Tokens erreichbar.
- Feiertage: Gesetzliche Feiertage für alle 16 deutschen Bundesländer im Wachenkalender und ICS-Export wählbar (Baden-Württemberg, Bayern, Berlin, Brandenburg, Bremen, Hamburg, Hessen, Mecklenburg-Vorpommern, Niedersachsen, Nordrhein-Westfalen, Rheinland-Pfalz, Saarland, Sachsen, Sachsen-Anhalt, Schleswig-Holstein, Thüringen).
- Wetter: Modul „Wettervorhersage aktiviert“ in den Wacheneinstellungen ergänzt; Adresse (Straße, PLZ, Ort) wird hinterlegt und per Open-Meteo geocodiert.
- Tests: Neue Testsuite für Feiertage aller Bundesländer, Navigation und Wetter-Konfiguration (core.test_settings_holidays_weather).

## 0.21.0 - 2026-10-20

Pilotstand mit Verkehrslage auf dem Wachen-Display. Keine Produktionsfreigabe.

- Verkehrslage: Das Display zeigt Baustellen und Sperrungen rund um die Wache
  in einer eigenen Leiste – mit Quelle, Abschnitt, Zeitraum von Anfang bis Ende
  und Entfernung in Kilometern. Vollsperrungen tragen ein rotes Kennzeichen,
  Einschränkungen eine orange Kante.
- Quellen ohne Schlüssel: Autobahn GmbH (A2/A33 im Umkreis), Gemeinde
  Steinhagen (Straßenbau im Ortsgebiet), Kreis Gütersloh (Bauabschnitte an
  Kreisstraßen) und die Bevölkerungswarnungen des BBK.
- Zeiträume werden aus dem Fließtext gelesen, weil die Quellen keine
  strukturierten Datumsfelder liefern; Jahreswechsel und Tagesüberlauf sind
  berücksichtigt.
- Fällt eine Quelle aus, zeigt die Anzeige die übrigen Quellen. Es werden keine
  Ersatzdaten erfunden. Ergebnisse werden zehn Minuten zwischengespeichert.
- Einschaltbar über die Wachen-Einstellungen (Verkehrslage).
- Tests: 22 neue Prüfungen für Parser, Sperrerkennung, Radiusfilter,
  Quellenausfall und Zwischenspeicher (Gesamt 790).

## 0.20.0 - 2026-10-20

Pilotstand mit Wachen-Display für Monitor und Fernseher. Keine
Produktionsfreigabe.

- Wachen-Display: Vollbildansicht mit Uhrzeit, Datum, Wachenname, heutigen
  Terminen, Tagesaufgaben mit Fortschritt, Wetter, Geburtstagen und der Zahl
  dringender Übergaben. Auf einen Blick lesbar aus mehreren Metern Entfernung.
- Display-Start über ein Monitor-Symbol in der Kopfleiste; Esc beendet die
  Anzeige, ein Knopf startet das echte Vollbild. Der Bildschirm bleibt über die
  Wake-Lock-Schnittstelle aktiv, solange der Browser das zulässt.
- Anzeigelinks: In den Einstellungen lassen sich benannte Display-Token
  erzeugen und jederzeit widerrufen. Gespeichert wird nur ein SHA-256-Hash, der
  Klartextlink erscheint genau einmal. Der Zugang ist rein lesend und liefert
  ausschließlich aggregierte Daten ohne Personendetails aus Übergaben.
- Hintergründe: achtzehn ruhige Full-HD-Motive in unterschiedlichen Farbtönen,
  auf gleichmäßige Helligkeit kalibriert und im Wechsel alle fünf Minuten.
- Sprache: Das Display folgt der eingestellten Sprache (Deutsch/Englisch).
- Tests: Wetterdaten und die Sichtbarkeit der Tagesaufgaben werden
  zeitunabhängig geprüft; die Wettertests hingen zuvor an festen Kalenderdaten.

Ausdrücklich nicht enthalten: schreibfähiger Offlinebetrieb ohne Server,
vollständige Übersetzung von Datenbank-Altbeständen sowie reale Warenbetriebs-,
TLS- und Geräteabnahme.

## 0.19.0 - 2026-10-19

Pilotstand mit Anhängen, Neuigkeiten und konfigurierbarer Navigation. Keine
Produktionsfreigabe.

- Anhänge: Übergaben, Fehlermeldungen, Pinnwand und Neuigkeiten nehmen Bilder
  (JPEG/PNG/WebP) und PDF bis 5 MiB auf; Dateien bleiben unverändert,
  wachengebunden und unveränderlich abgelegt.
- Neuigkeiten: eigener Bereich mit Anhang, persönlicher Quittung je Person und
  automatischer Archivierung, sobald alle aktiven Personen gelesen haben.
- Wachenchat: Einladungslink zur Signal-Gruppe samt QR-Code, je Aufruf neu
  erzeugt; die App speichert keine Chatnachrichten.
- Darstellung: eine einzige sortierbare Liste aller Bereiche. Ein Häkchen holt
  einen Bereich in die obere Leiste, ohne Häkchen bleibt er unter „Mehr“ – in
  derselben Reihenfolge. Übersicht, Übergaben, Mehr und Hilfe sind fest.
- Kopfzeile und Marke: Wachwerk-Logo, Wachenname mittig, Sprachwahl in den
  Kontoeinstellungen.
- Installationshinweis erscheint nur bei Bedarf und lässt sich dauerhaft
  schließen.
- Kalender: farbige Balken liegen außerhalb des Datumsfelds, Agenda-Zeilen
  brechen bei schmalen Anzeigen sauber um.
- Wiederholte Vorlagenaufgaben erzeugen wieder die vorgesehene Anzahl je Tag.

Ausdrücklich nicht enthalten: schreibfähiger Offlinebetrieb ohne Server,
vollständige Übersetzung von Datenbank-Altbeständen sowie reale Warenbetriebs-,
TLS- und Geräteabnahme.

## 0.18.0 - 2026-10-19

Pilotstand für lokalen Betrieb und Praxistest. Keine Produktionsfreigabe.

- Hilfe & System: lokale, offline mitgelieferte Produkthilfe mit Suche (de/en)
  und rollenbeschränkte Systemseite mit Version, Datenbankstatus und Cache-Hinweisen.
- Wachen-Wiki mit unveränderlichen Revisionen, Konfliktschutz und rollenbasierter
  Bearbeitung; gleichzeitige Titel-Kollisionen und fehlende Revisionsangaben
  werden kontrolliert als Konflikt beantwortet.
- Diagnose und Supportexport: bereinigte Fehlerereignisse (Zeit, Korrelations-ID,
  stabiler Routenname, Kategorie, Status, Version) ohne URLs, Abfrageparameter,
  Exception-Texte oder Zugangsdaten; einheitliche Aufbewahrungsgrenze.
- Zweisprachigkeit über Templates, Fachmodule, JavaScript und sichtbare
  Python-Texte; Sprachumschaltung ohne Änderung der Adressen.
- Englische Projektseite neben der deutschen Fassung; Pages liefert beide aus.

Ausdrücklich nicht enthalten: schreibfähiger Offlinebetrieb ohne Server,
vollständige Übersetzung von Datenbank-Altbeständen und Modell-Labels, reale
Warenbetriebs-, TLS- und Geräteabnahme. Details: docs/RELEASE-0.18.0.md

## 0.17.0 - 2026-10-19

Zwischenrelease für Entwicklung und Präsentation, keine Produktionsfreigabe.

- Einrichtungsassistent mit Wachendaten, persönlichen Konten und optionalem Fünf-Tage-Wetter.
- Wiederholbarer QR-Login mit Gerätebestätigung, MFA-Anforderungen und Schutz gegen Wiederverwendung.
- Lokaler Betrieb bei WAN-Ausfall, wenn Server und LAN/WLAN erreichbar bleiben; keine Client-Outbox.
- Deutsche Textkorrekturen und de/en-Sprachfundament für Anmeldung, Einrichtung und Meldungen; Fachmodule noch nicht vollständig übersetzt.
- Token-Redaktion in Accesslogs und zusätzliche Funktions-, Berechtigungs- und Offline-Regressionstests.
- Statische Projektwebseite mit lokalen Assets und ausschließlich synthetischen Bildschirmaufnahmen.
- Nicht Bestandteil: integriertes Hilfe-/Wiki-/Diagnosezentrum, vollständige Mehrsprachigkeit und reale Geräte-/Produktionsabnahme.

## 0.16.0 - 2026-08-20

- Öffentliche Vorführungsseite unter `/vorfuehrung/` in der Web-PWA (Folien,
  Original-Ambient nach Klick, CSP ohne Inline-Skript/-CSS). One-Click-Demo
  bleibt nur bei `DEMO_MODE`.

- Vorführ-Folien unter `docs/praesentation/` (Live-HTML plus optionales lokales MP4).
  Ambient-Musik ist original erzeugt, keine fremden Titel.

- Web folgt `prefers-contrast: more` mit derselben Schwarz/Weiß-Palette wie
  die Flutter-HighContrast-Themes.

- **R-024 CSP- und Registrierungs-Nachzügler** – Push-Konfiguration über
  `json_script`; CSP `connect-src` nur `'self'` plus `PUSH_ALLOWED_ENDPOINT_HOSTS`;
  Wunschwache bei der Selbstregistrierung Pflicht.

- **R-023 Review-Findings 2026-08-20** – Vibe-P0-P3-Commits von `main`
  zurückgenommen (Alpine-Digest, unauthentisierte Metriken, django-ratelimit).
  Registrierungen sind stationsgebunden; Audit speichert bei Zahlungsfeldern
  nur `changed`, keine Werte; Müllkalender-Hosts brauchen
  `FEED_ALLOWED_HOSTS`; `DELETE /api/v1/token/` widerruft das aktuelle
  App-Token.

- **R-022 Web-Design-Parität Client/BOS** – Web-PWA übernimmt die kanonischen
  Client-Tokens (Primary `#0D47A1`, Prioritätsfarben, 48px Touch-Ziele, ruhige
  Flächen mit Rand); lokale Source Sans 3 (OFL); Landing und Manifest auf
  öffentlicher-Dienst-Ästhetik; Doku in `docs/DESIGN-SYSTEM.md`
- **Sicherheitshärtung R-021** – `obtain_token` verweigert API-Tokens, wenn
  `MFA_REQUIRED=true` gilt und das Konto keine bestätigte MFA hat
  (Fehlercode `mfa_setup_required`); Push-Subscription-Endpoints werden vor dem
  Speichern gegen eine HTTPS-Host-Allowlist geprüft (`PUSH_ALLOWED_ENDPOINT_HOSTS`,
  SSRF-Schutz); IBAN-Kopie-Handler aus der Kaffeeseite in `app.js` verschoben,
  damit `script-src 'self'` die Funktion nicht mehr blockiert; MFA-Fehlercodes
  in der kanonischen Fehlertabelle registriert
- **Muellkalender-ICS-Fallback (Roadmap Schritt 3)** – optionale, stationsspezifische
  Felder `waste_calendar_url` + `waste_calendar_enabled`; neues `WasteCollection`-Modell
  speichert die aus der ICS-Quelle importierten Abfuhrtermine; Management-Befehl
  `sync_waste_calendar` importiert sie mit demselben Haertungsprofil wie die
  Feed-Sync (HTTPS-only, Port 443, keine Weiterleitungen, DNS-Pinning auf globale
  Adressen, 1-MB-Limit); Abfuhrtermine erscheinen im Kalender, Dashboard und ICS-Abo
  mit Kennzeichnung „Müll“; HTTP- und private-IP-Quellen werden abgewiesen
- Doku-Sync: Versionspaarung Server ↔ Client dokumentiert
- **Kaffeekasse: Zahlungsweg-Hinweise** – optionale Felder `paypal_me_url`,
  `wero_link`, `iban`, `bic`, `payment_note` in den Stationseinstellungen;
  Anzeige als Links (`target="_blank" rel="noopener"`), kopierbare IBAN und
  Datenschutzhinweis auf der Kaffeeseite; HTTPS-/IBAN-/BIC-Validierung
- Krypto-Schlüsselrotation: optionaler `CRYPTO_MASTER_KEY` (Hex, 32 Byte)
  entkoppelt die TOTP-Verschlüsselung von `SECRET_KEY`; neuer Management-Befehl
  `rotate_crypto_key` re-verschlüsselt alle TOTP-Secrets, `CRYPTO_PREVIOUS_MASTER_KEY`
  sichert das Migrationsfenster (#20)
- Fahrplan für Kaffeekasse-Zahlungshinweise (PayPal.me, Wero, IBAN) und
  Müllkalender Kreis Gütersloh in `docs/ROADMAP.md`

## 0.15.0 - 2026-08-02

- Demo-Modus mit Musterbefüllung (`DEMO_MODE=true`, `load_demo_data`)
- Demo-Konten, Banner, Landing-Hinweise; Doku `docs/DEMO.md`

## 0.14.2 - 2026-08-02

- Datenschutzseite nennt Rechtsgrundlage, reale Laufzeiten und HTTPS-Attribute
  der ausschließlich technisch notwendigen Session- und CSRF-Cookies
- Login verlinkt die Cookie-Information transparent, ohne irreführendes Opt-in

## 0.14.1 - 2026-08-02

- Review-Härtung API: Passwortwechsel widerruft App-Tokens; Scope-Checks auf `/me/` und `/uebersicht/`
- App-Tokens mit Default-Ablauf (90 Tage); Axes-Reset nach Token-Mint; API-404 als JSON
- Checklisten-Abschluss prüft Stationskonsistenz; Compose-Log-Rotation für web/worker/backup

## 0.14.0 - 2026-08-01

- API v1 vereinheitlicht: widerrufbare `wb_`-App-Tokens plus deutsche Alias-Pfade
  (`anmeldung/`, `status/`, `uebersicht/`, `uebergaben/`, `kalender/`, `kaffeekasse/`, `checklisten/`)
- Schreibende API: Übergaben anlegen/Status, Kalender, Kaffeekasse, Checklisten-Abschluss
- Checklisten-Modul (Admin-Schalter, HTML `/checklisten/`, append-only Completions, DB-REVOKE)
- Multi-Stage-Dockerfile und Compose-Log-Rotation; OpenAPI/Doku aktualisiert

## 0.13.0 - 2026-07-31

- Krypto-Profil an BSI TR-02102 angelehnt (`docs/CRYPTO-BSI.md`): AES-256-GCM, ECDH P-256, TLS 1.3
- Login-Passwörter bevorzugt **Argon2id**; TOTP-Geheimnisse AES-256-GCM at rest
- E2EE Private-Key-Umschlag: PBKDF2-SHA-256 mit 600 000 Iterationen (bestehende Umschläge weiter lesbar)

## 0.12.1 - 2026-07-31

- Server und Client-Repo aufeinander abgestimmt (`Wachbuch-Client` ↔ `clients/wachbuch-mobile/`)
- Pull-Skript `scripts/pull-mobile-client-repo.sh`; Publish mit klarer 403-Hilfe (GitHub-App)
- Client-Doku: Startflow Adresse/QR → Login, Versions-Paarung App 0.2.x / Server ≥ 0.12

## 0.12.0 - 2026-07-31

- Mobile-Startflow: nur Server-Adresse oder QR-Scan → Bestätigen → Login (User/Passwort)
- Play-Store-Vorbereitung (Material 3, Target API 36, Kamera nur QR, kein Cleartext in Release)
- Web-QR unter `/konto/api/` zum Scannen der Server-Adresse
- Doku an offizielle Google-Play-/Android-Richtlinien angelehnt (`docs/PLAY-STORE.md`)

## 0.11.0 - 2026-07-31

- Android-APK sideloadbar (FOSS, Package `de.wachbuch.mobile`, minSdk 24)
- Tablet-/Smartphone-Layout: NavigationRail bzw. Bottom-Nav, Übergaben-Grid
- Build-Skript `clients/wachbuch-mobile/scripts/build-apk.sh`, Install-Doku
- Client-CI baut Release-APK als Artifact

## 0.10.1 - 2026-07-31

- Client für separates Repo vorbereitet: `Wachbuch-Client` (Publish-Skript, CI, volle AGPL-LICENSE)
- Doku zum einmaligen Anlegen des zweiten GitHub-Repos und Spiegeln per Skript

## 0.10.0 - 2026-07-31

- AGPL Flutter-Client unter `clients/wachbuch-mobile/` (iOS/Android)
- Login per Server-URL + Passwort-Token oder App-Token; wachenspezifisch via `/me/`
- Client-Doku in `docs/CLIENT.md` inkl. Vorbilder (Paperless/Nextcloud)

## 0.9.0 - 2026-07-31

- API-Fundament `/api/v1/` für spätere Open-Source-iOS-/Android-Clients
- App-Tokens (Paperless/Nextcloud-Stil) unter `/konto/api/` und `POST /api/v1/token/`
- Discovery, OpenAPI, `me`, lesende Übergaben; Doku in `docs/API.md`

## 0.8.0 - 2026-07-31

- Ende-zu-Ende-Verschlüsselung für Wachenchat (Ciphertext auf dem Server)
- private 1:1-Chats nur für Teilnehmer; Master-Admin ohne Teilnahme sieht nichts
- interne verschlüsselte Post (`/post/`); nur Absender/Empfänger lesen Klartext
- Chat-Schlüssel unter `/konto/crypto/` (Passphrase-umschlossener Private Key)

## 0.7.0 - 2026-07-31

- Master-Admin legt Nutzer an und gibt Wachenzugaenge frei (`/team/anlegen/`)
- öffentliche Selbstregistrierung standardmaessig aus (optional per Env)
- persönlicher Bereich: Profilbild, Passwort, Zwei-Faktor, Link zum Wachenchat
- Wachenchat als kurze Kollegennachrichten mit Avatar/Initialen (Facebook light)
- Rolle `admin` heißt sichtbar **Master-Admin**

## 0.6.1 - 2026-07-31

- gesetzliche Feiertage NRW im fortlaufenden Wachenkalender und ICS-Feed
- Modulschalter `holidays_enabled` in den Stationseinstellungen

## 0.6.0 - 2026-07-31

- Selbstregistrierung mit Admin-Freigabe und Ablehnung
- persönlicher Kontbereich (`/konto/`) für Profil und Passwort
- stationsbezogener Wachenchat (ohne Uploads, moderierbar)
- Modulschalter `chat_enabled` in den Stationseinstellungen

## 0.5.0 - 2026-07-31

- Passkeys (WebAuthn) für Anmeldung und als zweiter Faktor neben TOTP
- Web-Push für dringende Übergaben (opt-in, VAPID)
- Stationsweiter ICS-Feed und widerrufbare Kalender-Abo-Links
- ASVS-L2-Abdeckungsmatrix und Permissions-Policy für WebAuthn
- MFA-Fehlversuche begrenzt; CSP `connect-src` für Push-Dienste

## 0.4.0 - 2026-07-31

- Austritt: Deaktivierung einer Mitgliedschaft zieht Geburtstags-Opt-in zurück
- Audit-Diffs für Rollen, Modulschalter und Übergabe-Status (ohne Freitexte)
- kontrollierte Übergabe-Korrektur mit neuer Revision (`/uebergaben/<id>/bearbeiten/`)
- Feed-Felder `first_imported_at` / `last_seen_at` und Null-sichere Sortierung
- Retention-Kommando `apply_retention` (`RETENTION_FEED_DAYS`, optional Audit)
- optionale TOTP-Zwei-Faktor-Anmeldung (`MFA_ENABLED` / `MFA_REQUIRED`)
- Skript und Ablauf zur Rotation der App-/Feed-DB-Passwörter
- Touchziele für Footer-, Sektions- und Kassen-Aktionslinks nachgezogen

## 0.3.0 - 2026-07-31

- Compliance-Doku zu DSGVO, TDDDG-Cookies, EU AI Act und NRW öffentlichem Dienst
- Datenschutz-/Cookie-Transparenzseite unter `/datenschutz/` ohne Tracking-Banner
- öffentliche Startseite unter `/` präsentiert das Projekt; Fachfunktionen erst nach Login
- Dashboard unter `/uebersicht/`; Logout und unauthentifizierte App-Routen führen zu Startseite bzw. Anmeldung
- sichtbare Produktmarke einheitlich `Wachbuch`; Header-Unterzeile zeigt den Stationsnamen
- sichtbare SemVer-Version in Footer, `/healthz/` und Image-Label
- dokumentierter Versions- und Update-/Rollback-Ablauf
- Tagesaufgaben-Modul nach Wandbogen: grün täglich, gelb Wochentag, blau zusätzlich
- Heute-Liste, Wochenbogen, Vorlagenverwaltung und Audit für Erledigungen
- installierbare PWA mit Manifest, Service Worker, Icons und Offline-Hinweis
- App-Shell mit Safe Areas, Installationshinweis, Dringend-Badge und Schnellzugriff
- ICS-Export für einzelne Wachentermine
- Design der Oberfläche für Standalone-Nutzung aufpoliert
- Tailscale-Header-Login und zugehörige Konfiguration vollständig entfernt
- Authentifizierung nur noch über lokale Django-Konten hinter Docker/Reverse-Proxy
- Docker-Image mit Labels, ausführbaren Startskripten und Healthcheck gestrafft
- Compose-Projektname und Image-Name vereinheitlicht; Stack-Dokumentation bereinigt
- Geburtstage speichern Tag/Monat nur noch bei aktivem Opt-in und prüfen echte Kalenderdaten
- Geburtstagsliste blendet inaktive Mitglieder aus
- erneute Teamfreigabe reaktiviert bestehende Mitgliedschaften statt in einen 500-Fehler zu laufen
- Kaffeekorrekturen sperren die Originalbuchung und fangen parallele Doppelkorrekturen ab
- Feedansicht zeigt nur aktivierte Quellen und benennt die Gütersloh-Datenlücke
- Migration setzt externe Meldungen nach dem Modul-Upgrade wieder auf Opt-in
- Audit-Dokument mit Funktionsüberblick und Folgeplan ergänzt

## Unreleased - Open-Source-Basis

- portable Docker-Konfiguration ohne servergebundene Hosts und Datenbank-URLs
- sichere, stationsbezogene Einstellungsseite für Name und optionale Module
- lokaler Login und reproduzierbarer Erstadmin-Workflow ergänzt
- Migrationen vom dauerhaften Webprozess getrennt
- Build-Kontext gegen Backups, Datenbanken und Bytecode abgesichert
- Adminzugriff auf fachliche und unveränderliche Datensätze eingeschränkt
- GitHub-CI, Beitrags- und Sicherheitsrichtlinie vorbereitet
- Lizenz auf GNU AGPL v3 umgestellt

## 2026-07-28 - UI 0.2.0

- Dashboard auf aktive Übergaben und die nächsten drei Termine reduziert
- globale Navigation auf Übersicht, Übergaben, Kalender und Mehr vereinfacht
- Schreibformulare auf eigene, lineare Seiten verschoben
- Übergaben fachlich nach Dringlichkeit sortiert und Archiv getrennt
- Feedansicht nach Meldungen und Verkehr getrennt sowie paginiert
- Kassenbuch und Audit als semantische responsive Tabellen umgesetzt
- mobile Navigation, 768-Pixel-Tablet-Reflow und 44-Pixel-Touchziele eingeführt
- offene Designquellen und zehn verbindliche UX-Regeln dokumentiert

## 2026-07-28 - Tailnet-Pilot 0.1.0

- Django/PostgreSQL-Projektbasis und eigenes Git-Repository angelegt
- Übergaben, Kalender, Geburtstage, Kaffeekasse, Teamrollen und Audit umgesetzt
- offizielle Guetersloh-/Bielefeld-Feeds und Bielefelder Verkehrsdaten integriert
- Tailscale-Identitaet, Loopback-Bindung und getrennte Docker-Netze eingerichtet
- eingeschränkte PostgreSQL-Rollen und Append-only-Rechte gesetzt
- tägliches lokales Backup, Restic-Offsite-Pfad und Restore-Test eingerichtet
- 21 automatisierte Tests, Deployment-Checks und Trivy-Scans bestanden
- Pilot ausschließlich im Tailnet bereitgestellt; öffentliche Domain bleibt offline
