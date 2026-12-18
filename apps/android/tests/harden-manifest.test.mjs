import test from "node:test";
import assert from "node:assert/strict";
import { hardenManifestSource } from "../scripts/harden-manifest.mjs";

test("adds backup and cleartext restrictions to a generated manifest", () => {
  const source = '<manifest xmlns:android="http://schemas.android.com/apk/res/android"><application android:label="SYNAPSE"></application></manifest>';
  const result = hardenManifestSource(source);
  assert.match(result, /android:allowBackup="false"/);
  assert.match(result, /android:usesCleartextTraffic="false"/);
});

test("overrides unsafe values already present in the manifest", () => {
  const source = '<manifest><application android:allowBackup="true" android:usesCleartextTraffic="true"></application></manifest>';
  const result = hardenManifestSource(source);
  assert.match(result, /android:allowBackup="false"/);
  assert.match(result, /android:usesCleartextTraffic="false"/);
  assert.doesNotMatch(result, /android:allowBackup="true"/);
  assert.doesNotMatch(result, /android:usesCleartextTraffic="true"/);
});

test("fails closed when the manifest does not declare an application", () => {
  assert.throws(() => hardenManifestSource("<manifest></manifest>"), /no application element/);
});
