import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const androidProject = resolve(projectRoot, "android");
const webConfig = resolve(projectRoot, "../web/native-config.js");

function run(args) {
  const executable = process.platform === "win32" ? "npx.cmd" : "npx";
  const result = spawnSync(executable, ["--no-install", "cap", ...args], {
    cwd: projectRoot,
    stdio: "inherit",
    shell: process.platform === "win32"
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`Capacitor command failed: cap ${args.join(" ")} (exit ${result.status ?? "unknown"})`);
  }
}

if (!existsSync(resolve(projectRoot, "node_modules/@capacitor/cli"))) {
  throw new Error("Capacitor CLI is missing. Run npm install in apps/android first.");
}
if (!existsSync(resolve(projectRoot, "../web/index.html"))) {
  throw new Error("Web client is missing at apps/web/index.html.");
}

try {
  if (existsSync(androidProject)) {
    run(["sync", "android"]);
  } else {
    run(["add", "android"]);
    run(["sync", "android"]);
  }
} finally {
  // Restore the tracked blank web config after Capacitor copied the build-time origin into Android assets.
  await writeFile(
    webConfig,
    '/* No default API host. The game lobby asks for the production HTTPS origin. */\nwindow.SYNAPSE_API_BASE = "";\n',
    { encoding: "utf8" },
  );
}
