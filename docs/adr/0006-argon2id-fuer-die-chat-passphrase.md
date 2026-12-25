# ADR-0006: Argon2id für die Chat-Passphrase, feste TLS-Einstellungen

- Status: Angenommen (Auftrag des Betreibers vom 25.12.2026)
- Betrifft: Server 0.30, Web-Oberfläche, App 1.4, Caddy-Vorlagen
- Ergänzt ADR-0004; Nachrichtenformat und Schlüsselpaar bleiben unverändert

## Anlass

Der private Chat-Schlüssel liegt auf dem Server, umschlossen mit einem Schlüssel aus
der Passphrase (bisher PBKDF2-SHA-256, 600.000 Runden). BSI TR-02102-1 (2026-01),
Anhang B.1.2, nennt für die Ableitung aus Passwörtern ohne Sicherheitshardware
Argon2id. PBKDF2 kommt dort nicht vor. Argon2id braucht viel Speicher je Versuch und
bremst Grafikkarten beim Durchprobieren gestohlener Datenbanken.

## Entscheidung

1. **Ein fester Name statt freier Parameter.** Feld `kdf`:
   - `pbkdf2-sha256`: bisher; fehlt das Feld beim Schreiben, gilt dieser Wert.
   - `argon2id-m65536-t3-p4`: Argon2id Version 0x13, 64 MiB, 3 Durchläufe, 4 Bahnen,
     32 Byte Ausgabe, Salt 16 Byte zufällig (RFC 9106, Abschnitt 4, zweite Empfehlung).
     `kdf_iterations` ist dann genau 3.
   Andere Werte lehnt der Server ab, und kein Gerät rechnet mit unbekannten Namen. So
   kann ein veränderter Server kein Gerät mit riesigen Parametern lahmlegen.
   Die Passphrase geht unverändert als UTF-8 ein, wie bisher.
2. **Umstellung beim Entsperren.** Wer mit der Passphrase entsperrt, bekommt still
   einen neuen Umschlag um denselben Schlüssel. Das Gerät öffnet ihn vor dem Senden zur
   Probe. Schlägt etwas fehl, bleibt der alte Umschlag und das Entsperren gilt trotzdem.
   Der POST enthält `replace: true`, `rewrap: true` und `expected_salt` (Salt des
   geöffneten Umschlags). Stimmt er unter der Sperre nicht mehr, antwortet der Server mit
   409 und ändert nichts: Eine gleichzeitig geänderte Passphrase wird nie überschrieben.
   Entsperren per Biometrie stellt nichts um, weil dabei keine Passphrase vorliegt.
   Für diesen einen Schritt (PBKDF2 zu Argon2id, gleicher öffentlicher Schlüssel, passender
   Salt) reicht die laufende Anmeldung. Die 15-Minuten-Regel aus ADR-0004 gilt sonst weiter;
   mit ihr käme die Umstellung fast nie zustande. „Passphrase ändern“ ist keine
   Umstellung, auch wenn der Umschlag dabei auf Argon2id wechselt: Mit
   `current_password` (App) oder `passphrase_changed` (Web) im POST gilt die Regel.
3. **Alte Apps.** App 1.3 kennt Argon2id nicht und würde „Falsche Passphrase“ melden.
   - Clients, die Argon2id können, fragen `GET /api/v1/chat/identity/?kdf=argon2id`.
     Ohne diesen Zusatz antwortet der Server bei einem Argon2id-Umschlag mit 409 und
     „Bitte die App aktualisieren“.
   - Die Antwort enthält `kdf` und `kdf_new` (Verfahren für neue Umschläge), auch
     wenn noch kein Schlüssel eingerichtet ist. App 1.4 schreibt Argon2id, sobald der
     Server `kdf_new` überhaupt nennt; bei Server 0.29 bleibt sie bei PBKDF2.
   - Das Web richtet sich nach `kdf_new`. Der Server nennt dort PBKDF2, solange das
     Konto ein gültiges App-Token hat und der Umschlag noch PBKDF2 ist: Dann stellt erst
     App 1.4 um. Sonst nennt er Argon2id.
   - Ein vorhandener Argon2id-Umschlag wird nie durch PBKDF2 ersetzt.
4. **Web ohne Lockerung der CSP.** Kein WebAssembly und kein `unsafe-eval`. Argon2id
   läuft als geprüftes JavaScript (`@noble/hashes`, MIT) in einem Worker von der
   eigenen Adresse, damit die Seite bedienbar bleibt. Die Datei liegt im Repo, mit
   Version, Lizenz und Prüfsumme, und ist mit einem Skript nachbaubar.
5. **App.** Argon2id aus `pointycastle` (schon enthalten), im eigenen Isolate.
6. **TLS am öffentlichen Server.** Die Caddy-Vorlage nennt TLS 1.2 und 1.3, für TLS 1.2
   nur ECDHE mit AES-GCM, und die Gruppen `x25519mlkem768 secp256r1 secp384r1`.

## Folgen und Grenzen

- Alte Sicherungen enthalten den PBKDF2-Umschlag weiter, bis sie ablaufen. Wer eine
  schwache Passphrase hatte, sollte sie ändern; gegen alte Sicherungen hilft das nicht.
- Wer den Chat nur per Biometrie öffnet, bleibt bis zur nächsten Passphrase bei PBKDF2.
  Bei gültigem App-Token zählt nur die Passphrase in der App; Entsperren und Ändern im
  Web lassen es dann bei PBKDF2, auch wenn die App schon Argon2id kann.
- Argon2id macht eine schwache Passphrase nicht stark. Die Regeln aus ADR-0004 bleiben.
- **TLS und BSI:** `x25519mlkem768` schützt auch gegen später gebaute Quantencomputer,
  steht aber nicht in TR-02102-2 (2026-01). Das BSI will `SecP256r1MLKEM768` empfehlen,
  sobald der RFC da ist; Caddy bietet es noch nicht an. Wer strikt nur aufgeführte
  Verfahren will, streicht `x25519mlkem768`. Die Verfahren von TLS 1.3 legt Go fest und
  lässt sie nicht einstellen: Geräte ohne AES-Hardware können dort ChaCha20 aushandeln.
- WireGuard (Tailscale) steht nicht in diesen Richtlinien.
- Das ist keine Zertifizierung. Zulässig ist: „orientiert sich an BSI TR-02102“.
