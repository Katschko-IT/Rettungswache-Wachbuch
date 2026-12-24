# Demo-Modus mit Musterdaten

Stand: 24. Dezember 2026 (Server 0.29.0).

Für lokale Tests und Vorführungen kann Wachbuch mit fiktiven Musterdaten
gestartet werden. **Nicht für Produktivsysteme.**

## Einschalten

In `.env`:

```bash
DEMO_MODE=true
DEMO_PASSWORD=Demo-Passwort-12345
MFA_ENABLED=false
MFA_REQUIRED=false
DEFAULT_STATION_NAME=Demo-Wache Musterstadt
```

Dann:

```bash
docker compose up --build -d
# migrate führt automatisch load_demo_data aus, wenn DEMO_MODE=true
```

Oder manuell:

```bash
docker compose exec web python manage.py load_demo_data
# Neu befüllen löscht auch append-only Musterzeilen (Kasse, Audit, Lager,
# MPG-Prüfungen und Funktionskontrollen): dafür die Rechte des
# Datenbank-Eigentümers (Dienst migrate) nutzen.
docker compose run --rm migrate python manage.py load_demo_data --reset
```

Ohne `DEMO_MODE` (nur lokal mit Debug):

```bash
python manage.py load_demo_data --force
```

## Demo-Konten

Gemeinsames Passwort: Wert von `DEMO_PASSWORD` (Standard `Demo-Passwort-12345`).

| Benutzer | Rolle |
| --- | --- |
| `demo-admin` | Master-Admin |
| `demo-schicht` | Schichtleitung |
| `demo-kasse` | Kassenwart |
| `demo-mitglied` | Mitglied |
| `demo-audit` | Auditor |

Auf der Startseite erscheinen die Konten, solange `DEMO_MODE=true` ist.
Unter `/vorfuehrung/` gibt es denselben One-Click-Einstieg, ohne Fachdaten.
Ein gelbes Banner „Demo-Modus“ ist überall sichtbar.

## Was wird angelegt?

- Module (Kalender, Aufgaben, Kasse, Feiertage, Checklisten, Pinnwand,
  Medizinprodukte, Fuhrpark, Lager, Organisation)
- Offene / laufende / erledigte **Übergaben** aus den letzten Schichten, mit
  Lesebestätigungen
- Termine tagsüber an Werktagen (relativ zum Besuch), Geburtstag in Kürze
- Kaffeekasse mit drei Monaten Verlauf: Beiträge, Einzahlungen, Einkäufe und
  Kassensturz
- Neuigkeiten mit Lesebestätigung, Pinnwand-Aushänge, Wiki-Artikel, Mängel
  mit Frist und Verlauf
- Fuhrpark (RTW, NEF, KTW) mit laufender Desinfektion und einem eingeschränkt
  einsatzbereiten KTW (Grund als Mangel), Medizinprodukte mit
  stimmigen STK/MTK/DGUV-Nachweisen, Lager mit Chargen und einem Rückruf,
  Schlüssel und Poolgeräte
- Erledigte Tagesaufgaben und Checklisten von heute, zwei Checklisten mit
  täglichem Termin
- „Von der Vorschicht offen“: zwei Übergaben für die nächste Schicht, eine mit
  „Verstanden“, eine mit Rückfrage, dazu ein Fahrzeugmangel
- Eine Chatgruppe „Fahrzeugpflege“ mit Mitgliedern, **ohne Nachrichten**
- Eine erfundene Anschrift der Wache (Musterstraße 1, 00000 Musterstadt)

**Warum der Chat leer ist:** Nachrichten verschlüsselt der Browser. Der Server
kann keine lesbaren Beispiele anlegen, und die Demo täuscht das auch nicht vor.
Ein Hinweis auf den Chat-Seiten erklärt das Ausprobieren: als zwei Rollen je
einen Schlüssel einrichten, schreiben, Rolle wechseln, lesen.

In der geteilten Demo trägt jeder Titel den Marker `[Demo]`, damit
`load_demo_data --reset` die Zeilen findet. Die Demo-Wache je Besuch kommt
ohne Marker aus, weil sie als Ganzes gelöscht wird; dort arbeiten zusätzlich
vier Kolleginnen und Kollegen ohne Zugang mit (Team, Lesebestätigungen,
Kaffeekasse).

Keine Patienten-, Alarm- oder Dienstplandaten.

## Sicherheit

