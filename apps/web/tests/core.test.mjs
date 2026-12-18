import test from "node:test";
import assert from "node:assert/strict";
import {
  COMMAND_TYPES, normalizeApiBase, validateDisplayName, validateRoomCode,
  makeQueuedCommand, isQueuedCommand, sanitizeQueue, getReconnectDelay, formatEnergy, getDefaultApiBase,
} from "../core.mjs";

const fakeCrypto = {
  randomUUID: () => "123e4567-e89b-12d3-a456-426614174000",
  getRandomValues: bytes => bytes.fill(7),
};

test("API base permits HTTPS and local development only", () => {
  assert.equal(normalizeApiBase("https://api.example.test/"), "https://api.example.test");
  assert.equal(normalizeApiBase("http://localhost:8000/"), "http://localhost:8000");
  assert.throws(() => normalizeApiBase("http://api.example.test"), /HTTPS/);
  assert.throws(() => normalizeApiBase("https://user:pass@example.test"), /danych logowania/);
});

test("display names are normalized, bounded and reject controls", () => {
  assert.equal(validateDisplayName("  Maja  "), "Maja");
  assert.equal(validateDisplayName("Żaneta"), "Żaneta");
  assert.throws(() => validateDisplayName(" "), /1 do 32/);
  assert.throws(() => validateDisplayName("A".repeat(33)), /1 do 32/);
  assert.throws(() => validateDisplayName("abc\nxyz"), /sterujące/);
});

test("room code accepts only the server alphabet", () => {
  assert.equal(validateRoomCode("abcd2345"), "ABCD2345");
  assert.throws(() => validateRoomCode("ABCD-234"), /8 znaków/);
  assert.throws(() => validateRoomCode("ABCDIO45"), /8 znaków/);
});

test("queue command uses secure stable identifier and bounded payload", () => {
  const item = makeQueuedCommand("RUN_CYCLE", {}, 123, fakeCrypto);
  assert.equal(item.command_id, fakeCrypto.randomUUID());
  assert.equal(item.expected_version, 1);
  assert.equal(item.queued_at, 123);
  assert.ok(isQueuedCommand(item));
  assert.equal(COMMAND_TYPES.length, 8);
});

test("unsupported and malformed command payloads are rejected", () => {
  assert.throws(() => makeQueuedCommand("DROP_DATABASE", {}), /Nieobsługiwany/);
  assert.throws(() => makeQueuedCommand("RUN_CYCLE", []), /obiektem/);
  assert.throws(() => makeQueuedCommand("RUN_CYCLE", { huge: "x".repeat(5000) }), /4096/);
});

test("queue sanitation drops malformed data and limits queue length", () => {
  const valid = makeQueuedCommand("RUN_CYCLE", {}, 123, fakeCrypto);
  const malformed = { ...valid, attempts: 99 };
  assert.deepEqual(sanitizeQueue([valid, malformed, null]), [valid]);
  assert.equal(sanitizeQueue(Array.from({ length: 240 }, (_, index) => ({ ...valid, command_id: `command-${String(index).padStart(6, "0")}` }))).length, 200);
  assert.deepEqual(sanitizeQueue({}), []);
});

test("reconnect backoff is bounded and jittered", () => {
  assert.equal(getReconnectDelay(0, () => 0), 500);
  assert.equal(getReconnectDelay(2, () => 1), 2250);
  assert.equal(getReconnectDelay(99, () => 1), 15250);
  assert.equal(getReconnectDelay(-4, () => 0.5), 625);
});

test("energy values are clamped for display", () => {
  assert.equal(formatEnergy(50.7), 51);
  assert.equal(formatEnergy(-20), 0);
  assert.equal(formatEnergy(120), 100);
  assert.equal(formatEnergy("not a number"), 0);
});


test("native Capacitor localhost never falls back to the phone's own port 8000", () => {
  assert.equal(getDefaultApiBase({ protocol: "https:", hostname: "localhost", origin: "https://localhost" }), "");
  assert.equal(getDefaultApiBase({ isNative: true, protocol: "https:", hostname: "localhost" }), "");
});

test("native build uses only an explicitly configured public API origin", () => {
  assert.equal(
    getDefaultApiBase({ nativeApiBase: "https://api.synapse.invalid", protocol: "https:", hostname: "localhost" }),
    "https://api.synapse.invalid",
  );
});

test("saved API override takes precedence over build-time native default", () => {
  assert.equal(
    getDefaultApiBase({ saved: "https://saved.example.test", nativeApiBase: "https://native.example.test", isNative: true }),
    "https://saved.example.test",
  );
});

test("hosted PWA uses same-origin HTTPS and local development uses localhost API", () => {
  assert.equal(
    getDefaultApiBase({ protocol: "https:", hostname: "game.example.test", origin: "https://game.example.test" }),
    "https://game.example.test",
  );
  assert.equal(getDefaultApiBase({ protocol: "http:", hostname: "localhost", origin: "http://localhost:5173" }), "http://localhost:8000");
});


test("native API configuration never permits loopback HTTP", () => {
  assert.throws(
    () => normalizeApiBase("http://localhost:8000", { allowLocalHttp: false }),
    /HTTPS/,
  );
  assert.equal(
    normalizeApiBase("https://localhost", { allowLocalHttp: false }),
    "https://localhost",
  );
});

test("local web development may still use loopback HTTP", () => {
  assert.equal(
    normalizeApiBase("http://localhost:8000", { allowLocalHttp: true }),
    "http://localhost:8000",
  );
});


test("saved loopback HTTP address is ignored in a native WebView", () => {
  assert.equal(
    getDefaultApiBase({
      saved: "http://localhost:8000",
      isNative: true,
      protocol: "https:",
      hostname: "localhost",
    }),
    "",
  );
});

test("saved HTTPS override remains valid in a native WebView", () => {
  assert.equal(
    getDefaultApiBase({
      saved: "https://api.example.test",
      isNative: true,
      protocol: "https:",
      hostname: "localhost",
    }),
    "https://api.example.test",
  );
});
