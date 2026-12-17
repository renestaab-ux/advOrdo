"""Posteingang: überwachte Ordner, E-Mail-Ordner, Zuordnungsvorschläge, Zuordnen und Ablehnen."""

import json
import os
import sys
import time
from pathlib import Path

import pytest

from juracore import netzprotokoll, rpc
from juracore.posteingang import speicher, vorschlaege

SERVER = Path(__file__).parent / "fixtures" / "mcp_mailserver.py"

BRIEF = """Amtsgericht Augsburg
Aktenzeichen: 3 C 1234/26

Ihr Zeichen 12/26

Augsburg, den 10. Dezember 2026

In dem Rechtsstreit Lena Brückner ./. Autohaus Rehnfeld GmbH

wird der Beklagten aufgegeben, die Klageerwiderung bis zum 15.01.2027 einzureichen.
"""


@pytest.fixture
def kern(tmp_path, con):
    k = rpc.Kern(tmp_path / "wissen.sqlite", tmp_path / "archiv")
    k.con = con
    k.posteingang_ocr = False
    yield k
    netzprotokoll.einrichten(None)


def aufruf(kern, methode, **params):
    antwort = kern.bearbeite(json.dumps({"id": 1, "method": methode, "params": params}))
    assert "error" not in antwort, antwort
    return antwort["result"]


def abrufen(kern):
    r = kern.hintergrund_starten("posteingang.abrufen", {}, warten=True)
    return r.get("ergebnis", r)


def alt(datei: Path) -> Path:
    """Datei so alt machen, dass der Abruf sie nicht mehr für „wird gerade geschrieben“ hält."""
    t = time.time() - 3600
    os.utime(datei, (t, t))
    return datei


def akte_mit_beteiligten(kern):
    a = aufruf(kern, "akten.anlegen", name="Brückner ./. Rehnfeld", aktenzeichen="12/26")
    aufruf(kern, "akten.anlegen", name="Andere Sache", aktenzeichen="13/26")
    return a


def test_ordner_eingang_vorschlag_und_zuordnen(kern, tmp_path):
    a = akte_mit_beteiligten(kern)
    scans = tmp_path / "Scans"
    scans.mkdir()
    (scans / "Scan_0001.txt").write_text(BRIEF, encoding="utf-8")
    alt(scans / "Scan_0001.txt")
    (scans / "noch_im_schreiben.txt").write_text("halb", encoding="utf-8")
    (scans / "bild.png").write_bytes(b"x")  # nicht lesbares Format: wird übergangen
    aufruf(kern, "posteingang.einstellungen_setzen", ordner=[{"pfad": str(scans), "name": "Scans"}])

    r = abrufen(kern)
    assert r["neu"] == 1 and r["wartet"] == 1 and r["fehler"] == []
    assert abrufen(kern)["neu"] == 0  # schon bekannt

    liste = aufruf(kern, "posteingang.liste")
    assert liste["zahlen"] == {"neu": 1, "zugeordnet": 0, "abgelehnt": 0}
    e = liste["eintraege"][0]
    assert e["titel"] == "Scan_0001.txt" and e["herkunft"] == "Scans"
    assert e["vorschlag"]["akte_id"] == a["id"] and e["vorschlag"]["sicherheit"] == "hoch"

    voll = aufruf(kern, "posteingang.eintrag", eintrag_id=e["id"])
    assert voll["akte_gewaehlt"] == a["id"]
    grund = voll["akten"][0]["gruende"][0]
    assert grund["art"] == "aktenzeichen" and "Ihr Zeichen 12/26" in grund["fundstelle"]["text"]
    d = voll["daten_vorschlag"]
    assert d["datum"]["wert"] == "2026-12-10"
    assert d["aktenzeichen"]["wert"] == "3 C 1234/26"
    frist = next(f for f in d["fristen"] if f["art"] == "frist")
    assert frist["datum"] == "2027-01-15" and frist["datei"] == 1

    ergebnis = aufruf(kern, "posteingang.zuordnen", eintrag_id=e["id"], akte_id=a["id"], fristen=[frist])
    assert ergebnis["fehler"] == [] and ergebnis["zahlen"]["neu"] == 0
    dok = aufruf(kern, "akten.dokumente", akte_id=a["id"])
    assert [(x["dateiname"], x["herkunft"]) for x in dok] == [("Scan_0001.txt", "Posteingang/Scans")]
    eintraege = aufruf(kern, "akten.kalender", akte_id=a["id"])
    assert [(x["art"], x["datum"], x["dokument_id"]) for x in eintraege] == [("frist", "2027-01-15", dok[0]["id"])]
    # Die Datei bleibt im Ordner (Voreinstellung „liegen lassen“) und kommt nicht wieder.
    assert (scans / "Scan_0001.txt").exists()
    assert abrufen(kern)["neu"] == 0
    assert aufruf(kern, "posteingang.liste", zustand="zugeordnet")["eintraege"][0]["akte"]["aktenzeichen"] == "12/26"


