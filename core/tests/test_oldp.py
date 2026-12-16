"""Open Legal Data über MCP: Aufruf, Treffer, Volltext, Online prüfen, Recherche.

Die Antworten in ``fixtures/oldp`` sind echte Antworten des Servers vom 16.12.2026 (Texte gekürzt); die Tests laufen
ohne Netz und verbrauchen kein Kontingent.
"""

from __future__ import annotations

import email.message
import io
import json
import urllib.error
from pathlib import Path

import pytest

from juracore import db, netzprotokoll, rpc
from juracore.dokumente import akte, urteile
from juracore.rechtsprechung import oldp, online, recherche, verzeichnis

FIXTURES = Path(__file__).parent / "fixtures" / "oldp"


def _fixture(name: str) -> dict:
    inhalt = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    inhalt.pop("_hinweis", None)
    return inhalt


class _Antwort(io.BytesIO):
    def __init__(self, daten: bytes, art: str = "application/json") -> None:
        super().__init__(daten)
        self.headers = email.message.Message()
        self.headers["Content-Type"] = art
        self.status = 200


class Server:
    """Ein MCP-Server zum Testen: beantwortet ``tools/call`` mit Fixtures und merkt sich die Anfragen."""

    def __init__(self, antworten: dict[str, object], sse: bool = False) -> None:
        self.antworten = antworten
        self.anfragen: list[tuple[str, dict, dict]] = []
        self.sse = sse

    def __call__(self, anfrage, timeout=None):
        assert anfrage.full_url == oldp.MCP_ADRESSE and anfrage.get_method() == "POST"
        nachricht = json.loads(anfrage.data)
        assert nachricht["method"] == "tools/call"
        name, argumente = nachricht["params"]["name"], nachricht["params"]["arguments"]
        self.anfragen.append((name, argumente, dict(anfrage.header_items())))
        antwort = self.antworten[name]
        if isinstance(antwort, Exception):
            raise antwort
        text = antwort if isinstance(antwort, str) else json.dumps(antwort, ensure_ascii=False, indent=2)
        rpc_antwort = {"jsonrpc": "2.0", "id": nachricht["id"],
                       "result": {"content": [{"type": "text", "text": text}], "isError": False}}
        daten = json.dumps(rpc_antwort, ensure_ascii=False).encode("utf-8")
        if self.sse:
            return _Antwort(b"event: message\ndata: " + daten + b"\n\n", "text/event-stream")
        return _Antwort(daten)


@pytest.fixture
def akten(tmp_path):
    con = akte.oeffne(tmp_path / "akten.sqlite")
    yield con
    con.close()


@pytest.fixture
def wissen(tmp_path):
    con = db.oeffne(tmp_path / "wissen.sqlite")
    yield con
    con.close()


@pytest.fixture
def server(monkeypatch):
    def einrichten(antworten: dict, sse: bool = False) -> Server:
        s = Server(antworten, sse)
        monkeypatch.setattr(oldp.urllib.request, "urlopen", s)
        return s
    oldp.setze_token_quelle(lambda: None)
    yield einrichten
    oldp.setze_token_quelle(lambda: None)


# --- Aufruf ----------------------------------------------------------------------------------------


def test_aufruf_sendet_json_rpc_ohne_leere_argumente(server):
    s = server({"filter_cases": _fixture("filter_cases_olg_muenchen.json")})
    treffer, gesamt, weitere = oldp.suche_aktenzeichen("14  U 2300/25 e")
    name, argumente, kopf = s.anfragen[0]
    assert name == "filter_cases"
    assert argumente == {"file_number": "14 U 2300/25 e", "limit": 50, "offset": 0}
    assert kopf["Accept"] == "application/json, text/event-stream" and "Authorization" not in kopf
    assert kopf["Mcp-protocol-version"] == oldp.PROTOKOLL
    assert (gesamt, weitere) == (1, False)
    t = treffer[0]
    assert (t["quelle"], t["doknr"], t["gericht"], t["datum"], t["aktenzeichen"], t["doktyp"]) == (
        "oldp", "385305", "OLG München", "2025-12-18", "14 U 2300/25 e", "Urteil")
    assert t["link"] == "https://de.openlegaldata.io/case/olgmuen-2025-12-18-14-u-230025-e"
    assert t["ecli"] is None


