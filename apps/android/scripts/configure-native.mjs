import { writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createNativeConfigSource, resolveApiOrigin } from "../native-config.mjs";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const webConfigPath = resolve(scriptDirectory, "../../web/native-config.js");
const apiOrigin = resolveApiOrigin(process.env.SYNAPSE_API_BASE || "");

await writeFile(webConfigPath, createNativeConfigSource(apiOrigin), {
  encoding: "utf8",
  mode: 0o644,
});

process.stdout.write(apiOrigin
  ? "Native API origin configured (origin is public, no secrets written).\n"
  : "Native API origin is unset; configure it in the lobby before joining a room.\n");
