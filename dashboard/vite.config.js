import { defineConfig } from "vite";
import { soundboardPlugin } from "./soundboard-plugin.js";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { Agent } from "node:https";

const localTeleop = process.env.VITE_LOCAL_STRETCH === "1" ? {
  "/socket.io": {
    target: "https://localhost:8443",
    ws: true,
    agent: new Agent({ ca: readFileSync("/etc/ssl/certs/ca-certificates.crt") }),
  },
} : {};

// Read the same fleet parameters used by the installed Stretch body stack.
const wheelWatchdogsEnabled = process.env.VITE_LOCAL_STRETCH === "1" &&
  spawnSync(process.env.DASHBOARD_ROBOT_PYTHON || ".venv-robot/bin/python", [
    "-c",
    "from stretch4_body.core.robot_params import RobotParams as P\n" +
    "params = P.get_params()[1]\n" +
    "raise SystemExit(not (P.are_params_valid() and all(params[f'hello-motor-omni-{i}']['gains']['enable_vel_watchdog'] == 1 for i in range(3))))",
  ], { timeout: 5000 }).status === 0;

export default defineConfig({
  define: { "import.meta.env.LOCAL_WHEEL_WATCHDOGS": JSON.stringify(wheelWatchdogsEnabled) },
  plugins: [react(), ...(process.env.VITE_LOCAL_STRETCH === "1" ? [soundboardPlugin(8080)] : [])],
  resolve: {
    alias: {
      shared: fileURLToPath(new URL("./src/vendor/shared", import.meta.url)),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5184,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8093", ...localTeleop },
  },
  preview: {
    host: "127.0.0.1",
    port: 5184,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8093", ...localTeleop },
  },
});
