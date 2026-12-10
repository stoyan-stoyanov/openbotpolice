// Builds the engine with PyInstaller into backend/dist/sensor-backend, which Tauri bundles.
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import process from "node:process";

const backend = join(resolve(import.meta.dirname, ".."), "backend");
const result = spawnSync(
  "uv",
  ["run", "--no-sync", "pyinstaller", "--clean", "--noconfirm", "--distpath", "dist", "--workpath", "build", "sensor-backend.spec"],
  {
    cwd: backend,
    stdio: "inherit",
    env: { ...process.env, PYINSTALLER_CONFIG_DIR: join(backend, "build", "pyinstaller-config") },
  },
);
if (result.status !== 0) process.exit(result.status ?? 1);
const executable = join(backend, "dist", "sensor-backend", "sensor-backend");
if (!existsSync(executable)) throw new Error(`PyInstaller did not create ${executable}`);
process.stdout.write(`Prepared the engine: ${executable}\n`);
