# Datenschutz und Sicherheit

Ergänzende Compliance-Hinweise stehen in [`COMPLIANCE.md`](COMPLIANCE.md).
Dieses Dokument ist keine Rechtsberatung.

## Privacy by Design

- Keine Felder für Patienten-, Diagnose-, Einsatznummern- oder Alarmdaten.
- Übergabeformular mit sichtbarem Verbot solcher Inhalte.
- Geburtstage standardmaessig aus und jederzeit widerrufbar.
- Kaffeekasse als nachvollziehbares Ledger statt stiller Änderungen.
- Audit speichert Feldnamen und Ereignisse, nicht die fachlichen Freitexte.
  Zahlungsangaben (`iban`, `bic`, `payment_note`, Zahlungslinks) erscheinen im
  Audit nur als `changed`, ohne Werte.
- Keine Rankings und keine Leistungskennzahlen je Person; Lesestände von
  Neuigkeiten nur als Anzahl. Offen zur Entscheidung: Die Einweisungsmatrix
  (Gerätepass) zeigt allen Inhaltsrollen je Person eine Quote der Einweisungen.
  Alle Ausgaben mit Personenbezug stehen im Datenkatalog.
- Nur technisch notwendige oder ausdrücklich gewählte Cookies (Sitzung, CSRF,
  Sprache, Darstellung, weggelegter Hinweis zum zweiten Faktor; auf Terminal und Display je ein Gerätecookie,
  am Terminal dazu die Darstellungsgröße);
  vollständige Liste im Datenkatalog, Abschnitt „Daten auf Endgeräten“;
  Transparenz unter `/datenschutz/`.
- Bild-Anhänge ohne Metadaten (0.28): Jedes Bild an Übergaben (auch Fotos
  nachgetragener Papierbögen), Pinnwand, Neuigkeiten und Mängeln wird aus den
  Bildpunkten neu als JPEG geschrieben, ohne EXIF, GPS-Position, Kamera,
  Aufnahmezeit, XMP oder Kommentar (`core/attachments.py`). Lässt sich ein Bild
  nicht neu schreiben, wird es mit einer Meldung abgelehnt, nie im Original
  gespeichert. Ein Signal vor dem Speichern (`core/image_privacy.py`) schreibt
  auch Bilder aus anderen Codepfaden neu, wenn sie noch Metadaten tragen.
- Produkt ohne eingebettetes KI-System; kein Social Scoring über Auditdaten.
- Fahrzeugzustand mit fünf neutralen Zuständen (Einsatzbereit, Eingeschränkt,
  Desinfektion, Werkstatt, Außer Dienst), ohne Einsatzphasen und ohne
  FMS-Codes in Datenbank, Display-JSON, CSS-Klassen oder Formularwerten (0.27).
- Desinfektion nach Stufen, benannt nach Umfang oder Wirkbereich statt nach
  Erregern; Erregernamen lehnt das Modell als Stufennamen ab. Stufe,
  Einwirkzeit und Bemerkung eines Protokolls sehen bis zum Funktionsmodell
  (0.28) nur die durchführende Person, Schichtleitung und Admin; alle anderen
  sehen „Desinfektion“ mit Datum, Mittel und Person. Bekannter Restbezug: Die
  laufende Sperre („Desinfektion bis HH:MM“), ihre Dauer und die
  Benachrichtigung der Besatzung bleiben für den Betrieb sichtbar und lassen
  erkennen, dass eine Stufe mit Einwirkzeit gewählt wurde.
- Einzige Ausnahme von append-only: die einmalige Bereinigung der Altdaten
  nach Betreiberentscheid vom 30.10.2026 (`cleanup_legacy_data`, frühere
  Einsatzphasen im Audit, IP/Browser alter Lesebestätigungen, Bemerkungen aus
  der Zeit des Felds „Transportgrund“). Sie braucht Eigentümerrechte, schreibt
  je Wache einen Audit-Eintrag mit Zahl, Person und Zeit; Backups behalten den
  alten Stand bis zu ihrem Ablauf (docs/OPERATIONS.md).
