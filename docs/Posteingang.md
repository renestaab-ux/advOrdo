# Posteingang

Der Posteingang sammelt neue Dokumente aus zwei Quellen und schlägt vor, zu welcher Akte sie gehören:

- **Überwachte Ordner**, etwa der Zielordner des Scanners oder der Ordner, in den Dokumente aus beA gespeichert
  werden.
- **E-Mail**: ein Ordner im E-Mail-Programm (der Posteingang des Postfachs oder ein bestimmter Ordner). Voraussetzung
  ist die E-Mail-Anbindung über MCP (siehe [E-Mail-Anbindung](E-Mail-Anbindung.md)).

Einrichten: **Einstellungen → Posteingang**. Dort stehen die Ordner, der E-Mail-Ordner und wie oft advOrdo nachsieht
(Voreinstellung alle 5 Minuten, solange advOrdo läuft; „Jetzt abrufen“ geht immer).

## Ablauf

1. advOrdo sieht nach. Neue Dateien werden unverändert in den Ordner `posteingang` der Arbeitsumgebung kopiert
   (Name = SHA-256) und einmal gelesen, Scans mit Texterkennung. Eine Datei, die sich in den letzten 20 Sekunden
   noch geändert hat, wartet bis zum nächsten Abruf.
2. Die Startseite zeigt die Zahl der neuen Eingänge und die neuesten mit der vorgeschlagenen Akte.
3. Im **Kontrollfenster** (Startseite → „Prüfen und zuordnen“) steht links die Liste, in der Mitte der Text der
   Datei, rechts die Zuordnung:
   - vorgeschlagene Akten mit Begründung und Fundstelle (Klick zeigt die Stelle im Text),
   - erkannte Angaben: Art, Datum, Gericht, gerichtliches Aktenzeichen, Zeichen des Absenders,
   - Fristen und Termine zum Übernehmen (Datum und Bezeichnung änderbar),
   - das gerichtliche Aktenzeichen, wenn die Akte ein Verfahren ohne Aktenzeichen hat.
4. **Zuordnen** übernimmt die Dateien in die Akte (Ordner „Posteingang/<Bezeichnung>“, bei E-Mails „E-Mail“ und
   „E-Mail/Anhänge“) und trägt das Gewählte ein. **Ablehnen** (mit freiwilligem Grund) legt den Eingang unter
   „Abgelehnt“ ab; von dort lässt er sich zurückholen.

Nichts kommt ohne Bestätigung in eine Akte.

## Wie die Vorschläge entstehen

Regelbasiert und ohne Sprachmodell, damit jede Begründung nachprüfbar ist und nichts das Gerät verlässt:

| Hinweis | Punkte |
| --- | --- |
| Eigenes Aktenzeichen der Akte (mit „Zeichen“, „Az.“ o. Ä. davor oder länger als 6 Zeichen) | 100 |
| Kurzes eigenes Aktenzeichen ohne „Zeichen“ davor | 60 |
| Dieselbe Datei liegt schon in der Akte | 100 |
| Gerichtliches Aktenzeichen eines Verfahrens oder des Gerichts | 90 |
| Aktenzeichen eines anderen Beteiligten (z. B. der Gegenseite) | 80 |
| Absender-Adresse gehört einem Beteiligten der Akte | 50 |
| Name von Mandant oder Gegner | 40 |
| Name eines anderen Beteiligten | 20 |
| Nur der Nachname von Mandant oder Gegner | 15 |
| Akte ist nicht laufend | −15 |

Ab 90 Punkten „passt sicher“, ab 40 „passt wahrscheinlich“, darunter „nur ein Hinweis“. Vorausgewählt wird die
beste Akte erst ab 40 Punkten.

Ein eigenes Aktenzeichen mit Zusatz (etwa „3/26 RS“) wird auch ohne den Zusatz erkannt („Ihr Zeichen: 3/26“),
weil Gerichte und Gegner das Kürzel oft weglassen. Die Begründung sagt dann „im Dokument ohne Zusatz“.

## Zustellung

Wann ein Schriftstück zugestellt wurde, steht meist nicht im Schreiben selbst: bei Zustellung an die Partei auf
dem Umschlag, bei Zustellung an den Anwalt im beA (Empfangsbekenntnis). Das Kontrollfenster hat dafür das Feld
„Zugestellt am“ mit der Quelle (Umschlag, beA, Empfangsbekenntnis, laut Dokument, Sonstiges). Bei Klage, Urteil,
Beschluss, Verfügung, Mahnbescheid, Ladung und ähnlichen Schriftstücken sowie bei jeder Frist „nach Zustellung“
hebt advOrdo das Feld hervor, solange es leer ist. Nennt das Schreiben selbst ein Datum („zugestellt am …“), steht
es als Vorschlag mit Fundstelle im Feld.

Mit dem eingetragenen Tag rechnet advOrdo Fristen wie „binnen zwei Wochen nach Zustellung“ sofort aus. Beim
Zuordnen wird der Tag an allen übernommenen Dateien gespeichert; in den Details des Dokuments lässt er sich
ändern oder löschen, jede Änderung steht im Verlauf.

## Ordner

- Gelesen werden PDF, DOCX, TXT und Markdown. Andere Dateien bleiben unbeachtet.
- Die Ordner werden nur gelesen. Wer möchte, stellt je Ordner „nach dem Zuordnen in den Unterordner
  ‚advOrdo übernommen‘ verschieben“ ein; dieser Unterordner wird nicht wieder durchsucht.
- Dieselbe Datei (gleiche Prüfsumme) erscheint nur einmal, auch wenn sie abgelehnt wurde oder in einem zweiten
  Ordner liegt.

## E-Mail

- Gezählt wird ab dem Einschalten; ältere Nachrichten holt man wie bisher mit „+ E-Mail“ in der Akte.
- Je Abruf schaut advOrdo die neuesten Nachrichten des Ordners an (Voreinstellung 30).
- Ordnerwahl: Kennt das Suchwerkzeug des E-Mail-Programms einen Suchbereich (eM Client: `location` mit
  `special_folders` bzw. `folder_ids`), wird er verwendet. Sonst sucht advOrdo überall und behält die Nachrichten,
  die den gewählten Ordner nennen. Bietet das Programm ein lesendes Werkzeug zum Auflisten der Ordner an, erscheinen
  die Ordner zur Auswahl; sonst trägt man den Namen ein.
- Am Postfach ändert advOrdo nichts; es gelten dieselben Sperren wie bei der E-Mail-Anbindung.

## Speicherort

Einträge und Einstellungen liegen in der Aktendatenbank der aktiven Arbeitsumgebung (Tabellen `posteingang`,
`posteingang_datei`, `posteingang_gesehen`), die Kopien der Dateien im Ordner `posteingang` daneben.
