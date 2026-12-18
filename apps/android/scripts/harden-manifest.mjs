import { readFile, writeFile } from "node:fs/promises";

function attributePattern(name) {
  return new RegExp("(^|\\s)" + name + "\\s*=\\s*(?:\"[^\"]*\"|'[^']*')");
}

function setAttribute(openingTag, name, value) {
  const pattern = attributePattern(name);
  if (pattern.test(openingTag)) {
    return openingTag.replace(pattern, (_match, prefix) => prefix + name + '="' + value + '"');
  }
  return openingTag.slice(0, -1) + " " + name + '="' + value + '">';
}

export function hardenManifestSource(source) {
  const applicationTag = source.match(/<application\b[^>]*>/s);
  if (!applicationTag) {
    throw new Error("Generated AndroidManifest.xml has no application element.");
  }

  let openingTag = applicationTag[0];
  openingTag = setAttribute(openingTag, "android:allowBackup", "false");
  openingTag = setAttribute(openingTag, "android:usesCleartextTraffic", "false");
  return source.replace(applicationTag[0], openingTag);
}

export async function hardenManifestFile(path) {
  const original = await readFile(path, "utf8");
  const hardened = hardenManifestSource(original);
  await writeFile(path, hardened, "utf8");
}
