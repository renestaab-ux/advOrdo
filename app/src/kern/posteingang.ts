// Posteingang: Eingänge aus überwachten Ordnern und dem E-Mail-Programm (Kern: juracore/posteingang).
import type { KalenderVorschlag } from "./akten";

export type PosteingangZustand = "neu" | "zugeordnet" | "abgelehnt";

export interface PosteingangZahlen {
  neu: number;
  zugeordnet: number;
  abgelehnt: number;
}

export interface PosteingangAbschnitt {
  nr: number;
  seite: number | null;
  text: string;
}

export interface PosteingangDatei {
  id: number;
  /** 1 = Hauptdokument (Datei bzw. E-Mail), danach die Anhänge. */
  nr: number;
  rolle: "datei" | "nachricht" | "anhang";
  dateiname: string;
  format: string;
  groesse: number;
  lesart: string | null;
  /** Nach dem Zuordnen: das Dokument in der Akte. */
  dokument_id: number | null;
  abschnitte?: PosteingangAbschnitt[];
  seiten?: number;
}

/** Wo ein Hinweis steht: Betreff/Dateiname/Absender (ort) oder Datei, Abschnitt und Seite, mit dem Satz. */
export interface PosteingangFund {
  ort?: string;
  datei?: number;
  dateiname?: string;
  abschnitt?: number;
  seite?: number | null;
  text?: string;
}

export interface AkteGrund {
  art: "aktenzeichen" | "gericht_az" | "beteiligter_az" | "name" | "email" | "datei" | "status";
  punkte: number;
  text: string;
  fundstelle?: PosteingangFund;
}

export interface AkteVorschlag {
  akte_id: number;
  name: string;
  aktenzeichen: string | null;
  punkte: number;
  sicherheit: "hoch" | "mittel" | "gering";
  gruende: AkteGrund[];
}

export interface PosteingangEintrag {
  id: number;
  quelle: "ordner" | "email";
  titel: string;
  absender: string | null;
  herkunft: string | null;
  pfad: string | null;
  datum: string | null;
  eingang_am: string;
  zustand: PosteingangZustand;
  akte_id: number | null;
  erledigt_am: string | null;
  grund: string | null;
  daten: { an?: string; uebersprungen?: { name: string; grund: string }[]; hinweise?: string[] };
  dateien: PosteingangDatei[];
  akte?: { name: string; aktenzeichen: string | null } | null;
  /** Nur in der Liste der neuen Eingänge: die am besten passende Akte. */
  vorschlag?: AkteVorschlag | null;
}

export interface PosteingangErkannt {
  wert: string;
  fundstelle: PosteingangFund;
}

export type PosteingangFrist = Omit<KalenderVorschlag, "dokument_id" | "dateiname" | "fundstelle"> & {
  datei: number;
  fundstelle: PosteingangFund & { abschnitt: number; text: string };
};

export interface DatenVorschlag {
  datum: PosteingangErkannt | null;
  dokumentart: PosteingangErkannt | null;
  gericht: PosteingangErkannt | null;
  aktenzeichen: PosteingangErkannt | null;
  zeichen_absender: PosteingangErkannt | null;
  fristen: PosteingangFrist[];
  /** Gerichtliches Aktenzeichen, das die gewählte Akte noch nicht kennt. */
  verfahren: { aktenzeichen: string; fundstelle: PosteingangFund; verfahren_id: number | null; verfahren: string | null } | null;
  /** Tag der Zustellung: meist nicht im Schreiben (Umschlag, beA), daher von Hand. */
  zustellung: { wichtig: boolean; grund: string | null; im_dokument: PosteingangErkannt | null };
}

/** Woher der Tag der Zustellung stammt (Auswahl im Kontrollfenster und in den Details). */
export const ZUSTELLUNG_VERMERKE = ["Umschlag", "beA (Empfangsbekenntnis)", "Empfangsbekenntnis (Papier)", "Laut Dokument", "Sonstiges"];

export interface PosteingangVoll extends PosteingangEintrag {
  akten: AkteVorschlag[];
  akte_gewaehlt: number | null;
  daten_vorschlag: DatenVorschlag;
}

