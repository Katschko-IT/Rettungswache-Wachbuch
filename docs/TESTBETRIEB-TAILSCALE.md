# Testbetrieb: Server in der Wache, Zugang über cloud.staffeta.de

Staffeta läuft auf einem Rechner vor Ort (hier: Lenovo mit Intel i5-6500T, 8 GB
RAM, 1 TB, Ubuntu). Ein öffentlicher Server nimmt `https://cloud.staffeta.de` an
und reicht die Anfragen über Tailscale weiter. Am Router der Wache wird **kein
Port geöffnet**.

```text
Browser / Android / iPhone
        │  HTTPS (Let's Encrypt)
        ▼
öffentlicher Server: Caddy für cloud.staffeta.de
        │  Tailscale (WireGuard), nur TCP 8090
        ▼
Lenovo: tailscale serve → 127.0.0.1:8090 → Staffeta (Docker)
```

Der öffentliche Server entschlüsselt HTTPS und sieht damit den gesamten Verkehr,
auch Passwörter und App-Tokens. Er muss genauso gepflegt werden wie der Rechner
der Wache. Gespeichert wird dort nichts.

**Empfohlener zusätzlicher Weg:** Die TLS-Verbindung ungeöffnet bis zum Rechner
der Wache durchreichen, sodass erst Caddy dort entschlüsselt. Anleitung,
Abnahme und Grenzen: [TLS-BIS-ZUR-WACHE.md](TLS-BIS-ZUR-WACHE.md). Der hier
beschriebene Aufbau bleibt als Rückweg und einfache Variante gültig.

## Grenzen dieses Aufbaus

> Die Roadmap verlangt vor jeder Erreichbarkeit aus dem Internet einen externen
> Penetrationstest (R-015). Er steht noch aus. Dieser Aufbau ist deshalb ein
> **Test mit Testdaten**, kein Pilot und kein Echtbetrieb.

- Nur Testkonten und erfundene Daten. Keine Personal-, Patienten- oder
  Einsatzdaten.
- Der zweite Faktor ist freiwillig, aber für alle **empfohlen**, für Master-Admins
  dringend. Ohne ihn genügt bei einem Mitglied der Zugriff auf das hinterlegte Postfach,
  um das Konto zu übernehmen („Passwort vergessen?“). Ein Master-Admin ohne zweiten Faktor
  bekommt kein Einmalpasswort: Bei vergessenem Passwort hilft nur, wer den Server betreibt.
- Der Ende-zu-Ende-Chat ist noch nicht extern
  abgenommen (R-020): aus oder nur mit Testnachrichten.
- Papier bleibt führend. Fällt der Rechner, das WLAN der Wache oder der
  öffentliche Server aus, ist Staffeta weg.
- Vor echten Beschäftigtendaten: Interessenvertretung, Datenschutz und die
  [Go-live-Checkliste](GO-LIVE-CHECKLIST.md).

Version **0.29.0 oder neuer** verwenden; ältere enthalten eine Lücke bei Passkeys
(siehe [REVIEW-2026-12-24.md](REVIEW-2026-12-24.md), SEC-1).

## 1. DNS

Beim Anbieter von `staffeta.de` einen Eintrag `cloud` anlegen, der auf den
öffentlichen Server zeigt: `A` mit dessen IPv4 und, falls vorhanden, `AAAA` mit
der IPv6. Prüfen: `dig +short cloud.staffeta.de`.

## 2. Rechner der Wache vorbereiten (Lenovo)

Ubuntu LTS mit Festplattenverschlüsselung installieren. Das bedeutet: Nach jedem
Neustart muss jemand vor Ort das Kennwort mit einer USB-Tastatur eingeben, auch nach
einem Stromausfall.

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y unattended-upgrades curl git
sudo timedatectl set-timezone Europe/Berlin
# Nie schlafen, auch nicht bei zugeklapptem Deckel
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
sudo mkdir -p /etc/systemd/logind.conf.d
printf '[Login]\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\n' \
  | sudo tee /etc/systemd/logind.conf.d/staffeta.conf
