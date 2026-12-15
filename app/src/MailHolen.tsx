import { useState } from "react";
import Dialog from "./Dialog";
import { MailTreffer, MailUebernahme, kern, kernImHintergrund, mailDatum } from "./kern";

/**
 * Akte → „+ E-Mail“: im E-Mail-Programm suchen (vorbelegt mit dem Aktenzeichen) und gewählte Nachrichten samt
 * Anhängen als Dokumente übernehmen. Die Nachricht steht danach im Ordner „E-Mail“, Anhänge in „E-Mail/Anhänge“;
 * Fristen daraus schlägt der Reiter „Fristen“ wie bei jedem Dokument vor.
 */
export default function MailHolen({
  akteId,
  suchvorschlag,
  onFertig,
  onSchliessen,
}: {
  akteId: number;
  suchvorschlag: string;
  onFertig: (ergebnisse: MailUebernahme[]) => void;
  onSchliessen: () => void;
}) {
  const [text, setText] = useState(suchvorschlag);
  const [treffer, setTreffer] = useState<MailTreffer[] | null>(null);
  const [gewaehlt, setGewaehlt] = useState<Set<number>>(new Set());
  const [anhaenge, setAnhaenge] = useState(true);
  const [hinweis, setHinweis] = useState<string | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [laeuft, setLaeuft] = useState<string | null>(null);

  async function suchen() {
    if (!text.trim()) return;
    setFehler(null);
    setHinweis(null);
    setLaeuft("Suche im E-Mail-Programm …");
    try {
      const r = await kern<{ treffer: MailTreffer[]; hinweis: string | null }>("mail.suchen", { text, limit: 25 });
      setTreffer(r.treffer);
      setGewaehlt(new Set());
      setHinweis(r.treffer.length === 0 ? (r.hinweis ? `Antwort des E-Mail-Programms: ${r.hinweis}` : "Keine E-Mails gefunden.") : null);
    } catch (e) {
      setFehler(String(e));
    } finally {
      setLaeuft(null);
    }
  }

  async function uebernehmen() {
    if (!treffer || gewaehlt.size === 0) return;
    setFehler(null);
    setLaeuft(`Übernehme ${gewaehlt.size === 1 ? "die E-Mail" : `${gewaehlt.size} E-Mails`} …`);
    try {
      const r = await kernImHintergrund<{ ergebnisse: MailUebernahme[] }>("mail.uebernehmen", {
        akte_id: akteId,
        nachrichten: [...gewaehlt].sort((a, b) => a - b).map((i) => treffer[i].roh),
        mit_anhaengen: anhaenge,
      });
      onFertig(r.ergebnisse);
    } catch (e) {
      setFehler(String(e));
      setLaeuft(null);
    }
  }

  function umschalten(i: number) {
    const neu = new Set(gewaehlt);
    if (neu.has(i)) neu.delete(i);
    else neu.add(i);
    setGewaehlt(neu);
  }

  return (
    <Dialog label="E-Mail in die Akte holen" className="rueckfrage mail-holen" onSchliessen={laeuft ? undefined : onSchliessen}>
      <strong>E-Mail in die Akte holen</strong>
      <form
        className="mail-suche"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          void suchen();
        }}
      >
        <input
          type="search"
          value={text}
          autoFocus
          aria-label="Suche im E-Mail-Programm"
          placeholder="Aktenzeichen oder Stichwort; von:, an:, betreff: grenzen ein"
          onChange={(e) => setText(e.target.value)}
        />
        <button type="submit" disabled={!!laeuft || !text.trim()}>
          Suchen
        </button>
      </form>
      {treffer && treffer.length > 0 && (
        <div className="mail-treffer">
          <table className="dokumente">
            <thead>
              <tr>
                <th aria-label="Auswahl" />
                <th>Datum</th>
                <th>Von</th>
                <th>Betreff</th>
              </tr>
            </thead>
            <tbody>
              {treffer.map((t, i) => (
                <tr key={i} onClick={() => umschalten(i)}>
                  <td>
                    <input
                      type="checkbox"
                      checked={gewaehlt.has(i)}
                      aria-label={`„${t.betreff}“ übernehmen`}
                      onChange={() => umschalten(i)}
                      onClick={(e) => e.stopPropagation()}
                    />
                  </td>
                  <td>{mailDatum(t.datum)}</td>
                  <td>{t.von}</td>
                  <td>
                    {t.betreff}
                    {t.vorschau && <div className="vorschau">{t.vorschau}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {hinweis && <p className="hinweis">{hinweis}</p>}
      <label className="schalter-zeile">
        <input type="checkbox" checked={anhaenge} onChange={(e) => setAnhaenge(e.target.checked)} />
        Anhänge mitnehmen (PDF, Word, Text; andere Formate werden übersprungen)
      </label>
      {laeuft && <p className="status" role="status">{laeuft}</p>}
      {fehler && <p className="fehler" role="alert">{fehler}</p>}
      <div className="aktionen">
        <button onClick={uebernehmen} disabled={!!laeuft || gewaehlt.size === 0}>
          {gewaehlt.size > 1 ? `${gewaehlt.size} E-Mails übernehmen` : "Übernehmen"}
        </button>
        <button className="zweitrangig" onClick={onSchliessen} disabled={!!laeuft}>
          Abbrechen
        </button>
      </div>
    </Dialog>
  );
}

/** Kurzer Bericht nach dem Übernehmen, für die Meldung in der Akte. */
export function mailBericht(ergebnisse: MailUebernahme[]): { meldung: string; fehler: string | null } {
  const gut = ergebnisse.filter((e) => e.dokument_id != null);
  const anhaenge = gut.reduce((n, e) => n + e.anhaenge.length, 0);
  const uebersprungen = ergebnisse.flatMap((e) => e.uebersprungen.map((u) => `${u.name} (${u.grund})`));
  const schonDa = gut.filter((e) => e.neu === false).length;
  let meldung =
    `${gut.length === 1 ? "1 E-Mail" : `${gut.length} E-Mails`} übernommen` +
    (anhaenge ? `, dazu ${anhaenge === 1 ? "1 Anhang" : `${anhaenge} Anhänge`}` : "") +
    (schonDa ? ` (${schonDa} schon in der Akte)` : "") +
    ". Fristen und Termine daraus findest du im Reiter „Fristen“ unter „Vorschläge aus Dokumenten“.";
  if (uebersprungen.length) meldung += ` Nicht übernommen: ${uebersprungen.join(", ")}.`;
  const fehler = ergebnisse.filter((e) => e.fehler).map((e) => `${e.betreff}: ${e.fehler}`);
  return { meldung, fehler: fehler.length ? `Nicht übernommen:\n${fehler.join("\n")}` : null };
}
