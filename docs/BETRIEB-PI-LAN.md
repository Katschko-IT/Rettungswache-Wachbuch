# Betrieb im Wachen-Netz und auf dem Raspberry Pi: Überwachung

Diese Anleitung gilt für Wachwerk auf dem Raspberry Pi (`deploy/pi/setup-pi.sh`)
und auf einem Thin Client oder PC im Wachen-Netz (`install.sh --mode lan` oder
`--mode local`, ebenso `--mode proxy`). Für einen Server im Internet gilt [`HETZNER.md`](HETZNER.md);
dort läuft dieselbe Prüfung.
Soll der Ubuntu-Rechner selbst als Touch-Bildschirm dienen:
[`WACHENTERMINAL-UBUNTU.md`](WACHENTERMINAL-UBUNTU.md).

Ziel (Roadmap 0.27, R-016): Fällt auf dem Pi ein Dienst im Hintergrund aus oder
stimmt etwas mit der Datensicherung nicht, wird das in **unter 15 Minuten**
gemeldet – auch ohne Internet, im Browser im Wachen-Netz. Das gilt für den
Backup-Dienst, die Worker und `housekeeping` (den notify-worker vertritt dabei
ein eigener Lauf der Prüfung), für Backupalter, Kopie außer Haus,
Wiederherstellungsprobe, automatisches Update, Serverfehler und Plattenplatz.
Voraussetzung ist, dass `web`, `proxy` und die Datenbank laufen. Ob auch deren
Ausfall ohne Internet gemeldet werden muss, haben die Betreiber noch nicht
entschieden (siehe [Offene Fragen](#offene-fragen)).

Fristen-Erinnerungen (30, 7 und 0 Tage vor einer Frist) und die Wochenübersicht
plant der notify-worker selbst, ohne Cron und ohne Internet: Erinnerungen
höchstens einmal je Stunde, die Wochenübersicht einmal je Kalenderwoche ab
Montag 06:00, beides nur zwischen 06:00 und 22:00 Uhr. War der Pi am Montag
oder an einem Fälligkeitstag aus, holt der nächste Lauf das nach. Den letzten Lauf zeigt die Seite **System**; Einzelheiten
in [`OPERATIONS.md`](OPERATIONS.md#fristen-erinnerungen-und-wochenübersicht).
Fällt der notify-worker länger aus, meldet das die Überwachung wie bei jedem
anderen Dienst.

## 1. Überblick

Alle 5 Minuten prüft `wachwerk-health` auf dem Gerät selbst (systemd-Timer, als
root):

- Wachwerk antwortet über die Adresse der Wache (`/healthz/`)
- alle Dienste laufen; keiner ist „unhealthy“ oder startet ständig neu. Einen
  hängenden Dienst startet die Prüfung selbst neu (höchstens dreimal je Stunde,
  nie die Datenbank)
- höchstens 5 Serverfehler in 15 Minuten
- ungewöhnlich viele fehlgeschlagene Anmeldungen (Web und API; unabhängig von
  `status.json` durch `notify-worker` bzw. Banner und Systemseite geprüft, ohne
  Benutzernamen oder IP-Adressen in der Meldung):
  - `HEALTH_AUTH_FAILURES_MAX_15MIN` (Standard `50`): fehlgeschlagene
    Anmeldeversuche in 15 Minuten
  - `HEALTH_AUTH_LOCKOUTS_MAX_24H` (Standard `10`): gesperrte
    `(Benutzername, IP)`-Kombinationen in 24 Stunden
  - `HEALTH_TOKEN_RATE_LIMIT_HITS_MAX_15MIN` (Standard `10`): ausgeschöpfte
    1-Minuten-Fenster der API-Anmeldung (`token` und `token_address`) in
    15 Minuten
- das neueste Backup ist jünger als 30 Stunden
- die Kopie außer Haus ist aktuell (wenn eingerichtet)
- die wöchentliche Wiederherstellungsprobe ist gelungen (sonntags automatisch)
- das automatische Update ist gelungen (wenn eingeschaltet)
- die Systemplatte ist zu weniger als 85 % belegt

**Wer es erfährt:** die Master-Admins aller echten Wachen dieser Installation
(nie Demo-Wachen, nie die gemeinsame Vorführ-Demo), dazu auf Wunsch eine feste
Betriebsadresse per E-Mail (`HEALTH_ALERT_EMAIL`). Andere Rollen, das
Wachenterminal und das Wachen-Display zeigen nichts davon.

**Wie es gemeldet wird:**

| Weg | Braucht Internet? | Was erscheint |
| --- | --- | --- |
| Banner im Browser | nein | „Technische Störung. …“ bzw. „Überwachung meldet sich nicht.“ über dem Inhalt, mit Link zu den Details |
| Posteingang „Für dich“ auf der Übersicht | nein | eine Nachricht je Störung („Wachwerk: technische Störung“), nach dem Beheben „Wachwerk: Störung behoben“ |
| System → „Betrieb und Datensicherung“ | nein | letzte Prüfung, alle Meldungen, neuestes Backup, Kopie außer Haus, Wiederherstellungsprobe |
| E-Mail | ja (SMTP) | dieselbe Nachricht an Master-Admins mit E-Mail-Adresse und an `HEALTH_ALERT_EMAIL`; nur mit `EMAIL_HOST` |
| Signal | ja | dieselbe Nachricht an selbst bestätigte persönliche Nummern, nie an die Gruppe der Wache |
| Web-Push | ja (Push-Dienst des Browsers) | nur mit `WEB_PUSH_ENABLED` und laufendem push-worker (auf dem Pi aus) |
| `PING_URL` (z. B. healthchecks.io) | ja | meldet auch, wenn das Gerät ganz aus ist oder kein Netz hat |

Die App zeigt in ihrem Posteingang nur Meldungsarten, die sie kennt;
technische Hinweise zum Server erscheinen dort bis einschließlich App 1.1.x
nicht. Für den Pilot ohne Internet gelten Banner und Posteingang im Browser im
Wachen-Netz als „gemeldet“ (Betreiberentscheidung 0.27). E-Mail, Signal und
`PING_URL` sind optional.

**Was übertragen wird:** Die Prüfung schreibt `/var/lib/wachwerk-health/status.json`.
Die Datei enthält nur Codes, Zeiten und Zahlen – keine Texte, Hostnamen, Pfade
oder Geheimnisse. `web` und `notify-worker` binden den Ordner nur lesend ein;
Wachwerk übersetzt die Codes selbst. Die Nachrichten nennen nur den technischen
Zustand des Servers, keine Inhalte der Wache. Ein Ping an `PING_URL` enthält
dagegen den Hostnamen und die Fehlertexte; er geht an den Dienst, den die
Betreiber dort eintragen (Datenfluss an Dritte, im VVT aufführen).

**Wann gemeldet wird:** Ein Fehler wird gemeldet, wenn er bei zwei Prüfungen in
Folge besteht (`FAILS_BEFORE_ALERT=2`): ein Neustart oder ein kurzer Aussetzer
löst so nichts aus. Rechnerisch liegen zwischen Ausfall und Nachricht höchstens
zwei Prüfabstände (je 5 Minuten plus bis zu 35 Sekunden Versatz), die Dauer der
Prüfung und bis zu 30 Sekunden bis zum notify-worker – in der Regel 6 bis
12 Minuten, mit hängenden Aufrufen knapp 14. Die Abnahme misst das (Abschnitt 3).
Während eines automatischen Updates ruhen Erreichbarkeit und Dienste.

**Schwellenwerte für Anmeldefehler:** Die drei Einstellungen (Wert `0` schaltet
die jeweilige Prüfung ab) lassen sich in `.env` ändern und gelten nach
`./staffeta start` für `web` und `notify-worker`. Die Standardwerte sind bewusst
konservativ gewählt, damit Tippfehler im Schichtbetrieb (typische Wache mit
10–60 Personen hinter gemeinsamer NAT-Adresse) keinen Fehlalarm auslösen:
- `HEALTH_AUTH_FAILURES_MAX_15MIN=50`: entspricht etwa zehn vollen Sperren
  (`AXES_FAILURE_LIMIT=5`) oder einer breiten Rate-Versuchswelle über viele
  Konten in 15 Minuten (analog zum 15-Minuten-Fenster der Serverfehler).
- `HEALTH_AUTH_LOCKOUTS_MAX_24H=10`: einzelne vergessene Passwörter sperren
  höchstens wenige Kombinationen am Tag; zehn oder mehr gesperrte
  Kombinationen in 24 Stunden deuten auf systematische Versuche oder einen
  fehlerhaften Client hin.
- `HEALTH_TOKEN_RATE_LIMIT_HITS_MAX_15MIN=10`: `RateLimit` deckelt den Zähler
  beim jeweiligen Limit (`10/min` für `token` je Adresse und Konto bzw.
  Terminal-Kopplung, `30/min` für `token_address` je Adresse bzw. `/64`-Netz)
  und legt für abgewiesene HTTP-429-Aufrufe keine eigenen Zeilen an. Gezählt
  werden deshalb ausgeschöpfte 1-Minuten-Fenster. Ein einzelner
  Anmeldespitzenwert im Wachen-WLAN erreicht höchstens ein Fenster; zehn oder
  mehr in 15 Minuten sprechen für anhaltendes Sperrfeuer.

Mit dem Standard `AXES_ENABLE_ACCESS_FAILURE_LOG=False` zählt die Prüfung
`axes.AccessAttempt` (ein Zeitstempel je Kombination; wird nach erfolgreicher
Anmeldung oder Ablauf der Sperrfrist beim nächsten Fehlversuch gelöscht). Ist
`AXES_ENABLE_ACCESS_FAILURE_LOG=True` gesetzt, fließt zusätzlich
`axes.AccessFailureLog` ohne Doppelzählung ein.

**Grenzen:** Fallen Datenbank, `web` oder `proxy` aus oder das ganze Gerät,
kann Wachwerk selbst nichts anzeigen: Banner und Posteingang brauchen `web`.
Läuft die Datenbank noch, verschickt der notify-worker E-Mail und Signal (mit
Internet); die Nachricht im Posteingang ist sichtbar, sobald `web` wieder läuft.
Ohne Internet bemerkt die Wache einen Ausfall von `web` nur am Gerät selbst
(Fehlerseite am Terminal) – dann gilt die Papier-Rückfallebene. Wer das
vermeiden will, richtet `PING_URL` mit Internet ein. Ein Ausfall von `web`,
`proxy` oder Datenbank ohne Internet gehört deshalb nicht zum 15-Minuten-Ziel;
ob er dazugehören muss, ist offen (siehe [Offene Fragen](#offene-fragen)).

## 2. Einrichten

### Raspberry Pi

`setup-pi.sh` richtet die Überwachung ab 0.27 selbst ein (Schritt „Überwachung
einrichten“). Auf einem Pi, der vor 0.27 eingerichtet wurde, im
Repository-Ordner:

```bash
cd ~/Rettungswache-Wachbuch
git pull
sudo sh deploy/lan/setup-monitoring.sh
```

Das Skript trägt `COMPOSE_FILE` und `WACHWERK_HEALTH_DIR` in `.env` ein und
baut die Dienste aus dem Checkout neu (`docker compose up -d --build`). Danach
genügt im Repository-Ordner `sudo docker compose …` ohne `-f`-Angaben.

### Thin Client oder PC (`install.sh --mode lan` oder `--mode local`)

Die Installation muss Version 0.27 oder neuer haben (`staffeta update`), sonst
richtet das Skript nur die Prüfung auf dem Gerät ein und meldet „Anzeige in
Wachwerk erst ab Version 0.27“.

```bash
sudo git clone https://github.com/Katschko-IT/Rettungswache-Wachbuch /root/wachwerk-src
sudo sh /root/wachwerk-src/deploy/lan/setup-monitoring.sh --dir /opt/wachbuch
```

Optional mit Ping nach außen (braucht Internet):
`--ping-url https://hc-ping.com/<uuid>`. Ein erneuter Aufruf ist gefahrlos und
behält eine eingetragene `PING_URL`. Neue Fassung der Prüfung später:
`sudo git -C /root/wachwerk-src pull` und das Skript erneut starten.

### Was das Skript tut

- installiert `deploy/hetzner/wachwerk-health.sh` als `/usr/local/bin/wachwerk-health`
- schreibt `/etc/wachwerk/health.env` (nur root):
  - Pi: `HEALTH_URL=https://localhost/healthz/`, `HEALTH_CA_FILE` = Zertifikat
    aus `setup-pi.sh`, `HEALTH_SERVICES` ohne feed- und push-worker, mit `proxy`
  - `--mode lan`: das Wurzelzertifikat von Caddy nach `/etc/wachwerk/lan-ca.crt`;
    geprüft wird `https://<WACHBUCH_HOSTNAME>/healthz/` lokal aufgelöst. Ist
    Caddy nicht erreichbar, prüft es `web` direkt über `http://127.0.0.1:<HTTP_PORT>`
  - `--mode local` und `--mode proxy`: `http://127.0.0.1:<HTTP_PORT>/healthz/`
  - `FAILS_BEFORE_ALERT=2` (ein höherer Wert bleibt, das Skript warnt dann)
- legt dieselben systemd-Timer an wie `harden-host.sh`: Prüfung alle 5 Minuten,
  Wiederherstellungsprobe sonntags um 05:10
- setzt `WACHWERK_HEALTH_DIR=/var/lib/wachwerk-health` in `.env` und startet die
  geänderten Dienste neu, damit Wachwerk den Zustand anzeigt
- prüft einmal und zeigt das Ergebnis

**E-Mail und Signal:** E-Mail kommt, wenn `EMAIL_HOST` (und die übrigen
`EMAIL_*`-Werte) in `.env` stehen; eine feste Betriebsadresse zusätzlich mit
`HEALTH_ALERT_EMAIL=betrieb@example.org`. Danach die Dienste neu starten
(`staffeta start` bzw. auf dem Pi `sudo docker compose up -d`). Signal: siehe
[`SIGNAL.md`](SIGNAL.md); die Master-Admins bestätigen ihre Nummer selbst.

### Befehle

```bash
sudo wachwerk-health --verbose              # jede Prüfung anzeigen
sudo wachwerk-health --test                 # Probemeldung
sudo journalctl -u wachwerk-health -n 50    # letzte Prüfungen
systemctl list-timers 'wachwerk-*'          # nächste Läufe
```

## 3. Meldungen prüfen

### Probemeldung

`sudo wachwerk-health --test` meldet sofort eine Störung „Testmeldung der
Überwachung“. Innerhalb einer Minute sehen die Master-Admins das Banner und die
Nachricht „Wachwerk: technische Störung“ (Übersicht neu laden). Bei der nächsten
regulären Prüfung (spätestens nach 5 Minuten) folgt „Wachwerk: Störung behoben“.

### Ausfallprobe (Abnahme: unter 15 Minuten)

Namen der Container: `sudo docker ps --format '{{.Names}}'`.

1. Uhrzeit notieren und den Backup-Dienst anhalten:
   `date; sudo docker stop rettungswache-wachbuch-backup-1`
2. Als Master-Admin die Übersicht alle paar Minuten neu laden. Uhrzeit notieren,
   wann Banner und Nachricht im Posteingang erscheinen
   (`sudo journalctl -u wachwerk-health -f` zeigt die Prüfungen mit).
3. Wieder starten: `sudo docker start rettungswache-wachbuch-backup-1`. Nach der
   nächsten Prüfung verschwindet das Banner, es folgt „Störung behoben“.
4. Dasselbe mit dem notify-worker (er stellt die Nachrichten sonst zu):
   `sudo docker stop rettungswache-wachbuch-notify-worker-1`. Die Prüfung stellt
   die Nachricht dann einmal über einen eigenen Lauf zu (im Journal „Meldung an
   die Master-Admins in Wachwerk zugestellt“). Danach wieder starten:
   `sudo docker start rettungswache-wachbuch-notify-worker-1` (ein von Hand
   angehaltener Dienst bleibt sonst auch nach einem Neustart aus).

| Datum | angehaltener Dienst | angehalten um | Banner/Nachricht um | Dauer | behoben um | Name |
| --- | --- | --- | --- | --- | --- | --- |
| | backup | | | | | |
| | notify-worker | | | | | |

### Überwachung schweigt

Kommt 20 Minuten lang kein neuer Stand (Timer aus, Gerät hängt, Platte voll),
zeigt Wachwerk „Überwachung meldet sich nicht“ mit der Zeit der letzten Prüfung
und schickt den Master-Admins einmal eine Nachricht. Nach einem Neustart des
Geräts wartet der notify-worker damit 20 Minuten, bis die Prüfung wieder lief.
Prüfen: `systemctl status wachwerk-health.timer` und
`sudo wachwerk-health --verbose`.

## 4. Überwachung abschalten

```bash
sudo systemctl disable --now wachwerk-health.timer wachwerk-restore-test.timer
```

Danach in `.env` `WACHWERK_HEALTH_DIR=` leeren und die Dienste neu starten
(`staffeta start` bzw. auf dem Pi `sudo docker compose up -d`). Sonst zeigt
Wachwerk nach 20 Minuten dauerhaft „Überwachung meldet sich nicht“. Der Ordner
`/var/lib/wachwerk-health` kann dann weg.

## Kopie außer Haus und Wiederherstellung

Die Überwachung meldet auch eine fehlende oder veraltete Kopie außer Haus, sobald
eine eingerichtet ist. Für Pi und LAN-Server bestehen zwei Wege:
- **USB-Rotation mit 2 Sticks**: Zwei USB-Sticks im wöchentlichen Wechsel (einer am
  Gerät, einer sicher außer Haus). In `/etc/wachwerk/health.env`:
  `OFFSITE_BACKUP_DIR=/media/<Benutzer>/<STICK>/wachbuch` und
  `BACKUP_OFFSITE_MAX_AGE_HOURS=48`.
- **Verschlüsseltes Netzlaufwerk (NAS / Zweitgerät)**: Gemounteter Ordner des
  Kreisverbands oder der Wache (z. B. `/srv/wachbuch-offsite`), in
  `/etc/wachwerk/health.env`:
  `OFFSITE_BACKUP_DIR=/srv/wachbuch-offsite`.
- **Hetzner Storage Box**: Über `/etc/wachwerk/offsite.env` (siehe `docs/HETZNER.md`).

Die Wiederherstellung wird in [`OPERATIONS.md`](OPERATIONS.md) beschrieben; die
automatische wöchentliche Wiederherstellungsprobe läuft sonntags über
`wachwerk-restore-test.timer`.

## Offene Fragen

- **Ausfall von `web`, `proxy` oder Datenbank ohne Internet (Entscheidung der
  Betreiber, offen):** Das Ziel „gemeldet in unter 15 Minuten“ deckt heute nur
  die Dienste im Hintergrund und die Datensicherung ab (Abschnitt 1). Fallen
  `web`, `proxy` oder die Datenbank aus, kann Wachwerk ohne Internet weder
  Banner noch Nachricht zeigen; nur `PING_URL` meldet das, und das braucht
  Internet. Zu entscheiden ist, ob das für den Pilot genügt (Papier-Rückfallebene)
  oder ob ein lokaler Weg nötig ist. Möglicher Weg: eine eigene Fehlerseite im
  `proxy` (nginx), die bei ausgefallenem `web` oder ausgefallener Datenbank am
  Terminal und im Browser auf die Störung und die Papier-Rückfallebene hinweist.
  Sie hilft nicht, wenn der `proxy` selbst oder das ganze Gerät ausfällt.