```

Im BIOS „nach Stromausfall einschalten“ aktivieren, falls vorhanden. LAN-Kabel
statt WLAN verwenden. Docker nach der
[offiziellen Anleitung](https://docs.docker.com/engine/install/ubuntu/)
installieren (Paketquelle von Docker, nicht das Snap-Paket).

## 3. Staffeta installieren

```bash
curl -fsSLO https://raw.githubusercontent.com/Katschko-IT/Rettungswache-Wachbuch/main/install.sh
sudo sh install.sh --mode proxy --domain cloud.staffeta.de \
  --dir /opt/wachbuch --name "Testwache" --auto-update sicherheit
```

`--mode proxy` setzt HTTPS-Cookies, Proxy-Vertrauen, erlaubte Hosts und Passkeys
für `cloud.staffeta.de`. Staffeta lauscht weiter nur auf `127.0.0.1:8090`; im
WLAN der Wache ist der Rechner nicht als Webserver sichtbar.

Prüfen, ob Staffeta läuft:

```bash
curl -fsS http://127.0.0.1:8090/healthz/
```

### Zwei-Faktor-Pflicht (freiwillig, auch später)

Ohne weiteres Zutun wählt jede Person selbst. Soll der zweite Faktor für alle Pflicht
werden, das Häkchen unter **Verwaltung → Zwei-Faktor-Pflicht** setzen. Wer noch keinen hat,
wird dann beim nächsten Seitenaufruf zur Einrichtung geführt; Apps solcher Konten bleiben
bis dahin gesperrt.

Alternativ fest auf dem Server; dann lässt sich die Pflicht in der Verwaltung nicht
abschalten:

```bash
cd /opt/wachbuch
sudo sed -i '/^MFA_REQUIRED=/d' .env
echo 'MFA_REQUIRED=true' | sudo tee -a .env
sudo ./staffeta start
```

Wer die Pflicht nach einer früheren Fassung dieser Anleitung eingeschaltet hat und sie nicht
mehr will: denselben Weg mit `MFA_REQUIRED=false` gehen und das Häkchen prüfen.

**Den Einrichtungscode noch nicht weitergeben** und den Assistenten erst in
Schritt 6 ausfüllen.

## 4. Tailscale

Auf **beiden** Rechnern [Tailscale installieren](https://tailscale.com/download/linux).
Zuerst in der Admin-Konsole unter „Access controls“ die Regeln setzen:

```json
{
  "tagOwners": {
    "tag:staffeta-wache": ["autogroup:admin"],
    "tag:staffeta-proxy": ["autogroup:admin"]
  },
  "grants": [
    { "src": ["tag:staffeta-proxy"], "dst": ["tag:staffeta-wache"], "ip": ["tcp:8090"] },
    { "src": ["autogroup:admin"], "dst": ["tag:staffeta-wache"], "ip": ["tcp:22"] }
  ]
}
```

**Wichtig:** Regeln addieren sich. Die voreingestellte Regel „alles darf alles“
(`"src": ["*"], "dst": ["*"], "ip": ["*"]`) muss weg, sonst wirkt die
Einschränkung nicht. Hast du weitere Geräte im Tailnet, brauchen sie danach eigene
Regeln. Übernimm sie, bevor du die Standardregel löschst.

```bash
# Lenovo
sudo tailscale up --advertise-tags=tag:staffeta-wache
sudo tailscale serve --bg --tcp=8090 tcp://localhost:8090
tailscale serve status
tailscale ip -4          # diese Adresse kommt in das Caddyfile

# öffentlicher Server
sudo tailscale up --advertise-tags=tag:staffeta-proxy
curl -fsS -H 'Host: cloud.staffeta.de' -H 'X-Forwarded-Proto: https' \
  http://<Tailscale-Adresse des Lenovo>:8090/healthz/
