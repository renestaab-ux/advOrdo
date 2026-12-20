import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { Zitatbereich, ZitateSchalter, useZitateZeigen } from "./Belege";
import {
  Akte,
  AkteVorschlag,
  PosteingangFrist,
  DatenVorschlag,
  ZUSTELLUNG_VERMERKE,
  PosteingangEintrag,
  PosteingangFund,
  PosteingangVoll,
  PosteingangZahlen,
  PosteingangZuordnung,
  PosteingangZustand,
  SICHERHEIT_TEXT,
  akteTitel,
  datumLang,
  fundText,
  herkunftText,
  kern,
  mailDatum,
  zeitpunkt,
  emailStandText,
} from "./kern";
import { posteingangAbrufen, posteingangZahlen, usePosteingangStand } from "./posteingangAbruf";

const ZUSTAENDE: { id: PosteingangZustand; titel: string }[] = [
  { id: "neu", titel: "Neu" },
  { id: "zugeordnet", titel: "Zugeordnet" },
  { id: "abgelehnt", titel: "Abgelehnt" },
];

/** Wie Fundstellen die Datei nennen: nur bei mehreren Dateien, die E-Mail selbst kurz als „E-Mail“. */
const DateiName = createContext<(nr: number | undefined) => string | null>(() => null);

const ROLLE_TEXT = { datei: "Dokument", nachricht: "E-Mail", anhang: "Anhang" } as const;

/**
 * Kontrollfenster des Posteingangs: Eingänge ansehen, der vorgeschlagenen (oder einer anderen) Akte zuordnen und
 * dabei Fristen, Termine und das gerichtliche Aktenzeichen übernehmen, oder ablehnen. Nichts geht ohne Bestätigung
 * in eine Akte; jeder Vorschlag nennt seine Fundstelle.
 */
