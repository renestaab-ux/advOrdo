import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from juracore import netzprotokoll, rpc
from juracore.dokumente import akte
from juracore.mailanbindung import anbindung, mcp

SERVER = Path(__file__).parent / "fixtures" / "mcp_mailserver.py"


@pytest.fixture
def kern(tmp_path):
    k = rpc.Kern(tmp_path / "wissen.sqlite", tmp_path / "archiv")
    yield k
    netzprotokoll.einrichten(None)


def aufruf(kern, methode, **params):
    antwort = kern.bearbeite(json.dumps({"id": 1, "method": methode, "params": params}))
    assert "error" not in antwort, antwort
    return antwort["result"]


def einrichten(kern, tmp_path, protokoll=None, *zusatz):
    argumente = [str(SERVER), "--mcp-secret", "GEHEIM"] + ([str(protokoll)] if protokoll else []) + list(zusatz)
    return aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
                  argumente=argumente, geheimnis="GEHEIM")


def test_voreinstellung_aus_und_ohne_geheimnis(kern):
    stand = aufruf(kern, "mail.einstellungen")
    assert stand["aktiv"] is False and stand["geheimnis_gesetzt"] is False
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "mail.suchen", "params": {"text": "x"}}))
    assert "ausgeschaltet" in fehler["error"]["message"]


def test_geheimnis_wird_platzhalter_und_nie_zurueckgegeben(kern, tmp_path):
    stand = einrichten(kern, tmp_path)
    assert stand["argumente"][-1] == "{geheimnis}"
    assert "GEHEIM" not in json.dumps(stand)
    assert stand["geheimnis_gesetzt"] is True
    # Ohne Schlüsselbund in einer nur für den Benutzer lesbaren Datei, nicht in mail-mcp.json.
    assert "GEHEIM" not in kern.mail_datei.read_text(encoding="utf-8")
    assert anbindung.lade_geheimnis(kern.mail_datei) == "GEHEIM"


def test_pruefen_ordnet_zu_und_sperrt(kern, tmp_path):
    einrichten(kern, tmp_path)
    stand = aufruf(kern, "mail.pruefen")
    assert stand["server"] == "Testmail 1.0"
    assert stand["zuordnung"] == {"suchen": "search_emails", "lesen": "get_email_data", "anhaenge": None,
                                  "anhang": "get_attachment"}
    gesperrt = {w["name"] for w in stand["werkzeuge"] if w["gesperrt"]}
    assert gesperrt == {"send_email", "delete_email", "display_email", "save_attachment_to_file"}
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "mail.einstellungen_setzen",
                                        "params": {"zuordnung": {"lesen": "delete_email"}}}))
    assert "gesperrt" in fehler["error"]["message"]


def test_suchen_und_uebernehmen_mit_anhang(kern, con, tmp_path):
    protokoll = tmp_path / "server.jsonl"
    einrichten(kern, tmp_path, protokoll)
    aufruf(kern, "mail.pruefen")
    kern.con = con
    a = akte.akte_anlegen(kern.akten, "Muster ./. Beispiel")
    gefunden = aufruf(kern, "mail.suchen", text="12/26")
    assert [t["betreff"] for t in gefunden["treffer"]] == ["Ihr Zeichen 12/26 – Fristsetzung"]
    t = gefunden["treffer"][0]
    assert t["von"] == "Amtsgericht Augsburg <poststelle@ag-a.example>" and t["datum"].startswith("2026-12-01")

    ergebnis = kern.hintergrund_starten("mail.uebernehmen", {"akte_id": a["id"], "nachrichten": [t["roh"]]},
                                        warten=True)
    e = ergebnis["ergebnis"]["ergebnisse"][0] if "ergebnis" in ergebnis else ergebnis
    assert "fehler" not in e, e
    assert [x["name"] for x in e["anhaenge"]] == ["Verfuegung.txt"]
    assert e["uebersprungen"] == [{"name": "Bild.png", "grund": "Format wird nicht eingelesen"}]

    docs = {d["dateiname"]: d for d in akte.dokumente(kern.akten, a["id"])}
    mail = docs["E-Mail 2026-12-01 Ihr Zeichen 12 26 – Fristsetzung.md"]
    assert mail["herkunft"] == "E-Mail" and docs["Verfuegung.txt"]["herkunft"] == "E-Mail/Anhänge"
    text = "\n".join(x["text"] for x in akte.dokument(kern.akten, mail["id"])["abschnitte"])
    assert "Von: Amtsgericht Augsburg" in text and "bis zum 15.01.2027" in text

    # Die Fristvorschläge der Akte finden die Frist aus der Mail.
    vorschlaege = aufruf(kern, "akten.kalender_vorschlaege", akte_id=a["id"])
    assert any(v.get("datum") == "2027-01-15" for v in vorschlaege), vorschlaege
    # Auch ein Termin ohne Minutenangabe („um 10 Uhr“) wird erkannt.
    assert any(v.get("art") == "termin" and v["datum"] == "2026-12-18" and v["uhrzeit"] == "10:00"
               for v in vorschlaege), vorschlaege

    # Nie aufgerufen: Senden oder Löschen.
    namen = [json.loads(z).get("params", {}).get("name") for z in protokoll.read_text().splitlines()]
    assert "send_email" not in namen and "delete_email" not in namen
    # Jeder Aufruf steht im Protokoll, ohne Geheimnis.
    eintraege = netzprotokoll.liste(kern.netzprotokoll_datei)["eintraege"]
    mail_eintraege = [x for x in eintraege if "MCP" in x["zweck"]]
    assert any("search_emails" in x["gesendet"] for x in mail_eintraege)
    assert all(x["ort"] == "geraet" for x in mail_eintraege)
    assert "GEHEIM" not in kern.netzprotokoll_datei.read_text(encoding="utf-8")


