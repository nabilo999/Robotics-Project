import React, { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowDown,
  RotateCcw,
  RotateCw,
  Square,
  Video,
} from "lucide-react";
import { RemoteRobot } from "shared/remoterobot";
import { WebRTCConnection } from "shared/webrtcconnections";
import { session } from "./connection";

const directions = [
  [ArrowUp, "Forward", 0.1, 0],
  [RotateCcw, "Turn left", 0, 0.25],
  [Square, "Stop", 0, 0],
  [RotateCw, "Turn right", 0, -0.25],
  [ArrowDown, "Backward", -0.1, 0],
];
export default function Manual({
  enabled,
  initialJoined = false,
  onStatus,
  onConnectionError,
}) {
  const [joined, setJoined] = useState(initialJoined),
    [state, setState] = useState("Disconnected"),
    [ready, setReady] = useState(false);
  const [stream, setStream] = useState(null);
  const video = useRef(null),
    held = useRef(null),
    robot = useRef(null),
    permitted = useRef(false);
  function stop() {
    clearInterval(held.current?.timer);
    held.current?.action.stop();
    held.current = null;
  }
  useEffect(() => {
    if (video.current) video.current.srcObject = stream;
  }, [stream]);
  useEffect(() => {
    if (!joined || !enabled) return;
    let closed = false,
      homed = false,
      stopped = true,
      lease = false,
      battery = null,
      last = 0;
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
        (session.mode === "demo" ||
          import.meta.env.VITE_VERIFIED_BASE_TIMEOUT === "1") &&
        live &&
        homed &&
        !stopped &&
        lease;
      if (!permitted.current) stop();
      setReady(permitted.current);
      onStatus(live ? { battery, ready: permitted.current } : null);
      if (live)
        setState(session.mode === "demo" ? "Simulated feed" : "Live camera");
      else if (last) {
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
      onMessageChannelOpen: () => peer.sendData({ type: "getRunStop" }),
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
      setStream(null);
      setReady(false);
      setState("Disconnected");
      onStatus(null);
    };
  }, [joined, enabled, onStatus, onConnectionError]);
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
  return (
    <div className="manual-grid">
      <section className="panel">
        <div className="section-head">
          <h2>Camera</h2>
          <small>{state}</small>
        </div>
        <div className="camera">
          {stream ? (
            <video ref={video} autoPlay playsInline muted />
          ) : (
            <>
              <Video size={32} />
              <span>Waiting for camera stream</span>
            </>
          )}
        </div>
      </section>
      <section className="panel">
        <div className="section-head">
          <h2>Manual drive</h2>
        </div>
        <p>
          {enabled
            ? "Hold a direction to move. Release to stop."
            : "Select the Teleoperation service in Settings to drive manually."}
        </p>
        {session.mode === "manual" &&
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
              disabled={!ready}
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
    </div>
  );
}
