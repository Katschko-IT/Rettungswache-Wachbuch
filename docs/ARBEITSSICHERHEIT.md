# Arbeitssicherheit

Stand: Dezember 2026. Modul „Arbeitssicherheit“ in Staffeta, Schritt 1 (Kern,
Schalter, Unterweisungen). Grundlage ist die Spec
`docs/superpowers/specs/2026-12-18-arbeitssicherheit-design.md`. Dieses Dokument
ist eine Produktnotiz und keine Rechtsberatung.

## 1. Zweck und Schalter

Das Modul führt Nachweise der Arbeitssicherheit einer Wache: Unterweisungen mit
Fristen. Es ist nach der Installation ausgeschaltet. Die Wache schaltet es unter
den Einstellungen ein, und jeder Unterpunkt hat einen eigenen Schalter:

- **Arbeitssicherheit aktiviert** (`safety_enabled`, Ausgangszustand aus): schaltet
  das gesamte Modul und den Reiter mit seinen Unterpunkten ein oder aus.
- **Unterweisungen aktiviert** (`safety_trainings_enabled`, Ausgangszustand an):
  zeigt den Unterpunkt „Unterweisungen“, sobald das Modul an ist.
- **Namen offener Unterweisungen anzeigen** (`safety_names_agreed`, Ausgangszustand
  aus): erst wenn die Wache das einschaltet, sieht die Leitung die Namen der
  Personen, deren Unterweisung offen ist. Sonst sieht sie nur Zahlen.

## 2. Was das Modul speichert und was nicht

Gespeichert werden: Formularvorlagen mit Versionen, Termine mündlicher
Unterweisungen (wer, wann, welche Version), Nachweise der Bestätigung (Person,
Vorlage, Version, Zeitpunkt, Antworten als Abbild) und die Frist je Person.

Nicht gespeichert und nicht angezeigt werden:

- kein Verbandbuch, keine Unfallanzeige, keine Erfassung von
  Nadelstichverletzungen, keine Vorsorgeergebnisse, keine Schwangerschaften.
  Diese Vorgänge enthalten Gesundheitsdaten. Sie bleiben auf dem Meldeblock, im
  Portal der Unfallkasse oder in der Personalverwaltung.
- keine Testpunkte, keine Verweildauer und keine Gründe für eine fehlende
  Teilnahme.
- keine Rangliste und keine Auswertung je Person über die Frage „offen oder
  erledigt“ hinaus.

Jedes Freitextfeld trägt den Hinweis „Keine Gesundheits-, Patienten- oder
Einsatzdaten eintragen.“ Die Software prüft den Inhalt nicht; das bleibt Aufgabe
der Wache.

Nachweise sind unveränderlich. Eine Korrektur ist eine neue Version oder ein
neuer Nachweis, nie eine Änderung am alten Eintrag. Ein Nachweis hängt an seiner
Person, nicht an einem gemeinsamen Konto. Das Wachenterminal und Auditoren können
nichts bestätigen.

## 3. Unterweisungen

**Ablauf.** Verwalten dürfen die Master-Admin-Rolle, die Schichtleitung und die
Funktion „Sicherheit / Arbeitsschutz“. Sie legen eine Formularvorlage an und
setzen sie in Kraft. Jede Vorlage hat Felder fester Art: Bestätigung, Ja/Nein,
Auswahl und kurzer Text (höchstens 200 Zeichen). Höchstens 30 Felder je Version.

Es gibt zwei Wege zur Bestätigung:

- **Selbst-Bestätigung:** Bei Unterweisungen ohne mündlichen Teil bestätigt die
  Person im eigenen Konto, dass sie unterwiesen wurde.
- **Mündlicher Termin:** Bei Unterweisungen mit mündlichem Teil legt die Leitung
  einen Termin an. Teilnehmende bestätigen binnen 14 Tagen nach dem Termin mit
  ihrem eigenen Konto. Ohne offenen Termin ist keine Bestätigung möglich.

Eine Bestätigung ersetzt nie die mündliche Unterweisung nach § 14 BioStoffV und
§ 14 GefStoffV.