def test_token_geht_im_kopf_mit(server):
    s = server({"whoami": _fixture("whoami.json")})
    oldp.setze_token_quelle(lambda: " abc123 ")
    k = oldp.kontingent()
    assert s.anfragen[0][2]["Authorization"] == "Token abc123"
    assert (k["angemeldet"], k["grenze"], k["frei"], k["fenster_sekunden"]) == (False, 500, 488, 3600)


def test_antwort_als_sse(server):
    server({"list_courts": _fixture("list_courts_muenchen.json")}, sse=True)
    g = oldp.gericht_aufloesen("OLG München")
    assert (g["name"], g["kurz"], g["code"], g["slug"]) == ("Oberlandesgericht München", "OLG München", "OLGMUEN",
                                                            "olgmuen")


def test_fehler_des_werkzeugs_wird_meldung(server):
    server({"search_cases": _fixture("fehler_sortierung.json"), "list_courts": {"total": 0, "results": []}})
    with pytest.raises(oldp.OldpFehler, match="Invalid sort"):
        oldp.rufe_json("search_cases", {"query": "x", "sort": "foo"})
    with pytest.raises(oldp.OldpFehler, match="kein Gericht „Hogwarts“"):
        oldp.gericht_aufloesen("Hogwarts")
    with pytest.raises(ValueError, match="Unbekannte Sortierung"):
        oldp.suche_volltext("x", sortierung="neueste")


def test_kontingent_und_token_fehler(server):
    kopf = email.message.Message()
    kopf["Retry-After"] = "1800"
    s = server({"get_case": urllib.error.HTTPError(oldp.MCP_ADRESSE, 429, "Too Many Requests", kopf, None)})
    with pytest.raises(oldp.OldpFehler, match="Kontingent .* erschöpft .*30 Minuten.*API-Token"):
        oldp.lade("1")
    s.antworten["get_case"] = urllib.error.HTTPError(oldp.MCP_ADRESSE, 401, "Unauthorized", email.message.Message(),
                                                     None)
    with pytest.raises(oldp.OldpFehler, match="verlangt .* ein Konto"):
        oldp.lade("1")
    oldp.setze_token_quelle(lambda: "falsch")
    with pytest.raises(oldp.OldpFehler, match="Token abgelehnt"):
        oldp.lade("1")
    s.antworten["get_case"] = urllib.error.HTTPError(oldp.MCP_ADRESSE, 502, "Bad Gateway", email.message.Message(),
                                                     None)
    with pytest.raises(urllib.error.HTTPError):  # Störung beim Anbieter: wie bei den anderen Quellen
        oldp.lade("1")


def test_nur_lesende_werkzeuge():
    with pytest.raises(ValueError, match="submit_feedback"):
        oldp.rufe("submit_feedback", {"category": "other", "message": "x" * 30})
    with pytest.raises(ValueError, match="Ungültige Nummer"):
        oldp.lade("../1")


def test_netzprotokoll_nennt_zweck_und_argumente(server):
    s = server({"filter_cases": _fixture("filter_cases_leer.json")})
    oldp.suche_aktenzeichen("7 U 1/23")
    # Die Anfrage selbst wird hier nicht gesendet; geprüft wird, was kennzeichnen anhängt.
    anfrage = oldp.urllib.request.Request(oldp.MCP_ADRESSE, data=b"{}")
    netzprotokoll.kennzeichnen(anfrage, "x", oldp._gesendet("filter_cases", s.anfragen[0][1]))
    assert netzprotokoll.gesendet(anfrage) == "MCP filter_cases: file_number=7 U 1/23; limit=50"


# --- Gerichte und Normen ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang, kurz", [
    ("Bundesgerichtshof", "BGH"), ("Oberlandesgericht München", "OLG München"), ("Landgericht München I", "LG München I"),
    ("Amtsgericht Saarburg", "AG Saarburg"), ("Landesarbeitsgericht Hamm", "LAG Hamm"),
    ("Verwaltungsgericht München", "VG München"), ("Oberverwaltungsgericht Nordrhein-Westfalen", "OVG Nordrhein-Westfalen"),
    ("Kammergericht", "KG"), ("Schiedsgericht X", "Schiedsgericht X")])
def test_kurzname(lang, kurz):
    assert oldp.kurzname(lang) == kurz


