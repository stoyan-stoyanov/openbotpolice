// Set Sensor's version everywhere it is recorded, and date CHANGELOG.md's Unreleased section as that
// version's: `node scripts/version.mjs 0.2.0`. The interface reads it from tauri.conf.json.
import { readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { closeUnreleased } from "./changelog.mjs";

const version = process.argv[2];
if (!/^\d+\.\d+\.\d+$/.test(version ?? "")) {
  console.error("Usage: node scripts/version.mjs <major.minor.patch>");
  process.exit(1);
}
const root = resolve(import.meta.dirname, "..");
const files = [
  ["package.json", /("version":\s*")[^"]+(")/],
  ["frontend/package.json", /("version":\s*")[^"]+(")/],
  ["frontend/package-lock.json", /("name":\s*"sensor-frontend",\s*"version":\s*")[^"]+(")/g],
  ["src-tauri/tauri.conf.json", /("version":\s*")[^"]+(")/],
  ["src-tauri/Cargo.toml", /(\[package\][\s\S]*?\nversion = ")[^"]+(")/],
  ["src-tauri/Cargo.lock", /(name = "sensor"\nversion = ")[^"]+(")/],
  ["backend/pyproject.toml", /(\[project\][\s\S]*?\nversion = ")[^"]+(")/],
  ["backend/uv.lock", /(name = "sensor-backend"\nversion = ")[^"]+(")/],
  ["backend/src/sensor/__init__.py", /(__version__ = ")[^"]+(")/],
  ["backend/openapi.json", /("title":\s*"Open Bot Police Local API",\s*"version":\s*")[^"]+(")/],
];
// Every file is checked before any is written, so a pattern that stopped matching changes nothing.
const updated = files.map(([file, pattern]) => {
  const path = join(root, file);
  const text = readFileSync(path, "utf8");
  if (!pattern.test(text)) throw new Error(`No version found in ${file}`);
  pattern.lastIndex = 0;
  return [path, text.replace(pattern, `$1${version}$2`)];
});
closeUnreleased(version);
for (const [path, text] of updated) writeFileSync(path, text);
console.log(`Version ${version}. Commit, merge, then tag: git tag v${version} && git push origin v${version}`);
