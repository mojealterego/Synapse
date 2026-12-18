import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { rewriteCapacitorCoreImports } from "../scripts/rewrite-plugin-imports.mjs";

test("rewrites Capacitor core imports to a local ESM dependency", async () => {
  const root = await mkdtemp(join(tmpdir(), "synapse-capacitor-"));
  try {
    const plugin = join(root, "vendor", "capacitor-app");
    const core = join(root, "vendor", "capacitor-core", "index.js");
    await mkdir(plugin, { recursive: true });
    await mkdir(join(plugin, "nested"), { recursive: true });
    await mkdir(join(root, "vendor", "capacitor-core"), { recursive: true });
    await writeFile(core, "export const registerPlugin = () => {};", "utf8");
    await writeFile(
      join(plugin, "index.js"),
      'import { registerPlugin } from "@capacitor/core"; export const App = registerPlugin("App");',
      "utf8",
    );
    await writeFile(
      join(plugin, "nested", "web.js"),
      "import { WebPlugin } from '@capacitor/core'; export class AppWeb extends WebPlugin {}",
      "utf8",
    );

    const result = await rewriteCapacitorCoreImports(plugin, core);
    const index = await readFile(join(plugin, "index.js"), "utf8");
    const nested = await readFile(join(plugin, "nested", "web.js"), "utf8");

    assert.deepEqual(result, { scanned: 2, changed: 2 });
    assert.match(index, /from "\.\.\/capacitor-core\/index\.js"/);
    assert.match(nested, /from "\.\.\/\.\.\/capacitor-core\/index\.js"/);
    assert.doesNotMatch(index + nested, /@capacitor\/core/);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("does not modify modules without a bare Capacitor core import", async () => {
  const root = await mkdtemp(join(tmpdir(), "synapse-capacitor-clean-"));
  try {
    const plugin = join(root, "vendor", "capacitor-haptics");
    const core = join(root, "vendor", "capacitor-core", "index.js");
    await mkdir(plugin, { recursive: true });
    await mkdir(join(root, "vendor", "capacitor-core"), { recursive: true });
    await writeFile(core, "export {};", "utf8");
    const modulePath = join(plugin, "index.js");
    const source = 'export const Haptics = { impact: async () => {} };';
    await writeFile(modulePath, source, "utf8");

    const result = await rewriteCapacitorCoreImports(plugin, core);
    assert.deepEqual(result, { scanned: 1, changed: 0 });
    assert.equal(await readFile(modulePath, "utf8"), source);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
