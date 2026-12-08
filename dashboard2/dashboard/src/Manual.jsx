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
import { CameraPicker, CameraTiles } from "./CameraViews";
import CameraDetections from "./CameraDetections.jsx";
import { session } from "./connection";

const directions = [
  [ArrowUp, "Forward", 0.1, 0],
  [ArrowLeft, "Turn left", 0, 0.25],
  [Square, "Stop", 0, 0],
  [ArrowRight, "Turn right", 0, -0.25],
  [ArrowDown, "Backward", -0.1, 0],
];
const peerCameras = [
  { id: "overhead", label: "Head camera" },
  { id: "gripper", label: "Gripper camera" },
];

function PeerVideo({ stream, label, observations, compact }) {
  const video = useRef(null);
  useEffect(() => { video.current.srcObject = stream; }, [stream]);
  return <div className="camera-tile__view">
    <video ref={video} aria-label={`${label} live video`} autoPlay playsInline muted />
    {observations?.length > 0 && <CameraDetections observations={observations} width={640} height={480} compact={compact} />}
  </div>;
}

export default forwardRef(function Manual({
  enabled,
  canDrive,
  camera,
  sampleDetections,
  initialJoined = false,
  onStatus,
  onConnectionError,
  onMap,
  onPose,
}, controlRef) {
  const [joined, setJoined] = useState(initialJoined),
    [state, setState] = useState("Disconnected"),
    [ready, setReady] = useState(false);
  const [streams, setStreams] = useState({});
  const [view, selectView] = useState("overhead");
  const [headAngle, setHeadAngle] = useState("right");
  const held = useRef(null),
    robot = useRef(null),
    permitted = useRef(false),
    driveEnabled = useRef(canDrive);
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
      permitted.current =
        driveEnabled.current &&
        (session.mode === "demo" ||
          import.meta.env.VITE_VERIFIED_BASE_TIMEOUT === "1") &&
        live &&
        homed &&
        stopped === false &&
        lease;
      if (!permitted.current) stop();
      setReady(permitted.current);
      onStatus(live ? { battery, ready: permitted.current, stopped, lease } : null);
      if (live)
        setState(session.mode === "demo" ? "Simulated feed" : "Live camera");
      else if (last) setState("Connection lost");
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
        const stream = event.streams[0];
        const id = stream && peer.cameraInfo[stream.id];
        if (closed || event.track.kind !== "video" || !peerCameras.some((camera) => camera.id === id)) return;
        setStreams((current) => ({ ...current, [id]: stream }));
        event.track.addEventListener("ended", () => {
          if (!closed) setStreams((current) => current[id] === stream ? { ...current, [id]: null } : current);
        }, { once: true });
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
      onConnectionError?.(message + ". " + guidance);
    }
    const timeout = setTimeout(() => {
      if (!peer.isLinkUp() || !last) {
        reportFailure(
          "Service unavailable",
          "Check the robot address, Teleoperation launcher, and HTTPS certificate.",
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
      setStreams({});
      setHeadAngle("right");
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
    const action = robot.current.driveBase(linear, 0, angular);
    held.current = {
      action,
      timer: setInterval(() => {
        if (permitted.current) action.affirm();
        else stop();
      }, 150),
    };
  }
  const cameraOptions = peerCameras.filter(({ id }) => streams[id]);
  const selectedCamera = view === "all" || streams[view] ? view : cameraOptions[0]?.id;
  const peerVideoVisible = enabled && cameraOptions.length > 0 && state !== "Connection lost";
  return (
    <>
      <section className="monitor-card monitor-camera">
        <h2>Live Camera</h2>
        {camera || (peerVideoVisible ? (
          <div className="monitor-peer-camera">
            <div className="monitor-camera-controls">
              <CameraPicker cameras={cameraOptions} selected={selectedCamera} onSelect={selectView} />
              {session.mode !== "demo" && streams.overhead && selectedCamera !== "gripper" && (
                <select className="camera-picker" aria-label="Head camera angle" value={headAngle}
                  onChange={(event) => {
                    const angle = event.target.value;
                    robot.current?.setCameraPerspective(angle);
                    setHeadAngle(angle);
                  }}>
                  <option value="left">Head · Left</option>
                  <option value="center">Head · Center</option>
                  <option value="right">Head · Right</option>
                </select>
              )}
            </div>
            <CameraTiles cameras={cameraOptions} selected={selectedCamera}
              renderCamera={({ id, label }, compact) =>
                <PeerVideo stream={streams[id]} label={label} observations={sampleDetections?.[id]} compact={compact} />} />
          </div>
        ) : (
          <div className="camera monitor-feed">
            <Video size={28} aria-hidden="true" />
            <span>{enabled && joined ? state : "Camera offline"}</span>
          </div>
        ))}
      </section>
      <section className="monitor-card monitor-drive">
        <h2>Teleoperation</h2>
        {enabled && session.mode !== "demo" &&
          import.meta.env.VITE_VERIFIED_BASE_TIMEOUT !== "1" && (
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