- Druckansichten der Papier-Rückfallebene (`/papier/`): Leere Formulare und
  Fristenliste enthalten nur Konfiguration und Fristen, keine Namen und keine
  früheren Ergebnisse. Das Desinfektionsblatt liegt offen im Fahrzeug und hat
  nur Spalten für Datum, Beginn, Mittel, „Frei ab“ und Kürzel; Stufe,
  Einwirkzeit je Durchgang und Bemerkung fehlen (Entscheidung D2). Beginn und
  „Frei ab“ zeigen wie die Sperre in der App, wie lange das Fahrzeug gesperrt
  war (bewusst belassener Rückschluss). Das Telefonbuch enthält die Kontakte
  wie in der App, also auch Ansprechpersonen und Rufnummern. Kein Zugang für
  Auditoren und nicht am Wachenterminal. Ausdrucke bleiben intern im Ordner
  der Wache und, je ein Blatt Übernahme und Desinfektion, im Fahrzeug. Beim
  Neudruck werden nur leere Blätter vernichtet; ausgefüllte Blätter sind
  Nachweise und bleiben als Original bei der Wachleitung (Aufbewahrung offen,
  docs/OFFLINE-BETRIEB.md § 7).
- Nachtrag vom Papierbogen (0.28): Übergaben, Fahrzeugübernahmen,
  Desinfektionen und Funktionskontrollen tragen dann Ereigniszeit laut Bogen
  und Erfassungszeit und sind überall als Nachtrag gekennzeichnet. Nur mit
  persönlichem Konto, nicht am Wachenterminal (Formular, Ansicht und
  App-Schnittstelle). Das Audit nennt nur Häkchen und Ereigniszeit, keine
  Freitexte. Die Sichtbarkeit von Stufe, Einwirkzeit und Bemerkung einer
  Desinfektion bleibt wie in Entscheidung D2. Als Person steht bei einem
  Nachtrag, wer ihn erfasst („erfasst von“); das Kürzel laut Bogen bleibt nur
  auf dem Original. Ein Nachtrag schreibt deshalb niemandem eine fehlende
  Geräteeinweisung zu und zählt niemanden zur Besatzung eines Fahrzeugs.

## Anbindungen in der Oberfläche

- Unter Verwaltung → Anbindungen pflegen Admins SMTP-Zugang, weitere Empfänger für
  Störungsmeldungen und die Signal-Absendernummer (`core/integration_models.py`). Werte aus der
  `.env` haben Vorrang (`core/integrations.py`).
- Das SMTP-Passwort ist mit dem Schlüssel aus `core/crypto_at_rest.py` verschlüsselt, wird nie
  gerendert und von `rotate_crypto_key` mit umgeschlüsselt. Es liegt damit auch in Sicherungen,
  dort als Ciphertext; der Server kann es entschlüsseln.
- Als Server ist nur ein Hostname erlaubt (kein Schema, kein Pfad, keine IP-Adresse), als Port
  nur 25, 465, 587 und 2525. Die Test-E-Mail geht nur an die eigene Adresse, ist auf 5 je
  10 Minuten begrenzt und zeigt bei Fehlern nur die Fehlerklasse. Ein Admin kann darüber
  dennoch erkennen, ob ein benannter Server auf einem dieser Ports antwortet.
- Die Adresse des Signal-Dienstes und das Push-Relay bleiben in der `.env`: Eine frei
  eintragbare Adresse wäre ein Abfrageweg ins interne Netz, und der Push-Dienst arbeitet mit
  eigenem Schlüssel und eigenem Datenbankkonto.
- Änderungen und Tests stehen ohne Werte im Audit-Log (`integration.*`).

## Passwort zurücksetzen

Umsetzung: `core/password_reset.py` und `core/password_reset_views.py`, Prüfungen:
`core/test_password_reset.py`.

- **Anfrage:** Die Seite antwortet immer gleich und legt nur einen Auftrag an. Ob es ein
  Konto gibt, prüft erst der `notify-worker`; auch die Antwortzeit verrät nichts.
  Grenzen: 5 Anfragen in 15 Minuten je IP-Adresse, 3 E-Mails je Stunde und Adresse,
  höchstens 200 offene Aufträge.
