"use strict";

// O registro e as mensagens de settings seguem o inspector MIT do MPRIS Now Playing.
const ACTION_PREFIX = "io.github.pedrinhofps.greatspotify.";
const BASE_VERSION = 1;
const SCHEMA_VERSION = 2;
const LOOP_STATES = ["None", "Playlist", "Track"];
const VOLUME_FIELDS = {
  volumeStep: {id: "#volume-step", initial: 10, min: 1, max: 100},
  volumeLimit: {id: "#volume-limit", min: 0, max: 100},
};
const WIDE_FIELDS = {
  widePlayerMode: {id: "#wide-player-mode", initial: "auto", choices: ["auto", "preferred", "follow"]},
  widePreferred: {id: "#wide-preferred", initial: "", selector: "single",
    row: "#wide-preferred-row", when: ["widePlayerMode", "preferred"]},
  widePriority: {id: "#wide-priority", initial: "spotify", selector: "list",
    row: "#wide-priority-row", except: ["widePlayerMode", "preferred"]},
  wideAnimationMs: {id: "#wide-animation-ms", initial: 0, min: 0, max: 2000},
  wideIntervalMs: {id: "#wide-interval", initial: 1000, choices: [250, 500, 1000, 2000, 5000], numeric: true},
};
const PLAYLIST_FIELDS = {
  playlistUri: {id: "#playlist-uri", initial: "", content: true},
};
const ACTION_FIELDS = new Map([
  ["widekey", WIDE_FIELDS],
  ["playlist", PLAYLIST_FIELDS],
  ["previous", {
    previousMode: {id: "#previous-mode", initial: "previous", choices: ["previous", "restart", "threshold"]},
    restartThresholdSeconds: {
      id: "#restart-threshold", initial: 3, min: 0, max: 3600,
      row: "#threshold-row", when: ["previousMode", "threshold"],
    },
  }],
  ["volumeup", {...VOLUME_FIELDS, volumeLimit: {...VOLUME_FIELDS.volumeLimit, initial: 100}}],
  ["volumedown", {...VOLUME_FIELDS, volumeLimit: {...VOLUME_FIELDS.volumeLimit, initial: 0}}],
  ["mute", {
    restoreMode: {id: "#restore-mode", initial: "memory", choices: ["memory", "fixed"]},
    restoreVolume: {
      id: "#restore-volume", initial: 50, min: 1, max: 100,
      row: "#restore-row", when: ["restoreMode", "fixed"],
    },
  }],
  ["repeat", {
    repeatMode: {id: "#repeat-mode", initial: "cycle", choices: ["cycle", "all", "one"]},
    repeatOrder: {
      id: "#repeat-order", initial: LOOP_STATES, order: true,
      row: "#repeat-order-row", when: ["repeatMode", "cycle"],
    },
  }],
]);
const SAVE_DELAY = 240;
const RESPONSE_TIMEOUT = 2500;
let closeInspector;