- Standard ist `DEMO_MODE=false`
- **Eine Demo verschickt nichts.** Mit `DEMO_MODE=true` sind E-Mail, Web-Push
  und Push-Relay in allen Diensten aus, auch wenn Zugangsdaten in der `.env`
  oder in den Einstellungen stehen.
- Passwörter sind öffentlich dokumentiert – nur Loopback/Test
- Beim gemeinsamen Demo-Modus wird `MFA_REQUIRED` automatisch abgeschaltet.
  In der öffentlichen Demo (`DEMO_SANDBOX=true`) bleibt es wirksam: Mit
  `MFA_REQUIRED=true` brauchen echte Konten den zweiten Faktor, Demo-Besuche nicht.

## Öffentliche Demo im Internet (`demo.staffeta.de`)

Für eine Demo, die jeder im Internet ausprobieren kann, taugt der gemeinsame
Demo-Modus oben nicht: Alle Besucher würden dieselben Daten sehen und ändern.
Dafür gibt es die **Demo-Wache je Besuch** (`DEMO_SANDBOX=true`):

- Auf der Anmeldeseite sind Benutzername **Demo** und Passwort **Demo** schon
  eingetragen. Wer sich so anmeldet (oder auf der Startseite „Demo starten“
  klickt), bekommt eine **eigene, neue Wache** mit Musterdaten und ist dort
  Master-Admin. Andere Besucher sehen davon nichts.
- Auf der Übersicht führt ein **Rundgang „Dein erster Schichtwechsel“** durch
  sechs kurze Aufgaben und hakt sie automatisch ab (Konzept und Recherche:
  [DEMO-KONZEPT.md](DEMO-KONZEPT.md)). Jeder Schritt führt direkt an die
  richtige Stelle – Übergabe- und Mängelformular sind vorausgefüllt (der
  Mangel mit Frist morgen 12 Uhr), für das Quittieren wechselt der Rundgang
  selbst in die Rolle „Mitglied“; die eigene Übergabe kann der Autor nicht
  quittieren. Nach jedem Schritt bestätigt eine Meldung den Fortschritt, das
  Banner nennt auf jeder Seite den nächsten Schritt. Am Ende geht es zur leicht
  verständlichen Anleitung **„Selbst betreiben“** (`/selbst-betreiben/`), als
  Auditor ins Audit-Log oder mit einem Klick zurück als Master-Admin.
- Darunter führt **„Noch mehr entdecken“** zu Verwaltung, offenen Punkten der
  Vorschicht, Checklisten, Chat, Mein Konto, Sperrbildschirm und Wand-Display.
- Die **Startseite** nennt unter „Kontakt zur Demo“ den Betreiber und seine
  E-Mail aus dem Impressum, dazu Feedback, Impressum und Datenschutz.
- Die **Feedback-Seite** (`/feedback/`, [FEEDBACK.md](FEEDBACK.md)) ist in
  der öffentlichen Demo eingeschaltet; Rückmeldungen liest der Betreiber unter
  Verwaltung → Rückmeldungen.
- Ein Banner zeigt, wann die Demo endet, und wechselt die Rolle
  (Master-Admin, Schichtleitung, Kassenwart, Mitglied, Auditor) innerhalb
  derselben Demo-Wache. Der Wechsel bleibt auf der aktuellen Seite, wenn die
  neue Rolle sie sehen darf, sonst geht es zur Übersicht; Auditoren landen im
  Audit-Log. Formulare in anderen offenen Tabs bleiben nach einem
  Rollenwechsel gültig.
- **Abmelden beendet die Demo:** Die Demo-Konten werden sofort gesperrt, die
  Demo-Wache mit allen Eingaben wird gelöscht. Die Startseite bestätigt das.
- **Browser geschlossen?** Das Sitzungs-Cookie endet mit dem Browser. Die
  Demo-Wache wird nach `DEMO_SANDBOX_IDLE_MINUTES` (Standard 30) ohne
  Aktivität gelöscht, spätestens nach `DEMO_SANDBOX_MAX_MINUTES` (Standard 120).
  Ein zuverlässiges Signal „Tab geschlossen“ gibt es im Browser nicht; deshalb
  diese Fristen.