def test_verschieben_nach_zuordnung_und_aktenzeichen_ins_verfahren(kern, tmp_path):
    a = akte_mit_beteiligten(kern)
    aufruf(kern, "akten.verfahren_speichern", akte_id=a["id"], daten={"art": "klage", "gericht": "Amtsgericht Augsburg"})
    bea = tmp_path / "beA"
    (bea / "Nachricht 1").mkdir(parents=True)
    (bea / "Nachricht 1" / "Verfuegung.txt").write_text(BRIEF, encoding="utf-8")
    alt(bea / "Nachricht 1" / "Verfuegung.txt")
    aufruf(kern, "posteingang.einstellungen_setzen",
           ordner=[{"pfad": str(bea), "name": "beA", "unterordner": True, "nach_zuordnung": "verschieben"}])
    assert abrufen(kern)["neu"] == 1
    e = aufruf(kern, "posteingang.liste")["eintraege"][0]
    voll = aufruf(kern, "posteingang.eintrag", eintrag_id=e["id"], akte_id=a["id"])
    v = voll["daten_vorschlag"]["verfahren"]
    assert v["aktenzeichen"] == "3 C 1234/26" and v["verfahren_id"] is not None
    r = aufruf(kern, "posteingang.zuordnen", eintrag_id=e["id"], akte_id=a["id"], verfahren_az=v)
    assert r["fehler"] == [] and Path(r["verschoben"]).parent.name == speicher.ERLEDIGT_ORDNER
    assert not (bea / "Nachricht 1" / "Verfuegung.txt").exists()
    assert aufruf(kern, "akten.verfahren", akte_id=a["id"])[0]["aktenzeichen"] == "3 C 1234/26"
    # Der Unterordner „advOrdo übernommen“ wird nicht wieder durchsucht.
    assert abrufen(kern)["neu"] == 0


def test_ablehnen_und_zuruecknehmen(kern, tmp_path):
    ordner = tmp_path / "Eingang"
    ordner.mkdir()
    (ordner / "Werbung.txt").write_text("Sonderangebot für Kanzleibedarf", encoding="utf-8")
    alt(ordner / "Werbung.txt")
    aufruf(kern, "posteingang.einstellungen_setzen", ordner=[{"pfad": str(ordner)}])
    abrufen(kern)
    e = aufruf(kern, "posteingang.liste")["eintraege"][0]
    assert e["vorschlag"] is None
    assert aufruf(kern, "posteingang.ablehnen", eintrag_id=e["id"], grund=" Werbung ")["abgelehnt"] == 1
    assert aufruf(kern, "posteingang.liste", zustand="abgelehnt")["eintraege"][0]["grund"] == "Werbung"
    # Dieselbe Datei an anderem Ort kommt nicht wieder.
    (ordner / "Kopie.txt").write_text("Sonderangebot für Kanzleibedarf", encoding="utf-8")
    alt(ordner / "Kopie.txt")
    assert abrufen(kern)["neu"] == 0
    fehler = kern.bearbeite(json.dumps({"id": 1, "method": "posteingang.zuordnen",
                                        "params": {"eintrag_id": e["id"], "akte_id": 1}}))
    assert "erledigt" in fehler["error"]["message"]
    assert aufruf(kern, "posteingang.zuruecknehmen", eintrag_id=e["id"])["neu"] == 1


def test_fehlender_ordner_haelt_andere_nicht_auf(kern, tmp_path):
    gut = tmp_path / "gut"
    gut.mkdir()
    (gut / "a.txt").write_text("Text", encoding="utf-8")
    alt(gut / "a.txt")
    aufruf(kern, "posteingang.einstellungen_setzen",
           ordner=[{"pfad": str(tmp_path / "fehlt"), "name": "Fehlt"}, {"pfad": str(gut), "name": "Gut"}])
    r = abrufen(kern)
    assert r["neu"] == 1 and r["fehler"][0]["quelle"] == "Fehlt"


