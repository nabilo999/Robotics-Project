import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { soundboardPlugin } from "./soundboard-plugin.js";
import { localAssistantPlugin } from "./local-assistant-plugin.js";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import { Agent } from "node:https";

const localTeleop = process.env.VITE_LOCAL_STRETCH === "1" ? {
  "/socket.io": { target: "https://localhost:8443", ws: true,
    agent: new Agent({ ca: readFileSync("/etc/ssl/certs/ca-certificates.crt") }) },
} : {};
export default defineConfig({
  plugins: [react(), soundboardPlugin(8081), localAssistantPlugin()],
  resolve: {
    alias: {
      shared: fileURLToPath(new URL("./src/vendor/shared", import.meta.url)),
    },
  },
  server: {
    watch: { ignored: ['**/maps/**'] },
    host: "127.0.0.1",
    port: 5185,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8094", ...localTeleop },
  },
  preview: {
    host: "127.0.0.1",
    port: 5185,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8094", ...localTeleop },
  },
});