@pytest.mark.parametrize("eingabe, erwartet", [
    ("§ 536 BGB", ("bgb", "536")), ("536 BGB", ("bgb", "536")), ("§ 573c BGB", ("bgb", "573c")),
    ("§§ 823 ff. BGB", ("bgb", "823")), ("§ 823 Abs. 1 Satz 1 BGB", ("bgb", "823")),
    ("Art. 14 GG", ("gg", "art-14")), ("Artikel 12 Abs. 1 GG", ("gg", "art-12")), ("§ 44 SGB X", ("sgb-x", "44")),
    ("BGB", None), ("§ 536", None), ("", None)])
def test_norm_lesen(eingabe, erwartet):
    assert oldp.norm_lesen(eingabe) == erwartet


# --- Treffer der Volltextsuche ---------------------------------------------------------------------


def test_volltextsuche(server):
    s = server({"search_cases": _fixture("search_cases.json")})
    treffer, gesamt = oldp.suche_volltext("Mietminderung Schimmel", norm=("bgb", "536"), von="2015-01-01",
                                          sortierung="most_cited", gerichte={"AGSAARB": "AG Saarburg"})
    assert s.anfragen[0][1] == {"query": "Mietminderung Schimmel", "start_date": "2015-01-01", "cited_law_book": "bgb",
                                "cited_law_section": "536", "sort": "most_cited", "limit": 50}
    assert gesamt == 62
    assert [(t["gericht"], t["aktenzeichen"], t["doktyp"]) for t in treffer] == [
        ("AG Saarburg", "5a C 199/15", "Urteil"), ("BGH", "VIII ZR 68/17", "Urteil")]
    assert treffer[0]["ausschnitt"].startswith("Im Kinderzimmer, Elternschlafzimmer, Flur und Badezimmer habe sich "
                                               "Schimmel gebildet. … Auflg.")
    assert treffer[1]["ausschnitt"].startswith("Tenor Auf die Revision der Klägerin")
    # Unbekanntes Kürzel: Stufe mit Kürzel; ohne Suchwort geht „*“ hinaus
    treffer, _ = oldp.suche_volltext(norm=("bgb", "536"))
    assert treffer[0]["gericht"] == "AG (AGSAARB)" and s.anfragen[1][1]["query"] == "*"


# --- Volltext --------------------------------------------------------------------------------------


def _daten(name: str) -> bytes:
    return json.dumps(_fixture(name), ensure_ascii=False).encode("utf-8")


def test_volltext_bgh():
    v = oldp.lies(_daten("get_case_bgh.json"))
    assert (v.doknr, v.gericht, v.datum, v.aktenzeichen, v.doktyp) == (
        "527423", "BGH", "2026-07-07", "VIII ZR 329/25", "Beschluss")
    assert v.titel == "BGH, Beschluss vom 7. Juli 2026 - VIII ZR 329/25"
    assert [a.teil for a in v.absaetze[:3]] == ["tenor"] * 3
    assert v.randnummern == [1, 2]
    gruende = [a for a in v.absaetze if a.teil == "gruende"]
    assert gruende[0].text == "I." and gruende[0].rn is None
    assert gruende[1].text.startswith("Der Kläger ist ein in die Liste qualifizierter Einrichtungen")
    assert gruende[2].text.endswith("trotz einer Gegenvorstellung der Beklagten festgehalten.")
    assert gruende[3].rn is None and gruende[3].text.split("\n") == [
        "Dr. Bünger", "Wiegand", "Dr. Matussek", "Dr. Böhm", "Kretschmann"]


def test_volltext_amtsgericht_mit_tabelle():
    v = oldp.lies(_daten("get_case_ag_saarburg.json"))
    assert (v.gericht, v.aktenzeichen, v.titel) == ("AG Saarburg", "5a C 199/15", None)
    assert all("Diese Entscheidung zitiert" not in a.text for a in v.absaetze)
    assert [a.text[:2] for a in v.absaetze if a.teil == "tenor"] == ["1.", "2.", "3.", "4."]
    # Tabellenzahlen („100“, „40 - 8,33 % -“) sind keine Randnummern; die Lücke 33–35 im Auszug wird hingenommen
    assert v.randnummern == [1, 2, 30, 31, 32, 36, 37]
    rn31 = next(a for a in v.absaetze if a.rn == 31)
    assert rn31.teil == "entscheidungsgruende"
    assert rn31.text.startswith("Wohnwert absolut -\n") and rn31.text.endswith("(gerundet 110,00 €)")