**Fristregel.** Die Frist ist der letzte Nachweis plus das Intervall in Monaten.
Fällt das Datum auf einen kürzeren Monat, gilt der letzte Tag des Monats (31. Januar
plus 1 Monat ist der letzte Februartag). Der Zustand ist:

- „offen“: nie unterwiesen oder die Frist ist abgelaufen,
- „bald fällig“: die Frist endet in den nächsten 30 Tagen,
- „erledigt“: sonst. Vorlagen ohne Intervall gelten nach dem ersten Nachweis als erledigt.

**Mitgelieferte Vorlagen.** Die Wache kann unter „Mitgelieferte Vorlagen
übernehmen“ acht Vorlagen übernehmen: allgemeine Sicherheitsunterweisung,
Infektionsschutz und Biostoffe, Gefahrstoffe und Desinfektionsmittel, Heben und
Tragen, Brandschutz, Schutzausrüstung, Fahrzeuge und Einsatzfahrten sowie
Übergriffe und belastende Einsätze. Jede kommt als Entwurf mit Version 1 und dem
Hinweis, dass die Inhalte mit Fachkraft für Arbeitssicherheit und Betriebsarzt
anzupassen sind. Nichts gilt, bevor die Wache die Vorlage in Kraft setzt. Titel,
die schon vorhanden sind, werden übersprungen. Ein zweiter Klick legt also nichts
doppelt an. Die Vorlagen sind Gliederungen in Stichpunkten; die Rechtsgrundlage steht nur als Verweis dabei. Sie enthalten keinen Fach- oder Rechtstext. `docs/ROADMAP.md` nennt mitgelieferte medizinische Inhalte und Rechtstexte unter „Bewusst nicht“. Ob diese Gliederungen dazu zählen, entscheidet der Betreiber; ohne die Vorlagen bleibt das Modul vollständig nutzbar.

**Wer verwaltet.** Nur die oben genannten Verwaltenden sehen Entwürfe und
außer Kraft gesetzte Vorlagen, legen Termine an und sehen den Stand der Wache.

## 4. Rechtlicher Rahmen (keine Rechtsberatung)

- **§ 12 ArbSchG und § 4 DGUV Vorschrift 1:** Unterweisung vor Aufnahme der
  Tätigkeit, danach mindestens jährlich.
- **§ 14 BioStoffV und § 14 GefStoffV:** mündliche Unterweisung, mindestens
  jährlich. Inhalt und Zeitpunkt werden festgehalten, und die unterwiesene Person
  bestätigt. Ob eine elektronische Bestätigung die Unterschrift erfüllt, ist nicht
  abschließend geklärt. Die Software hält den mündlichen Termin und die persönliche
  Bestätigung deshalb getrennt fest. Bis das geklärt ist, bleibt eine unterschriebene Teilnehmerliste der sichere Weg (offene Entscheidung Nr. 10 in `docs/ROADMAP.md`).
- **Aufbewahrung:** Die Nachweise haben keine gesetzlich festgelegte Frist. Üblich
  sind fünf Jahre. Die Wache legt die Frist fest.

## 5. Mitbestimmung und Datenschutz

- **Personalrat:** Das Modul ist mitbestimmungspflichtig nach § 72 Abs. 3 und
  Abs. 4 Nr. 7 LPVG NRW. Die Wache sollte vor dem Einschalten eine
  Dienstvereinbarung schließen. Die Software erzwingt das nicht.
- **Datenschutz:** Die Verarbeitung richtet sich nach § 18 DSG NRW. Namen offener
  Personen zeigt das Modul der Leitung nur, wenn die Wache den Schalter
  „Namen offener Unterweisungen anzeigen“ einschaltet.

## 6. Ausbau

Schritt 2 (siehe Spec): Gefährdungsbeurteilungen mit Maßnahmen und
Wirksamkeitskontrolle, Prüfungen von Arbeitsmitteln, Erinnerungen.

Schritt 3 (siehe Spec): Gefahrstoffe und Betriebsanweisungen, benannte Personen,
Meldung von Gefahren und Beinahe-Unfällen, Begehungen, Wegweiser „Erste Hilfe und
Unfall“.
