import { makeStretchReader, sendStretchCommand } from "./stretchPad.js";
import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  Square,
  Video,
} from "lucide-react";
import "./operator-panels.css";
import { RemoteRobot } from "shared/remoterobot";
import { WebRTCConnection } from "shared/webrtcconnections";
import { CameraPicker, CameraTiles, useCameraView } from "./CameraViews";
import CameraDetections from "./CameraDetections.jsx";
import { TeleoperationCameraGrid } from "./vendor/nav/components/CameraPanel";
import { localStretch, manualOrigin, session } from "./connection";

const baseDriveConfigured = session.mode === "demo" ||
  import.meta.env.VITE_VERIFIED_BASE_TIMEOUT === "1" ||
  (localStretch && manualOrigin() === "https://localhost:8443" &&
    import.meta.env.VITE_LOCAL_WHEEL_WATCHDOGS === "1");

const directions = [
  [ArrowUp, "Forward", 0.1, 0],
  [ArrowLeft, "Turn left", 0, 0.25],
  [Square, "Stop", 0, 0],
  [ArrowRight, "Turn right", 0, -0.25],
  [ArrowDown, "Backward", -0.1, 0],
];
const lateralDirections = [
  ["Strafe left", 0.08], ["Strafe right", -0.08],
];
const joints = [
  ["Lift", "lift_joint", 0.035], ["Arm extension", "arm_joint", 0.035],
  ["Wrist yaw", "wrist_yaw_joint", 0.18], ["Wrist pitch", "wrist_pitch_joint", 0.18],
  ["Wrist roll", "wrist_roll_joint", 0.18], ["Gripper", "gripper_joint", 0.015],
];
const peerCameras = [
  { id: "overhead", label: "Head camera" },
  { id: "gripper", label: "Gripper camera" },
];

function PeerVideo({ stream, label, observations, compact, onFrame }) {
  const video = useRef(null);
  useEffect(() => {
    const element = video.current;
    element.srcObject = stream;
    if (!onFrame) return;
    let frame;
    function painted() {
      onFrame();
      frame = element.requestVideoFrameCallback(painted);
    }
    if (!element.requestVideoFrameCallback) {
      element.addEventListener("timeupdate", onFrame);
      return () => element.removeEventListener("timeupdate", onFrame);
    }
    frame = element.requestVideoFrameCallback(painted);
    return () => element.cancelVideoFrameCallback(frame);
  }, [stream, onFrame]);
  return <div className="camera-tile__view">
    <video ref={video} aria-label={`${label} live video`} autoPlay playsInline muted />
    {observations?.length > 0 && <CameraDetections observations={observations} width={640} height={480} compact={compact} />}
  </div>;
}

