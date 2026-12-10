// Runs the engine and the interface for development: `npm run dev`, or `npm run dev:fixture` for
// the app with no account, watching synthetic sessions in a temporary folder.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import process from "node:process";

const root = resolve(import.meta.dirname, "..");
const fixture = process.argv.includes("--fixture");
const port = process.env.SENSOR_API_PORT || "8766";
const env = { ...process.env, SENSOR_API_PORT: port };
let scratch = null;

if (fixture) {
  scratch = mkdtempSync(join(tmpdir(), "sensor-fixture-"));
  Object.assign(env, {
    SENSOR_FIXTURE: "1",
    SENSOR_DATA_DIR: join(scratch, "data"),
    CLAUDE_CONFIG_DIR: join(scratch, "claude"),
    CODEX_HOME: join(scratch, "codex"),
  });
  console.log(`Fixture folder: ${scratch}`);
  console.log(
    `Add sessions with: uv run --no-sync --project backend python scripts/fixture_sessions.py --claude-home ${env.CLAUDE_CONFIG_DIR} --codex-home ${env.CODEX_HOME}`,
  );
}

const children = [
  spawn(
    "uv",
    ["run", "--no-sync", "--project", "backend", "uvicorn", "--factory", "sensor.main:development_app", "--port", port],
    { cwd: root, env, stdio: "inherit" },
  ),
  spawn("npm", ["--prefix", "frontend", "run", "dev"], { cwd: root, env, stdio: "inherit" }),
];
console.log("Sensor: http://127.0.0.1:5174");

let stopping = false;
function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) child.kill("SIGTERM");
  if (scratch) rmSync(scratch, { recursive: true, force: true });
  process.exit(code);
}
for (const child of children) child.on("exit", (code) => stop(code ?? 0));
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
