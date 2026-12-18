export type SessionCredentials = {
  sessionId: string;
  roomCode: string;
  version: number;
  token: string;
  refreshToken: string;
  role: "HOST" | "PLAYER";
  playerId: string;
  state: Record<string, unknown>;
  privateView: Record<string, unknown>;
};

async function publicRequest<T>(baseUrl: string, path: string, body: Record<string, unknown>): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10_000);
  try {
    const response = await fetch(`${baseUrl.replace(/\/$/, "")}${path}`, {
      method: "POST",
      signal: controller.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const responseBody = await response.json().catch(() => null);
    if (!response.ok) throw new SynapseApiError(`SYNAPSE API returned ${response.status}`, response.status, responseBody);
    const value = responseBody as Record<string, unknown>;
    if (typeof value.session_id !== "string" || typeof value.room_code !== "string"
      || typeof value.version !== "number" || typeof value.token !== "string"
      || typeof value.refresh_token !== "string"
      || (value.role !== "HOST" && value.role !== "PLAYER") || typeof value.player_id !== "string" || typeof value.state !== "object" || value.state === null
      || typeof value.private_view !== "object" || value.private_view === null || Array.isArray(value.private_view)) {
      throw new Error("SYNAPSE API returned an invalid session response");
    }
    return {
      sessionId: value.session_id,
      roomCode: value.room_code,
      version: value.version,
      token: value.token,
      refreshToken: value.refresh_token,
      role: value.role,
      playerId: value.player_id,
      state: value.state,
      privateView: value.private_view as Record<string, unknown>,
    } as T;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw new Error("SYNAPSE request timed out");
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

export function createSession(baseUrl: string, displayName: string, scenarioId: "HARMONY" | "SURGE" | "SURVIVAL" = "HARMONY"): Promise<SessionCredentials> {
  return publicRequest<SessionCredentials>(baseUrl, "/v1/sessions", { display_name: displayName, scenario_id: scenarioId });
}

export function joinSession(baseUrl: string, roomCode: string, displayName: string): Promise<SessionCredentials> {
  return publicRequest<SessionCredentials>(baseUrl, `/v1/sessions/${encodeURIComponent(roomCode)}/join`, { display_name: displayName });
}

export function resumeSession(baseUrl: string, sessionId: string, refreshToken: string): Promise<SessionCredentials> {
  const normalizedId = sessionId.trim();
  if (!/^[A-Za-z0-9._:-]{8,80}$/.test(normalizedId)) throw new Error("Invalid SYNAPSE session ID");
  if (refreshToken.length < 40 || refreshToken.length > 256) throw new Error("Invalid SYNAPSE recovery key");
  return publicRequest<SessionCredentials>(
    baseUrl,
    `/v1/sessions/${encodeURIComponent(normalizedId)}/refresh`,
    { refresh_token: refreshToken },
  );
}

export type SynapseCommand = {
  command_id: string;
  expected_version: number;
  type: "ADD_RULE" | "TOGGLE_RULE" | "DELETE_RULE" | "ADD_NODE" | "RUN_CYCLE" | "RESET_SCENARIO" | "TRANSFER_HOST" | "CLOSE_SESSION";
  payload?: Record<string, unknown>;
};

export type SessionSnapshot = {
  session_id: string;
  room_code: string;
  version: number;
  state: Record<string, unknown>;
  private_view: Record<string, unknown>;
};

export class SynapseApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly body: unknown) {
    super(message);
    this.name = "SynapseApiError";
  }
}

export class SynapseClient {
  private readonly baseUrl: string;
  private token: string;
  private readonly sessionId: string;
  private socket?: WebSocket;
  private reconnectTimer?: ReturnType<typeof setTimeout>;
  private closed = false;
  private reconnectAttempt = 0;
  private connectionGeneration = 0;
  private onMessage?: (message: Record<string, unknown>) => void;
  private onState?: (state: "connecting" | "open" | "closed") => void;

  constructor(baseUrl: string, sessionId: string, token: string) {
    this.baseUrl = baseUrl.replace(/\/$/, "");
    this.sessionId = sessionId;
    this.token = token;
  }

  async refresh(refreshToken: string): Promise<string> {
    const credentials = await publicRequest<SessionCredentials>(
      this.baseUrl,
      `/v1/sessions/${encodeURIComponent(this.sessionId)}/refresh`,
      { refresh_token: refreshToken },
    );
    this.token = credentials.token;
    this.restartSocket();
    return credentials.refreshToken;
  }

  async logout(): Promise<void> {
    await this.request(`/v1/sessions/${encodeURIComponent(this.sessionId)}/logout`, { method: "POST", body: "{}" });
    this.close();
  }

  async getState(): Promise<SessionSnapshot> {
    return this.request(`/v1/sessions/${encodeURIComponent(this.sessionId)}/state`, { method: "GET" });
  }

  async sendCommand(command: SynapseCommand): Promise<SessionSnapshot & { duplicate: boolean }> {
    return this.request(`/v1/sessions/${encodeURIComponent(this.sessionId)}/commands`, {
      method: "POST",
      body: JSON.stringify({ ...command, payload: command.payload ?? {} }),
    });
  }

  connect(onMessage: (message: Record<string, unknown>) => void, onState?: (state: "connecting" | "open" | "closed") => void): void {
    this.closed = false;
    this.onMessage = onMessage;
    this.onState = onState;
    this.connectionGeneration += 1;
    this.reconnectAttempt = 0;
    this.openSocket(this.connectionGeneration);
  }

  ping(): void {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify({ type: "PING" }));
  }

  close(): void {
    this.closed = true;
    this.connectionGeneration += 1;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = undefined;
    const socket = this.socket;
    this.socket = undefined;
    if (socket) {
      socket.onclose = null;
      socket.close(1000, "Client closed");
    }
  }

  private restartSocket(): void {
    if (!this.onMessage || this.closed) return;
    this.connectionGeneration += 1;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = undefined;
    const oldSocket = this.socket;
    this.socket = undefined;
    if (oldSocket) {
      oldSocket.onclose = null;
      oldSocket.close(4001, "Credentials refreshed");
    }
    this.reconnectAttempt = 0;
    this.openSocket(this.connectionGeneration);
  }

  private openSocket(generation: number): void {
    if (this.closed || generation !== this.connectionGeneration || !this.onMessage) return;
    this.onState?.("connecting");
    const wsBase = this.baseUrl.replace(/^http/, "ws");
    const socket = new WebSocket(`${wsBase}/v1/sessions/${encodeURIComponent(this.sessionId)}/stream`);
    this.socket = socket;
    socket.onopen = () => {
      if (generation !== this.connectionGeneration) return;
      this.reconnectAttempt = 0;
      socket.send(JSON.stringify({ type: "AUTH", token: this.token }));
      this.onState?.("open");
    };
    socket.onmessage = event => {
      if (generation !== this.connectionGeneration) return;
      try {
        const parsed = JSON.parse(String(event.data));
        if (parsed && typeof parsed === "object") this.onMessage?.(parsed as Record<string, unknown>);
      } catch {
        this.onMessage?.({ type: "CLIENT_PARSE_ERROR" });
      }
    };
    socket.onerror = () => {
      if (generation === this.connectionGeneration) this.onState?.("closed");
    };
    socket.onclose = event => {
      if (generation !== this.connectionGeneration) return;
      this.socket = undefined;
      this.onState?.("closed");
      if (this.closed || event.code === 4401 || event.code === 4403 || event.code === 4429) return;
      const delay = Math.min(15_000, 500 * 2 ** Math.min(this.reconnectAttempt++, 5));
      const nextGeneration = ++this.connectionGeneration;
      this.reconnectTimer = setTimeout(() => this.openSocket(nextGeneration), delay + Math.floor(Math.random() * 250));
    };
  }

  private async request<T>(path: string, init: RequestInit): Promise<T> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10_000);
    try {
      const response = await fetch(`${this.baseUrl}${path}`, {
        ...init,
        signal: controller.signal,
        headers: {
          Authorization: `Bearer ${this.token}`,
          "Content-Type": "application/json",
          ...init.headers,
        },
      });
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new SynapseApiError(`SYNAPSE API returned ${response.status}`, response.status, body);
      return body as T;
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") throw new Error("SYNAPSE request timed out");
      throw error;
    } finally {
      clearTimeout(timeout);
    }
  }
}

/** Stable idempotency key for one user intent; persist it while retrying the same command. */
export function createCommandId(): string {
  if (typeof crypto === "undefined" || typeof crypto.getRandomValues !== "function") {
    throw new Error("Secure random generation is required to create command identifiers");
  }
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return `cmd-${Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("")}`;
}
