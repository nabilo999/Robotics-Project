import React, { useEffect, useRef, useState } from "react";
import { OctagonAlert, Route, ScanFace, ScanSearch } from "lucide-react";
import Soundboard from "./Soundboard";
import QuipMode from "./QuipMode";
import LocalAssistant from "./LocalAssistant";
import OperatorConsole from "./OperatorConsole";
import Manual from "./Manual";
import { manualOrigin } from "./connection";
import { post, useAutomation } from "./vendor/nav/components/MotionTasks";
import MonitoringMap from "./MonitoringMap";
import CameraPanel from "./vendor/nav/components/CameraPanel";
import PerceptionControls, { DetectionList, DetectionPopups, usePerception } from "./vendor/nav/components/PerceptionControls";
import { api } from "./vendor/nav/api";
import { useRosTopic } from "./vendor/nav/hooks/useRosTopic";
import "./monitoring.css";

const presentationRoutines = [
  { id: "hallway", label: "Hallway loop", Icon: Route },
  { id: "face", label: "Restricted face check", Icon: ScanFace },
  { id: "prop", label: "Floor prop check", Icon: ScanSearch },
];

const DEMO_ALERTS = [
  { kind: "weapon", label: "gun", source: "left_head", zone: "Zone unknown", confidence: 0.84 },
  { label: "face presence", source: "head_stereo", zone: "Storage", room_access: "barred",
    face_match: { name: "Demo visitor" } },
];
const DEMO_BOXES = {
  overhead: [
    { label: "person", box: [56, 100, 236, 398], frame_size: [640, 480] },
    { ...DEMO_ALERTS[1], box: [103, 110, 172, 187], frame_size: [640, 480] },
    { ...DEMO_ALERTS[0], box: [430, 306, 542, 371], frame_size: [640, 480] },
  ],
  gripper: [
    { label: "laptop", box: [370, 264, 543, 414], frame_size: [640, 480] },
  ],
};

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
  const [supervisorOnline, setSupervisorOnline] = useState(false);
  const supervisorSeen = useRef(false);
  const supervisorEpoch = useRef(0);
  const autoJoinOperator = useRef(false);
  const [pending, setPending] = useState("");
  const [stopRequested, setStopRequested] = useState(false);
  const [stopError, setStopError] = useState("");
  const [peerMap, setPeerMap] = useState(null);
  const [peerPose, setPeerPose] = useState(null);
  const [previewAlerts, setPreviewAlerts] = useState(false);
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
          setSupervisorOnline(true);
        }
      } catch {
        if (!closed && epoch === supervisorEpoch.current) setSupervisorOnline(false);
      } finally {
        if (!closed) timer = setTimeout(update, 650);
      }
    }
    update();
    return () => { closed = true; clearTimeout(timer); };
  }, [manual]);

  const managed = supervisorSeen.current || demo;
  const mode = supervisor?.mode ?? (!managed ? (manual ? "teleoperate" : "patrol") : null);
  const phase = supervisor?.phase;
  const switching = pending === "mode" || phase === "switching";
  const resetting = pending === "reset" || phase === "resetting";
  const usingPeer = !resetting && (demo || manual || (mode === "teleoperate" && phase !== "switching"));
  const supervisorDetail = mode === "teleoperate" && phase === "waiting" && link?.lease === true &&
    supervisor?.detail === "Connect the operator, then enable controls."
    ? "Operator connected. Enable controls to drive."
    : supervisor?.detail;
  const liveNav = navEnabled && !usingPeer && !switching && !resetting && active === "navigation";
  const teleopPerception = !demo && managed && mode === "teleoperate" && !switching && !resetting;
  const [perception, setPerception] = usePerception(liveNav || teleopPerception);
  const [showDetectionOverlay, setShowDetectionOverlay] = useState(true);
  const [task, setTask] = useAutomation(liveNav);
  const presentation = task?.presentation ? task : null;
  const labMap = saved === "test_1_G_lab";
  const labPatrol = labMap && task?.routine === "lab-round-trip";
  const routine = presentation || (labPatrol && task);
  const routeBusy = ["starting", "driving", "paused", "exploring", "waiting_patrol", "saving", "save_failed", "stop_unconfirmed"].includes(task?.state);
  async function runRoutine(path) {
    setPending("routine");
    try {
      setTask(await post(path));
    } catch (err) {
      onError(err.message);
    } finally {
      setPending("");
    }
  }
  const alerts = demo ? (previewAlerts ? DEMO_ALERTS : []) : (perception?.observations || []).filter(
    (item) => item.kind === "weapon" || ["barred", "review"].includes(item.room_access),
  );
  const liveMap = liveNav || (!!supervisor && navEnabled && mode === "teleoperate");
  const physicalStop = usingPeer ? readiness?.runstop_engaged ?? link?.stopped : readiness?.runstop_engaged;
  const stopped = physicalStop === true || supervisor?.stopped === true;
  const canStartRoutine = liveNav && mode === "patrol" && task &&
    (!managed || (phase === "ready" && supervisorOnline)) && !stopped && !stopRequested &&
    !pending && !routeBusy;
  const canDrive = usingPeer && mode === "teleoperate" && !stopRequested && !pending &&
    (!managed || (phase === "ready" && (demo || supervisorOnline))) && !stopped;
  const { data: goals, connected: goalsConnected } = useRosTopic(
    rosURL, "/navigate_to_pose/_action/status", "action_msgs/GoalStatusArray", { enabled: liveNav },
  );
  const goal = goalsConnected && liveNav ? goals?.status_list?.at(-1)?.status : null;
  const patrolling = mode === "patrol" && goal === 2 && !stopped && !switching &&
    (!managed || phase === "ready");
  const duration = usePatrolDuration(patrolling);
  const battery = link?.battery ?? readiness?.battery_soc ?? supervisor?.battery;
  let state = "Idle";
  if (managed && !demo && !supervisorOnline) state = "Controller unavailable";
  else if (resetting) state = "Resetting modes";
  else if (stopError || phase === "fault" || goal === 6) state = "Stalled";
  else if (switching || goal === 3 || (stopRequested && !stopped)) state = "Pausing";
  else if (phase === "idle") state = "Idle";
  else if (stopped || phase === "waiting" || stopRequested) state = "Paused";
  else if (patrolling) state = "Patrolling";
  else if (mode === "teleoperate" && link) state = "Teleoperating";
  else if (mode === "patrol" && active === "navigation") state = "Patrol ready";

  async function requestMode(target) {
    autoJoinOperator.current = target === "teleoperate";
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
      autoJoinOperator.current = false;
      supervisorEpoch.current++;
      onError(error.message);
    } finally {
      setPending("");
    }
  }

  async function emergencyStop() {
    setStopRequested(true);
    setStopError("");
    if (managed || navEnabled) controls.current?.stop();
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

  async function resetModes() {
    autoJoinOperator.current = false;
    controls.current?.stop();
    setPending("reset");
    setStopError("");
    supervisorEpoch.current++;
    try {
      const response = await api("/api/monitoring/reset", {
        method: "POST", body: "{}", signal: AbortSignal.timeout(5000),
      });
      supervisorEpoch.current++;
      setSupervisor(response);
      setStopRequested(false);
    } catch (error) {
      onError(error.message);
    } finally {
      setPending("");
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

  const enable = managed ? phase === "waiting" && supervisor?.stopped === true
    : (stopped || stopRequested) && (!liveNav || ![1, 2, 3].includes(goal));
  const showNavigation = navigation && !switching && !resetting && (!managed || mode === "patrol");

  return (
    <>
      <div className="control-head">
        <h1>Control</h1>
        <div className="monitor-mode" role="group" aria-label="Drive mode">
          {[["teleoperate", "Teleoperate"], ["patrol", "Patrol"]].map(([value, label]) => (
            <button key={value} type="button" aria-pressed={mode === value}
              disabled={!supervisorOnline || switching || resetting || !!pending || (mode === value && phase !== "fault") || active === "mapping"}
              onClick={() => requestMode(value)}>{label}</button>
          ))}
        </div>
        <button className="monitor-stop" type="button" onClick={emergencyStop}
          disabled={!(managed || navEnabled || link)}>
          <OctagonAlert aria-hidden="true" />Emergency Stop
        </button>
      </div>
      <div className="monitor-grid">
        <section className="monitor-card monitor-status">

          <h2>Robot status</h2>
          <dl className="monitor-rows">
            <div><dt>Battery</dt><dd>{battery == null ? "—" : `${Math.round(battery)}%`}</dd></div>
            <div><dt>State</dt><dd>{demo && !supervisor ? "Demo" : state}</dd></div>
            <div><dt>Runstop</dt><dd>{physicalStop == null ? "Unknown" : physicalStop ? "Engaged" : "Released"}</dd></div>
            <div><dt>Current Destination</dt><dd>{routeBusy && task?.goal?.target?.name || "—"}</dd></div>
            <div><dt>Patrol time</dt><dd>{duration}</dd></div>
          </dl>
          <QuipMode />
          {(pending === "mode" || supervisorDetail) && (
            <p className="monitor-detail" role="status">{supervisorDetail || "Waiting for the robot to stop…"}</p>
          )}
          {!supervisor && !demo && !manual && <p className="monitor-detail">Mode switching unavailable</p>}
        </section>
        <Manual key={`${mode}:${manualAttempt}`} ref={controls} enabled={usingPeer} canDrive={canDrive}
          supervisorLeaseAvailable={!demo && managed ? supervisor?.driver_lease_available : null}
          supervisorReadiness={!demo && managed ? readiness ?? {} : null}
          managedCameraUrl={!demo && managed && manualOrigin() === "https://localhost:8443" ? rosURL : null}
          initialJoined={manualAttempt > 0 || (!demo && managed && mode === "teleoperate" && autoJoinOperator.current)}
          onStatus={onStatus} onConnectionError={onConnectionError}
          onMap={setPeerMap} onPose={setPeerPose}
          sampleDetections={demo && previewAlerts ? DEMO_BOXES : null}
          liveObservations={showDetectionOverlay ? perception?.observations : []}
          camera={!usingPeer && navEnabled && !switching && !resetting ? (
            <div className="camera monitor-feed monitor-nav-camera">
              <CameraPanel rosbridgeUrl={rosURL} onError={onError} observations={showDetectionOverlay ? perception?.observations : []} />
            </div>
          ) : undefined}
        />
        <MonitoringMap key={`${mode}:${saved}`} saved={saved} rosURL={rosURL} live={liveMap}
          peerMap={link ? peerMap : null} peerPose={link ? peerPose : null}
          onChooseMap={!showNavigation && active !== "mapping" ? onChooseMap : undefined}
          observations={showDetectionOverlay ? perception?.observations : []} />
        <section className="monitor-card monitor-other">
          <h2>Robot tools</h2>
          <div className="monitor-buttons">

            {supervisor && <button type="button" onClick={resetModes}
              disabled={resetting || active === "mapping" || active === "auto_mapping"}>Reset modes</button>}
            <Soundboard />
          </div>
          <div className="monitor-buttons monitor-routines" role="group" aria-label="Presentation routines">
            {presentationRoutines.map(({ id, label, Icon }) => (
              <button type="button" key={id} disabled={saved !== "big_map" || !canStartRoutine}
                aria-pressed={routeBusy && presentation?.presentation === id}
                onClick={() => runRoutine("/api/navigation/presentation/" + id)}>
                <Icon aria-hidden="true" />{label}
              </button>
            ))}
          </div>
          {labMap && <div className="monitor-buttons monitor-routines" role="group" aria-label="Lab patrol">
            <button type="button" disabled={!canStartRoutine}
              aria-pressed={routeBusy && labPatrol}
              onClick={() => runRoutine("/api/navigation/patrol/lab-round-trip")}>
              <Route aria-hidden="true" />Lab round trip
            </button>
          </div>}
          {routine && <p role="status">
            {routine.state} · {routine.reason || routine.goal?.target?.name}
            {routine.inspection_result && " · " + routine.inspection_result}
          </p>}
          {routine && routeBusy && <button type="button" className="secondary"
            disabled={!!pending} onClick={() => runRoutine("/api/navigation/cancel")}>Cancel routine</button>}
          <LocalAssistant snapshot={{ state, battery, stopped, perception, demo }} navEnabled={navEnabled} />
          {(navEnabled || demo) && <OperatorConsole mapName={saved} />}

          {stopRequested && !stopped && <p className="monitor-detail" role="alert">{stopError ||
            (physicalStop === false ? "Physical Runstop released. Enable controls to resume."
              : "Stop requested · awaiting robot confirmation")}</p>}
          {enable && <button className="secondary monitor-enable" type="button" onClick={enableControls}
            disabled={!!pending || switching || (managed && !demo && !supervisorOnline) || (usingPeer && !demo && link?.lease !== true)}>Enable controls</button>}
        </section>
        <section className="monitor-card monitor-alerts">
          <h2>Alerts</h2>
          {presentation?.alert && <p role="alert">{presentation.alert}</p>}
          {(liveNav || teleopPerception) && <PerceptionControls result={perception} onResult={setPerception}
            show={showDetectionOverlay} onShow={setShowDetectionOverlay} onError={onError} />}
          <DetectionPopups observations={perception?.observations} />
          {demo && <button className="secondary" type="button" aria-pressed={previewAlerts}
            onClick={() => setPreviewAlerts(!previewAlerts)}>{previewAlerts ? "Hide sample alerts" : "Preview alerts"}</button>}

          {alerts.length ? <DetectionList observations={alerts} /> : !presentation?.alert && <p>No active alerts</p>}
        </section>
      </div>

      {showNavigation ? <details className="monitor-navigation" open={!managed}>
        <summary>Navigation</summary>{navigation}
      </details> : null}
    </>
  );
}
