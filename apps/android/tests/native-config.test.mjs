import test from "node:test";
import assert from "node:assert/strict";
import { resolveApiOrigin, createNativeConfigSource } from "../native-config.mjs";

test("empty API origin remains unconfigured", () => {
  assert.equal(resolveApiOrigin(""), "");
  assert.equal(resolveApiOrigin("   "), "");
  assert.match(createNativeConfigSource(""), /SYNAPSE_API_BASE = "";$/);
});

test("valid HTTPS origins are normalized", () => {
  assert.equal(resolveApiOrigin("https://api.example.test"), "https://api.example.test");
  assert.equal(resolveApiOrigin("https://api.example.test/"), "https://api.example.test");
  assert.equal(resolveApiOrigin("https://api.example.test:8443"), "https://api.example.test:8443");
});

test("cleartext HTTP is rejected even for localhost in native builds", () => {
  assert.throws(() => resolveApiOrigin("http://localhost:8000"), /HTTPS origin/);
  assert.throws(() => resolveApiOrigin("http://10.0.2.2:8000"), /HTTPS origin/);
});

test("credentials paths query strings and fragments are rejected", () => {
  for (const value of [
    "https://user:pass@api.example.test",
    "https://api.example.test/v1",
    "https://api.example.test?token=secret",
    "https://api.example.test#admin",
  ]) {
    assert.throws(() => resolveApiOrigin(value), /HTTPS origin/);
  }
});

test("generated config contains only the validated public origin", () => {
  const result = createNativeConfigSource("https://api.example.test/");
  assert.match(result, /window\.SYNAPSE_API_BASE = "https:\/\/api\.example\.test";/);
  assert.doesNotMatch(result, /token|password|secret/i);
});
