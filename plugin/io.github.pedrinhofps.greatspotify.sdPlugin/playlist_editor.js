"use strict";

const PLAYLIST_URI = /^spotify:(playlist|album|track):[a-zA-Z0-9]{22}$/u;
const PLAYLIST_TRACK = /^spotify:track:[a-zA-Z0-9]{22}$/u;

function playlistEditor(send, changed) {
  const get = (name) => document.querySelector("#playlist-" + name);
  const base = get("content");
  const mine = get("mine");
  const mineStatus = get("mine-status");
  const retryMine = get("mine-retry");
  const discovered = new Map();
  const uri = get("uri");
  const status = get("status");
  const results = get("results");
  const search = get("search");
  const source = get("source");
  let generation;
  let sequence = 0;
  let timer;
  const pending = new Map();
  let mineLoaded = false;
  let connection;
  let offset = 0;
  let next = null;
  let selected = null;
  let editable = false;
  let resolving = "";

  base.hidden = false;
  for (const name of ["content", "by-link", "advanced"]) {
    const section = get(name);
    section.ontoggle = () => section.querySelector("summary")?.setAttribute("aria-expanded", String(section.open));
  }

  function option(key, label, disabled = false) {
    const item = document.createElement("option");
    item.value = String(key);
    item.textContent = label;
    item.disabled = disabled;
    return item;
  }

  function clearResults() {
    results.replaceChildren(option("", "Selecione um resultado"));
    results.value = "";
    get("select").disabled = true;
    get("next").disabled = get("prev").disabled = true;
  }

  function cancel(channel, remote = false) {
    clearTimeout(pending.get(channel)?.deadline);
    pending.delete(channel);
    if (remote) send("sendToPlugin", {command: "spotify-playlists", operation: "cancel", channel, request: ++sequence});
  }

  function awaitReply(channel, reading) {
    clearTimeout(reading.deadline);
    reading.deadline = setTimeout(() => {
      cancel(channel, true);
      reading.output.textContent = "O Spotify ainda não respondeu. Tente novamente.";
      if (channel === "mine") retryMine.hidden = false;
    }, 20000);
  }

  function request(operation, data, output = status) {
    const channel = {mine: "mine", browse: "catalog"}[operation] || "selection";
    cancel(channel);
    const request = ++sequence;
    const reading = {request, operation, output, ...data};
    pending.set(channel, reading);
    output.textContent = operation === "mine" ? "Carregando suas playlists…" : "Consultando…";
    if (send("sendToPlugin", {command: "spotify-playlists", operation, request, ...data})) {
      awaitReply(channel, reading);
    } else {
      cancel(channel);
      output.textContent = "Conexão com o plugin indisponível.";
      if (channel === "mine") retryMine.hidden = false;
    }
  }

  function clearMine() {
    discovered.clear();
    mine.replaceChildren(option("", "Selecione uma playlist"));
    mine.disabled = true;
    mineLoaded = false;
    retryMine.hidden = true;
  }

  function loadMine() {
    clearMine();
    mineLoaded = true;
    request("mine", {}, mineStatus);
  }

  function browse(page = 0, fresh = false) {
    clearResults();
    offset = page;
    const term = search.value.trim();
    if (!term && !["mine", "saved"].includes(source.value)) {
      cancel("catalog", true);
      status.textContent = "Digite um nome para pesquisar no catálogo.";
      return;
    }
    request("browse", {mode: source.value, term, offset, fresh});
  }

  function paintSelected() {
    mine.value = discovered.has(uri.value) ? uri.value : "";
    const match = PLAYLIST_URI.test(uri.value);
    const saved = selected?.uri === uri.value ? selected : null;
    const label = get("selected");
    label.textContent = match ? (saved?.name || uri.value) : "Nenhum conteúdo selecionado.";
    if (Number.isInteger(saved?.tracks)) label.textContent += " · " + saved.tracks + " músicas";
    if (Number.isInteger(saved?.total) && saved.total !== saved.tracks) label.textContent += " · " + saved.total + " itens";
    const link = get("link-out");
    link.hidden = !match;
    if (match) {
      const [, kind, id] = uri.value.split(":");
      link.href = "https://open.spotify.com/" + kind + "/" + id;
    } else link.removeAttribute("href");
  }

  function apply(item) {
    if (item?.uri !== uri.value) {
      status.textContent = "";
    }
    selected = item;
    uri.value = item?.uri ?? "";
    resolving = uri.value;
    paintSelected();
    changed();
  }

  function receive(response) {
    const entry = [...pending].find(([, reading]) => response?.request === reading.request
      && response.operation === reading.operation);
    if (!entry) return;
    const [channel, reading] = entry;
    const {operation, output} = reading;
    if (operation === "mine" && response.more === true) awaitReply(channel, reading);
    else cancel(channel);
    output.textContent = response.error || "";
    if (response.error) {
      if (operation === "mine") {
        retryMine.hidden = false;
        if (discovered.size) output.textContent += " As playlists carregadas continuam disponíveis.";
      }
      return;
    }
    if (operation === "mine") {
      for (const item of response.results ?? []) {
        if (!PLAYLIST_URI.test(item?.uri) || !item.uri.startsWith("spotify:playlist:") || discovered.has(item.uri)) continue;
        discovered.set(item.uri, item);
        mine.append(option(item.uri, item.name || item.uri));
      }
      mine.disabled = !editable || !discovered.size;
      mine.value = discovered.has(uri.value) ? uri.value : "";
      if (response.more === true) output.textContent = "Carregando suas playlists…";
      else if (!discovered.size) output.textContent = "O Spotify retornou uma lista vazia para esta conta.";
      else if (!connection?.scopes.includes("playlist-read-collaborative")) {
        output.textContent = "Atualize a autorização em Conta Spotify para incluir playlists colaborativas.";
      }
      return;
    }
    if (operation === "resolve") {
      const item = response.selected;
      if (!PLAYLIST_URI.test(item?.uri)) return;
      if (reading.select && editable) apply(item);
      else if (uri.value === item.uri) {
        selected = item;
        paintSelected();
      }
      output.textContent = response.notice || "";
    } else if (operation === "browse") {
      for (const item of response.results ?? []) {
        if (PLAYLIST_URI.test(item.uri)) results.append(option(item.uri, item.name || item.uri));
      }
      output.textContent = results.options.length <= 1 ? "Nenhum resultado nesta página." : "";
      next = Number.isSafeInteger(response.next) ? response.next : null;
      get("prev").disabled = offset === 0;
      get("next").disabled = next === null;
    }
  }

  search.oninput = () => {
    clearResults();
    cancel("catalog", true);
    clearTimeout(timer);
    timer = setTimeout(() => browse(), 350);
  };
  source.onchange = () => browse();
  get("refresh").onclick = () => browse(0, true);
  get("prev").onclick = () => browse(Math.max(0, offset - 10));
  get("next").onclick = () => { if (next !== null) browse(next); };
  results.onchange = () => { get("select").disabled = !editable || !PLAYLIST_URI.test(results.value); };
  get("select").onclick = () => request("resolve", {uri: results.value, select: true});
  get("use-link").onclick = () => request("resolve", {uri: get("link").value.trim(), select: true});
  get("clear").onclick = () => { cancel("selection", true); apply(null); };
  mine.onchange = () => {
    const item = discovered.get(mine.value);
    if (!editable || !item) return;
    cancel("selection", true);
    apply(item);
  };
  retryMine.onclick = loadMine;
  clearResults();
  clearMine();
  return {
    receive,
    switchMovement() {
      cancel("selection", true);
      get("link").value = status.textContent = get("execution").textContent = "";
      selected = null;
      resolving = "";
    },
    content(item) {
      if (item && item.uri === uri.value) { selected = item; paintSelected(); }
    },
    enable(ready) {
      editable = ready;
      mine.disabled = !ready || !discovered.size;
      get("use-link").disabled = get("clear").disabled = !ready;
      get("select").disabled = !ready || !PLAYLIST_URI.test(results.value);
      paintSelected();
    },
    show() {
      paintSelected();
      if (connection && (connection.busy || !connection.connected)) return;
      if (PLAYLIST_URI.test(uri.value) && resolving !== uri.value) {
        resolving = uri.value;
        request("resolve", {uri: uri.value, select: false});
      }
    },
    connection(state) {
      if (!state || !Array.isArray(state.scopes)) return;
      connection = state;
      if (state.generation !== generation) {
        generation = state.generation;
        resolving = "";
        selected = null;
        clearTimeout(timer);
        for (const channel of pending.keys()) cancel(channel);
        clearMine();
        clearResults();
        get("execution").textContent = "";
        paintSelected();
      }
      // O cofre pode ainda estar salvando ou renovando a sessão. A primeira
      // resposta pronta da mesma geração deve retomar a seleção e a listagem.
      if (state.busy) return;
      if (state.connected && editable && uri.value && !resolving) this.show();
      if (!state.connected) mineStatus.textContent = "Conecte a conta na seção Conta Spotify.";
      else if (!state.scopes.includes("playlist-read-private")) {
        mineStatus.textContent = "Atualize a autorização em Conta Spotify para carregar suas playlists.";
      } else if (!mineLoaded) {
        loadMine();
      }
    },
    execution(message) {
      if (typeof message === "string" && message.length <= 200) get("execution").textContent = message;
    },
    close() {
      clearTimeout(timer);
      for (const channel of pending.keys()) cancel(channel);
    },
  };
}
