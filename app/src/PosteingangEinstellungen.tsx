import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { MailStand, PosteingangEinstellungen as Stand, PosteingangOrdner, emailStandText, kern } from "./kern";
import { posteingangAbrufen } from "./posteingangAbruf";

const INTERVALLE = [
  { wert: 0, text: "nur von Hand" },
  { wert: 1, text: "jede Minute" },
  { wert: 5, text: "alle 5 Minuten" },
  { wert: 15, text: "alle 15 Minuten" },
  { wert: 30, text: "alle 30 Minuten" },
  { wert: 60, text: "jede Stunde" },
];

/**
 * Einstellungen → Posteingang: welche Ordner (Scans, beA-Ablage …) und welcher E-Mail-Ordner überwacht werden,
 * und wie oft advOrdo nachsieht. Gilt für die aktive Arbeitsumgebung.
 */
export default function PosteingangEinstellungen({ onEmail }: { onEmail: () => void }) {
  const [stand, setStand] = useState<Stand | null>(null);
  const [mail, setMail] = useState<MailStand | null>(null);
  const [mailOrdner, setMailOrdner] = useState<{ id: string; name: string; konto: string }[] | null>(null);
  const [fehler, setFehler] = useState<string | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);

  useEffect(() => {
    void kern<Stand>("posteingang.einstellungen").then(setStand, (e) => setFehler(String(e)));
    void kern<MailStand>("mail.einstellungen").then(setMail, () => setMail(null));
  }, []);

  async function setzen(params: Record<string, unknown>) {
    setFehler(null);
    setMeldung(null);
    try {
      setStand(await kern<Stand>("posteingang.einstellungen_setzen", params));
      return true;
    } catch (e) {
      setFehler(String(e));
      return false;
    }
  }

  async function ordnerHinzufuegen() {
    const gewaehlt = await open({ directory: true, title: "Ordner für den Posteingang wählen" });
    if (typeof gewaehlt !== "string" || !stand) return;
    const name = gewaehlt.split(/[\\/]/).filter(Boolean).pop() ?? "Ordner";
    await setzen({ ordner: [...stand.ordner, { pfad: gewaehlt, name, unterordner: false, nach_zuordnung: "liegen" }] });
  }

  function ordnerAendern(i: number, neu: Partial<PosteingangOrdner>) {
    if (!stand) return;
    void setzen({ ordner: stand.ordner.map((o, j) => (j === i ? { ...o, ...neu } : o)) });
  }

  async function ordnerLaden() {
    setFehler(null);
    try {
      const r = await kern<{
        ordner: { id: string; name: string; konto: string }[];
        werkzeug: string | null;
        fehler?: string;
      }>("posteingang.mail_ordner");
      setMailOrdner(r.ordner);
      if (r.fehler) setMeldung(`Die Ordnerliste ließ sich nicht abrufen; bitte den Namen des Ordners eintragen. (${r.fehler})`);
      else if (!r.werkzeug) setMeldung("Das E-Mail-Programm bietet keine Ordnerliste an; bitte den Namen des Ordners eintragen.");
    } catch (e) {
      setFehler(String(e));
    }
  }

  async function jetzt() {
    const r = await posteingangAbrufen();
    if (r) {
      setMeldung(
        (r.neu ? `${r.neu === 1 ? "Ein neuer Eingang" : `${r.neu} neue Eingänge`}.` : `Nichts Neues.${emailStandText(r)}`) +
          (r.fehler.length ? ` Nicht abgerufen: ${r.fehler.map((f) => `${f.quelle} (${f.text})`).join("; ")}` : ""),
      );
    }
  }

  if (!stand) return <section className="karte">{fehler ? <p className="fehler">{fehler}</p> : "Lade …"}</section>;
  const wahl = stand.email.ordner;
  return (
    <div className="posteingang-einstellungen">
      <section className="karte">
        <h2>Posteingang</h2>
        <p className="erklaerung">
          advOrdo sieht in den hier gewählten Ordnern und im E-Mail-Programm nach neuen Eingängen, zum Beispiel Scans
          oder aus beA gespeicherte Dokumente. Sie erscheinen auf der Startseite mit einem Vorschlag, zu welcher Akte
          sie gehören. In eine Akte kommt nichts ohne deine Bestätigung. Die Ordner werden nur gelesen.
        </p>
        <label>
          Nachsehen
          <select value={stand.intervall} onChange={(e) => void setzen({ intervall: Number(e.target.value) })}>
            {INTERVALLE.map((i) => (
              <option key={i.wert} value={i.wert}>
                {i.text}
              </option>
            ))}
          </select>
          <small className="leise">Solange advOrdo läuft. Auf der Startseite und im Posteingang geht es auch von Hand.</small>
        </label>
        <button className="zweitrangig" onClick={() => void jetzt()}>
          Jetzt abrufen
        </button>
      </section>

      <section className="karte">
        <h2>Überwachte Ordner</h2>
        {stand.ordner.length === 0 && <p className="leer">Noch kein Ordner gewählt.</p>}
        <ul className="posteingang-ordner">
          {stand.ordner.map((o, i) => (
            <li key={o.pfad}>
              <label>
                Bezeichnung
                <input
                  defaultValue={o.name}
                  onBlur={(e) => e.target.value.trim() !== o.name && ordnerAendern(i, { name: e.target.value })}
                />
              </label>
              <span className="leise posteingang-pfad">{o.pfad}</span>
              <label className="schalter">
                <input type="checkbox" checked={o.unterordner} onChange={(e) => ordnerAendern(i, { unterordner: e.target.checked })} />
                <span>Unterordner einbeziehen</span>
              </label>
              <label>
                Nach dem Zuordnen
                <select
                  value={o.nach_zuordnung}
                  onChange={(e) => ordnerAendern(i, { nach_zuordnung: e.target.value as PosteingangOrdner["nach_zuordnung"] })}
                >
                  <option value="liegen">Datei liegen lassen</option>
                  <option value="verschieben">in den Unterordner „advOrdo übernommen“ verschieben</option>
                </select>
              </label>
              <button className="link" onClick={() => void setzen({ ordner: stand.ordner.filter((_, j) => j !== i) })}>
                Nicht mehr überwachen
              </button>
            </li>
          ))}
        </ul>
        <button className="zweitrangig" onClick={() => void ordnerHinzufuegen()}>
          Ordner hinzufügen …
        </button>
        <p className="leise">
          Gelesen werden PDF, Word (DOCX), TXT und Markdown; Scans mit Texterkennung. Eine Datei, die gerade noch
          geschrieben wird, nimmt advOrdo erst beim nächsten Abruf auf. Dieselbe Datei erscheint nur einmal, auch nach
          dem Ablehnen.
        </p>
      </section>

      <section className="karte">
        <h2>E-Mail</h2>
        {!mail?.aktiv ? (
          <p className="hinweis">
            Dafür muss zuerst die E-Mail-Anbindung eingerichtet sein.{" "}
            <button className="link" onClick={onEmail}>
              Zu Einstellungen → E-Mail
            </button>
          </p>
        ) : (
          <>
            <label className="schalter">
              <input
                type="checkbox"
                checked={stand.email.aktiv}
                onChange={(e) => void setzen({ email: { aktiv: e.target.checked } })}
              />
              <span>Neue E-Mails in den Posteingang holen</span>
              <span className="leise">
                {stand.email.aktiv && stand.email.seit ? `seit ${new Date(stand.email.seit).toLocaleString("de-DE")}` : "aus"}
              </span>
            </label>
            <fieldset className="ki-wahl">
              <legend>Welcher Ordner</legend>
              <label>
                <input
                  type="radio"
                  checked={wahl.art === "posteingang"}
                  onChange={() => void setzen({ email: { ordner: { art: "posteingang", id: "", name: "" } } })}
                />{" "}
                Posteingang des Postfachs
              </label>
              <label>
                <input
                  type="radio"
                  checked={wahl.art === "ordner"}
                  onChange={() => {
                    setStand({ ...stand, email: { ...stand.email, ordner: { ...wahl, art: "ordner" } } });
                    void ordnerLaden();
                  }}
                />{" "}
                Bestimmter Ordner, z. B. „Kanzlei/Eingang“
              </label>
              {wahl.art === "ordner" &&
                (mailOrdner && mailOrdner.length > 0 ? (
                  <select
                    value={wahl.id}
                    onChange={(e) => {
                      const o = mailOrdner.find((x) => x.id === e.target.value);
                      if (o) void setzen({ email: { ordner: { art: "ordner", id: o.id, name: o.name } } });
                    }}
                  >
                    <option value="">Ordner wählen …</option>
                    {mailOrdner.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.konto ? `${o.konto}: ` : ""}
                        {o.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    defaultValue={wahl.name}
                    placeholder="Name des Ordners"
                    aria-label="Name des E-Mail-Ordners"
                    onBlur={(e) =>
                      e.target.value.trim() &&
                      void setzen({ email: { ordner: { art: "ordner", id: "", name: e.target.value.trim() } } })
                    }
                  />
                ))}
            </fieldset>
            <p className="leise">
              advOrdo holt die Nachrichten ab dem Einschalten, mit Anhängen in lesbaren Formaten. advOrdo verschiebt, löscht oder
              beantwortet nichts. Ältere E-Mails holst du wie bisher mit „+ E-Mail“ in der Akte.
            </p>
          </>
        )}
      </section>
      {meldung && <p className="gut" role="status">{meldung}</p>}
      {fehler && <p className="fehler" role="alert">{fehler}</p>}
    </div>
  );
}
