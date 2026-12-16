import { describe, expect, it } from "vitest";
import { argumenteAlsText, mailDatum } from "./mail";

describe("E-Mail-Anbindung", () => {
  it("setzt Argumente mit Leerzeichen in Anführungszeichen", () => {
    expect(argumenteAlsText(["--mcp-secret", "{geheimnis}", "C:\\Program Files\\x"])).toBe(
      '--mcp-secret {geheimnis} "C:\\Program Files\\x"',
    );
  });
  it("zeigt das Datum deutsch", () => {
    expect(mailDatum("2026-12-01T09:30+01:00")).toBe("01.12.2026, 09:30");
    expect(mailDatum("2026-12-01")).toBe("01.12.2026");
    expect(mailDatum(null)).toBe("");
  });
});
