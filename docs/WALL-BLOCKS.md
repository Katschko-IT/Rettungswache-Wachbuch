# Wandbausteine für das Wachbuch

Stand: 31. Juli 2026

Die Fotos der Wandtafeln und laminierten Boegen in der Rettungswache dienen als
fachliche Vorlage. Digitalisiert wird die **Wachenorganisation**, nicht
Dienstplanung und keine Patienten- oder Einsatzdaten.

## Was an der Wand zu sehen ist

| Analog | Bedeutung | Digitaler Baustein |
| --- | --- | --- |
| Gruene Zone | Taegliche Routine (Fahrzeug, Geraete, Hygiene, Kueche, Muell) | Band `daily` |
| Gelbe Zone | Wochentagsrotation (z. B. Material, Desinfektion, Wochenabschluss) | Band `weekday` |
| Weisser Fussbereich | Individuelle / monatliche Zusatzpunkte | Band `extra` (visuell blau) |
| KW + Wochentage | Wochenplan Mo–So | Ansicht `/aufgaben/woche/` |
| Abhaken / Magnete | Erledigt / offen mit Person und Zeit | `StationTaskCompletion` + Audit |
| Statusfarben Magnettafel | Gruen / Gelb / Rot als Lage | Nur zusaetzlich; Text bleibt Pflicht |

## Farblogik (Vorschlag und Umsetzung)

Farbe ist **nur Hilfsmittel**. Status und Bereich stehen immer ausgeschrieben.

| Farbe | Bereich | Einsatz |
| --- | --- | --- |
| Gruen | Taeglich | Routine, die jeden Tag gilt |
| Gelb / Amber | Wochentag | Fester Wochentag, analog gelber Zeile am Bogen |
| Blau / Petrol | Zusaetzlich | Individuell, monatlich, einmalig – weisse Zone am Papier |
| Rot | Nur Stoerung | Offene kritische Restmenge / Dringendes, nie als Dekoration |
| Neutral | Offen | Noch nicht erledigt |

Bewusst **kein Magenta** aus dem Infoposter als Systemfarbe: es konkurriert mit
Rot/Dringend. Magenta bliebe optional für spätere reine Hinweis-Kacheln.

## Aufgabentag

- Der Aufgabentag beginnt zu einer Uhrzeit je Wache (`Station.task_day_start`,
  Vorgabe 08:00, erlaubt 00:00 bis 12:00, 00:00 = Kalendertag). Schichtleitung
  und Master-Admin stellen sie in der Vorlage ein. Es gilt die Ortszeit der Wache.
- `core/task_board.py`, `task_day()` ist die einzige Quelle für den laufenden
  Aufgabentag. Kalender, Müllabfuhr, Geburtstage und Fristen-Erinnerungen
  bleiben beim Kalendertag.
- Offene Aufgaben des vorigen Aufgabentags stehen in Tagesansicht und am
  Wachenterminal unter „Vom Vortag nicht erledigt“. Übersicht und
  Wachen-Display zeigen nur die Zahl.
- Einmalige Aufgaben mit Frist stehen an mehreren Tagen und haben ein gemeinsames
  Häkchen. Wieder öffnen gilt für alle diese Tage.
- Monatliche Aufgaben gelten an einem festen Tag oder am 1. bis 4. oder letzten
  Wochentag im Monat.
- „Nicht erledigt“ heißt eine offene Aufgabe nur an vergangenen Tagen, an denen
  es sie schon gab. Einmalige Aufgaben bleiben „offen“, solange ihre Frist läuft.
- Wer nach Ende des Aufgabentags abhakt, trägt nach: Der Eintrag behält das
  Kennzeichen „nachgetragen“ (`is_late_entry`) mit Datum und Uhrzeit, auch wenn
  die Startzeit später geändert wird.

## App-Bausteine

1. **Heute-Liste** (`/aufgaben/`): Wandtablet-tauglich, drei farbige Bänder,
   Ein-Tap-Erledigt mit Audit.
2. **Wochenplan** (`/aufgaben/woche/`): Tabelle wie der laminierte Bogen. Je tägliche
   Aufgabe eine Zeile, je Tag eine Spalte, darunter „An diesem Tag“ mit den übrigen
   Aufgaben. Heute ist hervorgehoben, der Druck passt auf A4 quer. Auf schmalen
   Bildschirmen steht der Plan Tag für Tag.
3. **Monatsplan** (`/aufgaben/monat/`): monatliche Aufgaben und einmalige mit Termin,
   nach Datum, abhaken wie in der Heute-Liste.
4. **Vorlage** (`/aufgaben/verwaltung/`): Schichtleitung/Admin pflegt Titel,
   Band, Wochentag und Hinweise.
5. **Standardvorlage**: Beim ersten Aufruf oder Bootstrap werden typische
   Steinhagen-nahe Aufgaben ohne Ortspflicht angelegt und können angepasst
   werden.
5. **Dashboard-Kachel**: Fortschritt `erledigt/gesamt` als Schnellzugriff.
6. **Modulschalter** `tasks_enabled`: Wache kann den Baustein ausblenden.

## Grenzen

- Keine Zuweisung von Dienstschichten oder Personenplänen.
- Keine Fahrzeug- oder Patientendaten in Freitexten.
- Kein Drag-and-drop offline; Erledigungen brauchen Online-Verbindung.
- Magnettafel-Lagebilder und Infoposter-Artikel bleiben außerhalb, bis es einen
  eigenen freigegebenen Zweck gibt.
