# ADR-0007: Tages-, Wochen- und Monatsaufgaben in Web und App

- Status: Angenommen (Auftrag des Betreibers vom 25.12.2026)
- Betrifft: Server 0.30, Web-Oberfläche, Wachenterminal, App 1.4
- Baut auf dem Aufgabentag auf (`core/task_board.py`, `task_day()`)

## Anlass

Die Tagesaufgaben gab es bisher nur im Web, dazu eine Wochenansicht und keine für den
Monat. App 1.4 zeigt Tag, Woche und Monat und hakt dort ab. Web und App müssen dabei
gleich rechnen: welche Aufgabe an welchem Tag gilt, welcher Aufgabentag läuft und was
„nicht erledigt“ und „nachgetragen“ heißt.

Der Aufgabentag beginnt je Wache zur eingestellten Uhrzeit. Alle Daten unten sind
Aufgabentage im Format JJJJ-MM-TT, alle Zeitpunkte ISO 8601 mit Zeitzone.

## Entscheidung

1. **Der Server rechnet, die App zeigt an.** Einzige Quelle ist `core/task_board.py`.
   Status, Nachtrag und der Beginn des nächsten Aufgabentags kommen fertig in der Antwort.
2. **Lesen:** `GET /api/v1/aufgaben/?view=day|week|month&date=JJJJ-MM-TT`. Scope
   `read:tasks`, Modul Tagesaufgaben eingeschaltet, Rollen wie die Webseite `/aufgaben/`.
   `view` fehlt = `day`, `date` fehlt = laufender Aufgabentag, Ungültiges = 400.

   ```json
   {
     "view": "week",
     "task_day": "2026-12-25",
     "day_start": "08:00",
     "next_day_start": "2026-12-26T08:00:00+01:00",
     "from": "2026-12-21",
     "to": "2026-12-27",
     "days": [{"date": "2026-12-21", "total": 7, "done": 3, "items": []}],
     "previous_open": []
   }
   ```

   - `day`: genau ein Tag. Nur beim laufenden Tag nennt `previous_open`, was vom
     vorigen Aufgabentag nicht erledigt ist; sonst ist die Liste leer.
   - `week`: immer sieben Tage, Montag bis Sonntag, mit allen Aufgaben.
   - `month`: nur Tage mit Einträgen. Enthält monatliche Aufgaben und einmalige mit
     Termin in diesem Monat, keine täglichen oder wöchentlichen.
3. **Eintrag:**

   ```json
   {
     "task_id": 12, "date": "2026-12-25", "title": "…", "notes": "…",
     "area": "daily|weekday|extra", "color": "",
     "repeat": "once|daily|weekly|monthly", "repeat_label": "Jeden letzten Montag im Monat",
     "due_date": null, "status": "open|done|missed", "is_late_entry": false,
     "completed_at": null, "completed_by": "", "can_toggle": true
   }
   ```

   - `missed`: nicht erledigt, und der Aufgabentag ist vorbei. War die Aufgabe da noch nicht
     angelegt oder läuft ihre Frist noch, bleibt es bei `open`. `is_late_entry`: nachgetragen, setzt nur der Server.
   - `color` ist leer oder `#rrggbb`, `completed_by` leer oder der Vorname wie im Web.
   - `repeat_label` ist fertig übersetzt (Sprache der Anfrage).
   - `can_toggle` folgt den Regeln der Webseite, auch für künftige Tage.
   - Unbekannte Werte und Felder ignoriert die App.
4. **Abhaken:** `POST /api/v1/aufgaben/<task_id>/status/` mit
   `{"date": "JJJJ-MM-TT", "done": true|false}`, Scope `write:tasks`. Antwort 200 mit
   `{"item": Eintrag}`; mehrfach gleich gesendet ändert nichts. 404 = Aufgabe gibt es in
   dieser Wache nicht (mehr), 409 = Aufgabe gilt nicht für diesen Tag, 400 = ungültige
   Angaben, 403 = Rolle oder Scope fehlt.
5. **Ein gemeinsames Häkchen für einmalige Aufgaben mit Frist.** Sie stehen an mehreren
   Tagen. Öffnen entfernt das Häkchen an jedem dieser Tage, in Web und App gleich. Die
   Antwort nennt das angefragte `date`. Das geht auch von einem Tag nach dem Erledigen aus.
   Häkchen vor dem ersten Termin stammen aus einer früheren Wiederholung: Sie zählen nicht
   und bleiben beim Öffnen erhalten.
6. **Erkennen:** `/me/` und `/uebersicht/` nennen neben `chat_plus` ein
   `task_board: true`, wenn das Modul an ist. Ohne `task_board` zeigt die App nichts an.
7. **Neue Scopes nur für neu angemeldete Apps.** Vorhandene App-Zugänge werden nicht
   still erweitert. Am Wortlaut „Scope read:tasks fehlt.“ und „Scope write:tasks fehlt.“
   erkennt die App den Fall und bittet um eine neue Anmeldung.
8. **Monatlich auch nach Wochentag.** Neben dem Tag im Monat gibt es den 1. bis 4. und
   den letzten Wochentag im Monat (`StationTask.month_week` mit `weekday`). Bestehende
   Aufgaben bleiben, wie sie sind.

## Folgen und Grenzen

- Aufgaben anlegen und bearbeiten bleibt im Web.
- Kein Abhaken ohne Verbindung, kein Push für Aufgaben, keine Aufgaben im
  Offline-Speicher der App.
- Wer App 1.4 schon vor dem Update angemeldet hatte, muss sich einmal neu anmelden.
- Die App zeigt damit wie das Web, wer eine Aufgabe erledigt hat (Vorname und Zeit).
  Eine Auswertung je Person gibt es nicht.
- Der Monat zeigt eine einmalige Aufgabe nur an ihrem Termin (Frist, sonst Datum), auch
  wenn sie in der Tagesansicht an mehreren Tagen steht.
