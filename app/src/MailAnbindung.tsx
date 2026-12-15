import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { MailRolle, MailStand, argumenteAlsText, kern } from "./kern";

/**
 * Einstellungen → E-Mail: Anbindung eines E-Mail-Programms über dessen MCP-Server (eM Client, Mailbird,
 * Thunderbird mit Zusatzmodul …). Standardmäßig aus. advOrdo liest nur: Werkzeuge zum Senden, Löschen oder
 * Verschieben sind gesperrt.
 */
export default function MailAnbindung() {
  const [stand, setStand] = useState<MailStand | null>(null);
  const [befehl, setBefehl] = useState("");
  const [argumente, setArgumente] = useState("");
  const [adresse, setAdresse] = useState("");
  const [variable, setVariable] = useState("");
  const [geheimnis, setGeheimnis] = useState("");
  const [fehler, setFehler] = useState<string | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);
  const [laeuft, setLaeuft] = useState(false);

  function uebernehmen(s: MailStand) {
    setStand(s);
    setBefehl(s.befehl);
    setArgumente(argumenteAlsText(s.argumente));
    setAdresse(s.adresse);
    setVariable(s.geheimnis_variable);
  }

  useEffect(() => {
    void kern<MailStand>("mail.einstellungen").then(uebernehmen, (e) => setFehler(String(e)));
  }, []);

  async function setzen(params: Record<string, unknown>) {
    setFehler(null);
    setMeldung(null);
    try {
      uebernehmen(await kern<MailStand>("mail.einstellungen_setzen", params));
      return true;
    } catch (e) {
      setFehler(String(e));
      return false;
    }
  }

  async function programmWaehlen() {
    const gewaehlt = await open({ title: "Programm des MCP-Servers wählen", multiple: false, directory: false });
    if (typeof gewaehlt === "string") await setzen({ befehl: gewaehlt });
  }

  async function geheimnisSpeichern() {
    if (!geheimnis.trim()) return;
    if (await setzen({ geheimnis })) {
      setGeheimnis("");
      setMeldung("Geheimnis gespeichert.");
    }
  }

  async function pruefen() {
    setFehler(null);
    setMeldung(null);
    setLaeuft(true);
    try {
      const s = await kern<MailStand>("mail.pruefen");
      uebernehmen(s);
      const frei = s.werkzeuge.filter((w) => !w.gesperrt).length;
      setMeldung(
        `Verbunden${s.server ? ` mit ${s.server}` : ""}: ${s.werkzeuge.length} Werkzeuge, davon ${frei} nur lesend ` +
          `nutzbar und ${s.werkzeuge.length - frei} gesperrt.`,
      );
    } catch (e) {
      setFehler(String(e));
    } finally {
      setLaeuft(false);
    }
  }

  if (!stand) return <section className="karte">{fehler ? <p className="fehler">{fehler}</p> : "Lade …"}</section>;

  const frei = stand.werkzeuge.filter((w) => !w.gesperrt);
  const gesperrt = stand.werkzeuge.filter((w) => w.gesperrt);

  return (
    <div className="mail-anbindung">
      <section className="karte">
        <h2>E-Mail-Anbindung (MCP)</h2>
        <p className="erklaerung">
          advOrdo kann E-Mails samt Anhängen aus deinem E-Mail-Programm in eine Akte holen. Das geht mit jedem Programm,
          das einen MCP-Server anbietet, etwa eM Client, Mailbird oder Thunderbird mit Zusatzmodul. advOrdo liest nur:
          Werkzeuge zum Senden, Löschen, Verschieben oder Ändern sind gesperrt und werden nie aufgerufen.
        </p>
        <label className="schalter">
          <input type="checkbox" checked={stand.aktiv} onChange={(e) => void setzen({ aktiv: e.target.checked })} />
          <span>E-Mail-Anbindung verwenden</span>
          <span className="leise">{stand.aktiv ? "eingeschaltet" : "aus (Voreinstellung)"}</span>
        </label>
        <p className="leise">
          Gib im E-Mail-Programm nur die beruflichen Konten für MCP frei. Übernommene E-Mails sind danach Dokumente der
          Akte; an eine externe KI gehen sie wie alle Dokumente nur mit dem Schalter „Externe KI einbinden“.
        </p>
      </section>

      <section className="karte">
        <h3>Verbindung</h3>
        <fieldset className="ki-wahl">
          <legend>Wie bietet das E-Mail-Programm den MCP-Server an?</legend>
          <label>
            <input type="radio" checked={stand.art === "stdio"} onChange={() => void setzen({ art: "stdio" })} />
            Programm starten (z. B. eM Client: emclient.mcp.exe, Thunderbird: node mit mcp-bridge.cjs)
          </label>
          <label>
            <input type="radio" checked={stand.art === "http"} onChange={() => void setzen({ art: "http" })} />
            Lokale Adresse (z. B. Mailbird Next: https://127.0.0.1:52000/mcp)
          </label>
        </fieldset>

        {stand.art === "stdio" ? (
          <>
            <label>
              Programm
              <div className="programm-pfad">
                <input
                  value={befehl}
                  placeholder="C:\Users\…\AppData\Local\Microsoft\WindowsApps\emclient.mcp.exe"
                  onChange={(e) => setBefehl(e.target.value)}
                  onBlur={() => befehl !== stand.befehl && void setzen({ befehl })}
                />
                <button className="zweitrangig" onClick={programmWaehlen}>
                  Wählen …
                </button>
              </div>
            </label>
            <label>
              Argumente
              <input
                value={argumente}
                placeholder={`--mcp-secret ${stand.platzhalter}`}
                onChange={(e) => setArgumente(e.target.value)}
                onBlur={() => argumente !== argumenteAlsText(stand.argumente) && void setzen({ argumente })}
              />
              <small className="leise">
                „{stand.platzhalter}“ steht für das Geheimnis unten. Kopierst du das Geheimnis aus dem E-Mail-Programm
                hierher, ersetzt advOrdo es beim Speichern durch den Platzhalter.
              </small>
            </label>
            <label>
              Geheimnis als Umgebungsvariable (optional)
              <input
                value={variable}
                placeholder="z. B. EMC_MCP_SECRET"
                onChange={(e) => setVariable(e.target.value)}
                onBlur={() => variable !== stand.geheimnis_variable && void setzen({ geheimnis_variable: variable })}
              />
              <small className="leise">
                Manche Programme erwarten das Geheimnis nicht in den Argumenten, sondern in einer Umgebungsvariable.
                eM Client nimmt beides: Argumente leer lassen und hier EMC_MCP_SECRET eintragen.
              </small>
            </label>
          </>
        ) : (
          <label>
            Adresse
            <input
              value={adresse}
              placeholder="https://127.0.0.1:52000/mcp"
              onChange={(e) => setAdresse(e.target.value)}
              onBlur={() => adresse !== stand.adresse && void setzen({ adresse })}
            />
            <small className="leise">
              Nur Adressen auf diesem Rechner (localhost, 127.0.0.1). Das selbst ausgestellte Zertifikat des
              E-Mail-Programms wird deshalb nicht geprüft.
            </small>
          </label>
        )}

        <label>
          {stand.art === "stdio" ? "Geheimnis" : "Geheimnis (Token)"}
          <div className="programm-pfad">
            <input
              type="password"
              autoComplete="off"
              value={geheimnis}
              placeholder={stand.geheimnis_gesetzt ? "hinterlegt – zum Ändern neu eingeben" : "aus dem E-Mail-Programm kopieren"}
              onChange={(e) => setGeheimnis(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void geheimnisSpeichern()}
            />
            <button className="zweitrangig" onClick={geheimnisSpeichern} disabled={!geheimnis.trim()}>
              Speichern
            </button>
            {stand.geheimnis_gesetzt && (
              <button className="zweitrangig" onClick={() => void setzen({ geheimnis_loeschen: true })}>
                Entfernen
              </button>
            )}
          </div>
          <small className="leise">
            {stand.geheimnis_gesetzt
              ? stand.geheimnis_ort === "schluesselbund"
                ? "Hinterlegt im Schlüsselbund des Systems."
                : "Hinterlegt in einer Datei, die nur du lesen kannst (kein Schlüsselbund verfügbar)."
              : "Noch keins hinterlegt."}
          </small>
        </label>

        <div className="aktionen">
          <button onClick={pruefen} disabled={laeuft}>
            {laeuft ? "Verbinde …" : "Verbinden und prüfen"}
          </button>
        </div>
        {meldung && <p className="meldung">{meldung}</p>}
        {fehler && <p className="fehler" role="alert">{fehler}</p>}
      </section>

      {stand.werkzeuge.length > 0 && (
        <section className="karte">
          <h3>Werkzeuge{stand.server ? ` von ${stand.server}` : ""}</h3>
          <p className="erklaerung">
            Jedes E-Mail-Programm nennt seine Werkzeuge anders. advOrdo hat sie nach dem Namen zugeordnet; passt eine
            Zuordnung nicht, wähle hier ein anderes Werkzeug.
          </p>
          {stand.rollen.map((r) => (
            <label key={r.id} className="programm-zeile">
              {r.titel}
              <select
                value={stand.zuordnung[r.id] ?? ""}
                onChange={(e) => void setzen({ zuordnung: { [r.id]: e.target.value || null } as Record<MailRolle, string | null> })}
              >
                <option value="">(keins)</option>
                {frei.map((w) => (
                  <option key={w.name} value={w.name} title={w.beschreibung}>
                    {w.name}
                  </option>
                ))}
              </select>
            </label>
          ))}
          {gesperrt.length > 0 && (
            <details>
              <summary>{gesperrt.length} gesperrte Werkzeuge (ändern das Postfach oder versenden)</summary>
              <p className="leise">{gesperrt.map((w) => w.name).join(", ")}</p>
            </details>
          )}
        </section>
      )}
    </div>
  );
}