def test_volltext_ohne_ueberschriften_und_kaputt():
    daten = json.dumps({"id": 1, "court": {"name": "Landgericht Augsburg"}, "file_number": "1 O 1/25",
                        "date": "2025-01-02", "type": "Urteil", "content": "1 Erster Absatz.\n2 Zweiter Absatz."})
    v = oldp.lies(daten.encode())
    assert v.gericht == "LG Augsburg" and [(a.teil, a.rn) for a in v.absaetze] == [("gruende", 1), ("gruende", 2)]
    with pytest.raises(ValueError, match="kein lesbares JSON"):
        oldp.lies(b"<html>")
    with pytest.raises(ValueError, match="content"):
        oldp.lies(b'{"error": "Case not found."}')


def test_lade_archiviert_antwort_unveraendert(server, tmp_path):
    s = server({"get_case": _fixture("get_case_bgh.json")})
    daten = oldp.lade("527423")
    assert s.anfragen[0][1] == {"case_id": 527423}
    assert json.loads(daten)["file_number"] == "VIII ZR 329/25"
    s.antworten["get_case"] = {"error": "Case not found. Provide a valid case_id or slug."}
    with pytest.raises(oldp.OldpFehler, match="Case not found"):
        oldp.lade("9")


# --- Online prüfen ---------------------------------------------------------------------------------


def test_online_pruefen_bewertet_treffer():
    treffer = oldp.lies_liste(_fixture("filter_cases_olg_muenchen.json"))[0]
    belegt = online.bewerte(online.OLDP, "OLG München", "14 U 2300/25 e", "2025-12-18", treffer)
    assert belegt["status"] == verzeichnis.BELEGT
    assert belegt["hinweis"] == "OLG München, Urteil vom 18.12.2025 – 14 U 2300/25 e (Open Legal Data)."
    abweichend = online.bewerte(online.OLDP, "OLG München", "14 U 2300/25 e", "2025-12-19", treffer)
    assert abweichend["status"] == verzeichnis.ABWEICHEND
    leer = online.bewerte(online.OLDP, "LG Hamm", "1 O 1/25", None, [])
    assert leer["status"] == verzeichnis.NICHT_GEFUNDEN and "Open Legal Data nicht gefunden" in leer["hinweis"]


AG_ZITAT = "AG Saarburg, Urteil vom 07.09.2016 – 5a C 199/15"


def test_zitat_einer_akte_online_pruefen_und_volltext_laden(akten, con, tmp_path, server):
    a = akte.akte_anlegen(akten, "Schimmel")
    (tmp_path / "klage.md").write_text(f"Die Minderung ist angemessen ({AG_ZITAT}, Rn. 31).", encoding="utf-8")
    akte.importiere(akten, con, a["id"], tmp_path / "klage.md", tmp_path / "ablage", ocr=False)
    vorher = akte.rechtsprechung(akten, con, a["id"], online_quellen={"bayern", "oldp"})
    assert [(g["status"], g["online_offen"]) for g in vorher] == [(verzeichnis.AUSSERHALB, "oldp")]

    s = server({"filter_cases": {"total": 1, "offset": 0, "limit": 20, "has_more": False, "results": [
        {"id": 89303, "slug": "ag-saarburg-2016-09-07-5a-c-19915", "file_number": "5a C 199/15",
         "date": "2016-09-07", "court_name": "Amtsgericht Saarburg", "court_slug": "ag-saarburg", "type": "Urteil",
         "ecli": "ECLI:DE:AGSAARB:2016:0907.5AC199.15.0A"}]},
        "get_case": _fixture("get_case_ag_saarburg.json")})
    ergebnis = online.pruefe(con, vorher, {"bayern", "oldp"})
    assert ergebnis["geprueft"] == [{"zitat": vorher[0]["zitat"], "quelle": "Open Legal Data", "status": "belegt"}]
    assert s.anfragen[0][1]["file_number"] == "5a C 199/15"
    akte.urteilszitate_neu_pruefen(akten, con, a["id"])
    g = akte.rechtsprechung(akten, con, a["id"], online_quellen={"bayern", "oldp"})[0]
    assert g["status"] == verzeichnis.BELEGT and "(Open Legal Data)" in g["hinweis"]

    geladen = urteile.volltexte_laden(akten, con, a["id"], tmp_path / "archiv")
    assert geladen == {"geladen": [g["zitat"]], "fehler": []}
    u = urteile.liste(akten, a["id"])[0]
    assert (u["quelle"], u["herkunft"], u["doknr"], u["dateiname"]) == (
        "oldp", "openlegaldata.io", "89303", "oldp-89303.json")
    assert 31 in urteile.randnummern(akten, u["id"])
    archiviert = list((tmp_path / "archiv" / "RECHTSPRECHUNG" / "oldp").glob("*.json"))
    assert len(archiviert) == 1 and json.loads(archiviert[0].read_bytes())["id"] == 89303


