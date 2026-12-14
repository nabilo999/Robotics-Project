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
    setError("");
    try {
      const response = await fetch("/robot-soundboard/settings?" + new URLSearchParams(settings), { method: "POST" });
      if (!response.ok) throw Error("Could not save Quip Mode settings.");
      dialog.current.close();
    } catch (err) { setError(err.message); }
    finally { setSaving(false); }
  }
  return <>
    <button type="button" className="secondary" onClick={open} disabled={!localStretch}>Quip Mode</button>
    <dialog ref={dialog} className="dashboard-dialog audio-panel" aria-label="Quip Mode">
      <header>
        <h2>Quip Mode</h2>
        <button type="button" className="secondary" onClick={() => dialog.current.close()}>Close</button>
      </header>
      {error && <p role="alert">{error}</p>}
      {!settings && !error && <p role="status">Loading settings…</p>}
      {settings && <form onSubmit={save} className="audio-settings">
        <label className="audio-option"><input type="checkbox" checked={settings.enabled}
          onChange={e => setSettings({...settings, enabled: e.target.checked})}/> Play clips during patrol</label>
        <label className="audio-option"><input type="checkbox" checked={settings.courtesy}
          onChange={e => setSettings({...settings, courtesy: e.target.checked})}/> Ask for space when someone blocks the route</label>
        {settings.courtesy && <small>Requires stereo calibration. Waits 4.5 s and repeats at most every 45 s.</small>}
        {Object.entries({frequency: ["Time between attempts", "s"], distance: ["Minimum travel", "m"]}).map(([key, [label, unit]]) =>
          <label className="audio-range" key={key}>
            <span>{label}</span><span>{settings[key]} {unit}</span>
            <input type="range" min={policy[key].min} max={policy[key].max} value={settings[key]}
              aria-label={label} aria-valuetext={settings[key] + " " + unit}
              onChange={e => setSettings({...settings, [key]: Number(e.target.value)})}/>
          </label>)}
        <button className="primary" disabled={saving}>{saving ? "Saving…" : "Save settings"}</button>
      </form>}
    </dialog>
  </>;
}