def test_falsches_geheimnis_gibt_verstaendlichen_fehler(kern, tmp_path):
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER), "--mcp-secret", "{geheimnis}"], geheimnis="FALSCH")
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "mail.pruefen", "params": {}}))
    assert "Falsches Geheimnis" in fehler["error"]["message"]


def test_programm_fehlt(kern, tmp_path):
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=str(tmp_path / "gibtsnicht.exe"),
           argumente=[])
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "mail.pruefen", "params": {}}))
    assert "ließ sich nicht starten" in fehler["error"]["message"]


@pytest.mark.parametrize("adresse", ["https://mail.example.com/mcp", "http://192.168.1.5:8000/mcp", "ftp://x"])
def test_nur_adressen_auf_diesem_rechner(adresse):
    with pytest.raises(ValueError):
        mcp.nur_lokal(adresse)


def test_lokale_adressen_erlaubt():
    assert mcp.nur_lokal("https://127.0.0.1:52000/mcp") == "127.0.0.1"
    assert mcp.nur_lokal("http://localhost:8765/") == "localhost"


def test_zuordnung_mailbird():
    namen = ["get_ui_state", "list_accounts", "list_folders", "list_conversations", "get_conversation",
             "get_message", "search_conversations", "summarize_all_inboxes", "list_attachments",
             "search_attachments", "get_attachment_content", "create_draft", "send_message_now",
             "trash_conversation", "delete_conversation_permanently", "move_conversation", "set_conversation_read",
             "search_contacts", "delete_calendar_event", "archive_conversation", "forward_conversation"]
    z = anbindung.zuordnen([{"name": n} for n in namen])
    assert z == {"suchen": "search_conversations", "lesen": "get_conversation", "anhaenge": "list_attachments",
                 "anhang": "get_attachment_content"}
    for n in ("create_draft", "send_message_now", "trash_conversation", "delete_conversation_permanently",
              "move_conversation", "set_conversation_read", "archive_conversation", "forward_conversation"):
        assert anbindung.gesperrt(n), n


def test_zuordnung_thunderbird():
    namen = ["listAccounts", "listFolders", "searchMessages", "getMessage", "getMessages", "getRecentMessages",
             "displayMessage", "updateMessage", "deleteMessages", "sendMail", "saveDraft", "replyToMessage",
             "searchContacts", "emptyTrash"]
    z = anbindung.zuordnen([{"name": n} for n in namen])
    assert z["suchen"] == "searchMessages" and z["lesen"] == "getMessage"
    assert all(anbindung.gesperrt(n) for n in ("displayMessage", "updateMessage", "deleteMessages", "sendMail",
                                               "saveDraft", "replyToMessage", "emptyTrash"))


def test_destruktiv_markiert_ist_gesperrt():
    assert anbindung.gesperrt("get_thing", {"annotations": {"destructiveHint": True}})


def test_argumente_mit_windows_pfad():
    assert anbindung.argumente_zerlegen('--mcp-secret "abc def" C:\\Pfad\\x') == ["--mcp-secret", "abc def",
                                                                                  "C:\\Pfad\\x"]


