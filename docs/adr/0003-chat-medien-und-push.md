# ADR-0003: Bilder und kurze Videos im Chat, Push bei neuer Nachricht

- Status: Angenommen (Auftrag des Betreibers vom 24.12.2026), Umsetzung läuft
- Betrifft: Server, Web-Oberfläche, App 1.3

## Anlass

Einzel-, Gruppen- und Wachenchat sollen Bilder und kurze Videos übertragen, klein
und komprimiert, und neue Nachrichten per Push melden. Grundsatz 7 der Roadmap
verlangt für eine neue Upload-Art ein ADR; AGENTS.md § 4 verbietet **allgemeine**
Datei-Uploads.

## Entscheidung

1. **Nur Bild und Video, nur im Chat, nur verschlüsselt.** Das Gerät verkleinert,
   entfernt Metadaten (auch den Aufnahmeort) und verschlüsselt. Der Server
   speichert einen undurchsichtigen Block und kennt weder Art noch Inhalt.
2. **Je Wache einschaltbar, Standard aus** (`Station.chat_media_enabled`). Neue
   Bildflüsse gehören in die Vereinbarung mit der Interessenvertretung.
3. **Medien laufen ab.** `CHAT_MEDIA_RETENTION_DAYS` (Standard 30), danach löscht
   `housekeeping` den Block; die Nachricht bleibt mit „Datei abgelaufen“ (eine leere Zeile
   merkt sich das für die Antwort `410`). Hochgeladene,
   nie gesendete Blöcke verschwinden nach 24 Stunden. Der Chat ist kein Nachweis.
4. **Push ohne Inhalt.** Titel und Text nennen weder Absender noch Inhalt.

## Grenzwerte

| | Bild | Video |
| --- | --- | --- |
| Format nach dem Verkleinern | JPEG | MP4, H.264/AAC |
| Größe | längste Kante 1280 px, Ziel ≤ 400 KB | 480p, höchstens 30 s, rund 1 Mbit/s |
| harte Grenze | 1 MiB | 8 MiB |

Der Browser kann Videos nicht verkleinern. Er sendet nur MP4 (H.264/AAC), die
schon in 30 s und 8 MiB passen, und entfernt vorher Metadaten, Aufnahmezeiten und
Ortsangaben; Videos mit weiteren Datenspuren lehnt er ab.

Eine Datei je Nachricht. Je Wache höchstens `CHAT_MEDIA_QUOTA_MB` (Standard 2048).

## Schnittstelle

`POST /api/v1/chat/media/?scope=station|private:<id>|group:<id>` mit
`Content-Type: application/octet-stream`; Körper = AES-256-GCM-Chiffrat mit
angehängtem 16-Byte-Tag. Antwort `201 {"ok": true, "id": "<uuid>", "expires_at": "…"}`.
`GET /api/v1/chat/media/<uuid>/` liefert den Block an Personen, die die zugehörige
Unterhaltung lesen dürfen (`application/octet-stream`, `nosniff`, `no-store`);
`410`, wenn er abgelaufen ist. Die Web-Oberfläche nutzt gleichartige Adressen
(`/chat/medien/?scope=…`, `/chat/medien/<uuid>/`) mit Sitzung und CSRF-Schutz.
Clients erkennen am Modulschalter `chat_media` (`/api/v1/me/`, `/api/v1/uebersicht/`),
ob die Wache Medien eingeschaltet hat; ausgeschaltet antworten Hochladen und Abrufen
mit `404`, vorhandene Blöcke laufen weiter ab.

| Antwort beim Hochladen | Bedeutung |
| --- | --- |
| `404` | Funktion aus oder Unterhaltung nicht lesbar |
| `409` | Speicher der Wache voll (`CHAT_MEDIA_QUOTA_MB`) |
| `411` / `413` | `Content-Length` fehlt / über 8 MiB + 16 Byte, vor dem Lesen geprüft |
| `415` / `422` | falscher `Content-Type` / `scope` ungültig oder Block leer |
| `429` | mehr als 20 Uploads je Minute und Person (Abrufen: 240) |

Je Person bleiben höchstens zehn nie gesendete Blöcke liegen; ein weiterer Upload
verdrängt den ältesten.

Beim Senden der Nachricht steht `"media_ids": ["<uuid>"]` unverschlüsselt neben dem
bisherigen Chiffrat. Der Server bindet den Block an genau diese Nachricht; er muss
von derselben Person, für dieselbe Unterhaltung und noch ungebunden sein, sonst `422`
ohne Angabe, welche Bedingung fehlt; die Nachricht wird dann nicht gespeichert.

Klartext einer Nachricht mit Datei (vor der bestehenden Verschlüsselung):

