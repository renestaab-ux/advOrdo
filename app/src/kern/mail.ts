// E-Mail-Anbindung über MCP: Einstellungen, Werkzeuge und Suchtreffer (Kern: juracore/mailanbindung).

export type MailRolle = "suchen" | "lesen" | "anhaenge" | "anhang";

export interface MailWerkzeug {
  name: string;
  beschreibung: string;
  /** Kann etwas am Postfach ändern oder etwas verschicken: wird nie aufgerufen. */
  gesperrt: boolean;
}

export interface MailStand {
  aktiv: boolean;
  /** "stdio": Programm starten; "http": lokale Adresse (nur dieser Rechner). */
  art: "stdio" | "http";
  befehl: string;
  argumente: string[];
  adresse: string;
  /** Umgebungsvariable, über die das Programm das Geheimnis bekommt (eM Client: EMC_MCP_SECRET); leer: keine. */
  geheimnis_variable: string;
  zuordnung: Partial<Record<MailRolle, string | null>>;
  server: string;
  werkzeuge: MailWerkzeug[];
  geheimnis_gesetzt: boolean;
  geheimnis_ort: "schluesselbund" | "datei";
  rollen: { id: MailRolle; titel: string }[];
  platzhalter: string;
  verbunden?: boolean;
}

export interface MailTreffer {
  /** Die Felder, wie sie das E-Mail-Programm geliefert hat; gehen beim Übernehmen unverändert zurück. */
  roh: Record<string, unknown>;
  betreff: string;
  von: string;
  an: string;
  datum: string | null;
  vorschau: string;
}

export interface MailUebernahme {
  betreff: string;
  dokument_id?: number;
  neu?: boolean;
  fehler?: string;
  anhaenge: { name: string; dokument_id: number; neu: boolean }[];
  uebersprungen: { name: string; grund: string }[];
}

/** Argumente als eine Zeile: Teile mit Leerzeichen in Anführungszeichen. */
export function argumenteAlsText(argumente: string[]): string {
  return argumente.map((a) => (/\s/.test(a) ? `"${a}"` : a)).join(" ");
}

/** Datum eines Treffers kurz: „01.12.2026, 09:30“. */
export function mailDatum(iso: string | null): string {
  if (!iso) return "";
  const [tag, zeit] = iso.split("T");
  const [j, m, t] = tag.split("-");
  return `${t}.${m}.${j}` + (zeit ? `, ${zeit.slice(0, 5)}` : "");
}
