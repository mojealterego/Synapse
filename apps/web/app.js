import {
  createCommandId,
  formatEnergy,
  getDefaultApiBase,
  getReconnectDelay,
  makeQueuedCommand,
  normalizeApiBase,
  sanitizeQueue,
  validateDisplayName,
  validateRoomCode,
} from "./core.mjs";

const root = document.querySelector("#app");
const dialog = document.querySelector("#rule-dialog");
const ruleForm = document.querySelector("#rule-form");
const toastRegion = document.querySelector("#toast-region");

const OPERATORS = {
  CAUSE: { title: "Przyczyna", effects: ["BOOST_TARGET", "DRAIN_SOURCE"], description: "Wprowadzasz impuls i kontrolujesz źródła energii." },
  FLOW: { title: "Przepływ", effects: ["TRANSFER_NEXT", "SPREAD"], description: "Przekierowujesz energię i rozprowadzasz ją po sieci." },
  TIME: { title: "Czas", effects: ["RESTORE_MEMORY"], description: "Przywracasz wcześniejsze wartości zapisane w pamięci sieci." },
  FORM: { title: "Forma", effects: ["INVERT_SOURCE"], description: "Odwracasz stan wybranego źródła energii." },
  MEMORY: { title: "Pamięć", effects: ["RESTORE_MEMORY", "DRAIN_SOURCE"], description: "Reagujesz na zmianę węzłów i manipulujesz zapisem." },
  EXCEPTION: { title: "Wyjątek", effects: ["INVERT_SOURCE", "SPREAD", "DRAIN_SOURCE"], description: "Wprowadzasz nieoczekiwane zmiany do praw systemu." },
};
const EFFECTS = {
  BOOST_TARGET: "Wzmocnij kolejny węzeł",
  TRANSFER_NEXT: "Przenieś energię dalej",
  DRAIN_SOURCE: "Opróżnij źródło",
  INVERT_SOURCE: "Odwróć energię",
  RESTORE_MEMORY: "Przywróć zapis pamięci",
  SPREAD: "Rozprowadź impuls",
};
const TRIGGERS = {
  ALWAYS: "Zawsze",
  ENERGY_ABOVE: "Średnia energii powyżej progu",
  ENERGY_BELOW: "Średnia energii poniżej progu",
  NODE_CHANGED: "Po zmianie węzła",
};
const SCENARIOS = {
  HARMONY: {
    title: "Punkt równowagi",
    short: "HARMONY",
    description: "Utrzymaj średnią energię między 45 a 60 i ogranicz różnicę między najmocniejszym i najsłabszym węzłem do 24.",
    limit: 10,
  },
  SURGE: {
    title: "Krytyczny rezonans",
    short: "SURGE",
    description: "Podnieś średnią energię do co najmniej 70 i utrzymaj przynajmniej trzy węzły na poziomie 65 lub wyżej.",
    limit: 12,
  },
  SURVIVAL: {
    title: "Granica przetrwania",
    short: "SURVIVAL",
    description: "Przetrwaj osiem cykli. Każdy węzeł musi pozostać w bezpiecznym zakresie 25–80.",
    limit: 10,
  },
};
const state = {
  apiBase: loadApiBase(),
  credentials: null,
  snapshot: null,
  privateView: null,
  socket: null,
  socketGeneration: 0,
  reconnectAttempt: 0,
  reconnectTimer: null,
  heartbeat: null,
  refreshing: false,
  flushing: false,
  selectedNode: null,
  installPrompt: null,
  status: "idle",
  busy: false,
  tutorialStep: 0,
  soundEnabled: loadPreference("synapse.sound", true),
  hapticsEnabled: loadPreference("synapse.haptics", true),
  audioContext: null,
  secureVaultPromise: null,
  nativeAppModulePromise: null,
  nativeHapticsPromise: null,
  backGuardActive: false,
};

function loadPreference(key, fallback) {
  try { const value = localStorage.getItem(key); return value === null ? fallback : value === "true"; }
  catch { return fallback; }
}

function savePreference(key, value) {
  try { localStorage.setItem(key, String(value)); } catch { /* Optional preference storage. */ }
}

function loadApiBase() {
  let saved = "";
  try { saved = localStorage.getItem("synapse.apiBase") || ""; } catch { /* Optional storage. */ }
  return getDefaultApiBase({
    saved,
    nativeApiBase: typeof window.SYNAPSE_API_BASE === "string" ? window.SYNAPSE_API_BASE : "",
    isNative: Boolean(window.Capacitor?.isNativePlatform?.()),
    protocol: window.location.protocol,
    hostname: window.location.hostname,
    origin: window.location.origin,
  });
}

