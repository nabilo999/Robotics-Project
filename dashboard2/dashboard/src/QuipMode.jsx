import React, { useRef, useState } from "react";
import { localStretch } from "./connection";
import { policy } from "../quip-policy";

export default function QuipMode() {
  const dialog = useRef(null);
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  async function open() {
    dialog.current.showModal();
    setError("");
    setSettings(null);
    try {
      const response = await fetch("/robot-soundboard/settings");
      if (!response.ok) throw Error("Could not read Quip Mode settings.");
      setSettings(await response.json());
    } catch (err) { setError(err.message); }
  }
  async function save(event) {
    event.preventDefault();
    setSaving(true);
    try {
      const response = await fetch("/robot-soundboard/settings?" + new URLSearchParams(settings), { method: "POST" });
      if (!response.ok) throw Error("Could not save Quip Mode settings.");
      dialog.current.close();
    } catch (err) { setError(err.message); }
    finally { setSaving(false); }
  }
  return <>
    <button type="button" className="secondary" onClick={open} disabled={!localStretch}>Quip Mode</button>
    <dialog ref={dialog} className="dashboard-dialog soundboard-dialog" aria-label="Quip Mode">
      <h2>Quip Mode</h2>
      {settings && <form onSubmit={save} style={{display: "grid", gap: 12}}>
        <label><input type="checkbox" checked={settings.enabled}
          onChange={e => setSettings({...settings, enabled: e.target.checked})}/> Enable Quip Mode</label>
        <label><input type="checkbox" checked={settings.courtesy}
          onChange={e => setSettings({...settings, courtesy: e.target.checked})}/> Ask for space when a person blocks the route</label>
        <small>Requires calibrated stereo person detection. Waits at least 4.5 seconds and allows one request every 45 seconds.</small>
        {Object.entries({frequency: ["Quip Frequency", "s"], distance: ["Minimum Travel Distance", "m"]}).map(([key, [label, unit]]) =>
          <label key={key}>{label} · {settings[key]} {unit}{key === "frequency" && " between attempts"}
            <input type="range" min={policy[key].min} max={policy[key].max} value={settings[key]}
              onChange={e => setSettings({...settings, [key]: Number(e.target.value)})}/>
          </label>)}
        <button className="secondary" disabled={saving}>Save</button>
      </form>}
      <p role="status">{error}</p>
      <button type="button" className="secondary" onClick={() => dialog.current.close()}>Close</button>
    </dialog>
  </>;
}
