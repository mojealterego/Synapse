import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { cp, mkdir, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { hardenManifestFile } from "./harden-manifest.mjs";
import { rewriteCapacitorCoreImports } from "./rewrite-plugin-imports.mjs";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const androidProject = resolve(projectRoot, "android");
const webRoot = resolve(projectRoot, "../web");
const webConfig = resolve(webRoot, "native-config.js");
const nativeTemplate = resolve(projectRoot, "native/android/app/src/main/java/com/synapse/game");
const nativeResourceTemplate = resolve(projectRoot, "native/android/app/src/main/res");
const nativeTarget = resolve(androidProject, "app/src/main/java/com/synapse/game");
const nativeResourceTarget = resolve(androidProject, "app/src/main/res");
const manifestPath = resolve(androidProject, "app/src/main/AndroidManifest.xml");
const capacitorCore = resolve(projectRoot, "node_modules/@capacitor/core/dist/esm");
const capacitorApp = resolve(projectRoot, "node_modules/@capacitor/app/dist/esm");
const capacitorHaptics = resolve(projectRoot, "node_modules/@capacitor/haptics/dist/esm");
const webVendorRoot = resolve(webRoot, "vendor");
const webVendorCore = resolve(webVendorRoot, "capacitor-core");
const webVendorApp = resolve(webVendorRoot, "capacitor-app");
const webVendorHaptics = resolve(webVendorRoot, "capacitor-haptics");

function run(args) {
  const executable = process.platform === "win32" ? "npx.cmd" : "npx";
  const result = spawnSync(executable, ["--no-install", "cap", ...args], {
    cwd: projectRoot,
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`Capacitor command failed: cap ${args.join(" ")} (exit ${result.status ?? "unknown"})`);
  }
}

if (!existsSync(resolve(projectRoot, "node_modules/@capacitor/cli"))) {
  throw new Error("Capacitor CLI is missing. Run npm install in apps/android first.");
}
if (!existsSync(resolve(webRoot, "index.html"))) {
  throw new Error("Web client is missing at apps/web/index.html.");
}
if (!existsSync(nativeTemplate) || !existsSync(nativeResourceTemplate)) {
  throw new Error("Native Android plugin or resource source is missing.");
}
if (!existsSync(capacitorCore) || !existsSync(capacitorApp) || !existsSync(capacitorHaptics)) {
  throw new Error("Capacitor Core, App or Haptics ESM runtime is missing from node_modules.");
}

try {
  if (!existsSync(androidProject)) {
    run(["add", "android"]);
  }

  await mkdir(nativeTarget, { recursive: true });
  await cp(nativeTemplate, nativeTarget, { recursive: true, force: true });
  await mkdir(nativeResourceTarget, { recursive: true });
  await cp(nativeResourceTemplate, nativeResourceTarget, { recursive: true, force: true });
  await hardenManifestFile(manifestPath);

  // The Android build receives the pinned Capacitor ESM runtime as a local-only vendor asset.
  await mkdir(webVendorRoot, { recursive: true });
  await cp(capacitorCore, webVendorCore, { recursive: true, force: true });
  await cp(capacitorApp, webVendorApp, { recursive: true, force: true });
  await cp(capacitorHaptics, webVendorHaptics, { recursive: true, force: true });
  const coreIndex = resolve(webVendorCore, "index.js");
  await rewriteCapacitorCoreImports(webVendorApp, coreIndex);
  await rewriteCapacitorCoreImports(webVendorHaptics, coreIndex);
  run(["sync", "android"]);
} finally {
  await rm(webVendorRoot, { recursive: true, force: true });
  await writeFile(
    webConfig,
    '/* No default API host. The game lobby asks for the production HTTPS origin. */\nwindow.SYNAPSE_API_BASE = "";\n',
    { encoding: "utf8" },
  );
}
