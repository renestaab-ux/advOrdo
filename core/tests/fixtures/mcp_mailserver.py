"""Ersatz für den MCP-Server eines E-Mail-Programms (stdio), nur für Tests. Werkzeugnamen wie bei eM Client
nicht bekannt, daher gemischt: Suche, Lesen, Anhang holen und gefährliche Werkzeuge (Senden, Löschen).

Aufruf: python mcp_mailserver.py --mcp-secret GEHEIM [protokolldatei]
"""

import base64
import json
import os
import sys

geheim = (sys.argv[sys.argv.index("--mcp-secret") + 1] if "--mcp-secret" in sys.argv
          else os.environ.get("EMC_MCP_SECRET"))
protokoll = next((x for x in sys.argv[3:] if not x.startswith("--")), None)

WERKZEUGE = [
    {"name": "search_emails", "description": "Search e-mails (Schema wie eM Client 11, gekürzt)",
     "inputSchema": {"type": "object", "properties": {
         "location": {"type": "object", "properties": {
             "folder_ids": {"type": ["array", "null"]}, "account_ids": {"type": ["array", "null"]},
             "special_folders": {"type": ["array", "null"]}, "include_subfolders": {"type": ["boolean", "null"]}}},
         "query": {"default": None, "oneOf": [
             {"type": "object", "properties": {"and": {"type": "array"}}, "required": ["and"]},
             {"type": "object", "properties": {"or": {"type": "array"}}, "required": ["or"]},
             {"type": "object", "properties": {"not": {"type": "object"}}, "required": ["not"]},
             {"type": "object", "properties": {"properties": {"type": "object", "properties": {
                 "subject_contains": {"type": "string"}, "body_contains": {"type": "string"},
                 "from_contains": {"type": "array", "items": {"type": "string"}},
                 "to_contains": {"type": "array", "items": {"type": "string"}},
                 "unread": {"type": "boolean"}}}}, "required": ["properties"]}]},
         "sort_by": {"type": ["array", "null"]},
         "limit": {"type": "integer", "default": 10}}, "required": ["location"]}},
    {"name": "get_email_data", "description": "Read e-mails",
     "inputSchema": {"type": "object", "properties": {
         "email_ids": {"type": "array", "items": {"type": "string"}},
         "include_body": {"type": "string", "default": "NONE",
                          "enum": ["NONE", "PLAIN", "HTML", "HTML_AS_PLAINTEXT", "PLAIN_OR_HTML_AS_PLAINTEXT"]},
         "include_attachments": {"type": "boolean", "default": False}, "include_to": {"type": "boolean"},
         "include_headers": {"type": ["array", "null"]}},
         "required": ["email_ids"]}},
    {"name": "get_attachment", "description": "Get attachment content",
     "inputSchema": {"type": "object", "properties": {"attachment_id": {"type": "string"}},
                     "required": ["attachment_id"]}},
    {"name": "save_attachment_to_file", "description": "Save attachment",
     "inputSchema": {"type": "object", "properties": {"attachment_id": {"type": "string"},
                                                      "file_path": {"type": "string"},
                                                      "overwrite": {"type": "boolean"}}}},
    {"name": "display_email", "description": "Show in UI", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "send_email", "description": "Send", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "delete_email", "description": "Delete", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_contacts", "description": "Contacts", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_email_accounts", "description": "Accounts", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_email_folders", "description": "Folders (wie eM Client: Konto ist Pflicht)",
     "inputSchema": {"type": "object", "properties": {
         "account_id": {"type": "string"}, "parent_folder_id": {"type": ["string", "null"], "default": None},
         "list_subfolders": {"type": "boolean", "default": True}}, "required": ["account_id"]}},
]

MAILS = {
    "m1": {"id": "m1", "folder": "Inbox", "subject": "Ihr Zeichen 12/26 – Fristsetzung",
           "from": {"name": "Amtsgericht Augsburg", "email": "poststelle@ag-a.example"},
           "to": [{"email": "kanzlei@example.org"}], "date": "2026-12-01T09:30:00+01:00",
           "body": "Sehr geehrte Damen und Herren,\n\ndie Klageerwiderung ist bis zum 15.01.2027 einzureichen.\r\n\r\nFolgenden Termin übernehmen:\r\nBesprechung am Freitag den 18.12.2026 um\r\n10 Uhr.\r\n",
           "attachments": [{"attachment_id": "a1", "name": "Verfuegung.txt"},
                           {"attachment_id": "a2", "name": "Bild.png"}]},
    "m2": {"id": "m2", "folder": "Archiv", "subject": "Newsletter Dezember",
           "from": {"name": "Verlag", "email": "info@verlag.example"},
           "to": [{"email": "kanzlei@example.org"}], "date": "2026-12-02T08:00:00+01:00",
           "body": "Neuigkeiten.", "attachments": []},
}


