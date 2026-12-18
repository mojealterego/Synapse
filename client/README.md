# SYNAPSE TypeScript client

`SynapseClient` connects the mobile/web presentation to the authoritative API. `createSession`, `joinSession` and `resumeSession` return credentials; `SynapseClient` provides REST commands and a WebSocket state stream; `SynapseOfflineQueue` persists intents, not credentials.

## Security storage

Keep the access token in memory and the refresh token in platform secure storage (Android Keystore / iOS Keychain). Do not store either token in localStorage. The browser queue persists only command payload, the stable idempotency key and retry metadata.

## Online and offline commands

```ts
const queued = queue.enqueue({
  type: "ADD_RULE",
  payload: {
    name: "Echo barwy",
    trigger: "ENERGY_ABOVE",
    effect: "BOOST_TARGET",
    threshold: 60,
    magnitude: 7,
    priority: 3,
    cooldown: 1
  }
});

// After connectivity returns, the same command_id is used for retries.
const report = await queue.flush(client);
```

On WebSocket, handle `SESSION_SNAPSHOT` and `STATE_UPDATED`. Server `version` is authoritative. `private_view` must stay in the authenticated player's private UI store and must never be broadcast to a room-level store. A `409` causes a fresh snapshot read and retry of the same idempotent intent. Authorization and validation errors remain visible for user action; the queue must not silently skip later commands because order is part of game history.
