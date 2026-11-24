import CameraPanel from "./vendor/nav/components/CameraPanel";
import React, { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  FolderOpen,
  House,
  Layers3,
  Link2,
  Map,
  Radio,
  Settings,
  SlidersHorizontal,
  SquarePlus,
} from "lucide-react";
import "@fontsource/inter/latin-400.css";
import "@fontsource/inter/latin-600.css";
import "@fontsource/inter/latin-700.css";
import "./vendor/nav/index.css";
import "./style.css";
import { api, defaultRosbridgeUrl } from "./vendor/nav/api";
import MappingPage from "./vendor/nav/pages/MappingPage";
import EditMapPage from "./vendor/nav/pages/EditMapPage";
import NavigationPage from "./vendor/nav/pages/NavigationPage";
import ErrorBoundary from "./vendor/nav/components/ErrorBoundary";
import RunstopButton from "./vendor/nav/components/RunstopButton";
import { useRobotReadiness } from "./vendor/nav/hooks/useRobotReadiness";
import { useRunstop } from "./vendor/nav/hooks/useRunstop";
import { saveSettings, session } from "./connection";
import ConnectionDialog from "./ConnectionDialog";
import DashboardDialog from "./DashboardDialog";
import MapImage from "./MapImage";
import Manual from "./Manual";

const pages = {
  Home: House,
  Mapping: Map,
  Control: SlidersHorizontal,
  Settings: Settings,
};
const demo = session.mode === "demo",
  manual = session.mode === "manual";
const libraryKey = "stretch.map." + session.mode + "." + session.nav;
const connectionResumeKey = "stretch.dashboard.resumeConnection";

function setNavigationConnection(connected, signal = AbortSignal.timeout(12000)) {
  return api("/api/robot/connection", {
    method: "POST",
    body: JSON.stringify({ connected }),
    signal,
  });
}

