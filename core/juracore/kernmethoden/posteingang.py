"""Methoden des Kerns für den Posteingang (Startseite, Kontrollfenster, Einstellungen → Posteingang)."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import hintergrund, netzprotokoll, programme
from ..aktenverwaltung import kalender, verfahren
from ..dokumente import metadaten
from ..mailanbindung import anbindung
from ..posteingang import abruf, speicher, vorschlaege

if TYPE_CHECKING:
    from ..rpc import Kern


def methoden(k: Kern) -> dict[str, Callable[..., Any]]:
    def ablage() -> Path:
        return k.ablage.parent / "posteingang"

    def abrufen() -> dict:
        with netzprotokoll.anlass("Posteingang abrufen"):
            return abruf.abrufen(k.akten, ablage(), k.mail_datei, k.mail_fabrik, melde=hintergrund.melde,
                                 pruefe=hintergrund.pruefe, ocr=k.posteingang_ocr)

    def liste(zustand: str = "neu", limit: int = 200, mit_vorschlag: bool = True) -> dict:
        eintraege = speicher.liste(k.akten, zustand, limit)
        if mit_vorschlag and zustand == "neu":
            for e in eintraege[:50]:
                beste = vorschlaege.akten(k.akten, speicher.eintrag(k.akten, e["id"]), 1)
                e["vorschlag"] = beste[0] if beste else None
        return {"eintraege": eintraege, "zahlen": speicher.zahlen(k.akten)}

    def zuordnen(eintrag_id: int, akte_id: int, dateien: list[int] | None = None, fristen: list[dict] | None = None,
                 verfahren_az: dict | None = None, zugestellt: dict | None = None) -> dict:
        r = speicher.zuordnen(k.akten, k.con, eintrag_id, akte_id, k.ablage, dateien)
        dokument_zu = {d["nr"]: d["dokument_id"] for d in r["dokumente"]}
        eingetragen, fehler = [], []
        if zugestellt and zugestellt.get("datum"):
            # Alles, was mit derselben Post kam (Schriftsatz und Anlagen), ist am selben Tag zugestellt.
            try:
                with k.akten:
                    for dokument_id in dokument_zu.values():
                        metadaten.zustellung_setzen(k.akten, dokument_id, zugestellt["datum"],
                                                    zugestellt.get("vermerk") or "")
                eingetragen.append(f"zugestellt am {date.fromisoformat(zugestellt['datum']):%d.%m.%Y}")
            except ValueError as f:
                fehler.append(f"Zustellung: {f}")
        for v in fristen or []:
            try:
                dokument_id = dokument_zu.get(int(v.get("datei") or 1))
                if v.get("art") == "zustand":
                    kalender.termin_zustand(k.akten, int(v["eintrag_id"]), v["zustand"], v.get("vermerk") or "",
                                            v.get("neu"))
                else:
                    kalender.speichern(k.akten, akte_id, {
                        "art": v["art"], "titel": v.get("titel") or "", "datum": v.get("datum") or "",
                        "uhrzeit": v.get("uhrzeit") or "", "ort": v.get("ort") or "",
                        "vorfrist": v.get("vorfrist") or "", "dokument_id": dokument_id,
                        "fundstelle": {kk: vv for kk, vv in (v.get("fundstelle") or {}).items()
                                       if kk in ("abschnitt", "seite", "text")} or None,
                    })
                eingetragen.append(v.get("titel") or v.get("art"))
            except (ValueError, LookupError, KeyError) as f:
                fehler.append(f"{v.get('titel') or v.get('art')}: {f}")
        if verfahren_az and verfahren_az.get("verfahren_id") and verfahren_az.get("aktenzeichen"):
            try:
                verfahren.speichern(k.akten, akte_id, {"aktenzeichen": verfahren_az["aktenzeichen"]},
                                    int(verfahren_az["verfahren_id"]))
                eingetragen.append(f"Aktenzeichen {verfahren_az['aktenzeichen']}")
            except (ValueError, LookupError) as f:
                fehler.append(f"Aktenzeichen: {f}")
        try:
            verschoben = abruf.nach_zuordnung(k.akten, eintrag_id)
        except OSError as f:
            verschoben = None
            fehler.append(f"Datei nicht verschoben: {f}")
        return r | {"eingetragen": eingetragen, "fehler": fehler, "verschoben": verschoben,
                    "zahlen": speicher.zahlen(k.akten)}

    def ansehen(datei_id: int) -> dict:
        kopie = speicher.ansichtskopie(k.akten, datei_id, Path(tempfile.gettempdir()) / "advordo-ansicht")
        programm = programme.lade(k.programme_datei)[programme.art_fuer(speicher.datei(k.akten, datei_id)["format"])]
        programme.starten(kopie, programm)
        return {"pfad": str(kopie), "programm": programm["programm"] or "Standardprogramm"}

    def mail_ordner() -> dict:
        with netzprotokoll.anlass("E-Mail-Ordner auflisten"):
            return anbindung.ordner_liste(k.mail_datei, k.mail_fabrik)

    return {
        "posteingang.einstellungen": lambda: speicher.einstellungen(k.akten),
        "posteingang.einstellungen_setzen": lambda **p: speicher.einstellungen_setzen(k.akten, **p),
        "posteingang.abrufen": abrufen,
        "posteingang.liste": liste,
        "posteingang.zahlen": lambda: speicher.zahlen(k.akten),
        "posteingang.eintrag": lambda eintrag_id, akte_id=None, land="BY", zugestellt=None: vorschlaege.fuer(
            k.akten, eintrag_id, akte_id, land, zugestellt),
        "posteingang.zuordnen": zuordnen,
        "posteingang.ablehnen": lambda eintrag_id, grund="": speicher.ablehnen(k.akten, eintrag_id, grund),
        "posteingang.zuruecknehmen": lambda eintrag_id: speicher.zuruecknehmen(k.akten, eintrag_id),
        "posteingang.ansehen": ansehen,
        "posteingang.mail_ordner": mail_ordner,
    }