export default function Posteingang({
  onAkte,
  onEinstellungen,
  onZurueck,
}: {
  onAkte: (akteId: number) => void;
  onEinstellungen: () => void;
  onZurueck: () => void;
}) {
  const stand = usePosteingangStand();
  const [zustand, setZustand] = useState<PosteingangZustand>("neu");
  const [liste, setListe] = useState<PosteingangEintrag[] | null>(null);
  const [zahlen, setZahlen] = useState<PosteingangZahlen | null>(null);
  const [gewaehlt, setGewaehlt] = useState<number | null>(null);
  const [akten, setAkten] = useState<Akte[]>([]);
  const [meldung, setMeldung] = useState<{ text: string; akteId?: number } | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);

  async function laden(z = zustand, behalten = true) {
    try {
      const r = await kern<{ eintraege: PosteingangEintrag[]; zahlen: PosteingangZahlen }>("posteingang.liste", {
        zustand: z,
      });
      setListe(r.eintraege);
      setZahlen(r.zahlen);
      setGewaehlt((alt) => (behalten && alt != null && r.eintraege.some((e) => e.id === alt) ? alt : r.eintraege[0]?.id ?? null));
    } catch (f) {
      setFehler(String(f));
      setListe([]);
    }
  }

  useEffect(() => {
    void laden(zustand, false);
  }, [zustand]);
  useEffect(() => {
    void kern<Akte[]>("akten.liste").then(setAkten, () => setAkten([]));
  }, []);
  // Nach einem Abruf (auch dem regelmäßigen) die Liste auffrischen.
  useEffect(() => {
    if (stand.letzter) void laden();
  }, [stand.letzter]);

  async function jetztAbrufen() {
    setFehler(null);
    const r = await posteingangAbrufen();
    if (r) setMeldung({ text: r.neu ? `${r.neu === 1 ? "Ein neuer Eingang" : `${r.neu} neue Eingänge`}.` : `Nichts Neues.${emailStandText(r)}` });
  }

  async function erledigt(text: string, akteId?: number) {
    setMeldung({ text, akteId });
    await laden(zustand, false);
    void posteingangZahlen();
  }

  const z = zahlen ?? stand.zahlen;
  return (
    <div className="posteingang">
      <header className="kopf posteingang-kopf">
        <div>
          <button className="link klein" onClick={onZurueck}>
            ‹ Startseite
          </button>
          <h1>Posteingang</h1>
        </div>
        <div className="posteingang-kopf-aktionen">
          <span className="leise">
            {stand.laeuft
              ? "Sehe nach …"
              : stand.letzter
                ? `Zuletzt nachgesehen ${zeitpunkt(stand.letzter.stand)}`
                : ""}
          </span>
          <button onClick={() => void jetztAbrufen()} disabled={stand.laeuft}>
            Jetzt abrufen
          </button>
          <button className="link" onClick={onEinstellungen}>
            Ordner und E-Mail einrichten
          </button>
        </div>
      </header>
      {stand.letzter && stand.letzter.fehler.length > 0 && (
        <p className="hinweis" role="status">
          Nicht abgerufen: {stand.letzter.fehler.map((f) => `${f.quelle} (${f.text})`).join("; ")}
        </p>
      )}
      {stand.letzter && stand.letzter.wartet > 0 && (
        <p className="leise klein">
          {stand.letzter.wartet === 1 ? "Eine Datei wird" : `${stand.letzter.wartet} Dateien werden`} gerade noch
          geschrieben und beim nächsten Abruf übernommen.
        </p>
      )}
      {(fehler || stand.fehler) && <p className="fehler" role="alert">{fehler || stand.fehler}</p>}
      {meldung && (
        <p className="gut posteingang-meldung" role="status">
          {meldung.text}{" "}
          {meldung.akteId != null && (
            <button className="link" onClick={() => onAkte(meldung.akteId!)}>
              Akte öffnen
            </button>
          )}
        </p>
      )}
      <div className="posteingang-reiter" role="tablist" aria-label="Eingänge">
        {ZUSTAENDE.map((r) => (
          <button
            key={r.id}
            role="tab"
            aria-selected={zustand === r.id}
            className={zustand === r.id ? "aktiv" : undefined}
            onClick={() => setZustand(r.id)}
          >
            {r.titel}
            {z && ` (${z[r.id]})`}
          </button>
        ))}
      </div>
      {liste && liste.length === 0 ? (
        <p className="leer">
          {zustand === "neu"
            ? "Keine neuen Eingänge. advOrdo sieht im eingestellten Abstand in den Ordnern und im E-Mail-Programm nach."
            : zustand === "zugeordnet"
              ? "Noch nichts zugeordnet."
              : "Nichts abgelehnt."}
        </p>
      ) : (
        <div className="posteingang-rahmen">
          <ul className="posteingang-liste" aria-label="Eingänge">
            {(liste ?? []).map((e) => (
              <li key={e.id}>
                <button
                  className={e.id === gewaehlt ? "posteingang-eintrag aktiv" : "posteingang-eintrag"}
                  aria-current={e.id === gewaehlt ? "true" : undefined}
                  onClick={() => setGewaehlt(e.id)}
                >
                  <strong>{e.titel}</strong>
                  <span className="leise">
                    {herkunftText(e)}
                    {e.datum && ` · ${mailDatum(e.datum)}`}
                    {e.dateien.length > 1 && ` · ${e.dateien.length - 1} Anhang${e.dateien.length > 2 ? "änge" : ""}`}
                  </span>
                  {e.vorschlag && (
                    <span className={`posteingang-chip ${e.vorschlag.sicherheit}`}>
                      {akteTitel(e.vorschlag)} · {SICHERHEIT_TEXT[e.vorschlag.sicherheit]}
                    </span>
                  )}
                  {e.zustand === "zugeordnet" && e.akte && <span className="posteingang-chip">{akteTitel(e.akte)}</span>}
                  {e.zustand === "abgelehnt" && <span className="leise">Abgelehnt{e.grund ? `: ${e.grund}` : ""}</span>}
                </button>
              </li>
            ))}
          </ul>
          {gewaehlt != null && (
            <Zitatbereich>
              <Kontrolle
                key={gewaehlt}
                eintragId={gewaehlt}
                akten={akten}
                onAkten={setAkten}
                onAkte={onAkte}
                onErledigt={erledigt}
                onFehler={setFehler}
              />
            </Zitatbereich>
          )}
        </div>
      )}
    </div>
  );
}

