export function CameraPicker({ cameras, selected, onSelect }) {
  if (cameras.length < 2) return null;
  return (
    <select className="camera-picker" aria-label="Camera view" value={selected}
      onChange={(event) => onSelect(event.target.value)}>
      {cameras.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
      <option value="all">All cameras</option>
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
