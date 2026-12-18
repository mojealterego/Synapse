export const COMMAND_TYPES = Object.freeze([
  "ADD_RULE", "TOGGLE_RULE", "DELETE_RULE", "ADD_NODE",
  "RUN_CYCLE", "RESET_SCENARIO", "TRANSFER_HOST", "CLOSE_SESSION",
]);

const SAFE_ID = /^[A-Za-z0-9._:-]{8,80}$/;

export function normalizeApiBase(value, { allowLocalHttp = true } = {}) {
  const url = new URL(String(value).trim());
  const localHttp = allowLocalHttp && url.protocol === "http:" && ["localhost", "127.0.0.1", "::1"].includes(url.hostname);
  if (url.protocol !== "https:" && !localHttp) {
    throw new TypeError("Adres API musi używać HTTPS (HTTP jest dozwolone tylko lokalnie).");
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new TypeError("Adres API nie może zawierać danych logowania, parametrów ani fragmentu.");
  }
  return url.href.replace(/\/$/, "");
}

export function validateDisplayName(value) {
  const normalized = String(value).normalize("NFC").trim();
  if (normalized.length < 1 || normalized.length > 32) {
    throw new RangeError("Nazwa gracza musi mieć od 1 do 32 znaków.");
  }
  if (/[\u0000-\u001f\u007f]/u.test(normalized)) {
    throw new TypeError("Nazwa gracza zawiera niedozwolone znaki sterujące.");
  }
  return normalized;
}

export function validateRoomCode(value) {
  const normalized = String(value).trim().toUpperCase();
  if (!/^[A-HJ-NP-Z2-9]{8}$/.test(normalized)) {
    throw new TypeError("Kod pokoju musi zawierać 8 znaków.");
  }
  return normalized;
}

export function createCommandId(cryptoObject = globalThis.crypto) {
  if (!cryptoObject || typeof cryptoObject.getRandomValues !== "function") {
    throw new Error("Brak bezpiecznego generatora liczb losowych.");
  }
  if (typeof cryptoObject.randomUUID === "function") return cryptoObject.randomUUID();
  const bytes = new Uint8Array(16);
  cryptoObject.getRandomValues(bytes);
  return `cmd-${Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("")}`;
}

export function makeQueuedCommand(type, payload = {}, now = Date.now(), cryptoObject = globalThis.crypto) {
  if (!COMMAND_TYPES.includes(type)) throw new TypeError("Nieobsługiwany typ komendy.");
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new TypeError("Payload komendy musi być obiektem.");
  }
  const serialized = JSON.stringify(payload);
  if (new TextEncoder().encode(serialized).length > 4096) {
    throw new RangeError("Komenda przekracza limit 4096 bajtów.");
  }
  return {
    command_id: createCommandId(cryptoObject),
    expected_version: 1,
    type,
    payload,
    queued_at: now,
    attempts: 0,
  };
}

export function isQueuedCommand(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  return typeof value.command_id === "string"
    && SAFE_ID.test(value.command_id)
    && Number.isInteger(value.expected_version) && value.expected_version >= 1
    && COMMAND_TYPES.includes(value.type)
    && value.payload !== null && typeof value.payload === "object" && !Array.isArray(value.payload)
    && Number.isFinite(value.queued_at)
    && Number.isInteger(value.attempts) && value.attempts >= 0 && value.attempts <= 5;
}

export function sanitizeQueue(value) {
  if (!Array.isArray(value)) return [];
  return value.filter(isQueuedCommand).slice(0, 200);
}

export function getReconnectDelay(attempt, random = Math.random) {
  const exponent = Math.max(0, Math.min(5, Math.trunc(attempt)));
  const base = Math.min(15_000, 500 * (2 ** exponent));
  return Math.round(base + Math.max(0, Math.min(1, random())) * 250);
}

export function formatEnergy(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? Math.max(0, Math.min(100, Math.round(numeric))) : 0;
}


export function getDefaultApiBase({
  saved = "",
  nativeApiBase = "",
  isNative = false,
  protocol = "http:",
  hostname = "localhost",
  origin = "",
} = {}) {
  const capacitorOrigin = isNative || (protocol === "https:" && hostname === "localhost");
  const savedValue = String(saved || "").trim();
  if (savedValue && (!capacitorOrigin || savedValue.startsWith("https://"))) return savedValue;
  const configuredNative = String(nativeApiBase || "").trim();
  if (configuredNative) return configuredNative;
  if (capacitorOrigin) return "";
  if (protocol === "https:" && origin && hostname !== "localhost") return origin;
  return "http://localhost:8000";
}
