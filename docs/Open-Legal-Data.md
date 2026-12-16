# Open Legal Data (de.openlegaldata.io)

**Stand der Prüfung: 16.12.2026.** Alle Angaben wurden gegen echte Aufrufe des MCP-Servers (Version 1.27.2)
geprüft; die aufgezeichneten Antworten liegen in `core/tests/fixtures/oldp/` (Texte gekürzt). Vor jeder Änderung an
`core/juracore/rechtsprechung/oldp.py` diese Datei lesen und die Schnittstelle erneut prüfen, am schnellsten über die
Diagnose („Open Legal Data (MCP)“, eine Anfrage).

## Was die Quelle ist

- Betreiber: Digital Commons Law Clinic e. V. (Berlin), ehrenamtlich. Quellcode (MIT): `github.com/openlegaldata/oldp`,
  Beschreibung der MCP-Schnittstelle dort unter `docs/mcp.md`; Kurzfassung: `https://de.openlegaldata.io/pages/api/#mcp`.
- Über 430.000 Entscheidungen **aller** Gerichte und Instanzen: Bundesgerichte, Oberlandes-, Land- und Amtsgerichte,
  Arbeits-, Verwaltungs-, Finanz- und Sozialgerichte, Verfassungsgerichtshöfe (1.154 Gerichte). Damit ist es die
  einzige Quelle von advOrdo mit Land- und Amtsgerichten bundesweit. Zum Vergleich: rechtsprechung-im-internet.de nur
  die obersten Bundesgerichte, gesetze-bayern.de nur bayerische Gerichte, NeuRIS nur Bundesgerichte.
- Lizenz: Datenbank unter der **Open Database License (ODbL) 1.0**; Entscheidungen sind amtliche Werke (§ 5 Abs. 1
  UrhG). Jede Entscheidung trägt in advOrdo den Hinweis „Quelle: Open Legal Data (openlegaldata.io), Datenbank unter
  der Open Database License (ODbL) 1.0. Amtliche Werke sind gemeinfrei (§ 5 UrhG); Richtigkeit und Vollständigkeit
  ohne Gewähr, kein amtlicher Text.“
- Die Nutzungsbedingungen verbieten das Durchblättern des ganzen Bestands und das Umgehen der Grenzen. advOrdo lädt
  nur einzeln geöffnete oder zitierte Entscheidungen.

## Warum MCP und nicht REST

JuraBox Lite nutzt die REST-Schnittstelle (`/api/`). advOrdo nutzt den MCP-Server (`/mcp`), weil er ohne Konto viel
mehr erlaubt:

| Zugang | MCP | REST |
|---|---|---|
| ohne Konto | **500 Anfragen je Stunde und IP-Adresse** | 100 Anfragen je Tag und IP-Adresse |
| mit kostenlosem Konto und API-Token | 1.000 je Stunde, gemeinsam mit REST | dasselbe Kontingent |
| mit vervollständigtem Profil | 2.000 je Stunde | dasselbe |

Weitere Vorteile: `get_case` liefert den Text als Klartext (eine Zeile je Absatz, Randnummer am Zeilenanfang) statt
HTML, das bereinigt werden müsste; `search_cases` nennt das Aktenzeichen schon im Treffer.

## Zugang

- Adresse `https://de.openlegaldata.io/mcp`, Transport „Streamable HTTP“ **ohne Sitzung**: keine `Mcp-Session-Id`,
  `initialize` ist nicht nötig. Jeder Aufruf ist ein einzelnes `POST` mit JSON-RPC `tools/call`; Kopfzeilen
  `Content-Type: application/json`, `Accept: application/json, text/event-stream`, `MCP-Protocol-Version: 2025-06-18`.
  Die Antwort ist JSON (`result.content[0].text` enthält wiederum ein JSON-Dokument); advOrdo liest zur Sicherheit auch
  die SSE-Form (`data:`-Zeilen).
- Token (freiwillig): `Authorization: Token <token>`, erzeugt auf `https://de.openlegaldata.io/accounts/api/`
  (Konto → API; wird nur einmal angezeigt). advOrdo speichert es im Schlüsselbund des Systems (Eintrag `ki-oldp`,
  wie die API-Schlüssel der KI), sonst in `ki-schluessel.json` (nur für den Benutzer lesbar).
- Fehler: `429` mit `Retry-After` (Kontingent erschöpft), `401` (Konto nötig oder Token ungültig). Der Betreiber kann
  die Suchwerkzeuge für anonyme Aufrufe sperren (`DJANGO_MCP_SEARCH_REQUIRE_AUTH`); am 16.12.2026 war das nicht der
  Fall. Dann hilft das Token.
- Fehler eines Werkzeugs kommen als `{"error": "…", "hint": "…"}` im Ergebnistext, nicht als HTTP-Fehler.

## Werkzeuge, die advOrdo nutzt

Nur lesende; `submit_feedback` (sendet eine E-Mail) und alle übrigen lehnt `oldp.rufe` ab.

