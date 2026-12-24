# ADR-0004: Schlüsselvertrauen, Passphrase und Klartextsperre im Chat

- Status: Angenommen (Auftrag des Betreibers vom 24.12.2026)
- Betrifft: Server, Web-Oberfläche, App 1.3
- Ersetzt in ADR-0003 den Satz, dass das Web keine Sicherheitsnummern speichert

## Anlass

Auch der Betreiber soll private Unterhaltungen nicht lesen können. Zwei Angreifer
sind gemeint:

1. **Neugieriger Betreiber oder Admin:** hat Datenbank, Backups, Protokolle und kann
   jedes Anmelde-Passwort zurücksetzen.
2. **Verändernder Betreiber:** ändert zusätzlich, was der Server antwortet, zum
   Beispiel den öffentlichen Schlüssel eines Kollegen.

Verfahren und Nachrichtenformat (P-256, ECDH-ES, A256GCM, PBKDF2-SHA-256 mit 600.000
Runden) bleiben unverändert.

## Entscheidung

1. **Kein Klartext.** Jeder Sendeweg (Wachenchat, Gruppe, Einzelchat, Post; Web und
   API) weist Anfragen mit lesbarem Text, Betreff oder `is_encrypted: false` ab. Die
   Eingabefelder haben keinen `name`: Ohne JavaScript schickt der Browser sie nicht.
2. **Passphrase.** Neue Passphrasen brauchen 14 Zeichen und dürfen weder bekannt noch
   der eigene Name sein. Ein Knopf schlägt sechs zufällige Wörter aus 2048 vor
   (66 Bit). Web und App prüfen gleich. Der Server kann das nicht prüfen, weil er die
   Passphrase nie sieht. Bestehende Schlüssel gelten weiter; „Passphrase ändern“
   umschließt denselben Schlüssel auf dem Gerät neu.
3. **Bekannte Schlüssel.** Web und App merken sich je Konto die erste
   Sicherheitsnummer jedes Kollegen und jede persönliche Bestätigung. Weicht ein
   Schlüssel ab, wird nichts gesendet, bis der Nutzer entscheidet. War der alte
   bestätigt, geht es nur mit einer neuen Bestätigung weiter.
4. **Neue Leser.** Wer in Wachenchat oder Gruppe neu mitlesen kann, wird vor dem
   nächsten Senden genannt. Die Empfänger stehen über dem Schreibfeld. Ein Einzelchat
   geht genau an zwei Personen. Nennt der Server eine Person doppelt, wird nichts
   gesendet: Ein zweiter Eintrag für das eigene Konto bekäme sonst unbemerkt mit.
   Wer erst später einen Schlüssel einrichtet, zählt als neuer Leser.
5. **Ersetzen eines Schlüssels** braucht eine höchstens 15 Minuten alte Anmeldung,
   mit zweitem Faktor, falls eingerichtet. Über die API braucht es das
   Anmelde-Passwort und ist mit zweitem Faktor nur im Browser möglich. Das Konto
   (Hinweis und E-Mail) und alle Kollegen mit Schlüssel werden benachrichtigt.
6. **Gruppen.** Alle Mitglieder erfahren, wer dazukommt. Ein Admin, der nicht
   Mitglied ist, sieht die Gruppe nicht und kann sich nicht selbst aufnehmen.
7. **Noch nicht verglichen.** Der Einzelchat nennt in Web und App, wenn die
   Sicherheitsnummer noch nicht verglichen ist.
8. **Konto-ID.** Die App erkennt ihren eigenen Schlüssel wieder, auch wenn der Server
   plötzlich eine andere Konto-ID nennt. Sonst wären alle Bestätigungen vergessen.
9. **Entsperrter Schlüssel im Browser.** Browser schreiben `sessionStorage` auf die
   Festplatte; dort blieb der Schlüssel im Test auch nach Sperren, Abmelden und
   Neustart lesbar. Deshalb liegt dort nur noch eine von zwei Hälften, die andere in
   `window.name`, also im Arbeitsspeicher des offenen Fensters.