function App() {
  const [page, setPage] = useState("Home"),
    [tab, setTab] = useState("Saved Maps"),
    [maps, setMaps] = useState([]);
  const [selected, select] = useState(localStorage.getItem(libraryKey) || ""),
    [name, setName] = useState("");
  const [status, setStatus] = useState(null),
    [error, fail] = useState(""),
    [busy, setBusy] = useState(false),
    [link, setLink] = useState(null);
  const [form, setForm] = useState({ ...session }),
    [test, setTest] = useState("");
  const [connectionStep, setConnectionStep] = useState(() =>
    sessionStorage.getItem(connectionResumeKey) ? "connect" : null,
  );
  const [pickingMap, setPickingMap] = useState(false);
  const [manualAttempt, setManualAttempt] = useState(0);
  const [manualError, setManualError] = useState("");

  useEffect(() => sessionStorage.removeItem(connectionResumeKey), []);

  const refresh = useCallback(async () => {
    if (manual) return;
    try {
      const data = await api("/api/status", {
        signal: AbortSignal.timeout(4500),
      });
      if (!data.ok) throw Error("Invalid backend response");
      setStatus(data);
    } catch {
      setStatus(null);
    }
  }, []);
  const library = useCallback(async () => {
    if (manual) return;
    try {
      const data = await api("/api/maps");
      setMaps(data.maps || []);
    } catch {
      setMaps([]);
    }
  }, []);
  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, [refresh]);
  useEffect(() => {
    library();
  }, [library, page, tab, status?.ok]);
  const navEnabled = !demo && !manual && status?.robot_connected === true;
  const readiness = useRobotReadiness({ enabled: navEnabled });
  const runstop = useRunstop({ ...readiness, onError: fail });
  const robot = { ...readiness, runstop };
  const connected = manual
    ? !!link
    : navEnabled && readiness.readiness?.server_ok === true;
  const active = status?.active_mode;
  const running = ["navigation", "mapping"].includes(active);
  const launches = Object.entries(status?.processes || {});
  const dockAvailable = launches.some(
    ([key, v]) => key.startsWith("mode:navigation:docking:") && v.running,
  );
  const navArgs = status?.processes?.["mode:navigation"]?.command || [];
  const mapArgument =
    Array.isArray(navArgs) && navArgs.find((arg) => arg.startsWith("map:="));
  const liveMap = mapArgument && mapArgument.split("/").at(-2);
  const state = demo
    ? "Robot disconnected"
    : connected
      ? "Robot connected"
      : "Robot disconnected";
  const saved =
    active === "navigation" && liveMap
      ? liveMap
      : maps.find((m) => m.name === selected)?.name || "";
  const rosURL = manual ? "" : defaultRosbridgeUrl(status?.rosbridge_port || 9090);
  const remember = (n) => {
    select(n);
    localStorage.setItem(libraryKey, n);
  };
  const go = (p) => {
    if (p !== "Control") {
      setManualAttempt(0);
      setManualError("");
    }
    setPage(p);
    fail("");
  };
  const setup = (t) => {
    go("Mapping");
    setTab(t);
  };
  const load = (n, p) => {
    remember(n);
    if (p === "Edit Map") setup(p);
    else go("Control");
  };
  function applyGuidedSettings(value) {
    if (
      value.mode === session.mode &&
      value[value.mode] === session[value.mode]
    ) {
      return false;
    }
    if (running) {
      throw Error("Stop the active robot mode before switching services.");
    }
    saveSettings(value);
    sessionStorage.setItem(connectionResumeKey, "1");
    location.reload();
    return true;
  }
  async function connectNavigation(signal) {
    const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(12000)]);
    const service = await api("/api/status", { signal: requestSignal });
    if (!service?.ok || typeof service.robot_connected !== "boolean") {
      throw Error("No Navigation service found at this address.");
    }
    if (!service.robot_connected) {
      const result = await setNavigationConnection(true, requestSignal);
      if (!result?.robot_connected) {
        throw Error("The Navigation service did not connect.");
      }
    }
    await refresh();
  }
  function startGuidedTeleoperation() {
    setManualError("");
    setManualAttempt((attempt) => attempt + 1);
    go("Control");
  }
  function resetGuidedTeleoperation() {
    if (manualAttempt) go("Home");
  }
  function closeConnectionDialog() {
    if (!connected) resetGuidedTeleoperation();
    setConnectionStep(null);
  }
  const options = {
    rosbridgeUrl: rosURL,
    robot,
    onStatusRefresh: refresh,
    onBusy: setBusy,
    onError: fail,
  };
  const busyMode =
    running &&
    ((active === "mapping" && tab !== "Create Map") || active === "navigation");
  function unavailable(text) {
    return (
      <div className="empty">
        <Radio size={26} />
        <p>{text}</p>
        <button className="secondary" onClick={() => go("Settings")}>
          Connection settings
        </button>
      </div>
    );
  }
  return (
    <>
      <header className="top-bar">
        <div className="top-bar-inner">
          <nav aria-label="Main navigation">
            {Object.entries(pages).map(([label, Icon]) => (
              <button
                key={label}
                aria-current={page === label ? "page" : undefined}
                onClick={() => go(label)}
                disabled={busy}
              >
                <Icon size={19} aria-hidden="true" />
                {label}
              </button>
            ))}
          </nav>
          <span
            className={connected ? "robot-status on" : "robot-status"}
            role="status"
          >
            {state}
          </span>
        </div>
      </header>
      {connectionStep && (
        <ConnectionDialog
          initialStep={connectionStep}
          connected={connected}
          manualError={manualError}
          onApply={applyGuidedSettings}
          onConnectNavigation={connectNavigation}
          onConnectManual={startGuidedTeleoperation}
          onResetManual={resetGuidedTeleoperation}
          onClose={closeConnectionDialog}
        />
      )}
      {pickingMap && (
        <DashboardDialog
          title="Load Existing Map"
          onClose={() => setPickingMap(false)}
        >
          {running ? (
            <p>Stop the active robot mode before loading another map.</p>
          ) : maps.length ? (
            <ul className="map-picker">
              {maps.map(({ name: mapName }) => (
                <li key={mapName}>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      setPickingMap(false);
                      load(mapName, "Control");
                    }}
                  >
                    {mapName} <ArrowRight size={16} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p>
              {manual
                ? "Choose Navigation in Settings to access the robot’s maps."
                : status
                  ? "There are no saved maps yet."
                  : "Map library unavailable. Check the service connection."}
            </p>
          )}
          <div className="dialog-actions">
            <button
              type="button"
              className="secondary"
              onClick={() => setPickingMap(false)}
            >
              Cancel
            </button>
          </div>
        </DashboardDialog>
      )}
      <main>
        <div className="body">
          {navEnabled && page !== "Control" && (
            <RunstopButton
              engaged={runstop.engaged}
              pending={runstop.pending}
              onEngage={runstop.engage}
              onRelease={runstop.release}
            />
          )}
          {error && (
            <div className="error-box" role="alert">
              {error}
              <button onClick={() => fail("")}>Dismiss</button>
            </div>
          )}
          {page === "Home" && (
            <>
              <h1>Welcome to your workspace</h1>
              <div className="action-grid">
                {[
                  {
                    id: "connect-robot",
                    Icon: Link2,
                    title: "Connect Robot",
                    description: connected
                      ? "Robot connected"
                      : "Set up Navigation or Teleoperation.",
                    onClick: () => setConnectionStep("service"),
                    disabled: connected,
                    dialog: true,
                  },
                  {
                    id: "load-map",
                    Icon: FolderOpen,
                    title: "Load Existing Map",
                    description: "Choose a map to open in Control.",
                    onClick: () => setPickingMap(true),
                    dialog: true,
                  },
                  {
                    id: "create-map",
                    Icon: SquarePlus,
                    title: "Create New Map",
                    description: "Map a new environment with Stretch’s LiDAR.",
                    onClick: () => setup("Create Map"),
                  },
                  {
                    id: "saved-maps",
                    Icon: Layers3,
                    title: "View Saved Maps",
                    description: "Browse and edit maps in your library.",
                    onClick: () => setup("Saved Maps"),
                  },
                ].map(({ id, Icon, title, description, onClick, disabled, dialog }) => (
                  <button
                    key={id}
                    type="button"
                    className="action-card"
                    aria-labelledby={id + "-title"}
                    aria-describedby={id + "-description"}
                    aria-haspopup={dialog ? "dialog" : undefined}
                    disabled={disabled}
                    onClick={onClick}
                  >
                    <span className="tile-icon" aria-hidden="true">
                      <Icon />
                    </span>
                    <span className="action-title" id={id + "-title"}>
                      {title}
                    </span>
                    <span className="action-description" id={id + "-description"}>
                      {description}
                    </span>
                    {!disabled && (
                      <ArrowRight className="card-arrow" size={19} aria-hidden="true" />
                    )}
                  </button>
                ))}
              </div>
            </>
          )}
          {page === "Mapping" && (
            <>
              <h1>Mapping &amp; Setup</h1>
              <div className="tabs">
                {["Create Map", "Edit Map", "Saved Maps"].map((t) => (
                  <button
                    key={t}
                    disabled={busy}
                    aria-pressed={t === tab}
                    onClick={() => setTab(t)}
                  >
                    {t}
                  </button>
                ))}
              </div>
              {tab === "Saved Maps" && (
                <>
                  <div className="section-head">
                    <h2>Saved maps</h2>
                    <small>{maps.length} environments</small>
                  </div>
                  <div className="library">
                    {maps.map((m) => (
                      <article className="map-card" key={m.name}>
                        <MapImage name={m.name} />
                        <h3>{m.name}</h3>
                        <div>
                          <button
                            className="primary"
                            disabled={running}
                            onClick={() => load(m.name, "Control")}
                          >
                            Load map
                          </button>
                          <button
                            className="secondary"
                            disabled={running}
                            onClick={() => load(m.name, "Edit Map")}
                          >
                            Edit
                          </button>
                        </div>
                      </article>
                    ))}
                  </div>
                  {!maps.length &&
                    unavailable(
                      status
                        ? "Your map library is empty."
                        : "Map library unavailable. Check the service connection.",
                    )}
                </>
              )}
              {tab === "Edit Map" &&
                (busyMode ? (
                  unavailable("Stop the active robot mode before editing maps.")
                ) : status ? (
                  <section className="upstream">
                    <ErrorBoundary onError={fail}>
                      <EditMapPage
                        initialMapName={saved}
                        onBusy={setBusy}
                        onError={fail}
                      />
                    </ErrorBoundary>
                  </section>
                ) : (
                  unavailable("Connect the map library to open the editor.")
                ))}
              {tab === "Create Map" && (
                <>
                  <div className="panel">
                    <label className="field">
                      Environment name
                      <input
                        placeholder="Classroom and hallway"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        disabled={running}
                      />
                    </label>
                  </div>
                  {navEnabled &&
                  active !== "navigation" &&
                  (name.trim() || active === "mapping") ? (
                    <div className="upstream working">
                      <MappingPage
                        {...options}
                        initialMapName={name.trim() || "new_map"}
                        mappingActive={active === "mapping"}
                        onSaved={(n) => {
                          remember(n);
                          library();
                        }}
                      />
                    </div>
                  ) : (
                    unavailable(
                      active === "navigation"
                        ? "Stop navigation before starting mapping."
                        : navEnabled
                          ? "Enter an environment name to begin."
                          : "Live mapping requires the robot navigation service and a physical gamepad.",
                    )
                  )}
                </>
              )}
            </>
          )}
          {page === "Control" && (
            <>
              <h1>Control</h1>
              {!demo && (
                <p className="intro">
                  {manual
                    ? "Manual base control and robot camera."
                    : "Localize Stretch on a saved map and choose a destination."}
                </p>
              )}
              <div className="metrics">
                {[
                  [
                    "Connection",
                    demo
                      ? link
                        ? "Demo peer online"
                        : "Demo · offline"
                      : state,
                  ],
                  [
                    "Battery",
                    link?.battery != null
                      ? link.battery + "%"
                      : connected && readiness.readiness?.battery_soc != null
                        ? Math.round(readiness.readiness.battery_soc) + "%"
                        : "Unavailable",
                  ],
                  [
                    "Readiness",
                    link
                      ? link.ready
                        ? "Drive ready"
                        : "Waiting"
                      : connected
                        ? readiness.readiness?.homed
                          ? "Homed"
                          : "Needs homing"
                        : "Unavailable",
                  ],
                  [
                    "Active mode",
                    manual && link
                      ? "Manual"
                      : active || (status ? "Idle" : "Unavailable"),
                  ],
                ].map(([k, v]) => (
                  <div key={k}>
                    <small>{k}</small>
                    <strong>{v}</strong>
                  </div>
                ))}
              </div>
              {(demo || manual) && (
                <Manual
                  key={manualAttempt}
                  enabled
                  initialJoined={manualAttempt > 0}
                  onStatus={setLink}
                  onConnectionError={setManualError}
                />
              )}
              {navEnabled && active !== "navigation" && (
                <div className="panel camera-preview">
                  <h2>Head camera</h2>
                  <CameraPanel rosbridgeUrl={rosURL} onError={fail} />
                </div>
              )}
              {navEnabled && (
                <RunstopButton
                  engaged={runstop.engaged}
                  pending={runstop.pending}
                  onEngage={runstop.engage}
                  onRelease={runstop.release}
                />
              )}
              <div className="section-head">
                <h2>Map &amp; navigation</h2>
                {!running && (
                  <button
                    className="secondary"
                    onClick={() => setup("Saved Maps")}
                  >
                    Choose map
                  </button>
                )}
              </div>
              {saved && (
                <div className="selected-map">
                  <MapImage name={saved} />
                  <div>
                    <small>Loaded environment</small>
                    <h3>{saved}</h3>
                  </div>
                </div>
              )}
              {navEnabled && active !== "mapping" ? (
                <div className="upstream working">
                  <NavigationPage
                    key={saved}
                    {...options}
                    initialMapName={saved}
                    navActive={active === "navigation"}
                    onMapChange={remember}
                    dockAvailable={dockAvailable}
                  />
                </div>
              ) : (
                active === "mapping" && (
                  <p className="note">Stop mapping to start navigation.</p>
                )
              )}
            </>
          )}
          {page === "Settings" && (
            <>
              <h1>Settings</h1>
              <form
                className="panel settings"
                onSubmit={(e) => {
                  e.preventDefault();
                  try {
                    saveSettings({ ...form });
                    location.reload();
                  } catch (err) {
                    fail(err.message);
                  }
                }}
              >
                <h2>Connection settings</h2>
                <label className="field">
                  Workspace service
                  <select
                    value={form.mode}
                    disabled={running}
                    onChange={(e) => setForm({ ...form, mode: e.target.value })}
                  >
                    <option value="demo">Local demo</option>
                    <option value="nav">Robot · Navigation</option>
                    <option value="manual">Robot · Teleoperation</option>
                  </select>
                </label>
                {form.mode !== "demo" && (
                  <label className="field">
                    Service address
                    <input
                      required
                      value={form[form.mode]}
                      onChange={(e) =>
                        setForm({ ...form, [form.mode]: e.target.value })
                      }
                    />
                  </label>
                )}
                <p>
                  {form.mode === "demo"
                    ? "Edit local sample maps and connect the simulated camera peer from Control."
                    : "Stop the other robot launcher before starting this service. Each launcher owns the Stretch driver."}
                </p>
                <button className="primary" disabled={running}>
                  Apply connection
                </button>
                {running && (
                  <p>Stop the active robot mode before switching services.</p>
                )}
              </form>
              <section className="panel settings">
                <h2>Current connection</h2>
                <p>
                  {manual
                    ? "Open Control to test the WebRTC operator seat."
                    : status
                      ? "Navigation API reachable. " + state + "."
                      : "Navigation API unavailable."}
                </p>
                {!manual && (
                  <button
                    className="secondary"
                    onClick={async () => {
                      await refresh();
                      await library();
                      setTest(
                        "Connection checked at " +
                          new Date().toLocaleTimeString(),
                      );
                    }}
                  >
                    Test connection
                  </button>
                )}
                {manual && (
                  <button onClick={() => go("Control")}>Open Control</button>
                )}{" "}
                {session.mode === "nav" && status && !running && (
                  <button
                    className="secondary"
                    onClick={async () => {
                      try {
                        await setNavigationConnection(!status.robot_connected);
                        await refresh();
                      } catch (e) {
                        fail(e.message);
                      }
                    }}
                  >
                    {status.robot_connected
                      ? "Disconnect navigation backend"
                      : "Connect navigation backend"}
                  </button>
                )}
                <p role="status">{test}</p>
              </section>
            </>
          )}
        </div>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