| Zweck | Werkzeug und Argumente |
|---|---|
| Zitat online prüfen | `filter_cases(file_number=<Aktenzeichen genau>, limit=20)` |
| Suche mit Volltext oder Norm | `search_cases(query, court_code, start_date, end_date, cited_law_book, cited_law_section, sort, limit=50)` |
| Suche nach Aktenzeichen, Gericht, Zeitraum | `filter_cases(file_number, court_slug, date_after, date_before, limit=50, offset)` |
| Gericht aus einer Eingabe | `list_courts(search="OLG München", limit=5)` |
| Volltext | `get_case(case_id)` |
| Kontingent (Diagnose, Einstellungen) | `whoami()` |

### Felder und Stolperfallen

1. `search_cases` hat **kein `offset`**: höchstens 50 Treffer je Suche, kein Weiterblättern. `filter_cases` blättert
   mit `offset` (advOrdo höchstens 200 Treffer).
2. `search_cases` nennt das Gericht nur als **Kürzel** (`court: "AGSAARB"`) mit `court_level_of_appeal`. Ein ganzes
   Gerichteverzeichnis lässt sich über MCP nicht laden (`list_courts` höchstens 100, ohne `offset`). advOrdo zeigt
   deshalb bekannte Kürzel als Namen (Bundesgerichte, über die Gerichtsauswahl aufgelöste) und sonst
   „Amtsgericht (AGSAARB)“; nach dem Öffnen steht der volle Name da.
3. `filter_cases` und `get_case` nennen das Gericht mit Namen („Oberlandesgericht München“). advOrdo kürzt wie zitiert
   („OLG München“, „BGH“, „KG“), damit der Vergleich mit dem Zitat passt.
4. `file_number` bei `filter_cases` ist ein **genauer** Treffer (Leerzeichen normalisiert).
5. Norm in der Suche: Buch klein (`bgb`, `gg`, mehrteilig mit Bindestrich `sgb-x`), Paragraf als Nummer (`536`,
   `573c`), Artikel als `art-<n>`. Ohne Suchwort sendet advOrdo `query="*"`.
6. `query` versteht Lucene: Standard UND, „genaue Wendung“, `mietr*`, `-Wort`, `OR` nur groß.
7. Sortierung: `relevance` (Standard), `date`, `most_cited`; andere Werte ergeben einen Fehler.
8. Leseadresse einer Entscheidung: `https://de.openlegaldata.io/case/<slug>` **ohne** Schrägstrich am Ende.
9. `snippets` der Suche enthalten `<em>`-Markierungen und teils viel Leerraum; advOrdo entfernt beides.

### Text von `get_case`

Klartext, eine Zeile je Absatz. Überschriften („Tenor“, „Tatbestand“, „Entscheidungsgründe“, „Gründe“, „Leitsatz“)
stehen auf eigener Zeile, Randnummern am Zeilenanfang („12 Die Revision ist …“). Tabellen werden zu einzelnen kurzen
Zeilen („100“, „40 - 8,33 % -“). advOrdo zählt deshalb nur fortlaufende Nummern als Randnummer (Lücken nur, wenn ein
Satz folgt) und hängt Tabellenzeilen an den Absatz davor. Gliederungsmarken („I.“, „a)“) werden eigene Absätze ohne
Randnummer, die Unterschriften am Ende ebenso. Reste der Webseite („Diese Entscheidung zitiert“) fallen weg.

Bei vielen Entscheidungen, vor allem bayerischen, **fehlen die Randnummern** im Text (z. B. OLG München
14 U 2300/25 e). Für bayerische Gerichte bleibt deshalb gesetze-bayern.de zuständig.

Die Antwort von `get_case` (JSON) wird unverändert unter ihrer SHA-256-Prüfsumme archiviert:
`RECHTSPRECHUNG/oldp/<sha256>.json`.

## Wo es in advOrdo wirkt

- **Einstellungen → Rechtsquellen → Open Legal Data**: an/aus (Standard aus, weil Suchbegriffe an einen privaten
  Verein gehen), API-Token, „Kontingent abfragen“.
- **Akte → Rechtsprechung der Akte → Online prüfen**: Zitate von Gerichten außerhalb Bayerns und der
  Bundes-Verzeichnisse; Bundesgerichte, solange NeuRIS aus ist. Gesendet wird nur das Aktenzeichen, nie das eigene
  Verfahren. „Volltext laden“ holt die Entscheidung dann von Open Legal Data.
- **Rechtsprechung → Online suchen → Open Legal Data**: Gericht (frei, z. B. „LG Augsburg“), Aktenzeichen, Volltext,
  Norm, Zeitraum, Sortierung.
- **Diagnose**: „Open Legal Data (MCP)“ fragt `whoami` ab (Zugang, freie Anfragen).
- **Netzprotokoll**: jede Anfrage mit Zweck und den gesendeten Argumenten, nie mit dem Token.

## Nicht umgesetzt (möglich)

- Zitationsgraph: „Entscheidungen zu dieser Norm“ (`get_cases_for_law`), zitierende Entscheidungen
  (`get_citing_cases`), ähnliche Entscheidungen (`get_similar_cases`).
- `validate_citation` als Prüfung für Normzitate.
- Open Legal Data als Wissensquelle im KI-Chat (nur mit ausdrücklicher Freigabe, weil dann Suchbegriffe aus der Akte
  das Gerät verlassen würden).
- Anmeldung per OAuth statt Token.