def passt(b, mail):
    if "and" in b:
        return all(passt(x, mail) for x in b["and"])
    if "or" in b:
        return any(passt(x, mail) for x in b["or"])
    if "not" in b:
        return not passt(b["not"], mail)
    for k, v in b["properties"].items():
        feld = {"subject_contains": mail["subject"], "body_contains": mail["body"],
                "from_contains": json.dumps(mail["from"]), "to_contains": json.dumps(mail["to"])}[k]
        if not all(x.lower() in feld.lower() for x in (v if isinstance(v, list) else [v])):
            return False
    return True


def senden(n):
    sys.stdout.write(json.dumps(n) + "\n")
    sys.stdout.flush()


def text(daten):
    return {"content": [{"type": "text", "text": json.dumps(daten)}]}


for zeile in sys.stdin:
    n = json.loads(zeile)
    if protokoll:
        with open(protokoll, "a", encoding="utf-8") as f:
            f.write(json.dumps(n) + "\n")
    if "id" not in n:
        continue
    m, p = n["method"], n.get("params") or {}
    if m == "initialize":
        if geheim != "GEHEIM":
            senden({"jsonrpc": "2.0", "id": n["id"], "error": {"code": -1, "message": "Falsches Geheimnis"}})
            continue
        senden({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info"}})
        senden({"jsonrpc": "2.0", "id": n["id"], "result": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                             "serverInfo": {"name": "Testmail", "version": "1.0"}}})
    elif m == "tools/list":
        senden({"jsonrpc": "2.0", "id": n["id"], "result": {"tools": WERKZEUGE}})
    elif m == "tools/call":
        a = p.get("arguments") or {}
        if p["name"] == "search_emails":
            assert set(a["location"]) <= {"special_folders", "folder_ids"} and "sort_by" not in a, a
            if "query" not in a and "--suche-fehler" not in sys.argv:
                # Posteingang: ohne Suchtext die Nachrichten des Ordners.
                ordner = a["location"].get("special_folders") or a["location"].get("folder_ids") or []
                weg = ("body", "attachments") + (("date",) if "--ohne-datum" in sys.argv else ())
                treffer = [{k: v for k, v in x.items() if k not in weg} for x in MAILS.values()
                           if not ordner or x["folder"].upper() in [str(o).upper() for o in ordner]]
                senden({"jsonrpc": "2.0", "id": n["id"], "result": text({"messages": treffer})})
                continue
            if not isinstance(a.get("query"), dict) or "--suche-fehler" in sys.argv:
                senden({"jsonrpc": "2.0", "id": n["id"], "result": {
                    "isError": True, "content": [{"type": "text", "text": "An email search query must be a JSON object."}]}})
                continue
            treffer = [{k: v for k, v in x.items() if k not in ("body", "attachments")}
                       for x in MAILS.values() if passt(a["query"], x)]
            if "--nur-ids" in sys.argv:
                r = text({"email_ids": [x["id"] for x in treffer]})
            else:
                r = text({"messages": treffer})
        elif p["name"] == "get_email_data":
            assert isinstance(a["email_ids"], list), a
            if len(a["email_ids"]) > 1 or "include_body" not in a:  # Kopfdaten für die Trefferliste
                r = text({"emails": [{k: v for k, v in MAILS[i].items() if k not in ("body", "attachments")}
                                     for i in a["email_ids"]]})
                senden({"jsonrpc": "2.0", "id": n["id"], "result": r})
                continue
            mail = dict(MAILS[a["email_ids"][0]])
            if a.get("include_body", "NONE") == "NONE" or a.get("include_headers") is not None:
                mail.pop("body")
            if not a.get("include_attachments"):
                mail.pop("attachments")
            r = text({"emails": [mail]})
        elif p["name"] == "list_email_accounts":
            r = text({"accounts": [{"id": "k1", "name": "Kanzlei"}]})
        elif p["name"] == "list_email_folders":
            if a.get("account_id") != "k1":
                r = {"isError": True, "content": [{"type": "text", "text": "An error occurred invoking 'list_email_folders'."}]}
            else:
                r = text({"folders": [{"id": "f1", "name": "Inbox", "children": [{"id": "f2", "name": "Eingang"}]},
                                      {"id": "Archiv", "name": "Archiv"}]})
        elif p["name"] == "get_attachment" and "--nur-speichern" in sys.argv:
            r = text({"id": a["attachment_id"], "name": "Verfuegung.txt", "size": 70})
        elif p["name"] == "save_attachment_to_file":
            assert a["overwrite"] is False, a
            with open(a["file_path"], "wb") as f:
                f.write("Verfügung: Frist zur Stellungnahme binnen zwei Wochen nach Zustellung.".encode())
            r = text({"saved": True})
        elif p["name"] == "get_attachment":
            assert a == {"attachment_id": "a1"}, a
            inhalt = "Verfügung: Frist zur Stellungnahme binnen zwei Wochen nach Zustellung.".encode()
            r = {"content": [{"type": "resource", "resource": {
                "uri": "attachment://a1", "mimeType": "text/plain", "blob": base64.b64encode(inhalt).decode()}}]}
        else:
            r = {"isError": True, "content": [{"type": "text", "text": "nicht erlaubt"}]}
        senden({"jsonrpc": "2.0", "id": n["id"], "result": r})