/** Ein Eingang: Vorschau links, Zuordnung rechts. */
function Kontrolle({
  eintragId,
  akten,
  onAkten,
  onAkte,
  onErledigt,
  onFehler,
}: {
  eintragId: number;
  akten: Akte[];
  onAkten: (a: Akte[]) => void;
  onAkte: (akteId: number) => void;
  onErledigt: (text: string, akteId?: number) => Promise<void>;
  onFehler: (f: string | null) => void;
}) {
  const [e, setE] = useState<PosteingangVoll | null>(null);
  const [akteId, setAkteId] = useState<number | null>(null);
  const [datei, setDatei] = useState(1);
  const [markiert, setMarkiert] = useState<PosteingangFund | null>(null);
  const [dateien, setDateien] = useState<Set<number>>(new Set());
  const [fristen, setFristen] = useState<Record<number, { an: boolean; datum: string; titel: string }>>({});
  const [verfahrenAz, setVerfahrenAz] = useState(true);
  const [zugestellt, setZugestellt] = useState({ datum: "", vermerk: "" });
  const [neueAkte, setNeueAkte] = useState<string | null>(null);
  const [ablehnen, setAblehnen] = useState<string | null>(null);
  const [laeuft, setLaeuft] = useState(false);

  async function laden(akte: number | null, zustellung: string = zugestellt.datum) {
    try {
      const v = await kern<PosteingangVoll>("posteingang.eintrag", {
        eintrag_id: eintragId,
        akte_id: akte,
        zugestellt: zustellung || null,
      });
      setE(v);
      // Nennt das Schreiben selbst den Tag der Zustellung, steht er als Vorschlag im Feld.
      const imDokument = v.daten_vorschlag.zustellung?.im_dokument;
      if (!e && !zustellung && imDokument) setZugestellt({ datum: imDokument.wert, vermerk: "Laut Dokument" });
      if (akte == null) setAkteId(v.akte_gewaehlt);
      setDateien(new Set(v.dateien.map((d) => d.nr)));
      const f: Record<number, { an: boolean; datum: string; titel: string }> = {};
      v.daten_vorschlag.fristen.forEach((x, i) => (f[i] = { an: !!x.datum, datum: x.datum ?? "", titel: x.titel }));
      setFristen(f);
    } catch (f) {
      onFehler(String(f));
    }
  }
  useEffect(() => {
    void laden(null);
  }, [eintragId]);

  // Mit dem Tag der Zustellung rechnet der Kern die Fristen „nach Zustellung“ neu.
  async function zustellungAendern(datum: string) {
    setZugestellt({ ...zugestellt, datum });
    if (!datum || /^\d{4}-\d{2}-\d{2}$/.test(datum)) await laden(akteId, datum);
  }

  // Nach einem Wechsel der Akte die Daten (vorhandene Fristen, Verfahren) für diese Akte neu vorschlagen.
  async function akteWaehlen(id: number | null) {
    setAkteId(id);
    setNeueAkte(null);
    if (id != null) await laden(id);
  }

  if (!e) return <p className="hinweis">Lade …</p>;
  const aktuell = e.dateien.find((d) => d.nr === datei) ?? e.dateien[0];
  const offen = e.zustand === "neu";
  const dv = e.daten_vorschlag;

  function zeigen(f: PosteingangFund | undefined) {
    if (!f) return;
    if (f.datei) setDatei(f.datei);
    setMarkiert(f);
    if (f.abschnitt != null) {
      requestAnimationFrame(() =>
        document.getElementById(`pe-abschnitt-${f.datei ?? 1}-${f.abschnitt}`)?.scrollIntoView({ block: "center" }),
      );
    }
  }

  async function zuordnen() {
    let ziel = akteId;
    setLaeuft(true);
    onFehler(null);
    try {
      if (neueAkte != null) {
        if (!neueAkte.trim()) throw new Error("Bitte einen Namen für die neue Akte eingeben.");
        const a = await kern<Akte>("akten.anlegen", { name: neueAkte.trim() });
        onAkten([a, ...akten]);
        ziel = a.id;
      }
      if (ziel == null) throw new Error("Bitte eine Akte wählen.");
      const gewaehlteFristen = dv.fristen
        .map((v, i) => ({ v, w: fristen[i] }))
        .filter(({ v, w }) => w?.an && (v.art === "zustand" || w.datum))
        .map(({ v, w }) => ({ ...v, datum: v.art === "zustand" ? v.datum : w.datum, titel: w.titel || v.titel }));
      const r = await kern<PosteingangZuordnung>("posteingang.zuordnen", {
        eintrag_id: e!.id,
        akte_id: ziel,
        dateien: [...dateien],
        fristen: gewaehlteFristen,
        verfahren_az: verfahrenAz && dv.verfahren?.verfahren_id ? dv.verfahren : null,
        zugestellt: zugestellt.datum ? zugestellt : null,
      });
      const akte = akten.find((a) => a.id === ziel);
      const teile = [
        `„${e!.titel}“ ist in der Akte ${akte ? akteTitel(akte) : ""}`.trim() + ".",
        r.eingetragen.length ? `Eingetragen: ${r.eingetragen.join(", ")}.` : "",
        r.verschoben ? "Die Datei liegt jetzt im Unterordner „advOrdo übernommen“." : "",
        r.fehler.length ? `Nicht eingetragen: ${r.fehler.join("; ")}.` : "",
      ];
      await onErledigt(teile.filter(Boolean).join(" "), ziel);
    } catch (f) {
      onFehler(String(f));
    } finally {
      setLaeuft(false);
    }
  }

  async function ablehnenBestaetigt() {
    setLaeuft(true);
    try {
      await kern("posteingang.ablehnen", { eintrag_id: e!.id, grund: ablehnen ?? "" });
      await onErledigt(`„${e!.titel}“ abgelehnt. Unter „Abgelehnt“ lässt es sich zurückholen.`);
    } catch (f) {
      onFehler(String(f));
    } finally {
      setLaeuft(false);
    }
  }

  async function zurueckholen() {
    try {
      await kern("posteingang.zuruecknehmen", { eintrag_id: e!.id });
      await onErledigt(`„${e!.titel}“ steht wieder unter „Neu“.`);
    } catch (f) {
      onFehler(String(f));
    }
  }

  async function original(dateiId: number) {
    try {
      await kern("posteingang.ansehen", { datei_id: dateiId });
    } catch (f) {
      onFehler(String(f));
    }
  }

  const vorgeschlagen = new Set(e.akten.map((a) => a.akte_id));
  return (
    <DateiName.Provider
      value={(nr) => {
        const d = e.dateien.find((x) => x.nr === nr);
        if (!d || e.dateien.length < 2) return null;
        return d.rolle === "nachricht" ? "E-Mail" : d.dateiname;
      }}
    >
    <div className="posteingang-kontrolle">
      <section className="posteingang-vorschau" aria-label="Vorschau">
        <h2>{e.titel}</h2>
        <p className="leise">
          {herkunftText(e)}
          {e.daten.an && ` · an ${e.daten.an}`}
          {e.datum && ` · ${mailDatum(e.datum)}`}
          {e.pfad && (
            <>
              <br />
              {e.pfad}
            </>
          )}
        </p>
        {e.dateien.length > 1 && (
          <div className="posteingang-reiter klein" role="tablist" aria-label="Dateien">
            {e.dateien.map((d) => (
              <button
                key={d.nr}
                role="tab"
                aria-selected={d.nr === aktuell.nr}
                className={d.nr === aktuell.nr ? "aktiv" : undefined}
                onClick={() => setDatei(d.nr)}
              >
                {ROLLE_TEXT[d.rolle]}: {d.dateiname}
              </button>
            ))}
          </div>
        )}
        <div className="posteingang-datei-kopf">
          <span className="leise">
            {aktuell.format.toUpperCase()}
            {aktuell.seiten ? ` · ${aktuell.seiten} S.` : ""}
            {aktuell.lesart === "ocr" ? " · Text per Texterkennung" : aktuell.lesart === "leer" ? " · kein Text erkannt" : ""}
          </span>
          <button className="link klein" onClick={() => void original(aktuell.id)}>
            Original öffnen
          </button>
        </div>
        <div className="posteingang-text" tabIndex={0} aria-label={`Text von ${aktuell.dateiname}`}>
          {(aktuell.abschnitte ?? []).length === 0 ? (
            <p className="leer">Kein Text gelesen. Mit „Original öffnen“ ansehen.</p>
          ) : (
            (aktuell.abschnitte ?? []).map((a) => (
              <p
                key={a.nr}
                id={`pe-abschnitt-${aktuell.nr}-${a.nr}`}
                className={markiert?.datei === aktuell.nr && markiert?.abschnitt === a.nr ? "markiert" : undefined}
              >
                {a.text}
              </p>
            ))
          )}
        </div>
        {(e.daten.uebersprungen ?? []).length > 0 && (
          <p className="leise klein">
            Nicht übernommen: {e.daten.uebersprungen!.map((u) => `${u.name} (${u.grund})`).join(", ")}
          </p>
        )}
        {(e.daten.hinweise ?? []).length > 0 && <p className="hinweis klein">{e.daten.hinweise!.join(" ")}</p>}
      </section>

      <section className="posteingang-zuordnung" aria-label="Zuordnung">
        {!offen ? (
          <>
            <h2>{e.zustand === "zugeordnet" ? "Zugeordnet" : "Abgelehnt"}</h2>
            <p>
              {e.erledigt_am && `Am ${datumLang(e.erledigt_am.slice(0, 10))}`}
              {e.zustand === "zugeordnet" && e.akte ? ` der Akte ${akteTitel(e.akte)} zugeordnet.` : ""}
              {e.zustand === "abgelehnt" ? ` abgelehnt${e.grund ? `: ${e.grund}` : "."}` : ""}
            </p>
            {e.zustand === "zugeordnet" && e.akte_id != null && (
              <button onClick={() => onAkte(e.akte_id!)}>Akte öffnen</button>
            )}
            {e.zustand === "abgelehnt" && <button onClick={() => void zurueckholen()}>Zurückholen</button>}
          </>
        ) : (
          <>
            <div className="posteingang-abschnitt-kopf">
              <h2>Akte</h2>
              <ZitateSchalter />
            </div>
            {e.akten.length === 0 && <p className="leise">Keine Akte erkannt: kein Aktenzeichen und kein Beteiligter gefunden.</p>}
            <ul className="posteingang-akten" role="radiogroup" aria-label="Vorgeschlagene Akten">
              {e.akten.map((a) => (
                <AkteWahl
                  key={a.akte_id}
                  a={a}
                  gewaehlt={akteId === a.akte_id && neueAkte == null}
                  onWahl={() => void akteWaehlen(a.akte_id)}
                  onFund={zeigen}
                />
              ))}
            </ul>
            <label className="posteingang-andere">
              {e.akten.length ? "Andere Akte" : "Akte wählen"}
              <select
                value={akteId != null && !vorgeschlagen.has(akteId) && neueAkte == null ? String(akteId) : ""}
                onChange={(ev) => void akteWaehlen(ev.target.value ? Number(ev.target.value) : null)}
              >
                <option value="">–</option>
                {akten.map((a) => (
                  <option key={a.id} value={a.id}>
                    {akteTitel(a)}
                  </option>
                ))}
              </select>
            </label>
            {neueAkte == null ? (
              <button className="link klein" onClick={() => setNeueAkte(dv.gericht ? "" : e.titel.replace(/\.[^.]+$/, ""))}>
                Neue Akte anlegen …
              </button>
            ) : (
              <label className="posteingang-andere">
                Name der neuen Akte
                <input autoFocus value={neueAkte} onChange={(ev) => setNeueAkte(ev.target.value)} placeholder="z. B. Müller ./. Schmidt" />
              </label>
            )}

            {e.dateien.length > 1 && (
              <fieldset className="posteingang-dateien">
                <legend>Übernehmen</legend>
                {e.dateien.map((d) => (
                  <label key={d.nr}>
                    <input
                      type="checkbox"
                      checked={dateien.has(d.nr)}
                      onChange={() => {
                        const neu = new Set(dateien);
                        if (neu.has(d.nr)) neu.delete(d.nr);
                        else neu.add(d.nr);
                        setDateien(neu);
                      }}
                    />{" "}
                    {ROLLE_TEXT[d.rolle]}: {d.dateiname}
                  </label>
                ))}
              </fieldset>
            )}

            <h2>Zu erfassen</h2>
            <Erkanntes dv={dv} onFund={zeigen} />
            <Zustellung
              z={dv.zustellung}
              wert={zugestellt}
              onDatum={(d) => void zustellungAendern(d)}
              onVermerk={(vermerk) => setZugestellt({ ...zugestellt, vermerk })}
              onFund={zeigen}
            />
            {dv.fristen.length > 0 ? (
              <ul className="posteingang-fristen">
                {dv.fristen.map((v, i) => (
                  <FristWahl
                    key={i}
                    v={v}
                    wert={fristen[i]}
                    onWert={(w) => setFristen({ ...fristen, [i]: w })}
                    onFund={zeigen}
                  />
                ))}
              </ul>
            ) : (
              <p className="leise klein">Keine Fristen oder Termine im Text gefunden.</p>
            )}
            {dv.verfahren && (
              <label className="posteingang-verfahren">
                <input
                  type="checkbox"
                  checked={verfahrenAz && !!dv.verfahren.verfahren_id}
                  disabled={!dv.verfahren.verfahren_id}
                  onChange={(ev) => setVerfahrenAz(ev.target.checked)}
                />{" "}
                {dv.verfahren.verfahren_id
                  ? `Gerichtliches Aktenzeichen ${dv.verfahren.aktenzeichen} im Verfahren (${dv.verfahren.verfahren}) eintragen`
                  : `Gerichtliches Aktenzeichen ${dv.verfahren.aktenzeichen} ist in der Akte noch nicht erfasst; bitte unter Stammdaten → Verfahren eintragen.`}{" "}
                <FundChip f={dv.verfahren.fundstelle} onFund={zeigen} />
              </label>
            )}

            <div className="posteingang-aktionen">
              <button disabled={laeuft || (akteId == null && neueAkte == null) || dateien.size === 0} onClick={() => void zuordnen()}>
                {neueAkte != null ? "Neue Akte anlegen und zuordnen" : "Zuordnen"}
              </button>
              {ablehnen == null ? (
                <button className="zweitrangig" disabled={laeuft} onClick={() => setAblehnen("")}>
                  Ablehnen …
                </button>
              ) : (
                <span className="posteingang-ablehnen">
                  <input
                    autoFocus
                    value={ablehnen}
                    onChange={(ev) => setAblehnen(ev.target.value)}
                    placeholder="Grund (freiwillig), z. B. Werbung"
                    aria-label="Grund der Ablehnung"
                  />
                  <button disabled={laeuft} onClick={() => void ablehnenBestaetigt()}>
                    Ablehnen
                  </button>
                  <button className="link" onClick={() => setAblehnen(null)}>
                    Abbrechen
                  </button>
                </span>
              )}
            </div>
          </>
        )}
      </section>
    </div>
    </DateiName.Provider>
  );
}