export interface PosteingangOrdner {
  pfad: string;
  name: string;
  unterordner: boolean;
  nach_zuordnung: "liegen" | "verschieben";
}

export interface PosteingangEinstellungen {
  ordner: PosteingangOrdner[];
  email: {
    aktiv: boolean;
    ordner: { art: "posteingang" | "ordner"; id: string; name: string };
    seit: string | null;
    anzahl: number;
  };
  /** Minuten zwischen zwei Abrufen, solange advOrdo läuft; 0 = nur von Hand. */
  intervall: number;
}

export interface PosteingangAbruf {
  neu: number;
  wartet: number;
  fehler: { quelle: string; text: string }[];
  /** Was der E-Mail-Abruf gesehen hat (nur bei eingeschalteter E-Mail). */
  email?: { gesehen: number; ohne_datum: number; neueste: string | null; seit: string | null } | null;
  zahlen: PosteingangZahlen;
  stand: string;
}

/** Erklärt „Nichts Neues“ beim E-Mail-Abruf: wie viele Nachrichten im Ordner lagen und ab wann gezählt wird. */
export function emailStandText(r: PosteingangAbruf): string {
  const m = r.email;
  if (!m) return "";
  const zeit = (iso: string) =>
    iso.length === 10 ? iso.split("-").reverse().join(".") : new Date(iso).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
  if (m.gesehen === 0) return " Im E-Mail-Ordner wurde keine Nachricht gefunden.";
  const teile = [` Im E-Mail-Ordner ${m.gesehen === 1 ? "lag eine Nachricht" : `lagen ${m.gesehen} Nachrichten`}`];
  if (m.neueste) teile.push(`, die neueste vom ${zeit(m.neueste)}`);
  if (m.seit) teile.push(`; gezählt wird ab ${zeit(m.seit)}`);
  if (m.ohne_datum) teile.push(`; ${m.ohne_datum} ohne erkennbares Datum`);
  return teile.join("") + ".";
}

export interface PosteingangZuordnung {
  dokumente: { nr: number; dateiname: string; dokument_id: number; neu: boolean }[];
  eingetragen: string[];
  fehler: string[];
  verschoben: string | null;
  zahlen: PosteingangZahlen;
}

export const SICHERHEIT_TEXT: Record<AkteVorschlag["sicherheit"], string> = {
  hoch: "passt sicher",
  mittel: "passt wahrscheinlich",
  gering: "nur ein Hinweis",
};

/** Fundstelle kurz: „Betreff“, „Anhang Verfuegung.pdf, S. 2, Abschnitt 4“. */
export function fundText(f: PosteingangFund | undefined, mitDatei = true): string {
  if (!f) return "";
  if (f.ort && f.abschnitt == null) return f.ort === "Dateiname" && f.dateiname ? `Dateiname ${f.dateiname}` : f.ort;
  const teile = [
    mitDatei && f.dateiname ? f.dateiname : null,
    f.seite ? `S. ${f.seite}` : null,
    f.abschnitt != null ? `Abschnitt ${f.abschnitt}` : null,
  ];
  return teile.filter(Boolean).join(", ");
}

/** Ob ein Abruf fällig ist: Intervall in Minuten, 0 = nur von Hand. */
export function abrufFaellig(letzter: number | null, intervallMinuten: number, jetzt: number): boolean {
  if (intervallMinuten <= 0) return false;
  return letzter == null || jetzt - letzter >= intervallMinuten * 60_000;
}

/** Ob überhaupt eine Quelle eingerichtet ist. */
export function posteingangEingerichtet(e: PosteingangEinstellungen | null): boolean {
  return !!e && (e.ordner.length > 0 || e.email.aktiv);
}

/** Herkunft eines Eingangs für Listen: „E-Mail von …“ bzw. „Ordner Scans“. */
export function herkunftText(e: Pick<PosteingangEintrag, "quelle" | "absender" | "herkunft">): string {
  if (e.quelle === "email") return e.absender ? `E-Mail von ${e.absender}` : "E-Mail";
  return e.herkunft ? `Ordner ${e.herkunft}` : "Ordner";
}
