import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Square,
  Video,
} from "lucide-react";
import { RemoteRobot } from "shared/remoterobot";
import { WebRTCConnection } from "shared/webrtcconnections";
import { localSupervisor, manualOrigin, session } from "./connection";

const baseDriveConfigured = session.mode === "demo" ||
  (localSupervisor && manualOrigin() === "https://localhost:8443" && import.meta.env.LOCAL_WHEEL_WATCHDOGS) ||
  import.meta.env.VITE_VERIFIED_BASE_TIMEOUT === "1";

const directions = [
  [ArrowUp, "Forward", 0.1, 0],
  [ArrowLeft, "Turn left", 0, 0.25],
  [Square, "Stop", 0, 0],
  [ArrowRight, "Turn right", 0, -0.25],
  [ArrowDown, "Backward", -0.1, 0],
];
export default forwardRef(function Manual({
  enabled,
  canDrive,
  supervisorLease,
  camera,
  initialJoined = false,
  onStatus,
  onConnectionError,
  onMap,
  onPose,
}, controlRef) {
  const [joined, setJoined] = useState(initialJoined),
    [state, setState] = useState("Disconnected"),
    [guidance, setGuidance] = useState(""),
    [ready, setReady] = useState(false);
  const [speedScale, setSpeedScale] = useState(1);
  const [stream, setStream] = useState(null);
  const video = useRef(null),
    held = useRef(null),
    robot = useRef(null),
    permitted = useRef(false),
    driveEnabled = useRef(canDrive),
    driverLease = useRef(supervisorLease);
  function stop() {
    clearInterval(held.current?.timer);
    held.current?.action.stop();
    held.current = null;
  }
  useImperativeHandle(controlRef, () => ({
    stop() {
      permitted.current = false;
      stop();
    },
    setRunstop(engaged) {
      permitted.current = false;
      stop();
      robot.current?.setToggle("setRunStop", engaged);
    },
  }), []);
  useLayoutEffect(() => {
    driveEnabled.current = canDrive;
    if (!canDrive) {
      permitted.current = false;
      stop();
    }
  }, [canDrive]);
  useLayoutEffect(() => {
    driverLease.current = supervisorLease;
    if (supervisorLease && !supervisorLease.available) {
      permitted.current = false;
      stop();
    }
  }, [supervisorLease]);
  useEffect(() => {
    if (video.current) video.current.srcObject = stream;
  }, [stream]);
  useEffect(() => {
    if (!joined || !enabled) return;
    let closed = false,
      homed = false,
      stopped = null,
      lease = false,
      battery = null,
      last = 0;
    let grid = null;
    setState("Connecting…");
    setGuidance("");
    const remote = new RemoteRobot({
      robotChannel: (msg) => {
        if (peer.isLinkUp()) peer.sendData(msg);
      },
    });
    robot.current = remote;
    function update() {
      if (closed) return;
      const live =
        peer.isLinkUp() && performance.now() - last < 2500 && last > 0;
      const observed = driverLease.current;
      const leaseAvailable = observed ? observed.available === true : lease;
      if (observed) remote.sensors.setLeaseStatus(observed.holder || "", leaseAvailable);
      permitted.current =
        driveEnabled.current &&
        baseDriveConfigured &&
        live &&
        homed &&
        stopped === false &&
        leaseAvailable;
      if (!permitted.current) stop();
      setReady(permitted.current);
      onStatus(live ? { battery, ready: permitted.current, stopped, lease: leaseAvailable } : null);
      if (live) {
        setGuidance("");
        setState(session.mode === "demo" ? "Simulated feed" : "Live camera");
      } else if (last) {
        setState("Connection lost");
        setStream(null);
      }
    }
    function receive(data) {
      if (closed) return;
      for (const m of Array.isArray(data) ? data : [data]) {
        if (m.type === "leaseStatus") {
          lease = m.isDriverHolding === true;
          remote.sensors.setLeaseStatus(m.holder, lease);
        }
        if (m.type === "isRunStopped") stopped = m.enabled !== false;
        if (m.type === "isHomed") homed = m.value === true;
        if (m.type === "batteryState") battery = Math.round(m.percentage * 100);
        if (m.type === "amclPose") onPose(m.message);
        if (m.type === "occupancyGridUnavailable") {
          grid = null;
          onMap(null);
        }
        if (m.type === "occupancyGrid" && Array.isArray(m.message?.data)) {
          const part = m.message;
          const size = part.info?.width * part.info?.height;
          if (!Number.isSafeInteger(size) || size <= 0 || size > 12_000_000) continue;
          grid ??= { ...part, data: [] };
          grid.data = grid.data.concat(part.data);
          if (grid.data.length === size) onMap(grid);
          if (grid.data.length >= size) grid = null;
        }
      }
      last = performance.now();
      update();
    }
    const peer = new WebRTCConnection({
      peerRole: "operator",
      polite: true,
      onMessage: receive,
      onTrackAdded: (event) => {
        const s = event.streams[0];
        if (!closed && s && peer.cameraInfo[s.id] === "overhead") setStream(s);
      },
      onMessageChannelOpen: () => {
        peer.sendData({ type: "getRunStop" });
        peer.sendData({ type: "getOccupancyGrid" });
      },
    });
    function reportFailure(message, guidance) {
      if (closed) return;
      clearTimeout(timeout);
      setState(message);
      setGuidance(guidance);
      onConnectionError?.(message + ". " + guidance);
    }
    const timeout = setTimeout(() => {
      if (!peer.isLinkUp() || !last) {
        reportFailure(
          "Service unavailable",
          `Check that your browser trusts the certificate at ${manualOrigin()}/operator and reconnect.`,
        );
      }
    }, 12000);
    peer
      .addOperatorToRobotRoom()
      .then((ok) => {
        if (!ok) {
          reportFailure(
            "Operator seat unavailable",
            "Check that Teleoperation is running and close any other operator session.",
          );
        }
      })
      .catch(() => reportFailure("Connection failed", "Check the robot connection and try again."));
    const poll = setInterval(update, 250);
    window.addEventListener("blur", stop);
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", stop);
    return () => {
      closed = true;
      stop();
      permitted.current = false;
      clearInterval(poll);
      clearTimeout(timeout);
      window.removeEventListener("blur", stop);
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", stop);
      peer.dispose();
      robot.current = null;
      setStream(null);
      setReady(false);
      setState("Disconnected");
      onStatus(null);
      onMap(null);
      onPose(null);
    };
  }, [joined, enabled, onStatus, onConnectionError, onMap, onPose]);
  function press(linear, angular) {
    stop();
    if (!permitted.current || (!linear && !angular)) return;
    const action = robot.current.driveBase(linear * speedScale, 0, angular * speedScale);
    held.current = {
      action,
      timer: setInterval(() => {
        if (permitted.current) action.affirm();
        else stop();
      }, 150),
    };
  }
  return (
    <>
      <section className="monitor-card monitor-camera">
        <h2>Live Camera</h2>
        {camera || <div className="camera monitor-feed">
          {stream ? (
            <video ref={video} autoPlay playsInline muted />
          ) : (
            <>
              <Video size={28} aria-hidden="true" />
              <span>{enabled && joined ? state : "Camera offline"}</span>
            </>
          )}
        </div>}
      </section>
      <section className="monitor-card monitor-drive">
        <div className="drive-heading">
          <h2>Teleoperation</h2>
          <label>Speed
            <select value={speedScale} onChange={(event) => {
              stop();
              setSpeedScale(Number(event.target.value));
            }}>
              <option value={0.25}>25%</option>
              <option value={0.5}>50%</option>
              <option value={1}>100%</option>
              <option value={1.5}>150%</option>
              <option value={2}>200%</option>
              <option value={3}>300%</option>
            </select>
          </label>
        </div>
        {enabled && !baseDriveConfigured && (
            <p>
              Live driving awaits the robot-side command timeout check. Camera
              and status are available.
            </p>
          )}
        <div className="pad">
          {directions.map(([Icon, label, lin, ang], i) => (
            <button
              key={label}
              className={"pad-" + i}
              aria-label={label}
              title={label}
              disabled={!ready || !canDrive}
              onPointerDown={(e) => {
                if (!e.isPrimary || e.button !== 0) return;
                e.currentTarget.setPointerCapture(e.pointerId);
                press(lin, ang);
              }}
              onPointerCancel={stop}
              onLostPointerCapture={stop}
              onPointerUp={stop}
              onBlur={stop}
              onKeyDown={(e) => {
                if ([" ", "Enter"].includes(e.key)) {
                  e.preventDefault();
                  if (!e.repeat) press(lin, ang);
                }
              }}
              onKeyUp={stop}
            >
              <Icon size={20} />
            </button>
          ))}
        </div>
        {enabled && joined && guidance && <p role="status">{guidance}</p>}
        {enabled && (
          <button className="secondary" onClick={() => setJoined(!joined)}>
            {joined
              ? "Disconnect session"
              : session.mode === "demo"
                ? "Connect demo peer"
                : "Connect operator"}
          </button>
        )}
      </section>
    </>
  );
});
