import { readFile, readdir, writeFile } from "node:fs/promises";
import { dirname, relative, resolve, sep } from "node:path";

async function collectJavaScriptFiles(directory) {
  const output = [];
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = resolve(directory, entry.name);
    if (entry.isDirectory()) {
      output.push(...await collectJavaScriptFiles(path));
    } else if (entry.isFile() && /\.(?:m?js)$/.test(entry.name)) {
      output.push(path);
    }
  }
  return output;
}

export async function rewriteCapacitorCoreImports(pluginDirectory, coreIndexPath) {
  const pluginRoot = resolve(pluginDirectory);
  const coreIndex = resolve(coreIndexPath);
  const files = await collectJavaScriptFiles(pluginRoot);
  let changed = 0;

  for (const path of files) {
    const original = await readFile(path, "utf8");
    const relativePath = relative(dirname(path), coreIndex).split(sep).join("/");
    const importPath = relativePath.startsWith(".") ? relativePath : "./" + relativePath;
    const updated = original.replace(
      /(["'])@capacitor\/core\1/g,
      (_match, quote) => quote + importPath + quote,
    );
    if (updated !== original) {
      await writeFile(path, updated, "utf8");
      changed += 1;
    }
  }

  return { scanned: files.length, changed };
}
