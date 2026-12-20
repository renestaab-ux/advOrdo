"""E-Mail-Anbindung über MCP: Einstellungen, Zuordnung der Werkzeuge, Suchen und Übernehmen in die Akte.

Nicht an ein E-Mail-Programm gebunden: Jedes Programm mit MCP-Server (eM Client, Mailbird, Thunderbird mit
Zusatzmodul …) nennt seine Werkzeuge anders. ``pruefen`` fragt sie ab und ordnet sie den vier Aufgaben von
advOrdo zu (Suchen, Nachricht lesen, Anhänge auflisten, Anhang holen); die Zuordnung ist in den Einstellungen
änderbar. Werkzeuge, die senden, löschen, verschieben oder sonst etwas am Postfach ändern, sind gesperrt und
werden nie aufgerufen, auch nicht, wenn man sie von Hand zuordnet.

Die Einstellungen gelten für das Gerät (neben ``ki.json``); das Geheimnis liegt im Schlüsselbund, ohne nutzbaren
Schlüsselbund in einer nur für den Benutzer lesbaren Datei, und geht nie an die Oberfläche zurück.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
import shlex
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from .. import schluesselbund
from ..dokumente import lesen
from . import mcp

DATEINAME = "mail-mcp.json"
GEHEIMNIS_DATEI = "mail-mcp-geheimnis.json"
GEHEIMNIS_NAME = "mail-mcp"
PLATZHALTER = "{geheimnis}"
HERKUNFT = "E-Mail"
HERKUNFT_ANHANG = "E-Mail/Anhänge"

ROLLEN = {
    "suchen": "Nachrichten suchen",
    "lesen": "Nachricht lesen",
    "anhaenge": "Anhänge auflisten",
    "anhang": "Anhang holen",
}

# Wortteile in Werkzeugnamen, die etwas am Postfach ändern oder etwas verschicken: nie aufrufen.
_GESPERRT = ("send", "delete", "trash", "remove", "move", "archive", "forward", "reply", "spam", "block",
             "unsubscribe", "empty", "update", "set", "mark", "snooze", "copy", "create", "discard", "rename",
             "filter", "apply", "respond", "draft", "save", "write", "flag", "tag", "notify", "notification",
             "select", "display", "open", "compose", "senden", "loeschen", "verschieben")

# Kurze Wörter, die nur als ganzes Wort gesperrt werden (sonst träfe „add“ auch „address“).
_GESPERRT_WORT = {"pin", "unpin", "add", "star", "unstar", "label", "junk", "purge", "restore", "undo", "post",
                  "put", "patch", "edit", "change", "modify", "assign", "attach", "upload", "import", "submit"}


@dataclass
class MailEinstellungen:
    aktiv: bool = False
    art: str = mcp.STDIO  # "stdio" (Programm starten) oder "http" (lokale Adresse)
    befehl: str = ""
    argumente: list[str] = field(default_factory=list)
    adresse: str = ""
    # Name der Umgebungsvariable, über die das Programm das Geheimnis erwartet (eM Client: EMC_MCP_SECRET).
    geheimnis_variable: str = ""
    zuordnung: dict[str, str | None] = field(default_factory=dict)
    server: str = ""  # Name, den der Server beim letzten Prüfen genannt hat
    werkzeuge: list[dict] = field(default_factory=list)  # letzte Werkzeugliste (Name, Beschreibung, gesperrt)


# --- Einstellungen und Geheimnis -------------------------------------------------------------------


def lade(pfad: Path) -> MailEinstellungen:
    try:
        roh = json.loads(Path(pfad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return MailEinstellungen()
    if not isinstance(roh, dict):
        return MailEinstellungen()
    e = MailEinstellungen()
    e.aktiv = bool(roh.get("aktiv"))
    e.art = roh.get("art") if roh.get("art") in (mcp.STDIO, mcp.HTTP) else mcp.STDIO
    e.befehl = str(roh.get("befehl") or "")
    e.argumente = [str(a) for a in roh.get("argumente") or [] if isinstance(a, str | int | float)]
    e.adresse = str(roh.get("adresse") or "")
    e.geheimnis_variable = str(roh.get("geheimnis_variable") or "")
    z = roh.get("zuordnung") if isinstance(roh.get("zuordnung"), dict) else {}
    e.zuordnung = {r: (z.get(r) if isinstance(z.get(r), str) else None) for r in ROLLEN}
    e.server = str(roh.get("server") or "")
    e.werkzeuge = [w for w in roh.get("werkzeuge") or [] if isinstance(w, dict) and w.get("name")]
    return e


def _speichern(pfad: Path, e: MailEinstellungen) -> None:
    pfad = Path(pfad)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(json.dumps(asdict(e), ensure_ascii=False, indent=2), encoding="utf-8")


def _geheimnis_datei(pfad: Path) -> Path:
    return Path(pfad).with_name(GEHEIMNIS_DATEI)


def lade_geheimnis(pfad: Path) -> str | None:
    if wert := schluesselbund.lies(Path(pfad).parent, GEHEIMNIS_NAME):
        return wert
    try:
        roh = json.loads(_geheimnis_datei(pfad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    wert = roh.get("geheimnis") if isinstance(roh, dict) else None
    return wert.strip() if isinstance(wert, str) and wert.strip() else None


def speichere_geheimnis(pfad: Path, wert: str | None) -> None:
    wert = wert.strip() if wert and wert.strip() else None
    im_bund = schluesselbund.schreibe(Path(pfad).parent, GEHEIMNIS_NAME, wert)
    datei = _geheimnis_datei(pfad)
    if wert and not im_bund:
        neu = datei.with_suffix(".tmp")
        with open(os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump({"geheimnis": wert}, f)
        os.replace(neu, datei)
    else:
        datei.unlink(missing_ok=True)


def status(pfad: Path) -> dict:
    """Einstellungen für die Oberfläche: ohne Geheimnis, nur ob eines hinterlegt ist."""
    e = lade(pfad)
    return asdict(e) | {
        "geheimnis_gesetzt": lade_geheimnis(pfad) is not None,
        "geheimnis_ort": schluesselbund.ort(),
        "rollen": [{"id": r, "titel": t} for r, t in ROLLEN.items()],
        "platzhalter": PLATZHALTER,
    }


def argumente_zerlegen(text: str) -> list[str]:
    """Argumente aus einer Zeile wie in der Befehlszeile (Anführungszeichen erlaubt, Windows-Pfade bleiben)."""
    try:
        teile = shlex.split(text, posix=False)
    except ValueError as fehler:
        raise ValueError(f"Die Argumente lassen sich nicht lesen: {fehler}") from fehler
    return [a[1:-1] if len(a) > 1 and a[0] == a[-1] == '"' else a for a in teile]


def setzen(pfad: Path, aktiv: bool | None = None, art: str | None = None, befehl: str | None = None,
           argumente: list[str] | str | None = None, adresse: str | None = None,
           zuordnung: dict[str, str | None] | None = None, geheimnis: str | None = None,
           geheimnis_loeschen: bool = False, geheimnis_variable: str | None = None) -> dict:
    e = lade(pfad)
    if geheimnis_loeschen:
        speichere_geheimnis(pfad, None)
    elif geheimnis and geheimnis.strip():
        speichere_geheimnis(pfad, geheimnis)
    if art is not None:
        if art not in (mcp.STDIO, mcp.HTTP):
            raise ValueError("Unbekannte Verbindungsart.")
        e.art = art
    if befehl is not None:
        e.befehl = befehl.strip().strip('"')
    if argumente is not None:
        liste = argumente_zerlegen(argumente) if isinstance(argumente, str) else [str(a) for a in argumente]
        # Wer das Geheimnis versehentlich in die Argumente kopiert, bekommt dort den Platzhalter.
        wert = lade_geheimnis(pfad)
        e.argumente = [PLATZHALTER if wert and a == wert else a for a in liste]
    if geheimnis_variable is not None:
        name = geheimnis_variable.strip()
        if name and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("Der Name der Umgebungsvariable darf nur Buchstaben, Ziffern und _ enthalten.")
        e.geheimnis_variable = name
    if adresse is not None:
        adresse = adresse.strip()
        if adresse:
            mcp.nur_lokal(adresse)
        e.adresse = adresse
    if zuordnung is not None:
        for rolle, name in zuordnung.items():
            if rolle in ROLLEN:
                if name and gesperrt(name):
                    raise ValueError(f"„{name}“ kann etwas am Postfach ändern und ist deshalb gesperrt.")
                e.zuordnung[rolle] = name or None
    if aktiv is not None:
        e.aktiv = bool(aktiv)
    _speichern(pfad, e)
    return status(pfad)


# --- Werkzeuge zuordnen ----------------------------------------------------------------------------


def _normal(name: str) -> str:
    """``search_conversations``, ``searchMessages`` → ``search conversations``/``search messages``."""
    return re.sub(r"[_\-.\s]+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)).lower().strip()


def gesperrt(name: str, werkzeug: dict | None = None) -> bool:
    woerter = _normal(name).split()
    if any(w.startswith(g) for w in woerter for g in _GESPERRT) or _GESPERRT_WORT & set(woerter):
        return True
    hinweise = (werkzeug or {}).get("annotations") or {}
    return bool(isinstance(hinweise, dict) and hinweise.get("destructiveHint") is True)


_MAIL = ("message", "messages", "mail", "mails", "email", "emails", "conversation", "conversations", "thread",
         "threads", "inbox")


def _passt(rolle: str, woerter: list[str]) -> int:
    """Wie gut ein Werkzeugname zu einer Rolle passt (0 = gar nicht)."""
    w = set(woerter)
    mail = bool(w & set(_MAIL))
    anhang = any(x.startswith("attachment") for x in w)
    fremd = bool(w & {"contact", "contacts", "calendar", "calendars", "event", "events", "task", "tasks",
                      "folder", "folders", "account", "accounts", "filter", "filters"})
    if rolle == "suchen":
        if "search" in w and not anhang and not fremd:
            return 3 if mail else 1
        return 0
    if rolle == "lesen":
        if (w & {"get", "read", "fetch", "show"}) and mail and not anhang and not fremd:
            return 3 if w & {"message", "email", "mail"} else 2
        return 0
    if rolle == "anhaenge":
        return 3 if anhang and "list" in w else 0
    if rolle == "anhang":
        if anhang and (w & {"get", "download", "content", "fetch", "read"}) and not (w & {"list", "search"}):
            return 3
        return 0
    return 0


def zuordnen(werkzeuge: list[dict], bisher: dict[str, str | None] | None = None) -> dict[str, str | None]:
    """Zuordnung je Rolle: die bisherige, solange es das Werkzeug noch gibt, sonst die beste nach dem Namen."""
    namen = {w["name"]: w for w in werkzeuge}
    aus: dict[str, str | None] = {}
    for rolle in ROLLEN:
        alt = (bisher or {}).get(rolle)
        if alt and alt in namen and not gesperrt(alt, namen[alt]):
            aus[rolle] = alt
            continue
        # Liefert die Suche Unterhaltungen, passt zum Lesen das Werkzeug für Unterhaltungen besser (und umgekehrt).
        such_woerter = {x.rstrip("s") for x in _normal(aus.get("suchen") or "").split() if x in _MAIL}

        def wert(n: str, rolle: str = rolle, such_woerter: set[str] = such_woerter) -> int:
            w = _normal(n).split()
            p = _passt(rolle, w)
            return p + (2 if p and rolle == "lesen" and such_woerter & {x.rstrip("s") for x in w} else 0)

        beste = sorted(((wert(n), n) for n, w in namen.items() if not gesperrt(n, w)),
                       key=lambda t: (-t[0], len(t[1])))
        aus[rolle] = beste[0][1] if beste and beste[0][0] > 0 else None
    return aus


# --- Verbindung ------------------------------------------------------------------------------------


def _anzeige(befehl: str, argumente: list[str]) -> str:
    teile = [befehl, *("***" if PLATZHALTER in a else a for a in argumente)]
    return " ".join(f'"{t}"' if " " in t else t for t in teile)


def verbinden(pfad: Path, e: MailEinstellungen | None = None) -> mcp.Sitzung:
    e = e or lade(pfad)
    geheimnis = lade_geheimnis(pfad)
    if e.art == mcp.HTTP:
        if not e.adresse:
            raise ValueError("Bitte zuerst die Adresse des MCP-Servers eintragen.")
        return mcp.Sitzung(mcp.HttpVerbindung(e.adresse, geheimnis))
    if not e.befehl:
        raise ValueError("Bitte zuerst das Programm des MCP-Servers eintragen.")
    if any(PLATZHALTER in a for a in e.argumente) and not geheimnis:
        raise ValueError("In den Argumenten steht {geheimnis}, aber es ist kein Geheimnis hinterlegt.")
    if e.geheimnis_variable and not geheimnis:
        raise ValueError(f"Das Geheimnis für {e.geheimnis_variable} ist noch nicht hinterlegt.")
    argumente = [a.replace(PLATZHALTER, geheimnis or "") for a in e.argumente]
    umgebung = {e.geheimnis_variable: geheimnis} if e.geheimnis_variable and geheimnis else None
    anzeige = _anzeige(e.befehl, e.argumente) + (f" ({e.geheimnis_variable}=***)" if umgebung else "")
    return mcp.Sitzung(mcp.StdioVerbindung(e.befehl, argumente, anzeige, umgebung=umgebung))


def pruefen(pfad: Path, fabrik: Callable[..., mcp.Sitzung] = verbinden) -> dict:
    """Verbindet, fragt die Werkzeuge ab, ordnet sie zu und speichert beides."""
    e = lade(pfad)
    with fabrik(pfad, e) as s:
        werkzeuge = s.werkzeuge()
        server = " ".join(str(x) for x in (s.server.get("name"), s.server.get("version")) if x)
    e.werkzeuge = [{"name": w["name"], "beschreibung": str(w.get("description") or "")[:300],
                    "gesperrt": gesperrt(w["name"], w), "schema": w.get("inputSchema") or {}} for w in werkzeuge]
    e.zuordnung = zuordnen(werkzeuge, e.zuordnung)
    e.server = server
    _speichern(pfad, e)
    return status(pfad) | {"verbunden": True}


# --- Antworten lesen -------------------------------------------------------------------------------


def _inhalt(ergebnis: dict) -> Any:
    """Die Daten einer Werkzeug-Antwort: ``structuredContent``, sonst JSON aus dem Text, sonst der Text."""
    if isinstance(ergebnis.get("structuredContent"), dict | list):
        return ergebnis["structuredContent"]
    texte = [t.get("text", "") for t in ergebnis.get("content") or []
             if isinstance(t, dict) and t.get("type") == "text"]
    daten = []
    for t in texte:
        try:
            daten.append(json.loads(t))
        except ValueError:
            daten.append(t)
    if len(daten) == 1:
        return daten[0]
    return daten


def _erste(d: dict, schluessel: tuple[str, ...]) -> Any:
    klein = {k.lower(): v for k, v in d.items()}
    for s in schluessel:
        if (v := klein.get(s.lower())) not in (None, "", []):
            return v
    return None


_ID = ("id", "email_id", "emailId", "messageId", "message_id", "conversationId", "conversation_id", "uid",
       "messageUid", "headerMessageId",
       "threadId", "thread_id", "key")
_BETREFF = ("subject", "betreff", "title", "topic")
_VON = ("from", "sender", "von", "author", "fromAddress", "from_address")
_AN = ("to", "recipients", "an", "toRecipients", "to_recipients")
_DATUM = ("date", "receivedDate", "received_date", "received", "receivedAt", "received_at", "dateReceived",
          "date_received", "delivery_date", "deliveryDate", "sentDate", "sent_date", "sent", "sentAt",
          "origination_date", "originationDate", "timestamp", "datum", "lastMessageDate", "time")
_VORSCHAU = ("snippet", "preview", "bodyPreview", "summary", "excerpt")
_TEXT = ("body", "text", "plainText", "plain_text", "bodyText", "body_text", "textBody", "text_body", "content",
         "bodyPlain", "body_plain", "html", "bodyHtml", "body_html", "htmlBody")
_ANHAENGE = ("attachments", "anhaenge", "files")
_LISTEN = ("messages", "results", "conversations", "items", "emails", "mails", "threads", "data", "value", "hits")


def _mime(text: str) -> str:
    """Kodierte Wörter nach RFC 2047 („=?utf-8?q?Ren=c3=a9?=“) lesbar machen."""
    if "=?" not in text:
        return text
    try:
        return str(make_header(decode_header(text)))
    except (ValueError, LookupError, UnicodeDecodeError):
        return text


def _als_text(wert: Any) -> str:
    if wert is None:
        return ""
    if isinstance(wert, str):
        return _mime(wert)
    if isinstance(wert, dict):
        name, adresse = _erste(wert, ("name", "displayName")), _erste(wert, ("email", "address", "emailAddress"))
        if isinstance(adresse, dict):
            return _als_text(adresse)
        if name and adresse:
            return f"{name} <{adresse}>"
        return str(name or adresse or "")
    if isinstance(wert, list):
        return ", ".join(t for t in (_als_text(x) for x in wert) if t)
    return str(wert)


def _liste(daten: Any) -> list[dict]:
    if isinstance(daten, list):
        if all(isinstance(x, dict) for x in daten) and daten:
            return daten
        for x in daten:
            if gefunden := _liste(x):
                return gefunden
        return []
    if isinstance(daten, dict):
        for s in _LISTEN:
            for k, v in daten.items():
                if k.lower() == s and isinstance(v, list) and all(isinstance(x, dict) for x in v):
                    return v
        for v in daten.values():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                return v
    return []


def _datum_iso(wert: Any) -> str | None:
    if wert in (None, ""):
        return None
    if isinstance(wert, int | float):
        sek = wert / 1000 if wert > 10**11 else wert
        try:
            return datetime.fromtimestamp(sek).astimezone().isoformat(timespec="minutes")
        except (OverflowError, OSError, ValueError):
            return None
    text = str(wert).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone().isoformat(timespec="minutes")
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(text).astimezone().isoformat(timespec="minutes")
    except (TypeError, ValueError, IndexError):
        pass
    if m := re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:,?\s+(\d{1,2}):(\d{2}))?", text):
        try:
            if m[4]:
                return datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4]), int(m[5])).astimezone().isoformat(
                    timespec="minutes")
            return datetime(int(m[3]), int(m[2]), int(m[1])).date().isoformat()
        except ValueError:
            return None
    return None


def _irgendein_datum(roh: dict) -> Any:
    """Erstes Feld, dessen Name ein Datum nahelegt (``…date…``, ``…time…``), wenn kein bekanntes passt."""
    for k, v in roh.items():
        if isinstance(v, str | int | float) and re.search(r"(?i)date|time|datum", k) and _datum_iso(v):
            return v
    return None


def kopf(roh: dict) -> dict:
    """Betreff, Absender, Datum und Vorschau einer Nachricht in den Feldnamen von advOrdo."""
    return {
        "betreff": _als_text(_erste(roh, _BETREFF)) or "(ohne Betreff)",
        "von": _als_text(_erste(roh, _VON)),
        "an": _als_text(_erste(roh, _AN)),
        "datum": _datum_iso(_erste(roh, _DATUM) or _irgendein_datum(roh)),
        "vorschau": _als_text(_erste(roh, _VORSCHAU))[:300],
    }


# --- Argumente aus dem Schema --------------------------------------------------------------------


def _schema(e: MailEinstellungen, name: str) -> dict:
    for w in e.werkzeuge:
        if w["name"] == name:
            s = w.get("schema") or {}
            return s if isinstance(s, dict) else {}
    return {}


def _eigenschaften(schema: dict) -> dict:
    p = schema.get("properties")
    return p if isinstance(p, dict) else {}


def _ist_kennung(name: str) -> bool:
    n = name.lower()
    return n in {s.lower() for s in _ID} or n.endswith(("id", "ids")) or n == "uid"


def _passend(wert: Any, definition: Any) -> Any:
    """Einzelwert in eine Liste packen, wenn das Feld eine Liste erwartet (eM Client: ``email_ids``)."""
    typ = definition.get("type") if isinstance(definition, dict) else None
    if (typ == "array" or (isinstance(typ, list) and "array" in typ)) and not isinstance(wert, list):
        return [wert]
    return wert


def _argumente_aus(schema: dict, quellen: list[dict], id_wert: Any = None, alles_lesen: bool = False) -> dict:
    """Füllt die Felder eines Werkzeugs mit gleichnamigen Werten aus ``quellen`` (Suchtreffer, Nachricht, Anhang);
    ein Kennungsfeld ohne Gegenstück bekommt ``id_wert``. ``alles_lesen`` schaltet Schalter wie ``include_body`` ein
    (eM Client liefert Text und Anhänge sonst nicht mit). Pflichtfelder ohne Wert bekommen ihre Vorgabe."""
    props = _eigenschaften(schema)
    aus: dict = {}
    for name, d in props.items():
        for q in quellen:
            for schluessel in (name, name[:-1] if name.endswith("s") else None):
                if schluessel and schluessel in q and q[schluessel] not in (None, ""):
                    aus[name] = _passend(q[schluessel], d)
                    break
            if name in aus:
                break
    if id_wert is not None and not any(_ist_kennung(n) for n in aus):
        for name, d in props.items():
            if _ist_kennung(name):
                aus[name] = _passend(id_wert, d)
                break
    if not props and id_wert is not None:
        aus["id"] = id_wert
    if alles_lesen:
        for name, d in props.items():
            if name in aus or not isinstance(d, dict) or not name.lower().startswith(("include", "with")):
                continue
            typ = d.get("type")
            if typ == "boolean" or (isinstance(typ, list) and "boolean" in typ):
                aus[name] = True
            elif isinstance(d.get("enum"), list):
                # eM Client: include_body = NONE/PLAIN/HTML/…; Text bevorzugt, HTML als Text umgewandelt.
                werte = [str(w) for w in d["enum"]]
                for wunsch in ("PLAIN_OR_HTML_AS_PLAINTEXT", "HTML_AS_PLAINTEXT_OR_PLAIN", "PLAIN_OR_HTML", "PLAIN",
                               "TEXT"):
                    if wunsch in werte:
                        aus[name] = wunsch
                        break
    return _pflicht_ergaenzen(schema, aus)


def _fehler_text(fehler: Exception, name: str, argumente: dict, schema: dict) -> str:
    gesendet = mcp.beschreibe("tools/call", {"name": name, "arguments": argumente})
    return f"{fehler} Gesendet: {gesendet}. {_felder_text(schema)}"


def _felder_text(schema: dict) -> str:
    """Die Felder eines Werkzeugs für Fehlermeldungen: Name, Art, Pflicht, Auswahl."""
    pflicht = set(schema.get("required") or [])
    teile = []
    for name, d in _eigenschaften(schema).items():
        d = d if isinstance(d, dict) else {}
        t = f"{name} ({d.get('type', '?')}{', Pflicht' if name in pflicht else ''}"
        if isinstance(d.get("enum"), list):
            t += ": " + "/".join(str(w) for w in d["enum"][:8])
        if d.get("description"):
            t += f"; {str(d['description'])[:80]}"
        teile.append(t + ")")
    return "Felder des Werkzeugs: " + (", ".join(teile) if teile else "keine angegeben") + "."


def _pflicht_ergaenzen(schema: dict, aus: dict) -> dict:
    props = _eigenschaften(schema)
    for name in schema.get("required") or []:
        d = props.get(name)
        if name in aus or not isinstance(d, dict):
            continue
        if "default" in d:
            aus[name] = d["default"]
        elif isinstance(d.get("enum"), list) and d["enum"]:
            alle = [w for w in d["enum"] if str(w).lower() in ("all", "everywhere", "any", "alle")]
            aus[name] = (alle or d["enum"])[0]
        elif d.get("type") == "object":
            aus[name] = _pflicht_ergaenzen(d, {})  # z. B. eM Client ``location``: leer = alle Ordner
        elif d.get("type") == "array":
            aus[name] = []
    return aus


_ORT = ("location", "scope", "where")


def _ort_ergaenzen(schema: dict, aus: dict) -> dict:
    """Suchbereich als Objekt (eM Client: ``location``): leer heißt „alle Ordner außer Spam und Papierkorb“. Auch
    wenn das Feld nicht Pflicht ist, schicken wir es mit, weil manche Server ohne es scheitern."""
    for name, d in _eigenschaften(schema).items():
        if name.lower() in _ORT and name not in aus and isinstance(d, dict) and d.get("type") == "object":
            aus[name] = _pflicht_ergaenzen(d, {})
    return aus


def _rolle(e: MailEinstellungen, rolle: str) -> str:
    name = e.zuordnung.get(rolle)
    if not name:
        raise ValueError(f"Für „{ROLLEN[rolle]}“ ist kein Werkzeug zugeordnet (Einstellungen → E-Mail).")
    if gesperrt(name):
        raise ValueError(f"„{name}“ ist gesperrt.")
    return name


def _bereit(pfad: Path) -> MailEinstellungen:
    e = lade(pfad)
    if not e.aktiv:
        raise ValueError("Die E-Mail-Anbindung ist ausgeschaltet (Einstellungen → E-Mail).")
    return e


# --- Suchen ----------------------------------------------------------------------------------------

_SUCHFELDER = ("query", "q", "search", "searchTerm", "search_term", "searchQuery", "search_query", "text",
               "keywords", "keyword", "term", "filter")
_GRENZE = ("limit", "maxResults", "max_results", "count", "top", "pageSize", "page_size", "max")


def _blatt(d: Any, tiefe: int = 0) -> dict | None:
    """Die Felder einer verschachtelten Suchbedingung (eM Client: ``{"properties": {"subject_contains": …}}``)."""
    if not isinstance(d, dict) or tiefe > 6:
        return None
    props = d.get("properties")
    if isinstance(props, dict):
        if any(k.endswith(("_contains", "_contain")) for k in props):
            return props
        for v in props.values():
            if (b := _blatt(v, tiefe + 1)) is not None:
                return b
    for schluessel in ("oneOf", "anyOf", "allOf"):
        for v in d.get(schluessel) or []:
            if (b := _blatt(v, tiefe + 1)) is not None:
                return b
    return None


_PRAEFIXE = {"von": "from", "from": "from", "an": "to", "to": "to", "betreff": "subject", "subject": "subject",
             "text": "body", "inhalt": "body", "anhang": "attachment_name"}


def suchbedingung(definition: Any, text: str) -> dict | None:
    """Baut aus einem Suchtext eine verschachtelte Bedingung, wenn das Suchfeld ein Objekt erwartet (eM Client).

    Jedes Wort muss vorkommen (UND), in Betreff, Text, Absender oder Empfänger (ODER). ``von:``, ``an:``,
    ``betreff:``, ``text:`` und ``anhang:`` beschränken ein Wort auf ein Feld."""
    felder = _blatt(definition)
    if felder is None:
        return None

    def bedingung(feld: str, wort: str) -> dict | None:
        for name in (f"{feld}_contains", f"{feld}_contain"):
            if name in felder:
                art = felder[name].get("type") if isinstance(felder[name], dict) else None
                wert = [wort] if art == "array" or (isinstance(art, list) and "array" in art) else wort
                return {"properties": {name: wert}}
        return None

    teile = []
    for wort in re.findall(r'(?:\w+:)?"[^"]+"|\S+', text.strip()):
        praefix, _, rest = wort.partition(":")
        if rest and praefix.lower() in _PRAEFIXE:
            feld, wort = _PRAEFIXE[praefix.lower()], rest
            b = bedingung(feld, wort.strip('"'))
            if b:
                teile.append(b)
            continue
        wort = wort.strip('"')
        oder = [b for f in ("subject", "body", "from", "to") if (b := bedingung(f, wort))]
        if oder:
            teile.append(oder[0] if len(oder) == 1 else {"or": oder})
    if not teile:
        return None
    return teile[0] if len(teile) == 1 else {"and": teile}


def suchen(pfad: Path, text: str, limit: int = 25, fabrik: Callable[..., mcp.Sitzung] = verbinden) -> dict:
    e = _bereit(pfad)
    name = _rolle(e, "suchen")
    schema = _schema(e, name)
    props = _eigenschaften(schema)
    feld = next((f for f in _SUCHFELDER if f in props), None)
    if feld is None:
        pflicht = [p for p in schema.get("required") or [] if (props.get(p) or {}).get("type") == "string"]
        feld = pflicht[0] if pflicht else next((p for p, d in props.items() if (d or {}).get("type") == "string"),
                                               "query")
    such_wert: Any = text.strip()
    definition = props.get(feld)
    if isinstance(definition, dict) and definition.get("type") != "string" and \
            (bedingung := suchbedingung(definition, text)) is not None:
        such_wert = bedingung
    argumente: dict = {feld: such_wert}
    if g := next((f for f in _GRENZE if f in props), None):
        argumente[g] = int(limit)
    # Neueste zuerst, wenn das Werkzeug eine Sortierung zur Auswahl anbietet (eM Client: ``sort_by``).
    for f, d in props.items():
        if f.lower() in ("sort_by", "sortby", "sort", "order_by", "orderby") and isinstance(d, dict) and \
                isinstance(d.get("enum"), list):
            neu = [w for w in d["enum"] if re.search(r"(?i)date|time|received", str(w)) and
                   re.search(r"(?i)desc|newest|latest|neu", str(w))]
            if neu:
                argumente[f] = neu[0]
    argumente = _ort_ergaenzen(schema, _pflicht_ergaenzen(schema, argumente))
    with fabrik(pfad, e) as s:
        try:
            ergebnis = s.aufrufen(name, argumente)
        except mcp.McpFehler as fehler:
            # Zweiter Versuch nur mit Suchtext und Pflichtfeldern: Sortierung oder Grenze sind oft der Grund.
            knapp = _ort_ergaenzen(schema, _pflicht_ergaenzen(schema, {feld: such_wert}))
            if knapp == argumente:
                raise mcp.McpFehler(_fehler_text(fehler, name, argumente, schema)) from fehler
            try:
                ergebnis = s.aufrufen(name, knapp)
            except mcp.McpFehler as zweiter:
                raise mcp.McpFehler(_fehler_text(zweiter, name, knapp, schema)) from zweiter
        daten = _inhalt(ergebnis)
        roh = _treffer_liste(daten)[: max(1, int(limit)) * 2]
        # Manche Server (eM Client) liefern bei der Suche nur Kennungen: Kopfdaten dann gesammelt nachladen.
        if roh and all(kopf(r)["betreff"] == "(ohne Betreff)" and not kopf(r)["von"] for r in roh):
            roh = _kopfdaten_nachladen(s, e, roh)
    treffer = [{"roh": r} | kopf(r) for r in roh]
    hinweis = None
    if not treffer and isinstance(daten, str) and daten.strip():
        hinweis = daten.strip()[:500]
    elif treffer and all(t["betreff"] == "(ohne Betreff)" and not t["von"] for t in treffer):
        felder = sorted({k for t in treffer for k in t["roh"]})
        hinweis = ("Das E-Mail-Programm hat zu den Treffern keine Kopfdaten geliefert. Felder der Treffer: "
                   + (", ".join(felder) or "keine"))
    return {"treffer": treffer, "werkzeug": name, "hinweis": hinweis}


def _treffer_liste(daten: Any) -> list[dict]:
    """Suchtreffer als Felder; eine bloße Liste von Kennungen wird zu ``[{"id": …}]``."""
    if liste := _liste(daten):
        return liste
    kandidaten: Any = daten
    if isinstance(daten, dict):
        kandidaten = next((v for k, v in daten.items() if isinstance(v, list) and v
                           and all(isinstance(x, str | int) for x in v)), [])
    if isinstance(kandidaten, list) and kandidaten and all(isinstance(x, str | int) for x in kandidaten):
        return [{"id": x} for x in kandidaten]
    return []


def _kopfdaten_nachladen(s: mcp.Sitzung, e: MailEinstellungen, roh: list[dict]) -> list[dict]:
    name = e.zuordnung.get("lesen")
    if not name or gesperrt(name):
        return roh
    schema = _schema(e, name)
    props = _eigenschaften(schema)
    ids = [_erste(r, _ID) for r in roh]
    liste_feld = next((n for n, d in props.items() if _ist_kennung(n) and isinstance(d, dict)
                       and d.get("type") == "array"), None)
    ergebnisse: list[dict] = []
    if liste_feld and all(i is not None for i in ids):
        argumente = _pflicht_ergaenzen(schema, {liste_feld: ids})
        ergebnisse = _liste(_inhalt(s.aufrufen(name, argumente)))
    else:
        for r, i in zip(roh, ids, strict=True):
            daten = _inhalt(s.aufrufen(name, _argumente_aus(schema, [r], i)))
            ergebnisse.append((_liste(daten) or [daten if isinstance(daten, dict) else {}])[0])
    nach_id = {str(_erste(x, _ID)): x for x in ergebnisse if _erste(x, _ID) is not None}
    aus = []
    for nr, (r, i) in enumerate(zip(roh, ids, strict=True)):
        extra = nach_id.get(str(i)) or (ergebnisse[nr] if len(ergebnisse) == len(roh) else {})
        aus.append(r | {k: v for k, v in extra.items() if v not in (None, "") and k not in r})
    return aus


# --- Posteingang: neue Nachrichten eines Ordners ---------------------------------------------------

POSTEINGANG = "posteingang"  # Ordnerwahl: der Posteingang des Postfachs
ORDNER = "ordner"  # Ordnerwahl: ein bestimmter Ordner (Kennung oder Name)


def _ordner_werkzeug(e: MailEinstellungen) -> str | None:
    """Ein lesendes Werkzeug, das die Ordner des Postfachs auflistet (``list_folders``, ``get_folders`` …)."""
    for w in e.werkzeuge:
        woerter = set(_normal(w["name"]).split())
        if woerter & {"folder", "folders", "mailbox", "mailboxes"} and woerter & {"list", "get", "search"} \
                and not gesperrt(w["name"], w):
            return w["name"]
    return None


def ordner_liste(pfad: Path, fabrik: Callable[..., mcp.Sitzung] = verbinden) -> dict:
    """Die Ordner des Postfachs zur Auswahl (Kennung, Name), wenn das E-Mail-Programm sie auflisten kann."""
    e = _bereit(pfad)
    name = _ordner_werkzeug(e)
    if name is None:
        return {"ordner": [], "werkzeug": None}
    schema = _schema(e, name)
    argumente = _pflicht_ergaenzen(schema, {})
    # eM Client: ``list_email_folders`` verlangt ``account_id``; die Konten liefert ``list_email_accounts``.
    konto_feld = next((f for f in schema.get("required") or [] if f not in argumente and re.search(
        r"(?i)account", f)), None)
    try:
        with fabrik(pfad, e) as s:
            if konto_feld:
                konten = _konten(s, e)
                daten = []
                for konto_id, konto_name in konten:
                    for x in _liste_oder(_inhalt(s.aufrufen(name, argumente | {konto_feld: konto_id}))):
                        if isinstance(x, dict):
                            daten.append(x | ({"account": konto_name} if konto_name and "account" not in x else {}))
            else:
                daten = _inhalt(s.aufrufen(name, argumente))
    except mcp.McpFehler as fehler:
        # Die Ordnerliste ist nur eine Hilfe: Der Name des Ordners lässt sich auch von Hand eintragen.
        return {"ordner": [], "werkzeug": name, "fehler": _fehler_text(fehler, name, argumente, _schema(e, name))}
    ordner = []

    def sammeln(liste: list, vorn: str = "", tiefe: int = 0) -> None:
        for x in liste:
            if not isinstance(x, dict) or tiefe > 6:
                continue
            kennung = _erste(x, ("id", "folder_id", "folderId", "uid", "path", "key"))
            titel = _als_text(_erste(x, ("name", "display_name", "displayName", "title", "path")))
            if kennung is not None and titel:
                ordner.append({"id": str(kennung), "name": f"{vorn}{titel}",
                               "konto": _als_text(_erste(x, ("account", "account_name", "accountName")))})
            kinder = _erste(x, ("children", "subfolders", "folders", "child_folders"))
            if isinstance(kinder, list):
                sammeln(kinder, f"{vorn}{titel} / ", tiefe + 1)

    sammeln(_liste(daten) if not isinstance(daten, list) else daten)
    return {"ordner": ordner[:500], "werkzeug": name}


def _liste_oder(daten: Any) -> list:
    return daten if isinstance(daten, list) else _liste(daten)


def _konten(s: mcp.Sitzung, e: MailEinstellungen) -> list[tuple[str, str]]:
    """Die Konten des Postfachs (Kennung, Name) über ein lesendes Werkzeug wie ``list_email_accounts``."""
    werkzeug = next((w["name"] for w in e.werkzeuge if "account" in _normal(w["name"])
                     and set(_normal(w["name"]).split()) & {"list", "get"} and not gesperrt(w["name"], w)), None)
    if werkzeug is None:
        raise mcp.McpFehler("Das E-Mail-Programm nennt seine Konten nicht; die Ordnerliste braucht ein Konto.")
    konten = []
    for x in _liste_oder(_inhalt(s.aufrufen(werkzeug, _pflicht_ergaenzen(_schema(e, werkzeug), {})))):
        if isinstance(x, dict) and (kennung := _erste(x, ("id", "account_id", "accountId", "uid", "key"))):
            konten.append((str(kennung), _als_text(_erste(x, ("name", "display_name", "displayName", "email",
                                                               "address", "email_address")))))
    return konten


def _ort_fuer(schema: dict, wahl: dict) -> dict | None:
    """Suchbereich für den gewählten Ordner im Format des Werkzeugs; ``None``, wenn es keinen kennt."""
    props = _eigenschaften(schema)
    art = wahl.get("art") or POSTEINGANG
    for name, d in props.items():
        if name.lower() not in _ORT or not isinstance(d, dict) or d.get("type") != "object":
            continue
        innen = _eigenschaften(d)
        if art == ORDNER and wahl.get("id"):
            feld = next((f for f in innen if re.search(r"(?i)folder.?ids?$", f)), None)
            if feld:
                return {name: {feld: _passend(wahl["id"], innen[feld])}}
        if art == POSTEINGANG:
            feld = next((f for f in innen if re.search(r"(?i)special", f)), None)
            if feld:
                d_feld = innen[feld] if isinstance(innen[feld], dict) else {}
                werte = d_feld.get("enum") or ((d_feld.get("items") or {}).get("enum") if isinstance(
                    d_feld.get("items"), dict) else None) or []
                inbox = next((w for w in werte if re.search(r"(?i)inbox|posteingang", str(w))), "INBOX")
                return {name: {feld: _passend(inbox, d_feld)}}
    for name, d in props.items():
        if re.fullmatch(r"(?i)folder|mailbox|label|label_?ids?|folder_?id", name) and isinstance(d, dict):
            wert = wahl.get("id") or wahl.get("name") if art == ORDNER else "INBOX"
            return {name: _passend(wert, d)} if wert else None
    return None


def _im_ordner(roh: dict, wahl: dict) -> bool:
    """Prüft am Treffer selbst, ob er im gewählten Ordner liegt, soweit der Treffer seinen Ordner nennt."""
    ordner = _erste(roh, ("folder", "folder_name", "folderName", "mailbox", "folder_path", "folderPath"))
    if ordner is None:
        ordner = _erste(roh, ("folder_id", "folderId"))
    if ordner is None:
        return True
    text = _als_text(ordner).casefold()
    if (wahl.get("art") or POSTEINGANG) == POSTEINGANG:
        return any(w in text for w in ("inbox", "posteingang", "eingang"))
    return any(str(w).casefold() in (text, text.rsplit("/", 1)[-1].strip())
               for w in (wahl.get("id"), wahl.get("name")) if w)


def eingang(pfad: Path, wahl: dict | None = None, limit: int = 30,
            fabrik: Callable[..., mcp.Sitzung] = verbinden) -> list[dict]:
    """Die neuesten Nachrichten des gewählten Ordners (Kopfdaten und ``roh``), ohne Suchtext.

    ``wahl`` = {"art": "posteingang"} oder {"art": "ordner", "id": …, "name": …}. Kennt das Werkzeug keinen
    Ordner als Suchbereich, sucht advOrdo überall und behält die Treffer, die den gewählten Ordner nennen."""
    wahl = wahl or {"art": POSTEINGANG}
    e = _bereit(pfad)
    name = _rolle(e, "suchen")
    schema = _schema(e, name)
    props = _eigenschaften(schema)
    argumente: dict = {}
    if g := next((f for f in _GRENZE if f in props), None):
        argumente[g] = int(limit)
    for f, d in props.items():
        if f.lower() in ("sort_by", "sortby", "sort", "order_by", "orderby") and isinstance(d, dict) and \
                isinstance(d.get("enum"), list):
            neu = [w for w in d["enum"] if re.search(r"(?i)date|time|received", str(w)) and
                   re.search(r"(?i)desc|newest|latest|neu", str(w))]
            if neu:
                argumente[f] = neu[0]
    ort = _ort_fuer(schema, wahl)
    mit_ort = _ort_ergaenzen(schema, _pflicht_ergaenzen(schema, argumente | (ort or {})))
    with fabrik(pfad, e) as s:
        try:
            ergebnis = s.aufrufen(name, mit_ort)
        except mcp.McpFehler:
            if ort is None:
                raise
            # Den Ordner so nicht angenommen: überall suchen und am Treffer prüfen.
            ort = None
            ergebnis = s.aufrufen(name, _ort_ergaenzen(schema, _pflicht_ergaenzen(schema, dict(argumente))))
        roh = _treffer_liste(_inhalt(ergebnis))[: max(1, int(limit)) * 2]
        # Ohne Datum lässt sich „neu seit dem Einschalten“ nicht prüfen: Kopfdaten mit dem Lesewerkzeug holen.
        if roh and any(kopf(r)["datum"] is None or (kopf(r)["betreff"] == "(ohne Betreff)" and not kopf(r)["von"])
                       for r in roh):
            roh = _kopfdaten_nachladen(s, e, roh)
    if ort is None:
        roh = [r for r in roh if _im_ordner(r, wahl)]
    return [{"roh": r, "kennung": str(_erste(r, _ID) or "")} | kopf(r) for r in roh]


def sitzung(pfad: Path, fabrik: Callable[..., mcp.Sitzung] = verbinden) -> tuple[mcp.Sitzung, MailEinstellungen]:
    """Eine Sitzung mit dem E-Mail-Programm für mehrere Abrufe (Posteingang)."""
    e = _bereit(pfad)
    return fabrik(pfad, e), e


# --- Übernehmen ------------------------------------------------------------------------------------


def _html_zu_text(html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    from html import unescape

    return re.sub(r"\n{3,}", "\n\n", unescape(text)).strip()


def _nachricht_lesen(s: mcp.Sitzung, e: MailEinstellungen, roh: dict) -> tuple[dict, str]:
    """Liest die vollständige Nachricht; liefert die Felder (Treffer ergänzt um die Antwort) und den Text."""
    name = e.zuordnung.get("lesen")
    if not name or gesperrt(name):
        return roh, _als_text(_erste(roh, _TEXT))
    argumente = _argumente_aus(_schema(e, name), [roh], _erste(roh, _ID), alles_lesen=True)
    daten = _inhalt(s.aufrufen(name, argumente))
    if isinstance(daten, list):
        daten = next((x for x in daten if isinstance(x, dict)), {"text": "\n".join(str(x) for x in daten)})
    if isinstance(daten, str):
        return roh, daten
    if not isinstance(daten, dict):
        return roh, ""
    # Manche Server liefern {"message": {...}} oder eine Unterhaltung mit mehreren Nachrichten.
    innen = _erste(daten, ("message", "email", "mail"))
    if isinstance(innen, dict):
        daten = innen
    elif not _erste(daten, ("messages",)) and (liste := _liste(daten)):
        daten = liste[0]  # z. B. eM Client: {"emails": [{…}]} auf ``email_ids``
    elif (liste := _erste(daten, ("messages",))) and isinstance(liste, list) and isinstance(liste[-1], dict):
        daten = {**liste[-1], "_alle": liste}
    felder = roh | {k: v for k, v in daten.items() if v not in (None, "")}
    text = _erste(daten, _TEXT)
    if text is None:
        # Unbekannter Feldname: das erste Feld mit „body“ oder „text“ im Namen (eM Client: je nach include_body).
        text = next((v for k, v in daten.items() if re.search(r"(?i)body|text|plain", k)
                     and not k.lower().startswith("include") and isinstance(v, str | dict) and v), None)
    if isinstance(text, dict):
        text = _erste(text, ("text", "plain", "plain_text", "html_as_plaintext", "content", "html")) or next(
            (v for v in text.values() if isinstance(v, str) and v.strip()), "")
    text = _als_text(text)
    if text and re.search(r"(?i)<(html|body|div|p|br)\b", text):
        text = _html_zu_text(text)
    return felder, text


def _anhaenge(s: mcp.Sitzung, e: MailEinstellungen, felder: dict) -> list[dict]:
    liste = _erste(felder, _ANHAENGE)
    anhaenge = [a for a in liste if isinstance(a, dict)] if isinstance(liste, list) else []
    name = e.zuordnung.get("anhaenge")
    if not anhaenge and name and not gesperrt(name):
        argumente = _argumente_aus(_schema(e, name), [felder], _erste(felder, _ID))
        anhaenge = _liste(_inhalt(s.aufrufen(name, argumente)))
    return anhaenge


def _anhang_name(a: dict) -> str:
    return str(_erste(a, ("name", "filename", "fileName", "file_name", "title")) or "Anhang")


def _bytes_aus(ergebnis: dict) -> bytes | None:
    """Inhalt eines Anhangs aus der Antwort: eingebettete Ressource (base64), Feld mit base64 oder Dateipfad."""
    for c in ergebnis.get("content") or []:
        if not isinstance(c, dict):
            continue
        r = c.get("resource") if isinstance(c.get("resource"), dict) else c
        for k in ("blob", "data"):
            if isinstance(r.get(k), str):
                try:
                    return base64.b64decode(r[k], validate=False)
                except (binascii.Error, ValueError):
                    pass
    daten = _inhalt(ergebnis)
    if isinstance(daten, dict):
        b64 = _erste(daten, ("contentBase64", "content_base64", "base64", "data", "content", "blob", "bytes"))
        if isinstance(b64, str):
            try:
                return base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                pass
        weg = _erste(daten, ("path", "filePath", "file_path", "savedTo", "saved_to", "localPath"))
        if isinstance(weg, str) and Path(weg).is_file():
            return Path(weg).read_bytes()
    return None


anhang_name = _anhang_name  # öffentlich für den Posteingang


def _dateiname(text: str, endung: str = "") -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", text).strip(" .")[:120] or "E-Mail"
    return name + endung


def nachricht_als_text(felder: dict, text: str, anhaenge: list[dict]) -> str:
    k = kopf(felder)
    # Zeilenenden vereinheitlichen: \r\n aus der Mail würde sonst unter Windows zu \r\r\n und jede Zeile zum Absatz.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    zeilen = [f"# {k['betreff']}", ""]
    if k["von"]:
        zeilen.append(f"Von: {k['von']}  ")
    if k["an"]:
        zeilen.append(f"An: {k['an']}  ")
    if k["datum"]:
        d = datetime.fromisoformat(k["datum"])
        zeilen.append(f"Datum: {d:%d.%m.%Y}" + (f", {d:%H:%M} Uhr" if "T" in k["datum"] else "") + "  ")
    if anhaenge:
        zeilen.append("Anhänge: " + ", ".join(_anhang_name(a) for a in anhaenge) + "  ")
    zeilen += ["", text.strip() or "(Die Nachricht hat keinen lesbaren Text.)", ""]
    return "\n".join(zeilen)


def nachricht_in_datei(s: mcp.Sitzung, e: MailEinstellungen, roh: dict, ordner: Path,
                       mit_anhaengen: bool = True) -> tuple[Path, dict, list[dict]]:
    """Liest eine Nachricht und schreibt sie als Markdown-Datei mit Kopf (Von, An, Datum) nach ``ordner``.

    Liefert die Datei, die Felder der Nachricht und die Liste ihrer Anhänge (noch nicht geholt)."""
    felder, text = _nachricht_lesen(s, e, roh)
    if not text.strip():
        namen = ", ".join(sorted(k for k in felder if not k.startswith("_")))
        text = f"(Die Nachricht hat keinen lesbaren Text. Gelieferte Felder: {namen}.)"
    anhaenge = _anhaenge(s, e, felder) if mit_anhaengen else []
    k = kopf(felder)
    datum = k["datum"] or ""
    datei = ordner / _dateiname(f"E-Mail {datum[:10]} {k['betreff']}".strip(), ".md")
    datei.write_text(nachricht_als_text(felder, text, anhaenge), encoding="utf-8", newline="\n")
    if datum:
        _zeitstempel(datei, datum)
    return datei, felder, anhaenge


def uebernehmen(pfad: Path, nachrichten: list[dict], importiere: Callable[..., dict], mit_anhaengen: bool = True,
                melde: Callable[..., None] = lambda *a, **k: None, pruefe: Callable[[], None] = lambda: None,
                fabrik: Callable[..., mcp.Sitzung] = verbinden) -> dict:
    """Übernimmt Nachrichten (die ``roh``-Felder aus ``suchen``) als Dokumente in die Akte.

    ``importiere(pfad, herkunft)`` liest eine Datei in die Akte ein (``akte.importiere``). Die Nachricht wird als
    Markdown-Datei mit Kopf (Von, An, Datum) abgelegt, Anhänge in lesbaren Formaten (PDF, DOCX, TXT, MD) daneben.
    """
    e = _bereit(pfad)
    ergebnisse: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="advordo-mail-") as tmp, fabrik(pfad, e) as s:
        for i, roh in enumerate(nachrichten, 1):
            pruefe()
            k = kopf(roh)
            melde(f"Übernehme {i} von {len(nachrichten)}: {k['betreff']} …", i - 1, len(nachrichten))
            eintrag: dict = {"betreff": k["betreff"], "anhaenge": [], "uebersprungen": []}
            try:
                ordner = Path(tmp) / f"m{i}"
                ordner.mkdir()
                datei, felder, anhaenge = nachricht_in_datei(s, e, roh, ordner, mit_anhaengen)
                datum = kopf(felder)["datum"] or ""
                r = importiere(datei, HERKUNFT)
                eintrag |= {"dokument_id": r["dokument_id"], "neu": r["neu"]}
                for a in anhaenge:
                    pruefe()
                    eintrag_anhang = _anhang_holen(s, e, felder, a, ordner, datum, importiere)
                    (eintrag["anhaenge"] if "dokument_id" in eintrag_anhang else eintrag["uebersprungen"]).append(
                        eintrag_anhang)
            except (mcp.McpFehler, ValueError, OSError, LookupError) as fehler:
                eintrag["fehler"] = str(fehler)
            ergebnisse.append(eintrag)
    return {"ergebnisse": ergebnisse}


def _zeitstempel(datei: Path, datum: str) -> None:
    try:
        t = datetime.fromisoformat(datum).timestamp()
        os.utime(datei, (t, t))
    except (ValueError, OSError):
        pass


def anhang_datei(s: mcp.Sitzung, e: MailEinstellungen, felder: dict, a: dict, ordner: Path,
                 datum: str) -> tuple[Path | None, str | None]:
    """Holt einen Anhang in eine Datei in ``ordner``; liefert (Datei, None) oder (None, Grund)."""
    name = _anhang_name(a)
    try:
        lesen.format_von(Path(name))
    except ValueError:
        return None, "Format wird nicht eingelesen"
    inhalt = None
    b64 = _erste(a, ("contentBase64", "content_base64", "base64", "data", "content"))
    if isinstance(b64, str):
        try:
            inhalt = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            inhalt = None
    werkzeug = e.zuordnung.get("anhang")
    if inhalt is None and werkzeug and not gesperrt(werkzeug):
        argumente = _argumente_aus(_schema(e, werkzeug), [a, felder],
                                   _erste(a, ("attachmentId", "attachment_id", "id", "index", "partName")))
        inhalt = _bytes_aus(s.aufrufen(werkzeug, argumente))
    if inhalt is None:
        inhalt = _anhang_in_datei(s, e, felder, a, ordner, name)
    if inhalt is None:
        weg = _erste(a, ("path", "filePath", "file_path"))
        if isinstance(weg, str) and Path(weg).is_file():
            ziel = ordner / _dateiname(name)
            shutil.copyfile(weg, ziel)
            inhalt = ziel.read_bytes()
    if inhalt is None:
        return None, "Inhalt nicht erhalten" if werkzeug else "Kein Werkzeug für Anhänge"
    ziel = ordner / _dateiname(name)
    ziel.write_bytes(inhalt)
    if datum:
        _zeitstempel(ziel, datum)
    return ziel, None


def _anhang_holen(s: mcp.Sitzung, e: MailEinstellungen, felder: dict, a: dict, ordner: Path, datum: str,
                  importiere: Callable[..., dict]) -> dict:
    name = _anhang_name(a)
    ziel, grund = anhang_datei(s, e, felder, a, ordner, datum)
    if ziel is None:
        return {"name": name, "grund": grund}
    try:
        r = importiere(ziel, HERKUNFT_ANHANG)
    except (ValueError, OSError, RuntimeError) as fehler:
        return {"name": name, "grund": str(fehler)}
    return {"name": name, "dokument_id": r["dokument_id"], "neu": r["neu"]}


_PFADFELDER = ("file_path", "filePath", "path", "target_path", "targetPath", "destination", "destination_path")


def speicher_werkzeug(e: MailEinstellungen) -> tuple[str, str] | None:
    """Werkzeug, das einen Anhang in eine Datei schreibt (eM Client: ``save_attachment_to_file``), und sein Pfadfeld.

    Ausnahme von der Sperre, aber eng: Nur Werkzeuge für Anhänge mit einem Pfadfeld, und advOrdo gibt als Ziel immer
    einen eigenen, frisch angelegten Arbeitsordner an, der nach dem Übernehmen gelöscht wird. Am Postfach ändert es
    nichts."""
    for w in e.werkzeuge:
        woerter = _normal(w["name"]).split()
        if not any(x.startswith("attachment") for x in woerter) or not ({"save", "download", "export"} & set(woerter)):
            continue
        if any(x.startswith(g) for x in woerter for g in ("send", "delete", "move", "forward", "upload")):
            continue
        feld = next((f for f in _PFADFELDER if f in _eigenschaften(w.get("schema") or {})), None)
        if feld:
            return w["name"], feld
    return None


def _anhang_in_datei(s: mcp.Sitzung, e: MailEinstellungen, felder: dict, a: dict, ordner: Path,
                     name: str) -> bytes | None:
    gefunden = speicher_werkzeug(e)
    if gefunden is None:
        return None
    werkzeug, feld = gefunden
    ziel = (ordner / "anhaenge" / _dateiname(name)).resolve()
    ziel.parent.mkdir(parents=True, exist_ok=True)
    schema = _schema(e, werkzeug)
    argumente = _argumente_aus(schema, [a], _erste(a, ("attachmentId", "attachment_id", "id", "index")))
    argumente = {k: v for k, v in argumente.items() if k not in _PFADFELDER} | {feld: str(ziel)}
    if "overwrite" in _eigenschaften(schema):
        argumente["overwrite"] = False
    s.aufrufen(werkzeug, argumente)
    if ziel.is_file() and ziel.resolve().parent == (ordner / "anhaenge").resolve():
        return ziel.read_bytes()
    return None
