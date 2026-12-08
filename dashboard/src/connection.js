export const localStretch = import.meta.env.VITE_LOCAL_STRETCH === "1";
const defaults = {
  mode: localStretch ? "nav" : "demo",
  nav: localStretch ? "http://127.0.0.1:8080" : "http://stretch.local:8080",
  manual: localStretch ? "https://localhost:8443" : "https://stretch.local",
};
export function settings() {
  try {
    const config = {
      ...defaults,
      ...JSON.parse(
        localStorage.getItem("stretch.dashboard.connection") || "{}",
      ),
    };
    if (localStretch && config.mode === "nav" && config.nav === defaults.nav &&
        ["https://localhost", "https://localhost/"].includes(config.manual)) {
      config.manual = defaults.manual;
    }
    return config;
  } catch {
    return defaults;
  }
}
export function saveSettings(value) {
  for (const field of ["nav", "manual"]) {
    const url = new URL(value[field]);
    if (
      !["http:", "https:"].includes(url.protocol) ||
      url.username ||
      url.password ||
      url.pathname !== "/" ||
      url.search ||
      url.hash
    )
      throw Error(
        "Enter a service address including http:// or https:// and its port.",
      );
    value[field] = url.origin;
  }
  if (value.mode !== "demo" && !value.manual.startsWith("https://"))
    throw Error("Robot teleoperation requires HTTPS.");
  localStorage.setItem("stretch.dashboard.connection", JSON.stringify(value));
}
export const session = settings();
export const localSupervisor = localStretch && session.mode === "nav" && session.nav === defaults.nav;
export function apiOrigin() {
  const config = session;
  if (config.mode === "manual")
    throw Error("Navigation service is inactive in manual mode.");
  return config.mode === "nav" ? config.nav : "";
}
export const manualOrigin = () =>
  session.mode === "demo" ? "http://127.0.0.1:4194" : session.manual;
