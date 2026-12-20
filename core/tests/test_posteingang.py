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


LADUNG_SCAN = """Oberlandesgericht Karlsruhe
Aktenzeichen: 9.U 87/26
Ihr Zeichen: 3/26 ö
Datum: 14.12.2026
Termin zur mündlichen Verhandlung wird bestimmt auf Donnerstag, den 04.02.2027, 10: 30 Uhr, Sitzungssaal 2.14.
Der Klägerin wird aufgegeben, die Berufungserwiderung bis zum 14. 01. 2027 einzureichen.
Ergänzende Fragen an den Sachverständigen sind innerhalb von zwei Wochen nach .. Zustellung dieser Ladung
schriftlich mitzuteilen.
"""


def test_eigenes_aktenzeichen_mit_zusatz_und_ocr_text(kern, tmp_path):
    """Akte „3/26 RS“, im (gescannten) Schreiben steht nur „Ihr Zeichen: 3/26“: trotzdem sicherer Vorschlag."""
    a = aufruf(kern, "akten.anlegen", name="Brückner ./. Rehnfeld", aktenzeichen="3/26 RS")
    b = aufruf(kern, "akten.anlegen", name="Andere Sache", aktenzeichen="13/26 RS")
    scans = tmp_path / "Scans"
    scans.mkdir()
    (scans / "Ladung.txt").write_text(LADUNG_SCAN, encoding="utf-8")
    alt(scans / "Ladung.txt")
    aufruf(kern, "posteingang.einstellungen_setzen", ordner=[{"pfad": str(scans), "name": "Scans"}])
    abrufen(kern)
    e = aufruf(kern, "posteingang.liste")["eintraege"][0]
    assert e["vorschlag"]["akte_id"] == a["id"] and e["vorschlag"]["sicherheit"] == "hoch"
    voll = aufruf(kern, "posteingang.eintrag", eintrag_id=e["id"])
    assert "ohne Zusatz „RS“" in voll["akten"][0]["gruende"][0]["text"]
    assert all(v["akte_id"] != b["id"] for v in voll["akten"])  # „13/26“ steht nicht im Schreiben
    fristen = voll["daten_vorschlag"]["fristen"]
    termin = next(f for f in fristen if f["art"] == "termin")
    assert (termin["datum"], termin["uhrzeit"]) == ("2027-02-04", "10:30")
    frist = next(f for f in fristen if f["art"] == "frist" and f.get("datum"))
    assert (frist["titel"], frist["datum"]) == ("Berufungserwiderung", "2027-01-14")
    assert any(f.get("dauer", {}).get("anzahl") == 2 for f in fristen)  # „innerhalb von zwei Wochen nach Zustellung“


KLAGE = """Amtsgericht Freiburg im Breisgau

Klage

Ihr Zeichen 4/26

der Hainbuche Gartenbau GmbH gegen Herrn Tobias Lorenz
"""

VERFUEGUNG = """Landgericht Freiburg

Verfügung

Ihr Zeichen 4/26

Der Beklagte wird aufgefordert, binnen zwei Wochen nach Zustellung dieser Verfügung anzuzeigen,
ob er sich gegen die Klage verteidigen will.
"""


def test_zustellung_von_hand(kern, tmp_path):
    """Der Tag der Zustellung steht meist nicht im Schreiben (Umschlag, beA): Er wird von Hand erfasst."""
    a = aufruf(kern, "akten.anlegen", name="Hainbuche ./. Lorenz", aktenzeichen="4/26 RS")
    scans = tmp_path / "Scans"
    scans.mkdir()
    (scans / "Klage.txt").write_text(KLAGE, encoding="utf-8")
    (scans / "Verfuegung.txt").write_text(VERFUEGUNG, encoding="utf-8")
    alt(scans / "Klage.txt")
    alt(scans / "Verfuegung.txt")
    aufruf(kern, "posteingang.einstellungen_setzen", ordner=[{"pfad": str(scans), "name": "Scans"}])
    abrufen(kern)
    eintraege = {e["titel"]: e for e in aufruf(kern, "posteingang.liste")["eintraege"]}

    klage = aufruf(kern, "posteingang.eintrag", eintrag_id=eintraege["Klage.txt"]["id"])
    z = klage["daten_vorschlag"]["zustellung"]
    assert z["wichtig"] and z["grund"].startswith("Klage") and z["im_dokument"] is None

    vid = eintraege["Verfuegung.txt"]["id"]
    ohne = aufruf(kern, "posteingang.eintrag", eintrag_id=vid)
    frist = next(f for f in ohne["daten_vorschlag"]["fristen"] if f["art"] == "frist")
    assert frist["datum"] is None and ohne["daten_vorschlag"]["zustellung"]["wichtig"]
    mit = aufruf(kern, "posteingang.eintrag", eintrag_id=vid, akte_id=a["id"], zugestellt="2026-12-15")
    frist = next(f for f in mit["daten_vorschlag"]["fristen"] if f["art"] == "frist")
    assert frist["datum"] == "2026-12-29"  # zwei Wochen ab 15.12.2026 (Dienstag)
    assert frist["bezug_fundstelle"]["text"] == "Zustellung von Hand eingetragen"

    r = aufruf(kern, "posteingang.zuordnen", eintrag_id=vid, akte_id=a["id"], fristen=[frist],
               zugestellt={"datum": "2026-12-15", "vermerk": "beA (eEB)"})
    assert r["fehler"] == [] and "zugestellt am 15.12.2026" in r["eingetragen"]
    dok = aufruf(kern, "akten.dokumente", akte_id=a["id"])[0]
    meta = aufruf(kern, "akten.metadaten", dokument_id=dok["id"])
    assert meta["zugestellt"] == {"datum": "2026-12-15", "vermerk": "beA (eEB)"}
    assert any(v["feld"] == "zugestellt" for v in meta["verlauf"])
    # In den Details änderbar und löschbar.
    meta = aufruf(kern, "akten.metadaten_speichern", dokument_id=dok["id"], zugestellt={"datum": ""})
    assert meta["zugestellt"] == {"datum": None, "vermerk": ""}


def test_email_ordnerliste_mit_konto_und_treffer_ohne_datum(kern):
    """eM Client: list_email_folders braucht account_id; Suchtreffer ohne Datum werden nachgeladen."""
    aufruf(kern, "mail.einstellungen_setzen", aktiv=True, art="stdio", befehl=sys.executable,
           argumente=[str(SERVER), "--mcp-secret", "GEHEIM", "--ohne-datum"], geheimnis="GEHEIM")
    aufruf(kern, "mail.pruefen")
    r = aufruf(kern, "posteingang.mail_ordner")
    assert [(o["id"], o["name"], o["konto"]) for o in r["ordner"]] == [
        ("f1", "Inbox", "Kanzlei"), ("f2", "Inbox / Eingang", ""), ("Archiv", "Archiv", "Kanzlei")]
    aufruf(kern, "posteingang.einstellungen_setzen", email={"aktiv": True, "seit": "2026-12-01T09:00+01:00"})
    r = abrufen(kern)
    assert r["neu"] == 1 and r["email"]["gesehen"] == 1 and r["email"]["ohne_datum"] == 0


def test_email_nur_mit_tag_zaehlt_am_tag_des_einschaltens():
    from juracore.posteingang.abruf import _nach
    assert _nach("2026-12-20", "2026-12-20T19:30+01:00")
    assert not _nach("2026-12-19", "2026-12-20T19:30+01:00")
