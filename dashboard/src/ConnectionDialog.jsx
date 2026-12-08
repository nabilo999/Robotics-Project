import React, { useEffect, useRef, useState } from "react";
import { localStretch, session } from "./connection";
import DashboardDialog from "./DashboardDialog";

export default function ConnectionDialog({
  initialStep,
  connected,
  manualError,
  onApply,
  onConnectNavigation,
  onConnectManual,
  onResetManual,
  onClose,
}) {
  const [step, setStep] = useState(initialStep);
  const [draft, setDraft] = useState(() => ({
    ...session,
    mode: session.mode === "manual" ? "manual" : "nav",
  }));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const request = useRef(null);
  const addressField = useRef(null);
  const resultHeading = useRef(null);
  const teleoperation = draft.mode === "manual";
  const serviceName = teleoperation ? "Teleoperation" : "Navigation";
  const done = step === "connect" && connected;
  const connectionError = error || (teleoperation && step === "connect" ? manualError : "");
  const connecting = pending && !done && !connectionError;

  let submitLabel = "Next";
  if (step === "connect") {
    if (done) submitLabel = "Done";
    else if (connecting) submitLabel = "Connecting…";
    else submitLabel = connectionError ? "Retry" : "Connect";
  }

  useEffect(() => {
    addressField.current?.focus();
    resultHeading.current?.focus();
  }, [step, done]);

  useEffect(() => {
    if (done) setPending(false);
  }, [done]);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!connecting) return;
    const timer = setTimeout(() => {
      request.current?.abort();
      setPending(false);
      setError(
        teleoperation
          ? "No live telemetry received. Check the robot’s Teleoperation launcher and try again."
          : "The robot did not report ready. Check that Stretch is powered on and try again.",
      );
    }, 25000);
    return () => clearTimeout(timer);
  }, [connecting, teleoperation]);

  function submit(event) {
    event.preventDefault();
    if (done) {
      onClose();
      return;
    }
    if (connecting) return;
    setError("");
    if (step === "service") {
      setStep("address");
    } else if (step === "address") {
      try {
        if (!onApply({ ...draft, [draft.mode]: draft[draft.mode].trim() })) {
          setStep("connect");
        }
      } catch (err) {
        setError(err.message);
      }
    } else {
      setPending(true);
      if (teleoperation) {
        onConnectManual();
        return;
      }
      const controller = new AbortController();
      request.current = controller;
      onConnectNavigation(controller.signal).catch((err) => {
        if (controller.signal.aborted) return;
        setPending(false);
        setError(
          err instanceof TypeError || err.name === "TimeoutError"
            ? "Cannot reach Navigation. Check the service address, network, and robot launcher."
            : err.message,
        );
      });
    }
  }

  function back() {
    setError("");
    setPending(false);
    if (step === "connect") onResetManual();
    setStep(step === "connect" ? "address" : "service");
  }

  return (
    <DashboardDialog title="Connect Robot" onClose={onClose}>
      <form onSubmit={submit} className="dialog-form">
        {step === "service" && (
          <>
            <h3>Choose a robot service</h3>
            <label className="field">
              Robot service
              <select
                value={draft.mode}
                onChange={(event) =>
                  setDraft({ ...draft, mode: event.target.value })
                }
              >
                <option value="nav">Navigation · Mapping and goals</option>
                {(!localStretch || session.mode === "manual") && (
                  <option value="manual">Teleoperation · Camera and manual driving</option>
                )}
              </select>
            </label>
          </>
        )}
        {step === "address" && (
          <>
            {localStretch && !teleoperation ? (
              <>
                <h3>Connect to the local dashboard</h3>
                <p>Leave the dashboard launcher running. Open Control after connecting to switch between Teleoperate and Patrol.</p>
              </>
            ) : (
              <>
                <h3>Start the service on Stretch</h3>
                <p>
                  Put Stretch and this computer on the same network. Stop any active
                  mode and the other robot launcher before starting this service.
                </p>
                <p>
                  {teleoperation
                    ? "In the Teleoperation workspace on Stretch, run:"
                    : "In the ROS terminal on Stretch, run this with the robot’s network address:"}
                </p>
                <pre>
                  <code>
                    {teleoperation
                      ? "./launch_interface.sh"
                      : "stretch_nav_webapp --disconnected --host <robot-ip> --port 8080"}
                  </code>
                </pre>
              </>
            )}
            <label className="field">
              Service address
              <input
                ref={addressField}
                type="url"
                required
                value={draft[draft.mode]}
                onChange={(event) =>
                  setDraft({ ...draft, [draft.mode]: event.target.value })
                }
              />
            </label>
            <p className="dialog-help">
              {teleoperation
                ? "Use the robot’s HTTPS address and a certificate trusted by this computer."
                : localStretch
                  ? "The on-robot launcher uses http://127.0.0.1:8080."
                  : "Use the same address and port as the launcher, for example http://192.168.1.42:8080."}
            </p>
          </>
        )}
        {step === "connect" && (
          <>
            <h3 ref={resultHeading} tabIndex={-1}>
              {done ? "Robot connected" : "Connect to Stretch"}
            </h3>
            {done ? (
              <p>
                {teleoperation
                  ? "The operator session is open in Control."
                  : "The navigation service is ready."}
              </p>
            ) : (
              <p>
                {serviceName} at{" "}
                <strong className="service-address">{session[draft.mode]}</strong>
              </p>
            )}
            {connecting && <p role="status">Waiting for Stretch to report in…</p>}
            {connectionError && !done && (
              <p className="dialog-error" role="alert">
                {connectionError}
              </p>
            )}
          </>
        )}
        {step === "address" && error && (
          <p className="dialog-error" role="alert">{error}</p>
        )}
        <div className="dialog-actions">
          {!done && (
            <button type="button" className="secondary" onClick={onClose}>
              Cancel
            </button>
          )}
          {!done && step !== "service" && (
            <button
              type="button"
              className="secondary"
              onClick={back}
              disabled={connecting}
            >
              Back
            </button>
          )}
          <button type="submit" className="primary" disabled={connecting}>
            {submitLabel}
          </button>
        </div>
      </form>
    </DashboardDialog>
  );
}
