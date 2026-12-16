"""Schlanker MCP-Client (Model Context Protocol) für E-Mail-Programme auf dem eigenen Rechner.

Zwei Wege, wie E-Mail-Programme ihren MCP-Server anbieten:

* **Programm starten** (stdio): advOrdo startet ein Hilfsprogramm des E-Mail-Programms (eM Client:
  ``emclient.mcp.exe --mcp-secret …``, Thunderbird: ``node mcp-bridge.cjs``) und spricht mit ihm zeilenweise
  JSON-RPC über Standardein- und -ausgabe. Es wird kein Netzwerkport geöffnet.
* **Lokale Adresse** (Streamable HTTP): Das E-Mail-Programm lauscht selbst auf dem eigenen Rechner
  (Mailbird Next: ``https://127.0.0.1:<Port>/mcp`` mit Token). Erlaubt sind nur ``localhost`` und
  Loopback-Adressen; das selbst ausgestellte Zertifikat wird deshalb nicht geprüft, die Verbindung verlässt den
  Rechner nicht.

Jeder Aufruf steht im Protokoll der Online-Anfragen (Ort „Eigener Rechner“), mit Werkzeug und Suchbegriffen,
nie mit dem Geheimnis und nie mit dem Inhalt der Antwort.
"""

from __future__ import annotations

import ipaddress
import json
import os
import queue
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

from .. import netzprotokoll

PROTOKOLL_VERSION = "2025-06-18"
CLIENT = {"name": "advOrdo", "version": "1"}
ZEIT = 60.0  # Sekunden je Antwort (wie LM Studio)
STDIO, HTTP = "stdio", "http"


class McpFehler(RuntimeError):
    """Fehler des MCP-Servers oder der Verbindung, mit verständlichem Text."""


class Verbindung(Protocol):
    def anfrage(self, methode: str, params: dict | None = None) -> Any: ...

    def mitteilung(self, methode: str, params: dict | None = None) -> None: ...

    def schliessen(self) -> None: ...


def nur_lokal(adresse: str) -> str:
    """Prüft, dass ``adresse`` auf den eigenen Rechner zeigt (``localhost``, 127.x, ::1); gibt den Host zurück."""
    teile = urllib.parse.urlsplit(adresse.strip())
    if teile.scheme not in ("http", "https") or not teile.hostname:
        raise ValueError("Bitte eine Adresse wie https://127.0.0.1:52000/mcp eintragen.")
    host = teile.hostname.lower()
    if host == "localhost" or host.endswith(".localhost"):
        return host
    try:
        if ipaddress.ip_address(host).is_loopback:
            return host
    except ValueError:
        pass
    raise ValueError("Aus Datenschutzgründen sind nur Adressen auf diesem Rechner erlaubt "
                     "(localhost oder 127.0.0.1).")


# --- Programm starten (stdio) ---------------------------------------------------------------------


