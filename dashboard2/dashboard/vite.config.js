import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      shared: fileURLToPath(new URL("./src/vendor/shared", import.meta.url)),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5185,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8094" },
  },
  preview: {
    host: "127.0.0.1",
    port: 5185,
    strictPort: true,
    proxy: { "/api": "http://127.0.0.1:8094" },
  },
});
