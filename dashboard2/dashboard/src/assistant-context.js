// Only include operator-visible state. Omit identities, images and raw driver logs.
export function describeRobot({ state, battery, stopped, perception, task, demo }) {
  const lines = [demo ? "Simulated dashboard." : "Dashboard status.", "State: " + state + "."];
  if (typeof battery === "number") lines.push("Battery: " + Math.round(battery) + "%.");
  if (stopped) lines.push("Runstop is engaged.");
  if (task?.kind && task.kind !== "idle") {
    lines.push(task.kind + " is " + task.state + ".");
    if (task.next_start) lines.push("Next start: " + task.next_start + ".");
    if (task.goal?.error_code) lines.push("Nav2 code: " + task.goal.error_code + ".");
    if (task.goal?.stop_confirmed) lines.push("Odometry confirmed a stop for this goal.");
    if (task.reason) lines.push(String(task.reason).slice(0, 200));
    if (task.map_update) lines.push("LiDAR map update: " + task.map_update.state + ".");
  }
  if (perception?.state) lines.push("Detection: " + perception.state + ".");
  const cameras = new Map();
  for (const item of perception?.observations || []) {
    if (!item.source || !item.label || item.kind === "weapon") continue;
    const labels = cameras.get(item.source) || new Set();
    labels.add(item.label);
    cameras.set(item.source, labels);
  }
  for (const [camera, labels] of cameras) {
    lines.push(camera.replaceAll("_", " ") + " estimates: " + [...labels].slice(0, 8).join(", ") + ".");
  }
  return lines.join(" ").slice(0, 1000);
}
