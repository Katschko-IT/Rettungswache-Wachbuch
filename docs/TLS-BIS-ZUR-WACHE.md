# TLS bis zur Wache: öffentlicher Server reicht nur noch durch

Ergänzender, empfohlener Weg zum
[Testbetrieb über Tailscale](TESTBETRIEB-TAILSCALE.md). Bisher endete HTTPS auf
dem öffentlichen Server; der sah damit alles im Klartext, auch Passwörter und
App-Tokens. Jetzt reicht der öffentliche Server die TLS-Verbindung für
`cloud.staffeta.de` ungeöffnet durch, erst Caddy auf dem Rechner der Wache
entschlüsselt. Der bisherige Aufbau bleibt gültig und ist der Rückweg.

```text
Browser / Android / iPhone
        │  HTTPS, Let's Encrypt (Schlüssel nur auf dem Rechner der Wache)
        │  SNI cloud.staffeta.de
        ▼
öffentlicher Server: HAProxy auf :443 (TCP, entschlüsselt nicht)
        │  Tailscale (WireGuard), TCP 8443, PROXY-Protokoll v2
        ▼
Lenovo: tailscale serve --tcp=8443 → 127.0.0.1:8443
        → Caddy (Compose-Dienst caddy, nur Loopback) → web:8000 → Staffeta

Andere Namen (staffeta.de, www, demo, …):
HAProxy :443 → 127.0.0.1:8443 → Caddy auf dem öffentlichen Server (wie bisher)
```

## Was der öffentliche Server danach noch sieht

- den Namen `cloud.staffeta.de` im SNI des TLS-ClientHello (HAProxy muss danach
  auswählen; bei anderen Namen deren Namen),
- IP-Adressen und Ports von Client und Gegenstelle,
- Beginn, Dauer und Ende der Verbindungen,
- Anzahl und Größe der Pakete/TLS-Datensätze (Verkehrsanalyse, z. B. Nutzung
  nach Tageszeit).

**Nicht** mehr sieht er HTTP-Anfragen, Pfade, Header, Cookies, Passwörter,
App-Tokens, Chat-Inhalte oder Formulardaten; diese sind TLS-geschützt und werden
erst auf der Wache entschlüsselt. Auch das Serverzertifikat für
`cloud.staffeta.de` wird nur auf der Wache erzeugt und liegt dort.

Er kann weiter den Verkehr blockieren, umleiten oder die Erreichbarkeit stören
und die Metadaten auswerten. Ohne die CAA-Einträge unten könnte jemand, der den
öffentlichen Server übernimmt, sich selbst ein Zertifikat für
`cloud.staffeta.de` ausstellen lassen und die Verbindung dann doch entschlüsseln.
Die anderen Seiten (`staffeta.de`, `www`, `demo`) enden wie bisher auf dem
öffentlichen Server; dort ändert sich nichts an dessen Einsicht.

## Voraussetzungen

- Der [Testbetrieb über Tailscale](TESTBETRIEB-TAILSCALE.md) ist eingerichtet
  (DNS, Tailscale, Server der Wache, Ersteinrichtung).
- Öffentlicher Server: Caddy ab 2.10 (2.11.7 wie im Compose-Image), Zugang als
  root, `haproxy` aus der Paketquelle (Debian/Ubuntu), Port 80 und 443 öffentlich
  (IPv4; IPv6 wird mitbedient, ein AAAA-Eintrag ist optional), Port 8443
  **nicht** in der Firewall freigegeben.
- Rechner der Wache: Docker Compose **ab 2.24.4** (für `profiles: !reset []` in
  der Override-Datei), Festplattenverschlüsselung, Zugang als root.
- DNS-Zone von `staffeta.de` **nicht** vom öffentlichen Server aus änderbar
  (sonst kann ein Angreifer dort CAA wieder entfernen).
