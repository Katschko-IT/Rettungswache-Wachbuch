# Push-Relay für die iOS-/Android-App

Stand: 24. Dezember 2026. Status: **Schnittstelle, Relay-Repository ([`Katschko-IT/staffeta-push-relay`](https://github.com/Katschko-IT/staffeta-push-relay)) und App-Einbindung (ab 1.3.0) fertig; Betrieb mit APNs-/FCM-Zugangsdaten und Test auf echten Geräten offen.**

## Warum ein Relay?

Native Push-Nachrichten laufen zwingend über Apple (APNs) und Google (FCM). Die
dafür nötigen Schlüssel gehören zum Herausgeber der App, nicht zu jeder einzelnen
selbst gehosteten Wache. Deshalb sendet der Wachenserver nicht direkt an
Apple/Google, sondern an ein Relay des App-Herausgebers, das die Schlüssel hält.

Solange kein Relay konfiguriert ist, gilt:

- Jede Benachrichtigung landet im persönlichen Posteingang (Web-Übersicht „Für
  dich“, `GET /api/v1/benachrichtigungen/`).
- Die App plant aus `GET /api/v1/fahrzeuge/sperren/` eine **lokale Erinnerung**
  zur Sperrzeit; dafür braucht sie zum Ablaufzeitpunkt weder Netz noch Server.
- Web-Push für die installierte Web-App funktioniert unabhängig davon
  (`WEB_PUSH_ENABLED`, VAPID).

## Konfiguration auf dem Wachenserver

```dotenv
PUSH_RELAY_URL=https://push.example.org/v1/push   # nur https://
PUSH_RELAY_TOKEN=<zufälliges Geheimnis je Wache>
```

`notify-worker` und `web` (neue Chatnachrichten) reihen Nachrichten für
registrierte Geräte nur ein, wenn `PUSH_RELAY_URL` gesetzt ist. Der
`push-worker` sendet sie mit dem Token.

## Vertrag Wachenserver → Relay

`POST {PUSH_RELAY_URL}`

```http
Authorization: Bearer <PUSH_RELAY_TOKEN>
Content-Type: application/json
X-Idempotency-Key: <UUID der Outbox-Zeile>

{
  "platform": "ios" | "android",
  "token": "<APNs- bzw. FCM-Gerätetoken>",
  "title": "RTW 2: Einwirkzeit abgelaufen",
  "body": "Desinfektion abgeschlossen. Bitte Fahrzeug prüfen und den Status selbst freigeben.",
  "url": "/fuhrpark/v/rtw-2/"
}
```

| Antwort | Bedeutung für den Wachenserver |
| --- | --- |
| `2xx` | zugestellt an Apple/Google, Zeile `sent` |
| `404` / `410` | Token ungültig, Gerät wird gelöscht |
| sonst / Netzfehler | erneuter Versuch mit Backoff (1 min … 6 h, max. 10) |

Datensparsamkeit: Es werden nur Plattform, Gerätetoken und der kurze
organisatorische Text übertragen – keine Namen, keine Patienten- oder
Einsatzdaten. Das Relay speichert nichts über die Zustellung hinaus.

### Neue Chatnachricht

Titel und Text sind immer gleich („Neue Nachricht“, „Im Chat ist eine neue
Nachricht eingegangen.“): kein Absender, kein Gruppenname, kein Inhalt. `url`
ist `/chat/`, `/chat/privat/<id>/` oder `/chat/gruppe/<id>/`. Empfänger sind die
aktiven Personen, für die die Nachricht verschlüsselt ist, außer der
schreibenden; bei Gruppen nur aktuelle Mitglieder. Je Gerät und Unterhaltung ist
höchstens eine wartende Meldung offen; mehrere Nachrichten kurz nacheinander
ergeben eine Meldung. Ist die bisherige Zeile gerade in Zustellung, bekommt die
neue Nachricht eine eigene offene Zeile. Offene Meldungen entfernter
Gruppenmitglieder werden verworfen.

## Geräteregistrierung durch die App

```http
POST   /api/v1/push/geraete/   {"platform": "ios", "token": "...", "app_version": "1.0.1"}
DELETE /api/v1/push/geraete/   {"platform": "ios", "token": "..."}
```

Ein Token gehört immer dem zuletzt angemeldeten Konto des Geräts. Beim Abmelden
meldet die App das Token ab. Registrieren (`POST`) verlangt den Scope `read:me`
und eine Inhaltsrolle (nicht Auditor); Abmelden (`DELETE`) verlangt `read:me`
und entfernt nur das eigene Gerät, auch für Auditor:innen.

Ein Passwortwechsel (auch im Django-Admin oder mit `manage.py changepassword`) oder ein eingelöstes Einmalpasswort entfernt alle Push-Anmeldungen des
Kontos (App und Browser), ebenso das Ende einer Mitgliedschaft oder des Kontos. Die App, die
das Passwort selbst geändert hat, meldet sich sofort neu an; andere nach der nächsten Anmeldung.

## Offene Schritte bis zum echten Push

1. Apple-Developer-Konto: APNs-Schlüssel (`.p8`), Push für die App-ID einschalten und das Profil neu erzeugen.
2. Firebase-Projekt für Android (FCM HTTP v1, Service-Account).
3. Relay [`Katschko-IT/staffeta-push-relay`](https://github.com/Katschko-IT/staffeta-push-relay) (Code, CI, CodeQL, Tests und gehärtetes Container-Image veröffentlicht) mit echten APNs-/FCM-Zugangsdaten betreiben.
4. App mit den Firebase-Werten bauen und auf echten Geräten prüfen. Anleitung für alle
   Schritte: `docs/PUSH.md` im Client-Repository.
