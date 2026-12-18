const test = require("node:test");
const assert = require("node:assert/strict");
const { SynapseOfflineQueue } = require("../dist/synapseOfflineQueue.js");
const { SynapseApiError } = require("../dist/synapseClient.js");

class MemoryStorage {
  constructor() { this.values = new Map(); }
  read(key) { return this.values.get(key) ?? null; }
  write(key, value) { this.values.set(key, value); }
}

class FakeClient {
  constructor() {
    this.snapshot = { session_id: "session-1", room_code: "ABCDEFGH", version: 4, state: {} };
    this.calls = [];
    this.conflictOnce = false;
    this.networkFailure = false;
  }
  async getState() { return { ...this.snapshot }; }
  async sendCommand(command) {
    this.calls.push({ ...command });
    if (this.networkFailure) throw new Error("network offline");
    if (this.conflictOnce) {
      this.conflictOnce = false;
      this.snapshot.version += 1;
      throw new SynapseApiError("version conflict", 409, {});
    }
    this.snapshot.version += 1;
    return { ...this.snapshot, duplicate: false };
  }
}

function command() { return { type: "RUN_CYCLE", payload: {} }; }

test("queue persists intent and stable idempotency key", () => {
  const storage = new MemoryStorage();
  const queue = new SynapseOfflineQueue("session-1", storage);
  const item = queue.enqueue(command());
  assert.equal(queue.list().length, 1);
  assert.equal(queue.enqueue({ ...command(), command_id: item.command_id }).command_id, item.command_id);
  assert.equal(queue.list().length, 1);
});

test("flush retries stale version using the same command id", async () => {
  const queue = new SynapseOfflineQueue("session-1", new MemoryStorage());
  const queued = queue.enqueue(command());
  const client = new FakeClient();
  client.conflictOnce = true;
  const report = await queue.flush(client);
  assert.equal(report.sent, 1);
  assert.equal(report.pending, 0);
  assert.equal(report.failed.length, 0);
  assert.equal(client.calls.length, 2);
  assert.equal(client.calls[0].command_id, queued.command_id);
  assert.equal(client.calls[1].command_id, queued.command_id);
  assert.notEqual(client.calls[0].expected_version, client.calls[1].expected_version);
});

test("network failure retains the command for a later retry", async () => {
  const queue = new SynapseOfflineQueue("session-1", new MemoryStorage());
  const queued = queue.enqueue(command());
  const client = new FakeClient();
  client.networkFailure = true;
  const report = await queue.flush(client);
  assert.equal(report.sent, 0);
  assert.equal(report.pending, 1);
  assert.equal(queue.list()[0].command_id, queued.command_id);
});

test("queue rejects more than 200 pending commands", () => {
  const queue = new SynapseOfflineQueue("session-1", new MemoryStorage());
  for (let index = 0; index < 200; index += 1) {
    queue.enqueue({ ...command(), command_id: `command-id-${String(index).padStart(4, "0")}` });
  }
  assert.throws(() => queue.enqueue(command()), /queue is full/);
});

test("clear removes pending intents", () => {
  const queue = new SynapseOfflineQueue("session-1", new MemoryStorage());
  queue.enqueue(command());
  queue.clear();
  assert.deepEqual(queue.list(), []);
});

test("createSession maps server snake_case credentials to client types", async () => {
  const { createSession } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  let requestedUrl = "";
  global.fetch = async (url, init) => {
    requestedUrl = String(url);
    assert.equal(init.method, "POST");
    assert.equal(JSON.parse(init.body).display_name, "Maja");
    return { ok: true, json: async () => ({
      session_id: "session-1", room_code: "ABCDEFGH", version: 1,
      token: "access-token", refresh_token: "refresh-token", role: "HOST", player_id: "player-1",
      state: { phase: 1 }, private_view: { operator: "CAUSE" }
    }) };
  };
  try {
    const result = await createSession("https://api.example.test", "Maja", "HARMONY");
    assert.equal(requestedUrl, "https://api.example.test/v1/sessions");
    assert.equal(result.sessionId, "session-1");
    assert.equal(result.playerId, "player-1");
    assert.equal(result.refreshToken, "refresh-token");
  } finally { global.fetch = originalFetch; }
});

test("joinSession URL-encodes room code and carries display name", async () => {
  const { joinSession } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  let requestedUrl = "";
  global.fetch = async (url, init) => {
    requestedUrl = String(url);
    assert.equal(JSON.parse(init.body).display_name, "Guest");
    return { ok: true, json: async () => ({
      session_id: "session-2", room_code: "ABCDEFGH", version: 2,
      token: "player-access", refresh_token: "player-refresh", role: "PLAYER", player_id: "player-2",
      state: { phase: 1 }, private_view: { operator: "FLOW" }
    }) };
  };
  try {
    const result = await joinSession("https://api.example.test/", "ABCD EFGH", "Guest");
    assert.equal(requestedUrl, "https://api.example.test/v1/sessions/ABCD%20EFGH/join");
    assert.equal(result.role, "PLAYER");
  } finally { global.fetch = originalFetch; }
});