def test_email_ordner_mit_anhang(kern, tmp_path):
    a = akte_mit_beteiligten(kern)
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER), "--mcp-secret", "GEHEIM"], geheimnis="GEHEIM")
    aufruf(kern, "mail.pruefen")
    stand = aufruf(kern, "posteingang.einstellungen_setzen",
                   email={"aktiv": True, "seit": "2026-11-01T00:00+01:00"})
    assert stand["email"]["ordner"]["art"] == "posteingang"

    r = abrufen(kern)
    assert r["fehler"] == [] and r["neu"] == 1  # nur die Nachricht aus dem Posteingang, nicht aus „Archiv“
    e = aufruf(kern, "posteingang.liste")["eintraege"][0]
    assert e["quelle"] == "email" and e["titel"] == "Ihr Zeichen 12/26 – Fristsetzung"
    assert e["absender"] == "Amtsgericht Augsburg <poststelle@ag-a.example>"
    assert [d["rolle"] for d in e["dateien"]] == ["nachricht", "anhang"]
    assert e["daten"]["uebersprungen"] == [{"name": "Bild.png", "grund": "Format wird nicht eingelesen"}]
    assert e["vorschlag"]["akte_id"] == a["id"]
    assert abrufen(kern)["neu"] == 0

    voll = aufruf(kern, "posteingang.eintrag", eintrag_id=e["id"])
    titel = {(f["art"], f["datei"]) for f in voll["daten_vorschlag"]["fristen"]}
    assert ("frist", 1) in titel and ("frist", 2) in titel  # aus der E-Mail und aus dem Anhang
    aufruf(kern, "posteingang.zuordnen", eintrag_id=e["id"], akte_id=a["id"])
    dok = aufruf(kern, "akten.dokumente", akte_id=a["id"])
    assert sorted(x["herkunft"] for x in dok) == ["E-Mail", "E-Mail/Anhänge"]


def test_email_seit_dem_einschalten(kern, tmp_path):
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER), "--mcp-secret", "GEHEIM"], geheimnis="GEHEIM")
    aufruf(kern, "mail.pruefen")
    stand = aufruf(kern, "posteingang.einstellungen_setzen", email={"aktiv": True})
    assert stand["email"]["seit"]  # ältere Nachrichten (vom 01.12.2026) bleiben draußen
    assert abrufen(kern)["neu"] == 0


def test_bestimmter_email_ordner(kern):
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER), "--mcp-secret", "GEHEIM"], geheimnis="GEHEIM")
    aufruf(kern, "mail.pruefen")
    aufruf(kern, "posteingang.einstellungen_setzen",
           email={"aktiv": True, "seit": "2026-11-01", "ordner": {"art": "ordner", "id": "Archiv", "name": "Archiv"}})
    assert abrufen(kern)["neu"] == 1
    assert aufruf(kern, "posteingang.liste")["eintraege"][0]["herkunft"] == "Archiv"


def test_aktenzeichen_muster():
    m = vorschlaege._muster("3 C 1234/26")
    assert m.search("Az.: 3 C 1234 / 26") and m.search("3C1234/26")
    assert not m.search("13 C 1234/26") and not m.search("3 C 1234/261")
    kurz = vorschlaege._muster("12/26")
    assert kurz.search("Ihr Zeichen 12/26,") and not kurz.search("112/26") and not kurz.search("12/26/27")




def test_nachname_ist_schwacher_hinweis(kern, tmp_path):
    a = aufruf(kern, "akten.anlegen", name="Weber ./. Stadtwerke", aktenzeichen="14/26")
    b = aufruf(kern, "beteiligte.speichern", art="person", daten={"vorname": "Thomas", "nachname": "Weber"})
    aufruf(kern, "akten.beteiligung_hinzufuegen", akte_id=a["id"], rolle="mandant", beteiligter_id=b["id"])
    ordner = tmp_path / "beA"
    ordner.mkdir()
    (ordner / "Schriftsatz.txt").write_text("In Sachen Weber ./. Stadtwerke nehmen wir Stellung.", encoding="utf-8")
    alt(ordner / "Schriftsatz.txt")
    aufruf(kern, "posteingang.einstellungen_setzen", ordner=[{"pfad": str(ordner), "name": "beA"}])
    abrufen(kern)
    v = aufruf(kern, "posteingang.liste")["eintraege"][0]["vorschlag"]
    assert v["akte_id"] == a["id"] and v["sicherheit"] == "gering"
    assert v["gruende"][0]["text"] == "Nachname von Mandant Thomas Weber"
