import { createCommandId, SynapseApiError, SynapseClient, type SessionSnapshot, type SynapseCommand } from "./synapseClient";

export type QueuedCommand = SynapseCommand & {
  queued_at: number;
  attempts: number;
};

export type QueueStorage = {
  read(key: string): string | null;
  write(key: string, value: string): void;
};

export class BrowserQueueStorage implements QueueStorage {
  read(key: string): string | null {
    try { return window.localStorage.getItem(key); }
    catch { return null; }
  }
  write(key: string, value: string): void {
    window.localStorage.setItem(key, value);
  }
}

export type FlushReport = {
  sent: number;
  pending: number;
  failed: Array<{ command_id: string; reason: string }>;
  snapshot?: SessionSnapshot;
};

const MAX_QUEUE = 200;
const MAX_ATTEMPTS = 5;

/** Durable session-scoped intents. Authentication tokens are never written to this queue. */
export class SynapseOfflineQueue {
  private readonly storage: QueueStorage;
  private readonly storageKey: string;
  private flushing = false;

  constructor(sessionId: string, storage: QueueStorage = new BrowserQueueStorage()) {
    this.storage = storage;
    this.storageKey = `synapse.queue.v1:${sessionId}`;
  }

  list(): QueuedCommand[] {
    const raw = this.storage.read(this.storageKey);
    if (!raw) return [];
    try {
      const parsed: unknown = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.filter(this.isQueuedCommand).slice(0, MAX_QUEUE);
    } catch {
      return [];
    }
  }

  enqueue(command: Omit<SynapseCommand, "command_id" | "expected_version"> & { command_id?: string }): QueuedCommand {
    const queue = this.list();
    if (queue.length >= MAX_QUEUE) throw new Error("SYNAPSE offline queue is full (200 commands)");
    const commandId = command.command_id ?? createCommandId();
    if (queue.some(item => item.command_id === commandId)) {
      const existing = queue.find(item => item.command_id === commandId);
      if (existing) return existing;
    }
    const queued: QueuedCommand = {
      command_id: commandId,
      expected_version: 1,
      type: command.type,
      payload: command.payload ?? {},
      queued_at: Date.now(),
      attempts: 0,
    };
    this.save([...queue, queued]);
    return queued;
  }

  async flush(client: SynapseClient): Promise<FlushReport> {
    if (this.flushing) throw new Error("SYNAPSE queue flush is already running");
    this.flushing = true;
    let sent = 0;
    const failed: FlushReport["failed"] = [];
    try {
      let snapshot = await client.getState();
      const working = this.list();
      for (const command of working) {
        let completed = false;
        let latestError = "Command could not be reconciled";
        for (let attempt = 0; attempt < MAX_ATTEMPTS; attempt += 1) {
          command.expected_version = snapshot.version;
          command.attempts += 1;
          try {
            const result = await client.sendCommand(command);
            snapshot = result;
            completed = true;
            sent += 1;
            break;
          } catch (error) {
            if (error instanceof SynapseApiError && error.status === 409) {
              try {
                snapshot = await client.getState();
                latestError = "Version conflict; refreshed state and retrying the same idempotent command";
                continue;
              } catch (refreshError) {
                latestError = refreshError instanceof Error ? refreshError.message : "Unable to refresh session state";
                break;
              }
            }
            if (error instanceof SynapseApiError && [400, 401, 403, 404, 410, 422].includes(error.status)) {
              latestError = error.message;
              break;
            }
            latestError = error instanceof Error ? error.message : "Network error";
            break;
          }
        }
        if (!completed) {
          failed.push({ command_id: command.command_id, reason: latestError });
          break;
        }
        this.save(this.list().filter(item => item.command_id !== command.command_id));
      }
      return { sent, pending: this.list().length, failed, snapshot };
    } finally {
      this.flushing = false;
    }
  }

  clear(): void {
    this.storage.write(this.storageKey, "[]");
  }

  private save(queue: QueuedCommand[]): void {
    this.storage.write(this.storageKey, JSON.stringify(queue.slice(0, MAX_QUEUE)));
  }

  private isQueuedCommand(value: unknown): value is QueuedCommand {
    if (!value || typeof value !== "object") return false;
    const item = value as Record<string, unknown>;
    return typeof item.command_id === "string"
      && item.command_id.length >= 8
      && Number.isInteger(item.expected_version)
      && typeof item.type === "string"
      && ["ADD_RULE", "TOGGLE_RULE", "DELETE_RULE", "ADD_NODE", "RUN_CYCLE", "RESET_SCENARIO", "TRANSFER_HOST", "CLOSE_SESSION"].includes(item.type)
      && typeof item.payload === "object" && item.payload !== null && !Array.isArray(item.payload)
      && Number.isFinite(item.queued_at)
      && Number.isInteger(item.attempts);
  }
}