test("refresh rotates the in-memory access token used by later requests", async () => {
  const { SynapseClient } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  const authorizationHeaders = [];
  global.fetch = async (url, init) => {
    if (String(url).endsWith("/refresh")) {
      return { ok: true, json: async () => ({
        session_id: "session-1", room_code: "ABCDEFGH", version: 1,
        token: "new-access", refresh_token: "new-refresh", role: "HOST", player_id: "player-1",
        state: { phase: 1 }, private_view: { operator: "CAUSE" }
      }) };
    }
    authorizationHeaders.push(init.headers.Authorization);
    return { ok: true, json: async () => ({ session_id: "session-1", room_code: "ABCDEFGH", version: 1, state: {}, private_view: { operator: "CAUSE" } }) };
  };
  try {
    const client = new SynapseClient("https://api.example.test", "session-1", "old-access");
    const newRefresh = await client.refresh("old-refresh");
    await client.getState();
    assert.equal(newRefresh, "new-refresh");
    assert.deepEqual(authorizationHeaders, ["Bearer new-access"]);
  } finally { global.fetch = originalFetch; }
});

test("refresh reconnects WebSocket with the rotated access token", async () => {
  const { SynapseClient } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  const originalWebSocket = global.WebSocket;
  class FakeWebSocket {
    static OPEN = 1;
    static instances = [];
    constructor(url) {
      this.url = url; this.readyState = 0; this.sent = []; this.onopen = null; this.onmessage = null; this.onclose = null;
      FakeWebSocket.instances.push(this);
    }
    open() { this.readyState = FakeWebSocket.OPEN; this.onopen?.(); }
    send(value) { this.sent.push(JSON.parse(value)); }
    close(code = 1000, reason = "closed") { this.readyState = 3; this.onclose?.({ code, reason }); }
  }
  global.WebSocket = FakeWebSocket;
  global.fetch = async () => ({ ok: true, json: async () => ({
    session_id: "session-1", room_code: "ABCDEFGH", version: 1,
    token: "rotated-access", refresh_token: "rotated-refresh", role: "HOST", player_id: "player-1",
    state: {}, private_view: { operator: "CAUSE" }
  }) });
  try {
    const client = new SynapseClient("https://api.example.test", "session-1", "old-access");
    client.connect(() => {}, () => {});
    const oldSocket = FakeWebSocket.instances[0];
    oldSocket.open();
    assert.deepEqual(oldSocket.sent[0], { type: "AUTH", token: "old-access" });
    const refresh = await client.refresh("old-refresh");
    assert.equal(refresh, "rotated-refresh");
    const newSocket = FakeWebSocket.instances[1];
    assert.ok(newSocket);
    newSocket.open();
    assert.equal(oldSocket.readyState, 3);
    assert.deepEqual(newSocket.sent[0], { type: "AUTH", token: "rotated-access" });
    client.close();
  } finally { global.fetch = originalFetch; global.WebSocket = originalWebSocket; }
});

test("resumeSession exchanges a one-time recovery key for fresh credentials", async () => {
  const { resumeSession } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  let requestedUrl = "";
  global.fetch = async (url, init) => {
    requestedUrl = String(url);
    assert.deepEqual(JSON.parse(init.body), { refresh_token: "r".repeat(48) });
    return { ok: true, json: async () => ({
      session_id: "session-restore-01", room_code: "RESTORE1", version: 7,
      token: "fresh-access", refresh_token: "fresh-refresh", role: "PLAYER", player_id: "player-2",
      state: { phase: 4 }, private_view: { operator: "FLOW", mission: { type: "NODE_ENERGY", node_id: 1, comparison: "AT_LEAST", threshold: 45, completed: false }, personal_score: 0 }
    }) };
  };
  try {
    const result = await resumeSession("https://api.example.test", "session-restore-01", "r".repeat(48));
    assert.equal(requestedUrl, "https://api.example.test/v1/sessions/session-restore-01/refresh");
    assert.equal(result.sessionId, "session-restore-01");
    assert.equal(result.refreshToken, "fresh-refresh");
    assert.equal(result.playerId, "player-2");
  } finally { global.fetch = originalFetch; }
});

test("logout calls the server revocation endpoint", async () => {
  const { SynapseClient } = require("../dist/synapseClient.js");
  const originalFetch = global.fetch;
  let requestedUrl = "";
  global.fetch = async (url, init) => {
    requestedUrl = String(url);
    assert.equal(init.method, "POST");
    assert.equal(init.headers.Authorization, "Bearer access-to-revoke");
    return { ok: true, status: 204, json: async () => null };
  };
  try {
    const client = new SynapseClient("https://api.example.test", "session-logout-01", "access-to-revoke");
    await client.logout();
    assert.equal(requestedUrl, "https://api.example.test/v1/sessions/session-logout-01/logout");
  } finally { global.fetch = originalFetch; }
});

test("queue accepts durable host handoff and room closure intents", () => {
  const queue = new SynapseOfflineQueue("session-lifecycle", new MemoryStorage());
  const transfer = queue.enqueue({ type: "TRANSFER_HOST", payload: { player_id: "player-next-host" } });
  const close = queue.enqueue({ type: "CLOSE_SESSION", payload: {} });
  assert.equal(transfer.type, "TRANSFER_HOST");
  assert.equal(close.type, "CLOSE_SESSION");
  assert.equal(queue.list().length, 2);
});

test("queue does not retry a command against a closed room", async () => {
  const queue = new SynapseOfflineQueue("session-closed", new MemoryStorage());
  const queued = queue.enqueue({ type: "RUN_CYCLE", payload: {} });
  const client = new FakeClient();
  client.sendCommand = async () => { throw new SynapseApiError("room closed", 410, {}); };
  const report = await queue.flush(client);
  assert.equal(report.sent, 0);
  assert.equal(report.failed.length, 1);
  assert.equal(report.failed[0].command_id, queued.command_id);
  assert.equal(report.pending, 1);
  assert.equal(queue.list()[0].command_id, queued.command_id);
});