/** Fundstelle als kurze Angabe; mit „Zitate einblenden“ mit dem Satz. Klick zeigt die Stelle in der Vorschau. */
function FundChip({ f, onFund }: { f: PosteingangFund | undefined; onFund: (f: PosteingangFund) => void }) {
  const zeigen = useZitateZeigen();
  const name = useContext(DateiName);
  if (!f) return null;
  const datei = f.abschnitt != null ? name(f.datei) : null;
  const ort = [datei, fundText(f, false)].filter(Boolean).join(", ");
  return (
    <span className="posteingang-fund">
      <button className="quelle" title={f.text ? `„${f.text}“` : undefined} onClick={() => onFund(f)}>
        {ort}
      </button>
      {zeigen && f.text && <span className="ausschnitt">„{f.text}“</span>}
    </span>
  );
}

function AkteWahl({
  a,
  gewaehlt,
  onWahl,
  onFund,
}: {
  a: AkteVorschlag;
  gewaehlt: boolean;
  onWahl: () => void;
  onFund: (f: PosteingangFund) => void;
}) {
  return (
    <li className={gewaehlt ? "gewaehlt" : undefined}>
      <label>
        <input type="radio" name="posteingang-akte" checked={gewaehlt} onChange={onWahl} />{" "}
        <strong>{akteTitel(a)}</strong>{" "}
        <span className={`posteingang-chip ${a.sicherheit}`}>{SICHERHEIT_TEXT[a.sicherheit]}</span>
      </label>
      <ul className="posteingang-gruende">
        {a.gruende.map((g, i) => (
          <li key={i}>
            {g.text} <FundChip f={g.fundstelle} onFund={onFund} />
          </li>
        ))}
      </ul>
    </li>
  );
}