- Gesperrt sind Bereiche, die über die eigene Demo-Wache hinaus wirken:
  Impressum und Datenschutz der Installation, öffentliche Display- und
  Kalender-Abo-Links, Wachenterminal-Registrierung und Handy-Kopplung, App-Zugänge (API-Tokens),
  E-Mail-Einladungen und das Freigeben bestehender Konten der Installation.
  Auch in der Demo angelegte Teammitglieder erhalten kein App-Token: Token-,
  Kopplungs- und API-Anfragen von Konten einer Demo-Wache enden mit 403.
  Das Wand-Display fragt in der Demo nur jede Minute ab und öffnet keinen
  Livestream, der einen Server-Thread belegen würde.
  E-Mail-, Push- und Signal-Versand sind in diesem Modus ganz abgeschaltet,
  öffentliche Registrierung ebenso. Wetter und Verkehrslage lassen sich nicht
  einschalten: Besucher lösen keine Abfragen bei fremden Diensten aus.
- Den **Sperrbildschirm des Touch-Terminals** zeigt die Demo trotzdem: als
  Vorschau unter Mehr → „Touch-Terminal (Vorschau)“ (`/demo/sperrbildschirm/`)
  mit den Daten der eigenen Demo-Wache – ohne Terminal-Registrierung, ohne
  Dienstkonto „Wachenterminal“ und ohne Absenden des Wachen-Codes.
- **Konten der Installation bleiben unberührt:** Gesperrt und gelöscht werden
  nur Konten, die in der Demo-Wache entstanden sind und nirgends sonst
  Mitglied sind – nie ältere Konten, nie Staff- oder Superuser-Konten. Nur
  solche Konten gelten auch als Demo-Besuch (ohne MFA-Pflicht, mit Sperren
  und Änderungslimit); jedes andere Konto bleibt ein normales Konto, selbst
  mit einer Mitgliedschaft in einer Demo-Wache.
  Anmeldeprotokolle der Demo-Konten (mit IP-Adresse) werden mitgelöscht.
- Schutz vor Missbrauch:
  - höchstens `DEMO_SANDBOX_MAX_ACTIVE` (Standard 100) laufende Demos,
  - `DEMO_SANDBOX_PER_IP_HOUR` (Standard 30) neue Demos je Anschluss und
    Stunde (IPv6 je /64-Netz). Eine Wache, ein Kreisverband oder ein
    Schulungsraum geht oft über eine einzige Adresse ins Netz; 30 reicht für
    eine Gruppe, die die Demo gemeinsam ausprobiert. Für Vorträge oder
    Messen vor großem Publikum höher setzen (z. B. 60). Wer schon in einer
    laufenden Demo ist, verbraucht beim erneuten Start nichts, und wer die
    Grenze erreicht, wird zur Vorführung ohne Anmeldung geleitet,
  - je Demo höchstens `DEMO_SANDBOX_MAX_WRITES` (Standard 400) Änderungen und
    `DEMO_SANDBOX_MAX_UPLOAD_MB` (Standard 25) MB an Dateien.

  Gezählt wird mit einem gesalzenen Hash der IP im Cache, nicht mit der IP
  selbst.

### Wer löscht?

Kassen- und Audit-Einträge sind append-only: Der Web-Prozess darf sie in
PostgreSQL nicht löschen (`grant_database_access`). Deshalb gibt es den Dienst
**`demo-cleaner`** (Compose-Profil `demo`). Er läuft mit den Rechten des
Datenbank-Eigentümers und löscht jede Minute beendete und abgelaufene
Demo-Wachen samt Konten und aller Einträge, die auf sie verweisen. Andere
Wachen bleiben unberührt. Er läuft als ein Prozess
(`purge_demo_sandboxes --watch`); sein Healthcheck prüft das Lebenszeichen,
das er nach jedem gelungenen Durchlauf schreibt. Von Hand:
`python manage.py purge_demo_sandboxes` (`--all` löscht auch laufende Demos).
Abgelaufene Sitzungen verlassener Demos löscht der Dienst `housekeeping`
(stündlich, in jedem Profil).

Ohne `demo-cleaner` sind beendete Demos zwar sofort unbrauchbar (Konten
gesperrt), die Daten bleiben aber liegen.

### Einrichten unter `demo.staffeta.de`

Stand 24. Dezember 2026: Für `demo.staffeta.de` gibt es noch keinen
DNS-Eintrag, die Demo ist dort also noch nicht erreichbar.

