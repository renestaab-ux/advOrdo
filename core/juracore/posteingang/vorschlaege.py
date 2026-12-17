"""Vorschläge für einen Eingang: passende Akten und zu erfassende Daten, jeweils mit Fundstelle.

Regelbasiert und ohne Sprachmodell, damit nichts das Gerät verlässt und jede Begründung nachprüfbar ist:

- Eigenes Aktenzeichen der Akte im Text, im Betreff oder im Dateinamen (stärkster Hinweis),
- gerichtliches Aktenzeichen eines Verfahrens oder Zeichen eines Beteiligten (z. B. der Gegenseite),
- Name eines Beteiligten (Mandant, Gegner …) im Text,
- E-Mail-Adresse des Absenders bei einem Beteiligten der Akte,
- dieselbe Datei (gleiche Prüfsumme) liegt schon in der Akte.

Zu erfassen: Fristen und Termine (wie im Reiter „Fristen“), das Datum des Dokuments und das gerichtliche
Aktenzeichen, wenn die gewählte Akte es noch nicht kennt.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date

from ..aktenverwaltung import kalender, rubrum
from ..aktenverwaltung.stammdaten import ROLLEN
from ..dokumente import datum
from . import speicher

_RECHTSFORM = re.compile(r"\s*,?\s*\b(?:GmbH\s*&\s*Co\.\s*KG|GmbH|mbH|AG|KG|OHG|GbR|e\.\s?V\.|UG"
                         r"(?:\s*\(haftungsbeschränkt\))?|PartG\s*mbB|SE|eG)\s*$")
_ZEICHEN_DAVOR = re.compile(r"(?i)(?:zeichen|az\.?|aktenzeichen|gesch[äa]ftszeichen|gesch[äa]ftsnummer|"
                            r"ref\.?|unser|ihr)\W{0,4}$")
_EIGENES_AZ = re.compile(r"^\s*(\d{1,6})\s*/\s*(\d{2})\s*(.*)$")  # wie stammdaten._AZ
_ADRESSE = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")

GEWICHT = {
    "aktenzeichen": 100,
    "aktenzeichen_kurz": 60,  # kurzes eigenes Zeichen wie „12/26“ ohne „Zeichen“ davor
    "gericht_az": 90,
    "beteiligter_az": 80,
    "datei": 100,
    "email": 50,
    "name_haupt": 40,  # Mandant, Gegner
    "name": 20,
    "nachname": 15,  # nur der Nachname einer Person (Mandant, Gegner): ein schwacher Hinweis
}


def _muster(az: str) -> re.Pattern | None:
    """Aktenzeichen als Suchmuster: Leerzeichen beliebig, nicht mitten in einer längeren Zeichenfolge."""
    teile = [t for t in re.split(r"\s+", az.strip()) if t]
    if not teile or len("".join(teile)) < 3:
        return None
    kern = r"\s*".join(r"\s*".join(re.escape(z) for z in re.split(r"(?<=[/\-.])|(?=[/\-.])", t) if z)
                       for t in teile)
    return re.compile(rf"(?<![\w/]){kern}(?![\w/]|/\d)", re.IGNORECASE)


def _eigene_zeichen(az: str | None) -> list[tuple[str, str]]:
    """Das eigene Aktenzeichen, wie es in fremden Schreiben stehen kann: „3/26 RS“ und ohne Zusatz „3/26“.

    Gerichte und Gegner übernehmen den Zusatz (Kürzel des Bearbeiters) oft nicht.
    """
    if not az or not az.strip():
        return []
    formen = [(az, f"Aktenzeichen {az} der Akte")]
    if (m := _EIGENES_AZ.match(az)) and m.group(3).strip():
        formen.append((f"{int(m.group(1))}/{m.group(2)}",
                       f"Aktenzeichen {az} der Akte (im Dokument ohne Zusatz „{m.group(3).strip()}“)"))
    return formen


def _name_muster(name: str) -> list[re.Pattern]:
    namen = {name.strip()}
    ohne = _RECHTSFORM.sub("", name).strip()
    if ohne and ohne != name.strip() and len(ohne) >= 6:
        namen.add(ohne)
    aus = []
    for n in namen:
        if len(n) < 5:
            continue
        kern = r"\s+".join(re.escape(w) for w in n.split())
        aus.append(re.compile(rf"(?<!\w){kern}(?!\w)", re.IGNORECASE))
    return aus


def _satz(text: str, start: int, ende: int) -> str:
    links = max(text.rfind("\n", 0, start) + 1, start - 120, 0)
    rechts = min(len(text), ende + 120)
    nl = text.find("\n", ende)
    if nl != -1:
        rechts = min(rechts, nl)
    auszug = " ".join(text[links:rechts].split())
    return ("… " if links > 0 and text[links - 1] != "\n" else "") + auszug + (" …" if rechts < len(text) and
                                                                                text[rechts] != "\n" else "")


def texte(e: dict) -> list[dict]:
    """Alle durchsuchbaren Texte eines Eintrags mit Fundstelle: Betreff, Dateinamen, Abschnitte jeder Datei."""
    aus = [{"text": e["titel"], "fundstelle": {"ort": "Betreff" if e["quelle"] == "email" else "Dateiname"}}]
    for d in e["dateien"]:
        if d["nr"] > 1 or e["quelle"] == "email":
            aus.append({"text": d["dateiname"], "fundstelle": {"ort": "Dateiname", "datei": d["nr"],
                                                              "dateiname": d["dateiname"]}})
        for a in d.get("abschnitte") or []:
            aus.append({"text": a["text"], "fundstelle": {"datei": d["nr"], "dateiname": d["dateiname"],
                                                         "abschnitt": a["nr"], "seite": a.get("seite")}})
    return aus


def _suche(muster: re.Pattern, quellen: list[dict], davor: re.Pattern | None = None) -> tuple[dict, bool] | None:
    """Erste Fundstelle des Musters; ``True`` wenn ``davor`` unmittelbar vor dem Treffer steht."""
    erste = None
    for q in quellen:
        for m in muster.finditer(q["text"]):
            mit = bool(davor and davor.search(q["text"][max(0, m.start() - 20):m.start()]))
            fund = q["fundstelle"] | {"text": _satz(q["text"], m.start(), m.end())}
            if mit or davor is None:
                return fund, mit
            erste = erste or (fund, False)
    return erste


def _akten_daten(con: sqlite3.Connection) -> list[dict]:
    akten = {z["id"]: {"id": z["id"], "name": z["name"], "aktenzeichen": z["aktenzeichen"],
                       "status": z["status"], "az": [], "namen": [], "adressen": []}
             for z in con.execute("SELECT id, name, aktenzeichen, status FROM akte")}
    for z in con.execute("SELECT akte_id, aktenzeichen, gericht FROM verfahren WHERE aktenzeichen IS NOT NULL "
                         "AND aktenzeichen <> ''"):
        if a := akten.get(z["akte_id"]):
            a["az"].append({"wert": z["aktenzeichen"], "art": "gericht_az", "wer": z["gericht"] or "Gericht"})
    for z in con.execute(
            """SELECT b.akte_id, b.rolle, b.aktenzeichen, t.name, t.art, t.daten FROM akte_beteiligung b
               JOIN beteiligter t ON t.id = b.beteiligter_id"""):
        a = akten.get(z["akte_id"])
        if a is None:
            continue
        rolle = ROLLEN.get(z["rolle"], ("", z["rolle"]))[1]
        if z["aktenzeichen"]:
            art = "gericht_az" if z["rolle"] == "gericht" else "beteiligter_az"
            a["az"].append({"wert": z["aktenzeichen"], "art": art, "wer": f"{rolle} {z['name']}"})
        try:
            daten = json.loads(z["daten"] or "{}") or {}
        except ValueError:
            daten = {}
        if z["rolle"] != "gericht":
            nachname = str(daten.get("nachname") or "").strip() if z["art"] == "person" else ""
            a["namen"].append({"name": z["name"], "rolle": rolle, "haupt": z["rolle"] in ("mandant", "gegner"),
                               "nachname": nachname if len(nachname) >= 4 and nachname != z["name"] else ""})
        mail = daten.get("email") or ""
        for adresse in _ADRESSE.findall(str(mail)):
            a["adressen"].append({"adresse": adresse.lower(), "wer": f"{rolle} {z['name']}"})
    return list(akten.values())


def akten(con: sqlite3.Connection, e: dict, anzahl: int = 5) -> list[dict]:
    """Die am besten passenden Akten mit Punkten und Gründen (je Grund eine Fundstelle)."""
    quellen = texte(e)
    absender = {a.lower() for a in _ADRESSE.findall(e.get("absender") or "")}
    shas = [d["sha256"] for d in con.execute("SELECT sha256 FROM posteingang_datei WHERE eintrag_id = ?", (e["id"],))]
    mit_datei: dict[int, str] = {}
    if shas:
        for z in con.execute(f"SELECT akte_id, dateiname FROM dokument WHERE sha256 IN ({','.join('?' * len(shas))})",
                             shas):
            mit_datei.setdefault(z["akte_id"], z["dateiname"])
    ergebnis = []
    for a in _akten_daten(con):
        gruende: list[dict] = []
        if a["id"] in mit_datei:
            gruende.append({"art": "datei", "punkte": GEWICHT["datei"],
                            "text": f"Dieselbe Datei liegt schon in der Akte ({mit_datei[a['id']]})."})
        for form, text in _eigene_zeichen(a["aktenzeichen"]):
            if (m := _muster(form)) and (f := _suche(m, quellen, _ZEICHEN_DAVOR)):
                fund, mit = f
                kurz = len(re.sub(r"\s", "", form)) <= 6 and not mit
                gruende.append({"art": "aktenzeichen",
                                "punkte": GEWICHT["aktenzeichen_kurz" if kurz else "aktenzeichen"],
                                "text": text, "fundstelle": fund})
                break
        for az in a["az"]:
            if (m := _muster(az["wert"])) and (f := _suche(m, quellen)):
                gruende.append({"art": az["art"], "punkte": GEWICHT[az["art"]],
                                "text": f"Aktenzeichen {az['wert']} ({az['wer']})", "fundstelle": f[0]})
        for b in a["namen"]:
            for m in _name_muster(b["name"]):
                if f := _suche(m, quellen):
                    gruende.append({"art": "name", "punkte": GEWICHT["name_haupt" if b["haupt"] else "name"],
                                    "text": f"{b['rolle']}: {b['name']}", "fundstelle": f[0]})
                    break
            else:
                muster = re.compile(rf"(?<!\w){re.escape(b['nachname'])}(?!\w)") if b["nachname"] else None
                if b["haupt"] and muster and (f := _suche(muster, quellen)):
                    gruende.append({"art": "name", "punkte": GEWICHT["nachname"],
                                    "text": f"Nachname von {b['rolle']} {b['name']}", "fundstelle": f[0]})
        for ad in a["adressen"]:
            if ad["adresse"] in absender:
                gruende.append({"art": "email", "punkte": GEWICHT["email"],
                                "text": f"Absender {ad['adresse']} ist {ad['wer']}",
                                "fundstelle": {"ort": "Absender", "text": e.get("absender") or ""}})
                break
        if not gruende:
            continue
        # Dasselbe Aktenzeichen zählt nur einmal (z. B. beim Gericht und im Verfahren eingetragen).
        eindeutig: list[dict] = []
        for g in sorted(gruende, key=lambda g: -g["punkte"]):
            if not any(g["text"] == x["text"] for x in eindeutig):
                eindeutig.append(g)
        punkte = sum(g["punkte"] for g in eindeutig)
        if a["status"] and a["status"] != "laufend":
            punkte -= 15
            eindeutig.append({"art": "status", "punkte": -15, "text": f"Akte ist {a['status']}."})
        ergebnis.append({"akte_id": a["id"], "name": a["name"], "aktenzeichen": a["aktenzeichen"],
                         "punkte": punkte, "sicherheit": "hoch" if punkte >= 90 else "mittel" if punkte >= 40
                         else "gering", "gruende": eindeutig})
    ergebnis.sort(key=lambda x: (-x["punkte"], -x["akte_id"]))
    return ergebnis[:anzahl]


# Schriftstücke, bei denen der Tag der Zustellung zählt (Fristen, Rechtshängigkeit, Rechtsmittel).
_ZUSTELLUNG_WICHTIG = {"Klage", "Klageschrift", "Anspruchsbegründung", "Mahnbescheid", "Vollstreckungsbescheid",
                       "Urteil", "Versäumnisurteil", "Beschluss", "Verfügung", "Berufung", "Berufungsbegründung",
                       "Antrag auf Erlass einer einstweiligen Verfügung", "Ladung"}
_ZUGESTELLT = re.compile(r"\bzugestellt\s+am\s+(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})", re.IGNORECASE)


def daten(con: sqlite3.Connection, e: dict, akte_id: int | None = None, land: str = "BY",
          zugestellt: str | None = None) -> dict:
    """Zu erfassende Daten: Datum und Art des Hauptdokuments, gerichtliches Aktenzeichen, Zustellung, Fristen und
    Termine. ``zugestellt``: Tag der Zustellung von Hand; Fristen „nach Zustellung“ rechnen dann ab diesem Tag."""
    haupt = e["dateien"][0] if e["dateien"] else None
    abschnitte = (haupt or {}).get("abschnitte") or []
    datum_fund = datum.aus_text([(a["nr"], a.get("seite"), a["text"]) for a in abschnitte])
    dokument_datum = datum_fund["datum"] if datum_fund else (e.get("datum") or "")[:10] or None
    r = rubrum.erkenne(abschnitte) if abschnitte else {}
    vorhandene = [dict(z) for z in con.execute("SELECT * FROM kalender WHERE akte_id = ?", (akte_id,))] \
        if akte_id else []
    fristen: list[dict] = []
    for d in e["dateien"]:
        teile = d.get("abschnitte") or []
        if not teile:
            continue
        for v in kalender.vorschlaege(teile, dokument_datum, land, vorhandene, zugestellt):
            v["fundstelle"] = v["fundstelle"] | {"datei": d["nr"], "dateiname": d["dateiname"]}
            v["datei"] = d["nr"]
            if not any((w["art"], w.get("datum"), w.get("titel")) == (v["art"], v.get("datum"), v.get("titel"))
                       for w in fristen):
                fristen.append(v)
    ergebnis: dict = {
        "datum": ({"wert": datum_fund["datum"], "fundstelle": {"datei": 1, "dateiname": haupt["dateiname"],
                                                                "abschnitt": datum_fund["abschnitt"],
                                                                "seite": datum_fund["seite"],
                                                                "text": datum_fund["text"]}}
                  if datum_fund and haupt else None),
        "dokumentart": r.get("dokumentart"),
        "gericht": ({"wert": r["gericht"]["name"], "fundstelle": r["gericht"]["fundstelle"]}
                    if r.get("gericht") else None),
        "aktenzeichen": r.get("aktenzeichen"),
        "zeichen_absender": r.get("zeichen_absender"),
        "fristen": fristen,
        "verfahren": None,
        "zustellung": _zustellung(e, r, fristen),
    }
    # Gerichtliches Aktenzeichen, das die gewählte Akte noch nicht kennt: in ein Verfahren ohne Aktenzeichen
    # eintragen (das einzige oder das beim selben Gericht).
    az = r.get("aktenzeichen")
    if akte_id and az:
        verfahren = [dict(z) for z in con.execute("SELECT * FROM verfahren WHERE akte_id = ? ORDER BY id", (akte_id,))]
        bekannt = any(_muster(v["aktenzeichen"] or "") and _muster(v["aktenzeichen"]).fullmatch(az["wert"])
                      for v in verfahren if v["aktenzeichen"])
        if not bekannt:
            gericht = (r.get("gericht") or {}).get("name") or ""
            leer = [v for v in verfahren if not v["aktenzeichen"]]
            passend = [v for v in leer if gericht and v["gericht"] and v["gericht"].casefold() == gericht.casefold()]
            ziel = (passend or (leer if len(leer) == 1 else []) or [None])[0]
            ergebnis["verfahren"] = {"aktenzeichen": az["wert"], "fundstelle": az["fundstelle"] | {"datei": 1},
                                     "verfahren_id": ziel["id"] if ziel else None,
                                     "verfahren": (ziel.get("gericht") or ziel["art"]) if ziel else None}
    for f in ("dokumentart", "aktenzeichen", "zeichen_absender"):
        if ergebnis[f] and "fundstelle" in ergebnis[f] and haupt:
            ergebnis[f]["fundstelle"] = ergebnis[f]["fundstelle"] | {"datei": 1, "dateiname": haupt["dateiname"]}
    if ergebnis["gericht"] and haupt:
        ergebnis["gericht"]["fundstelle"] = ergebnis["gericht"]["fundstelle"] | {"datei": 1,
                                                                               "dateiname": haupt["dateiname"]}
    return ergebnis


def _zustellung(e: dict, r: dict, fristen: list[dict]) -> dict:
    """Ob der Tag der Zustellung zu erfassen ist, und ein Datum, das das Schreiben selbst nennt („zugestellt am“).

    Meist steht er nicht im Schriftstück: Bei Zustellung an die Partei auf dem Umschlag, bei Zustellung an den
    Anwalt im beA (elektronisches Empfangsbekenntnis). Dann bleibt er offen und wird von Hand eingetragen.
    """
    grund = None
    if (art := (r.get("dokumentart") or {}).get("wert")) in _ZUSTELLUNG_WICHTIG:
        grund = f"{art}: Der Tag der Zustellung ist für Fristen und Rechtshängigkeit maßgeblich."
    elif any((f.get("dauer") or {}).get("bezug", "").casefold() in ("zustellung", "zugang", "erhalt") for f in fristen):
        grund = "Eine Frist läuft ab Zustellung."
    gefunden = None
    for d in e["dateien"][:1]:
        for a in d.get("abschnitte") or []:
            if (m := _ZUGESTELLT.search(a["text"])):
                try:
                    wert = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
                except ValueError:
                    continue
                gefunden = {"wert": wert, "fundstelle": {"datei": d["nr"], "dateiname": d["dateiname"],
                                                         "abschnitt": a["nr"], "seite": a.get("seite"),
                                                         "text": a["text"][:200]}}
                break
    return {"wichtig": grund is not None, "grund": grund, "im_dokument": gefunden}


def fuer(con: sqlite3.Connection, eintrag_id: int, akte_id: int | None = None, land: str = "BY",
         zugestellt: str | None = None) -> dict:
    """Eintrag mit Text, passenden Akten und den Daten für die gewählte (sonst die beste) Akte."""
    e = speicher.eintrag(con, eintrag_id)
    vorschlag = akten(con, e)
    gewaehlt = akte_id or (e["akte_id"] if e["zustand"] == "zugeordnet" else None) or \
        (vorschlag[0]["akte_id"] if vorschlag and vorschlag[0]["punkte"] >= 40 else None)
    return e | {"akten": vorschlag, "akte_gewaehlt": gewaehlt,
                "daten_vorschlag": daten(con, e, gewaehlt, land, zugestellt or None)}
