import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { cp, mkdir, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { hardenManifestFile } from "./harden-manifest.mjs";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const androidProject = resolve(projectRoot, "android");
const webRoot = resolve(projectRoot, "../web");
const webConfig = resolve(webRoot, "native-config.js");
const nativeTemplate = resolve(projectRoot, "native/android/app/src/main/java/com/synapse/game");
const nativeTarget = resolve(androidProject, "app/src/main/java/com/synapse/game");
const manifestPath = resolve(androidProject, "app/src/main/AndroidManifest.xml");
const capacitorCore = resolve(projectRoot, "node_modules/@capacitor/core/dist/esm");
const webVendor = resolve(webRoot, "vendor/capacitor-core");

function run(args) {
  const executable = process.platform === "win32" ? "npx.cmd" : "npx";
  const result = spawnSync(executable, ["--no-install", "cap", ...args], {
    cwd: projectRoot,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(\`Capacitor command failed: cap \${args.join(" ")} (exit \${result.status ?? "unknown"})\`);
  }
}

if (!existsSync(resolve(projectRoot, "node_modules/@capacitor/cli"))) {
  throw new Error("Capacitor CLI is missing. Run npm install in apps/android first.");
}
if (!existsSync(resolve(webRoot, "index.html"))) {
  throw new Error("Web client is missing at apps/web/index.html.");
}
if (!existsSync(nativeTemplate)) {
  throw new Error("Native Android plugin source is missing.");
}
if (!existsSync(capacitorCore)) {
  throw new Error("Capacitor Core ESM runtime is missing from node_modules.");
}

try {
  if (!existsSync(androidProject)) {
    run(["add", "android"]);
  }

  await mkdir(nativeTarget, { recursive: true });
  await cp(nativeTemplate, nativeTarget, { recursive: true, force: true });
  await hardenManifestFile(manifestPath);

  // The Android build receives the pinned Capacitor ESM runtime as a local-only vendor asset.
  await mkdir(dirname(webVendor), { recursive: true });
  await cp(capacitorCore, webVendor, { recursive: true, force: true });
  run(["sync", "android"]);
} finally {
  await rm(webVendor, { recursive: true, force: true });
  await writeFile(
    webConfig,
    '/* No default API host. The game lobby asks for the production HTTPS origin. */\nwindow.SYNAPSE_API_BASE = "";\n',
    { encoding: "utf8" },
  );
}
