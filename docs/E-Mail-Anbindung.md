# E-Mail-Anbindung über MCP

advOrdo holt E-Mails samt Anhängen aus einem E-Mail-Programm in eine Akte. Angebunden wird der MCP-Server des
E-Mail-Programms (Model Context Protocol); advOrdo ist dabei der MCP-Client. Es ist an kein Programm gebunden.

## Einrichten (Einstellungen → E-Mail)

1. „E-Mail-Anbindung verwenden“ einschalten (Voreinstellung: aus).
2. Verbindungsart wählen und eintragen:

| Programm | Verbindungsart | Eintrag |
|---|---|---|
| eM Client | Programm starten | Programm: `…\AppData\Local\Microsoft\WindowsApps\emclient.mcp.exe`, Argumente leer, Geheimnis als Umgebungsvariable: `EMC_MCP_SECRET` (alternativ Argumente `--mcp-secret {geheimnis}`) |
| Mailbird Next | Lokale Adresse | Adresse aus Einstellungen → Wingman AI, z. B. `https://127.0.0.1:52000/mcp`; Geheimnis = Token |
| Thunderbird (Zusatzmodul thunderbird-mcp) | Programm starten | Programm: `node`, Argumente: Pfad zu `mcp-bridge.cjs` |

3. Geheimnis bzw. Token aus dem E-Mail-Programm einfügen und speichern. Es liegt im Schlüsselbund des Systems und
   wird nie angezeigt. In den Argumenten steht dafür `{geheimnis}`.
4. „Verbinden und prüfen“: advOrdo fragt die Werkzeuge ab und ordnet sie zu (Nachrichten suchen, Nachricht lesen,
   Anhänge auflisten, Anhang holen). Die Zuordnung lässt sich ändern.

Im E-Mail-Programm nur die beruflichen Konten für MCP freigeben.

## Benutzen (Akte → „+ E-Mail“)

Die Suche ist mit dem Aktenzeichen vorbelegt. Gewählte E-Mails werden als Dokument im Ordner „E-Mail“ abgelegt
(Kopf mit Von, An, Datum, darunter der Text), Anhänge in PDF, Word oder Text im Ordner „E-Mail/Anhänge“. Danach
laufen Einlesen, Normzitate und Dokumentdatum wie bei jeder Datei. Fristen und Termine aus der E-Mail schlägt der
Reiter „Fristen“ unter „Vorschläge aus Dokumenten“ vor; berechnet wird mit dem Fristenrechner, übernommen wird nur,
was du bestätigst.

## Datenschutz und Sicherheit

- advOrdo liest nur. Werkzeuge, deren Name auf Senden, Löschen, Verschieben, Archivieren, Markieren, Entwürfe oder
  andere Änderungen hinweist (oder die der Server als zerstörerisch kennzeichnet), sind gesperrt und lassen sich
  auch von Hand nicht zuordnen.
- Lokale Adressen nur auf diesem Rechner (`localhost`, `127.0.0.1`); der Kern öffnet keinen Port.
- Jeder Aufruf steht im Protokoll der Online-Anfragen (Einstellungen → Diagnose) mit Werkzeug und Suchbegriff, ohne
  Geheimnis und ohne Inhalt der Antwort.
- Übernommene E-Mails sind Dokumente der Akte: an eine externe KI gehen sie nur mit „Externe KI einbinden“.