function persistApiBase() {
  try {
    localStorage.setItem("synapse.apiBase", state.apiBase);
  } catch {
    // API configuration remains usable for this tab when storage is disabled.
  }
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function isNativeApp() {
  return Boolean(window.Capacitor?.isNativePlatform?.())
    || (window.location.protocol === "https:" && window.location.hostname === "localhost");
}

async function getNativeSecureVault() {
  if (!isNativeApp()) return null;
  if (!state.secureVaultPromise) {
    state.secureVaultPromise = import("./vendor/capacitor-core/index.js")
      .then(({ registerPlugin }) => registerPlugin("SecureVault"))
      .catch(() => null);
  }
  return state.secureVaultPromise;
}

async function getNativeAppPlugin() {
  if (!isNativeApp()) return null;
  if (!state.nativeAppModulePromise) {
    state.nativeAppModulePromise = import("./vendor/capacitor-app/index.js")
      .then(({ App }) => App)
      .catch(() => null);
  }
  return state.nativeAppModulePromise;
}

async function getNativeHapticsPlugin() {
  if (!isNativeApp()) return null;
  if (!state.nativeHapticsPromise) {
    state.nativeHapticsPromise = import("./vendor/capacitor-haptics/index.js")
      .then(({ Haptics }) => Haptics)
      .catch(() => null);
  }
  return state.nativeHapticsPromise;
}

async function registerNativeBackButton() {
  const appPlugin = await getNativeAppPlugin();
  if (!appPlugin) return;
  await appPlugin.addListener("backButton", () => {
    if (state.credentials) void handleGameBackNavigation();
    else void appPlugin.exitApp();
  });
}

async function persistNativeSession() {
  const vault = await getNativeSecureVault();
  if (!vault || !state.credentials?.refreshToken) return false;
  await vault.saveSession({ sessionId: state.credentials.sessionId, refreshToken: state.credentials.refreshToken });
  return true;
}

async function clearNativeSession() {
  const vault = await getNativeSecureVault();
  if (!vault) return false;
  try { await vault.clearSession(); return true; }
  catch { return false; }
}

async function restoreNativeSession() {
  if (!isNativeApp() || !state.apiBase) return false;
  const vault = await getNativeSecureVault();
  if (!vault) return false;
  let saved;
  try { saved = await vault.loadSession(); }
  catch { await clearNativeSession(); return false; }
  if (!saved?.exists || typeof saved.sessionId !== "string" || typeof saved.refreshToken !== "string") return false;
  try {
    state.apiBase = normalizeApiBase(state.apiBase, { allowLocalHttp: !isNativeApp() });
    const response = await api(`/v1/sessions/${encodeURIComponent(saved.sessionId)}/refresh`, {
      method: "POST", authenticated: false, body: { refresh_token: saved.refreshToken },
    });
    enterSession(response);
    toast("Odzyskano poprzednią sesję z Android Keystore.", "success");
    return true;
  } catch (error) {
    if ([401, 404, 410].includes(error.status)) {
      await clearNativeSession();
      toast("Zapisana sesja wygasła lub pokój już nie istnieje. Zaloguj się ponownie.", "warning");
    } else {
      toast(`Nie można odtworzyć poprzedniej sesji: ${error.message}`, "warning");
    }
    return false;
  }
}

function armGameBackGuard() {
  if (state.backGuardActive) return;
  state.backGuardActive = true;
  window.history.pushState({ synapseGameGuard: true }, "", window.location.href);
}

async function handleGameBackNavigation() {
  if (!state.credentials) return;
  window.history.pushState({ synapseGameGuard: true }, "", window.location.href);
  const tutorialDialog = document.querySelector("#tutorial-dialog");
  if (tutorialDialog?.open) { tutorialDialog.close(); return; }
  if (dialog?.open) { dialog.close(); return; }
  await leaveSession();
}

async function resumeActiveSession() {
  if (!state.credentials || !navigator.onLine || document.visibilityState === "hidden") return;
  try {
    if (!state.socket || state.socket.readyState >= WebSocket.CLOSING) connectSocket();
    if (readQueue().length) await flushQueue();
    else await refreshSnapshot();
  } catch (error) {
    if (error.status === 401) await refreshCredentials();
    else setStatus("offline");
  }
}

function toast(message, kind = "info") {
  const item = document.createElement("div");
  item.className = `toast toast-${kind}`;
  item.textContent = String(message);
  toastRegion.append(item);
  requestAnimationFrame(() => item.classList.add("toast-visible"));
  window.setTimeout(() => {
    item.classList.remove("toast-visible");
    window.setTimeout(() => item.remove(), 220);
  }, 3600);
}

function setStatus(value) {
  state.status = value;
  const indicator = root.querySelector("[data-connection-state]");
  if (!indicator) return;
  indicator.dataset.state = value;
  const label = indicator.querySelector("[data-state-label]");
  if (label) {
    label.textContent = ({
      idle: "Gotowy",
      loading: "Łączenie…",
      success: "Połączono",
      offline: "Offline",
      conflict: "Konflikt wersji",
      error: "Błąd połączenia",
    })[value] || value;
  }
}

async function api(path, options = {}) {
  const {
    method = "GET",
    body,
    authenticated = true,
    timeoutMs = 10000,
  } = options;
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs);
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (authenticated && state.credentials?.token) {
    headers.Authorization = `Bearer ${state.credentials.token}`;
  }
  try {
    const response = await fetch(`${state.apiBase}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
      cache: "no-store",
    });
    const data = response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(
        data?.error?.message || data?.detail || `Serwer odpowiedział kodem HTTP ${response.status}.`,
      );
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("Przekroczono czas oczekiwania na serwer.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}

function currentPlayer() {
  if (!state.credentials || !state.snapshot) return null;
  return state.snapshot.state.players.find((player) => player.id === state.credentials.playerId) || null;
}

function isHost() {
  return currentPlayer()?.role === "HOST";
}

function activePlayer() {
  const players = state.snapshot?.state.players || [];
  if (!players.length) return null;
  const index = Number(state.snapshot.state.selected_player) || 0;
  return players[index % players.length] || null;
}

function isMyTurn() {
  return activePlayer()?.id === state.credentials?.playerId;
}

function queueKey() {
  const sessionId = state.credentials?.sessionId || "none";
  const playerId = state.credentials?.playerId || "anonymous";
  return `synapse.queue.v1:${sessionId}:${playerId}`;
}

function readQueue() {
  try {
    const value = localStorage.getItem(queueKey());
    return sanitizeQueue(value ? JSON.parse(value) : []);
  } catch {
    return [];
  }
}

function writeQueue(items) {
  localStorage.setItem(queueKey(), JSON.stringify(sanitizeQueue(items)));
}

function enqueue(type, payload, commandId) {
  const queue = readQueue();
  const existing = queue.find((item) => item.command_id === commandId);
  if (existing) return existing;
  if (queue.length >= 200) throw new Error("Kolejka offline jest pełna. Najpierw zsynchronizuj oczekujące ruchy.");
  const item = makeQueuedCommand(type, payload);
  item.command_id = commandId;
  writeQueue([...queue, item]);
  return item;
}

function removeQueued(commandId) {
  writeQueue(readQueue().filter((item) => item.command_id !== commandId));
}

function clearLocalQueue() {
  try { localStorage.removeItem(queueKey()); } catch { /* Queue storage may be unavailable. */ }
}

function lobbyMarkup(message = "") {
  return `
    <div class="ambient ambient-one"></div><div class="ambient ambient-two"></div>
    <header class="topbar lobby-topbar">
      <a class="brand" href="#" aria-label="SYNAPSE"><span class="brand-symbol">S<span>•</span></span><span class="brand-word">SYNAPSE</span></a>
      <div class="topbar-meta"><span class="eyebrow">MULTIPLAYER ENERGY SYSTEM</span><span class="version-tag">WEB / PWA · 0.3</span></div>
    </header>
    <main class="lobby">
      <section class="lobby-copy">
        <div class="eyebrow"><span class="status-pulse"></span> ŻYWY SYSTEM · GOTOWY DO URUCHOMIENIA</div>
        <h1>Nie sterujesz<br>światem. <em>Tworzysz</em><br>jego prawa.</h1>
        <p class="lobby-lead">SYNAPSE to wieloosobowa symulacja sieci energii. Projektuj prawa, rozpoznawaj zależności i doprowadź system do celu, zanim wyczerpie się liczba cykli.</p>
        <div class="lobby-stats">
          <div><strong>06</strong><span>Operatorów</span></div><i></i>
          <div><strong>03</strong><span>Scenariusze</span></div><i></i>
          <div><strong>12</strong><span>Graczy w pokoju</span></div>
        </div>
      </section>
      <section class="entry-card">
        <div class="card-kicker">WEJDŹ DO SYSTEMU</div>
        <div class="entry-tabs" role="tablist" aria-label="Rodzaj dołączenia">
          <button class="entry-tab active" role="tab" aria-selected="true" data-entry-tab="create">Nowa sesja</button>
          <button class="entry-tab" role="tab" aria-selected="false" data-entry-tab="join">Dołącz do gry</button>
        </div>
        <form id="create-form" class="entry-form">
          <label class="field-label">Twoja nazwa<input name="display_name" maxlength="32" required placeholder="Jak mamy Cię nazywać?" autocomplete="nickname"></label>
          <label class="field-label">Wybierz scenariusz
            <select name="scenario_id">
              <option value="HARMONY">HARMONY · Punkt równowagi</option>
              <option value="SURGE">SURGE · Krytyczny rezonans</option>
              <option value="SURVIVAL">SURVIVAL · Granica przetrwania</option>
            </select>
          </label>
          <div class="scenario-note" data-scenario-note>${SCENARIOS.HARMONY.description}</div>
          <button class="button button-primary button-wide" type="submit">Utwórz pokój <span>↗</span></button>
        </form>
        <form id="join-form" class="entry-form hidden">
          <label class="field-label">Twoja nazwa<input name="display_name" maxlength="32" required placeholder="Twoja nazwa gracza" autocomplete="nickname"></label>
          <label class="field-label">Kod pokoju<input name="room_code" maxlength="8" minlength="8" required placeholder="ABCD2345" autocapitalize="characters" spellcheck="false"></label>
          <button class="button button-primary button-wide" type="submit">Dołącz do pokoju <span>↗</span></button>
        </form>
        <form id="recover-form" class="entry-form hidden">
          <label class="field-label">Identyfikator sesji<input name="session_id" required minlength="8" maxlength="80" placeholder="Identyfikator sesji"></label>
          <label class="field-label">Klucz odzyskiwania<input name="refresh_token" required minlength="40" maxlength="256" placeholder="Wklej zapisany klucz"></label>
          <button class="button button-primary button-wide" type="submit">Odzyskaj dostęp <span>↗</span></button>
        </form>
        <div class="entry-links"><button class="text-button" data-action="show-recovery">Odzyskaj poprzednią sesję</button><button class="text-button hidden" data-action="back-to-join">Wróć do dołączania</button></div>
        <div class="lobby-tools"><button class="text-button" data-action="help">Jak grać? Otwórz samouczek ↗</button>${renderFeedbackControls()}</div>
        <div class="api-setting">
          <label class="field-label" for="api-base">Adres API</label>
          <div class="api-input-wrap"><input id="api-base" value="${escapeHtml(state.apiBase)}" spellcheck="false"><button class="text-button" data-action="save-api">Zapisz</button></div>
          <span>W produkcji używaj wyłącznie HTTPS.</span>
        </div>
        <div class="entry-message ${message ? "visible" : ""}" role="alert">${escapeHtml(message)}</div>
      </section>
    </main>
    <footer class="lobby-footer"><span>© SYNAPSE · SYSTEM SIMULATION</span><span>YOUR RULES. YOUR CONSEQUENCES.</span></footer>
  `;
}

function renderLobby(message = "") {
  state.backGuardActive = false;
  closeSocket();
  state.credentials = null;
  state.snapshot = null;
  state.privateView = null;
  root.innerHTML = lobbyMarkup(message);
  setStatus("idle");
}

function showLobbyError(message) {
  const box = root.querySelector(".entry-message");
  if (box) {
    box.textContent = message;
    box.classList.add("visible");
  }
  toast(message, "error");
}

async function createOrJoin(mode, values) {
  if (state.busy) return;
  state.busy = true;
  setStatus("loading");
  try {
    state.apiBase = normalizeApiBase(root.querySelector("#api-base")?.value || state.apiBase);
    persistApiBase();
    const response = mode === "create"
      ? await api("/v1/sessions", { method: "POST", authenticated: false, body: values })
      : await api(`/v1/sessions/${encodeURIComponent(values.room_code)}/join`, {
          method: "POST",
          authenticated: false,
          body: { display_name: values.display_name },
        });
    enterSession(response);
    toast(mode === "create" ? "Pokój utworzony. Zaproś innych kodem." : "Dołączono do sesji SYNAPSE.", "success");
    if (!loadPreference("synapse.tutorial.done", false)) window.setTimeout(() => openTutorial(true), 220);
  } catch (error) {
    setStatus("error");
    showLobbyError(error.message || "Nie udało się rozpocząć sesji.");
  } finally {
    state.busy = false;
  }
}

function enterSession(response) {
  if (!response || typeof response.session_id !== "string" || typeof response.token !== "string"
    || typeof response.refresh_token !== "string" || !response.state || !response.private_view) {
    throw new Error("Serwer zwrócił niekompletne dane sesji.");
  }
  state.credentials = {
    sessionId: response.session_id,
    roomCode: response.room_code,
    playerId: response.player_id,
    role: response.role,
    token: response.token,
    refreshToken: response.refresh_token,
  };
  state.snapshot = {
    session_id: response.session_id,
    room_code: response.room_code,
    version: response.version,
    state: response.state,
  };
  state.privateView = response.private_view;
  state.selectedNode = response.state.nodes?.[0]?.id ?? null;
  renderGame();
  armGameBackGuard();
  connectSocket();
  if (navigator.onLine && readQueue().length) flushQueue();
  void persistNativeSession().catch(() => {
    toast("Android nie mógł zapisać klucza odzyskiwania w Keystore. Skopiuj go z panelu operatora.", "warning");
  });
}

function scenarioProgress(gameState) {
  const nodes = gameState.nodes || [];
  const values = nodes.map((node) => formatEnergy(node.energy));
  if (!values.length) return 0;
  const average = values.reduce((sum, value) => sum + value, 0) / values.length;
  if (gameState.scenario_id === "HARMONY") {
    const spread = Math.max(...values) - Math.min(...values);
    if (average >= 45 && average <= 60 && spread <= 24) return 100;
    return Math.max(0, Math.min(99, 100 - Math.abs(average - 52.5) * 3 - Math.max(0, spread - 24) * 2));
  }
  if (gameState.scenario_id === "SURGE") {
    const high = values.filter((value) => value >= 65).length;
    return Math.max(0, Math.min(100, average / 70 * 65 + high / 3 * 35));
  }
  const safe = values.filter((value) => value >= 25 && value <= 80).length;
  return Math.max(0, Math.min(100, gameState.total_cycles / 8 * 75 + safe / values.length * 25));
}

function energyTone(value) {
  const energy = formatEnergy(value);
  return energy < 25 ? "low" : energy > 80 ? "high" : "normal";
}

function missionText(mission, nodes) {
  if (!mission || mission.type !== "NODE_ENERGY") return "Odczytaj własny cel i wpływaj na energię sieci.";
  const node = nodes.find((item) => item.id === mission.node_id);
  const nodeName = node?.label || `WĘZEŁ ${mission.node_id}`;
  const comparison = mission.comparison === "AT_LEAST" ? "osiągnie co najmniej" : "spadnie do maksymalnie";
  return `${nodeName} ${comparison} ${mission.threshold}% energii.`;
}

function renderPlayers(players) {
  const currentTurn = activePlayer();
  return players.map((player) => {
    const isMe = player.id === state.credentials.playerId;
    const turn = player.id === currentTurn?.id;
    const canTransfer = isHost() && !isMe && player.role !== "HOST";
    return `
      <div class="player-row ${isMe ? "player-me" : ""} ${turn ? "player-turn" : ""}">
        <span class="player-avatar">${escapeHtml(player.display_name.slice(0, 1).toUpperCase())}</span>
        <span class="player-name">${escapeHtml(player.display_name)}${isMe ? "<small>TY</small>" : ""}</span>
        <span class="player-role">${player.role === "HOST" ? "HOST" : turn ? "TURA" : "OPERATOR"}</span>
        <span class="player-score" title="Punkty wkładu">${Number(player.stats?.score || 0)} pkt</span>
        ${turn ? '<span class="turn-dot" aria-label="Aktywna tura"></span>' : ""}
        ${canTransfer ? `<button class="mini-action" data-action="transfer-host" data-player-id="${escapeHtml(player.id)}" title="Przekaż hosta">↗</button>` : ""}
      </div>`;
  }).join("");
}

function renderRules(rules) {
  if (!rules.length) {
    return '<div class="empty-state"><span class="empty-symbol">⌘</span><strong>Jeszcze nie ustanowiono praw</strong><p>Utwórz pierwszą regułę, aby wprawić energię w ruch.</p></div>';
  }
  return rules.map((rule) => {
    const editable = isHost() || rule.author_id === state.credentials.playerId;
    return `
      <article class="rule-row ${rule.active ? "" : "rule-disabled"}">
        <div class="rule-priority">${escapeHtml(rule.priority)}</div>
        <div class="rule-main">
          <strong>${escapeHtml(rule.name)}</strong>
          <span>${escapeHtml(TRIGGERS[rule.trigger] || rule.trigger)} <b>→</b> ${escapeHtml(EFFECTS[rule.effect] || rule.effect)}</span>
          <small>Autor: ${escapeHtml(rule.author)} · siła ${escapeHtml(rule.magnitude)} · cooldown ${escapeHtml(rule.cooldown)}</small>
        </div>
        <span class="rule-state"><i></i>${rule.active ? "AKTYWNE" : "PAUZA"}</span>
        ${editable ? `<div class="rule-controls"><button data-action="toggle-rule" data-rule-id="${rule.id}" aria-label="Przełącz prawo">${rule.active ? "Ⅱ" : "▶"}</button><button data-action="delete-rule" data-rule-id="${rule.id}" aria-label="Usuń prawo">×</button></div>` : ""}
      </article>`;
  }).join("");
}

function renderResults(results) {
  if (!Array.isArray(results) || results.length === 0) return "";
  return `
    <section class="panel results-panel">
      <div class="panel-header">
        <div><span class="eyebrow">ROZLICZENIE SCENARIUSZA</span><h2>Wyniki meczu <span class="node-count">${results.length} GRACZY</span></h2></div>
        <span class="panel-tag">FINAL SCORE</span>
      </div>
      <div class="results-list">
        ${results.map((result) => `
          <article class="result-row">
            <span class="result-rank">${result.rank === 1 ? "Ⅰ" : result.rank === 2 ? "Ⅱ" : result.rank === 3 ? "Ⅲ" : result.rank}</span>
            <div class="result-player">
              <strong>${escapeHtml(result.display_name)}</strong>
              <small>${result.rules_created} praw · ${result.cycles_advanced} cykli · premia misji ${result.mission_bonus}</small>
            </div>
            <strong class="result-score">${result.score}<small> pkt</small></strong>
          </article>`).join("")}
      </div>
      <p class="results-footnote">Premia za prywatną misję jest ujawniana dopiero po zakończeniu scenariusza. Treść misji pozostaje prywatna.</p>
      ${isHost() && state.snapshot.state.game_status !== "CLOSED" ? `
        <div class="rematch-controls">
          <label>Scenariusz rewanżu
            <select data-rematch-scenario>
              <option value="HARMONY" ${state.snapshot.state.scenario_id === "HARMONY" ? "selected" : ""}>HARMONY · Punkt równowagi</option>
              <option value="SURGE" ${state.snapshot.state.scenario_id === "SURGE" ? "selected" : ""}>SURGE · Krytyczny rezonans</option>
              <option value="SURVIVAL" ${state.snapshot.state.scenario_id === "SURVIVAL" ? "selected" : ""}>SURVIVAL · Granica przetrwania</option>
            </select>
          </label>
          <button class="button button-primary" data-action="rematch">Rozegraj ponownie <span>↗</span></button>
        </div>
      ` : '<p class="rematch-waiting">Czekamy na hosta, aby rozpocząć rewanż.</p>'}
    </section>`;
}

function renderEvents(events) {
  if (!events.length) return '<div class="quiet-empty">Historia pojawi się po uruchomieniu cyklu.</div>';
  return events.slice(0, 8).map((event) => `
    <div class="event-row">
      <span class="event-marker event-${escapeHtml(String(event.kind).toLowerCase())}"></span>
      <div><strong>${escapeHtml(event.title)}</strong><small>CYKL ${escapeHtml(event.cycle)} · ${escapeHtml(event.detail)}</small></div>
    </div>`).join("");
}

function renderGame() {
  if (!state.credentials || !state.snapshot) {
    renderLobby();
    return;
  }
  const game = state.snapshot.state;
  const nodes = game.nodes || [];
  const rules = game.rules || [];
  const players = game.players || [];
  const results = game.results || [];
  const scenario = SCENARIOS[game.scenario_id] || SCENARIOS.HARMONY;
  const average = nodes.length ? nodes.reduce((sum, node) => sum + formatEnergy(node.energy), 0) / nodes.length : 0;
  const activeRules = rules.filter((rule) => rule.active).length;
  const currentTurn = activePlayer();
  const mine = currentPlayer();
  const ended = game.game_status !== "ACTIVE";
  const progress = scenarioProgress(game);
  const pending = readQueue().length;
  const mission = state.privateView?.mission;
  root.innerHTML = `
    <div class="ambient ambient-one"></div><div class="ambient ambient-two"></div>
    <header class="topbar game-topbar">
      <a class="brand" href="#" aria-label="SYNAPSE"><span class="brand-symbol">S<span>•</span></span><span class="brand-word">SYNAPSE</span></a>
      <div class="session-center">
        <span class="live-pill ${ended ? "live-ended" : ""}"><i></i>${ended ? (game.game_status === "WON" ? "CEL OSIĄGNIĘTY" : game.game_status === "LOST" ? "KONIEC CYKLI" : "SESJA ZAMKNIĘTA") : "LIVE SESSION"}</span>
        <span class="room-code">POKÓJ <b>${escapeHtml(state.credentials.roomCode)}</b><button data-action="copy-room" aria-label="Kopiuj kod pokoju">⧉</button></span>
      </div>
      <div class="topbar-right">
        <button class="icon-button help-button" data-action="help" aria-label="Samouczek">?</button>
        <button class="text-button install-button" data-action="install-app" hidden>Instaluj ↓</button>
        <span class="connection-state" data-connection-state data-state="${state.status}"><i></i><span data-state-label>Połączono</span></span>
        <button class="icon-button" data-action="leave" aria-label="Opuść pokój" title="Opuść pokój">↗</button>
      </div>
    </header>
    <main class="game-main">
      <section class="game-heading">
        <div><div class="eyebrow"><span class="status-pulse"></span> SYMULACJA ENERGETYCZNA / ${escapeHtml(scenario.short)}</div><h1>${escapeHtml(scenario.title)}</h1><p>${escapeHtml(scenario.description)}</p></div>
        <div class="cycle-display"><span>CYKL</span><strong>${game.total_cycles}</strong><small>/ ${scenario.limit}</small></div>
      </section>
      <div class="game-layout">
        <section class="main-column">
          <section class="panel network-panel">
            <div class="panel-header"><div><span class="eyebrow">MAPA SYSTEMU</span><h2>Sieć energetyczna <span class="node-count">${nodes.length} WĘZŁÓW</span></h2></div><span class="panel-tag"><i></i> STAN AUTORYTATYWNY</span></div>
            <div class="network-summary">
              <div><span>ŚREDNIA ENERGIA</span><strong>${average.toFixed(1).replace(".", ",")}<small>%</small></strong></div>
              <div><span>AKTYWNE PRAWA</span><strong>${String(activeRules).padStart(2, "0")}<small> / 24</small></strong></div>
              <div><span>STAN SYSTEMU</span><strong class="accent-text">${ended ? "ZAMKNIĘTY" : "AKTYWNY"}</strong></div>
            </div>
            <div class="network-stage">
              <svg class="network-svg" viewBox="0 0 720 380" role="img" aria-label="Interaktywna mapa węzłów energetycznych" data-network-svg>
                <defs><radialGradient id="core-glow"><stop offset="0" stop-color="#b8ff6a" stop-opacity=".18"/><stop offset="1" stop-color="#b8ff6a" stop-opacity="0"/></radialGradient></defs>
                <circle cx="360" cy="190" r="160" fill="url(#core-glow)"/>
              </svg>
              <div class="network-legend"><span><i class="legend-dot legend-low"></i> KRYTYCZNA</span><span><i class="legend-dot legend-normal"></i> STABILNA</span><span><i class="legend-dot legend-high"></i> PRZECIĄŻONA</span></div>
            </div>
            <div class="node-inspector" data-node-inspector></div>
          </section>
          <section class="panel rules-panel">
            <div class="panel-header"><div><span class="eyebrow">PROGRAMOWANIE ŚWIATA</span><h2>Ustanowione prawa <span class="node-count">${String(rules.length).padStart(2, "0")}</span></h2></div><button class="button button-small button-outline" data-action="open-rule" ${ended || rules.length >= 24 ? "disabled" : ""}>＋ Nowe prawo</button></div>
            <div class="rules-list">${renderRules(rules)}</div>
          </section>
          ${results.length ? renderResults(results) : ""}
          <section class="panel history-panel">
            <div class="panel-header"><div><span class="eyebrow">DZIENNIK SYSTEMU</span><h2>Ostatnie zdarzenia</h2></div><span class="panel-tag">LIVE FEED</span></div>
            <div class="event-list">${renderEvents(game.events || [])}</div>
          </section>
        </section>
        <aside class="side-column">
          <section class="panel objective-panel">
            <div class="panel-header"><div><span class="eyebrow">TWÓJ PRYWATNY DOSTĘP</span><h2>Operator</h2></div><span class="private-lock">▣ PRIVATE</span></div>
            <div class="operator-card">
              <div class="operator-symbol">${escapeHtml((state.privateView?.operator || "?").slice(0, 1))}</div>
              <div><span>PRZYDZIELONA ROLA</span><strong>${escapeHtml(OPERATORS[state.privateView?.operator]?.title || state.privateView?.operator || "Nieznany")}</strong><small>${escapeHtml(state.privateView?.operator || "")}</small></div>
            </div>
            <div class="mission-block">
              <div class="mission-top"><span>OSOBISTA MISJA</span><span class="mission-state ${mission?.completed ? "mission-done" : ""}">${mission?.completed ? "UKOŃCZONA" : "W TOKU"}</span></div>
              <p>${missionText(mission, nodes)}</p>
              <div class="mission-score"><span>TWÓJ WYNIK</span><strong>${Number(state.privateView?.personal_score || 0)} <small>pkt</small></strong></div>
            </div>
            <button class="text-button recovery-button" data-action="copy-recovery">Skopiuj klucz odzyskiwania ↗</button>
            <div class="operator-rules"><span>DOZWOLONE EFEKTY</span><div>${(OPERATORS[state.privateView?.operator]?.effects || []).map((effect) => `<span>${escapeHtml(EFFECTS[effect])}</span>`).join("")}</div></div>
          </section>
          <section class="panel scenario-panel">
            <div class="panel-header"><div><span class="eyebrow">STAN CELU</span><h2>Postęp scenariusza</h2></div><span class="progress-number">${Math.round(progress)}%</span></div>
            <div class="progress-track"><span style="width:${Math.max(0, Math.min(100, progress))}%"></span></div>
            <div class="progress-footer"><span>${escapeHtml(scenario.title)}</span><span>${game.game_status === "WON" ? "CEL OSIĄGNIĘTY" : game.game_status === "LOST" ? "NIEOSIĄGNIĘTY" : "WYMAGANY POSTĘP"}</span></div>
          </section>
          <section class="panel players-panel">
            <div class="panel-header"><div><span class="eyebrow">POŁĄCZENI UCZESTNICY</span><h2>Gracze <span class="node-count">${String(players.length).padStart(2, "0")} / 12</span></h2></div><button class="icon-button" data-action="copy-room" aria-label="Kopiuj kod">⧉</button></div>
            <div class="players-list">${renderPlayers(players)}</div>
          </section>
          <section class="panel system-panel">
            <div class="system-line"><span>WERSJA STANU</span><b>v${state.snapshot.version}</b></div>
            <div class="system-line"><span>KOLEJKA OFFLINE</span><b>${pending} KOMEND</b></div>
            <div class="system-settings">${renderFeedbackControls()}</div>
            <div class="system-line"><span>AKTUALNA TURA</span><b>${escapeHtml(currentTurn?.display_name || "—")}</b></div>
            ${pending ? '<button class="text-button sync-button" data-action="flush-queue">Synchronizuj kolejkę ↗</button>' : ""}
          </section>
        </aside>
      </div>
    </main>
    <footer class="game-footer">
      <div class="footer-left"><span class="footer-avatar">${escapeHtml((mine?.display_name || "?").slice(0, 1).toUpperCase())}</span><span><b>${escapeHtml(mine?.display_name || "Gracz")}</b><small>${mine?.role === "HOST" ? "HOST SESJI" : `OPERATOR · ${escapeHtml(state.privateView?.operator || "")}`}</small></span></div>
      <div class="footer-hint">${ended ? "Scenariusz został zakończony." : isMyTurn() ? "Twoja kolej. Możesz uruchomić następny cykl." : `Czeka na ruch: ${escapeHtml(currentTurn?.display_name || "innego gracza")}`}</div>
      <div class="footer-actions">
        ${isHost() && !ended ? `<button class="button button-quiet" data-action="add-node" ${nodes.length >= 8 ? "disabled" : ""}>＋ Węzeł</button>` : ""}
        ${isHost() && game.game_status !== "CLOSED" ? '<button class="button button-quiet" data-action="reset-game">Rewanż ↻</button>' : ""}
        <button class="button button-primary run-button" data-action="run-cycle" ${ended || !isMyTurn() ? "disabled" : ""}>Uruchom cykl <span>ϟ</span></button>
        ${isHost() && game.game_status !== "CLOSED" ? '<button class="icon-button close-session-button" data-action="close-session" aria-label="Zamknij sesję" title="Zamknij sesję">Ⅱ</button>' : ""}
      </div>
    </footer>
  `;
  drawNetwork();
  renderNodeInspector();
  setStatus(state.status);
}

function drawNetwork() {
  const svg = root.querySelector("[data-network-svg]");
  if (!svg || !state.snapshot) return;
  while (svg.children.length > 2) svg.lastChild.remove();
  const nodes = state.snapshot.state.nodes || [];
  if (!nodes.length) return;
  const center = { x: 360, y: 190 };
  const radius = nodes.length > 6 ? 150 : 130;
  const positions = nodes.map((node, index) => {
    const angle = -Math.PI / 2 + index / nodes.length * Math.PI * 2;
    return { x: center.x + Math.cos(angle) * radius, y: center.y + Math.sin(angle) * radius };
  });
  const namespace = "http://www.w3.org/2000/svg";
  const add = (tag, attributes, parent = svg) => {
    const element = document.createElementNS(namespace, tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    parent.append(element);
    return element;
  };
  positions.forEach((point, index) => {
    const next = positions[(index + 1) % positions.length];
    add("line", { x1: point.x, y1: point.y, x2: next.x, y2: next.y, class: "network-link" });
    if (nodes.length > 4) {
      const skip = positions[(index + 2) % positions.length];
      add("line", { x1: point.x, y1: point.y, x2: skip.x, y2: skip.y, class: "network-link network-link-faint" });
    }
  });
  nodes.forEach((node, index) => {
    const point = positions[index];
    const energy = formatEnergy(node.energy);
    const group = add("g", {
      class: `network-node node-${energyTone(energy)} ${state.selectedNode === node.id ? "node-selected" : ""}`,
      tabindex: 0,
      role: "button",
      "aria-label": `${node.label}: ${energy}% energii`,
      "data-node-id": node.id,
    });
    add("circle", { cx: point.x, cy: point.y, r: 43, class: "node-halo" }, group);
    add("circle", { cx: point.x, cy: point.y, r: 31, class: "node-core" }, group);
    add("circle", { cx: point.x, cy: point.y, r: 23, class: "node-inner" }, group);
    const value = add("text", { x: point.x, y: point.y + 5, "text-anchor": "middle", class: "node-energy" }, group);
    value.textContent = `${energy}%`;
    const label = add("text", { x: point.x, y: point.y + 57, "text-anchor": "middle", class: "node-label" }, group);
    label.textContent = String(node.label).slice(0, 18);
    const title = add("title", {}, group);
    title.textContent = `${node.label}: ${energy}% energii`;
    const select = () => {
      state.selectedNode = node.id;
      svg.querySelectorAll(".network-node").forEach((item) => item.classList.toggle("node-selected", item === group));
      renderNodeInspector();
    };
    group.addEventListener("click", select);
    group.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        select();
      }
    });
  });
}

function renderNodeInspector() {
  const target = root.querySelector("[data-node-inspector]");
  if (!target || !state.snapshot) return;
  const nodes = state.snapshot.state.nodes || [];
  const node = nodes.find((item) => item.id === state.selectedNode) || nodes[0];
  if (!node) {
    target.textContent = "Brak węzłów w sieci.";
    return;
  }
  const index = nodes.indexOf(node);
  const memory = state.snapshot.state.memory?.[index];
  const energy = formatEnergy(node.energy);
  target.innerHTML = `
    <div class="inspector-name"><span class="inspector-dot ${energyTone(energy)}"></span><strong>${escapeHtml(node.label)}</strong><small>WĘZEŁ #${node.id}</small></div>
    <div class="inspector-meter"><span style="width:${energy}%"></span></div>
    <div class="inspector-values"><span>AKTUALNA ENERGIA <b>${energy}%</b></span><span>ZAPIS PAMIĘCI <b>${memory === undefined ? "—" : formatEnergy(memory) + "%"}</b></span></div>`;
}

function openRuleDialog() {
  if (!state.privateView || !dialog || state.snapshot.state.game_status !== "ACTIVE") return;
  const operator = state.privateView.operator;
  const definition = OPERATORS[operator];
  if (!definition) {
    toast("Nieznany operator. Odśwież sesję.", "error");
    return;
  }
  ruleForm.elements.effect.innerHTML = definition.effects
    .map((effect) => `<option value="${effect}">${escapeHtml(EFFECTS[effect])}</option>`)
    .join("");
  const nodeOptions = (state.snapshot.state.nodes || [])
    .map((node) => `<option value="${node.id}">${escapeHtml(node.label)} · ${formatEnergy(node.energy)}%</option>`)
    .join("");
  ruleForm.elements.source_node_id.innerHTML = '<option value="">Automatycznie</option>' + nodeOptions;
  ruleForm.elements.target_node_id.innerHTML = '<option value="">Automatycznie</option>' + nodeOptions;
  ruleForm.elements.source_node_id.value = "";
  ruleForm.elements.target_node_id.value = "";
  updateRuleNodeFields();
  ruleForm.elements.trigger.value = operator === "MEMORY" ? "NODE_CHANGED" : "ALWAYS";
  ruleForm.elements.cooldown.value = operator === "TIME" ? "1" : "0";
  document.querySelector("#operator-rule-hint").textContent =
    `Operator ${definition.title}: ${definition.description} Serwer ponownie zweryfikuje ograniczenia.`;
  dialog.showModal();
  ruleForm.elements.name.focus();
}

async function executeCommand(type, payload = {}) {
  if (!state.credentials || !state.snapshot) return;
  const commandId = createCommandId();
  if (!navigator.onLine) {
    try {
      enqueue(type, payload, commandId);
      renderGame();
      toast("Brak sieci. Komenda została zapisana lokalnie.", "warning");
    } catch (error) {
      toast(error.message, "error");
    }
    return;
  }
  setStatus("loading");
  try {
    const result = await api(`/v1/sessions/${encodeURIComponent(state.credentials.sessionId)}/commands`, {
      method: "POST",
      body: {
        command_id: commandId,
        expected_version: state.snapshot.version,
        type,
        payload,
      },
    });
    applySnapshot(result);
    playFeedback(type === "RUN_CYCLE" ? (result.state.game_status === "WON" ? "win" : "cycle") : "success");
    toast("Komenda zatwierdzona przez serwer.", "success");
  } catch (error) {
    if (error.status === 409) {
      await refreshSnapshot();
      setStatus("conflict");
      toast("Stan gry uległ zmianie. Plansza została odświeżona — sprawdź sytuację przed ponowieniem ruchu.", "warning");
    } else if (!error.status || error.status >= 500) {
      try {
        enqueue(type, payload, commandId);
        renderGame();
        setStatus("offline");
        toast("Serwer niedostępny. Komenda została zachowana do synchronizacji.", "warning");
      } catch (queueError) {
        toast(queueError.message, "error");
      }
    } else {
      setStatus("error");
      toast(error.message, "error");
    }
  }
}

function applySnapshot(response) {
  if (!response || !response.state || !Number.isInteger(response.version)) return;
  if (state.snapshot && response.version < state.snapshot.version) return;
  state.snapshot = {
    session_id: response.session_id || state.credentials.sessionId,
    room_code: response.room_code || state.credentials.roomCode,
    version: response.version,
    state: response.state,
  };
  if (response.private_view) state.privateView = response.private_view;
  renderGame();
}

async function refreshSnapshot() {
  const snapshot = await api(`/v1/sessions/${encodeURIComponent(state.credentials.sessionId)}/state`);
  applySnapshot(snapshot);
  return snapshot;
}

async function flushQueue() {
  if (state.flushing || !state.credentials || !navigator.onLine) return;
  state.flushing = true;
  let sent = 0;
  try {
    let snapshot = await refreshSnapshot();
    for (const command of readQueue()) {
      let completed = false;
      let reason = "Nie udało się uzgodnić komendy.";
      for (let attempt = 0; attempt < 5; attempt += 1) {
        command.expected_version = snapshot.version;
        command.attempts = Math.min(5, command.attempts + 1);
        try {
          const result = await api(`/v1/sessions/${encodeURIComponent(state.credentials.sessionId)}/commands`, {
            method: "POST",
            body: {
              command_id: command.command_id,
              expected_version: command.expected_version,
              type: command.type,
              payload: command.payload,
            },
          });
          snapshot = result.version >= snapshot.version ? result : await refreshSnapshot();
          removeQueued(command.command_id);
          applySnapshot(snapshot);
          sent += 1;
          completed = true;
          break;
        } catch (error) {
          if (error.status === 409) {
            snapshot = await refreshSnapshot();
            reason = "Konflikt wersji. Odświeżono stan i ponawiam tę samą komendę.";
            continue;
          }
          reason = error.message || "Błąd synchronizacji.";
          if (!error.status || error.status >= 500) setStatus("offline");
          break;
        }
      }
      if (!completed) {
        toast(`Kolejka zatrzymana: ${reason}`, "warning");
        return;
      }
    }
    if (sent) toast(`Zsynchronizowano ${sent} komend.`, "success");
  } catch (error) {
    toast(error.message || "Nie udało się pobrać stanu gry.", "error");
  } finally {
    state.flushing = false;
    if (state.credentials) renderGame();
  }
}

function connectSocket() {
  closeSocket();
  if (!state.credentials || !navigator.onLine) {
    setStatus("offline");
    return;
  }
  const generation = state.socketGeneration + 1;
  state.socketGeneration = generation;
  setStatus("loading");
  const url = state.apiBase.replace(/^http/, "ws");
  const socket = new WebSocket(`${url}/v1/sessions/${encodeURIComponent(state.credentials.sessionId)}/stream`);
  state.socket = socket;
  socket.onopen = () => {
    if (generation !== state.socketGeneration) return;
    state.reconnectAttempt = 0;
    socket.send(JSON.stringify({ type: "AUTH", token: state.credentials.token }));
    state.heartbeat = window.setInterval(() => {
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "PING" }));
    }, 25000);
    setStatus("success");
  };
  socket.onmessage = (event) => {
    if (generation !== state.socketGeneration) return;
    let message;
    try {
      message = JSON.parse(String(event.data));
    } catch {
      return;
    }
    if (message.protocol_version !== 1 || typeof message.event_id !== "string"
      || !Number.isInteger(message.state_version) || !message.data || typeof message.data !== "object") {
      return;
    }
    if (message.type === "SNAPSHOT" || message.type === "STATE") {
      applySnapshot({
        session_id: state.credentials.sessionId,
        room_code: state.credentials.roomCode,
        version: message.state_version,
        state: message.data.state,
        private_view: message.data.private_view,
      });
      setStatus("success");
    } else if (message.type === "ERROR") {
      toast(message.data.message || "Błąd kanału gry.", "error");
    }
  };
  socket.onerror = () => {
    if (generation === state.socketGeneration) setStatus("offline");
  };
  socket.onclose = (event) => {
    if (generation !== state.socketGeneration) return;
    state.socket = null;
    if (state.heartbeat) window.clearInterval(state.heartbeat);
    state.heartbeat = null;
    if (!state.credentials) return;
    if (event.code === 4401) {
      refreshCredentials();
      return;
    }
    if (event.code === 4403 || event.code === 4429) {
      setStatus("error");
      toast("Serwer odrzucił połączenie WebSocket.", "error");
      return;
    }
    setStatus("offline");
    const delay = getReconnectDelay(state.reconnectAttempt++);
    state.reconnectTimer = window.setTimeout(connectSocket, delay);
  };
}

function closeSocket() {
  state.socketGeneration += 1;
  if (state.reconnectTimer) window.clearTimeout(state.reconnectTimer);
  if (state.heartbeat) window.clearInterval(state.heartbeat);
  state.reconnectTimer = null;
  state.heartbeat = null;
  const socket = state.socket;
  state.socket = null;
  if (socket) {
    socket.onclose = null;
    socket.onerror = null;
    try {
      socket.close(1000, "Client navigation");
    } catch {
      // The socket may already be closed.
    }
  }
}

async function refreshCredentials() {
  if (state.refreshing || !state.credentials?.refreshToken) return;
  state.refreshing = true;
  try {
    const result = await api(`/v1/sessions/${encodeURIComponent(state.credentials.sessionId)}/refresh`, {
      method: "POST",
      authenticated: false,
      body: { refresh_token: state.credentials.refreshToken },
    });
    state.credentials.token = result.token;
    state.credentials.refreshToken = result.refresh_token;
    state.credentials.role = result.role;
    state.snapshot = {
      session_id: result.session_id,
      room_code: result.room_code,
      version: result.version,
      state: result.state,
    };
    state.privateView = result.private_view;
    await persistNativeSession().catch(() => false);
    closeSocket();
    renderGame();
    connectSocket();
  } catch (error) {
    toast(`Nie można odnowić sesji: ${error.message}`, "error");
    closeSocket();
    state.credentials = null;
    state.snapshot = null;
    state.privateView = null;
    renderLobby("Sesja wygasła lub klucz odzyskiwania został już wykorzystany.");
  } finally {
    state.refreshing = false;
  }
}

async function copyText(value, successMessage) {
  try {
    await navigator.clipboard.writeText(value);
    toast(successMessage, "success");
  } catch {
    toast("Schowek jest niedostępny w tej przeglądarce.", "warning");
  }
}

async function leaveSession() {
  if (!state.credentials || !state.snapshot) return;
  if (!navigator.onLine) {
    toast("Aby opuścić pokój i zwolnić miejsce, połącz się z internetem.", "warning");
    return;
  }

  const me = currentPlayer();
  const participants = state.snapshot.state.players || [];
  const otherPlayers = participants.filter((player) => player.id !== state.credentials.playerId);
  const sessionId = state.credentials.sessionId;

  if (me?.role === "HOST" && otherPlayers.length > 0 && state.snapshot.state.game_status === "ACTIVE") {
    toast("Host nie może opuścić aktywnego pokoju bez następcy. Najpierw przekaż hosta innemu uczestnikowi.", "warning");
    return;
  }

  if (me?.role === "HOST") {
    const hasOtherPlayers = otherPlayers.length > 0;
    const needsClose = state.snapshot.state.game_status !== "CLOSED";
    const confirmMessage = hasOtherPlayers
      ? "Scenariusz jest zakończony. Zamknąć pokój dla wszystkich uczestników i opuścić sesję?"
      : "Jesteś ostatnim graczem i hostem. Zamknąć pokój i zakończyć sesję?";
    if (needsClose && !confirm(confirmMessage)) return;
    if (!needsClose && !confirm("Opuścić zamknięty pokój i unieważnić token hosta?")) return;
    try {
      if (state.snapshot.state.game_status !== "CLOSED") {
        const closed = await api(`/v1/sessions/${encodeURIComponent(sessionId)}/commands`, {
          method: "POST",
          body: {
            command_id: createCommandId(),
            expected_version: state.snapshot.version,
            type: "CLOSE_SESSION",
            payload: {},
          },
        });
        applySnapshot(closed);
      }
      await api(`/v1/sessions/${encodeURIComponent(sessionId)}/logout`, { method: "POST" });
      await clearNativeSession();
      clearLocalQueue();
      closeSocket();
      state.credentials = null;
      state.snapshot = null;
      state.privateView = null;
      renderLobby();
      toast("Pokój został zamknięty, a token hosta unieważniony.", "success");
    } catch (error) {
      toast(`Nie udało się bezpiecznie zamknąć sesji: ${error.message}`, "error");
    }
    return;
  }

  const pending = readQueue().length;
  const warning = pending
    ? ` Oczekujące komendy (${pending}) zostaną usunięte z tego urządzenia.`
    : "";
  if (!confirm("Opuścić pokój? Twoje miejsce i prywatna misja zostaną usunięte." + warning)) return;
  try {
    await api(`/v1/sessions/${encodeURIComponent(sessionId)}/leave`, { method: "POST" });
    await clearNativeSession();
    clearLocalQueue();
    closeSocket();
    state.credentials = null;
    state.snapshot = null;
    state.privateView = null;
    renderLobby();
    toast("Opuściłeś pokój. Miejsce i prywatne dane zostały usunięte.", "success");
  } catch (error) {
    toast(`Nie udało się opuścić pokoju: ${error.message}`, "error");
  }
}

function updateRuleNodeFields() {
  if (!ruleForm || !ruleForm.elements.effect) return;
  const effect = ruleForm.elements.effect.value;
  const sourceRequired = ["TRANSFER_NEXT", "DRAIN_SOURCE", "INVERT_SOURCE", "RESTORE_MEMORY"].includes(effect);
  const targetRequired = ["TRANSFER_NEXT", "BOOST_TARGET", "SPREAD"].includes(effect);
  ruleForm.elements.source_node_id.closest("label").hidden = !sourceRequired;
  ruleForm.elements.target_node_id.closest("label").hidden = !targetRequired;
}


const TUTORIAL_STEPS = [
  {
    kicker: "01 · SIEĆ",
    title: "Wspólny świat",
    body: '<p>Każdy okrąg to węzeł z energią od 0 do 100. Wybierz węzeł na mapie, aby zobaczyć jego energię i zapis pamięci. Kolory sygnalizują stan krytyczny, stabilny lub przeciążony.</p><div class="tutorial-example"><strong>25–80%</strong> stabilny zakres · poniżej 25% stan krytyczny · powyżej 80% przeciążenie.</div>'
  },
  {
    kicker: "02 · REGUŁY",
    title: "Prawa zmieniają rzeczywistość",
    body: '<p>Tworzysz prawa z warunkiem, efektem, siłą, priorytetem i cooldownem. Możesz wskazać źródło i cel albo zostawić mapowanie automatyczne. Serwer rozstrzyga konflikty: większy priorytet wygrywa, a remis — niższy identyfikator prawa.</p><div class="tutorial-example"><strong>ENERGY_ABOVE 60</strong><span>→</span><strong>TRANSFER_NEXT</strong><small>Przenieś energię z wybranego źródła do celu.</small></div>'
  },
  {
    kicker: "03 · ASYMETRIA",
    title: "Operator daje możliwości",
    body: '<p>Masz jednego z sześciu operatorów. Każdy może używać innego zestawu efektów. Twoja misja jest prywatna — tylko Ty ją widzisz. Współpracuj, ale obserwuj także własny cel.</p><div class="tutorial-operators"><span>CAUSE</span><span>FLOW</span><span>TIME</span><span>FORM</span><span>MEMORY</span><span>EXCEPTION</span></div>'
  },
  {
    kicker: "04 · WYNIK",
    title: "Cykl i zwycięstwo",
    body: '<p>Gracze wykonują cykle po kolei. Zmiany energii, konflikty i zdarzenia zatwierdza serwer. HARMONY, SURGE i SURVIVAL mają różne warunki zwycięstwa. Punkty za prawa, cykle i misję pojawią się w rankingu dopiero po zakończeniu meczu.</p><div class="tutorial-example"><strong>+10</strong> za prawo <strong>+3</strong> za cykl <strong>+10</strong> za zwycięstwo <strong>+5</strong> za misję.</div>'
  }
];

function renderFeedbackControls() {
  const sound = state.soundEnabled;
  const haptics = state.hapticsEnabled;
  return '<div class="feedback-controls">' +
    '<button class="mini-toggle ' + (sound ? "toggle-on" : "") + '" data-action="toggle-sound" aria-pressed="' + sound + '" title="Dźwięk">' + (sound ? "♫" : "♪̸") + '<span>DŹWIĘK</span></button>' +
    '<button class="mini-toggle ' + (haptics ? "toggle-on" : "") + '" data-action="toggle-haptics" aria-pressed="' + haptics + '" title="Wibracje">' + (haptics ? "ϟ" : "ϟ̸") + '<span>HAPTYKA</span></button>' +
    '</div>';
}

function renderTutorialStep() {
  const tutorialDialog = document.querySelector("#tutorial-dialog");
  if (!tutorialDialog) return;
  const step = Math.max(0, Math.min(TUTORIAL_STEPS.length - 1, state.tutorialStep));
  const content = TUTORIAL_STEPS[step];
  tutorialDialog.querySelector("[data-tutorial-content]").innerHTML =
    '<span class="eyebrow">' + content.kicker + '</span><h3>' + content.title + '</h3>' + content.body;
  tutorialDialog.querySelector("[data-tutorial-step-label]").textContent =
    String(step + 1).padStart(2, "0") + " / " + String(TUTORIAL_STEPS.length).padStart(2, "0");
  tutorialDialog.querySelector("[data-tutorial-progress]").style.width =
    ((step + 1) / TUTORIAL_STEPS.length * 100) + "%";
  tutorialDialog.querySelector('[data-action="tutorial-prev"]').disabled = step === 0;
  tutorialDialog.querySelector('[data-action="tutorial-next"]').textContent =
    step === TUTORIAL_STEPS.length - 1 ? "Zaczynamy ϟ" : "Dalej ↗";
}

function openTutorial(firstRun = false) {
  const tutorialDialog = document.querySelector("#tutorial-dialog");
  if (!tutorialDialog) return;
  state.tutorialStep = 0;
  tutorialDialog.dataset.firstRun = String(firstRun);
  renderTutorialStep();
  if (!tutorialDialog.open) tutorialDialog.showModal();
}

function closeTutorial() {
  const tutorialDialog = document.querySelector("#tutorial-dialog");
  if (!tutorialDialog) return;
  if (tutorialDialog.dataset.firstRun === "true") savePreference("synapse.tutorial.done", true);
  tutorialDialog.close();
}

function bindTutorialEvents() {
  const tutorialDialog = document.querySelector("#tutorial-dialog");
  if (!tutorialDialog) return;
  tutorialDialog.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    if (button.dataset.action === "tutorial-close") closeTutorial();
    if (button.dataset.action === "tutorial-prev") {
      state.tutorialStep = Math.max(0, state.tutorialStep - 1);
      renderTutorialStep();
    }
    if (button.dataset.action === "tutorial-next") {
      if (state.tutorialStep >= TUTORIAL_STEPS.length - 1) closeTutorial();
      else { state.tutorialStep += 1; renderTutorialStep(); }
    }
  });
  tutorialDialog.addEventListener("click", (event) => {
    if (event.target === tutorialDialog) closeTutorial();
  });
}

function playFeedback(kind = "success") {
  if (state.soundEnabled) {
    try {
      const Context = window.AudioContext || window.webkitAudioContext;
      if (Context) {
        const context = state.audioContext || new Context();
        state.audioContext = context;
        if (context.state === "suspended") context.resume();
        const now = context.currentTime;
        const notes = kind === "error" ? [180, 130] :
          kind === "cycle" ? [330, 495, 660] :
          kind === "win" ? [392, 523, 659, 784] : [440, 660];
        notes.forEach((frequency, index) => {
          const start = now + index * (kind === "win" ? 0.11 : 0.055);
          const oscillator = context.createOscillator();
          const gain = context.createGain();
          oscillator.type = "sine";
          oscillator.frequency.setValueAtTime(frequency, start);
          gain.gain.setValueAtTime(0.0001, start);
          gain.gain.exponentialRampToValueAtTime(0.09, start + 0.015);
          gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.16);
          oscillator.connect(gain);
          gain.connect(context.destination);
          oscillator.start(start);
          oscillator.stop(start + 0.17);
        });
      }
    } catch { /* Audio never blocks gameplay. */ }
  }
  if (state.hapticsEnabled) {
    const fallbackPattern = kind === "error" ? [35, 40, 35] : kind === "cycle" ? [18, 30, 18] : kind === "win" ? [40, 40, 80] : 18;
    if (isNativeApp()) {
      void getNativeHapticsPlugin().then(async (haptics) => {
        if (!haptics) {
          if (typeof navigator.vibrate === "function") navigator.vibrate(fallbackPattern);
          return;
        }
        try {
          if (kind === "error") await haptics.notification({ type: "ERROR" });
          else if (kind === "win") await haptics.notification({ type: "SUCCESS" });
          else if (kind === "cycle") await haptics.impact({ style: "MEDIUM" });
          else await haptics.impact({ style: "LIGHT" });
        } catch {
          if (typeof navigator.vibrate === "function") navigator.vibrate(fallbackPattern);
        }
      });
    } else if (typeof navigator.vibrate === "function") {
      try { navigator.vibrate(fallbackPattern); } catch { /* Haptics are optional. */ }
    }
  }
}

function bindRuleDialog() {
  ruleForm.elements.effect.addEventListener("change", updateRuleNodeFields);
  dialog.querySelectorAll('[data-action="close-rule"]').forEach((button) => {
    button.addEventListener("click", () => dialog.close());
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  ruleForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!ruleForm.reportValidity()) return;
    const form = new FormData(ruleForm);
    const operator = state.privateView?.operator;
    const payload = {
      name: String(form.get("name")).trim(),
      trigger: String(form.get("trigger")),
      effect: String(form.get("effect")),
      threshold: Number(form.get("threshold")),
      magnitude: Number(form.get("magnitude")),
      priority: Number(form.get("priority")),
      cooldown: Number(form.get("cooldown")),
    };
    const sourceNodeId = String(form.get("source_node_id") || "");
    const targetNodeId = String(form.get("target_node_id") || "");
    if (sourceNodeId) payload.source_node_id = Number(sourceNodeId);
    if (targetNodeId) payload.target_node_id = Number(targetNodeId);
    if (operator === "MEMORY") payload.trigger = "NODE_CHANGED";
    if (operator === "TIME") payload.cooldown = Math.max(1, payload.cooldown);
    dialog.close();
    executeCommand("ADD_RULE", payload);
  });
}

function handleRootSubmit(event) {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  event.preventDefault();
  try {
    if (form.id === "create-form") {
      const data = new FormData(form);
      createOrJoin("create", {
        display_name: validateDisplayName(data.get("display_name")),
        scenario_id: String(data.get("scenario_id")),
      });
    } else if (form.id === "join-form") {
      const data = new FormData(form);
      createOrJoin("join", {
        display_name: validateDisplayName(data.get("display_name")),
        room_code: validateRoomCode(data.get("room_code")),
      });
    } else if (form.id === "recover-form") {
      const data = new FormData(form);
      recoverSession(String(data.get("session_id")).trim(), String(data.get("refresh_token")).trim());
    }
  } catch (error) {
    showLobbyError(error.message);
  }
}

async function recoverSession(sessionId, refreshToken) {
  try {
    if (!/^[A-Za-z0-9._:-]{8,80}$/.test(sessionId)) throw new Error("Nieprawidłowy identyfikator sesji.");
    if (refreshToken.length < 40 || refreshToken.length > 256) throw new Error("Nieprawidłowy klucz odzyskiwania.");
    state.apiBase = normalizeApiBase(root.querySelector("#api-base").value, { allowLocalHttp: !isNativeApp() });
    persistApiBase();
    const response = await api(`/v1/sessions/${encodeURIComponent(sessionId)}/refresh`, {
      method: "POST",
      authenticated: false,
      body: { refresh_token: refreshToken },
    });
    enterSession(response);
    toast("Odzyskano dostęp. Zapisz nowy klucz odzyskiwania.", "success");
  } catch (error) {
    showLobbyError(error.message);
  }
}

async function handleRootAction(button) {
  const action = button.dataset.action;
  if (action === "save-api") {
    try {
      state.apiBase = normalizeApiBase(root.querySelector("#api-base").value);
      persistApiBase();
      toast("Adres API zapisany.", "success");
      if (!state.credentials) void restoreNativeSession();
void registerNativeBackButton();
    } catch (error) {
      showLobbyError(error.message);
    }
  } else if (action === "show-recovery") {
    root.querySelector("#create-form").classList.add("hidden");
    root.querySelector("#join-form").classList.add("hidden");
    root.querySelector("#recover-form").classList.remove("hidden");
    root.querySelectorAll("[data-entry-tab]").forEach((tab) => tab.classList.remove("active"));
    button.classList.add("hidden");
    root.querySelector('[data-action="back-to-join"]').classList.remove("hidden");
    root.querySelector(".entry-message").classList.remove("visible");
  } else if (action === "back-to-join") {
    root.querySelector("#recover-form").classList.add("hidden");
    root.querySelector("#join-form").classList.remove("hidden");
    root.querySelector('[data-action="show-recovery"]').classList.remove("hidden");
    button.classList.add("hidden");
    root.querySelector('[data-entry-tab="join"]').classList.add("active");
    root.querySelector('[data-entry-tab="join"]').setAttribute("aria-selected", "true");
  } else if (action === "copy-room") {
    await copyText(state.credentials.roomCode, "Kod pokoju skopiowany.");
  } else if (action === "copy-recovery") {
    await copyText(state.credentials.refreshToken, "Klucz odzyskiwania skopiowany. Przechowuj go w bezpiecznym miejscu.");
  } else if (action === "rematch") {
    const scenarioId = root.querySelector("[data-rematch-scenario]")?.value || state.snapshot?.state?.scenario_id || "HARMONY";
    void executeCommand("RESET_SCENARIO", { scenario_id: scenarioId });
  } else if (action === "help") {
    openTutorial();
  } else if (action === "toggle-sound") {
    state.soundEnabled = !state.soundEnabled;
    savePreference("synapse.sound", state.soundEnabled);
    if (state.soundEnabled) playFeedback("success");
    if (state.credentials) renderGame(); else root.querySelector(".feedback-controls").outerHTML = renderFeedbackControls();
  } else if (action === "toggle-haptics") {
    state.hapticsEnabled = !state.hapticsEnabled;
    savePreference("synapse.haptics", state.hapticsEnabled);
    if (state.credentials) renderGame(); else root.querySelector(".feedback-controls").outerHTML = renderFeedbackControls();
  } else if (action === "install-app") {
    if (!state.installPrompt) return;
    await state.installPrompt.prompt();
    await state.installPrompt.userChoice;
    state.installPrompt = null;
    const installButton = root.querySelector('[data-action="install-app"]');
    if (installButton) installButton.hidden = true;
  } else if (action === "leave") {
    await leaveSession();
  } else if (action === "open-rule") {
    openRuleDialog();
  } else if (action === "add-node") {
    await executeCommand("ADD_NODE", {});
  } else if (action === "run-cycle") {
    await executeCommand("RUN_CYCLE", {});
  } else if (action === "toggle-rule") {
    await executeCommand("TOGGLE_RULE", { rule_id: Number(button.dataset.ruleId) });
  } else if (action === "delete-rule") {
    if (confirm("Usunąć wybrane prawo?")) await executeCommand("DELETE_RULE", { rule_id: Number(button.dataset.ruleId) });
  } else if (action === "close-session") {
    if (confirm("Zamknąć pokój dla wszystkich uczestników?")) await executeCommand("CLOSE_SESSION", {});
  } else if (action === "reset-game") {
    if (confirm("Rozpocząć nowy scenariusz i wyzerować dotychczasowe prawa?")) {
      await executeCommand("RESET_SCENARIO", { scenario_id: state.snapshot.state.scenario_id });
    }
  } else if (action === "transfer-host") {
    if (confirm("Przekazać uprawnienia hosta temu graczowi?")) {
      await executeCommand("TRANSFER_HOST", { player_id: button.dataset.playerId });
    }
  } else if (action === "flush-queue") {
    await flushQueue();
  }
}

function bindRootEvents() {
  root.addEventListener("submit", handleRootSubmit);
  root.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (button) {
      handleRootAction(button);
      return;
    }
    const tab = event.target.closest("[data-entry-tab]");
    if (tab) {
      const mode = tab.dataset.entryTab;
      root.querySelectorAll("[data-entry-tab]").forEach((candidate) => {
        const active = candidate === tab;
        candidate.classList.toggle("active", active);
        candidate.setAttribute("aria-selected", String(active));
      });
      root.querySelector("#create-form").classList.toggle("hidden", mode !== "create");
      root.querySelector("#join-form").classList.toggle("hidden", mode !== "join");
      root.querySelector("#recover-form").classList.add("hidden");
      root.querySelector('[data-action="show-recovery"]').classList.remove("hidden");
      root.querySelector('[data-action="back-to-join"]').classList.add("hidden");
      root.querySelector(".entry-message").classList.remove("visible");
    }
  });
}

function bindNativeLifecycle() {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void resumeActiveSession();
  });
  window.addEventListener("pageshow", () => {
    if (document.visibilityState === "visible") void resumeActiveSession();
  });
  window.addEventListener("popstate", () => {
    if (state.credentials) void handleGameBackNavigation();
  });
}

function bindNetworkStatus() {
  window.addEventListener("online", () => {
    if (!state.credentials) return;
    toast("Połączenie internetowe przywrócone.", "success");
    connectSocket();
    flushQueue();
  });
  window.addEventListener("offline", () => {
    if (state.credentials) setStatus("offline");
  });
  window.addEventListener("beforeunload", closeSocket);
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    state.installPrompt = event;
    const button = root.querySelector('[data-action="install-app"]');
    if (button) button.hidden = false;
  });
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    navigator.serviceWorker.register("./sw.js").catch(() => {
      // The app remains fully usable when service workers are blocked.
    });
  }
}

bindRootEvents();
bindTutorialEvents();
bindRuleDialog();
bindNetworkStatus();
bindNativeLifecycle();
renderLobby();
void restoreNativeSession();
