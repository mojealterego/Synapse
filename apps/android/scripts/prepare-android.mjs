import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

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
    throw new Error(`Capacitor command failed: cap ${args.join(" ")} (exit ${result.status ?? "unknown"})`);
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

  // Disable Android auto-backup for the Keystore-encrypted session blob and deny cleartext traffic.
  let manifest = await readFile(manifestPath, "utf8");
  let applicationFound = false;
  manifest = manifest.replace(/<application\\b([^>]*)>/s, (_match, rawAttributes) => {
    applicationFound = true;
    let attributes = rawAttributes;
    if (/\\bandroid:allowBackup\\s*=/.test(attributes)) {
      attributes = attributes.replace(/\\bandroid:allowBackup\\s*=\\s*"[^"]*"/, 'android:allowBackup="false"');
    } else {
      attributes += ' android:allowBackup="false"';
    }
    if (/\\bandroid:usesCleartextTraffic\\s*=/.test(attributes)) {
      attributes = attributes.replace(/\\bandroid:usesCleartextTraffic\\s*=\\s*"[^"]*"/, 'android:usesCleartextTraffic="false"');
    } else {
      attributes += ' android:usesCleartextTraffic="false"';
    }
    return `<application${attributes}>`;
  });
  if (!applicationFound) throw new Error("Generated AndroidManifest.xml has no application element.");
  await writeFile(manifestPath, manifest, "utf8");

  // Copy only the Capacitor Core ESM runtime for the native WebView build.
  // The generated vendor directory is removed from the tracked web source after sync.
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
