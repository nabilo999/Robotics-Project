import { useState } from "react";
import { api } from "./vendor/nav/api";

const status = {
  "robot readiness": "/api/robot/readiness",
  "mode status": "/api/status",
  "map list": "/api/maps",
  "auto status": "/api/automation",
  "goal status": "/api/automation",
  "route status": "/api/automation",
  "camera status": "/api/camera/status",
  "detect status": "/api/perception",
};
const actions = {
  "auto stop": "/api/mapping/auto/stop",
  "auto resume": "/api/mapping/auto/resume",
  "goal cancel": "/api/navigation/cancel",
  "route cancel": "/api/navigation/cancel",
  "camera start": "/api/camera/start",
  "camera stop": "/api/camera/stop",
  "detect stop": "/api/perception/stop",
};
const post = (path, body = {}) => api(path, { method: "POST", body: JSON.stringify(body) });

async function execute(command, mapName) {
  if (Object.hasOwn(status, command)) return api(status[command]);
  if (Object.hasOwn(actions, command)) return post(actions[command]);
  if (command === "route start-drawn" && mapName) return post("/api/navigation/patrol", { map_name: mapName });
  const [group, verb, name, duration, ...bounds] = command.split(" ");
  if (group === "auto" && verb === "start" && /^[\w-]{1,80}$/.test(name) && (bounds.length === 4 || (bounds.length === 5 && bounds[4] === "--arm-scan")) &&
      [duration, ...bounds.slice(0, 4)].every((value) => Number.isFinite(Number(value)))) {
    return post("/api/mapping/auto/start", { name, minutes: Number(duration), bounds: bounds.slice(0, 4).map(Number), ...(bounds.length === 5 && { arm_scan: true }) });
  }
  if (group === "detect" && verb === "start" && name && !duration) {
    return post("/api/perception/start", { sources: name.split(",") });
  }
  if (group === "goal" && verb === "status" && /^[0-9a-f]{32}$/.test(name) && !duration) {
    return api("/api/navigation/goals/" + name);
  }
  throw Error("Command unavailable. Enter help for the supported commands.");
}

export default function OperatorConsole({ mapName }) {
  const [command, setCommand] = useState("");
  const [lines, setLines] = useState([]);
  const [pending, setPending] = useState(false);
  async function run(event) {
    event.preventDefault();
    const input = command.trim().replace(/\s+/g, " ");
    if (!input || pending) return;
    setPending(true);
    setCommand("");
    let output;
    try {
      output = input === "help" ? [...Object.keys(status), ...Object.keys(actions), "route start-drawn",
        "goal status UUID", "detect start right_head,left_gripper", "auto start NAME MINUTES XMIN YMIN XMAX YMAX [--arm-scan]"].join("\n")
        : JSON.stringify(await execute(input, mapName), null, 2);
    } catch (error) {
      output = error.message;
    } finally {
      setLines((current) => [...current, { input, output: String(output).slice(0, 16000) }].slice(-6));
      setPending(false);
    }
  }
  return <details className="operator-console">
    <summary>Command console</summary>
    <form onSubmit={run}>
      <label className="field">Dashboard command
        <input autoComplete="off" spellCheck={false} maxLength={240} value={command} placeholder="help"
          onChange={(event) => setCommand(event.target.value)} />
      </label>
      <button className="secondary" type="submit" disabled={pending || !command.trim()}>Run command</button>
    </form>
    {lines.length > 0 && <pre role="log">{lines.map(({input, output}) => "$ " + input + "\n" + output).join("\n\n")}</pre>}
  </details>;
}