> **Eigene Installation, eigene Datenbank.** Die Demo läuft nie in der
> Installation des Testservers (`cloud.staffeta.de`) oder einer Wache. Sie legt
> laufend Konten an, löscht Kassen- und Audit-Einträge und kennt öffentliche
> Zugangsdaten. Ein eigener Ordner, ein eigener Compose-Projektname und damit
> eigene Volumes trennen sie. Am besten ist ein eigener kleiner Server.

**Mindestens nötig** für die Demo allein:

| | Mindestens | Empfohlen |
| --- | --- | --- |
| Prozessor | 2 Kerne (x86-64 oder ARM64) | 2 Kerne |
| Arbeitsspeicher | 2 GB frei für die Demo | 4 GB |
| Speicher | 32 GB SSD | 40 GB |
| System | Debian 12 oder Ubuntu 24.04 mit Docker | |

Ein Webhosting-Paket ohne Docker reicht nicht. Die Werte folgen
[HARDWARE.md](HARDWARE.md) und [HETZNER.md](HETZNER.md); ein Lasttest mit 100
gleichzeitigen Demos liegt nicht vor. Auf einem kleinen Server
`DEMO_SANDBOX_MAX_ACTIVE` senken.

**Vorher klären:** Eine öffentliche Demo braucht ein vollständiges Impressum
und eine passende Datenschutz-Information. Fehlen die Angaben des Betreibers,
bleibt die Demo offline. Welche Angaben das sind:
[BETREIBERANGABEN.md](BETREIBERANGABEN.md).

#### Weg A: eigener Server (empfohlen)

Härtung, Überwachung, Backups außer Haus und Betriebstest beschreibt
[HETZNER.md](HETZNER.md). In Kurzform:

1. **DNS:** Für `demo` einen A-Eintrag auf die IPv4 des Servers anlegen, keinen
   AAAA-Eintrag (Begründung: HETZNER.md, Schritt 2). Prüfen:
   `dig +short demo.staffeta.de`.
2. **Server härten:** `deploy/hetzner/harden-host.sh`.
3. **Installieren:**
   ```bash
   curl -fsSLO https://raw.githubusercontent.com/Katschko-IT/Rettungswache-Wachbuch/main/install.sh
   sudo sh install.sh --yes --name "Staffeta Demo" --mode domain \
     --domain demo.staffeta.de --email betrieb@example.org --demo --auto-update alle
   ```

#### Weg B: neben einer vorhandenen Webseite

Läuft auf dem Server schon ein Caddy (etwa für `staffeta.de`), sind die Ports
80 und 443 belegt. Dann bekommt die Demo einen eigenen Ordner, Projektnamen und
lokalen Port:

```bash
sudo sh install.sh --yes --name "Staffeta Demo" --mode proxy \
  --domain demo.staffeta.de --dir /opt/staffeta-demo --project staffeta-demo \
  --port 8095 --demo --auto-update alle
```

Den Block aus [`deploy/demo/Caddyfile`](../deploy/demo/Caddyfile) in das
vorhandene Caddyfile übernehmen, mit `caddy validate` prüfen und Caddy neu
laden. Der Arbeitsspeicher oben kommt zu dem hinzu, was dort schon läuft.

#### Danach, bei beiden Wegen

1. **Assistent:** `https://demo.staffeta.de/setup/` mit dem Einrichtungscode
   öffnen. Das Konto dort ist das **eigene Betreiberkonto** (nicht „Demo“), mit
   zweitem Faktor.
2. **Betreiberangaben** übernehmen, erst als Probelauf:
   ```bash
   cd /opt/wachbuch        # Weg B: cd /opt/staffeta-demo
   docker compose exec -T web python manage.py betreiber_uebernehmen --file - --dry-run < betreiber.json
   docker compose exec -T web python manage.py betreiber_uebernehmen --file - --overwrite < betreiber.json
   ```
3. `/impressum/` und `/datenschutz/` lesen und vom Betreiber freigeben lassen.
4. **Prüfen:** „Demo starten“, Rundgang und „Noch mehr entdecken“ durchklicken,
   abmelden. Nach etwa einer Minute meldet `./staffeta logs demo-cleaner` die
   Löschung.
5. Erst dann von `staffeta.de` auf die Demo verlinken.

#### Aktualisieren

```bash
cd /opt/wachbuch          # Weg B: cd /opt/staffeta-demo
./staffeta update         # Backup, neue Version, Prüfung
./staffeta status
```

Während des Neustarts sehen Besucher kurz eine Warteseite. Zurück zur alten Version und Wiederherstellung:
[OPERATIONS.md](OPERATIONS.md).
