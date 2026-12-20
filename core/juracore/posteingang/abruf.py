"""Überwachte Ordner und das E-Mail-Programm nach neuen Eingängen durchsehen.

Ordner werden nur gelesen. Eine Datei gilt als neu, wenn ihre Prüfsumme im Posteingang noch nicht vorkommt; so
erscheint dieselbe Datei nicht zweimal, auch wenn sie in einem zweiten Ordner liegt. Dateien, die gerade erst
geschrieben werden (Scanner, Speichern aus beA), wartet der Abruf ab: Erst wenn sich eine Datei eine Weile nicht
mehr ändert, wird sie aufgenommen.

Beim E-Mail-Programm holt der Abruf die neuesten Nachrichten des gewählten Ordners und nimmt die auf, die seit dem
Einschalten der Überwachung eingegangen sind; ältere holt man wie bisher mit „+ E-Mail“ in der Akte.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ..dokumente import akte, lesen
from ..mailanbindung import anbindung, mcp
from . import speicher

RUHEZEIT = 20  # Sekunden ohne Änderung, bevor eine Datei aus einem Ordner aufgenommen wird
_TEMPORAER = (".tmp", ".part", ".crdownload", ".partial", ".download")


def _versteckt(p: Path) -> bool:
    return p.name.startswith((".", "~$", "~")) or p.name.lower() in ("thumbs.db", "desktop.ini")


def _dateien(ordner: Path, unterordner: bool) -> list[Path]:
    if not ordner.is_dir():
        raise FileNotFoundError(f"Ordner nicht gefunden: {ordner}")
    if not unterordner:
        kandidaten = [p for p in ordner.iterdir() if p.is_file()]
    else:
        kandidaten = []
        for wurzel, verzeichnisse, namen in os.walk(ordner):
            verzeichnisse[:] = [v for v in verzeichnisse if v != speicher.ERLEDIGT_ORDNER and not v.startswith(".")]
            kandidaten += [Path(wurzel) / n for n in namen]
    aus = []
    for p in sorted(kandidaten):
        if _versteckt(p) or p.suffix.lower() in _TEMPORAER:
            continue
        try:
            lesen.format_von(p)
        except ValueError:
            continue
        aus.append(p)
    return aus


def _pruefsumme(con: sqlite3.Connection, p: Path, st: os.stat_result) -> str:
    z = con.execute("SELECT groesse, geaendert, sha256 FROM posteingang_gesehen WHERE pfad = ?", (str(p),)).fetchone()
    if z and z["groesse"] == st.st_size and z["geaendert"] == st.st_mtime:
        return z["sha256"]
    sha = akte._sha256(p)
    with con:
        con.execute("INSERT INTO posteingang_gesehen (pfad, groesse, geaendert, sha256) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(pfad) DO UPDATE SET groesse = excluded.groesse, geaendert = excluded.geaendert, "
                    "sha256 = excluded.sha256", (str(p), st.st_size, st.st_mtime, sha))
    return sha


def ordner_abrufen(con: sqlite3.Connection, ablage: Path, ordner: list[dict], jetzt: float | None = None,
                   melde: Callable[..., None] = lambda *a, **k: None, pruefe: Callable[[], None] = lambda: None,
                   ocr: Any = True) -> dict:
    """Nimmt neue Dateien aus den überwachten Ordnern auf; liefert neue Einträge, Wartende und Fehler je Ordner."""
    jetzt = time.time() if jetzt is None else jetzt
    neu: list[int] = []
    wartet = 0
    fehler: list[dict] = []
    for o in ordner:
        pruefe()
        try:
            dateien = _dateien(Path(o["pfad"]), bool(o.get("unterordner")))
        except OSError as f:
            fehler.append({"quelle": o.get("name") or o["pfad"], "text": str(f)})
            continue
        for i, p in enumerate(dateien, 1):
            pruefe()
            try:
                st = p.stat()
                if st.st_size == 0 or jetzt - st.st_mtime < RUHEZEIT:
                    wartet += 1
                    continue
                sha = _pruefsumme(con, p, st)
                schluessel = f"datei:{sha}"
                if speicher.bekannt(con, schluessel):
                    continue
                melde(f"Lese {p.name} ({o.get('name')}) …", i - 1, len(dateien))
                geaendert = datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="minutes")
                eintrag_id = speicher.aufnehmen(con, ablage, "ordner", schluessel, p.name, [(p, "datei")],
                                                herkunft=o.get("name") or "", pfad=str(p), datum=geaendert, ocr=ocr)
                if eintrag_id:
                    neu.append(eintrag_id)
            except (OSError, ValueError) as f:
                fehler.append({"quelle": f"{o.get('name')}: {p.name}", "text": str(f)})
    return {"neu": neu, "wartet": wartet, "fehler": fehler}


def _nach(datum: str | None, seit: str | None) -> bool:
    if not seit:
        return True
    if not datum:
        return False
    if len(datum) == 10:  # nur der Tag bekannt: am Tag des Einschaltens zählt die Nachricht mit
        return datum >= seit[:10]
    try:
        a, b = datetime.fromisoformat(datum), datetime.fromisoformat(seit)
        if (a.tzinfo is None) != (b.tzinfo is None):
            a, b = a.replace(tzinfo=None), b.replace(tzinfo=None)
        return a >= b
    except ValueError:
        return datum >= seit


def email_abrufen(con: sqlite3.Connection, ablage: Path, mail_datei: Path, einstellung: dict,
                  fabrik: Callable[..., mcp.Sitzung] = anbindung.verbinden,
                  melde: Callable[..., None] = lambda *a, **k: None, pruefe: Callable[[], None] = lambda: None,
                  ocr: Any = True) -> dict:
    """Nimmt neue E-Mails des gewählten Ordners samt lesbarer Anhänge auf."""
    wahl = einstellung.get("ordner") or {"art": anbindung.POSTEINGANG}
    treffer = anbindung.eingang(mail_datei, wahl, int(einstellung.get("anzahl") or 30), fabrik)
    herkunft = wahl.get("name") if wahl.get("art") == anbindung.ORDNER else "Posteingang"
    neue = [t for t in treffer if t["kennung"] and _nach(t["datum"], einstellung.get("seit"))
            and not speicher.bekannt(con, f"mail:{t['kennung']}")]
    ohne_datum = sum(1 for t in treffer if not t["datum"])
    ergebnis: dict = {"neu": [], "fehler": [], "gesehen": len(treffer), "ohne_datum": ohne_datum,
                      "neueste": max((t["datum"] for t in treffer if t["datum"]), default=None)}
    if not neue:
        return ergebnis
    s, e = anbindung.sitzung(mail_datei, fabrik)
    with tempfile.TemporaryDirectory(prefix="advordo-posteingang-") as tmp, s:
        for i, t in enumerate(reversed(neue), 1):  # älteste zuerst, damit die Reihenfolge der Eingänge stimmt
            pruefe()
            melde(f"E-Mail {i} von {len(neue)}: {t['betreff']} …", i - 1, len(neue))
            ordner = Path(tmp) / f"m{i}"
            ordner.mkdir()
            try:
                datei, felder, anhaenge = anbindung.nachricht_in_datei(s, e, t["roh"], ordner)
                k = anbindung.kopf(felder)
                dateien: list[tuple[Path, str]] = [(datei, "nachricht")]
                uebersprungen = []
                for a in anhaenge:
                    pruefe()
                    weg, grund = anbindung.anhang_datei(s, e, felder, a, ordner, k["datum"] or "")
                    if weg is None:
                        uebersprungen.append({"name": anbindung.anhang_name(a), "grund": grund})
                    else:
                        dateien.append((weg, "anhang"))
                eintrag_id = speicher.aufnehmen(
                    con, ablage, "email", f"mail:{t['kennung']}", k["betreff"], dateien, herkunft=herkunft or "",
                    datum=k["datum"], absender=k["von"] or None,
                    daten={"an": k["an"], "uebersprungen": uebersprungen}, ocr=ocr)
                if eintrag_id:
                    ergebnis["neu"].append(eintrag_id)
            except (mcp.McpFehler, ValueError, OSError, LookupError) as f:
                ergebnis["fehler"].append({"quelle": f"E-Mail „{t['betreff']}“", "text": str(f)})
    return ergebnis


def abrufen(con: sqlite3.Connection, ablage: Path, mail_datei: Path,
            fabrik: Callable[..., mcp.Sitzung] = anbindung.verbinden,
            melde: Callable[..., None] = lambda *a, **k: None, pruefe: Callable[[], None] = lambda: None,
            ocr: Any = True, jetzt: float | None = None) -> dict:
    """Ein Abruf über alle Quellen. Fehler einer Quelle halten die anderen nicht auf."""
    e = speicher.einstellungen(con)
    r = ordner_abrufen(con, ablage, e["ordner"], jetzt, melde, pruefe, ocr)
    neu, fehler = list(r["neu"]), list(r["fehler"])
    email = None
    if e["email"].get("aktiv"):
        try:
            m = email_abrufen(con, ablage, mail_datei, e["email"], fabrik, melde, pruefe, ocr)
            neu += m["neu"]
            fehler += m["fehler"]
            email = {"gesehen": m["gesehen"], "ohne_datum": m["ohne_datum"], "neueste": m["neueste"],
                     "seit": e["email"].get("seit")}
        except (mcp.McpFehler, ValueError, OSError) as f:
            fehler.append({"quelle": "E-Mail", "text": str(f)})
    return {"neu": len(neu), "wartet": r["wartet"], "fehler": fehler, "email": email, "zahlen": speicher.zahlen(con),
            "stand": datetime.now().astimezone().isoformat(timespec="seconds")}


def nach_zuordnung(con: sqlite3.Connection, eintrag_id: int) -> str | None:
    """Verschiebt die Datei eines zugeordneten Ordner-Eingangs in den Unterordner „advOrdo übernommen“, wenn das
    für ihren Ordner eingestellt ist. Liefert den neuen Ort oder ``None``."""
    z = con.execute("SELECT quelle, pfad, herkunft FROM posteingang WHERE id = ?", (eintrag_id,)).fetchone()
    if z is None or z["quelle"] != "ordner" or not z["pfad"]:
        return None
    quelle = Path(z["pfad"])
    ordner = next((o for o in speicher.einstellungen(con)["ordner"]
                   if quelle.parent == Path(o["pfad"]) or Path(o["pfad"]) in quelle.parents), None)
    if ordner is None or ordner.get("nach_zuordnung") != "verschieben" or not quelle.is_file():
        return None
    ziel_ordner = Path(ordner["pfad"]) / speicher.ERLEDIGT_ORDNER
    ziel_ordner.mkdir(exist_ok=True)
    ziel = ziel_ordner / quelle.name
    n = 2
    while ziel.exists():
        ziel = ziel_ordner / f"{quelle.stem} ({n}){quelle.suffix}"
        n += 1
    shutil.move(str(quelle), ziel)
    return str(ziel)