- **Einmalpasswort:** 18 Zeichen aus 31 (rund 89 Bit) ohne verwechselbare Zeichen,
  30 Minuten gültig, einmal benutzbar. Gespeichert wird nur ein HMAC-SHA-256; bei
  dieser Zufallslänge bringt ein langsames Verfahren keinen Schutz. Eine neue Anfrage
  ersetzt das vorige.
- **Kein Aussperren:** Das bisherige Passwort gilt weiter, bis das Einmalpasswort nach
  vollständiger Anmeldung (mit zweitem Faktor, falls eingerichtet) eingelöst ist. Dann enden alle anderen
  Sitzungen, App-Tokens, offenen QR-Anmeldungen und Push-Anmeldungen, das Audit vermerkt den Vorgang ohne
  Werte, und eine E-Mail weist darauf hin.
- **Eigenes Passwort ist Pflicht:** Bis dahin sind nur Mein Konto und Abmelden
  erreichbar. Das Einmalpasswort muss dort nicht noch einmal eingegeben werden, aber nur
  in den ersten 30 Minuten nach der Anmeldung.
- **Push:** endet bei jedem Passwortwechsel auf allen Geräten, damit ein verlorenes Handy
  nichts mehr anzeigt. Das gilt auch für ein neues oder gesperrtes Passwort im Django-Admin
  und mit `manage.py changepassword`; dort enden zugleich alle App-Tokens. App und Browser melden sich nach der nächsten Anmeldung selbst wieder
  an, der Browser nur für das Konto, das Push dort eingeschaltet hat.
- **Zweiter Faktor:** freiwillig, aber empfohlen; der Betreiber kann ihn zur Pflicht machen.
  Ohne ihn genügt der Zugriff auf das Postfach, um das Konto zu übernehmen. Ein
  eingerichteter zweiter Faktor wird beim Zurücksetzen nie entfernt oder übersprungen. Konten mit
  Verwaltungsrechten (Master-Admin, Django-Admin) bekommen ein Einmalpasswort nur, wenn
  ein zweiter Faktor eingerichtet ist; sonst reichte der Zugriff auf ein Postfach für die
  ganze Wache.
- **Mehrere Konten mit derselben Adresse:** Es geht kein Einmalpasswort hinaus, nur ein
  Hinweis, weil ein gemeinsames Postfach nicht belegt, wer liest. Der Master-Admin hilft.
  Wer die Adresse einer anderen Person bei sich einträgt, kann damit deren
  Zurücksetzen per E-Mail verhindern, aber kein Einmalpasswort bekommen.
- **Nicht möglich** für das Wachenterminal, Demo-Konten, deaktivierte und noch nicht
  aktivierte Konten. Die App-Anmeldung (`/api/v1/token/`) nimmt keine Einmalpasswörter an.
- **Master-Admin:** löst im Teambereich dieselbe E-Mail aus. Nur wenn das nicht geht (kein
  Versand, keine oder eine mehrfach vergebene Adresse), sieht er das Einmalpasswort einmal
  und gibt es persönlich weiter. Nicht für sich selbst, nicht für Server-Verwaltung, nur in
  der eigenen Wache, mit frischer Anmeldung und Audit.
  Auch den zweiten Faktor der Server-Verwaltung setzt ein Master-Admin nicht zurück.
- **E-Mail-Adresse ändern** verlangt das aktuelle Passwort; die bisherige Adresse bekommt
  einen Hinweis. Offene Einmalpasswörter verfallen bei jeder Änderung von Passwort oder
  Adresse, auch im Django-Admin und mit `manage.py changepassword`.
- **Hinweis-E-Mails:** höchstens 5 je Tag, Konto, Adresse und Art. So verbraucht niemand
  mit einem anderen Konto die Hinweise einer fremden Person.
- **Chat-Schlüssel** haben eine eigene Passphrase. Zurücksetzen entsperrt und löscht sie nicht.