export default forwardRef(function Manual({
  enabled,
  canDrive,
  supervisorLeaseAvailable,
  supervisorReadiness,
  managedCameraUrl,
  camera,
  sampleDetections,
  liveObservations,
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
  const [view, selectView] = useCameraView("teleoperate", "overhead");
  const [headAngle, setHeadAngle] = useCameraView("head-angle", "right");
  const [controlMode, setControlMode] = useState("basic");
  const [gamepadOnline, setGamepadOnline] = useState(false);
  const gripFrame = useRef(-Infinity);
  const [gripVideo, setGripVideo] = useState(false);
  const markGripFrame = useRef(() => { gripFrame.current = performance.now(); }).current;
  useEffect(() => {
    if (controlMode !== "grip") return;
    const timer = setInterval(() => {
      const fresh = performance.now() - gripFrame.current < 800;
      setGripVideo(fresh);
      if (!fresh) stop();
    }, 100);
    return () => {
      clearInterval(timer);
      gripFrame.current = -Infinity;
      setGripVideo(false);
    };
  }, [controlMode]);
  const held = useRef(null),
    robot = useRef(null),
    permitted = useRef(false),
    driveEnabled = useRef(canDrive),
    driverLease = useRef(supervisorLeaseAvailable),
    robotReadiness = useRef(supervisorReadiness),
    requestedHeadAngle = useRef(headAngle);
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
    driverLease.current = supervisorLeaseAvailable;
    if (supervisorLeaseAvailable === false) {
      permitted.current = false;
      stop();
    }
  }, [supervisorLeaseAvailable]);
  useLayoutEffect(() => { robotReadiness.current = supervisorReadiness; }, [supervisorReadiness]);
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
      const leaseAvailable = driverLease.current ?? lease;
      const readiness = robotReadiness.current;
      const actualStop = readiness ? readiness.runstop_engaged : stopped;
      permitted.current =
        driveEnabled.current &&
        baseDriveConfigured &&
        live &&
        (readiness ? readiness.homed === true : homed) &&
        actualStop === false &&
        leaseAvailable;
      if (!permitted.current) stop();
      setReady(permitted.current);
      onStatus(live ? { battery, ready: permitted.current, stopped: actualStop, lease: leaseAvailable } : null);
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
        if (session.mode !== "demo" && requestedHeadAngle.current !== "right") {
          remote.setCameraPerspective(requestedHeadAngle.current);
        }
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
      setReady(false);
      setState("Disconnected");
      onStatus(null);
      onMap(null);
      onPose(null);
    };
  }, [joined, enabled, onStatus, onConnectionError, onMap, onPose]);
  function hold(send) {
    stop();
    if (!permitted.current || !robot.current) return;
    const action = send(robot.current);
    held.current = {
      action,
      timer: setInterval(() => {
        if (permitted.current) action.affirm?.();
        else stop();
      }, 150),
    };
  }
  const press = (x, yaw, y = 0) => {
    if (x || y || yaw) hold((remote) => remote.driveBase(x, y, yaw));
    else stop();
  };
  function holdButton(action) {
    return {
      onPointerDown: (event) => {
        if (!event.isPrimary || event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        action();
      },
      onPointerUp: stop, onPointerCancel: stop, onLostPointerCapture: stop, onBlur: stop,
      onKeyDown: (event) => {
        if (![" ", "Enter"].includes(event.key)) return;
        event.preventDefault();
        if (!event.repeat) action();
      },
      onKeyUp: stop,
    };
  }
  useEffect(() => {
    if (!["gamepad","stretch"].includes(controlMode) || !ready || !canDrive) return undefined;
    let frame;
    let armed = false;
    let last = '';
    const readStretch = makeStretchReader();
    const reset = () => { readStretch(null, false); armed = false; last = ''; stop(); };
    const axis = (value) => Math.abs(value || 0) > 0.16 ? Math.round(value * 12) / 12 : 0;
    function poll() {
      let pad;
      try {
        pad = Array.from(navigator.getGamepads?.() || []).find(item => item?.connected && item.mapping === "standard");
      } catch {
        reset();
        setGamepadOnline(false);
        return;
      }
      setGamepadOnline(Boolean(pad));
      if (!pad || document.hidden || !document.hasFocus() || !permitted.current) {
        reset();
      } else if (controlMode === "stretch") {
        const command = readStretch(pad, true);
        const next = command?.join(",") || "";
        if (next !== last) {
          if (command) hold(remote => sendStretchCommand(remote, command));
          else stop();
          last = next;
        }
      } else if ((pad.buttons[7]?.value || 0) < 0.5) {
        if (last) stop();
        last = '';
        armed = true;
      } else if (armed) {
        if (pad.buttons[4]?.pressed) {
          const candidates = [
            ["lift_joint", -axis(pad.axes[1]) * 0.035],
            ["arm_joint", axis(pad.axes[0]) * 0.035],
            ["wrist_yaw_joint", -axis(pad.axes[2]) * 0.18],
            ["wrist_pitch_joint", -axis(pad.axes[3]) * 0.18],
          ];
          const [joint, speed] = candidates.reduce((current, item) =>
            Math.abs(item[1]) > Math.abs(current[1]) ? item : current);
          const next = joint + ":" + speed;
          if (next !== last) {
            if (speed) hold((remote) => remote.setJointVelocity(joint, speed));
            else stop();
            last = next;
          }
        } else {
          const x = -axis(pad.axes[1]) * 0.12;
          const y = -axis(pad.axes[0]) * 0.10;
          const yaw = -axis(pad.axes[2]) * 0.25;
          const next = [x, y, yaw].join(",");
          if (next !== last) {
            press(x, yaw, y);
            last = next;
          }
        }
      }
      frame = requestAnimationFrame(poll);
    }
    document.addEventListener("visibilitychange", reset);
    window.addEventListener("blur", reset);
    window.addEventListener("gamepaddisconnected", reset);
    frame = requestAnimationFrame(poll);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", reset);
      window.removeEventListener("blur", reset);
      window.removeEventListener("gamepaddisconnected", reset);
      stop();
    };
  }, [controlMode, ready, canDrive]);

  const selectedCamera = view === "all" || peerCameras.some(({ id }) => id === view) ? view : "overhead";
  const peerVideoVisible = enabled && Object.values(streams).some(Boolean) && state !== "Connection lost";
  return (
    <>
      <section className="monitor-card monitor-camera">
        <h2>Live camera</h2>
        {camera || ((peerVideoVisible || (enabled && joined && managedCameraUrl)) ? (
          <div className="monitor-peer-camera">
            <div className="monitor-camera-controls manual-camera-controls">
              {!managedCameraUrl && controlMode !== "grip" && <CameraPicker cameras={peerCameras} selected={selectedCamera} onSelect={selectView} />}
              {session.mode !== "demo" && streams.overhead && selectedCamera !== "gripper" &&
                !managedCameraUrl && (
                <select className="camera-picker" aria-label="Head camera angle" value={headAngle}
                  onChange={(event) => {
                    const angle = event.target.value;
                    requestedHeadAngle.current = angle;
                    robot.current?.setCameraPerspective(angle);
                    setHeadAngle(angle);
                  }}>
                  <option value="left">Head · Left</option>
                  <option value="center">Head · Center</option>
                  <option value="right">Head · Right</option>
                </select>
              )}
            </div>
            {managedCameraUrl ? <TeleoperationCameraGrid rosbridgeUrl={managedCameraUrl}
              observations={liveObservations} gripFrame={controlMode === "grip" ? markGripFrame : null} />
              : <CameraTiles cameras={peerCameras} selected={selectedCamera}
              renderCamera={({ id, label }, compact) =>
                streams[id] ? <PeerVideo stream={streams[id]} label={label}
                  onFrame={controlMode === "grip" && id === "gripper" ? markGripFrame : null} observations={sampleDetections?.[id]} compact={compact} />
                  : <div className="camera-tile__view"><p>Waiting for video…</p></div>} />}
          </div>
        ) : (
          <div className="camera monitor-feed">
            <Video size={28} aria-hidden="true" />
            <span>{enabled && joined ? state : "Camera offline"}</span>
          </div>
        ))}
      </section>
      <section className="monitor-card monitor-drive manual-panel">
        <h2>Teleoperation</h2>
        <label className="field">Control mode
          <select value={controlMode} onChange={(event) => {
            stop();
            setControlMode(event.target.value);
            if (event.target.value === "grip" && !managedCameraUrl) selectView("gripper");
          }}>
            <option value="basic">Basic arrows</option>
            <option value="advanced">Advanced</option>
            <option value="grip">Precision pickup</option>
            <option value="gamepad">Browser gamepad</option>
            <option value="stretch">Stretch 4 gamepad (joint space)</option>
          </select>
        </label>
        {enabled && !baseDriveConfigured && (
            <p>
              Driving disabled until the robot verifies its command timeout.
            </p>
          )}
        {["basic", "advanced"].includes(controlMode) && <div className="pad">
          {directions.map(([Icon, label, lin, ang], i) => (
            <button
              key={label}
              className={"pad-" + i}
              aria-label={label}
              title={label}
              disabled={!ready || !canDrive}
              {...holdButton(() => press(lin, ang))}
            >
              <Icon size={20} aria-hidden="true" />
            </button>
          ))}
        </div>}
        {controlMode === "grip" && <div className="advanced-drive precision-pickup">
          {!gripVideo && <p role="status">Waiting for gripper video…</p>}
          <p>Watch the gripper camera. Hold to move. Release to stop.</p>
          {[
            ["Arm", "arm_joint", 0.012, "Retract", "Extend"],
            ["Wrist", "wrist_yaw_joint", 0.08, "Yaw −", "Yaw +"],
            ["Pitch", "wrist_pitch_joint", 0.08, "Up", "Down"],
            ["Fingers", "gripper_joint", 0.008, "Close", "Open"],
            ["Lift", "lift_joint", 0.012, "Lower", "Raise"],
          ].map(([name, joint, rate, minus, plus]) => <div key={joint} className="advanced-joint">
            <span>{name}</span>
            {[minus, plus].map((label, index) => <button key={label} type="button" aria-label={`${name} ${label}`}
              disabled={!ready || !canDrive || !gripVideo}
              {...holdButton(() => hold(remote => remote.setJointVelocity(joint, index ? rate : -rate)))}>
              {label}</button>)}
          </div>)}
        </div>}
        {controlMode === "advanced" && <div className="advanced-drive">
          <div className="manual-strafe">{lateralDirections.map(([label, speed]) => (
            <button type="button" key={label} disabled={!ready || !canDrive}
              {...holdButton(() => press(0, 0, speed))}>{label}</button>
          ))}</div>
          {joints.map(([name, joint, rate]) => <div className="advanced-joint" key={joint}>
            <span>{name}</span>
            {[-1, 1].map((sign) => <button type="button" key={sign} disabled={!ready || !canDrive}
              aria-label={`${name} ${sign < 0 ? 'decrease' : 'increase'}`}
              {...holdButton(() => hold((remote) => remote.setJointVelocity(joint, rate * sign)))}>
              {sign < 0 ? "−" : "+"}
            </button>)}
          </div>)}
        </div>}
        {controlMode === "stretch" && <p role="status">
          {!ready || !canDrive ? "Connect the operator and enable controls."
            : !gamepadOnline ? "Connect a standard gamepad and press a button."
            : "Center controls, then hold LT. Left stick drives, bumpers turn, D-pad moves lift and arm. Right stick moves wrist. RT + bumper rolls. A closes, B opens."}
        </p>}
        {controlMode === "gamepad" && <p role="status">
          {!ready ? "Connect the operator and enable controls."
            : gamepadOnline ? "Hold the right trigger to drive. Add the left bumper for arm and wrist control."
              : "Connect a gamepad and press a button."}
        </p>}
        {enabled && (
          <button className="secondary manual-session" onClick={() => setJoined(!joined)}>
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
