"""Methoden des Kerns zur E-Mail-Anbindung über MCP (Einstellungen → E-Mail, Akte → E-Mail holen)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import hintergrund, netzprotokoll
from ..dokumente import akte
from ..mailanbindung import anbindung

if TYPE_CHECKING:
    from ..rpc import Kern


def methoden(k: Kern) -> dict[str, Callable[..., Any]]:
    def pruefen() -> dict:
        with netzprotokoll.anlass("E-Mail-Anbindung prüfen"):
            return anbindung.pruefen(k.mail_datei, k.mail_fabrik)

    def suchen(text: str, limit: int = 25) -> dict:
        with netzprotokoll.anlass("E-Mails suchen"):
            return anbindung.suchen(k.mail_datei, text, limit, k.mail_fabrik)

    def uebernehmen(akte_id: int, nachrichten: list[dict], mit_anhaengen: bool = True) -> dict:
        def importiere(pfad: Path, herkunft: str) -> dict:
            return akte.importiere(k.akten, k.con, akte_id, pfad, k.ablage, herkunft=herkunft)

        with netzprotokoll.anlass("E-Mails in die Akte übernehmen"):
            return anbindung.uebernehmen(k.mail_datei, nachrichten, importiere, mit_anhaengen,
                                         melde=hintergrund.melde, pruefe=hintergrund.pruefe, fabrik=k.mail_fabrik)

    return {
        "mail.einstellungen": lambda: anbindung.status(k.mail_datei),
        "mail.einstellungen_setzen": lambda **p: anbindung.setzen(k.mail_datei, **p),
        "mail.pruefen": pruefen,
        "mail.suchen": suchen,
        "mail.uebernehmen": uebernehmen,
    }