## Nachweise

- Verzeichnis aller Nachweis-Tabellen in `core/evidence.py`; jeder ihrer
  Fremdschlüssel ist `PROTECT`, nie `CASCADE` oder `SET_NULL`. Ein Negativtest
  löscht jedes Objekt, auf das ein Nachweis zeigt (`core/test_evidence_protection.py`).
- Fahrzeuge und Medizingeräte werden außer Betrieb genommen, Dienstanweisungen
  außer Kraft gesetzt – mit Audit-Eintrag, ohne Freitext. Danach nehmen sie
  keine neuen Nachweise an. Desinfektionsmittel werden im Django-Admin aus dem
  Gebrauch genommen (Admin-Protokoll) und nicht mehr angeboten.
- Prüfungen, Funktionskontrollen und Versionen von Dienstanweisungen sind
  append-only; für Prüfungen und Funktionskontrollen entzieht die Datenbank der
  App-Rolle zusätzlich `UPDATE` und `DELETE`.
- Folge für Löschanfragen: Ein Konto mit Nachweisen wird deaktiviert, nicht
  gelöscht; die Pseudonymisierung ausgeschiedener Personen regelt das
  Löschkonzept.

## Vor einem betrieblichen Pilotbetrieb klären

- verantwortliche Stelle und anwendbares Recht: DSG NRW/LPVG,
  BDSG/BetrVG oder kirchliches Datenschutzrecht
- konkrete Rechtsgrundlage je Modul und Verzeichnis der Verarbeitungstätigkeiten
- DSFA-Schwellenwertpruefung, gegebenenfalls vollständige DSFA
- Beteiligung und Freigabe durch Datenschutz, Informationssicherheit und
  Betriebs-/Personalrat beziehungsweise Mitarbeitervertretung
- abgestimmte Rollen, Löschfristen, Korrekturverfahren und Auswertungsverbote
- Betroffeneninformationen und Verfahren für Auskunft, Berichtigung, Löschung
  sowie Datenschutzverletzungen
- Cookie-/TDDDG- und AI-Act-Dokumentation an die konkrete Stelle anpassen

Unterlagen dafür:

- [`DATENKATALOG.md`](DATENKATALOG.md): Module, Felder, Rollen, Zugriffswege,
  Auswertungen mit Personenbezug und technische Fristen; für eine Wache mit
  `python manage.py data_catalog --station auto`
- [`DATENFLUESSE.md`](DATENFLUESSE.md): alle Datenflüsse an Dritte mit Schalter
  und Empfehlung für den Pilot
- [`MITBESTIMMUNG-VORLAGE.md`](MITBESTIMMUNG-VORLAGE.md): Bausteine für die
  Vereinbarung mit Betriebsrat, Personalrat oder Mitarbeitervertretung