function object(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function validId(value) {
  return typeof value === "string" && value.length <= 512 && value.trim().length > 0
    && !/[\u0000-\u001f\u007f-\u009f]/u.test(value);
}

function validOption(definition, value) {
  if (definition.content) {
    const pattern = definition.content === "track" ? PLAYLIST_TRACK : PLAYLIST_URI;
    return typeof value === "string" && (!value || pattern.test(value));
  }
  if (definition.selector) {
    if (typeof value !== "string" || value.length > 512) return false;
    const pattern = /^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$/u;
    return !value || (definition.selector === "list"
      ? value.split(",").every((part) => pattern.test(part.trim())) : pattern.test(value));
  }
  if (definition.order) {
    return Array.isArray(value) && value.length >= 2 && value.length <= LOOP_STATES.length
      && [...value].every((item) => LOOP_STATES.includes(item))
      && new Set(value).size === value.length;
  }
  if (definition.choices) return definition.choices.includes(value);
  return Number.isInteger(value) && value >= definition.min && value <= definition.max;
}

function readSettings(raw, fields, visualAction) {
  const version = Object.hasOwn(raw, "schemaVersion") ? raw.schemaVersion : 0;
  if (version !== 0 && version !== BASE_VERSION && !(version === SCHEMA_VERSION && fields.length > 0)) return null;
  const revision = version !== 0 && Number.isSafeInteger(raw.revision) && raw.revision >= 0 ? raw.revision : 0;
  const field = version === 0 ? "debug" : "debugLogging";
  const result = {schemaVersion: fields.length ? SCHEMA_VERSION : BASE_VERSION, debugLogging: raw[field] === true, revision};
  for (const [name, definition] of fields) {
    result[name] = version === SCHEMA_VERSION && validOption(definition, raw[name])
      ? (definition.order ? LOOP_STATES.filter((state) => raw[name].includes(state)) : raw[name])
      : definition.initial;
  }
  if (visualAction && raw.visual != null) result.visual = raw.visual;
  if (visualAction && object(raw.themeLink)) result.themeLink = raw.themeLink;
  return result;
}

function sameVisual(left, right, depth = 0) {
  if (left === right) return true;
  if (depth >= 24 || !left || !right || typeof left !== "object" || typeof right !== "object"
      || Array.isArray(left) !== Array.isArray(right)) return false;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length
    && keys.every((key) => Object.hasOwn(right, key) && sameVisual(left[key], right[key], depth + 1));
}

const SPOTIFY_SCOPES = ["user-library-read", "user-library-modify", "playlist-read-private",
  "playlist-read-collaborative", "user-read-playback-state", "user-modify-playback-state"];
const SPOTIFY_REDIRECT = "http://127.0.0.1:8765/callback";

function spotifyConnection(panel, send) {
  const field = (name) => document.querySelector("#spotify-" + name);
  const client = field("client-id");
  const status = field("api-status");
  const account = field("account");
  const storage = field("storage");
  const connect = field("connect");
  const cancel = field("cancel");
  const disconnect = field("disconnect");
  const consent = field("library-confirm");
  const computer = field("computer");
  const bind = field("bind");
  let current;
  let timer;

  function controls() {
    const locked = !current || current.busy || current.authorizing;
    const valid = /^[0-9a-f]{32}$/i.test(client.value.trim());
    const missing = current?.connected && !SPOTIFY_SCOPES.every((scope) => current.scopes.includes(scope));
    const mismatch = current?.connected && !current.account?.id;
    const canDisconnect = current?.connected || current?.cleanup || ["vault_failed", "vault_invalid"].includes(current?.state);
    client.disabled = locked || Boolean(canDisconnect);
    connect.hidden = Boolean(current?.connected && !missing);
    connect.disabled = locked || !valid || Boolean(current?.cleanup || mismatch)
      || ["vault_failed", "vault_invalid"].includes(current?.state);
    connect.textContent = current?.authorizing ? "Conexão em andamento…" : missing ? "Atualizar autorização" : "Conectar conta Spotify";
    cancel.hidden = cancel.disabled = !current?.authorizing;
    disconnect.hidden = !canDisconnect;
    disconnect.disabled = locked;
    field("setup").hidden = Boolean(current?.connected);
    field("library").hidden = !current?.account?.id
      || !["user-library-read", "user-library-modify"].every((scope) => current.scopes.includes(scope));
    if (computer && bind) {
      const local = current?.computer;
      computer.hidden = !local;
      computer.textContent = local?.ticket
        ? "Confirme apenas se " + local.name + " é este computador e o Spotify local está tocando ou pausado na conta acima."
        : local?.message || "";
      bind.hidden = !local?.ticket;
      bind.disabled = locked || !local?.ticket;
    }
    consent.checked = current?.confirmed === true;
    consent.disabled = locked || !current?.account?.id;
    account.textContent = current?.account?.id
      ? "Conta conectada · " + (current.account.name || current.account.id) + (current.accountError ? " · " + current.accountError : "")
      : current?.accountError || (current?.connected ? "Identificando a conta Spotify…" : "");
  }

  function request(operation) {
    clearTimeout(timer);
    const payload = {command: "spotify-connection", operation};
    if (operation === "confirm-computer") {
      payload.ticket = current?.computer?.ticket;
      payload.generation = current?.generation;
    }
    if (operation === "connect") payload.clientId = client.value.trim();
    if (operation === "confirm-library" || operation === "revoke-library") {
      payload.accountId = current?.account?.id;
      payload.generation = current?.generation;
    }
    if (!send("sendToPlugin", payload)) {
      unavailable("Plugin indisponível neste contexto.");
      return;
    }
    timer = setTimeout(() => unavailable("O plugin ainda não respondeu."), 10000);
  }

  function unavailable(message) {
    clearTimeout(timer);
    current = null;
    status.textContent = message;
    storage.textContent = "";
    controls();
  }

  function receive(value) {
    if (!object(value) || typeof value.message !== "string" || value.message.length > 200
        || !/^(?:[0-9a-f]{32})?$/i.test(value.clientId) || value.redirectUri !== SPOTIFY_REDIRECT
        || !Array.isArray(value.scopes)) return;
    clearTimeout(timer);
    if (value.connected || client.disabled || client.value.trim() === value.clientId) client.value = value.clientId;
    current = value;
    status.textContent = value.message;
    storage.textContent = {
      secure: "Credenciais guardadas no cofre do sistema.",
      memory: "Sessão temporária. O plugin descarta os tokens ao fechar.",
      available: "Cofre do sistema disponível.",
      unavailable: "Cofre indisponível. A conexão será temporária.",
    }[value.storage] ?? "";
    controls();
  }

  panel.hidden = false;
  panel.ontoggle = () => {
    field("summary").setAttribute("aria-expanded", String(panel.open));
    if (panel.open) request("status");
  };
  client.oninput = controls;
  connect.onclick = () => {
    if (connect.disabled) return;
    connect.disabled = true;
    status.textContent = "Iniciando autorização…";
    request("connect");
  };
  cancel.onclick = () => request("cancel");
  if (bind) bind.onclick = () => request("confirm-computer");
  consent.onchange = () => request(consent.checked ? "confirm-library" : "revoke-library");
  disconnect.onclick = () => request("disconnect");
  field("copy-uri").onclick = async () => {
    try {
      await navigator.clipboard.writeText(SPOTIFY_REDIRECT);
      field("copy-status").textContent = "URI copiada.";
    } catch {
      const input = field("redirect");
      input.focus();
      input.select();
      field("copy-status").textContent = "URI selecionada. Pressione Ctrl+C para copiar.";
    }
  };
  return {receive, unavailable, open() { if (panel.open) request("status"); }, close() { clearTimeout(timer); }};
}

function volumeHint(method, available) {
  if (method === "mixer") {
    return available?.mixer === false
      ? "Mixer indisponível. Reproduza áudio no aplicativo Spotify deste computador."
      : "Ajusta apenas o Spotify no mixer do Windows. Não exige conexão de conta.";
  }
  return available?.internal === false
    ? "Volume interno indisponível. Toque uma faixa no Spotify Premium deste PC e confira o vínculo em Conta Spotify."
    : "Requer internet, Spotify Premium, conta conectada e este computador confirmado como destino.";
}

function connectElgatoStreamDeckSocket(port, uuid, register, _info, actionInfo) {
  closeInspector?.();
  const saveStatus = document.querySelector("#save-status");
  const form = document.querySelector("#settings");
  form.onsubmit = (event) => event.preventDefault();

  const groups = new Map(["previous", "volume", "mute", "repeat"].map(
    (kind) => [kind, document.querySelector(`#${kind}-options`)],
  ));
  for (const group of groups.values()) {
    if (group) group.hidden = true;
  }

  let action;
  let socket;
  try {
    action = JSON.parse(actionInfo);
    if (!object(action) || !validId(action.context) || !validId(action.action)
        || !validId(uuid) || register !== "registerPropertyInspector"
        || !/^\d{1,5}$/.test(String(port)) || Number(port) < 1 || Number(port) > 65535) {
      throw new Error("Dados do inspector inválidos");
    }
    socket = new WebSocket("ws://127.0.0.1:" + Number(port) + "/");
  } catch {
    saveStatus.textContent = "Não foi possível abrir as configurações desta ação.";
    return;
  }
  saveStatus.textContent = "Aguardando as configurações do Taurilanzi.";
  const kind = action.action.startsWith(ACTION_PREFIX) ? action.action.slice(ACTION_PREFIX.length) : "";
  // O shim desta versão do Taurilanzi fixa Keypad mesmo nos dials.
  const windows = /^Win/i.test(navigator.userAgentData?.platform || navigator.platform || "");
  const dial = windows && kind !== "widekey" && (kind === "encoder" || action.payload?.controller === "Encoder"
    || (window.location && new URLSearchParams(window.location.search).get("controller") === "Encoder"));
  const encoder = dial ? encoderEditor(form, kind, sendToHost, scheduleSave) : null;
  const wide = kind === "widekey";
  const isPlaylist = !dial && kind === "playlist";
  const playlist = isPlaylist ? playlistEditor(sendToHost, () => { updateControls(true); scheduleSave(true); }) : null;
  const spotifyPanel = document.querySelector("#spotify-connection");
  const spotify = (dial || VISUAL_KINDS.has(kind)) && spotifyPanel ? spotifyConnection(spotifyPanel, sendToHost) : null;
  if (wide) {
    groups.set(kind, document.querySelector("#wide-options"));
    form.dataset.kind = "wide";
    document.querySelector("#behavior-title").textContent = windows ? "Player do Windows" : "Player MPRIS";
    const hint = document.querySelector("#wide-source-hint");
    if (windows && hint?.textContent) hint.textContent = hint.textContent.replace("via MPRIS", "do Windows");
  }
  const fields = dial ? [] : Object.entries(ACTION_FIELDS.get(kind) ?? {});
  const methodRow = document.querySelector("#volume-method-row");
  const windowsVolume = !dial && ["volumeup", "volumedown", "mute"].includes(kind)
    && windows;
  if (methodRow) methodRow.hidden = !windowsVolume;
  if (windowsVolume) {
    fields.push(["volumeMethod", {id: "#volume-method", initial: "internal", choices: ["internal", "mixer"]}]);
  }
  const visualGroup = document.querySelector("#visual-options");
  if (visualGroup) visualGroup.hidden = true;
  const visual = !dial && VISUAL_KINDS.has(kind) && visualGroup
    ? visualEditor(visualGroup, kind, sendToHost, scheduleSave, fields.length && !isPlaylist ? restoreBehavior : null,
        () => Number(document.querySelector("#volume-step")?.value),
        wide || isPlaylist ? () => {
          const selection = readDraft() ?? pending ?? confirmed;
          return Object.fromEntries(fields.map(([key]) => [key, selection?.[key]]));
        } : null) : null;
  const personalPanel = document.querySelector("#personal-panel");
  const personal = visual && personalPanel ? personalEditor(personalPanel, sendToHost, readDraft,
    applyPersonal, (asset) => visual.useImage(asset), () => visual.getLayer(),
    fields.length > 0) : null;
  const behavior = document.querySelector("#behavior-section");
  const restore = document.querySelector("#restore-behavior");
  if (behavior) behavior.hidden = isPlaylist || fields.length === 0;
  const restoreAnimation = wide ? document.querySelector("#wide-restore-animation") : null;
  if (wide) {
    restore.textContent = "Restaurar seleção e intervalo";
    document.querySelector("#wide-animation").hidden = false;
  }
  const managed = new Set(["schemaVersion", "revision", "debug", "debugLogging", ...fields.map(([name]) => name)]);
  if (encoder) managed.add("encoder");
  if (visual) {
    managed.add("visual");
    managed.add("themeLink");
  }
  const inputs = Object.fromEntries(fields.map(([name, definition]) => [name, document.querySelector(definition.id)]));
  for (const [name, definition] of fields) inputs[name].value = String(definition.initial);
  const group = groups.get(kind) ?? groups.get("volume");
  if (!isPlaylist && fields.length && group) group.hidden = false;
  const limitLabel = document.querySelector("#volume-limit-label");
  if (limitLabel) limitLabel.textContent = kind === "volumeup" ? "Volume máximo (%)" : "Volume mínimo (%)";

  let confirmed = null;
  let pending = null;
  let extensions = {};
  let incompatible = false;
  let saveTimer;
  let settingsTimer;
  let legacyRequest = 0;
  let awaitingLegacy;
  let lastLegacy;
  let themeLink;
  let volumeAvailable;

  function applies(definition) {
    if (definition.except) return inputs[definition.except[0]].value !== definition.except[1];
    return !definition.when || inputs[definition.when[0]].value === definition.when[1];
  }

  function updateControls(editable) {
    if (windowsVolume) {
      document.querySelector("#volume-method-hint").textContent = volumeHint(inputs.volumeMethod.value, volumeAvailable);
    }
    if (restore) restore.disabled = !editable;
    if (restoreAnimation) restoreAnimation.disabled = !editable;
    visual?.enable(editable);
    personal?.enable(editable && visual.compatible());
    playlist?.enable(editable);
    encoder?.enable(editable);
    for (const [name, definition] of fields) {
      const visible = applies(definition);
      inputs[name].disabled = !editable || !visible;
      if (definition.row) document.querySelector(definition.row).hidden = !visible;
    }
  }

  function restoreBehavior() {
    for (const [name, definition] of fields) {
      if (!isPlaylist || !definition.content) inputs[name].value = String(definition.initial);
    }
    updateControls(true);
  }

  function readDraft() {
    const draft = {debugLogging: (pending ?? confirmed)?.debugLogging ?? false};
    if (encoder) {
      draft.encoder = encoder.draft();
      return draft.encoder ? draft : null;
    }
    const appearance = visual?.draft();
    if (appearance === null) return null;
    if (appearance) draft.visual = appearance;
    if (themeLink) draft.themeLink = themeLink;
    for (const [name, definition] of fields) {
      const raw = inputs[name].value;
      const value = definition.order ? raw.split(",")
        : definition.selector || definition.content ? raw.trim() : definition.choices && !definition.numeric ? raw
          : (raw === "" ? NaN : Number(raw));
      if (!validOption(definition, value)) {
        if (applies(definition)) return null;
        draft[name] = (pending ?? confirmed)?.[name] ?? definition.initial;
      } else {
        draft[name] = definition.order ? LOOP_STATES.filter((state) => value.includes(state)) : value;
      }
    }
    return draft;
  }

  function showSettings(settings) {
    for (const [name] of fields) inputs[name].value = String(settings[name]);
    visual?.show(settings.visual);
    playlist?.show();
    encoder?.show(settings.encoder);
    themeLink = settings.themeLink;
    updateControls(true);
    visual?.refresh();
  }

  function applyPersonal(patch) {
    const draft = readDraft();
    if (!draft || !confirmed || incompatible) return;
    const next = mergePersonalSettings(draft, patch);
    showSettings(next);
    flush();
  }

  function sameValues(left, right) {
    return left !== null && right !== null && left.debugLogging === right.debugLogging
      && sameVisual(left.encoder, right.encoder)
      && sameVisual(left.visual, right.visual)
      && sameVisual(left.themeLink, right.themeLink)
      && fields.every(([name, definition]) => {
        const expected = left[name];
        const actual = right[name];
        return definition.order
          ? expected.length === actual.length && expected.every((item, index) => item === actual[index])
          : expected === actual;
      });
  }

  updateControls(false);

  function send(packet) {
    if (socket.readyState !== WebSocket.OPEN) return false;
    try {
      socket.send(JSON.stringify(packet));
      return true;
    } catch {
      return false;
    }
  }

  function sendToHost(event, payload) {
    return send({event, action: action.action, context: action.context, payload});
  }

  function disconnected() {
    spotify?.unavailable("Conexão com o plugin interrompida.");
    clearTimeout(saveTimer);
    clearTimeout(settingsTimer);
    updateControls(false);
    visual?.close();
    personal?.close();
    spotify?.close();
    const unsaved = pending !== null || (confirmed && !sameValues(readDraft(), confirmed));
    saveStatus.textContent = unsaved
      ? "Conexão encerrada com gravação pendente. Reabra e confira a configuração."
      : "Conexão encerrada. Reabra as configurações.";
  }

  function awaitSettings(saving) {
    clearTimeout(settingsTimer);
    settingsTimer = setTimeout(() => {
      awaitingLegacy = undefined;
      updateControls(false);
      visual?.close();
      personal?.close();
      spotify?.close();
      saveStatus.textContent = saving
        ? "Gravação sem confirmação. Reabra e confira a configuração."
        : "O Taurilanzi ainda não respondeu. Reabra as configurações.";
    }, RESPONSE_TIMEOUT);
  }

  function flush({closing = false, committed = false} = {}) {
    clearTimeout(saveTimer);
    if (awaitingLegacy || incompatible || !confirmed || (pending && !closing && !committed)) return;
    const latest = pending ?? confirmed;
    const draft = readDraft();
    if (draft === null) return;
    if (sameValues(draft, latest)) {
      if (!closing && !pending) saveStatus.textContent = "Configurações carregadas.";
      return;
    }
    if (latest.revision >= Number.MAX_SAFE_INTEGER) {
      updateControls(false);
      saveStatus.textContent = "O limite de revisões desta configuração foi atingido.";
      return;
    }
    pending = {...extensions, schemaVersion: latest.schemaVersion, ...draft, revision: latest.revision + 1};
    if (!sendToHost("setSettings", pending)) {
      disconnected();
      return;
    }
    if (!closing) {
      saveStatus.textContent = "Salvando…";
      if (sendToHost("getSettings", {})) awaitSettings(true);
      else disconnected();
    }
  }

  function scheduleSave(committed = false) {
    clearTimeout(saveTimer);
    visual?.refresh();
    if (readDraft() === null) {
      saveStatus.textContent = "Preencha as opções com valores dentro dos limites indicados.";
      return;
    }
    if (committed) {
      flush({committed: true});
    } else {
      saveTimer = setTimeout(flush, SAVE_DELAY);
      saveStatus.textContent = "Alteração pendente.";
    }
  }

  function receiveSettings(packet, localized = false) {
    const raw = packet.payload.settings;
    const next = encoder ? encoderSettings(raw, kind) : readSettings(raw, fields, Boolean(visual));
    if (next === null) {
      incompatible = true;
      clearTimeout(saveTimer);
      clearTimeout(settingsTimer);
      updateControls(false);
      visual?.close();
      personal?.close();
      spotify?.close();
      saveStatus.textContent = "Esta configuração pertence a uma versão incompatível do plugin.";
      return;
    }
    if (incompatible || next.revision < (awaitingLegacy?.revision ?? confirmed?.revision ?? 0)) return;

    const previousWrite = pending;
    if (previousWrite && next.revision < previousWrite.revision) return;
    const surface = wide ? "wide-preview" : inspectorSurface(packet);
    if (!localized && visual && ["square", "wide-preview"].includes(surface)
        && next.themeLink?.follow === true && (next.visual === undefined || next.visual?.schemaVersion === 1)) {
      if (lastLegacy && sameVisual(raw, lastLegacy.raw)) {
        applyLegacy(packet, lastLegacy.visual);
      } else if (!awaitingLegacy || !sameVisual(raw, awaitingLegacy.packet.payload.settings)) {
        awaitingLegacy = {packet, revision: next.revision, request: ++legacyRequest};
        const {request} = awaitingLegacy;
        if (!sendToHost("sendToPlugin", {command: "legacy-appearance", request,
          settings: {visual: next.visual, themeLink: next.themeLink}})) {
          disconnected();
          return;
        }
        awaitSettings(false);
        clearTimeout(saveTimer);
        updateControls(false);
      }
      return;
    }
    awaitingLegacy = undefined;
    extensions = Object.fromEntries(Object.entries(raw).filter(([name]) => !managed.has(name)));
    visual?.setSurface(surface);
    personal?.setSurface(surface);
    if (!previousWrite && confirmed && next.revision === confirmed.revision
        && sameValues(next, confirmed)) {
      clearTimeout(settingsTimer);
      updateControls(true);
      visual?.refresh();
      return;
    }
    if (previousWrite) {
      if (next.revision !== previousWrite.revision || raw.schemaVersion !== previousWrite.schemaVersion
          || !fields.every(([name, definition]) => validOption(definition, raw[name]))
          || !sameValues(next, previousWrite)) {
        clearTimeout(saveTimer);
        clearTimeout(settingsTimer);
        pending = null;
        confirmed = next;
        showSettings(next);
        saveStatus.textContent = "O host informou outra configuração. Confira antes de editar novamente.";
        return;
      }
    }

    clearTimeout(settingsTimer);
    const draft = readDraft();
    const unsentDraft = confirmed && !sameValues(draft, previousWrite ?? confirmed);
    confirmed = next;
    pending = null;
    updateControls(true);
    if (unsentDraft && !sameValues(draft, next)) {
      scheduleSave();
      return;
    }
    showSettings(next);
    saveStatus.textContent = previousWrite ? "Configuração salva pelo Taurilanzi." : "Configurações carregadas.";
  }

  function applyLegacy(packet, appearance) {
    const raw = packet.payload.settings;
    const settings = {...raw, themeLink: {...raw.themeLink, follow: false}};
    if (appearance !== null) settings.visual = appearance;
    receiveSettings({...packet, payload: {...packet.payload, settings}}, true);
  }

  function onHide() {
    flush({closing: true});
  }

  window.addEventListener("pagehide", onHide);
  closeInspector = () => {
    window.removeEventListener("pagehide", onHide);
    clearTimeout(saveTimer);
    clearTimeout(settingsTimer);
    visual?.close();
    personal?.close();
    spotify?.close();
    playlist?.close();
    encoder?.close();
    socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null;
    socket.close();
    closeInspector = undefined;
  };

  socket.onopen = () => {
    if (!send({event: register, uuid}) || !sendToHost("getSettings", {})) {
      disconnected();
      return;
    }
    spotify?.open();
    if (isPlaylist || dial) sendToHost("sendToPlugin", {command: "spotify-connection", operation: "status"});
    awaitSettings(false);
  };
  socket.onclose = socket.onerror = disconnected;
  socket.onmessage = ({data}) => {
    if (socket.readyState !== WebSocket.OPEN || typeof data !== "string" || data.length > 2 * 1024 * 1024) return;
    let packet;
    try {
      packet = JSON.parse(data);
    } catch {
      return;
    }
    if (!object(packet) || !object(packet.payload)
        || (Object.hasOwn(packet, "context") && packet.context !== action.context)
        || (Object.hasOwn(packet, "action") && packet.action !== action.action)) return;

    if (packet.event === "didReceiveSettings" && object(packet.payload.settings)) {
      receiveSettings(packet);
    } else if (packet.event === "sendToPropertyInspector" && packet.context === action.context) {
      const legacy = packet.payload.legacyAppearance;
      if (object(legacy) && awaitingLegacy && legacy.request === awaitingLegacy.request
          && (legacy.visual === null || (object(legacy.visual) && legacy.visual.schemaVersion === 1)) && !incompatible) {
        const original = awaitingLegacy.packet;
        lastLegacy = {raw: original.payload.settings, visual: legacy.visual};
        applyLegacy(original, legacy.visual);
      }
      visual?.receive(packet.payload);
      personal?.receive(packet.payload);
      spotify?.receive(packet.payload.spotifyConnection);
      if (windowsVolume && object(packet.payload.volumeAvailable)) {
        volumeAvailable = packet.payload.volumeAvailable;
        document.querySelector("#volume-method-hint").textContent = volumeHint(inputs.volumeMethod.value, volumeAvailable);
      }
      encoder?.receive(packet.payload);
      playlist?.connection(packet.payload.spotifyConnection);
      playlist?.receive(packet.payload.playlistResponse);
      playlist?.content(packet.payload.playlistContent);
      playlist?.execution(packet.payload.playlistExecution);
    }
  };

  if (restore) restore.onclick = () => {
    if (restore.disabled) return;
    if (wide) {
      for (const [name, definition] of fields) {
        if (name !== "wideAnimationMs") inputs[name].value = String(definition.initial);
      }
      updateControls(true);
    } else restoreBehavior();
    scheduleSave();
  };
  if (restoreAnimation) restoreAnimation.onclick = () => {
    if (restoreAnimation.disabled) return;
    inputs.wideAnimationMs.value = String(WIDE_FIELDS.wideAnimationMs.initial);
    scheduleSave();
  };
  for (const input of Object.values(inputs)) {
    input.oninput = () => {
      if (input.disabled) return;
      updateControls(true);
      scheduleSave(kind === "repeat");
    };
    input.onchange = () => {
      if (!input.disabled) { updateControls(true); scheduleSave(true); }
    };
  }
}
