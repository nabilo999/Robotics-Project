import React, { useEffect, useRef, useState } from "react";
import { QuipMemory } from "../quip-policy";
import clips from "../stanley-clips.json";
import routeMap from "./classroom-route.png";
import "./rehearsal.css";

const routines = { hallway: "Hallway loop", face: "Restricted face check", prop: "Floor prop check" };
const memoryKey = "dashboard3.rehearsal.quips";
const memory = new QuipMemory(JSON.parse(sessionStorage.getItem(memoryKey) || "{}"));
const recordings = import.meta.glob("../Stanley_quips/*.mp3", { query: "?url", import: "default", eager: true });

function position(points, fraction, slowStart, slowEnd) {
  const lengths = points.slice(1).map(([x, y], i) => {
    const length = Math.hypot(x - points[i][0], y - points[i][1]);
    return i >= slowStart && i < slowEnd ? length * 4 : length;
  });
  let remaining = fraction * lengths.reduce((total, distance) => total + distance, 0);
  for (const [i, length] of lengths.entries()) {
    if (remaining <= length) {
      const point = points[i].map((value, axis) => value + (points[i + 1][axis] - value) * remaining / length);
      return { point, segment: i };
    }
    remaining -= length;
  }
  return { point: points.at(-1), segment: lengths.length - 1 };
}

export default function Rehearsal({ embedded = false }) {
  const [routes, setRoutes] = useState(null);
  const [error, setError] = useState("");
  const [run, setRun] = useState(null);
  const [elapsed, setElapsed] = useState(0);
  const [detect, setDetect] = useState(true);
  const [sound, setSound] = useState(true);
  const [audioError, setAudioError] = useState(false);
  const audio = useRef(null);
  const hallway = run?.id === "hallway";
  const depart = detect ? 16 : 34;
  const duration = hallway ? 30 : depart + 4;
  const active = !!run && elapsed < duration;
  const hit = run && !hallway && detect && elapsed >= 7;
  const returning = elapsed >= (hallway ? 15 : depart);
  const progress = hallway ? elapsed / duration : Math.min(elapsed / 8, 0.5) + Math.max(0, elapsed - depart) / 8;
  const { point: [x, y], segment } = routes
    ? position(hallway ? routes.hallway : routes.inspection, progress, routes.slow_start, routes.slow_end)
    : { point: [747, 279], segment: 0 };
  const [clip, setClip] = useState(null);
  const cue = hit ? (elapsed >= 12 ? "report" : "alert") : Math.floor(elapsed / 12);
  useEffect(() => {
    if (!active) {
      setClip(null);
      return;
    }
    let category = "patrol";
    if (hit) category = cue === "alert" && run.id === "face" ? "warning" : "report";
    const next = memory.next(clips, category);
    sessionStorage.setItem(memoryKey, JSON.stringify(memory.history));
    setClip(next);
  }, [active, run, cue, hit]);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/rehearsal", {signal: controller.signal}).then(response => {
      if (!response.ok) throw Error();
      return response.json();
    }).then(setRoutes).catch(() => {
      if (!controller.signal.aborted) setError("Open this preview with the local demo.py map service running.");
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!run) return;
    const timer = setInterval(() => {
      const seconds = (performance.now() - run.started) / 1000;
      setElapsed(Math.min(duration, seconds));
      if (seconds >= duration) clearInterval(timer);
    }, 40);
    return () => clearInterval(timer);
  }, [run, duration]);

  useEffect(() => {
    if (!active || !sound || !clip) return;
    const player = audio.current;
    player.src = recordings["../Stanley_quips/" + clip.file];
    player.play().catch(err => {
      if (err.name !== "AbortError") setAudioError(true);
    });
    return () => player.pause();
  }, [run, clip, active, sound]);

  function reset(id) {
    setElapsed(0);
    setAudioError(false);
    setRun(id ? {id, started: performance.now()} : null);
  }

  let status = "Ready at Front";
  if (active) {
    if (hallway) {
      if (segment >= routes.slow_end) status = "Returning to Front";
      else if (segment >= routes.slow_start) status = "Slow entry through the near door";
      else status = segment >= 5 ? "Following the hallway" : "Heading to the far exit";
    }
    else if (returning) status = "Returning to Front";
    else if (elapsed < 4) status = "Approaching RESTRICTED";
    else status = hit ? "Reporting the incident" : "Checking the restricted area";
  } else if (run) status = "Completed · Back at Front";

  return (
    <section className="rehearsal monitor-card" aria-label="Classroom rehearsal">
      <div>
        <p className="rehearsal-label">Dashboard 3 · Offline rehearsal</p>
        <h2>Classroom presentation</h2>
        <p>Simulated motion and alerts on big_map. Routes play at preview speed.</p>
        <div className="rehearsal-actions">
          {Object.entries(routines).map(([id, label]) =>
            <button key={id} className={run?.id === id ? "primary" : "secondary"}
              disabled={!routes || active} onClick={() => reset(id)}>{label}</button>)}
        </div>
        {error && <p role="alert">{error}</p>}
        <label><input type="checkbox" checked={detect} disabled={active} onChange={e => {
          reset(null);
          setDetect(e.target.checked);
        }} /> Simulate detection during inspections</label>
        <label><input type="checkbox" checked={sound} onChange={e => setSound(e.target.checked)} /> Play Stanley on this computer</label>
        <audio ref={audio} />
        <div className="rehearsal-state">
          <strong role="status">{status}</strong>
          <progress value={elapsed} max={duration} aria-label="Routine progress" />
          {hit && <p role="alert">Simulated alert · {run.id === "face" ? "Face detected in RESTRICTED." : "Floor prop detected in RESTRICTED. Operator review requested."}</p>}
          {run && !hallway && !detect && returning && <p>No confirmed detection in RESTRICTED.</p>}
          {active && clip && <p>Stanley · “{clip.line}”</p>}
          {audioError && <p>Audio unavailable. Captions are active.</p>}
          {run && <button className="secondary" onClick={() => reset(null)}>{active ? "Cancel routine" : "Reset"}</button>}
        </div>
        {!embedded && <a href="/">Open full dashboard</a>}
      </div>
      <div className="rehearsal-plan">
        <img src={routeMap} alt="Blue hallway route and orange inspection route from Front" />
        <span aria-label="Simulated Stretch" style={{left: (x - 643) / 311 * 100 + "%", top: (y - 56) / 323 * 100 + "%"}} />
      </div>
    </section>
  );
}