- [`LOESCHKONZEPT.md`](LOESCHKONZEPT.md), Abschnitt „Vorschlag für den Pilot“:
  Fristen für die Daten des Pilots (Entscheidung #4)

## Technische Baseline

- TLS durch einen kontrollierten Reverse-Proxy vor dem Docker-Port
- lokaler HTTP-Zugriff nur über Loopback; sichere Cookies bei jedem TLS-Betrieb
- persönliche lokale Konten, Login-Drosselung und keine gemeinsam genutzten Zugänge
- optionales Profilbild nur als kleines JPEG in der Datenbank (kein allgemeiner Upload)
- CSV-Stammdatenimport nur für Master-Admins: Datei höchstens 1 MB, nur im
  Arbeitsspeicher gelesen und nie gespeichert (auch nicht in Sitzung oder
  Backups; Zwischenpuffer des Proxys werden nach der Anfrage verworfen),
  Trockenlauf in einer zurückgerollten Transaktion, Import in einer
  Transaktion (alles oder nichts), signierte Vorschau (Wache, Person, Art,
  SHA-256; 1 h); im Audit nur Anzahl und SHA-256; Werte mit `= + - @` am Anfang
  werden abgelehnt; kein allgemeiner Upload
  ([`STAMMDATEN-IMPORT.md`](STAMMDATEN-IMPORT.md))
- Chat, Privat und Post werden clientseitig mit **AES-256-GCM** + ECDH P-256
  verschlüsselt gespeichert; Datenbank und Backups enthalten Ciphertext
- Wachenchat, Gruppen und Einzelchats im Web (`core/chat_views.py`,
  `core/chat_service.py`): dieselben Rechte wie in der App. Eine Gruppe sehen nur
  Mitglieder, sonst `404`, auch für Master-Admins; Mitglieder ändert, wer die
  Gruppe angelegt hat, oder ein Master-Admin, der Mitglied ist; verlassen kann
  sie jede andere Person selbst. Gruppenname und Mitgliederliste sind nicht
  verschlüsselt. Entschlüsselter Text steht nur in der offenen Seite: Sperren,
  Abmelden, entzogener Zugriff und Verlassen der Seite leeren ihn; Chat und Post
  tragen `no-store` und liegen nicht im Cache des Service Workers. Solange die Seite
  sichtbar und entsperrt ist, fragt sie alle 3 Sekunden nur den Stand ab und lädt den
  Verlauf bei einer Änderung nach; am Wachenterminal verlängert das die Sitzung nicht.
  Nicht zugestellte Nachrichten stehen nur in der offenen Seite und gehen beim
  Neuladen verloren. Die Chatliste zeigt den Anfang der letzten Nachricht nur, wenn
  der Schlüssel in diesem Fenster entsperrt ist
- Stand, Übersicht, Löschen, Melden und Sperren (`core/chat_threads.py`,
  [`adr/0005-chat-schneller-und-bequemer.md`](adr/0005-chat-schneller-und-bequemer.md)):
  Lesestände und Sperren sieht nur die Person selbst; es gibt keine Lesebestätigung und
  keinen Eintrag im Audit. Einzige Ausnahme von der Verschlüsselung ist eine Meldung: Wer
  sie abschickt, schickt den Wortlaut lesbar mit. Ihn lesen Master-Admins der Wache unter
  `/verwaltung/chat-meldungen/`, als unbewiesen gekennzeichnet; das Audit nennt nur das
  Ereignis. Datenbank und Backups enthalten ihn bis zur Löschung
- Betreiber und Admins können Chat und Post aus Datenbank und Backups nicht lesen,
  auch nicht nach dem Zurücksetzen eines Anmelde-Passworts. Das hängt an der
  Passphrase: Sie muss stark sein und darf nicht das Anmelde-Passwort sein, denn das
  sieht der Server bei der Anmeldung. Sichtbar bleiben Absender, Empfänger, Zeit,
  Gruppennamen und Größe
- Die Passphrase des Chats streckt Argon2id
  ([`adr/0006-argon2id-fuer-die-chat-passphrase.md`](adr/0006-argon2id-fuer-die-chat-passphrase.md)).
  Alte PBKDF2-Umschläge stellt das Gerät beim Entsperren still um, einmalig und nur um
  denselben Schlüssel. Weil dafür die laufende Anmeldung reicht, könnte jemand mit einer
  gestohlenen Sitzung oder einem App-Token einen noch nicht umgestellten Umschlag einmal
  unbrauchbar machen. Lesen kann er damit nichts; das Audit nennt den Vorgang, und den
  alten Umschlag enthält die letzte Sicherung
- Das Web bekommt seinen Programmcode vom Server; wer ihn verändert, kann dort
  mitlesen. Für Vertrauliches ist die installierte App der stärkere Weg. Geänderte
  Schlüssel halten Web und App bis zur Entscheidung des Nutzers an; Grenzen und
  Altbestand: [`adr/0004-schluesselvertrauen-im-chat.md`](adr/0004-schluesselvertrauen-im-chat.md)
- Bilder und kurze Videos im Chat (je Wache einschaltbar, Standard aus): der
  Server speichert nur einen verschlüsselten Block bis 8 MiB, prüft Person,
  Unterhaltung, Größe, Frist und Speicher der Wache, kennt aber weder Art noch
  Inhalt und kann deshalb nicht auf Schadcode oder verbotene Fotos prüfen;
  `housekeeping` löscht nach `CHAT_MEDIA_RETENTION_DAYS`
  ([`adr/0003-chat-medien-und-push.md`](adr/0003-chat-medien-und-push.md))
- Push bei neuer Chatnachricht nennt weder Absender noch Inhalt; Push-Dienste
  erfahren, dass und wann ein Gerät eine Meldung bekommt
- der ausgelieferte Webclient und der Anwendungsserver bleiben bei der Web-PWA
  Teil des Vertrauensmodells; ein aktiv kompromittierter Server ist ohne
  unabhängige Schlüsselverifikation nicht durch das heutige Modell abgedeckt
- Anmelde-Passwörter mit **Argon2id**; TOTP-Geheimnisse AES-256-GCM at rest
- Änderungen am zweiten Faktor (abschalten, Passkey hinzufügen oder entfernen)
  nur mit einer höchstens 15 Minuten alten Anmeldung; ein bestätigter
  TOTP-Faktor wird nie überschrieben; TOTP-Codes beim Login gelten einmal und
  sind je Konto auf 10 Versuche in 15 Minuten begrenzt
- „Passwort vergessen?“ ([Regeln](#passwort-zurücksetzen)): Einmalpasswort statt
  Anmeldelink, das alte Passwort gilt bis zur Benutzung weiter, der zweite Faktor
  bleibt nötig
- Krypto-Zuordnung und Bedrohungsmodell: [`CRYPTO-BSI.md`](CRYPTO-BSI.md)
- sichere Session-Cookies, CSRF-Schutz, CSP (`connect-src` nur `'self'` und
  Hosts aus `PUSH_ALLOWED_ENDPOINT_HOSTS`; `blob:` für Bilder und Videos nur auf
  den Chat-Seiten einer Wache mit eingeschalteten Medien) und restriktive Browser-Header
- serverseitige Objekt- und Rollenprüfung
- optionale Verkehrslage je Wache (Standard aus): der Server fragt nur fest
  eingetragene HTTPS-Hosts auf Port 443 ab (Autobahn GmbH, BBK/NINA und – nur
  wenn die Wache sie zuschaltet – Gemeinde Steinhagen und Kreis Gütersloh),
  ohne Weiterleitungen, mit Größen- und Zeitlimit; Straßenkennungen sind auf
  `^[AB]\d{1,3}$` begrenzt. Übermittelt wird nur die Serveranfrage, keine
  Personen- oder Wachendaten; Koordinaten und Warngebiete bleiben auf dem Server.
- separate Datenbank ohne veröffentlichten Port
- Host-Überwachung (`wachwerk-health`) meldet über eine Statusdatei, die nur
  `web` und `notify-worker` lesend einbinden: nur Codes, Zeiten und Zahlen
  (keine Texte, Hostnamen, Pfade oder Geheimnisse), streng geprüft, nie
  Auslöser einer Aktion. Anzeige und Meldungen nur an Master-Admins echter
  Wachen, nicht in der Demo, am Terminal oder auf dem Display; `/healthz/`
  bleibt öffentlich und unverändert. Die Meldungen enthalten keine Inhalte der
  Wache, nur den technischen Zustand des Servers. E-Mail, Signal und
  `PING_URL` sind Datenflüsse an Dritte und nur aktiv, wenn eingerichtet
  ([`BETRIEB-PI-LAN.md`](BETRIEB-PI-LAN.md)).
- Abhängigkeits-, Container- und Anwendungsscan vor Go-live
- Versionskennung in Footer und `/healthz/`
- Sicherheitsabnahme gegen OWASP ASVS 5.0 Level 2 als Ziel; interne Matrix in
  [`ASVS-L2.md`](ASVS-L2.md)

Ein privates Netz ersetzt weder das Rollenmodell noch eine organisatorische
Freigabe. Offene technische und betriebliche Maßnahmen stehen in
[`REMEDIATION-ROADMAP-2026-08.md`](REMEDIATION-ROADMAP-2026-08.md).
