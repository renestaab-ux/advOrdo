"""Einträge des Posteingangs, ihre Dateien und die Einstellungen; Zuordnen und Ablehnen.

Ein Eintrag ist ein Eingang: eine Datei aus einem überwachten Ordner oder eine E-Mail samt Anhängen. Jede Datei
wird beim Eingang unverändert in den Ordner ``posteingang`` der Arbeitsumgebung kopiert (Name = SHA-256) und
einmal gelesen (mit Texterkennung); beim Zuordnen geht genau diese Fassung in die Akte. Ein abgelehnter Eintrag
bleibt mit Grund stehen, damit dieselbe Datei oder E-Mail nicht wieder auftaucht; er lässt sich zurückholen.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..dokumente import akte, lesen
from ..dokumente.modell import Abschnitt, Dokument, Seite

SCHEMA = """
CREATE TABLE IF NOT EXISTS posteingang (
    id          INTEGER PRIMARY KEY,
    quelle      TEXT NOT NULL CHECK (quelle IN ('ordner', 'email')),
    schluessel  TEXT NOT NULL UNIQUE,       -- 'datei:<sha256>' bzw. 'mail:<Kennung>'; nie doppelt aufnehmen
    titel       TEXT NOT NULL,              -- Dateiname bzw. Betreff
    absender    TEXT,                       -- nur E-Mail
    herkunft    TEXT,                       -- Name des überwachten Ordners bzw. des E-Mail-Ordners
    pfad        TEXT,                       -- Ordner: Datei am ursprünglichen Ort
    datum       TEXT,                       -- Datei geändert bzw. E-Mail empfangen
    eingang_am  TEXT NOT NULL,
    zustand     TEXT NOT NULL DEFAULT 'neu' CHECK (zustand IN ('neu', 'zugeordnet', 'abgelehnt')),
    akte_id     INTEGER REFERENCES akte(id) ON DELETE SET NULL,
    erledigt_am TEXT,
    grund       TEXT,                       -- Grund der Ablehnung
    daten       TEXT                        -- JSON: Empfänger, übersprungene Anhänge, Hinweise
);
CREATE INDEX IF NOT EXISTS posteingang_zustand ON posteingang (zustand, eingang_am);

CREATE TABLE IF NOT EXISTS posteingang_datei (
    id          INTEGER PRIMARY KEY,
    eintrag_id  INTEGER NOT NULL REFERENCES posteingang(id) ON DELETE CASCADE,
    nr          INTEGER NOT NULL,           -- 1 = Hauptdokument (Datei bzw. E-Mail), danach Anhänge
    rolle       TEXT NOT NULL CHECK (rolle IN ('datei', 'nachricht', 'anhang')),
    dateiname   TEXT NOT NULL,
    format      TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    ablage      TEXT NOT NULL,              -- unveränderte Kopie im Ordner „posteingang“ der Umgebung
    groesse     INTEGER NOT NULL,
    inhalt      TEXT,                       -- JSON des gelesenen Dokuments (Seiten, Abschnitte)
    lesart      TEXT,
    dokument_id INTEGER,                    -- nach dem Zuordnen: das Dokument in der Akte
    UNIQUE (eintrag_id, nr)
);