```json
{"staffeta": 1, "text": "Beschreibung oder leer",
 "media": [{"id": "<uuid>", "kind": "image", "mime": "image/jpeg", "size": 183000,
            "width": 1280, "height": 960, "duration_ms": null,
            "key": "<base64url, 32 Byte>", "nonce": "<base64url, 12 Byte>",
            "sha256": "<hex des Klartexts>"}]}
```

Schlüssel und Nonce sind je Datei neu und zufällig. AAD: UTF-8-Text
`staffeta-chat-media-v1`. Nachrichten ohne Datei bleiben reiner Text. Empfangende
Geräte nehmen nur `image/jpeg` und `video/mp4` an, prüfen Größe, SHA-256 und die
ersten Bytes und zeigen nichts an, was abweicht.

## Push

Eine neue Nachricht reiht für jede empfangende Person über die vorhandene
`PushOutbox` eine Meldung ein (Web-Push und App), höchstens eine offene je Gerät und
Unterhaltung, nie an die schreibende Person. Wartet die offene nach einem Ausfall länger,
zieht eine neue Nachricht den nächsten Versuch vor. Eingereiht wird direkt nach dem Speichern;
ein Fehler dabei hält die Nachricht nicht auf. `url` zeigt auf die Unterhaltung:
`/chat/`, `/chat/privat/<id>/` oder `/chat/gruppe/<id>/`. Die App
bekommt ihr Token von Firebase Cloud Messaging (Android) bzw. direkt von APNs (iOS)
über den Kanal `de.katschko.staffeta/push`; ohne Zugangsdaten im Build bleibt Push
still aus. Zustellung wie in [PUSH-RELAY.md](../PUSH-RELAY.md). Der Worker sendet
nur Zeilen, die unmittelbar vor dem Netzaufruf noch `pending` sind, und schreibt
Statuswechsel nur bedingt (`status=pending`). Beim Beanspruchen gibt eine
Chat-Zeile ihren Dedupe-Schlüssel für eine während des Versands geschriebene
Nachricht frei; nach einem Fehlversuch stellt der Worker ihn wieder her und
verwirft die ältere Zeile als `superseded`, falls inzwischen schon eine offene
Zeile unter diesem Schlüssel besteht. Offene Zeilen entfernter Gruppenmitglieder
werden verworfen.

## Folgen und Grenzen

- Der Server kann Medien nicht auf Schadcode oder verbotene Inhalte prüfen. Schutz:
  enge Formate, Prüfung auf dem Gerät, Hinweis „Keine Patienten- oder Einsatzfotos“
  vor dem ersten Senden, Ausblenden durch die Leitung löscht auch den Block.
- Apple und Google erfahren, dass und wann ein Gerät eine Meldung bekommt.
- Datensicherungen wachsen um die Medien der Aufbewahrungsfrist und enthalten
  gelöschte Blöcke, bis die Sicherung selbst abläuft.
- Die Aussagen zum Vertrauensmodell des Webclients (AGENTS.md § 4) gelten unverändert.

## Ergänzung vom 24.12.2026: Wachenchat und Gruppen im Web

Der Betreiber hat entschieden, dass die Web-Oberfläche neben Einzelchats auch
Wachenchat (`/chat/`) und Gruppen (`/chat/gruppen/`, `/chat/gruppe/<id>/`) zeigt.

- Verfahren, Empfänger und Rechte sind die der App; `core/chat_service.py` ist der
  gemeinsame Weg für Token-API und Web. Medien laufen über denselben Vertrag.
- Ver- und Entschlüsselung laufen nur im Browser. Den Programmcode dafür liefert
  der Server: Wer ihn aktiv kontrolliert, kann mitlesen. Geschützt sind Datenbank
  und Sicherungen, nicht der Fall eines übernommenen Servers.
- Offene Unterhaltungen laden alle 15 Sekunden nach statt über eine dauerhafte
  Verbindung; das genügt für eine Wache und braucht keinen weiteren Dienst.
- Kommt bei offener Seite jemand als Empfänger dazu, nennt das Web die Person. Fällt
  das erst beim Senden auf, geht die Nachricht nicht ab; erneutes Senden bestätigt.
- Geht die Antwort auf eine gesendete Nachricht verloren, sucht das Web ihr Chiffrat
  im Verlauf und leert den Entwurf, statt sie ein zweites Mal zu senden.
- Bestätigte Sicherheitsnummern merkt sich der Browser seit
  [ADR-0004](0004-schluesselvertrauen-im-chat.md); dort stehen auch die Grenzen.
- Ausblenden gibt es weiterhin nur im Wachenchat, für Schichtleitung und
  Master-Admin.
