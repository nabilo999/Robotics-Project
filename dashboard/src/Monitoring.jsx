import React, { useEffect, useRef, useState } from "react";
import QuipMode from "./QuipMode";
import Soundboard from "./Soundboard";
import { Mic, OctagonAlert } from "lucide-react";
import Manual from "./Manual";
import MonitoringMap from "./MonitoringMap";
import CameraPanel from "./vendor/nav/components/CameraPanel";
import { localSupervisor } from "./connection";
import { api } from "./vendor/nav/api";
import { useRosTopic } from "./vendor/nav/hooks/useRosTopic";
import "./monitoring.css";

function usePatrolDuration(active) {
  const total = useRef(0);
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    if (!active) {
      setElapsed(total.current);
      return;
    }
    const started = performance.now();
    const timer = setInterval(() => setElapsed(total.current + performance.now() - started), 250);
    return () => {
      clearInterval(timer);
      total.current += performance.now() - started;
    };
  }, [active]);
  const seconds = Math.floor(elapsed / 1000);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, "0")).join(":");
}

export default function Monitoring({
  demo, manual, navEnabled, active, saved, rosURL, readiness, link,
  manualAttempt, onStatus, onConnectionError, onError, onChooseMap, navigation,
}) {
  const [supervisor, setSupervisor] = useState(null);
  const supervisorSeen = useRef(false);
  const supervisorEpoch = useRef(0);
  const [patrolVersion, setPatrolVersion] = useState("original");
  const [pending, setPending] = useState("");
  const [stopRequested, setStopRequested] = useState(false);
  const [stopError, setStopError] = useState("");
  const [peerMap, setPeerMap] = useState(null);
  const [peerPose, setPeerPose] = useState(null);
  const controls = useRef(null);

  useEffect(() => {
    if (manual) return;
    let closed = false;
    let timer;
    async function update() {
      const epoch = supervisorEpoch.current;
      try {
        const data = await api("/api/monitoring", { signal: AbortSignal.timeout(1800) });
        if (closed || epoch !== supervisorEpoch.current) return;
        if (data?.version === 1) {
          supervisorSeen.current = true;
          setSupervisor(data);
        }
      } catch {
        if (!closed && epoch === supervisorEpoch.current) setSupervisor(null);
      } finally {
        if (!closed) timer = setTimeout(update, 650);
      }
    }
    update();
    return () => { closed = true; clearTimeout(timer); };
  }, [manual]);

  const managed = localSupervisor || supervisorSeen.current || demo;
  const mode = supervisor?.mode ?? (!managed ? (manual ? "teleoperate" : "patrol") : null);
  const phase = supervisor?.phase;
  const switching = pending === "mode" || phase === "switching";
  const usingPeer = demo || manual || mode === "teleoperate";
  const liveNav = navEnabled && !usingPeer && active === "navigation";
  const liveMap = liveNav || (!!supervisor && navEnabled && mode === "teleoperate");
  const stopped = supervisor?.stopped === true || link?.stopped === true || readiness?.runstop_engaged === true;
  const canDrive = usingPeer && mode === "teleoperate" && !stopRequested && !pending &&
    (!managed || phase === "ready") && !stopped;
  const { data: goals, connected: goalsConnected } = useRosTopic(
    rosURL, "/navigate_to_pose/_action/status", "action_msgs/GoalStatusArray", { enabled: liveNav },
  );
  const goal = goalsConnected && liveNav ? goals?.status_list?.at(-1)?.status : null;
  const routeActive = supervisor?.route_active === true;
  const patrolling = mode === "patrol" && (routeActive || goal === 2) && !stopped && !switching &&
    (!managed || phase === "ready");
  const duration = usePatrolDuration(patrolling);
  const battery = link?.battery ?? readiness?.battery_soc ?? supervisor?.battery;
  let state = "Idle";
  if (managed && !supervisor) state = "Controller unavailable";
  else if (stopError || phase === "fault" || goal === 6) state = "Stalled";
  else if (switching || goal === 3 || (stopRequested && !stopped)) state = "Pausing";
  else if (stopped || phase === "waiting" || stopRequested) state = "Paused";
  else if (routeActive && supervisor?.patrol2?.paused) state = "Paused for alert";
  else if (patrolling) state = "Patrolling";
  else if (mode === "teleoperate" && link) state = "Teleoperating";
  else if (mode === "patrol" && active === "navigation") state = "Patrol ready";

  async function requestMode(target) {
    controls.current?.stop();
    setPending("mode");
    setStopError("");
    supervisorEpoch.current++;
    try {
      const next = await api("/api/monitoring/mode", {
        method: "POST", body: JSON.stringify({ mode: target, map_name: saved || null }),
        signal: AbortSignal.timeout(5000),
      });
      supervisorEpoch.current++;
      if (next?.version === 1) setSupervisor(next);
    } catch (error) {
      supervisorEpoch.current++;
      setSupervisor(null);
      onError(error.message);
    } finally {
      setPending("");
    }
  }

  async function emergencyStop() {
    setStopRequested(true);
    setStopError("");
    if (managed) controls.current?.stop();
    else controls.current?.setRunstop(true);
    supervisorEpoch.current++;
    try {
      if (managed) {
        const response = await api("/api/monitoring/stop", {
          method: "POST", body: "{}", signal: AbortSignal.timeout(35000),
        });
        if (response?.stopped !== true) throw new Error("Stop unconfirmed. Use Stretch’s physical Runstop.");
        supervisorEpoch.current++;
        setSupervisor(response);
      } else if (navEnabled) {
        const result = await api("/api/robot/runstop", {
          method: "POST", body: JSON.stringify({ engaged: true }), signal: AbortSignal.timeout(35000),
        });
        if (result.runstop_engaged !== true) throw new Error("Stop unconfirmed. Use Stretch’s physical Runstop.");
        await api("/api/navigation/cancel", { method: "POST", body: "{}", signal: AbortSignal.timeout(5000) });
      }
    } catch (error) {
      setStopError(error.message.startsWith("Stop unconfirmed") ? error.message : "Stop unconfirmed. Use Stretch’s physical Runstop.");
    }
  }

  async function enableControls() {
    setPending("enable");
    setStopError("");
    supervisorEpoch.current++;
    try {
      if (managed) {
        const response = await api("/api/monitoring/enable", {
          method: "POST", body: "{}", signal: AbortSignal.timeout(35000),
        });
        supervisorEpoch.current++;
        setSupervisor(response);
      } else if (navEnabled) {
        await api("/api/robot/runstop", { method: "POST", body: JSON.stringify({ engaged: false }), signal: AbortSignal.timeout(35000) });
      } else {
        controls.current?.setRunstop(false);
      }
      setStopRequested(false);
    } catch (error) {
      onError(error.message);
    } finally {
      setPending("");
    }
  }

  async function startPatrol() {
    setPending("patrol");
    supervisorEpoch.current++;
    try {
      if (patrolVersion === "v2" && phase === "waiting") {
        await api("/api/monitoring/enable", {method: "POST", body: "{}", signal: AbortSignal.timeout(35000)});
        setStopRequested(false);
      }
      const response = await api(patrolVersion === "v2" ? "/api/monitoring/patrol2" : "/api/monitoring/patrol", {
        method: "POST", body: "{}", signal: AbortSignal.timeout(5000),
      });
      supervisorEpoch.current++;
      setSupervisor(response);
    } catch (error) {
      onError(error.message);
    } finally {
      setPending("");
    }
  }

  const enable = managed ? phase === "waiting" && stopped : stopped && (!liveNav || ![1, 2, 3].includes(goal));
  const showNavigation = navigation && (!managed || mode === "patrol" || supervisor?.target === "patrol");

  return (
    <>
      <h1>Monitoring</h1>
      <div className="monitor-grid">
        <section className="monitor-card monitor-status">
          <div className="monitor-mode" role="group" aria-label="Drive mode">
            {[["teleoperate", "Teleoperate"], ["patrol", "Patrol"]].map(([value, label]) => (
              <button key={value} type="button" aria-pressed={mode === value}
                disabled={!supervisor || switching || !!pending || (mode === value && phase !== "fault") || active === "mapping"}
                onClick={() => requestMode(value)}>{label}</button>
            ))}
          </div>
          <QuipMode />
          <h2>Patrol Status</h2>
          <dl className="monitor-rows">
            <div><dt>Battery</dt><dd>{battery == null ? "—" : `${Math.round(battery)}%`}</dd></div>
            <div><dt>State</dt><dd>{state}</dd></div>
            <div><dt>Current Destination</dt><dd>{supervisor?.destination || "—"}</dd></div>
            <div><dt>Patrol Duration</dt><dd>{duration}</dd></div>
          </dl>
          {(pending === "mode" || supervisor?.detail) && (
            <p className="monitor-detail" role="status">{supervisor?.detail || "Waiting for the robot to stop…"}</p>
          )}
          {!supervisor && !demo && <p className="monitor-detail">Mode switching requires the robot supervisor.</p>}
          {!demo && mode === "patrol" && <label>Patrol version
            <select value={routeActive ? (supervisor?.patrol2 ? "v2" : "original") : patrolVersion}
              disabled={routeActive || !!pending || switching} onChange={e => setPatrolVersion(e.target.value)}>
              <option value="original">Original patrol</option>
              <option value="v2">Patrol 2.0</option>
            </select>
          </label>}
          {!!supervisor?.patrol2?.alerts.length && <div aria-live="polite">
            <strong>Patrol 2.0 alerts</strong>
            <ul>{supervisor.patrol2.alerts.map(alert =>
              <li key={alert.id}>{alert.kind === "person" ? "Person" : "Possible weapon"} · {alert.zone}</li>)}</ul>
          </div>}
          {!demo && mode === "patrol" && (phase === "ready" || (phase === "waiting" && patrolVersion === "v2")) && (
            <button type="button" className="secondary"
              disabled={!!pending || (phase !== "waiting" && (stopRequested || stopped)) || (!routeActive && [1, 2, 3].includes(goal))}
              onClick={routeActive ? emergencyStop : startPatrol}>
              {routeActive ? "Stop patrol" : phase === "waiting" ? "Enable and start Patrol 2.0" : "Start patrol route"}
            </button>
          )}
        </section>
        <Manual key={`${manualAttempt}:${mode}`} ref={controls} enabled={usingPeer} canDrive={canDrive}
          supervisorLease={!demo && managed ? supervisor?.lease : null}
          initialJoined={manualAttempt > 0 || (!demo && managed && mode === "teleoperate")} onStatus={onStatus} onConnectionError={onConnectionError}
          onMap={setPeerMap} onPose={setPeerPose}
          camera={!usingPeer && navEnabled ? (
            <div className="camera monitor-feed monitor-nav-camera">
              <CameraPanel rosbridgeUrl={rosURL} onError={onError} />
            </div>
          ) : undefined}
        />
        <MonitoringMap saved={saved} rosURL={rosURL} live={liveMap}
          peerMap={link ? peerMap : null} peerPose={link ? peerPose : null} />
        <section className="monitor-card monitor-other">
          <h2>Other Controls</h2>
          <div className="monitor-buttons">
            <button className="monitor-stop" type="button" onClick={emergencyStop}
              disabled={!(managed || navEnabled || link)}>
              <OctagonAlert aria-hidden="true" />Emergency Stop
            </button>
            <button type="button" disabled><Mic aria-hidden="true" />Talk</button>
            <Soundboard />
          </div>
          {stopRequested && !stopped && <p className="monitor-detail" role="alert">{stopError || "Stop requested · awaiting robot confirmation"}</p>}
          {enable && <button className="secondary monitor-enable" type="button" onClick={enableControls}
            disabled={!!pending || switching || (usingPeer && !demo && link?.lease !== true)}>
            {mode === "patrol" && managed && !demo ? "Enable patrol" : "Enable controls"}
          </button>}
        </section>
        <section className="monitor-card monitor-alerts">
          <h2>Alerts</h2>
          <p>Alerts will appear here.</p>
        </section>
      </div>
      {saved && <p className="monitor-selected"><span>Loaded environment</span> <strong>{saved}</strong></p>}
      {showNavigation ? <details className="monitor-navigation" open={!managed}>
        <summary>Navigation setup</summary>{navigation(managed && !demo ? (supervisor?.localized === true) : undefined)}
      </details> : active !== "mapping" && onChooseMap && (
        <button className="secondary" type="button" onClick={onChooseMap}>Choose map</button>
      )}
    </>
  );
}