-- Schon gesehene Dateien der überwachten Ordner (Pfad, Größe, Änderungszeit → Prüfsumme), damit nicht bei jedem
-- Abruf jede Datei neu gelesen wird.
CREATE TABLE IF NOT EXISTS posteingang_gesehen (
    pfad      TEXT PRIMARY KEY,
    groesse   INTEGER NOT NULL,
    geaendert REAL NOT NULL,
    sha256    TEXT NOT NULL
);
"""

ZUSTAENDE = ("neu", "zugeordnet", "abgelehnt")
EINSTELLUNG = "posteingang"
VORGABEN: dict[str, Any] = {
    "ordner": [],  # [{"pfad", "name", "unterordner": bool, "nach_zuordnung": "liegen" | "verschieben"}]
    "email": {"aktiv": False, "ordner": {"art": "posteingang", "id": "", "name": ""}, "seit": None, "anzahl": 30},
    "intervall": 5,  # Minuten zwischen zwei Abrufen, solange advOrdo läuft; 0 = nur von Hand
}
NACH_ZUORDNUNG = ("liegen", "verschieben")
ERLEDIGT_ORDNER = "advOrdo übernommen"  # Unterordner für zugeordnete Dateien, wenn „verschieben“ gewählt ist
HERKUNFT_ORDNER = "Posteingang"


def einrichten(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)


def _jetzt() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- Einstellungen -----------------------------------------------------------------------------------


def einstellungen(con: sqlite3.Connection) -> dict:
    werte = json.loads(json.dumps(VORGABEN))
    z = con.execute("SELECT wert FROM akten_einstellung WHERE schluessel = ?", (EINSTELLUNG,)).fetchone()
    if z:
        try:
            gespeichert = json.loads(z["wert"])
        except ValueError:
            gespeichert = {}
        if isinstance(gespeichert, dict):
            for k in VORGABEN:
                if k in gespeichert:
                    werte[k] = gespeichert[k]
            werte["email"] = json.loads(json.dumps(VORGABEN["email"])) | (
                gespeichert.get("email") if isinstance(gespeichert.get("email"), dict) else {})
    return werte


def _ordner_pruefen(eintraege: list) -> list[dict]:
    aus: list[dict] = []
    for o in eintraege:
        if not isinstance(o, dict) or not str(o.get("pfad") or "").strip():
            continue
        pfad = str(Path(str(o["pfad"]).strip()))
        if any(Path(x["pfad"]) == Path(pfad) for x in aus):
            continue
        nach = o.get("nach_zuordnung") or "liegen"
        if nach not in NACH_ZUORDNUNG:
            raise ValueError(f"Unbekannte Einstellung: {nach}")
        aus.append({"pfad": pfad, "name": " ".join(str(o.get("name") or Path(pfad).name).split())[:60] or "Ordner",
                    "unterordner": bool(o.get("unterordner")), "nach_zuordnung": nach})
    return aus


def einstellungen_setzen(con: sqlite3.Connection, ordner: list | None = None, email: dict | None = None,
                         intervall: int | None = None) -> dict:
    werte = einstellungen(con)
    if ordner is not None:
        werte["ordner"] = _ordner_pruefen(ordner)
    if email is not None:
        neu = werte["email"] | {k: v for k, v in email.items() if k in VORGABEN["email"]}
        wahl = neu.get("ordner") if isinstance(neu.get("ordner"), dict) else {}
        art = wahl.get("art") or "posteingang"
        if art not in ("posteingang", "ordner"):
            raise ValueError("Unbekannter E-Mail-Ordner.")
        if art == "ordner" and not (str(wahl.get("id") or "").strip() or str(wahl.get("name") or "").strip()):
            raise ValueError("Bitte den E-Mail-Ordner wählen oder seinen Namen eintragen.")
        neu["ordner"] = {"art": art, "id": str(wahl.get("id") or "").strip(),
                         "name": str(wahl.get("name") or "").strip()}
        neu["aktiv"] = bool(neu.get("aktiv"))
        neu["anzahl"] = max(5, min(200, int(neu.get("anzahl") or 30)))
        # Beim Einschalten zählt der Posteingang ab jetzt; ältere E-Mails holt „+ E-Mail“ in der Akte.
        if neu["aktiv"] and not werte["email"].get("aktiv") and not email.get("seit"):
            neu["seit"] = datetime.now().astimezone().isoformat(timespec="minutes")
        werte["email"] = neu
    if intervall is not None:
        werte["intervall"] = max(0, min(240, int(intervall)))
    with con:
        con.execute("INSERT INTO akten_einstellung (schluessel, wert) VALUES (?, ?) "
                    "ON CONFLICT(schluessel) DO UPDATE SET wert = excluded.wert",
                    (EINSTELLUNG, json.dumps(werte, ensure_ascii=False)))
    return werte


# --- Inhalt speichern und lesen ----------------------------------------------------------------------


def dokument_als_json(dok: Dokument) -> str:
    return json.dumps(asdict(dok), ensure_ascii=False)


def dokument_aus_json(text: str) -> Dokument:
    d = json.loads(text)
    return Dokument(
        format=d["format"],
        seiten=[Seite(**s) for s in d["seiten"]],
        abschnitte=[Abschnitt(**(a | {"seitenwechsel": [tuple(x) for x in a.get("seitenwechsel") or []]}))
                    for a in d["abschnitte"]],
        hinweise=d.get("hinweise") or [],
        umbruch_seiten=d.get("umbruch_seiten"),
    )


def abschnitte(datei: sqlite3.Row | dict) -> list[dict]:
    """Abschnitte einer Datei wie in der Akte: [{"nr", "seite", "text"}]."""
    if not datei["inhalt"]:
        return []
    return [{"nr": a["nr"], "seite": a.get("seite"), "text": a["text"]}
            for a in json.loads(datei["inhalt"])["abschnitte"]]


def bekannt(con: sqlite3.Connection, schluessel: str) -> bool:
    return con.execute("SELECT 1 FROM posteingang WHERE schluessel = ?", (schluessel,)).fetchone() is not None


def aufnehmen(con: sqlite3.Connection, ablage: Path, quelle: str, schluessel: str, titel: str,
              dateien: list[tuple[Path, str]], herkunft: str = "", pfad: str | None = None, datum: str | None = None,
              absender: str | None = None, daten: dict | None = None, ocr: Any = True) -> int | None:
    """Nimmt einen Eingang auf: ``dateien`` = [(Datei, Rolle)], die erste ist das Hauptdokument.

    Jede Datei wird unverändert nach ``ablage`` kopiert und gelesen. Liefert die Nummer des Eintrags, ``None``
    wenn der Eingang schon bekannt ist."""
    if bekannt(con, schluessel):
        return None
    ablage = Path(ablage)
    ablage.mkdir(parents=True, exist_ok=True)
    gelesen: list[tuple] = []
    hinweise: list[str] = list((daten or {}).get("hinweise") or [])
    for nr, (datei, rolle) in enumerate(dateien, 1):
        fmt = lesen.format_von(datei)
        sha = akte._sha256(datei)
        kopie = ablage / f"{sha}{datei.suffix.lower()}"
        if not kopie.exists():
            shutil.copyfile(datei, kopie)
        try:
            dok = lesen.lies(kopie, ocr)
            inhalt, lesart = dokument_als_json(dok), dok.lesart
            hinweise += [f"{datei.name}: {h}" for h in dok.hinweise]
        except (OSError, ValueError, RuntimeError) as fehler:
            inhalt, lesart = None, None
            hinweise.append(f"{datei.name} ließ sich nicht lesen: {fehler}")
        gelesen.append((nr, rolle, datei.name, fmt, sha, str(kopie), kopie.stat().st_size, inhalt, lesart))
    zusatz = dict(daten or {}) | {"hinweise": hinweise}
    with con:
        eintrag_id = con.execute(
            """INSERT INTO posteingang (quelle, schluessel, titel, absender, herkunft, pfad, datum, eingang_am, daten)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (quelle, schluessel, titel, absender, herkunft, pfad, datum, _jetzt(),
             json.dumps(zusatz, ensure_ascii=False))).lastrowid
        con.executemany(
            """INSERT INTO posteingang_datei (eintrag_id, nr, rolle, dateiname, format, sha256, ablage, groesse,
                                              inhalt, lesart) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(eintrag_id, *g) for g in gelesen])
    return eintrag_id


def _eintrag_zeile(con: sqlite3.Connection, z: sqlite3.Row, mit_text: bool = False) -> dict:
    e = dict(z)
    e["daten"] = json.loads(e["daten"] or "{}")
    dateien = []
    for d in con.execute("SELECT * FROM posteingang_datei WHERE eintrag_id = ? ORDER BY nr", (z["id"],)):
        eintrag = {k: d[k] for k in ("id", "nr", "rolle", "dateiname", "format", "groesse", "lesart", "dokument_id")}
        if mit_text:
            eintrag["abschnitte"] = abschnitte(d)
            dok = json.loads(d["inhalt"]) if d["inhalt"] else None
            eintrag["seiten"] = max((s["nr"] or 0 for s in dok["seiten"]), default=0) if dok else 0
        dateien.append(eintrag)
    e["dateien"] = dateien
    if e["akte_id"] is not None:
        a = con.execute("SELECT name, aktenzeichen FROM akte WHERE id = ?", (e["akte_id"],)).fetchone()
        e["akte"] = dict(a) if a else None
    return e


def liste(con: sqlite3.Connection, zustand: str = "neu", limit: int = 200) -> list[dict]:
    if zustand not in ZUSTAENDE:
        raise ValueError(f"Unbekannter Zustand: {zustand}")
    ordnung = "COALESCE(datum, eingang_am) DESC, id DESC" if zustand == "neu" else "erledigt_am DESC, id DESC"
    return [_eintrag_zeile(con, z) for z in con.execute(
        f"SELECT * FROM posteingang WHERE zustand = ? ORDER BY {ordnung} LIMIT ?", (zustand, int(limit)))]


def zahlen(con: sqlite3.Connection) -> dict:
    return {z: con.execute("SELECT COUNT(*) FROM posteingang WHERE zustand = ?", (z,)).fetchone()[0]
            for z in ZUSTAENDE}


def eintrag(con: sqlite3.Connection, eintrag_id: int) -> dict:
    z = con.execute("SELECT * FROM posteingang WHERE id = ?", (eintrag_id,)).fetchone()
    if z is None:
        raise LookupError(f"Eintrag {eintrag_id} gibt es im Posteingang nicht.")
    return _eintrag_zeile(con, z, mit_text=True)


def datei(con: sqlite3.Connection, datei_id: int) -> sqlite3.Row:
    d = con.execute("SELECT * FROM posteingang_datei WHERE id = ?", (datei_id,)).fetchone()
    if d is None:
        raise LookupError(f"Datei {datei_id} gibt es im Posteingang nicht.")
    return d


def ansichtskopie(con: sqlite3.Connection, datei_id: int, ordner: Path) -> Path:
    """Schreibgeschützte Kopie zum Ansehen in einem anderen Programm; die abgelegte Datei bleibt unberührt."""
    d = datei(con, datei_id)
    ziel = Path(ordner) / f"posteingang-{d['id']}" / d["dateiname"]
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if ziel.exists():
        ziel.chmod(0o644)
    shutil.copyfile(d["ablage"], ziel)
    ziel.chmod(0o444)
    return ziel


# --- Zuordnen und Ablehnen ---------------------------------------------------------------------------


def _offen(con: sqlite3.Connection, eintrag_id: int) -> sqlite3.Row:
    z = con.execute("SELECT * FROM posteingang WHERE id = ?", (eintrag_id,)).fetchone()
    if z is None:
        raise LookupError(f"Eintrag {eintrag_id} gibt es im Posteingang nicht.")
    if z["zustand"] != "neu":
        raise ValueError("Dieser Eingang ist schon erledigt.")
    return z


def herkunft_fuer(z: sqlite3.Row, rolle: str) -> str:
    """Ordner in der Akte: „E-Mail“ bzw. „E-Mail/Anhänge“ wie bei „+ E-Mail“, sonst „Posteingang/<Ordner>“."""
    if z["quelle"] == "email":
        return "E-Mail/Anhänge" if rolle == "anhang" else "E-Mail"
    return f"{HERKUNFT_ORDNER}/{z['herkunft']}" if z["herkunft"] else HERKUNFT_ORDNER


def zuordnen(con: sqlite3.Connection, wissen: sqlite3.Connection, eintrag_id: int, akte_id: int, ablage: Path,
             dateien: list[int] | None = None) -> dict:
    """Übernimmt die Dateien des Eintrags in die Akte (ohne erneutes Lesen) und vermerkt den Eintrag als erledigt.

    ``dateien``: Nummern (``nr``) der zu übernehmenden Dateien; ohne Angabe alle. Liefert je Datei die
    Dokumentnummer in der Akte."""
    z = _offen(con, eintrag_id)
    zeilen = con.execute("SELECT * FROM posteingang_datei WHERE eintrag_id = ? ORDER BY nr", (eintrag_id,)).fetchall()
    gewaehlt = [d for d in zeilen if dateien is None or d["nr"] in set(dateien)]
    if not gewaehlt:
        raise ValueError("Bitte mindestens eine Datei wählen.")
    ergebnis = []
    for d in gewaehlt:
        # Unter dem ursprünglichen Namen einlesen, damit die Akte ihn zeigt; Inhalt und Prüfsumme sind gleich.
        with _unter_namen(Path(d["ablage"]), d["dateiname"]) as weg:
            gelesen = dokument_aus_json(d["inhalt"]) if d["inhalt"] else None
            r = akte.importiere(con, wissen, akte_id, weg, ablage, herkunft=herkunft_fuer(z, d["rolle"]),
                                gelesen=gelesen)
        with con:
            con.execute("UPDATE posteingang_datei SET dokument_id = ? WHERE id = ?", (r["dokument_id"], d["id"]))
        ergebnis.append({"nr": d["nr"], "dateiname": d["dateiname"], "dokument_id": r["dokument_id"],
                         "neu": r["neu"]})
    with con:
        con.execute("UPDATE posteingang SET zustand = 'zugeordnet', akte_id = ?, erledigt_am = ? WHERE id = ?",
                    (akte_id, _jetzt(), eintrag_id))
    return {"eintrag_id": eintrag_id, "akte_id": akte_id, "dokumente": ergebnis}


class _unter_namen:
    """Die abgelegte Kopie vorübergehend unter ihrem ursprünglichen Dateinamen bereitstellen."""

    def __init__(self, quelle: Path, name: str):
        self._tmp = tempfile.TemporaryDirectory(prefix="advordo-posteingang-")
        self.weg = Path(self._tmp.name) / (Path(name).name or quelle.name)
        shutil.copyfile(quelle, self.weg)

    def __enter__(self) -> Path:
        return self.weg

    def __exit__(self, *a: object) -> None:
        self._tmp.cleanup()


def ablehnen(con: sqlite3.Connection, eintrag_id: int, grund: str = "") -> dict:
    _offen(con, eintrag_id)
    with con:
        con.execute("UPDATE posteingang SET zustand = 'abgelehnt', erledigt_am = ?, grund = ? WHERE id = ?",
                    (_jetzt(), " ".join(grund.split()) or None, eintrag_id))
    return zahlen(con)


def zuruecknehmen(con: sqlite3.Connection, eintrag_id: int) -> dict:
    """Holt einen abgelehnten Eintrag zurück in den Posteingang (ein zugeordneter bleibt in der Akte)."""
    z = con.execute("SELECT zustand FROM posteingang WHERE id = ?", (eintrag_id,)).fetchone()
    if z is None:
        raise LookupError(f"Eintrag {eintrag_id} gibt es im Posteingang nicht.")
    if z["zustand"] != "abgelehnt":
        raise ValueError("Nur abgelehnte Eingänge lassen sich zurückholen.")
    with con:
        con.execute("UPDATE posteingang SET zustand = 'neu', erledigt_am = NULL, grund = NULL WHERE id = ?",
                    (eintrag_id,))
    return zahlen(con)
