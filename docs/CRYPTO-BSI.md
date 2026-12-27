# Kryptografie nach BSI-Empfehlungen (öffentliche Verwaltung)

Stand: 25. Dezember 2026 (Server 0.30).

Referenz: [BSI TR-02102](https://www.bsi.bund.de/DE/Themen/Unternehmen-und-Organisationen/Standards-und-Zertifizierung/Technische-Richtlinien/TR-nach-Thema-sortiert/tr02102/tr02102_node.html)
Teil 1 (Verfahren und Schlüssellängen) und Teil 2 (TLS), jeweils Version **2026-01**.

Dieses Dokument ist **keine Zertifizierung**, sondern die produktseitige
Zuordnung gängiger Verfahren für selbst gehostete Wachbuch-Instanzen
(kommunal / öffentlicher Rettungsdienst).

## Kurzprofil

| Einsatz | Verfahren | Parameter | Stand der Richtlinien 2026-01 |
| --- | --- | --- | --- |
| Transport zum Proxy | TLS **1.3**, mindestens 1.2 | AES-GCM, Forward Secrecy | TR-02102-2 empfiehlt TLS 1.3 (2032+), TLS 1.2 nur bis Ende 2031; Ausnahmen unter [Transport](#transport-betreiberpflicht) |
| Nachrichten im Chat | **AES-256-GCM** | 256 Bit | empfohlen |
| Schlüsselaustausch im Chat | **ECDH P-256** (secp256r1) | 256 Bit | empfohlen, aber ohne quantensicheres Verfahren daneben nur **bis Ende 2031** |
| Schlüsselableitung | **HKDF-SHA-256** | – | empfohlen (Teil 1, B.1.1) |
| Privater Chat-Schlüssel | **Argon2id** -> AES-256-GCM | 64 MiB, 3 Durchläufe, 4 Bahnen, Salt 16 Byte | Argon2id empfohlen (Teil 1, B.1.2), wenn keine Sicherheitshardware rechnet; die Parameter nennt das BSI nicht, sie stammen aus RFC 9106 |
| Privater Chat-Schlüssel, noch nicht umgestellt | PBKDF2-SHA-256 -> AES-256-GCM | 600.000 Runden | PBKDF2 steht **nicht** in TR-02102-1 |
| Anmelde-Passwörter | **Argon2id** (Django), PBKDF2 nur zum Prüfen alter Hashes | Django-Voreinstellung | Argon2id empfohlen |
| TOTP-Geheimnisse in der Datenbank | **AES-256-GCM** (Schlüssel über HKDF) | 256 Bit | empfohlen |
| App-Tokens | SHA-256-Hash in der Datenbank | – | nur zum Vergleichen |
| Zufall | Zufallsgenerator des Systems (`secrets`, Web Crypto) | – | Die Richtlinie stellt eigene Anforderungen an Zufallsgeneratoren; nicht nachgewiesen |

**Nicht in den Richtlinien aufgeführt**, aber im Einsatz oder möglich:

- `x25519mlkem768` und `X25519` als Schlüsselaustausch in TLS,
- ChaCha20-Poly1305, das Geräte ohne AES-Hardware in TLS 1.3 aushandeln können,
- WireGuard (Tailscale) zwischen öffentlichem Server und Wache; es nutzt X25519 und
  ChaCha20-Poly1305.

Nicht aufgeführt heißt nicht unsicher, aber wer nur aufgeführte Verfahren zulässt, muss
diese Teile anders bauen. Zulässige Aussage: „orientiert sich an BSI TR-02102“, nicht
„BSI-konform“.

### Umstellung auf Argon2id

Seit 0.30 ([ADR-0006](adr/0006-argon2id-fuer-die-chat-passphrase.md)): Neue Schlüssel
entstehen mit Argon2id. Alte stellt der Browser oder die App 1.4 still um, sobald jemand
mit der Passphrase entsperrt. Offen bleibt PBKDF2 bei Personen, die nie entsperren oder nur
per Biometrie, bei gültigem App-Token bis zur Passphrase in App 1.4 (die Passphrase im
Browser reicht dann nicht) und in alten Sicherungen. Stand prüfen:

```bash
python manage.py shell -c "from core.models import UserCryptoIdentity as U; print(U.objects.filter(kdf='pbkdf2-sha256').count(), 'von', U.objects.count(), 'noch PBKDF2')"
```

Argon2id bremst das Durchprobieren gestohlener Datenbanken. Eine schwache Passphrase macht
es nicht stark.

Im Browser rechnet `core/static/core/argon2_worker.js` (`@noble/hashes`, MIT) ohne
WebAssembly und ohne gelockerte CSP. Nachbauen und vergleichen:
`sh scripts/argon2_worker/build.sh --check`; die CI macht das bei jedem Lauf. Gemeinsamer Prüfwert für Server, Web und App:
Passphrase `korrekt pferd batterie`, Salt 16-mal `0x07`, 64 MiB, 3 Durchläufe, 4 Bahnen,
32 Byte:

```text
385de689510bf26ea78b1af495726ea2513031efacb9083ce11614ff86138a27
```

## Chat / Privat / Post

- Der Browser verschlüsselt Nachrichten vor dem Versand.
- Der Server speichert Ciphertext und Key-Wraps (`A256GCM+ECDH-ES`).
- Private Keys liegen passphrase-umschlossen auf dem Server; der entschlüsselte
  Private Key liegt nach Freigabe nur im Browser, in zwei Hälften: `sessionStorage`
  enthält ihn überlagert mit gleich vielen Zufallsbytes, die Zufallsbytes stehen in
  `window.name`. Browser schreiben `sessionStorage` auf die Festplatte und lassen es
  dort auch nach dem Löschen eine Zeit lang lesbar; die zweite Hälfte landete im Test
  mit Chromium nicht dort. „Sperren“ und Abmelden löschen beide.
- Neue Passphrasen: mindestens 14 Zeichen, nicht bekannt, nicht der eigene Name;
  auf Wunsch sechs zufällige Wörter aus 2048 (66 Bit). Wer die Passphrase vergisst,
  verliert die alten Nachrichten; niemand kann sie wiederherstellen.
- Lesbarer Text wird auf jedem Sendeweg abgewiesen.
- Wachenchat und Gruppen verschlüsseln den Nachrichtenschlüssel einzeln für jede
  Person, die der Server für die Unterhaltung nennt und die einen Schlüssel hat.
  Wer später dazukommt, kann ältere Nachrichten nicht lesen. Wer entfernt wird,
  bekommt vom Server nichts mehr; schon Gelesenes holt das nicht zurück.
- Unverschlüsselt bleiben Gruppenname, Mitgliederliste, Absender, Zeit und Größe.
- Ein passiver Datenbank- oder Backupzugriff liefert keine Klartexte ohne die
  Passphrase beziehungsweise den entschlüsselten privaten Schlüssel.
- Rollen und Admin-Oberflächen erhalten keine Funktion zum Entschlüsseln
  fremder Nachrichten.

## Bedrohungsmodell und klare Grenze

Die heutige Web-PWA ist **nicht** gegen einen aktiv böswilligen oder vollständig
kompromittierten Anwendungsserver abgesichert. Der Server liefert JavaScript,
Schlüsselverzeichnis und Weboberfläche aus. Ein Angreifer mit Kontrolle über
diese Auslieferung könnte zukünftigen Clientcode oder öffentliche Schlüssel
verändern.

Nicht vorhanden sind derzeit:

- Key Transparency oder extern nachvollziehbares Schlüsselverzeichnis
- unabhängig ausgelieferter und reproduzierbar signierter Client als
  zwingender Kommunikationsweg
- Signatur des Absenders: Ein veränderter Server könnte Nachrichten in fremdem
  Namen einstellen

Web und App merken sich bekannte und bestätigte Sicherheitsnummern und senden nach
einem Schlüsselwechsel erst nach einer Entscheidung des Nutzers
([ADR-0004](adr/0004-schluesselvertrauen-im-chat.md)). Im Web kommt auch diese
Prüfung vom Server; verlässlicher ist sie in der installierten App.

Daher lautet das belastbare Schutzversprechen: **clientseitig verschlüsselte
Speicherung gegen passive Einsicht in Datenbank und Backups**, nicht Schutz vor
einem aktiv kompromittierten Serverbetreiber. Folgearbeit steht als R-020 in der
[`REMEDIATION-ROADMAP-2026-08.md`](REMEDIATION-ROADMAP-2026-08.md).

## Transport (Betreiberpflicht)

TLS endet am Reverse-Proxy. Die Caddy-Vorlagen unter `deploy/` legen fest:

- TLS 1.3 und 1.2, nichts Älteres,
- für TLS 1.2 nur ECDHE mit AES-GCM,
- Schlüsselaustausch `x25519mlkem768`, `secp256r1`, `secp384r1`.

Dazu gehören `SECURE_COOKIES=true` und HSTS (setzt die Anwendung).

Caddy (`x25519mlkem768` braucht Version 2.10 oder neuer):

```caddy
wache.example.org {
	tls {
		protocols tls1.2 tls1.3
		ciphers TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384 TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384 TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256 TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256
		curves x25519mlkem768 secp256r1 secp384r1
	}
	reverse_proxy 127.0.0.1:8090
}
```

Soll TLS nicht schon auf dem öffentlichen Server enden, reicht HAProxy die
Verbindung an einen Caddy auf dem Rechner der Wache durch:
[TLS-BIS-ZUR-WACHE.md](TLS-BIS-ZUR-WACHE.md).

nginx (Ausschnitt; `X25519MLKEM768` braucht OpenSSL 3.5 oder neuer):

```nginx
ssl_protocols TLSv1.2 TLSv1.3;
ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384;  # nur TLS 1.2
ssl_ecdh_curve prime256v1:secp384r1;  # ab OpenSSL 3.5 besser: X25519MLKEM768:prime256v1:secp384r1
```

Abweichungen von TR-02102-2 (2026-01):

- `x25519mlkem768` verbindet X25519 mit ML-KEM-768 und schützt auch gegen später gebaute
  Quantencomputer. Aufgeführt ist es nicht. Das BSI will `SecP256r1MLKEM768` und
  `SecP384r1MLKEM1024` empfehlen, sobald der RFC da ist; Caddy 2.11 bietet sie nicht an.
  Wer strikt nur Aufgeführtes will, streicht `x25519mlkem768` und verliert diesen Schutz.
- Die Verfahren von TLS 1.3 lassen sich in Caddy nicht einstellen. Bietet ein Gerät nur
  ChaCha20-Poly1305 an oder zieht es vor, weil ihm AES-Hardware fehlt, wird es benutzt.
- `deploy/pi/nginx.conf.template` lässt ChaCha20-Poly1305 auch für TLS 1.2 zu, weil ältere
  Raspberry Pi kein AES in Hardware können.

Geräte, die nur X25519 ohne ML-KEM und keine NIST-Kurve können, kommen nicht mehr durch.
Verbreitete Browser und die App können P-256. Prüfen, was ausgehandelt wird:

```bash
openssl s_client -connect cloud.staffeta.de:443 -tls1_3 </dev/null | grep -E "New,|Temp Key|group"
```

## Was bewusst nicht Produkt-Scope ist

- VS-NfD / Geheimschutz-Freigaben
- Quantensicherer Schlüsselaustausch im Chat: Nachrichten nutzen nur ECDH P-256. Das BSI
  empfiehlt klassische Verfahren allein nur noch bis Ende 2031; bis dahin braucht der Chat
  ein neues Nachrichtenformat. Mitgeschnittenes ließe sich später entschlüsseln.
- Brainpool-Kurven (in Browsern kaum verfügbar; P-256 ist ebenfalls aufgeführt)

## Verwandte Docs

- [`SECURITY-PRIVACY.md`](SECURITY-PRIVACY.md)
- [`COMPLIANCE.md`](COMPLIANCE.md)
- [`ASVS-L2.md`](ASVS-L2.md)
- [`OPERATIONS.md`](OPERATIONS.md)