class _Handler(BaseHTTPRequestHandler):
    sitzung = "s-1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        assert self.headers["Authorization"] == "Bearer TOKEN"
        n = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "id" not in n:
            self.send_response(202)
            self.end_headers()
            return
        if n["method"] == "initialize":
            r = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "HTTP-Test"}}
        else:
            assert self.headers["Mcp-Session-Id"] == "s-1"
            r = {"tools": [{"name": "search_conversations"}]}
        daten = f"event: message\ndata: {json.dumps({'jsonrpc': '2.0', 'id': n['id'], 'result': r})}\n\n".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Mcp-Session-Id", "s-1")
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        self.wfile.write(daten)


def test_http_mit_ereignisstrom(tmp_path):
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        netzprotokoll.einrichten(tmp_path / "netz.jsonl")
        with mcp.Sitzung(mcp.HttpVerbindung(f"http://127.0.0.1:{server.server_port}/mcp", "Bearer TOKEN")) as s:
            assert s.server["name"] == "HTTP-Test"
            assert [w["name"] for w in s.werkzeuge()] == ["search_conversations"]
        text = (tmp_path / "netz.jsonl").read_text(encoding="utf-8")
        assert "E-Mail-Programm (MCP)" in text and "TOKEN" not in text
    finally:
        server.shutdown()
        netzprotokoll.einrichten(None)


def test_zuordnung_em_client():
    # Werkzeugliste von eM Client (René, 2026-12-15).
    namen = ["rename_folder", "create_email", "copy_folder", "display_conversation", "delete_folder", "display_email",
             "get_attachment", "empty_email_trash_folder", "search_emails_in_conversation", "move_conversations",
             "search_email_conversations", "empty_email_spam_folder", "move_folder", "move_emails",
             "create_email_folder", "list_email_folders", "list_special_email_folders_only", "copy_emails",
             "copy_conversations", "check_email_folder_status", "get_conversation_data", "update_email",
             "search_emails", "delete_conversations", "delete_emails", "get_email_data", "list_email_accounts"]
    z = anbindung.zuordnen([{"name": n} for n in namen])
    assert z == {"suchen": "search_emails", "lesen": "get_email_data", "anhaenge": None, "anhang": "get_attachment"}
    frei = {n for n in namen if not anbindung.gesperrt(n)}
    assert frei == {"get_attachment", "search_emails_in_conversation", "search_email_conversations",
                    "list_email_folders", "list_special_email_folders_only", "check_email_folder_status",
                    "get_conversation_data", "search_emails", "get_email_data", "list_email_accounts"}
    for n in ("pin_email", "add_note", "mark_unread", "flag_email"):
        assert anbindung.gesperrt(n), n
    assert not anbindung.gesperrt("get_email_address")


def test_anhang_ueber_datei_in_eigenem_arbeitsordner(kern, con, tmp_path):
    einrichten(kern, tmp_path, None, "--nur-speichern")
    aufruf(kern, "mail.pruefen")
    kern.con = con
    a = akte.akte_anlegen(kern.akten, "Muster ./. Beispiel")
    t = aufruf(kern, "mail.suchen", text="12/26")["treffer"][0]
    r = kern.hintergrund_starten("mail.uebernehmen", {"akte_id": a["id"], "nachrichten": [t["roh"]]}, warten=True)
    e = r["ergebnis"]["ergebnisse"][0]
    assert [x["name"] for x in e["anhaenge"]] == ["Verfuegung.txt"], e


def test_geheimnis_als_umgebungsvariable(kern, tmp_path):
    # So startet LM Studio den Server von eM Client: ohne Argumente, Geheimnis in EMC_MCP_SECRET.
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER)], geheimnis="GEHEIM", geheimnis_variable="EMC_MCP_SECRET")
    stand = aufruf(kern, "mail.pruefen")
    assert stand["server"] == "Testmail 1.0" and stand["geheimnis_variable"] == "EMC_MCP_SECRET"
    text = kern.netzprotokoll_datei.read_text(encoding="utf-8")
    assert "EMC_MCP_SECRET=***" in text and "GEHEIM" not in text
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "mail.einstellungen_setzen",
                                        "params": {"geheimnis_variable": "EMC MCP"}}))
    assert "Umgebungsvariable" in fehler["error"]["message"]