function Erkanntes({ dv, onFund }: { dv: PosteingangVoll["daten_vorschlag"]; onFund: (f: PosteingangFund) => void }) {
  const zeilen = useMemo(
    () =>
      [
        dv.dokumentart && { titel: "Art", wert: dv.dokumentart.wert, f: dv.dokumentart.fundstelle },
        dv.datum && { titel: "Datum", wert: datumLang(dv.datum.wert), f: dv.datum.fundstelle },
        dv.gericht && { titel: "Gericht", wert: dv.gericht.wert, f: dv.gericht.fundstelle },
        dv.aktenzeichen && { titel: "Gerichtl. Az.", wert: dv.aktenzeichen.wert, f: dv.aktenzeichen.fundstelle },
        dv.zeichen_absender && { titel: "Zeichen Absender", wert: dv.zeichen_absender.wert, f: dv.zeichen_absender.fundstelle },
      ].filter(Boolean) as { titel: string; wert: string; f: PosteingangFund }[],
    [dv],
  );
  if (!zeilen.length) return null;
  return (
    <dl className="posteingang-erkannt">
      {zeilen.map((z) => (
        <div key={z.titel}>
          <dt>{z.titel}</dt>
          <dd>
            {z.wert} <FundChip f={z.f} onFund={onFund} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Tag der Zustellung: steht selten im Schreiben, daher von Hand (Umschlag oder beA). */
function Zustellung({
  z,
  wert,
  onDatum,
  onVermerk,
  onFund,
}: {
  z: DatenVorschlag["zustellung"] | undefined;
  wert: { datum: string; vermerk: string };
  onDatum: (d: string) => void;
  onVermerk: (v: string) => void;
  onFund: (f: PosteingangFund) => void;
}) {
  const fehlt = !!z?.wichtig && !wert.datum;
  return (
    <div className={`posteingang-zustellung${fehlt ? " fehlt" : ""}`}>
      <label>
        Zugestellt am{" "}
        <input type="date" value={wert.datum} onChange={(ev) => onDatum(ev.target.value)} />
      </label>
      <select
        aria-label="Woher stammt der Tag der Zustellung?"
        value={wert.vermerk}
        disabled={!wert.datum}
        onChange={(ev) => onVermerk(ev.target.value)}
      >
        <option value="">Quelle …</option>
        {ZUSTELLUNG_VERMERKE.map((v) => (
          <option key={v}>{v}</option>
        ))}
      </select>
      {z?.im_dokument && <FundChip f={z.im_dokument.fundstelle} onFund={onFund} />}
      {fehlt && (
        <span className="hinweis klein">
          {z!.grund} Bitte eintragen: steht auf dem Umschlag (Zustellung an die Partei) oder im beA (Empfangsbekenntnis).
        </span>
      )}
    </div>
  );
}

function FristWahl({
  v,
  wert,
  onWert,
  onFund,
}: {
  v: PosteingangFrist;
  wert: { an: boolean; datum: string; titel: string } | undefined;
  onWert: (w: { an: boolean; datum: string; titel: string }) => void;
  onFund: (f: PosteingangFund) => void;
}) {
  const w = wert ?? { an: false, datum: v.datum ?? "", titel: v.titel };
  const art = v.art === "frist" ? "Frist" : v.art === "termin" ? "Termin" : v.zustand === "verlegt" ? "Termin verlegt" : "Termin aufgehoben";
  return (
    <li>
      <label>
        <input type="checkbox" checked={w.an} onChange={(ev) => onWert({ ...w, an: ev.target.checked })} /> {art}
      </label>
      {v.art === "zustand" ? (
        <span>
          {v.titel} am {datumLang(v.datum)}
          {v.neu && `, neu: ${datumLang(v.neu.datum)} ${v.neu.uhrzeit} Uhr`}
        </span>
      ) : (
        <>
          <input
            className="posteingang-frist-titel"
            value={w.titel}
            aria-label="Bezeichnung"
            onChange={(ev) => onWert({ ...w, titel: ev.target.value })}
          />
          <input type="date" value={w.datum} aria-label="Datum" onChange={(ev) => onWert({ ...w, datum: ev.target.value, an: true })} />
          {v.uhrzeit && <span className="leise">{v.uhrzeit} Uhr</span>}
        </>
      )}
      {v.hinweis && <span className="hinweis klein">{v.hinweis}</span>}
      <FundChip f={v.fundstelle} onFund={onFund} />
    </li>
  );
}
