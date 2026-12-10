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
  const [controlMode, setControlMode] = useState("basic");
  const [gamepadOnline, setGamepadOnline] = useState(false);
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
    if (controlMode !== "gamepad" || !ready) return undefined;
    let frame;
    let armed = false;
    let last = '';
    const reset = () => { armed = false; last = ''; stop(); };
    const axis = (value) => Math.abs(value || 0) > 0.16 ? Math.round(value * 12) / 12 : 0;
    function poll() {
      const pad = Array.from(navigator.getGamepads?.() || []).find((item) => item?.mapping === "standard");
      setGamepadOnline(Boolean(pad));
      if (!pad || document.hidden || !document.hasFocus() || !permitted.current) {
        reset();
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
    window.addEventListener("blur", reset);
    window.addEventListener("gamepaddisconnected", reset);
    frame = requestAnimationFrame(poll);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("blur", reset);
      window.removeEventListener("gamepaddisconnected", reset);
      stop();
    };
  }, [controlMode, ready]);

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
        <label className="field">Control mode
          <select value={controlMode} onChange={(event) => { stop(); setControlMode(event.target.value); }}>
            <option value="basic">Basic arrows</option>
            <option value="advanced">Advanced base, arm and wrist</option>
            <option value="gamepad">Gamepad connected to this browser</option>
          </select>
        </label>
        {enabled && session.mode !== "demo" &&
          import.meta.env.VITE_VERIFIED_BASE_TIMEOUT !== "1" && (
            <p>
              Live driving awaits the robot-side command timeout check. Camera
              and status are available.
            </p>
          )}
        {controlMode !== "gamepad" && <div className="pad">
          {directions.map(([Icon, label, lin, ang], i) => (
            <button
              key={label}
              className={"pad-" + i}
              aria-label={label}
              title={label}
              disabled={!ready || !canDrive}
              {...holdButton(() => press(lin, ang))}
            >
              <Icon size={20} />
            </button>
          ))}
        </div>}
        {controlMode === "advanced" && <div className="advanced-drive">
          <div className="monitor-buttons">{lateralDirections.map(([label, speed]) => (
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
        {controlMode === "gamepad" && <p role="status">
          {!ready ? "Enable controls and connect the operator first."
            : gamepadOnline ? "Hold the right trigger to drive. Also hold the left bumper for lift, arm, and wrist controls."
              : "Connect a standard USB or Bluetooth gamepad and press a button."}
        </p>}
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