# --- Recherche -------------------------------------------------------------------------------------


def test_recherche(server, wissen):
    s = server({"list_courts": _fixture("list_courts_muenchen.json"), "search_cases": _fixture("search_cases.json"),
                "filter_cases": {"total": 74, "offset": 0, "limit": 50, "has_more": True,
                                 "results": _fixture("filter_cases_olg_muenchen.json")["results"]},
                "get_case": _fixture("get_case_bgh.json")})
    r = recherche.Recherche(wissen)
    with pytest.raises(ValueError, match="ausgeschaltet"):
        r.suche("oldp", {"volltext": "x"})
    with pytest.raises(ValueError, match="Bitte Gericht"):
        r.suche("oldp", {}, oldp_an=True)
    with pytest.raises(ValueError, match="nicht lesbar"):
        r.suche("oldp", {"norm": "Mietrecht"}, oldp_an=True)

    e = r.suche("oldp", {"gericht": "OLG München", "volltext": "Auskunft", "norm": "Art. 15 DSGVO",
                         "sortierung": "date"}, oldp_an=True)
    assert [n for n, *_ in s.anfragen] == ["list_courts", "search_cases"]
    assert s.anfragen[1][1] == {"query": "Auskunft", "court_code": "OLGMUEN", "cited_law_book": "dsgvo",
                                "cited_law_section": "art-15", "sort": "date", "limit": 50}
    assert e["weitere"] is False and e["hinweis"] == "Gericht: Oberlandesgericht München"

    # Gericht schon aufgelöst; ohne Volltext und Norm: filter_cases mit Weiterblättern
    e = r.suche("oldp", {"gericht": "olg münchen", "von": "2025-12-01"}, oldp_an=True)
    assert [n for n, *_ in s.anfragen][2:] == ["filter_cases"]
    assert s.anfragen[2][1] == {"court_slug": "olgmuen", "date_after": "2025-12-01", "limit": 50, "offset": 0}
    assert (e["gesamt"], e["weitere"]) == (74, True)
    r.weiter("oldp")
    assert s.anfragen[3][1]["offset"] == 1

    vorschau = urteile.vorschau(r.daten("oldp", "527423"), "oldp")
    assert vorschau["herkunft"] == "openlegaldata.io" and vorschau["aktenzeichen"] == "VIII ZR 329/25"


def test_rpc_einstellungen_und_token(tmp_path, monkeypatch):
    from juracore import schluesselbund

    monkeypatch.setenv("JURACORE_SCHLUESSELBUND", "aus")
    schluesselbund.setze_bund(None)
    kern = rpc.Kern(tmp_path / "wissensbasis.sqlite", tmp_path / "archiv")
    assert kern.methoden["rechtsprechung.oldp"]() == {"aktiv": False, "token": False}
    assert kern.methoden["rechtsprechung.oldp_setzen"](aktiv=True, token=" geheim ") == {"aktiv": True, "token": True}
    assert oldp._token_quelle() == "geheim"
    assert kern.methoden["rechtsprechung.quellen"]() == {"neuris": False, "oldp": True}
    assert kern.methoden["rechtsprechung.oldp_setzen"](token_loeschen=True) == {"aktiv": True, "token": False}
    assert oldp._token_quelle() is None
    oldp.setze_token_quelle(lambda: None)


def test_diagnose(tmp_path, server):
    s = server({"whoami": _fixture("whoami.json")})
    kern = rpc.Kern(tmp_path / "wissensbasis.sqlite", tmp_path / "archiv")
    oldp.setze_token_quelle(lambda: None)
    assert kern.methoden["diagnose.pruefen"](pruef_id="oldp")["stand"] == "aus"
    online.einstellungen_setzen(kern.quellen_datei, oldp_an=True)
    kern.diagnose_oeffnen = s
    e = kern.methoden["diagnose.pruefen"](pruef_id="oldp")
    assert e["stand"] == "ok" and "Frei: 488 von 500 Anfragen je Stunde" in e["details"]
