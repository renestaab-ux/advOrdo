import { useEffect, useState } from "react";
import {
  PosteingangAbruf,
  PosteingangEinstellungen,
  PosteingangZahlen,
  abrufFaellig,
  istDesktop,
  kern,
  kernImHintergrund,
} from "./kern";

/**
 * Regelmäßiger Abruf des Posteingangs, solange advOrdo läuft (Intervall unter Einstellungen → Posteingang).
 * Der Abruf läuft im Hintergrund des Kerns und ohne Warteanzeige; „Jetzt abrufen“ zeigt sie. Startseite und
 * Kontrollfenster melden sich hier an und bekommen Zahlen und den letzten Abruf.
 */

export interface PosteingangStand {
  zahlen: PosteingangZahlen | null;
  letzter: PosteingangAbruf | null;
  laeuft: boolean;
  fehler: string | null;
}

let stand: PosteingangStand = { zahlen: null, letzter: null, laeuft: false, fehler: null };
const beobachter = new Set<(s: PosteingangStand) => void>();
let letzterAbruf: number | null = null;

function setzen(neu: Partial<PosteingangStand>) {
  stand = { ...stand, ...neu };
  beobachter.forEach((f) => f(stand));
}

/** Zahlen neu laden, z. B. nach Zuordnen oder Ablehnen. */
export async function posteingangZahlen(): Promise<void> {
  if (!istDesktop) return;
  try {
    setzen({ zahlen: await kern<PosteingangZahlen>("posteingang.zahlen") });
  } catch {
    // Kern nicht erreichbar: alte Zahlen bleiben stehen
  }
}

/** Ordner und E-Mail-Programm jetzt durchsehen. ``still``: ohne Warteanzeige (regelmäßiger Abruf). */
export async function posteingangAbrufen(still = false): Promise<PosteingangAbruf | null> {
  if (!istDesktop || stand.laeuft) return null;
  setzen({ laeuft: true, fehler: null });
  letzterAbruf = Date.now();
  try {
    const r = await kernImHintergrund<PosteingangAbruf>("posteingang.abrufen", {}, { still });
    setzen({ letzter: r, zahlen: r.zahlen, laeuft: false });
    return r;
  } catch (f) {
    setzen({ laeuft: false, fehler: String(f) });
    return null;
  }
}

/** Stand des Posteingangs für die Oberfläche; lädt beim ersten Mal die Zahlen. */
export function usePosteingangStand(): PosteingangStand {
  const [s, setS] = useState(stand);
  useEffect(() => {
    beobachter.add(setS);
    setS(stand);
    if (stand.zahlen == null) void posteingangZahlen();
    return () => {
      beobachter.delete(setS);
    };
  }, []);
  return s;
}

/** In der App einmal einbinden: ruft im eingestellten Intervall ab; bei einem Umgebungswechsel neu. */
export function usePosteingangAbruf(umgebung: string | undefined) {
  useEffect(() => {
    if (!istDesktop || umgebung === undefined) return;
    let aus = false;
    let intervall = 0;
    letzterAbruf = null;
    setzen({ zahlen: null, letzter: null });
    void posteingangZahlen();
    async function einstellungen() {
      try {
        const e = await kern<PosteingangEinstellungen>("posteingang.einstellungen");
        intervall = e.ordner.length > 0 || e.email.aktiv ? e.intervall : 0;
      } catch {
        intervall = 0;
      }
    }
    async function pruefen() {
      await einstellungen();
      if (!aus && abrufFaellig(letzterAbruf, intervall, Date.now())) await posteingangAbrufen(true);
    }
    // Kurz nach dem Start einmal, danach jede Minute nachsehen, ob das Intervall um ist.
    const start = window.setTimeout(() => void pruefen(), 5000);
    const takt = window.setInterval(() => void pruefen(), 60_000);
    return () => {
      aus = true;
      window.clearTimeout(start);
      window.clearInterval(takt);
    };
  }, [umgebung]);
}
