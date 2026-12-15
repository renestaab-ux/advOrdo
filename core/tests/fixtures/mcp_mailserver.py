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
    {"name": "search_emails", "description": "Search e-mails",
     "inputSchema": {"type": "object", "properties": {
         "location": {"type": "object", "properties": {
             "folder_ids": {"type": "array"}, "account_ids": {"type": "array"},
             "special_folders": {"type": "array"}, "include_subfolders": {"type": "boolean"}}},
         "query": {"type": "string"},
         "sort_by": {"type": "string", "enum": ["relevance", "date_asc", "date_desc"]}, "limit": {"type": "integer"}}, "required": ["query"]}},
    {"name": "get_email_data", "description": "Read e-mails",
     "inputSchema": {"type": "object", "properties": {
         "email_ids": {"type": "array", "items": {"type": "string"}}, "include_body": {"type": "boolean"},
         "include_attachments": {"type": "boolean"}, "include_to": {"type": "boolean"}},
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
]

MAILS = {
    "m1": {"id": "m1", "folder": "Inbox", "subject": "Ihr Zeichen 12/26 – Fristsetzung",
           "from": {"name": "Amtsgericht Augsburg", "email": "poststelle@ag-a.example"},
           "to": [{"email": "kanzlei@example.org"}], "date": "2026-12-01T09:30:00+01:00",
           "body": "Sehr geehrte Damen und Herren,\n\ndie Klageerwiderung ist bis zum 15.01.2027 einzureichen.\n",
           "attachments": [{"attachment_id": "a1", "name": "Verfuegung.txt"},
                           {"attachment_id": "a2", "name": "Bild.png"}]},
}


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
            assert a["location"] == {}, a
            if ("--ohne-sortierung" in sys.argv and "sort_by" in a) or "--suche-fehler" in sys.argv:
                senden({"jsonrpc": "2.0", "id": n["id"], "result": {
                    "isError": True, "content": [{"type": "text", "text": "An error occurred invoking 'search_emails'."}]}})
                continue
            treffer = [{k: v for k, v in x.items() if k not in ("body", "attachments")}
                       for x in MAILS.values() if a.get("query", "") in x["subject"]]
            r = text({"messages": treffer})
        elif p["name"] == "get_email_data":
            assert isinstance(a["email_ids"], list), a
            mail = dict(MAILS[a["email_ids"][0]])
            if not a.get("include_body"):
                mail.pop("body")
            if not a.get("include_attachments"):
                mail.pop("attachments")
            r = text({"emails": [mail]})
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
