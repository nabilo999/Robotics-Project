import { useState } from "react";

export function useCameraView(key, fallback) {
  const storageKey = `stretch.dashboard2.camera.${key}`;
  const sharedGridKey = "stretch.dashboard2.camera.all";
  const sharesGrid = key === "navigation" || key === "teleoperate";
  const [view, setView] = useState(() => {
    const saved = sessionStorage.getItem(storageKey);
    const sharedGrid = sharesGrid ? sessionStorage.getItem(sharedGridKey) : null;
    if (sharedGrid === "true") return "all";
    if (sharedGrid === "false" && saved === "all") return fallback;
    return saved || fallback;
  });
  function select(value) {
    if (sharesGrid) sessionStorage.setItem(sharedGridKey, String(value === "all"));
    if (!sharesGrid || value !== "all") sessionStorage.setItem(storageKey, value);
    setView(value);
  }
  return [view, select];
}

export function CameraPicker({ cameras, selected, onSelect, allLabel = "All cameras" }) {
  if (cameras.length < 2) return null;
  return (
    <select className="camera-picker" aria-label="Camera view" value={selected}
      onChange={(event) => onSelect(event.target.value)}>
      {cameras.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
      <option value="all">{allLabel}</option>
    </select>
  );
}

export function CameraTiles({ cameras, selected, renderCamera }) {
  const all = selected === "all";
  const visible = all ? cameras.filter((camera) => camera.in_grid !== false)
    : cameras.filter((camera) => camera.id === selected);
  return (
    <div className={all ? "camera-tiles camera-tiles--all" : "camera-tiles"}>
      {visible.map((camera) => (
        <figure key={camera.id} className="camera-tile">
          {renderCamera(camera, all)}
          <figcaption>{camera.label}</figcaption>
        </figure>
      ))}
    </div>
  );
}