class StdioVerbindung:
    """JSON-RPC über Standardein- und -ausgabe eines Hilfsprogramms."""

    def __init__(self, befehl: str, argumente: list[str], anzeige: str, zeit: float = ZEIT,
                 umgebung: dict[str, str] | None = None):
        self.anzeige = anzeige  # Befehl ohne Geheimnis, für Protokoll und Fehlertexte
        self.zeit = zeit
        self._id = 0
        self._antworten: queue.Queue[dict | None] = queue.Queue()
        self._fehlerausgabe: list[str] = []
        zusatz: dict[str, Any] = {}
        if sys.platform == "win32":
            zusatz["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # kein Konsolenfenster
        beginn = time.monotonic()
        try:
            self.prozess = subprocess.Popen(
                [befehl, *argumente], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=os.environ.copy() | (umgebung or {}), **zusatz)
        except OSError as fehler:
            netzprotokoll.vermerken(self._ziel(), "E-Mail-Programm starten (MCP)", "START", anzeige, "",
                                    f"{type(fehler).__name__}: {fehler}", time.monotonic() - beginn)
            raise McpFehler(f"Das Programm „{befehl}“ ließ sich nicht starten: {fehler}") from fehler
        netzprotokoll.vermerken(self._ziel(), "E-Mail-Programm starten (MCP)", "START", anzeige, "",
                                None, time.monotonic() - beginn)
        netzprotokoll.prozess_merken(self.prozess)
        threading.Thread(target=self._lesen, daemon=True).start()
        threading.Thread(target=self._fehler_lesen, daemon=True).start()

    def _ziel(self) -> str:
        return os.path.basename(self.anzeige.split(" ", 1)[0].strip('"')) or "Programm"

    def _lesen(self) -> None:
        assert self.prozess.stdout is not None
        for zeile in self.prozess.stdout:
            zeile = zeile.strip()
            if not zeile:
                continue
            try:
                nachricht = json.loads(zeile.decode("utf-8", "replace"))
            except ValueError:
                continue  # Ausgaben, die kein JSON-RPC sind, überspringen
            if isinstance(nachricht, dict):
                self._antworten.put(nachricht)
        self._antworten.put(None)

    def _fehler_lesen(self) -> None:
        assert self.prozess.stderr is not None
        for zeile in self.prozess.stderr:
            self._fehlerausgabe.append(zeile.decode("utf-8", "replace").rstrip())
            del self._fehlerausgabe[:-20]

    def _senden(self, nachricht: dict) -> None:
        assert self.prozess.stdin is not None
        try:
            self.prozess.stdin.write(json.dumps(nachricht, ensure_ascii=False).encode("utf-8") + b"\n")
            self.prozess.stdin.flush()
        except OSError as fehler:
            raise McpFehler(self._beendet_text()) from fehler

    def _beendet_text(self) -> str:
        rest = " ".join(self._fehlerausgabe[-3:])[:300]
        return "Das E-Mail-Programm hat die Verbindung beendet." + (f" Meldung: {rest}" if rest else "")

    def anfrage(self, methode: str, params: dict | None = None) -> Any:
        self._id += 1
        nr = self._id
        self._senden({"jsonrpc": "2.0", "id": nr, "method": methode, **({"params": params} if params else {})})
        ende = time.monotonic() + self.zeit
        while True:
            rest = ende - time.monotonic()
            if rest <= 0:
                raise McpFehler(f"Das E-Mail-Programm antwortet nicht ({methode}). Läuft es?")
            try:
                n = self._antworten.get(timeout=min(rest, 0.5))
            except queue.Empty:
                netzprotokoll.abbruch_pruefen()
                continue
            if n is None:
                netzprotokoll.abbruch_pruefen()
                raise McpFehler(self._beendet_text())
            if "method" in n and "id" in n:
                self._beantworten(n)
                continue
            if n.get("id") != nr:
                continue  # Mitteilungen und alte Antworten
            return _ergebnis(n)

    def _beantworten(self, n: dict) -> None:
        """Anfragen des Servers an advOrdo: ``ping`` beantworten, alles andere (z. B. Sprachmodell) ablehnen."""
        if n.get("method") == "ping":
            self._senden({"jsonrpc": "2.0", "id": n["id"], "result": {}})
        else:
            self._senden({"jsonrpc": "2.0", "id": n["id"],
                          "error": {"code": -32601, "message": "advOrdo bietet das nicht an."}})

    def mitteilung(self, methode: str, params: dict | None = None) -> None:
        self._senden({"jsonrpc": "2.0", "method": methode, **({"params": params} if params else {})})

    def schliessen(self) -> None:
        try:
            if self.prozess.stdin:
                self.prozess.stdin.close()
            self.prozess.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            self.prozess.kill()


# --- Lokale Adresse (Streamable HTTP) -------------------------------------------------------------


class HttpVerbindung:
    """MCP über HTTP zu einem Server auf dem eigenen Rechner (Antwort als JSON oder als Ereignisstrom)."""

    def __init__(self, adresse: str, token: str | None, zeit: float = ZEIT):
        self.host = nur_lokal(adresse)
        self.adresse = adresse.strip()
        # Aus einer Konfiguration kopiert („Bearer abc…“): das Wort nicht doppelt senden.
        self.token = token[7:].strip() if token and token[:7].lower() == "bearer " else token
        self.zeit = zeit
        self.sitzung: str | None = None
        self.version: str | None = None
        self._id = 0
        tls = ssl.create_default_context()
        # Nur zum eigenen Rechner (oben geprüft): E-Mail-Programme nutzen dort selbst ausgestellte Zertifikate.
        tls.check_hostname = False
        tls.verify_mode = ssl.CERT_NONE
        self._oeffner = netzprotokoll.oeffner(urllib.request.ProxyHandler({}), tls=tls)

    def _post(self, nachricht: dict, gesendet: str) -> Any:
        kopf = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.token:
            kopf["Authorization"] = f"Bearer {self.token}"
        if self.sitzung:
            kopf["Mcp-Session-Id"] = self.sitzung
        if self.version:
            kopf["MCP-Protocol-Version"] = self.version
        req = urllib.request.Request(self.adresse, json.dumps(nachricht).encode("utf-8"), kopf, method="POST")
        netzprotokoll.kennzeichnen(req, "E-Mail-Programm (MCP)", gesendet)
        try:
            antwort = self._oeffner.open(req, timeout=self.zeit)
        except urllib.error.HTTPError as fehler:
            if fehler.code in (401, 403):
                raise McpFehler("Das E-Mail-Programm hat die Anmeldung abgelehnt. Stimmt das Geheimnis (Token)?") \
                    from fehler
            raise McpFehler(f"Das E-Mail-Programm meldet Fehler {fehler.code}.") from fehler
        except (urllib.error.URLError, OSError) as fehler:
            raise McpFehler(f"Keine Verbindung zu {self.adresse}. Ist der MCP-Server im E-Mail-Programm "
                            f"eingeschaltet? ({getattr(fehler, 'reason', fehler)})") from fehler
        with antwort:
            if s := antwort.headers.get("Mcp-Session-Id"):
                self.sitzung = s
            art = (antwort.headers.get("Content-Type") or "").lower()
            roh = antwort.read()
        if "id" not in nachricht:
            return None
        if "text/event-stream" in art:
            for n in _ereignisse(roh.decode("utf-8", "replace")):
                if n.get("id") == nachricht["id"] and ("result" in n or "error" in n):
                    return _ergebnis(n)
            raise McpFehler("Das E-Mail-Programm hat keine Antwort geschickt.")
        if not roh.strip():
            raise McpFehler("Das E-Mail-Programm hat keine Antwort geschickt.")
        try:
            n = json.loads(roh.decode("utf-8", "replace"))
        except ValueError as fehler:
            raise McpFehler("Die Antwort des E-Mail-Programms ist kein JSON.") from fehler
        if isinstance(n, list):
            n = next((x for x in n if isinstance(x, dict) and x.get("id") == nachricht["id"]), {})
        return _ergebnis(n)

    def anfrage(self, methode: str, params: dict | None = None) -> Any:
        self._id += 1
        nachricht = {"jsonrpc": "2.0", "id": self._id, "method": methode, **({"params": params} if params else {})}
        ergebnis = self._post(nachricht, beschreibe(methode, params))
        if methode == "initialize" and isinstance(ergebnis, dict):
            self.version = ergebnis.get("protocolVersion") or PROTOKOLL_VERSION
        return ergebnis

    def mitteilung(self, methode: str, params: dict | None = None) -> None:
        self._post({"jsonrpc": "2.0", "method": methode, **({"params": params} if params else {})}, methode)

    def schliessen(self) -> None:
        pass


def _ereignisse(text: str) -> list[dict]:
    """JSON-Nachrichten aus einem Ereignisstrom (``data:``-Zeilen, Ereignisse durch Leerzeilen getrennt)."""
    aus: list[dict] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        daten = "\n".join(z[5:].lstrip() for z in block.split("\n") if z.startswith("data:"))
        if not daten:
            continue
        try:
            n = json.loads(daten)
        except ValueError:
            continue
        aus.extend(x for x in (n if isinstance(n, list) else [n]) if isinstance(x, dict))
    return aus


def _ergebnis(n: dict) -> Any:
    if "error" in n:
        f = n["error"] if isinstance(n["error"], dict) else {"message": str(n["error"])}
        raise McpFehler(f"Das E-Mail-Programm meldet: {f.get('message') or 'unbekannter Fehler'}")
    return n.get("result")


def beschreibe(methode: str, params: dict | None) -> str:
    """Was gesendet wird, für das Protokoll: Werkzeug und Argumente (Suchbegriffe, Kennungen), gekürzt."""
    if methode != "tools/call" or not params:
        return methode
    argumente = params.get("arguments") or {}
    teile = [f"{k}={json.dumps(v, ensure_ascii=False)[:80]}" for k, v in argumente.items()]
    return f"Werkzeug {params.get('name')}" + (f": {'; '.join(teile)}" if teile else "")


# --- Sitzung ----------------------------------------------------------------------------------------


class Sitzung:
    """Eine initialisierte MCP-Verbindung: Werkzeuge abfragen und aufrufen."""

    def __init__(self, verbindung: Verbindung, protokollieren: bool = True):
        self.v = verbindung
        self._protokoll = protokollieren and isinstance(verbindung, StdioVerbindung)
        beginn = time.monotonic()
        try:
            info = self.v.anfrage("initialize", {"protocolVersion": PROTOKOLL_VERSION, "capabilities": {},
                                                 "clientInfo": CLIENT})
            self.v.mitteilung("notifications/initialized")
        except McpFehler as fehler:
            self._vermerk("initialize", None, str(fehler), beginn)
            self.v.schliessen()
            raise
        self._vermerk("initialize", None, None, beginn)
        info = info if isinstance(info, dict) else {}
        self.server = (info.get("serverInfo") or {}) if isinstance(info.get("serverInfo"), dict) else {}

    def _vermerk(self, methode: str, params: dict | None, fehler: str | None, beginn: float) -> None:
        if self._protokoll:
            v = self.v
            assert isinstance(v, StdioVerbindung)
            netzprotokoll.vermerken(v._ziel(), "E-Mail-Programm (MCP)", methode, v.anzeige,
                                    beschreibe(methode, params), fehler, time.monotonic() - beginn)

    def _anfrage(self, methode: str, params: dict | None = None) -> Any:
        beginn = time.monotonic()
        try:
            ergebnis = self.v.anfrage(methode, params)
        except McpFehler as fehler:
            self._vermerk(methode, params, str(fehler), beginn)
            raise
        self._vermerk(methode, params, None, beginn)
        return ergebnis

    def werkzeuge(self) -> list[dict]:
        alle: list[dict] = []
        cursor = None
        for _ in range(20):
            r = self._anfrage("tools/list", {"cursor": cursor} if cursor else None) or {}
            alle.extend(w for w in r.get("tools") or [] if isinstance(w, dict) and w.get("name"))
            cursor = r.get("nextCursor")
            if not cursor:
                break
        return alle

    def aufrufen(self, name: str, argumente: dict) -> dict:
        r = self._anfrage("tools/call", {"name": name, "arguments": argumente}) or {}
        if r.get("isError"):
            text = " ".join(t.get("text", "") for t in r.get("content") or [] if isinstance(t, dict))[:300]
            raise McpFehler(f"Das Werkzeug „{name}“ meldet einen Fehler: {text or 'ohne Text'}")
        return r

    def schliessen(self) -> None:
        self.v.schliessen()

    def __enter__(self) -> Sitzung:
        return self

    def __exit__(self, *_: object) -> None:
        self.schliessen()