10. **Schwache alte Passphrase.** Beim Entsperren weisen Web (unter 14 Zeichen) und
    App (alle Regeln) darauf hin.

## Was das leistet und was nicht

| | aus Datenbank und Backups | bei verändertem Server, App | bei verändertem Server, Web |
| --- | --- | --- | --- |
| Inhalt alter Nachrichten | nicht lesbar, solange die Passphrase stark und geheim ist | wie links | lesbar, sobald jemand den Chat im Browser entsperrt |
| untergeschobener Schlüssel | – | fällt auf, wenn der echte Schlüssel vorher bekannt war; sonst nur beim Vergleich der Nummern | die Prüfung selbst kommt vom Server |

Offen bleiben:

- **Web:** Der Programmcode kommt bei jedem Laden vom Server. Wer ihn verändert, kann
  Passphrase und Texte abgreifen. Vertrauliches gehört in die installierte App.
- **Erster Kontakt:** Der erste Schlüssel gilt als echt, bis jemand vergleicht. Dafür
  muss niemand den Server umbauen: Wer das Passwort eines Kollegen ohne Chat-Schlüssel
  zurücksetzt, kann in dessen Namen einen einrichten und neue Nachrichten an ihn lesen.
- **Name mit neuer Konto-ID:** Ein verändernder Server kann unter dem Namen eines
  Kollegen ein anderes Konto zeigen. Der Chat nennt es dann „noch nicht verglichen“.
- **Station im Wachenchat:** Nennt ein verändernder Server der App eine andere Wache,
  beginnt die Liste der bekannten Leser neu. Die Zeile „Geht an“ nennt sie trotzdem.
- **Keine Absendersignatur:** Ein verändernder Server kann Nachrichten in fremdem
  Namen einstellen oder zurückhalten. Mitlesen kann er dadurch nicht.
- **Namen kommen vom Server.** Er kann ein Konto anders benennen.
- **Schwache alte Passphrasen** lassen sich aus der Datenbank durchprobieren. Grob
  gerechnet mit 15.000 Versuchen je Sekunde und Grafikkarte (Annahme, nicht gemessen):
  ein typisches selbst gewähltes Wort mit Ziffern in Stunden bis Monaten, egal ob 8 oder
  10 Zeichen; sechs zufällige Wörter in vielen Millionen Jahren, auch mit tausend Karten
  noch zehntausende Jahre.
- **Geräte:** Wer den Computer oder das Wachenterminal verwaltet, kann Eingaben und
  Bildschirm mitlesen. Browserdaten aus der Zeit vor Punkt 9 können den Schlüssel noch
  enthalten: auf gemeinsam genutzten Computern einmal alle Browserdaten löschen.
- **Wachenterminal:** Es löscht beim Abmelden den Browserspeicher und vergisst damit
  auch bestätigte Sicherheitsnummern.
- **Gleiches Passwort:** Das Anmelde-Passwort sieht der Server bei der Anmeldung.
  Wer es auch als Passphrase nimmt, gibt sie damit preis.
- **Browserspeicher** gilt je Browser und Adresse. Im privaten Fenster oder nach dem
  Löschen der Browserdaten beginnt das Merken neu.

Sichtbar bleiben für den Betreiber: wer wem wann schreibt, Gruppennamen und
Mitglieder, Größe von Nachrichten und Dateien.

## Altbestand

Vor der Verschlüsselung gespeicherte Wachenchat-Zeilen (`ChatMessage` mit
`is_encrypted=False`) können in alten Installationen noch lesbar sein. Web und App
kennzeichnen sie. Prüfen:

```bash
python manage.py shell -c "from core.models import ChatMessage; print(ChatMessage.objects.filter(is_encrypted=False).count())"
```

Staffeta löscht sie nicht von selbst; darüber entscheidet der Betreiber. Auch alte
Backups können sie enthalten.