def test_suchbedingung_wie_em_client():
    schema = {"oneOf": [{"type": "object", "properties": {"properties": {"type": "object", "properties": {
        "subject_contains": {"type": "string"}, "body_contains": {"type": "string"},
        "from_contains": {"type": "array"}}}}}]}
    assert anbindung.suchbedingung(schema, "7/26") == {"or": [
        {"properties": {"subject_contains": "7/26"}}, {"properties": {"body_contains": "7/26"}},
        {"properties": {"from_contains": ["7/26"]}}]}
    b = anbindung.suchbedingung(schema, 'von:gericht betreff:"Ihr Zeichen"')
    assert b == {"and": [{"properties": {"from_contains": ["gericht"]}},
                         {"properties": {"subject_contains": "Ihr Zeichen"}}]}
    assert anbindung.suchbedingung({"type": "string"}, "x") is None


def test_suche_mit_zwei_woertern(kern, tmp_path):
    einrichten(kern, tmp_path)
    aufruf(kern, "mail.pruefen")
    assert len(aufruf(kern, "mail.suchen", text="12/26 Augsburg")["treffer"]) == 1
    assert aufruf(kern, "mail.suchen", text="12/26 Berlin")["treffer"] == []


def test_suchfehler_nennt_gesendetes_und_felder(kern, tmp_path):
    einrichten(kern, tmp_path, None, "--suche-fehler")
    aufruf(kern, "mail.pruefen")
    with pytest.raises(mcp.McpFehler) as fehler:
        anbindung.suchen(kern.mail_datei, "12/26", 25)
    assert "Gesendet: Werkzeug search_emails" in str(fehler.value)
    assert "location (object, Pflicht" in str(fehler.value) and "query (?" in str(fehler.value)


def test_suche_liefert_nur_kennungen(kern, tmp_path):
    einrichten(kern, tmp_path, None, "--nur-ids")
    aufruf(kern, "mail.pruefen")
    t = aufruf(kern, "mail.suchen", text="12/26")["treffer"]
    assert [(x["betreff"], x["von"][:20]) for x in t] == [("Ihr Zeichen 12/26 – Fristsetzung", "Amtsgericht Augsburg")]


def test_kopf_mit_mime_und_em_client_datum():
    k = anbindung.kopf({"subject": "=?utf-8?q?Gr=c3=bc=c3=9fe?=", "from": "=?utf-8?q?Ren=c3=a9_Staab?= <r@x.de>",
                        "received_date": "2026-12-15T18:40:00+01:00"})
    assert k["betreff"] == "Grüße" and k["von"] == "René Staab <r@x.de>" and k["datum"].startswith("2026-12-15")
    assert anbindung.kopf({"zustell_datum_x": "2026-12-01"})["datum"] == "2026-12-01"


def test_zeilenenden_der_mail_bleiben_ein_absatz(tmp_path):
    """Unter Windows wurde aus \\r\\n beim Schreiben \\r\\r\\n; jede Zeile war dann ein eigener Absatz."""
    from juracore.aktenverwaltung import kalender
    from juracore.dokumente import lesen

    md = anbindung.nachricht_als_text({"subject": "7/26 JW"}, "Termin übernehmen:\r\nam 18.12.2026 um\r\n10 Uhr.", [])
    assert "\r" not in md
    # So sah die Datei aus, die unter Windows im Textmodus geschrieben wurde:
    datei = tmp_path / "mail.md"
    datei.write_bytes("# 7/26 JW\r\n\r\nTermin übernehmen:\r\r\nam 18.12.2026 um\r\r\n10 Uhr.\r\n".encode())
    abschnitte = [{"nr": a.nr, "seite": None, "text": a.text} for a in lesen.lies(datei).abschnitte]
    assert [a["text"] for a in abschnitte] == ["7/26 JW", "Termin übernehmen: am 18.12.2026 um 10 Uhr."]
    v = kalender.vorschlaege(abschnitte, "2026-12-15")
    assert [(x["art"], x["datum"], x["uhrzeit"]) for x in v] == [("termin", "2026-12-18", "10:00")]


def test_termin_ueber_zwei_abschnitte():
    """eM Client liefert umbrochene Zeilen mitunter als eigene Absätze."""
    from juracore.aktenverwaltung import kalender

    abschnitte = [{"nr": n, "seite": None, "text": t} for n, t in enumerate([
        "Dies ist eine Testmail.", "Folgenden Termin übernehmen:",
        "Besprechung mit Gegenseite bzgl. Vergleich am Freitag den 18.12.2026 um", "10 Uhr."], 1)]
    v = kalender.vorschlaege(abschnitte, "2026-12-15")
    assert [(x["art"], x["datum"], x["uhrzeit"], x["fundstelle"]["abschnitt"]) for x in v] == \
        [("termin", "2026-12-18", "10:00", 3)]
    assert v[0]["titel"] == "Besprechung"
    assert v[0]["fundstelle"]["text"].endswith("um 10 Uhr.")
