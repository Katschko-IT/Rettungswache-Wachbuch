# Wachenterminal auf dem Ubuntu-Rechner der Wache

Der Rechner, auf dem Staffeta läuft (hier: Lenovo mit 14 Zoll, Ubuntu Desktop
24.04 oder 26.04 mit GNOME), zeigt nach dem Einschalten von selbst das
**Wachenterminal** im Vollbild. Bedient wird es per Touch; eine Tastatur ist im
Alltag nicht nötig. Für den Raspberry Pi gilt
[PI-WACHENTERMINAL.md](PI-WACHENTERMINAL.md), dort steht auch, was das Terminal
kann (Sperrbildschirm, Wachen-Code, Alltagsmodus).

> **Stand der Prüfung:** Adresse, Cookies, Anmeldung und QR-Codes sind mit echtem
> Chromium gegen eine Installation in der Betriebsart `proxy` geprüft, die Skripte
> mit Attrappen. **Nicht geprüft** sind sie auf einem echten Ubuntu-Desktop:
> automatische Anmeldung, Chromium-Snap, Touch und Zoom. Dafür ist die
> [Checkliste](#checkliste) da.

## Wer sich wie anmeldet

| | Wachen-Code („Gast“) | Eigenes Konto |
| --- | --- | --- |
| Wo | nur auf registrierten Terminals | überall: Browser, App, auch am Terminal |
| Zugang | gemeinsamer vierstelliger Code | Benutzername, Passwort, zweiter Faktor (falls eingerichtet) |
| Bereiche | Alltag: Übergaben, Kalender, Aufgaben, Mängel, Checklisten, Pinnwand, Neuigkeiten | nach Rolle |
| Einträge stehen unter | „Wachenterminal“ | der Person |

Einen anonymen Gastzugang aus dem Internet gibt es nicht: Ohne Registrierung zeigt
`https://cloud.staffeta.de/terminal/` kein Code-Feld.

## Einrichten

Voraussetzung: Staffeta läuft (`install.sh --mode proxy …`, siehe
[TESTBETRIEB-TAILSCALE.md](TESTBETRIEB-TAILSCALE.md)), und Ubuntu hat eine grafische
Oberfläche (Ubuntu Server: `sudo apt install ubuntu-desktop-minimal`). Einmal wird
Internet gebraucht.

```bash
sudo git clone https://github.com/Katschko-IT/Rettungswache-Wachbuch /root/wachwerk-src
sudo sh /root/wachwerk-src/deploy/lan/setup-kiosk.sh --dir /opt/wachbuch --label "Wachraum"
sudo reboot
```

Das Skript ist wiederholbar. Es

- setzt `TERMINAL_ENABLED=true` in `/opt/wachbuch/.env` und startet Staffeta neu.
  `install.sh` und `staffeta update` lassen den Wert stehen.
- installiert Chromium (auf Ubuntu ein Snap) und verbietet ihm, Passwörter zu
  speichern, herunterzuladen, zu drucken oder andere Adressen zu öffnen.
  **Das gilt für alle, die auf diesem Rechner Chromium benutzen;** für die
  Verwaltung Firefox nehmen.
- legt den Benutzer `wachenterminal` an: ohne Passwort, ohne `sudo`, nicht in der
  Gruppe `docker`. Er kann `.env`, Datenbank und Sicherungen nicht lesen.
- registriert den Bildschirm. Gibt es noch keine Wache, öffnet er stattdessen die
  Ersteinrichtung; dort „Dieses Gerät als Wachenterminal einrichten“ angekreuzt lassen.
- meldet `wachenterminal` nach dem Einschalten automatisch an, ohne Sperre und ohne
  Hinweise, und startet dort den Browser, sobald der Server antwortet.
- schaltet Standby ab; ein geschlossener Deckel hat keine Wirkung.

| Option | Wirkung |
| --- | --- |
| `--scale 1.25` | Zoom fest vorgeben. Automatisch: 14 Zoll Full HD ergibt 1.5, 14 Zoll HD (1366 Pixel) 1. In GNOME selbst 100 % lassen. |
| `--register` | nach einem Widerruf neu registrieren |
| `--platform wayland` | falls Touch oder Zoom mit dem Standard (`x11`) nicht stimmen |
| `--uninstall [--remove-user]` | Kiosk entfernen; Staffeta und Daten bleiben. `--remove-user` löscht den Benutzer nur, wenn das Skript ihn angelegt hat. |

Ändert sich später der Port (`install.sh --port`), das Skript erneut ausführen.

### Was der Browser von selbst macht

- Stürzt er ab, startet er nach wenigen Sekunden neu.
- Nach fünf Minuten ohne Berührung startet er frisch auf dem Sperrbildschirm. So
  verschwindet alles, was ohne Tastatur offen bleiben kann, etwa ein Anhang im
  zweiten Tab, und das Chromium-Snap kann sich aktualisieren.

### Darstellungsgröße am Bildschirm

„A−“ und „A+“ stellen die Größe zwischen 80 und 180 % ein: auf dem Sperrbildschirm unten
rechts, sonst oben in der Kopfleiste. Jeder am Terminal darf sie ändern; sie gilt für dieses
Gerät und bleibt nach Sperren, Abmelden und Neustart erhalten (Cookie `wb_terminal_size`).
Für die Grundeinstellung ist `--scale` da.

### Eigene Vorlagen vor dem Update entfernen

Wer eigene Vorlagen oder CSS-Dateien über `compose.override.yml` eingehängt hat (etwa eigene
Fassungen von `base.html`, `terminal_home.html` oder `tasks_week.html`), entfernt diese Zeilen
**vor** dem Update auf 0.30. Sonst verdecken die alten Dateien die neuen Seiten: Neue Knöpfe
fehlen dann, oder die Seite bricht. QR-Code für den Browser, Darstellungsgröße, bündige
Kopfleisten, breiter Schiebebalken und Fotos in 1920 × 1080 bringt Staffeta ab 0.30 selbst mit.
Danach `sudo ./staffeta update` wie gewohnt.

## Welche Adresse: `http://localhost:8090`

| | `http://localhost:8090` (eingestellt) | `https://cloud.staffeta.de` |
| --- | --- | --- |
| Ohne Internet, Tailscale oder öffentlichen Server | läuft weiter | aus |
| Anmeldung, Wachen-Code, Formulare | geht (geprüft) | geht (geprüft) |
| Bildschirmtastatur | immer | auf Linux-Geräten auch vor der Registrierung, auf den Anmeldeseiten und nur nach einer Berührung |
| Passkeys | gehen nicht (gehören zur Domain) | gehen |

Warum das trotz HTTPS-Einstellungen klappt: Chromium behandelt `localhost` als
vertrauenswürdig und nimmt Cookies mit `Secure` auch über HTTP an (**Safari nicht**).
`localhost` ist als Host immer erlaubt, und Formulare gleicher Herkunft brauchen
keinen Eintrag in `CSRF_TRUSTED_ORIGINS`. Der Verkehr verlässt den Rechner nicht.
`TRUSTED_PROXY` stört nicht: Ohne `X-Forwarded-Proto` zählt die Verbindung als HTTP.

QR-Codes und Links für andere Geräte zeigen auch am Bildschirm die Adresse aus
`SITE_URL`, also `https://cloud.staffeta.de`. Wetter und andere Internetdienste
stehen ohne Internet auf dem letzten Stand.

Neben „App verbinden“ zeigt der Sperrbildschirm „Im Browser anmelden“: Der Code öffnet
die Anmeldeseite unter `SITE_URL`, ohne Zugangsdaten. Fehlt `SITE_URL` oder zeigt sie nur
auf `localhost`, erscheint er nicht. Das Handy muss die Adresse erreichen können.

Wer die Ersteinrichtung am Bildschirm macht: „öffentlich erreichbar“ ist wegen der
öffentlichen Adresse vorbelegt. So lassen. Die Zwei-Faktor-Pflicht ist nicht vorbelegt: Der
zweite Faktor ist freiwillig, aber empfohlen. Ohne ihn genügt der Zugriff auf das Postfach
einer Person, um ihr Konto zu übernehmen. Die Pflicht lässt sich jederzeit unter **Verwaltung →
Zwei-Faktor-Pflicht** einschalten. Der Hinweis auf den zweiten Faktor erscheint am
Wachenterminal nicht.

## Weitere Terminals und Bildschirme

**Tablet oder zweiter Bildschirm als Terminal** (über die öffentliche Adresse):

1. Als Admin **Verwaltung → Wachenterminal → Terminal-Link erzeugen**. Der Link wird nur einmal
   angezeigt.
2. Auf dem Gerät öffnen, nicht im privaten Modus. Es zeigt danach den Sperrbildschirm.
3. Link löschen: Bis zum Widerruf macht er **jedes** Gerät zum Terminal, das ihn öffnet.
   Geht das Gerät verloren: **Widerrufen** und den Wachen-Code ändern.

Android und iPad nutzen ihre eigene Bildschirmtastatur. Den Vollbildmodus und das
Wachhalten regelt das Gerät (Android „App-Fixierung“, iPad „Geführter Zugriff“).
Ohne Internet ist ein solches Gerät aus.

**Fernseher als Wachen-Display** (nur Anzeige, keine Eingabe): **Verwaltung →
Wachen-Display → Neuen Bildschirm-Link erzeugen** und im Browser des Fernsehers öffnen. Der
Link meldet niemanden an, zeigt aber alles, was auf dem Display steht, und gilt bis
zum Widerruf. Manche Fernseher vergessen Cookies beim Ausschalten; dann hilft ein
kleiner Rechner oder Stick am HDMI-Anschluss.

## Wer vor dem Gerät steht

Das Terminal schützt vor Neugier im Alltag, nicht vor jemandem mit Zeit, Werkzeug
und Absicht.

| Angriff | Was hilft |
| --- | --- |
| Vollbild verlassen (GNOME-Gesten, Tastatur anstecken) | Er landet beim Benutzer `wachenterminal`: kein `sudo`, keine Datenbank. Den Sperrbildschirm und die Terminal-Registrierung hat er damit. |
| Wachen-Code durchprobieren | Sperre nach je 5 Fehlversuchen (1 min bis 24 h) |
| Von USB starten, Wiederherstellungsmodus, Platte ausbauen | **BIOS-Passwort** und **Festplattenverschlüsselung**. Ohne Verschlüsselung liest er alles, auch Datenbank und `.env`. |
| Gerät mitnehmen | Verschlüsselung, Kabelschloss; danach Terminal widerrufen, Code und Zugangsdaten ändern |
| Ausschalten oder Stecker ziehen | nicht zu verhindern; die Wache arbeitet dann auf Papier weiter |

### Verschlüsselung und automatischer Start

Beides zugleich geht nur eingeschränkt. Es ist eine Entscheidung des Betreibers:

| | Nach Stromausfall | Schutz bei Diebstahl |
| --- | --- | --- |
| **Verschlüsselt mit Kennwort** (empfohlen) | wartet auf das Kennwort. Dafür braucht es eine **USB-Tastatur**, denn die Bildschirmtastatur gibt es dort noch nicht. Bis dahin ist auch cloud.staffeta.de aus. | gut, solange das Gerät aus ist |
| Verschlüsselt, Schlüssel im TPM | startet allein | schützt nur die ausgebaute Platte; das ganze Gerät startet beim Dieb |
| Nicht verschlüsselt | startet allein | keiner: nur für Testdaten |

Die automatische Anmeldung hebt die Verschlüsselung nicht auf: Das Kennwort der
Festplatte kommt vorher.

### Im BIOS einstellen

- Administrator-Passwort setzen und zur `.env`-Kopie in den Tresor legen
- Start von USB und Netzwerk aus, Secure Boot an
- „After Power Loss“ auf **Power On**
- Beim Notebook, falls vorhanden: Laden bei etwa 80 % begrenzen, denn es hängt dauernd
  am Netz. Mit geschlossenem Deckel auf Wärme achten.

## Checkliste

Einmal vollständig am echten Gerät, **ohne angesteckte Tastatur**:

- [ ] Neustart: Ohne Handgriff (außer dem Festplattenkennwort) erscheint der Sperrbildschirm
- [ ] Schrift und Tasten sind aus Armlänge lesbar, nichts ist abgeschnitten (sonst „A−“ / „A+“ oder `--scale`)
- [ ] Wachen-Code per Touch entsperrt, eine Test-Übergabe lässt sich speichern
- [ ] Beim Antippen eines Textfelds erscheint **genau eine** Bildschirmtastatur
- [ ] „Sperren“ wirkt; nach zwei Minuten ohne Berührung sperrt es sich selbst
- [ ] Drei Minuten am Stück in eine Übergabe tippen: Es sperrt nicht, der Text wird gespeichert
- [ ] „Mit eigenem Konto anmelden“ und zurück „Zum Sperrbildschirm“ geht ohne Tastatur
- [ ] Betrag mit Komma und ein Datum lassen sich ohne Tastatur eintragen
- [ ] Fünf falsche Codes sperren das Terminal; ein Admin hebt die Sperre auf
- [ ] Der QR-Code für die App zeigt `https://cloud.staffeta.de`, die App verbindet sich
- [ ] Der QR-Code „Im Browser anmelden“ öffnet am Handy die Anmeldeseite
- [ ] Darstellungsgröße ändern, sperren, entsperren: Die Größe ist geblieben
- [ ] Netzwerkkabel ziehen: Das Terminal arbeitet weiter
- [ ] Einen Anhang öffnen und nichts tun: Nach fünf Minuten ist der Sperrbildschirm zurück
- [ ] In einer Übergabe „Dateien auswählen“ antippen: Das Fenster von Ubuntu lässt sich per Touch mit „Abbrechen“ schließen
- [ ] `sudo pkill -u wachenterminal chrome`: Der Browser ist gleich wieder da
- [ ] `cd /opt/wachbuch && sudo ./staffeta stop`, eine Minute warten, `sudo ./staffeta start`:
      Danach geht es weiter, eine Fehlerseite des Browsers verschwindet nach etwa einer Minute ohne Eingabe
- [ ] Deckel schließen und eine Stunde warten: cloud.staffeta.de antwortet noch
- [ ] Über Nacht: morgens kein schwarzer Bildschirm, kein Hinweisfenster
- [ ] `sudo -l -U wachenterminal` zeigt keine Rechte, `id wachenterminal` weder `sudo` noch `docker`
- [ ] BIOS-Passwort gesetzt, Start von USB aus

## Wenn etwas nicht geht

| Anzeichen | Abhilfe |
| --- | --- |
| Anmeldebild statt Terminal | `/etc/gdm3/custom.conf`: unter `[daemon]` müssen `AutomaticLoginEnable=true` und `AutomaticLogin=wachenterminal` stehen. Für Ubuntu 26.04 gibt es einzelne Berichte über unzuverlässige automatische Anmeldung nach einem Upgrade mit Nvidia-Grafik. |
| Leerer Schreibtisch | Der Browser wartet auf den Server: `cd /opt/wachbuch && sudo ./staffeta status` |
| „Dieses Gerät ist noch kein Wachenterminal“ | `sudo sh deploy/lan/setup-kiosk.sh --register`, dann neu starten. Browser begrenzen die Registrierung auf 400 Tage; jedes Entsperren verlängert sie. |
| Fehlerseite des Browsers | Nach einem Neustart des Servers startet die Sitzung den Browser frisch, sobald 60 Sekunden niemand tippt (`KIOSK_OUTAGE_IDLE_SECONDS` in `/etc/wachbuch-kiosk.conf`). |
| Zwei Bildschirmtastaturen | Die von GNOME erscheint auf Geräten ohne Tastatur von selbst. `--platform x11` (Standard) verwenden. |
| Protokoll | `sudo journalctl -b _UID=$(id -u wachenterminal) \| grep wachbuch-kiosk` |

Verwalten: am Gerät mit angesteckter Tastatur **Strg+Alt+F3** und mit dem eigenen
Konto anmelden, sonst per SSH.

## Quellen

[Automatische Anmeldung (GNOME)](https://help.gnome.org/system-admin-guide/login-automatic.html) ·
[Aktualisierung laufender Snaps](https://snapcraft.io/docs/explanation/how-snaps-work/refresh-awareness/) ·
[Vorgaben für das Chromium-Snap](https://forum.snapcraft.io/t/auto-connecting-the-system-files-interface-for-the-chromium-snap/20245) ·
[Snaps und versteckte Ordner](https://bugs.launchpad.net/bugs/1979060) ·
[Adressfilter](https://support.google.com/chrome/a/answer/9942583) ·
[Cookie-Grenze 400 Tage](https://developer.chrome.com/blog/cookie-max-age-expires) ·
[Ubuntu 26.04: automatische Anmeldung](https://discourse.ubuntu.com/t/ubuntu-26-04-1-autologin-not-working/86841)
