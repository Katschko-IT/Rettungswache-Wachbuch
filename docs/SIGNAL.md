# Signal-Anbindung – Abschalt- und Migrationsanleitung (ab 0.29)

Die optionale Signal-Anbindung (`signal-cli-rest-api`, `SignalContact`, `SignalOutbox`,
`SIGNAL_API_URL`, `SIGNAL_NUMBER`) wurde in **Staffeta 0.29** entfernt. Organisatorische
Benachrichtigungen laufen stattdessen über:

- den persönlichen Posteingang (`UserNotification` in Web und App),
- Web-Push (`WEB_PUSH_ENABLED`),
- optional E-Mail (`EMAIL_HOST`) und
- optional natives App-Push über das zustandslose Relay
  [`Katschko-IT/staffeta-push-relay`](https://github.com/Katschko-IT/staffeta-push-relay)
  (`PUSH_RELAY_URL`).

## Schritte beim Update von 0.28.x auf 0.29+

1. **Update durchführen:** `./staffeta update <version>` stoppt und entfernt einen
   eventuell noch laufenden Container mit dem Label `com.docker.compose.service=signal`.
   Die Datenbankmigration entfernt `SignalContact`, `SignalOutbox` (Telefonnummern),
   `Station.signal_group_url`, `Station.signal_group_id`, `IntegrationConfig.signal_number`
   sowie `CoffeeFund.signal_group_reminder`. Die Einstellung `CoffeeFund.signal_group_counts`
   bleibt als `CoffeeFund.notify_counts` erhalten und benachrichtigt aktive Teilnehmende
   der Kaffeekasse über Posteingang/Web-Push/App-Push.
2. **Verknüpftes Gerät am Wachen-Handy trennen:**
   Auf dem früher gekoppelten Wachen-Handy in Signal öffnen:
   `Einstellungen → Verknüpfte Geräte` → den Eintrag von `signal-cli` entfernen.
3. **Veraltete `.env`-Einträge bereinigen (optional):**
   `SIGNAL_API_URL`, `SIGNAL_NUMBER` sowie den Eintrag `signal` in `COMPOSE_PROFILES`
   aus `.env` entfernen.
4. **Altes Docker-Volume entfernen (optional, erst nach Schritt 2):**
   `staffeta update` löscht das Volume `signal-data` bewusst **nicht** automatisch,
   damit die Schlüssel des verknüpften Geräts nur gezielt entfernt werden.
   ```bash
   docker volume rm rettungswache-wachbuch_signal-data
   ```
