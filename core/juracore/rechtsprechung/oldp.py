"""Rechtsprechung aller Gerichte von Open Legal Data (de.openlegaldata.io), angebunden über deren MCP-Server.

Open Legal Data ist eine offene Datenbank des Vereins Digital Commons Law Clinic e. V. (Berlin) mit über 430.000
Entscheidungen von Bundes-, Ober-, Land- und Amtsgerichten aller Gerichtsbarkeiten. Damit ist es die einzige Quelle
der App mit Land- und Amtsgerichten bundesweit. Die Datenbank steht unter der Open Database License (ODbL) 1.0;
Entscheidungen sind amtliche Werke (§ 5 Abs. 1 UrhG). Ausführlich: ``docs/Open-Legal-Data.md``.

Warum MCP und nicht die REST-Schnittstelle (wie JuraBox Lite): Ohne Konto erlaubt der MCP-Server 500 Anfragen
je Stunde und IP-Adresse, die REST-Schnittstelle nur 100 je Tag. Mit kostenlosem Konto und API-Token gelten für
beide gemeinsam 1.000 je Stunde. Der Server spricht „Streamable HTTP“ ohne Sitzung (keine ``Mcp-Session-Id``);
jeder Aufruf ist ein einzelnes JSON-RPC ``tools/call`` per POST, die Antwort ist JSON (zur Sicherheit wird auch
die SSE-Form gelesen). Benutzt werden nur lesende Werkzeuge: ``filter_cases``, ``search_cases``, ``get_case``,
``list_courts`` und ``whoami``; ``submit_feedback`` (sendet eine E-Mail) nie.

Gesendet wird nur auf Nutzeraktion und nur, was die Suche braucht: das Aktenzeichen einer zitierten Entscheidung
(„Online prüfen“), die eingegebenen Suchbegriffe (Bereich „Rechtsprechung“) oder die Nummer einer Entscheidung.
Jede Anfrage steht im Netzprotokoll. Die Antwort von ``get_case`` (JSON mit dem Text als Klartext, eine Zeile je
Absatz, Randnummern am Zeilenanfang) wird unverändert unter ihrer SHA-256-Prüfsumme archiviert.

Verifiziert am 16.12.2026 gegen den echten Server (Version 1.27.2), siehe die aufgezeichneten Antworten in
``core/tests/fixtures/oldp``.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from .. import netzprotokoll
from .verzeichnis import USER_AGENT
from .volltext import Absatz, Volltext

BASIS = "https://de.openlegaldata.io"
MCP_ADRESSE = BASIS + "/mcp"
KONTO_ADRESSE = BASIS + "/accounts/api/"
HERKUNFT = "openlegaldata.io"
TITEL = "Open Legal Data"
HINWEIS = ("Quelle: Open Legal Data (openlegaldata.io), Datenbank unter der Open Database License (ODbL) 1.0. "
           "Amtliche Werke sind gemeinfrei (§ 5 UrhG); Richtigkeit und Vollständigkeit ohne Gewähr, kein amtlicher "
           "Text.")
PROTOKOLL = "2025-06-18"
TIMEOUT = 60
# Höchstzahl je Aufruf bei search_cases und filter_cases (größere Werte kürzt der Server).
SEITENGROESSE = 50
SORTIERUNGEN = ("relevance", "date", "most_cited")

# Nur lesende Werkzeuge; alles andere lehnt ``rufe`` ab, auch wenn es jemand im Code ergänzt.
_ERLAUBT = {"filter_cases": "Entscheidung nach Aktenzeichen suchen", "search_cases": "Entscheidungen suchen",
            "get_case": "Volltext einer Entscheidung laden", "list_courts": "Gericht suchen",
            "whoami": "Kontingent abfragen"}


class OldpFehler(ValueError):
    """Eine verständliche Meldung von oder über Open Legal Data (Kontingent, Token, unbekannte Angaben)."""


# Das API-Token (optional) liegt im Schlüsselbund; der Kern setzt beim Start, wie es zu lesen ist.
_token_quelle: Callable[[], str | None] = lambda: None  # noqa: E731


def setze_token_quelle(quelle: Callable[[], str | None]) -> None:
    global _token_quelle
    _token_quelle = quelle


# --- MCP-Aufruf ------------------------------------------------------------------------------------


def _gesendet(werkzeug: str, argumente: dict) -> str:
    """Was ins Netzprotokoll kommt: Werkzeug und Argumente im Wortlaut (öffentliche Suchangaben, kein Token)."""
    teile = [f"{k}={v}" for k, v in argumente.items() if v not in ("", 0, None)]
    return f"MCP {werkzeug}" + (f": {'; '.join(teile)}" if teile else "")


def _nachricht(daten: bytes, art: str) -> dict:
    """Die JSON-RPC-Antwort; bei ``text/event-stream`` die erste ``data:``-Zeile mit einer Antwort."""
    text = daten.decode("utf-8", errors="replace")
    if "text/event-stream" in art.lower():
        for zeile in text.splitlines():
            if zeile.startswith("data:"):
                try:
                    nachricht = json.loads(zeile[5:].strip())
                except ValueError:
                    continue
                if isinstance(nachricht, dict) and ("result" in nachricht or "error" in nachricht):
                    return nachricht
        raise OldpFehler("Open Legal Data hat keine lesbare Antwort geschickt (Schnittstelle geändert?).")
    try:
        nachricht = json.loads(text)
    except ValueError as fehler:
        raise OldpFehler("Open Legal Data hat keine lesbare Antwort geschickt (Schnittstelle geändert?).") from fehler
    if not isinstance(nachricht, dict):
        raise OldpFehler("Open Legal Data hat keine lesbare Antwort geschickt (Schnittstelle geändert?).")
    return nachricht


def ergebnis_text(nachricht: dict) -> str:
    """Der Text des Werkzeugergebnisses (bei OLDP ein JSON-Dokument) oder eine Fehlermeldung als ``OldpFehler``."""
    if "error" in nachricht:
        fehler = nachricht["error"] or {}
        raise OldpFehler(f"Open Legal Data meldet einen Fehler: {fehler.get('message') or fehler}")
    ergebnis = nachricht.get("result") or {}
    texte = [c.get("text") or "" for c in ergebnis.get("content") or [] if c.get("type") == "text"]
    if ergebnis.get("isError"):
        raise OldpFehler(f"Open Legal Data meldet einen Fehler: {' '.join(texte) or 'ohne Angabe'}")
    if not texte:
        if isinstance(ergebnis.get("structuredContent"), dict):
            return json.dumps(ergebnis["structuredContent"], ensure_ascii=False)
        raise OldpFehler("Open Legal Data hat ein leeres Ergebnis geschickt (Schnittstelle geändert?).")
    return texte[0]


def lies_inhalt(text: str) -> dict:
    """Das JSON-Dokument eines Werkzeugs; ``{"error": …}`` darin wird zur Meldung."""
    try:
        inhalt = json.loads(text)
    except ValueError as fehler:
        raise OldpFehler(f"Open Legal Data: {text[:300]}") from fehler
    if not isinstance(inhalt, dict):
        raise OldpFehler("Open Legal Data hat ein unerwartetes Ergebnis geschickt (Schnittstelle geändert?).")
    if inhalt.get("error"):
        hinweis = f" ({inhalt['hint']})" if inhalt.get("hint") else ""
        raise OldpFehler(f"Open Legal Data: {inhalt['error']}{hinweis}")
    return inhalt


def _http_fehler(fehler: urllib.error.HTTPError, mit_token: bool) -> Exception:
    if fehler.code == 429:
        warten = fehler.headers.get("Retry-After") if fehler.headers else None
        dauer = f" Wieder möglich in etwa {max(1, round(int(warten) / 60))} Minuten." \
            if warten and str(warten).isdigit() else ""
        konto = "" if mit_token else (" Mit einem kostenlosen Konto und API-Token gilt ein eigenes Kontingent "
                                      "(Einstellungen → Rechtsquellen).")
        return OldpFehler(f"Das Kontingent bei Open Legal Data ist erschöpft (HTTP 429).{dauer}{konto}")
    if fehler.code in (401, 403):
        if mit_token:
            return OldpFehler("Open Legal Data hat das API-Token abgelehnt (HTTP "
                              f"{fehler.code}). Bitte das Token unter Einstellungen → Rechtsquellen prüfen.")
        return OldpFehler("Open Legal Data verlangt für diese Abfrage ein Konto (HTTP "
                          f"{fehler.code}). Ein kostenloses API-Token lässt sich unter Einstellungen → "
                          "Rechtsquellen hinterlegen.")
    return fehler


def rufe(werkzeug: str, argumente: dict | None = None, timeout: float = TIMEOUT,
         oeffnen: Callable[..., object] | None = None) -> str:
    """Ruft ein Werkzeug des MCP-Servers auf und liefert dessen Ergebnistext (ein JSON-Dokument)."""
    if werkzeug not in _ERLAUBT:
        raise ValueError(f"Das Werkzeug {werkzeug!r} von Open Legal Data wird nicht benutzt.")
    argumente = {k: v for k, v in (argumente or {}).items() if v not in ("", None)}
    token = (_token_quelle() or "").strip() or None
    kopf = {"User-Agent": USER_AGENT, "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": PROTOKOLL}
    if token:
        kopf["Authorization"] = f"Token {token}"
    daten = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": werkzeug, "arguments": argumente}}, ensure_ascii=False).encode("utf-8")
    anfrage = urllib.request.Request(MCP_ADRESSE, data=daten, headers=kopf, method="POST")
    netzprotokoll.kennzeichnen(anfrage, f"{_ERLAUBT[werkzeug]} (Open Legal Data)", _gesendet(werkzeug, argumente))
    try:
        with (oeffnen or urllib.request.urlopen)(anfrage, timeout=timeout) as antwort:
            roh = antwort.read()
            art = antwort.headers.get("Content-Type") or "application/json"
    except urllib.error.HTTPError as fehler:
        raise _http_fehler(fehler, bool(token)) from fehler
    return ergebnis_text(_nachricht(roh, art))


def rufe_json(werkzeug: str, argumente: dict | None = None, **kw) -> dict:
    return lies_inhalt(rufe(werkzeug, argumente, **kw))


# --- Gerichte --------------------------------------------------------------------------------------

_BUND = {"Bundesgerichtshof": "BGH", "Bundesverfassungsgericht": "BVerfG", "Bundesverwaltungsgericht": "BVerwG",
         "Bundesfinanzhof": "BFH", "Bundesarbeitsgericht": "BAG", "Bundessozialgericht": "BSG",
         "Bundespatentgericht": "BPatG", "Kammergericht": "KG", "Bayerisches Oberstes Landesgericht": "BayObLG",
         "Europäischer Gerichtshof": "EuGH", "Gerichtshof der Europäischen Union": "EuGH"}
_VORSILBEN = (("Oberlandesgericht", "OLG"), ("Landgericht", "LG"), ("Amtsgericht", "AG"),
              ("Landesarbeitsgericht", "LAG"), ("Arbeitsgericht", "ArbG"), ("Oberverwaltungsgericht", "OVG"),
              ("Verwaltungsgerichtshof", "VGH"), ("Verwaltungsgericht", "VG"), ("Landessozialgericht", "LSG"),
              ("Sozialgericht", "SG"), ("Finanzgericht", "FG"), ("Verfassungsgerichtshof", "VerfGH"),
              ("Staatsgerichtshof", "StGH"))
# Stufen aus ``court_level_of_appeal`` der Suchtreffer, falls nur das Kürzel des Gerichts bekannt ist.
_STUFE = {"Amtsgericht": "AG", "Landgericht": "LG", "Oberlandesgericht": "OLG", "Bundesgericht": "Bundesgericht"}


def kurzname(name: str) -> str:
    """„Oberlandesgericht München“ → „OLG München“, „Bundesgerichtshof“ → „BGH“, wie Gerichte zitiert werden."""
    name = " ".join((name or "").split())
    if name in _BUND:
        return _BUND[name]
    for lang, kurz in _VORSILBEN:
        if name.startswith(lang + " "):
            return f"{kurz} {name[len(lang) + 1:]}"
        if name == lang:
            return kurz
    return name


def gericht_suchen(text: str) -> list[dict]:
    """Gerichte zu einer Eingabe wie „OLG München“ oder „Landgericht Augsburg“ (höchstens fünf)."""
    inhalt = rufe_json("list_courts", {"search": text.strip(), "limit": 5})
    return [{"name": g.get("name") or "", "kurz": kurzname(g.get("name") or ""), "code": g.get("code") or "",
             "slug": g.get("slug") or "", "ort": g.get("city"), "land": g.get("state")}
            for g in inhalt.get("results") or []]


def gericht_aufloesen(text: str) -> dict:
    """Das gemeinte Gericht zu einer Eingabe; bei mehreren Treffern das, dessen Kurz- oder Langname genau passt."""
    gefunden = gericht_suchen(text)
    if not gefunden:
        raise OldpFehler(f"Open Legal Data kennt kein Gericht „{text.strip()}“. Bitte z. B. „OLG München“, "
                         "„LG Augsburg“ oder „BGH“ eingeben.")
    gesucht = " ".join(text.split()).casefold()
    for g in gefunden:
        if gesucht in (g["name"].casefold(), g["kurz"].casefold(), g["code"].casefold()):
            return g
    return gefunden[0]


# --- Normen ----------------------------------------------------------------------------------------

_NORM = re.compile(r"^\s*(?:(?P<art>Art(?:ikel|\.)?)|§§?)?\s*(?P<nr>\d+[a-z]?)\b.*?\s(?P<buch>[A-ZÄÖÜ][\wÄÖÜäöüß\-]*"
                   r"(?:\s+[IVX]+|\s+\d+)?)\s*$")


def norm_lesen(text: str) -> tuple[str, str] | None:
    """„§ 536 BGB“ → (``bgb``, ``536``), „Art. 14 Abs. 1 GG“ → (``gg``, ``art-14``), „§ 44 SGB X“ → (``sgb-x``, ``44``).

    Ohne Nummer oder Gesetz: ``None``. Die Schreibweise entspricht den Filtern ``cited_law_book`` und
    ``cited_law_section`` von ``search_cases`` (Artikel als ``art-<n>``)."""
    m = _NORM.match(" ".join((text or "").split()))
    if not m:
        return None
    nr = m["nr"].lower()
    buch = m["buch"].lower().replace(" ", "-")
    return buch, (f"art-{nr}" if m["art"] else nr)


# --- Treffer ---------------------------------------------------------------------------------------


def adresse(slug: str) -> str:
    """Leseadresse auf der Seite von Open Legal Data (ohne Schrägstrich am Ende, sonst 404)."""
    return f"{BASIS}/case/{slug}" if slug else BASIS


def _iso(datum: str | None) -> str | None:
    datum = (datum or "")[:10]
    return datum if re.fullmatch(r"\d{4}-\d{2}-\d{2}", datum) else None


def _ausschnitt(snippets: list | None) -> str | None:
    teile = [" ".join(re.sub(r"<[^>]+>", "", s).split()) for s in snippets or [] if isinstance(s, str)]
    teile = [t for t in teile if t]
    return " … ".join(teile[:2]) or None


def _treffer(e: dict, gericht: str, gericht_name: str | None) -> dict:
    az = (e.get("file_number") or "").strip()
    return {
        "quelle": "oldp", "doknr": str(e.get("id") or ""), "gericht": gericht, "gericht_name": gericht_name,
        "spruchkoerper": None, "datum": _iso(e.get("date")), "aktenzeichen": az,
        "aktenzeichen_liste": [az] if az else [], "doktyp": e.get("type") or e.get("decision_type") or None,
        "ecli": e.get("ecli") or None, "titel": None, "normen": None,
        "ausschnitt": _ausschnitt(e.get("snippets")), "link": adresse(e.get("slug") or ""),
        "zitiert_von": e.get("citing_cases_count"),
    }


def lies_liste(inhalt: dict) -> tuple[list[dict], int, bool]:
    """Ergebnis von ``filter_cases``: Treffer, Gesamtzahl, ob es weitere gibt."""
    treffer = [_treffer(e, kurzname(e.get("court_name") or ""), e.get("court_name"))
               for e in inhalt.get("results") or [] if e.get("id")]
    return treffer, int(inhalt.get("total") or len(treffer)), bool(inhalt.get("has_more"))


def lies_suche(inhalt: dict, gerichte: dict[str, str] | None = None) -> tuple[list[dict], int]:
    """Ergebnis von ``search_cases``. Die Treffer nennen das Gericht nur als Kürzel (``OLGMUEN``); bekannte
    Kürzel werden über ``gerichte`` (Kürzel → Kurzname) aufgelöst, sonst steht die Stufe mit dem Kürzel da."""
    gerichte = gerichte or {}
    treffer = []
    for e in inhalt.get("results") or []:
        if not e.get("id"):
            continue
        code = e.get("court") or ""
        name = gerichte.get(code) or _BUND_KUERZEL.get(code)
        if not name:
            stufe = _STUFE.get(e.get("court_level_of_appeal") or "", e.get("court_level_of_appeal") or "Gericht")
            name = f"{stufe} ({code})" if code else stufe
        treffer.append(_treffer(e, name, None))
    return treffer, int(inhalt.get("total") or len(treffer))


_BUND_KUERZEL = {k: k for k in ("BGH", "BVerfG", "BVerwG", "BFH", "BAG", "BSG", "BPatG")}


def suche_aktenzeichen(aktenzeichen: str, gericht_slug: str = "", von: str | None = None, bis: str | None = None,
                       versatz: int = 0, limit: int = SEITENGROESSE) -> tuple[list[dict], int, bool]:
    """Entscheidungen mit genau diesem Aktenzeichen (``filter_cases``), neueste zuerst."""
    return lies_liste(rufe_json("filter_cases", {
        "file_number": " ".join((aktenzeichen or "").split()), "court_slug": gericht_slug,
        "date_after": von or "", "date_before": bis or "", "limit": limit, "offset": versatz or 0}))


def suche_volltext(text: str = "", gericht_code: str = "", norm: tuple[str, str] | None = None,
                   von: str | None = None, bis: str | None = None, sortierung: str = "relevance",
                   limit: int = SEITENGROESSE, gerichte: dict[str, str] | None = None) -> tuple[list[dict], int]:
    """Volltextsuche (``search_cases``, Lucene-Syntax); ``norm`` wie von ``norm_lesen``."""
    if sortierung not in SORTIERUNGEN:
        raise ValueError(f"Unbekannte Sortierung: {sortierung!r}")
    buch, abschnitt = norm or ("", "")
    return lies_suche(rufe_json("search_cases", {
        "query": (text or "").strip() or "*", "court_code": gericht_code, "start_date": von or "",
        "end_date": bis or "", "cited_law_book": buch, "cited_law_section": abschnitt, "sort": sortierung,
        "limit": limit}), gerichte)


def kontingent(oeffnen: Callable[..., object] | None = None) -> dict:
    """Angemeldet oder nicht, Stufe und verbleibende Anfragen (``whoami``; zählt selbst als Anfrage)."""
    inhalt = rufe_json("whoami", oeffnen=oeffnen)
    r = inhalt.get("rate_limit") or {}
    return {"angemeldet": bool(inhalt.get("authenticated")), "stufe": r.get("tier"), "grenze": r.get("limit"),
            "fenster_sekunden": r.get("window_seconds"), "genutzt": r.get("used"), "frei": r.get("remaining"),
            "warten_sekunden": r.get("retry_after_seconds")}


# --- Volltext --------------------------------------------------------------------------------------


def _pruefe_doknr(doknr: str) -> int:
    if not re.fullmatch(r"\d{1,9}", str(doknr or "")):
        raise ValueError(f"Ungültige Nummer einer Entscheidung bei Open Legal Data: {doknr!r}")
    return int(doknr)


def lade(doknr: str, timeout: float = TIMEOUT) -> bytes:
    """Die Antwort von ``get_case`` (JSON mit Kopfdaten und dem ganzen Text), so wie sie kam."""
    text = rufe("get_case", {"case_id": _pruefe_doknr(doknr)}, timeout=timeout)
    lies_inhalt(text)  # Fehlermeldungen des Servers nicht archivieren
    return text.encode("utf-8")


# Überschriften im Klartext (je eine eigene Zeile) und die Teilnamen von rechtsprechung-im-internet.de.
TEILE = {"leitsatz": "leitsatz", "leitsätze": "leitsatz", "orientierungssatz": "sonstosatz",
         "orientierungssätze": "sonstosatz", "tenor": "tenor", "tatbestand": "tatbestand",
         "entscheidungsgründe": "entscheidungsgruende", "gründe": "gruende", "abweichende meinung": "abwmeinung"}
# Reste der Webseite im Text, die nicht zur Entscheidung gehören.
_ABFALL = {"diese entscheidung zitiert", "diese entscheidung wird zitiert", "zitiervorschlag"}
# Gliederungsmarken auf eigener Zeile: „I.“, „A.“, „2.“, „a)“, „aa)“, „(1)“.
_GLIEDERUNG = re.compile(r"(?:[IVXLC]+|[A-Z]|\d{1,2})\.|[a-z]{1,3}\)|\(\d{1,2}\)|\([a-z]{1,3}\)")
_RANDNUMMER = re.compile(r"(\d{1,4})(?:\s+(\S.*))?")


@dataclass
class _Stand:
    rn: int = 0
    offen: Absatz | None = None


def _ist_randnummer(nr: int, rest: str, letzte: int) -> bool:
    """Randnummern laufen fortlaufend; Zahlen in Tabellen („100“, „40 - 8,33 % -“) springen und gelten nicht.
    Eine Lücke (fehlende Randnummern) wird nur hingenommen, wenn danach ein Satz beginnt."""
    if nr <= letzte or rest.startswith(("%", "€", "-", ",", ".")):
        return False
    if nr <= letzte + 2:
        return True
    return nr <= letzte + 50 and len(rest) >= 40 and (rest[0].isupper() or rest[0] in "„\"(")


def _absaetze(zeilen: list[str], teil_anfang: str | None) -> tuple[list[Absatz], list[str]]:
    absaetze: list[Absatz] = []
    vorweg: list[str] = []
    teil = teil_anfang
    s = _Stand()
    for roh in zeilen:
        z = " ".join(roh.split())
        if not z or z.casefold() in _ABFALL:
            continue
        schluessel = z.rstrip(":").casefold()
        if schluessel in TEILE and len(z) < 30:
            teil, s.offen = TEILE[schluessel], None
            continue
        if teil is None:
            vorweg.append(z)
            continue
        m = _RANDNUMMER.fullmatch(z)
        if m and _ist_randnummer(int(m[1]), m[2] or "", s.rn):
            s.rn = int(m[1])
            s.offen = Absatz(teil, s.rn, m[2] or "")
            absaetze.append(s.offen)
            continue
        if _GLIEDERUNG.fullmatch(z):
            absaetze.append(Absatz(teil, None, z))
            s.offen = None
            continue
        if s.offen is not None:  # Fortsetzung des Absatzes mit Randnummer (Aufzählung, Tabelle, Antrag)
            s.offen.text = f"{s.offen.text}\n{z}" if s.offen.text else z
            continue
        absaetze.append(Absatz(teil, None, z))
    # Unterschriften der Richter hinter der letzten Randnummer gehören nicht zu ihr.
    if absaetze and (letzter := absaetze[-1]).rn is not None and "\n" in letzter.text:
        zeilen_rn = letzter.text.split("\n")
        ende = len(zeilen_rn)
        while ende > 1 and len(zeilen_rn[ende - 1]) < 40 and not zeilen_rn[ende - 1].endswith((".", ":", ";", ",")):
            ende -= 1
        if ende < len(zeilen_rn):
            letzter.text = "\n".join(zeilen_rn[:ende])
            absaetze.append(Absatz(letzter.teil, None, "\n".join(zeilen_rn[ende:])))
    return absaetze, vorweg


def lies(daten: bytes, entscheidung: dict | None = None) -> Volltext:
    """Liest die Antwort von ``get_case``. Randnummern stehen bei vielen, aber nicht allen Entscheidungen im Text
    (bei bayerischen Entscheidungen fehlen sie meist); dann gibt es nur Absätze ohne Randnummer."""
    try:
        e = json.loads(daten.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as fehler:
        raise ValueError(f"Die Entscheidung von Open Legal Data ist kein lesbares JSON ({fehler}).") from fehler
    if not isinstance(e, dict) or not isinstance(e.get("content"), str) or not e.get("id"):
        raise ValueError("Die Datei ist keine Entscheidung von Open Legal Data (Feld „content“ fehlt).")
    zeilen = e["content"].split("\n")
    absaetze, vorweg = _absaetze(zeilen, None)
    if not absaetze:  # ohne Überschriften: alles als Gründe
        absaetze, vorweg = _absaetze(zeilen, "gruende")
    titel = None
    if vorweg and len(vorweg[0]) < 200:
        titel = vorweg.pop(0)
    absaetze = [Absatz("sonstlt", None, z) for z in vorweg] + absaetze
    if not absaetze:
        raise ValueError("In der Entscheidung von Open Legal Data wurde kein Text gefunden.")
    gericht = e.get("court") or {}
    name = gericht.get("name") if isinstance(gericht, dict) else str(gericht)
    return Volltext(
        doknr=str(e["id"]),
        gericht=kurzname(name or (entscheidung or {}).get("gericht") or ""),
        spruchkoerper=None,
        datum=_iso(e.get("date")),
        aktenzeichen=(e.get("file_number") or "").strip(),
        doktyp=e.get("type") or None,
        normen=None,
        vorinstanz=[],
        titel=titel,
        absaetze=absaetze,
    )