- Zugang zur Tailscale-Admin-Konsole für die Regel `tcp:8443`.
- Sicherung von `.env` und `caddy-data` auf dem Rechner der Wache.

## Dateien

| Datei | Zweck |
| --- | --- |
| [`deploy/tailscale/haproxy.cfg`](../deploy/tailscale/haproxy.cfg) | HAProxy auf dem öffentlichen Server: SNI-Auswahl, Durchreichung, `send-proxy-v2` |
| [`deploy/tailscale/Caddyfile.oeffentlich`](../deploy/tailscale/Caddyfile.oeffentlich) | Beispiel für Caddy auf dem öffentlichen Server (`https_port 8443`, Loopback, PROXY-Protokoll nur am HTTPS) |
| [`deploy/tailscale/Caddyfile.wache`](../deploy/tailscale/Caddyfile.wache) | Caddy auf dem Rechner der Wache (Let's Encrypt nur per TLS-ALPN-01) |
| [`deploy/tailscale/compose.override.yml`](../deploy/tailscale/compose.override.yml) | Einhangung des Wachen-Caddyfiles, `profiles: !reset []` |

## Umstellung in Schritten

Die Umstellung unterbricht `cloud.staffeta.de` kurz: beim Wechsel von Caddy auf
den öffentlichen Port 443 zu HAProxy und bis das Zertifikat auf der Wache
ausgestellt ist (meist unter einer Minute). Vorher den alten Weg einmal prüfen.

### 0. Ausgangslage sichern

Auf dem öffentlichen Server:

```bash
sudo mkdir -p /root/tls-umstellung
sudo cp -a /etc/caddy/Caddyfile /root/tls-umstellung/Caddyfile.alt
sudo systemctl cat caddy > /root/tls-umstellung/caddy-unit.txt
```

Auf dem Rechner der Wache:

```bash
cd /opt/wachbuch
sudo mkdir -p /root/tls-umstellung
sudo cp -a .env /root/tls-umstellung/env.alt
sudo cp -a compose.yml /root/tls-umstellung/compose.yml.alt
if [ -f compose.override.yml ] && [ ! -f /root/tls-umstellung/compose.override.yml.alt ]; then
  sudo cp -a compose.override.yml /root/tls-umstellung/compose.override.yml.alt
fi
sudo tailscale serve status > /root/tls-umstellung/tailscale-serve.alt
curl -fsS https://cloud.staffeta.de/healthz/
```

Prüfen: `healthz` antwortet, und die Sicherungen stehen unter
`/root/tls-umstellung/`.

### 1. Rechner der Wache: Caddy auf 8443 vorbereiten

> **Schritte 1 bis 4 am Stück ausführen.** Sobald der Caddy auf der Wache
> startet, versucht er schon, per TLS-ALPN-01 ein Zertifikat zu holen; solange
> die Durchreichung fehlt, scheitern diese Versuche. Sie zählen bei Let's
> Encrypt gegen die Grenze von **5 fehlgeschlagenen Autorisierungen je Domain
> und Konto pro Stunde** (Stand der
> [Rate-Limits](https://letsencrypt.org/docs/rate-limits/)). Deshalb die
> Umstellung zügig hintereinander ausführen und nicht tagelang halb umgestellt
> stehen lassen.

Dateien aus dem Repository in den Installationsordner kopieren (`<repo>` ist der
Pfad zum Checkout bzw. entpackten Release). Eine schon vorhandene
`compose.override.yml` nicht überschreiben, sondern sichern und den Block
`services.caddy` darin ergänzen:

```bash
cd /opt/wachbuch
sudo install -d deploy/tailscale
sudo install -m 0644 <repo>/deploy/tailscale/Caddyfile.wache deploy/tailscale/Caddyfile.wache
if [ -f compose.override.yml ]; then
  [ -f /root/tls-umstellung/compose.override.yml.alt ] \
    || sudo cp -a compose.override.yml /root/tls-umstellung/compose.override.yml.alt
  echo "compose.override.yml vorhanden: Block services.caddy aus der Vorlage ergänzen"
else
  sudo install -m 0644 <repo>/deploy/tailscale/compose.override.yml compose.override.yml
fi
```

Steht in `.env` eine Zeile `COMPOSE_FILE=` (z. B. bei `install.sh --build`:
`compose.yml:compose.build.yml`), liest Compose `compose.override.yml` nicht von
selbst. Dann die Datei dort anhängen, sofern sie noch nicht steht:

```bash
if grep -q '^COMPOSE_FILE=' .env && ! grep -q '^COMPOSE_FILE=.*compose.override.yml' .env; then
  sudo sed -i 's/^COMPOSE_FILE=.*/&:compose.override.yml/' .env
fi
```

In `.env` Bindung und Ports setzen (`HTTP_REDIRECT_PORT` nur lokal, darum ein
freier Port; 8080 ist ein Beispiel):

```bash
sudo sed -i '/^HTTPS_BIND_ADDRESS=/d; /^HTTPS_PORT=/d; /^HTTP_REDIRECT_PORT=/d' /opt/wachbuch/.env
printf 'HTTPS_BIND_ADDRESS=127.0.0.1\nHTTPS_PORT=8443\nHTTP_REDIRECT_PORT=8080\n' \
  | sudo tee -a /opt/wachbuch/.env >/dev/null
sudo chmod 600 /opt/wachbuch/.env
```

Die Override-Datei nimmt `caddy` mit `profiles: !reset []` aus dem Profil
`https`. So bleibt der Dienst auch dann aktiv, wenn `install.sh` in der
Betriebsart `proxy` `COMPOSE_PROFILES` leer hält oder bei geänderter Adresse
`https` zurücksetzt; die Ports in `.env` bleiben dabei erhalten.

Starten und prüfen. Ohne Profil `https` in `.env` muss `caddy` trotzdem
erscheinen, weil die Override-Datei das Profil zurücksetzt:

```bash
cd /opt/wachbuch
docker compose version          # muss 2.24.4 oder neuer sein
sudo docker compose config --format json | jq '.services.caddy | {profiles, ports, volumes}'
sudo ./staffeta start
sudo docker compose ps caddy
sudo ss -ltn 'sport = :8443 or sport = :8080'
curl -fsS https://cloud.staffeta.de/healthz/
```

Erwartet: `caddy` läuft, `host_ip` ist beide Male `127.0.0.1` (published 8443
und 8080), eingehängt ist `deploy/tailscale/Caddyfile.wache`, und `ss` zeigt
keine Bindung an `0.0.0.0` oder `*`. Die Logs (`sudo docker compose logs caddy`)
dürfen noch Zertifikatsfehler zeigen, weil die Durchreichung noch fehlt. Der
alte Weg über `https://cloud.staffeta.de` muss weiterhin antworten.

### 2. Tailscale: Port 8443 freigeben

In der Tailscale-Admin-Konsole die bestehende Regel um `tcp:8443` ergänzen;
`tcp:8090` bleibt für den alten Weg und den Rückweg stehen:

```json
{ "src": ["tag:staffeta-proxy"], "dst": ["tag:staffeta-wache"], "ip": ["tcp:8443", "tcp:8090"] }
```

Auf dem Rechner der Wache:

```bash
sudo tailscale serve --bg --tcp=8443 tcp://localhost:8443
sudo tailscale serve status
sudo tailscale ip -4          # diese Adresse kommt in haproxy.cfg
```

Auf dem öffentlichen Server die Verbindung prüfen (nur TCP, noch kein HTTP):

```bash
timeout 3 bash -c '</dev/tcp/<Tailscale-Adresse der Wache>/8443' && echo 8443-erreichbar
curl -fsS https://cloud.staffeta.de/healthz/
```

Erwartet: `8443-erreichbar` und der alte Weg antwortet weiter. `tailscale serve`
reicht rohe TCP-Bytes weiter und fügt kein eigenes PROXY-Protokoll hinzu;
HAProxy schickt es genau einmal am Verbindungsanfang.

### 3. Öffentlicher Server: HAProxy auf 443, Caddy auf 127.0.0.1:8443

HAProxy installieren, Konfiguration einsetzen und die Platzhalter-Adresse
`100.64.0.10` durch die Tailscale-Adresse der Wache ersetzen. Die Vorlage nutzt
`user haproxy`, `group haproxy` und `chroot /var/lib/haproxy` wie das
Debian-Paket und lauscht mit `bind :::443 v4v6` auf IPv4 und IPv6:

```bash
sudo apt-get update && sudo apt-get install -y haproxy
sudo install -m 0644 <repo>/deploy/tailscale/haproxy.cfg /etc/haproxy/haproxy.cfg
sudo sed -i 's/100\.64\.0\.10/<Tailscale-Adresse der Wache>/' /etc/haproxy/haproxy.cfg
sudo haproxy -c -f /etc/haproxy/haproxy.cfg
```

Im `/etc/caddy/Caddyfile`:

1. den bisherigen globalen Block `{ … }` durch den globalen Block aus
   `deploy/tailscale/Caddyfile.oeffentlich` ersetzen (`default_bind 127.0.0.1`,
   `https_port 8443`, `listener_wrappers` mit `proxy_protocol` vor `tls` nur auf
   `127.0.0.1:8443`),
2. den alten Block `cloud.staffeta.de { … }` (aus `deploy/tailscale/Caddyfile`)
   entfernen und aus `Caddyfile.oeffentlich` den Auffangblock `http:// { … }`
   übernehmen,
3. die Blöcke `staffeta.de`, `www.staffeta.de`, `demo.staffeta.de` unverändert
   stehen lassen. `default_bind 127.0.0.1` verschiebt deren HTTPS auf
   `127.0.0.1:8443`. Der Auffangblock `http:// { bind 0.0.0.0 [::]; redir
   https://{host}{uri} permanent }` hält Port 80 auf IPv4 und IPv6 für alle
   Namen offen (auch `cloud`, `demo` und weitere Seiten) und leitet ohne
   Portangabe auf HTTPS um. Caddy beantwortet ACME-HTTP-01 vor jeder Route
   (`HandleHTTPChallenge` in `modules/caddyhttp/server.go`), deshalb bleiben
   Zertifikate und HTTP-01-Erneuerungen der übrigen Seiten erhalten
   (`disable_redirects` schaltet nur die automatischen Umleitungen ab).

Vor dem Umschalten prüfen:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo caddy adapt --config /etc/caddy/Caddyfile --adapter caddyfile 2>/dev/null \
  | jq -r '.apps.http.servers[] | "\(.listen|join(",")) \( [.listener_wrappers[]?.wrapper] | join("+"))"'
```

Erwartet: `127.0.0.1:8443 proxy_protocol+tls` und `0.0.0.0:80,[::]:80` (ohne
`proxy_protocol`). Jetzt umschalten (kurze Unterbrechung):

```bash
sudo systemctl reload caddy
sudo systemctl restart haproxy
```

Danach auf dem Server prüfen:

```bash
sudo ss -ltnp | grep -E ':(80|443|8443)\b'
# 443 -> haproxy (:443 v4v6), 80 -> caddy auf IPv4 und IPv6,
# 127.0.0.1:8443 -> caddy (nicht 0.0.0.0/* und nicht [::])
curl -sI http://cloud.staffeta.de/ | grep -i '^location:'
# Location: https://cloud.staffeta.de/   (ohne :8443)
curl -sI http://staffeta.de/ | grep -i '^location:'
curl -sI http://demo.staffeta.de/ | grep -i '^location:'
curl -sI https://staffeta.de/ | head -n 1
curl -fsS https://demo.staffeta.de/healthz/
```

Von einem **anderen** Rechner (nicht vom Server selbst) die Umleitungen über
IPv4, bei AAAA-Eintrag auch über IPv6, prüfen:

```bash
curl -sI http://staffeta.de/ | grep -i '^location:'
curl -sI http://www.staffeta.de/ | grep -i '^location:'
curl -sI http://demo.staffeta.de/ | grep -i '^location:'
curl -sI http://cloud.staffeta.de/ | grep -i '^location:'
curl -6 -sI http://staffeta.de/ | grep -i '^location:'   # nur mit IPv6
```

Alle Umleitungen müssen `Location: https://<Name>/…` ohne `:8443` liefern.
Außerdem müssen `nc -z -w3 <öffentliche IP> 8443`,
`curl --connect-timeout 3 https://<öffentliche IP>:8443/` und bei IPv6
`curl --connect-timeout 3 https://[<öffentliche IPv6>]:8443/` scheitern.
`https://cloud.staffeta.de` kann bis zum nächsten Schritt vorübergehend einen
TLS-Fehler zeigen.

### 4. Zertifikat auf der Wache holen und alten Schlüssel entfernen

Auf dem Rechner der Wache Caddy neu starten, damit der TLS-ALPN-01-Antrag sofort
läuft, und die Logs bis `certificate obtained successfully` verfolgen:

```bash
cd /opt/wachbuch
sudo docker compose restart caddy
sudo docker compose logs -f --tail 30 caddy
```

Danach prüfen:

```bash
curl -fsS https://cloud.staffeta.de/healthz/
openssl s_client -connect cloud.staffeta.de:443 -servername cloud.staffeta.de </dev/null 2>/dev/null \
  | openssl x509 -noout -subject -issuer -dates -fingerprint -sha256
```

Erwartet: Aussteller Let's Encrypt, Name `cloud.staffeta.de`, gültige Daten.
Der Fingerabdruck muss mit dem Zertifikat in `caddy-data` der Wache
übereinstimmen:

```bash
sudo docker compose exec -T caddy sh -c \
  'cat /data/caddy/certificates/acme-v02.api.letsencrypt.org-directory/cloud.staffeta.de/cloud.staffeta.de.crt' \
  | openssl x509 -noout -fingerprint -sha256
```

Der öffentliche Server hat aus der alten Zeit noch Zertifikat und privaten
Schlüssel für `cloud.staffeta.de` in seinem Caddy-Datenordner. Nur den Ordner
dieser Domain entfernen (andere Seiten behalten ihres), dann Caddy neu laden:

```bash
# Datenordner ggf. mit systemctl cat caddy prüfen; üblich sind die folgenden Pfade.
sudo find /var/lib/caddy /root/.local/share/caddy -path '*cloud.staffeta.de*' -print 2>/dev/null
# gefundenen Ordner .../certificates/acme-v02.api.letsencrypt.org-directory/cloud.staffeta.de entfernen:
sudo rm -rf <gefundener-Ordner>
sudo systemctl reload caddy
sudo find /var/lib/caddy /root/.local/share/caddy -name 'cloud.staffeta.de.key' -print 2>/dev/null
```

Erwartet: Der letzte `find` gibt nichts aus; `openssl s_client` liefert weiter
den Fingerabdruck der Wache. Für einen Rückweg stellt Caddy das Zertifikat dort
neu aus (kurze Wartezeit).

### 5. CAA auf `cloud.staffeta.de` setzen

Erst wenn das Zertifikat läuft, die Kontoadresse aus den Caddy-Daten der Wache
auslesen. Nur das Feld `location` ausgeben; die Kontodateien und Schlüssel nicht
komplett anzeigen:

```bash
sudo docker compose exec -T caddy sh -c \
  'find /data/caddy/acme/acme-v02.api.letsencrypt.org-directory/users -type f -name "*.json" \
   -exec sed -n "s/.*\"location\"[[:space:]]*:[[:space:]]*\"\(https:[^\"]*\)\".*/\1/p" {} \;'
```

Ausgabe ist eine Adresse `https://acme-v02.api.letsencrypt.org/acme/acct/<Nummer>`.
Diese Nummer in der DNS-Verwaltung von `staffeta.de` als CAA für `cloud` eintragen
(nicht auf dem öffentlichen Server, falls die Zone dort liegt):

```text
cloud.staffeta.de.  CAA  0 issue "letsencrypt.org; validationmethods=tls-alpn-01; accounturi=https://acme-v02.api.letsencrypt.org/acme/acct/<Nummer>"
cloud.staffeta.de.  CAA  0 issuewild ";"
```

Prüfen und die Zone absichern:

```bash
dig +short CAA cloud.staffeta.de
dig +short CAA staffeta.de
```

- Die erste Ausgabe zeigt beide Einträge, die zweite bleibt unverändert: CAA
  gilt nur für den Namen, unter dem es steht, und seine Subdomains. Andere
  Seiten wie `staffeta.de`, `www` oder `demo` sind nicht betroffen.
- **DNSSEC** für `staffeta.de` einschalten, damit Antworten nicht unterwegs
  verfälscht werden können.
- Eine **Certificate-Transparency-Überwachung** (z. B. ein Dienst, der neue
  Zertifikate für `cloud.staffeta.de` meldet) als Kontrolle einrichten.

Warum das nötig ist: Wer den öffentlichen Server übernimmt, bekommt den Verkehr
für `cloud.staffeta.de` und könnte dort selbst eine Zertifikatsausstellung
anstoßen. CAA nach RFC 8657 erlaubt nur noch deinem Let's-Encrypt-Konto und nur
die Prüfung `tls-alpn-01`; `issuewild ";"` verbietet Wildcard-Zertifikate. Das
wirkt nur, solange die DNS-Zone nicht vom öffentlichen Server aus änderbar ist.
Reihenfolge: erst Zertifikat holen, dann Kontoadresse lesen (sie entsteht erst
mit der ersten Ausstellung), dann CAA setzen – so blockiert ein Tippfehler nicht
schon die erste Ausstellung. Geht `caddy-data` verloren, entsteht ein neues
Konto mit neuer Nummer; dann CAA auf die neue `accounturi` umstellen, sonst
scheitert die Erneuerung.

### 6. Alten Weg abräumen

Erst nach bestandener Abnahme:

```bash
# auf dem Rechner der Wache
sudo tailscale serve --tcp=8090 off
sudo tailscale serve status
```

In der Tailscale-Admin-Konsole `tcp:8090` aus der Regel entfernen; `tcp:8443`
bleibt. Der Dienst `web` lauscht weiter nur auf `127.0.0.1:8090`; das ist keine
externe Freigabe.

## Sicherung und Rückweg

Auf dem öffentlichen Server liegen die Sicherungen unter
`/root/tls-umstellung/`, auf der Wache ebenfalls. Rückweg in wenigen Befehlen
(kurze Unterbrechung; zuerst die Wache, dann den öffentlichen Server):

```bash
# Rechner der Wache
sudo tailscale serve --bg --tcp=8090 tcp://localhost:8090
# in der Tailscale-Konsole tcp:8090 wieder erlauben
cd /opt/wachbuch
sudo cp /root/tls-umstellung/env.alt .env
sudo cp /root/tls-umstellung/compose.yml.alt compose.yml
if [ -f /root/tls-umstellung/compose.override.yml.alt ]; then
  sudo cp -a /root/tls-umstellung/compose.override.yml.alt compose.override.yml
else
  sudo rm -f compose.override.yml
fi
sudo ./staffeta start

# öffentlicher Server: erst HAProxy stoppen, damit Port 443 frei ist
sudo systemctl stop haproxy
sudo cp /root/tls-umstellung/Caddyfile.alt /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -fsS https://cloud.staffeta.de/healthz/
```

Caddy auf dem öffentlichen Server holt sich das Zertifikat für
`cloud.staffeta.de` beim Rückweg neu (alter Schlüssel wurde in Schritt 4
entfernt); das dauert meist unter einer Minute. Danach optional
`sudo systemctl disable --now haproxy` und `tcp:8443` entfernen.

## Abnahme

- [ ] `https://cloud.staffeta.de/healthz/` antwortet; `http://cloud.staffeta.de`
      leitet auf `https://cloud.staffeta.de/…` ohne Portangabe um.
- [ ] `https://staffeta.de`, `https://www.staffeta.de` und
      `https://demo.staffeta.de` laufen weiter. Von einem anderen Rechner
      liefern `http://staffeta.de/`, `http://www.staffeta.de/`,
      `http://demo.staffeta.de/` und `http://cloud.staffeta.de/` eine
      Umleitung auf `https://…` ohne Portangabe; mit AAAA-Eintrag auch
      `curl -6 http://staffeta.de/`.
- [ ] `openssl s_client -connect cloud.staffeta.de:443 -servername cloud.staffeta.de`
      liefert das Zertifikat von Let's Encrypt; sein Fingerabdruck stimmt mit
      `caddy-data` auf der Wache überein. Auf dem öffentlichen Server findet
      `find … -name 'cloud.staffeta.de.key'` nichts: Der Schlüssel liegt nur auf
      der Wache.
- [ ] Wache-Caddy aus (`sudo docker compose stop caddy`): `cloud.staffeta.de`
      liefert einen sauberen Verbindungs-/TLS-Fehler (keine Auskunft vom
      öffentlichen Server), die anderen Seiten laufen weiter; danach
      `sudo docker compose start caddy`.
- [ ] Zehn falsche Anmeldungen von einem Handy sperren ein zweites Handy in
      einem anderen Netz nicht aus – die echte Client-Adresse kommt an
      (`X-Forwarded-For` setzt Caddy aus der PROXY-Adresse und verwirft
      mitgeschickte Werte).
- [ ] Auf dem öffentlichen Server zeigt `ss -ltn 'sport = :8443'` nur
      `127.0.0.1:8443`, auf der Wache ebenfalls nur `127.0.0.1:8443`. Von einem
      anderen Rechner im LAN und aus dem Internet scheitert ein Zugriff auf
      `<IP>:8443` und `<öffentliche IPv6>:8443` auf beiden Rechnern. Port 80 ist auf IPv4
      und IPv6 öffentlich, Port 443 macht HAProxy auf IPv4 und IPv6; auf
      Port 80 erwartet Caddy kein PROXY-Protokoll.
- [ ] Alle HTTP-Umleitungen (`cloud`, `staffeta.de`, `www`, `demo`) enthalten
      kein `:8443`.
- [ ] CAA-Einträge stehen (`dig +short CAA cloud.staffeta.de`), DNSSEC ist an,
      eine CT-Überwachung meldet neue Zertifikate.
- [ ] Ablauf des Zertifikats wird überwacht (`openssl s_client … | openssl x509
      -noout -enddate` und eine externe Prüfung auf `https://cloud.staffeta.de/healthz/`;
      Caddy erneuert selbst etwa 30 Tage vor Ablauf, braucht dafür aber die
      Erreichbarkeit von HAProxy, Tailscale und Wache).
- [ ] `caddy-data` der Wache wird mit `.env` gesichert (ohne Konto und
      Schlüssel keine Erneuerung; ein neues Konto braucht eine neue CAA-`accounturi`).
- [ ] `sudo tailscale serve status` zeigt kein `tcp:8090` mehr; in der
      Tailscale-Regel steht nur noch `tcp:8443`.
- [ ] Papier bleibt führend und ist den Testenden bekannt: Ist der Rechner der
      Wache aus, gibt es die Hinweisseite vom öffentlichen Server nicht mehr.

## Nachteile und Grenzen

- **Keine Papier-Hinweisseite mehr, wenn der Rechner der Wache aus ist.** Bisher
  konnte der öffentliche Server noch eine Seite mit Hinweis auf die
  Papier-Formulare ausliefern. Nach der Durchreichung kann er das nicht mehr: Ohne
  Gegenstelle scheitert schon der TLS-Handshake, der Browser zeigt einen
  Verbindungsfehler. Die Hinweisseite aus `Caddyfile.wache` erscheint nur, wenn
  Caddy auf der Wache läuft, aber `web` nicht antwortet.
- **Der private Schlüssel liegt auf dem Rechner der Wache.** Deshalb ist die
  Festplattenverschlüsselung dort Pflicht (wie in
  [TESTBETRIEB-TAILSCALE.md](TESTBETRIEB-TAILSCALE.md) beschrieben). Auch
  Sicherungen von `caddy-data` enthalten Zertifikat und Schlüssel; sie gehören
  verschlossen aufbewahrt.
- **Zertifikatserneuerung hängt an der Durchreichung.** HAProxy, Tailscale und
  der Caddy auf der Wache müssen während der Erneuerung erreichbar sein. Ein
  länger ausgeschalteter Rechner der Wache führt irgendwann zum Ablauf des
  Zertifikats; die externe Überwachung muss das melden.
- **Mehr Teile und ein weiterer Ausfallpunkt.** HAProxy, Tailscale-Regel,
  `tailscale serve` und ein zweiter Caddy müssen gepflegt werden. Updates von
  HAProxy und Caddy auf beiden Rechnern sind nötig.
- **Der öffentliche Server bleibt für Verfügbarkeit und Metadaten zuständig.**
  Er sieht Namen, Adressen, Zeiten und Mengen und kann den Verkehr blockieren
  oder umleiten. Dagegen helfen CAA gegen eigene Zertifikate und CT-Überwachung;
  gegen Ausfall nicht.
- **Caddy auf der Wache braucht Docker Compose ab 2.24.4** (wegen
  `profiles: !reset []` in `compose.override.yml`). Ältere Installationen müssen
  Compose zuerst aktualisieren.

## Was das bedeutet und was nicht

Der Weg nutzt übliche, standardkonforme Verfahren: TLS 1.2/1.3 in den Grenzen
von [CRYPTO-BSI.md](CRYPTO-BSI.md) und BSI TR-02102-2 (einschließlich der dort
genannten Abweichungen wie `x25519mlkem768`), WireGuard für die Strecke über
Tailscale und CAA nach RFC 8657. Das ist **keine Zertifizierung** und keine
Aussage „BSI-konform“; belastbar ist nur „orientiert sich an BSI TR-02102“.

Dieser Aufbau ersetzt **nicht** den offenen externen Penetrationstest (R-015 aus
der [Remediation-Roadmap](REMEDIATION-ROADMAP-2026-08.md)), **nicht** die
Datenschutz-Freigabe und **nicht** die [Go-live-Checkliste](GO-LIVE-CHECKLIST.md).
Er ist wie der bisherige Weg ein Testbetrieb mit Testdaten, solange diese
Abnahmen fehlen. TLS bis zur Wache schützt vor Einsicht des öffentlichen
Servers in den Inhalt, nicht vor einem kompromittierten Rechner der Wache,
einem manipulierten Endgerät, DNS-Angriffen ohne DNSSEC oder einer falsch
ausgestellten CA (dafür sind CAA und CT-Kontrolle gedacht). Am Vertrauensmodell
des Ende-zu-Ende-Chats und an der Web-PWA ändert sich nichts: Der Server auf
der Wache liefert weiter Code und Oberfläche aus.