```

`serve` macht den Port nur im Tailnet sichtbar. **Nicht `tailscale funnel`
verwenden**: Das würde ihn am Proxy vorbei ins Internet stellen. Mit `--bg` bleibt
die Weiterleitung nach einem Neustart bestehen. Der Schlüssel getaggter Geräte
läuft in der Voreinstellung nicht ab.

## 5. Caddy auf dem öffentlichen Server

Vorlage: [`deploy/tailscale/Caddyfile`](../deploy/tailscale/Caddyfile). Läuft dort
schon ein Caddy, nur den Block `cloud.staffeta.de { … }` übernehmen und die
Adresse hinter `reverse_proxy` ersetzen.

**Caddy 2.10 oder neuer** ist nötig (`caddy version`). Eine ältere Fassung bricht mit
„curve not supported: 'x25519mlkem768'“ ab. Am besten aktualisieren; sonst im `tls`-Block die
Zeile ersetzen, dann ohne Schutz vor späteren Quantencomputern:

```caddy
curves secp256r1 secp384r1
```

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -fsS https://cloud.staffeta.de/healthz/
```

Läuft dort nginx, gilt das Beispiel in
[DEPLOYMENT.md](DEPLOYMENT.md#eigener-proxy) mit der Tailscale-Adresse statt
`127.0.0.1`. Entscheidend ist `proxy_set_header X-Forwarded-For $remote_addr;`:
Der Wert wird überschrieben, nicht angehängt.

## 6. Ersteinrichtung

1. `https://cloud.staffeta.de/setup/` öffnen, Code aus `sudo ./staffeta setup-code`
   eingeben, Testwache und Master-Admin anlegen. Zügig erledigen: Bis dahin ist der
   Assistent öffentlich erreichbar, geschützt nur durch den Code.
2. Als Master-Admin den zweiten Faktor einrichten (dringend empfohlen, **Mein Konto →
   Zwei-Faktor / Passkeys**), am besten Authenticator-App und Passkey. Das Häkchen für die
   Pflicht im Assistenten ist nicht vorbelegt.
3. Der Chat ist eingeschaltet und darf für Testnachrichten an bleiben. Bilder und Videos
   schaltet der Master-Admin in den Einstellungen der Wache eigens ein.
4. Testkonten je Rolle anlegen und einladen.

## 7. E-Mail-Versand einrichten und testen

Nötig für „Passwort vergessen?“. Ohne E-Mail zeigt der Master-Admin im Teambereich
ein Einmalpasswort an und gibt es persönlich weiter.

1. Ein eigenes Postfach oder einen SMTP-Zugang beim Mail-Anbieter anlegen, z. B.
   `staffeta@…`. Dort SPF und DKIM für die Absenderdomain einschalten, sonst landen die
   E-Mails im Spam. Der Anbieter sieht die Einmalpasswörter: nur mit Vertrag zur
   Auftragsverarbeitung.
2. **Verwaltung → Anbindungen** öffnen und Server, Port 587, Benutzer, Passwort und
   Absender eintragen. Alternativ `EMAIL_HOST` und die folgenden Werte in der `.env`; sie
   haben Vorrang und brauchen danach `sudo ./staffeta start`.
3. **Mein Konto → Profil:** eigene E-Mail-Adresse hinterlegen, dann unter Anbindungen
   **Test-E-Mail an mich senden**.
4. Ein Testkonto mit eigener Adresse nehmen, abmelden, auf der Anmeldeseite **Passwort
   vergessen?** wählen. Die E-Mail kommt meist in unter einer Minute. Prüfen:
   - Das alte Passwort funktioniert noch, solange das Einmalpasswort nicht benutzt ist.
   - Nach Anmeldung mit Einmalpasswort (und zweitem Faktor, falls eingerichtet) öffnet sich direkt „Passwort“.
   - Eine erfundene Adresse bekommt dieselbe Antwort auf der Seite.
5. Kommt nichts an: Spam-Ordner prüfen, dann
   `sudo docker compose logs --tail 50 notify-worker`. Das Protokoll nennt nur die
   Fehlerart, nie Adresse oder Einmalpasswort.

Jede Person braucht eine eigene Adresse. Bei einem gemeinsamen Postfach für mehrere
Konten geht kein Einmalpasswort hinaus.

## 8. Zugang für die Testenden

| Gerät | Weg |
| --- | --- |
| Browser | `https://cloud.staffeta.de` |
| Bildschirm des Lenovo, Tablet, Fernseher | [Wachenterminal auf dem Ubuntu-Rechner](WACHENTERMINAL-UBUNTU.md): Vollbild nach dem Einschalten, entsperrt mit dem Wachen-Code |
| Android | `https://app.katschko.de/staffeta/` öffnen, APK installieren, Serveradresse eingeben oder QR-Code aus **Mein Konto → App-Tokens** scannen. Updates bietet die App selbst an. |
| iPhone, sofort | Safari → `https://cloud.staffeta.de` → Teilen → **Zum Home-Bildschirm** |
| iPhone, App | über TestFlight, sobald das Apple-Developer-Konto steht (Client-Repository, `docs/IOS-TESTFLIGHT.md`) |

Konten **ohne** zweiten Faktor melden sich in der App mit Benutzername und Passwort an.
Konten **mit** zweitem Faktor nehmen den QR-Code unter **Mein Konto → Handy verbinden** oder
einen App-Token; Benutzername und Passwort allein lehnt der Server dort ab. Gilt die Pflicht,
braucht jede Person zuerst im Browser einen zweiten Faktor.

Push bei geschlossener App braucht ein Firebase-Projekt, für iPhones einen
Apple-Schlüssel, und das Push-Relay (Client-Repository, `docs/PUSH.md`). Ohne Push lädt
eine offene Unterhaltung alle 15 Sekunden nach.

## 9. Überwachung und Datensicherung

```bash
sudo git clone https://github.com/Katschko-IT/Rettungswache-Wachbuch /root/wachwerk-src
sudo sh /root/wachwerk-src/deploy/lan/setup-monitoring.sh --dir /opt/wachbuch \
  --ping-url https://hc-ping.com/<uuid>
```

Die Ping-Adresse (z. B. ein Konto bei healthchecks.io) meldet auch, wenn der
Rechner ganz aus ist. Zusätzlich `https://cloud.staffeta.de/healthz/` von außen
überwachen, denn die Prüfung auf dem Lenovo sieht weder Tailscale noch Caddy.

Staffeta sichert die Datenbank täglich auf dieselbe Platte. Dazu gehört eine
**Kopie auf ein zweites Gerät**
([BETRIEB-PI-LAN.md](BETRIEB-PI-LAN.md#kopie-außer-haus-und-wiederherstellung))
und eine getrennt verwahrte Kopie von `/opt/wachbuch/.env`. Ohne sie ist eine
Sicherung nicht vollständig lesbar.

## 10. Abnahme vor der ersten Einladung

- [ ] `https://cloud.staffeta.de/healthz/` antwortet, `http://` leitet auf HTTPS um
- [ ] Vom Handy im Mobilfunk: `http://<öffentliche IP der Wache>:8090` antwortet nicht
- [ ] Ein anderes Gerät im Tailnet erreicht Port 8090 des Lenovo **nicht**
- [ ] Alle Master-Admins haben einen zweiten Faktor (Verwaltung → Einrichtung: „Zweiter Faktor“)
- [ ] Ein Testkonto ohne zweiten Faktor sieht nach der Anmeldung die Empfehlung; „Später“
      legt sie weg, unter Mein Konto bleibt sie
- [ ] Dasselbe Konto meldet sich in der App mit Benutzername und Passwort an
- [ ] Nur mit eingeschalteter Pflicht: Anmeldung ohne zweiten Faktor führt zur Einrichtung,
      nicht in die Wache
- [ ] Zehn falsche Anmeldungen von einem Handy sperren ein zweites Handy in einem
      anderen Netz nicht aus (sonst kommt die echte IP-Adresse nicht an)
- [ ] Mangel mit Foto über Web und App
- [ ] Lenovo neu starten: Staffeta ist danach ohne Handgriff wieder erreichbar
      (bis auf das Kennwort der Festplatte)
- [ ] Netzwerkkabel ziehen: cloud.staffeta.de zeigt den Hinweis auf die Papier-Formulare
- [ ] Sicherung in einer getrennten Datenbank wiederhergestellt

## Abschalten

`sudo tailscale serve --tcp=8090 off` auf dem Lenovo trennt den Zugang von außen
sofort. Daten und lokaler Betrieb bleiben erhalten.
