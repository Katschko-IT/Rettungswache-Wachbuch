# Modul „Arbeitssicherheit“: Entwurf

Stand: 18. Dezember 2026. Grundlage: Recherche zu den Arbeitsschutzpflichten
einer Rettungswache (Kreis in NRW, Unfallkasse NRW) vom selben Tag. Keine
Rechtsberatung.

## Anlass und Zweck

Der Arbeitgeber vermisst in Staffeta ein Arbeitssicherheitsmodul. Staffeta
deckt Medizingeräte, Fahrzeuge, Hygiene und Mängel ab, aber weder
Unterweisungen noch Gefährdungsbeurteilungen, Prüfungen anderer Arbeitsmittel,
Gefahrstoffe oder benannte Helfer. Das Modul soll diese Nachweise führen,
ohne die Produktgrenze zu brechen.

## Ziele

- Ein Modul, das je Wache unter Einstellungen ein- und ausgeschaltet wird und
  nach der Installation aus ist.
- Unterpunkte im Modul, jeder mit eigenem Schalter.
- Formulare aus Vorlagen mit Feldern festen Typs; mitgelieferte Vorlagen, die
  eine Wache anpasst, und eigene Vorlagen.
- Nachweise sind unveränderbar und an das eigene Konto gebunden.
- Fristen je Person und Vorlage, sichtbar auf der Übersicht.

## Nicht-Ziele

- Kein Verbandbuch, keine Unfallanzeige, keine Erfassung von
  Nadelstichverletzungen, keine Vorsorgeergebnisse, keine Schwangerschaften.
  Diese Vorgänge enthalten Gesundheitsdaten und bleiben auf dem Meldeblock,
  im Portal der Unfallkasse oder in der Personalverwaltung. Staffeta zeigt
  später nur den Weg dorthin.
- Keine App-Schnittstelle im ersten Schritt.
- Nachtrag 18.12.2026: Eine Teilnehmerliste zum Unterschreiben als Druckansicht je Termin gehört zu Schritt 1 (docs/ROADMAP.md, 1.1 und offene Entscheidung Nr. 10). Sie speichert nichts.
- Keine Erinnerungen per Push oder E-Mail im ersten Schritt.

## Anti-Ziele

- Keine Rangliste und keine Auswertung je Person über die Frage „offen oder
  erledigt“ hinaus. Keine Testpunkte, keine Verweildauer, keine Gründe für
  eine fehlende Teilnahme.
- Kein Freitextfeld ohne den Hinweis „Keine Gesundheits-, Patienten- oder
  Einsatzdaten eintragen“.
- Eine Lesebestätigung ersetzt nie die mündliche Unterweisung nach
  § 14 BioStoffV und § 14 GefStoffV.

## Rahmen

- `AGENTS.md` gilt vollständig: Bindung an `request.membership.station`,
  append-only für Nachweise, `PROTECT` statt `CASCADE`, CSP ohne Inline-Code,
  Glossar, kein gemeinsam genutztes Konto für Nachweise.
- Namen offener Personen sieht die Leitung nur, wenn die Wache das
  ausdrücklich eingeschaltet hat (Muster: `sop_receipt_names_agreed`).
- Das Modul ist mitbestimmungspflichtig (§ 72 Abs. 3 und Abs. 4 Nr. 7
  LPVG NRW). Die Doku nennt das; die Software erzwingt es nicht.

## Ansätze

1. **Neun fest programmierte Bereiche**, jeder mit eigenen Tabellen und
   Masken wie MPG oder Fuhrpark. Passgenau, aber viel Code und langsam.
2. **Reiner Formular-Baukasten**, in dem alles ein freies Formular ist.
   Schnell, aber schwach bei Verzeichnissen und Fristen, und die Grenze
   „keine Gesundheitsdaten“ lässt sich kaum halten.
3. **Gewählt: kleiner Kern plus Vorlagen.** Vier Dinge tragen die Rechtslogik
   (Formularvorlage, Nachweis, Frist, Maßnahme); die Unterpunkte sind
   Ansichten darauf. Betriebsanweisungen nutzen später die vorhandenen
   Dienstanweisungen, Maßnahmen die vorhandenen Mängel der Kategorie
   „Sicherheit“.

## Ausbauschritte

1. **Kern, Schalter, Unterweisungen, Übersicht** (dieser Plan).
2. Gefährdungsbeurteilungen mit Maßnahmen und Wirksamkeitskontrolle;
   Prüfungen von Arbeitsmitteln; Erinnerungen.
3. Gefahrstoffe und Betriebsanweisungen, benannte Personen, Meldung von
   Gefahren und Beinahe-Unfällen, Begehungen, Wegweiser „Erste Hilfe und
   Unfall“.

## Schritt 1 im Einzelnen

**Schalter (Station):** `safety_enabled` (aus), `safety_trainings_enabled`
(an), `safety_names_agreed` (aus).

**Formularvorlage (`SafetyForm`):** Titel, Rechtsgrundlage, Intervall in
Monaten (leer = einmalig), „mündlicher Teil nötig“, Zustand Entwurf / In
Kraft / Außer Kraft. Inhalt und Felder stehen in Versionen
(`SafetyFormRevision`, unveränderbar). Feldtypen: Bestätigung, Ja/Nein,
Auswahl, kurzer Text (höchstens 200 Zeichen). Höchstens 30 Felder.

**Termin (`SafetySession`):** hält fest, wer eine mündliche Unterweisung wann
gehalten hat. Teilnehmende bestätigen binnen 14 Tagen mit dem eigenen Konto.

**Nachweis (`SafetyRecord`):** Person, Vorlage, Version, Zeitpunkt, Antworten
als Abbild (Beschriftung, Typ, Wert), optional der Termin. Unveränderbar.

**Regeln:**

- Bestätigen kann nur ein eigenes Konto mit Inhaltsrolle, nie das
  Wachenterminal und nie ein Auditor.
- Vorlagen mit mündlichem Teil lassen sich nur über einen offenen Termin
  bestätigen.
- Frist: letzter Nachweis plus Intervall. „Offen“ ohne Nachweis oder nach
  Ablauf, „bald fällig“ in den letzten 30 Tagen, sonst „erledigt“.
- Verwalten dürfen Master-Admin, Schichtleitung und die Funktion
  „Sicherheit / Arbeitsschutz“.
- Mitgelieferte Vorlagen entstehen als Entwurf. Nichts gilt, bevor die Wache
  es freigibt.

**Was man sieht:** Reiter „Arbeitssicherheit“ mit den Unterpunkten Übersicht
und Unterweisungen. Mitglieder sehen ihre Unterweisungen mit Zustand und
bestätigen sie. Die Leitung sieht je Unterweisung „n von m unterwiesen“, legt
Termine an und pflegt Vorlagen. Die Übersicht der Wache zeigt eine Karte mit
den eigenen offenen Unterweisungen.

## Offen für den Betreiber

- Ob Rettungsfachpersonal ohne Kurs als Ersthelfer zählt (Schritt 3).
- Ob die elektronische Bestätigung die „Unterschrift“ nach § 14 BioStoffV und
  § 14 GefStoffV erfüllt, ist nicht abschließend geklärt. Die Software hält
  deshalb den mündlichen Termin und die persönliche Bestätigung getrennt fest.
