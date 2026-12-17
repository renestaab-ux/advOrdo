import { describe, expect, it } from "vitest";
import { abrufFaellig, fundText, herkunftText, posteingangEingerichtet } from "./posteingang";

describe("Posteingang", () => {
  it("Fundstelle kurz", () => {
    expect(fundText({ ort: "Betreff", text: "Ihr Zeichen 12/26" })).toBe("Betreff");
    expect(fundText({ ort: "Dateiname", dateiname: "Scan.pdf" })).toBe("Dateiname Scan.pdf");
    expect(fundText({ datei: 2, dateiname: "Verfuegung.pdf", abschnitt: 4, seite: 2 })).toBe(
      "Verfuegung.pdf, S. 2, Abschnitt 4",
    );
    expect(fundText({ abschnitt: 3, seite: null }, false)).toBe("Abschnitt 3");
    expect(fundText(undefined)).toBe("");
  });

  it("Abruf fällig nach dem Intervall, nie bei „nur von Hand“", () => {
    expect(abrufFaellig(null, 5, 1000)).toBe(true);
    expect(abrufFaellig(0, 5, 4 * 60_000)).toBe(false);
    expect(abrufFaellig(0, 5, 5 * 60_000)).toBe(true);
    expect(abrufFaellig(null, 0, 1000)).toBe(false);
  });

  it("Herkunft und Einrichtung", () => {
    expect(herkunftText({ quelle: "email", absender: "AG Augsburg <p@ag.example>", herkunft: "Posteingang" })).toBe(
      "E-Mail von AG Augsburg <p@ag.example>",
    );
    expect(herkunftText({ quelle: "ordner", absender: null, herkunft: "Scans" })).toBe("Ordner Scans");
    const leer = { ordner: [], email: { aktiv: false, ordner: { art: "posteingang" as const, id: "", name: "" }, seit: null, anzahl: 30 }, intervall: 5 };
    expect(posteingangEingerichtet(leer)).toBe(false);
    expect(posteingangEingerichtet({ ...leer, email: { ...leer.email, aktiv: true } })).toBe(true);
    expect(posteingangEingerichtet(null)).toBe(false);
  });
});
