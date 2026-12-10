import path from "node:path";
import { readFileSync } from "node:fs";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The released version, from the desktop app's own configuration.
const appVersion = JSON.parse(
  readFileSync(path.resolve(import.meta.dirname, "../src-tauri/tauri.conf.json"), "utf8"),
).version;
const engine = `http://127.0.0.1:${process.env.SENSOR_API_PORT || "8766"}`;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { __APP_VERSION__: JSON.stringify(appVersion) },
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "./src") } },
  // In a browser during development, the engine is reached through this server.
  server: { proxy: { "/api": engine, "/health": engine } },
  test: { environment: "jsdom", setupFiles: "./src/test/setup.ts" },
});
