# ADR-0005: Chat schneller und bequemer (Server 0.30, App 1.4)

- Status: Angenommen (Auftrag des Betreibers vom 24.12.2026), Umsetzung läuft
- Betrifft: Server, Web-Oberfläche, App 1.4
- Baut auf ADR-0003 und ADR-0004 auf; Verfahren und Nachrichtenformat bleiben unverändert

## Grundsätze

- App 1.3 arbeitet ohne Änderung mit Server 0.30. App 1.4 arbeitet mit Server 0.29
  ohne die neuen Funktionen: Sie erkennt sie am Modulschalter `chat_plus` in
  `/api/v1/me/` und `/api/v1/uebersicht/`.
- Der Server erfährt keinen Inhalt. Einzige Ausnahme ist eine Meldung, die eine Person
  bewusst abschickt.
- Keine Lesebestätigung, kein „zuletzt online“: Lesestände sieht nur die Person selbst,
  auch nicht die Verwaltung und nicht das Audit.
- `scope` heißt überall `station`, `private:<id>` oder `group:<id>`. Fremdes und
  Unbekanntes antwortet gleich mit `404`.

## Schnittstelle (`/api/v1/chat/…`)

| Aufruf | Wirkung |
| --- | --- |
| `GET state/?scope=` | `{"ok": true, "cursor": "<undurchsichtig>"}`; ändert sich bei neuer, gelöschter oder ausgeblendeter Nachricht und bei geänderten Mitgliedern oder Schlüsseln. Wenige indizierte Abfragen, kein Inhalt |
| `GET overview/` | alle Unterhaltungen der Person: `scope`, `title`, `updated_at`, `unread` (höchstens 99, eigene zählen nicht), `last_message` (Umschlag wie im Verlauf oder `null`), `blocked` |
| `POST read/` `{"scope", "message_id"}` | Lesestand vorrücken, nie zurück |
| vorhandene Verläufe mit `?before=<id>` | bis zu 80 ältere Nachrichten; jede Antwort nennt `has_more` |
| vorhandenes Senden mit `client_id` (UUID) | gleiche Person und gleiche `client_id` liefern dieselbe Nachricht, kein Doppel |
| vorhandenes Senden mit `reply_to` (ID) | nur eine sichtbare Nachricht derselben Unterhaltung; der Verlauf liefert `reply_to` |
| `POST delete/` `{"scope", "message_id"}` | nur eigene; Inhalt, Umschläge und Datei werden geleert, die Nachricht verschwindet überall |
| `POST report/` `{"scope", "message_id", "reason", "text"}` | Meldung an die Verwaltung, `text` ist der vom Gerät entschlüsselte Wortlaut dieser einen Nachricht |
| `POST block/` `{"user_id", "blocked": true\|false}` | Einzelchat sperren oder freigeben |

Offene Unterhaltungen fragen `state/` im Vordergrund alle 3 Sekunden und laden den
Verlauf nur bei geändertem `cursor`. Das passt zu zwei Arbeitsprozessen mit je vier
Threads; stehende Verbindungen würden sie belegen.

## Festlegungen

1. **Antworten:** Der Server kennt nur, worauf sich eine Nachricht bezieht. Das Zitat
   entsteht auf dem Gerät aus dem entschlüsselten Verlauf.
2. **Texte** bis 2.000 Zeichen.
3. **Melden:** Vor dem Absenden steht im Klartext, was übermittelt wird und wer es liest.
   Nur Admins der Wache sehen Meldungen. Der Wortlaut ist unbewiesen und wird so
   bezeichnet. `housekeeping` löscht erledigte Meldungen nach 30 und alle nach 180 Tagen.
   Das Audit nennt den Vorgang, nie den Wortlaut. Dateien werden nicht mitgeschickt.
4. **Blockieren** gilt nur im Einzelchat, in beide Richtungen, ohne Push. Die blockierte
   Person bekommt eine neutrale Ablehnung. Wachen- und Gruppenchat bleiben unberührt.
5. **Gerät (App):** Der gespeicherte Verlauf enthält nur die Umschläge vom Server, nie
   Klartext. Wartende Nachrichten liegen verschlüsselt mit dem eigenen Schlüssel; die
   Empfänger prüft die App erst beim Senden (ADR-0004). Abmelden löscht beides.
6. **Fingerabdruck oder Gesicht (App)** ist freiwillig und nach dem Entsperren mit der
   Passphrase einschaltbar. Der Schlüssel liegt im Schlüsselspeicher des Geräts, an die
   Biometrie gebunden; neue Fingerabdrücke machen ihn ungültig.
7. **Web:** kein gespeicherter Verlauf, keine Warteschlange über das Neuladen hinaus.
8. **Hintergrundbilder** sind mitgeliefert, ohne eigene Uploads. Die Auswahl bleibt auf
   dem Gerät. Schrift steht immer in einer deckenden Fläche. „Ohne“ ist der Standard.
