"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const {createContext, runInContext} = require("node:vm");

const plugin = path.join(__dirname, "../plugin/io.github.pedrinhofps.greatspotify.sdPlugin");
const code = ["visual_editor.js", "personal_editor.js", "playlist_editor.js", "encoder_editor.js", "inspector.js"].map((name) => readFileSync(path.join(plugin, name), "utf8")).join("\n");
const markup = readFileSync(path.join(plugin, "inspector.html"), "utf8");
const square = {controller: "Keypad", width: 196, height: 196, coordinates: {column: 1, row: 0}};
const action = "io.github.pedrinhofps.greatspotify.next";
const target = "contexto-válido";
const settings = (debugLogging, revision) => ({schemaVersion: 1, debugLogging, revision});
const volumeSettings = (debugLogging, revision, volumeStep) =>
  ({schemaVersion: 2, debugLogging, revision, volumeStep, volumeLimit: 100});

function inspector(withVisual = false, withPersonal = false, withSpotify = false, withPlaylist = false, platform = "Linux") {
  const fields = {
    "#save-status": {textContent: ""},
    "#restore-behavior": {disabled: true},
    "#settings": {dataset: {}},
  };
  for (const id of ["#local-volume-status", "#previous-options", "#volume-options", "#mute-options", "#threshold-row", "#restore-row",
    "#previous-mode", "#restart-threshold", "#volume-step", "#volume-limit", "#volume-limit-label",
    "#restore-mode", "#restore-volume", "#repeat-options", "#repeat-order-row", "#repeat-order", "#repeat-mode"]) {
    fields[id] = {hidden: true, disabled: true, value: "", textContent: ""};
  }
  for (const [, id] of markup.matchAll(/id="((?:wide-|behavior-title)[^"]*)"/g)) {
    fields["#" + id] = {hidden: true, disabled: true, value: ""};
  }
  if (withVisual) {
    for (const [, id] of markup.matchAll(/id="(visual-[^"]+)"/g)) {
      const attributes = new Map();
      fields["#" + id] = {hidden: true, disabled: true, value: "", textContent: "", dataset: {},
        setAttribute: (key, value) => attributes.set(key, value), getAttribute: (key) => attributes.get(key),
        removeAttribute: (key) => attributes.delete(key), append(node) { (this.children ??= []).push(node); }, focus() {}, closest() { return null; }};
    }
  }
  function element() {
    const attributes = new Map();
    return {children: [], open: false, checked: false, value: "", append(...nodes) {
      this.children.push(...nodes);
      if (this.isSelect && !this.children.some((child) => child.value === this.value)) {
        this.value = nodes[0]?.value ?? "";
      }
    }, replaceChildren() { this.children = []; }, focus() {}, addEventListener() {}, hidden: false,
    querySelectorAll() { return this.children.flatMap((child) => child.children.filter((item) => item.checked)); },
    removeAttribute(key) { attributes.delete(key); }, setAttribute(key, value) { attributes.set(key, value); }};
  }
  if (withPersonal) {
    for (const [, id] of markup.matchAll(/id="(personal-[^"]+)"/g)) fields["#" + id] = element();
    for (const id of ["image-list", "copy-mode", "export-kind"]) fields["#personal-" + id].isSelect = true;
  }
  for (const [, id, contents] of markup.matchAll(/<select id="(visual-(?:mode|layer|preview-state|control-state|volume-mode)|personal-(?:copy-mode|export-kind))"[^>]*>([\s\S]*?)<\/select>/g)) {
    const field = fields["#" + id];
    if (!field) continue;
    field.options = Array.from(contents.matchAll(/<option([^>]*)>([^<]*)<\/option>/g), ([, attrs, textContent]) => {
      const option = fields["#" + attrs.match(/id="([^"]+)"/)?.[1]] ?? {};
      return Object.assign(option, {value: attrs.match(/value="([^"]*)"/)[1], textContent,
        hidden: /\bhidden\b/.test(attrs), disabled: /\bdisabled\b/.test(attrs)});
    });
    let selected = field.options[0];
    Object.defineProperty(field, "value", {
      get: () => selected?.value ?? "",
      set: (value) => { selected = field.options.find((option) => option.value === value); },
    });
    field.replaceChildren = (...options) => {
      field.options = options;
      if (!options.includes(selected)) selected = options[0];
    };
  }
  if (withSpotify) {
    for (const [, id] of markup.matchAll(/id="(spotify-[^"]+)"/g)) {
      fields["#" + id] = {...element(), disabled: true, setAttribute() {}};
    }
  }
  if (withPlaylist) {
    for (const [, id] of markup.matchAll(/id="(playlist-[^"]+)"/g)) {
      const node = element();
      node.querySelector = () => null;
      node.replaceChildren = (...children) => { node.children = children; };
      Object.defineProperty(node, "options", {get: () => node.children});
      Object.defineProperty(node, "selectedOptions", {get: () => node.children.filter((child) => child.value === node.value)});
      fields["#" + id] = node;
    }
  }
  const clipboard = [];
  const listeners = new Map();
  const timers = new Map();
  let time = 0;
  let nextId = 0;
  const sockets = [];
  let currentAction = action;

  class WebSocket {
    static OPEN = 1;

    constructor(url) {
      this.url = url;
      this.sent = [];
      this.readyState = 0;
      sockets.push(this);
    }

    open() {
      this.readyState = WebSocket.OPEN;
      this.onopen?.();
    }

    close() {
      this.readyState = 3;
      this.onclose?.();
    }

    send(text) {
      assert.equal(this.readyState, WebSocket.OPEN);
      this.sent.push(JSON.parse(text));
    }

    message(payload) {
      this.onmessage?.({data: typeof payload === "string" ? payload : JSON.stringify(payload)});
    }
  }

  const ctx = createContext({
    WebSocket,
    navigator: {platform, clipboard: {async writeText(value) { clipboard.push(value); }}},
    btoa: (value) => Buffer.from(value, "binary").toString("base64"),
    document: {querySelector: (selector) => fields[selector], createElement: element},
    window: {
      addEventListener: (name, handler) => listeners.set(name, handler),
      removeEventListener: (name, handler) => {
        if (listeners.get(name) === handler) listeners.delete(name);
      },
    },
    setTimeout: (handler, delay) => {
      const id = ++nextId;
      timers.set(id, {deadline: time + delay, handler});
      return id;
    },
    clearTimeout: (id) => timers.delete(id),
  });
  runInContext(code, ctx);

  return {
    get socket() { return sockets.at(-1); },
    clipboard,
    saveStatus: fields["#save-status"],
    field(id) { return fields[id]; },
    options(id) { return fields[id].options.map(({value}) => value); },
    option(id, value) {
      fields[id].value = String(value);
      fields[id].oninput?.();
    },
    choose(id, value) {
      fields[id].value = String(value);
      fields[id].onchange?.();
    },
    click(id) { fields[id].onclick?.(); },
    init(actionInfo = JSON.stringify({action, context: target}), port = "8234") {
      try { currentAction = JSON.parse(actionInfo).action; } catch {}
      ctx.connectElgatoStreamDeckSocket(port, "pi-id", "registerPropertyInspector", "{}", actionInfo);
    },
    tick(milliseconds) {
      const until = time + milliseconds;
      while (true) {
        const [next] = Array.from(timers).sort((a, b) => a[1].deadline - b[1].deadline);
        if (!next || next[1].deadline > until) break;
        const [id, {handler, deadline}] = next;
        time = deadline;
        timers.delete(id);
        handler();
      }
      time = until;
    },
    config(data, context = target, packetAction = currentAction, geometry = withVisual ? square : {}) {
      this.socket.message({
        event: "didReceiveSettings", action: packetAction, context, device: "dock", payload: {settings: data, ...geometry},
      });
    },
    writes() {
      return this.socket.sent.filter(({event}) => event === "setSettings").map(({payload}) => payload);
    },
    hide() { listeners.get("pagehide")?.(); },
  };
}

function online() {
  return openAction("volumeup").ui;
}

function openAction(kind, context = target, platform, account = false) {
  const ui = inspector(false, false, account, false, platform);
  const actionId = "io.github.pedrinhofps.greatspotify." + kind;
  ui.init(JSON.stringify({action: actionId, context}));
  ui.socket.open();
  return {ui, settings: (data) => ui.config(data, context, actionId)};
}

test("registra o inspector e pede settings antes de habilitar a edição", () => {
  const ui = online();
  assert.equal(ui.socket.url, "ws://127.0.0.1:8234/");
  assert.deepEqual(ui.socket.sent, [
    {event: "registerPropertyInspector", uuid: "pi-id"},
    {event: "getSettings", action: action.replace(".next", ".volumeup"), context: target, payload: {}},
  ]);
  assert.ok(ui.field("#volume-step").disabled);
  ui.config({});
  assert.ok(!ui.field("#volume-step").disabled);
  assert.match(ui.saveStatus.textContent, /carregadas/);
});

test("Próxima faixa pré-visualiza e confirma aparência por contexto sem perder campos avançados", () => {
  const ui = inspector(true);
  ui.init();
  ui.socket.open();
  const initial = {schemaVersion: 1, backgroundColor: "#247d83", symbol: {scale: 140, opacity: 65}};
  ui.config({...settings(true, 7), visual: initial});
  assert.equal(ui.field("#visual-options").hidden, false);
  assert.equal(ui.field("#visual-background").value, "#247d83");
  ui.option("#visual-mode", "gradient");
  ui.tick(100);
  const preview = ui.socket.sent.at(-1).payload;
  assert.equal(preview.command, "visual-preview");
  ui.socket.message({event: "sendToPropertyInspector", context: "outra", payload: {visualPreview: {
    request: preview.request, image: "data:image/png;base64,AA==",
  }}});
  assert.ok(ui.field("#visual-preview").hidden);
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {visualPreview: {
    request: preview.request, image: "data:image/png;base64,AA==",
  }}});
  assert.ok(!ui.field("#visual-preview").hidden);
  ui.tick(140);
  const [saved] = ui.writes();
  assert.equal(saved.debugLogging, true);
  assert.equal(saved.revision, 8);
  assert.equal(saved.visual.backgroundMode, "gradient");
  assert.deepEqual(saved.visual.symbol, initial.symbol);
  ui.config(saved);
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("Próxima faixa só salva referência de imagem validada na camada solicitada", async () => {
  const ui = inspector(true);
  ui.init();
  ui.socket.open();
  ui.config(settings(false, 0));
  const input = ui.field("#visual-file");
  input.files = [{size: 3, arrayBuffer: async () => Uint8Array.of(1, 2, 3).buffer}];
  ui.click("#visual-advanced");
  ui.choose("#visual-layer", "unsupported");
  await input.onchange();
  const request = ui.socket.sent.at(-1).payload;
  assert.equal(request.command, "visual-import");
  assert.equal(request.data, "AQID");
  ui.choose("#visual-layer", "symbol");
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {visualImport: {
    request: request.request, asset: "a".repeat(64),
  }}});
  ui.tick(240);
  const [write] = ui.writes();
  assert.equal(write.visual.unsupported.asset, "a".repeat(64));
  assert.equal(write.visual.symbol, undefined);
  assert.equal(ui.field("#visual-status").textContent, "Imagem importada.");
});

test("schema visual futuro não é sobrescrito ao editar comportamento", () => {
  const {ui} = openVisualControl("volumeup", {...settings(true, 0),
    visual: {schemaVersion: 99, campoFuturo: true}});
  assert.ok(ui.field("#visual-text").disabled);
  ui.option("#visual-text", "alteração não gravada");
  ui.tick(500);
  assert.deepEqual(ui.writes(), []);
  ui.option("#volume-step", 15);
  ui.tick(240);
  assert.deepEqual(ui.writes()[0].visual, {schemaVersion: 99, campoFuturo: true});
  assert.equal(ui.writes()[0].debugLogging, true);
});

test("seções sem modal, modo avançado e condições de fundo e texto", () => {
  assert.match(markup, /<details[^>]*\bopen>\s*<summary[^>]*>Fundo<\/summary>/);
  assert.match(markup, /<details[^>]*>\s*<summary[^>]*>Geometria e alinhamento<\/summary>/);
  assert.doesNotMatch(markup, /<dialog\b/);
  const ui = inspector(true);
  ui.init();
  ui.socket.open();
  ui.config(settings(false, 0));
  assert.ok(ui.field("#visual-symbol-x").disabled);
  assert.ok(ui.field("#visual-gradient-row").hidden);
  ui.click("#visual-advanced");
  assert.equal(ui.field("#visual-options").dataset.mode, "advanced");
  assert.ok(!ui.field("#visual-symbol-x").disabled);
  assert.ok(ui.field("#visual-angle").disabled);
  ui.option("#visual-mode", "gradient");
  assert.ok(!ui.field("#visual-angle").disabled);
  ui.option("#visual-angle", "125");
  ui.option("#visual-symbol-x", "-18");
  ui.option("#visual-background", "rgb(18, 35, 222)");
  assert.equal(ui.field("#visual-background-picker").value, "#1223de");
  ui.option("#visual-symbol-picker", "#bbedec");
  ui.field("#visual-text-visible").checked = false;
  ui.field("#visual-text-visible").oninput();
  assert.equal(ui.field("#visual-font-family").disabled, false);
  ui.tick(240);
  const [saved] = ui.writes();
  assert.deepEqual(saved.visual, {schemaVersion: 1, backgroundMode: "gradient", gradientAngle: 125,
    symbolX: -18, backgroundColor: "#1223de", symbolColor: "#bbedec", textVisible: false});
});

test("resets preservam extensões e comportamento e soltam apenas referências da instância", () => {
  const ui = inspector(true);
  const volume = action.replace("next", "volumeup");
  ui.init(JSON.stringify({action: volume, context: target}));
  ui.socket.open();
  const initial = {schemaVersion: 2, revision: 2, volumeStep: 13, volumeLimit: 85, extra: {opções: [1, 2]}, visual: {
    schemaVersion: 1, backgroundColor: "#123456", text: "Incrementar", future: {arr: [1, 2]},
    symbol: {asset: "c".repeat(64), keyFuture: false},
  }};
  ui.config(initial, target, volume);
  ui.click("#visual-reset-background");
  ui.tick(240);
  const [partial] = ui.writes();
  assert.equal(partial.visual.backgroundColor, undefined);
  assert.equal(partial.visual.text, "Incrementar");
  assert.equal(partial.visual.symbol.asset, "c".repeat(64));
  assert.equal(partial.volumeStep, 13);
  assert.deepEqual(partial.extra, initial.extra);
  ui.config(partial, target, volume);
  ui.click("#visual-reset-all");
  ui.tick(240);
  const [, restored] = ui.writes();
  assert.equal(restored.volumeLimit, 85);
  assert.deepEqual(restored.visual, {schemaVersion: 1, future: {arr: [1, 2]}, symbol: {keyFuture: false}});
  ui.config(restored, target, volume);
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("encoder mantém comportamento, sem aparência, e a origem ambígua ainda oferece prévia", () => {
  const ui = inspector(true);
  const volume = action.replace("next", "volumedown");
  ui.init(JSON.stringify({action: volume, context: target}));
  ui.socket.open();
  ui.config({schemaVersion: 2, volumeStep: 4}, target, volume, {...square, coordinates: {column: 2, row: 3}});
  assert.ok(ui.field("#visual-options").hidden);
  assert.ok(!ui.field("#volume-step").disabled);
  ui.tick(500);
  assert.ok(!ui.socket.sent.some(({payload}) => payload?.command === "visual-preview"));
  ui.init(JSON.stringify({action, context: "outra"}));
  ui.socket.open();
  ui.config(settings(false, 0), "outra", action, {...square, coordinates: {column: 0, row: 0}});
  ui.tick(100);
  const preview = ui.socket.sent.at(-1);
  assert.equal(preview.context, "outra");
  assert.ok(!ui.field("#visual-options").hidden);
  assert.equal(preview.payload.command, "visual-preview");
});

test("restauração explícita do comportamento preserva aparência e a ação completa restaura ambos", () => {
  const ui = inspector(true);
  const volume = action.replace("next", "volumeup");
  ui.init(JSON.stringify({action: volume, context: target}));
  ui.socket.open();
  const settingsV2 = {schemaVersion: 2, revision: 0, volumeStep: 22, volumeLimit: 50,
    visual: {schemaVersion: 1, radius: 34}};
  ui.config(settingsV2, target, volume);
  ui.click("#restore-behavior");
  ui.tick(240);
  const [behavior] = ui.writes();
  assert.equal(behavior.volumeStep, 10);
  assert.equal(behavior.volumeLimit, 100);
  assert.equal(behavior.visual.radius, 34);
  ui.config(behavior, target, volume);
  ui.click("#visual-advanced");
  ui.option("#volume-step", "30");
  ui.click("#visual-reset-action");
  ui.tick(240);
  const [, both] = ui.writes();
  assert.equal(both.volumeStep, 10);
  assert.deepEqual(both.visual, {schemaVersion: 1});
});

test("restaura referência retirada e descarta importação que chegou depois do reset da camada", async () => {
  const ui = inspector(true);
  ui.init();
  ui.socket.open();
  const asset = "d".repeat(64);
  ui.config({...settings(false, 0), visual: {schemaVersion: 1, background: {asset, opacity: 61}}});
  ui.click("#visual-remove");
  assert.equal(ui.field("#visual-remove").textContent, "Restaurar imagem retirada");
  ui.click("#visual-remove");
  ui.tick(240);
  assert.deepEqual(ui.writes(), []);
  const file = ui.field("#visual-file");
  file.files = [{size: 2, arrayBuffer: async () => Uint8Array.of(1, 2).buffer}];
  await file.onchange();
  const request = ui.socket.sent.at(-1).payload.request;
  ui.click("#visual-reset-images");
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {visualImport: {
    request, asset: "e".repeat(64),
  }}});
  ui.tick(240);
  assert.deepEqual(ui.writes()[0].visual, {schemaVersion: 1});
});

test("prévia fora de ordem é ignorada desde o início da próxima edição e ao mudar de inspector", () => {
  const ui = inspector(true);
  ui.init();
  const old = ui.socket;
  old.open();
  ui.config(settings(false, 0));
  ui.tick(100);
  const sendPreview = (socket, request, context = target) => socket.message({
    event: "sendToPropertyInspector", context, payload: {visualPreview: {
      request, image: "data:image/png;base64,AA==",
    }},
  });
  const first = old.sent.at(-1).payload.request;
  ui.option("#visual-radius", "39");
  sendPreview(old, first);
  assert.ok(ui.field("#visual-preview").hidden);
  ui.tick(100);
  const second = old.sent.at(-1).payload.request;
  sendPreview(old, first);
  assert.ok(ui.field("#visual-preview").hidden);
  sendPreview(old, second);
  assert.ok(!ui.field("#visual-preview").hidden);
  ui.init(JSON.stringify({action, context: "outro"}));
  ui.socket.open();
  sendPreview(old, second);
  assert.ok(ui.field("#visual-preview").hidden);
  ui.config(settings(false, 0), "outro");
  ui.option("#visual-background", "300,20,1");
  assert.equal(ui.field("#visual-background").getAttribute("aria-invalid"), "true");
  ui.tick(240);
  assert.deepEqual(ui.writes(), []);
});

test("agrupa alterações, migra v0 ao gravar e confirma v1 apenas após retorno do host", () => {
  const ui = online();
  ui.config({debug: true, desconhecido: "dado de teste"});
  ui.option("#volume-step", 15);
  ui.tick(100);
  ui.option("#volume-step", 10);
  ui.tick(100);
  ui.option("#volume-step", 15);
  ui.tick(239);
  assert.deepEqual(ui.writes(), []);
  ui.tick(1);
  assert.deepEqual(ui.writes(), [{...volumeSettings(true, 1, 15), desconhecido: "dado de teste"}]);
  assert.equal(ui.socket.sent.at(-1).event, "getSettings");
  assert.match(ui.saveStatus.textContent, /Salvando/);
  ui.config({debug: true});
  assert.equal(ui.field("#volume-step").value, "15");
  ui.config(volumeSettings(true, 1, 15));
  ui.config(volumeSettings(true, 1, 15));
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
  ui.tick(2600);
  assert.equal(ui.writes().length, 1);
});

test("reverter o rascunho durante o debounce não grava", () => {
  const ui = online();
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.option("#volume-step", 10);
  ui.tick(240);
  assert.deepEqual(ui.writes(), []);
  assert.match(ui.saveStatus.textContent, /carregadas/);
});

test("mantém o rascunho local quando uma revisão anterior chega atrasada", () => {
  const ui = online();
  ui.config(settings(false, 8));
  ui.option("#volume-step", 15);
  ui.tick(240);
  ui.option("#volume-step", 10);
  ui.tick(240);
  ui.config(settings(false, 8));
  assert.deepEqual(ui.writes(), [volumeSettings(false, 9, 15)]);
  ui.config(volumeSettings(false, 9, 15));
  ui.tick(240);
  assert.deepEqual(ui.writes(), [volumeSettings(false, 9, 15), volumeSettings(false, 10, 10)]);
  ui.config(volumeSettings(false, 10, 10));
  ui.config(volumeSettings(false, 9, 15));
  assert.equal(ui.field("#volume-step").value, "10");
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("preserva settings desconhecidos e desabilita gravação", () => {
  const ui = online();
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.config({schemaVersion: 9, superDebug: true});
  ui.tick(300);
  ui.hide();
  assert.ok(ui.field("#volume-step").disabled);
  assert.deepEqual(ui.writes(), []);
  assert.match(ui.saveStatus.textContent, /versão incompatível/);
});

test("ignora eventos malformados, ações diferentes e outros contextos", () => {
  const ui = online();
  ui.socket.message("{");
  ui.socket.message({event: "didReceiveSettings"});
  ui.config([], target);
  ui.config(volumeSettings(true, 5, 10), "outro contexto");
  ui.config(volumeSettings(true, 6, 10), target, "outro.plugin");
  assert.ok(ui.field("#volume-step").disabled);
  ui.config(settings(false, 1));
  assert.ok(!ui.field("#volume-step").disabled);
  assert.equal(ui.field("#volume-step").value, "10");
});

test("escreve ao fechar a página durante o debounce", () => {
  const ui = online();
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.hide();
  assert.deepEqual(ui.writes(), [volumeSettings(false, 2, 15)]);
  ui.tick(250);
  assert.equal(ui.writes().length, 1);
});

test("se já há uma escrita pendente, envia a última alteração ao fechar a página", () => {
  const ui = online();
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.tick(240);
  ui.option("#volume-step", 10);
  ui.hide();
  assert.deepEqual(ui.writes(), [volumeSettings(false, 2, 15), volumeSettings(false, 3, 10)]);
});

test("perda de conexão cancela debounce e avisa alteração não gravada", () => {
  const ui = online();
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.socket.close();
  ui.tick(3000);
  assert.ok(ui.field("#volume-step").disabled);
  assert.deepEqual(ui.writes(), []);
  assert.match(ui.saveStatus.textContent, /Conexão encerrada com gravação pendente/);
});

test("diferencia silêncio do host de confirmação da gravação", () => {
  const ui = online();
  ui.tick(2500);
  assert.match(ui.saveStatus.textContent, /ainda não respondeu/);
  ui.config(settings(false, 1));
  ui.option("#volume-step", 15);
  ui.tick(240 + 2500);
  assert.ok(ui.field("#volume-step").disabled);
  assert.match(ui.saveStatus.textContent, /Gravação sem confirmação/);
  assert.deepEqual(ui.writes(), [volumeSettings(false, 2, 15)]);
});

test("as 11 ações usam o inspector sem seção Diagnóstico, depuração, tema ou presets", () => {
  const manifest = JSON.parse(readFileSync(path.join(plugin, "manifest.json"), "utf8"));
  assert.equal(manifest.Actions.length, 11);
  for (const entry of manifest.Actions) {
    assert.equal(entry.PropertyInspectorPath ?? manifest.PropertyInspectorPath, "inspector.html");
  }
  assert.doesNotMatch(markup, /Diagnóstico|Logs de depuração|Tema global|Presets de aparência|id="(?:debug|diagnose)"/i);
});

test("reabrir configurações relê o que o host simulou ter persistido", () => {
  const ui = online();
  ui.config({debug: true});
  ui.option("#volume-step", 15);
  ui.tick(240);
  const stored = JSON.parse(JSON.stringify(ui.writes().at(-1)));
  ui.config(stored);
  const previousSocket = ui.socket;
  ui.init();
  assert.equal(previousSocket.readyState, 3);
  ui.socket.open();
  ui.config(stored);
  assert.equal(ui.field("#volume-step").value, "15");
  assert.deepEqual(ui.writes(), []);
});

test("migra volume v1 para v2 mantendo o passo e o limite independentes por contexto", () => {
  const raise = openAction("volumeup", "direita");
  const lower = openAction("volumedown", "esquerda");
  raise.settings(settings(false, 7));
  lower.settings(settings(true, 3));
  assert.equal(raise.ui.field("#volume-limit").value, "100");
  assert.equal(lower.ui.field("#volume-limit").value, "0");
  assert.equal(raise.ui.field("#volume-options").hidden, false);
  assert.equal(raise.ui.field("#previous-options").hidden, true);
  raise.ui.tick(240);
  assert.deepEqual(raise.ui.writes(), []);
  raise.ui.option("#volume-step", 17);
  raise.ui.option("#volume-limit", 80);
  lower.ui.option("#volume-step", 4);
  raise.ui.tick(240);
  lower.ui.tick(240);
  assert.deepEqual(raise.ui.writes(), [{
    schemaVersion: 2, revision: 8, debugLogging: false, volumeStep: 17, volumeLimit: 80,
  }]);
  assert.deepEqual(lower.ui.writes(), [{
    schemaVersion: 2, revision: 4, debugLogging: true, volumeStep: 4, volumeLimit: 0,
  }]);
  raise.settings(raise.ui.writes()[0]);
  lower.settings(lower.ui.writes()[0]);
  assert.match(raise.ui.saveStatus.textContent, /salva pelo Taurilanzi/);
  assert.match(lower.ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("salva modo de anterior e limiar juntos e exige valores válidos", () => {
  const {ui, settings: receive} = openAction("previous");
  receive({debug: true});
  assert.equal(ui.field("#threshold-row").hidden, true);
  ui.option("#previous-mode", "threshold");
  assert.equal(ui.field("#threshold-row").hidden, false);
  assert.equal(ui.field("#restart-threshold").disabled, false);
  ui.option("#restart-threshold", 3601);
  ui.tick(500);
  ui.hide();
  assert.equal(ui.writes().length, 0);
  assert.match(ui.saveStatus.textContent, /limites/);
  ui.option("#restart-threshold", 0);
  ui.tick(240);
  assert.deepEqual(ui.writes(), [{
    schemaVersion: 2, revision: 1, debugLogging: true, previousMode: "threshold", restartThresholdSeconds: 0,
  }]);
  receive(ui.writes()[0]);
  ui.option("#previous-mode", "restart");
  assert.equal(ui.field("#threshold-row").hidden, true);
  ui.tick(240);
  assert.equal(ui.writes().at(-1).previousMode, "restart");
  assert.equal(ui.writes().at(-1).restartThresholdSeconds, 0);
});

test("mute oferece memória e volume fixo com validação de 1 a 100%", () => {
  const {ui, settings: receive} = openAction("mute");
  receive({});
  assert.equal(ui.field("#restore-mode").value, "memory");
  assert.equal(ui.field("#restore-row").hidden, true);
  ui.option("#restore-mode", "fixed");
  ui.option("#restore-volume", 0);
  ui.tick(240);
  assert.equal(ui.writes().length, 0);
  ui.option("#restore-volume", 100);
  ui.tick(240);
  assert.deepEqual(ui.writes(), [{
    schemaVersion: 2, revision: 1, debugLogging: false, restoreMode: "fixed", restoreVolume: 100,
  }]);
});

test("mantém o rascunho de volume enquanto espera o eco da revisão anterior", () => {
  const {ui, settings: receive} = openAction("volumeup");
  receive({schemaVersion: 2, revision: 10, debugLogging: false, volumeStep: 10, volumeLimit: 100});
  ui.option("#volume-step", 30);
  ui.tick(240);
  ui.option("#volume-limit", 65);
  receive(ui.writes()[0]);
  ui.tick(240);
  assert.deepEqual(ui.writes(), [
    {schemaVersion: 2, revision: 11, debugLogging: false, volumeStep: 30, volumeLimit: 100},
    {schemaVersion: 2, revision: 12, debugLogging: false, volumeStep: 30, volumeLimit: 65},
  ]);
  receive({...ui.writes()[1], volumeLimit: 70});
  assert.match(ui.saveStatus.textContent, /outra configuração/);
  assert.equal(ui.field("#volume-limit").value, "70");
});

test("grava a edição confirmada antes de Concluir mesmo com eco anterior pendente", () => {
  const {ui, settings: receive} = openAction("volumeup");
  receive({schemaVersion: 2, revision: 4, debugLogging: false, volumeStep: 3, volumeLimit: 80, extra: true});
  ui.option("#volume-step", 7);
  ui.choose("#volume-step", 7);
  ui.option("#volume-step", 9);
  ui.choose("#volume-step", 8);
  assert.deepEqual(ui.writes().map(({volumeStep, volumeLimit, revision, extra}) =>
    [volumeStep, volumeLimit, revision, extra]), [[7, 80, 5, true], [8, 80, 6, true]]);
  receive(ui.writes()[0]);
  assert.equal(ui.field("#volume-step").value, "8");
  ui.hide();
  ui.tick(240);
  assert.equal(ui.writes().length, 2);
});

test("editar Aumentar não altera Diminuir em outro contexto do host simulado", () => {
  const up = openAction("volumeup", "aumentar-isolado");
  const down = openAction("volumedown", "diminuir-isolado");
  const initial = (volumeStep, volumeLimit) => ({
    schemaVersion: 2, revision: 1, debugLogging: false, volumeStep, volumeLimit,
  });
  const saved = new Map([["aumentar-isolado", initial(3, 80)], ["diminuir-isolado", initial(5, 10)]]);
  up.settings(saved.get("aumentar-isolado"));
  down.settings(saved.get("diminuir-isolado"));
  up.ui.option("#volume-step", 8);
  up.ui.tick(240);
  const edits = up.ui.socket.sent.filter(({event}) => event === "setSettings");
  assert.equal(edits.length, 1);
  const [edit] = edits;
  assert.equal(edit.context, "aumentar-isolado");
  saved.set(edit.context, edit.payload);
  up.settings(edit.payload);
  down.ui.config(edit.payload, edit.context, "io.github.pedrinhofps.greatspotify.volumeup");
  down.ui.hide();
  assert.deepEqual(down.ui.writes(), []);
  assert.equal(down.ui.field("#volume-step").value, "5");
  const reopened = openAction("volumedown", "diminuir-isolado");
  reopened.settings(saved.get("diminuir-isolado"));
  assert.equal(reopened.ui.field("#volume-step").value, "5");
  assert.equal(reopened.ui.field("#volume-limit").value, "10");
});

test("bloqueia edição e escrita quando um contexto de volume recebe schema futuro", () => {
  const {ui, settings: receive} = openAction("volumedown");
  receive(settings(true, 2));
  ui.option("#volume-step", 1);
  receive({schemaVersion: 3, revision: 3, volumeStep: 88, outro: {teste: true}});
  ui.tick(300);
  ui.hide();
  assert.ok(ui.field("#volume-step").disabled);
  assert.equal(ui.writes().length, 0);
  assert.match(ui.saveStatus.textContent, /incompatível/);
});

test("um eco v1 pelo host não confirma a gravação de uma ação com opções v2", () => {
  const {ui, settings: receive} = openAction("volumeup");
  receive(settings(false, 0));
  ui.option("#volume-step", 15);
  ui.tick(240);
  assert.equal(ui.writes().at(-1).schemaVersion, 2);
  receive(settings(true, 1));
  assert.match(ui.saveStatus.textContent, /outra configuração/);
});

test("migra repetição v1 e confirma o autosave pela ordem e a revisão do eco", () => {
  const {ui, settings: receive} = openAction("repeat", "tecla");
  receive(settings(true, 8));
  assert.equal(ui.field("#repeat-options").hidden, false);
  assert.equal(ui.field("#repeat-order").value, "None,Playlist,Track");
  ui.tick(300);
  assert.deepEqual(ui.writes(), []);
  ui.option("#repeat-order", "None,Track");
  assert.deepEqual(ui.writes(), [{
    schemaVersion: 2, revision: 9, debugLogging: true, repeatMode: "cycle", repeatOrder: ["None", "Track"],
  }]);
  assert.match(ui.saveStatus.textContent, /Salvando/);
  receive(ui.writes()[0]);
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("Repetição envia duas mudanças sem espera e descarta o eco da primeira", () => {
  const {ui, settings: receive} = openAction("repeat");
  receive({schemaVersion: 2, revision: 5, repeatMode: "cycle", repeatOrder: ["None", "Playlist", "Track"]});
  ui.choose("#repeat-order", "Playlist,Track");
  ui.choose("#repeat-order", "None,Playlist");
  const [first, last] = ui.writes();
  assert.deepEqual([first.revision, last.revision], [6, 7]);
  assert.deepEqual(last.repeatOrder, ["None", "Playlist"]);
  receive(first);
  assert.equal(ui.field("#repeat-order").value, "None,Playlist");
  receive(last);
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("recusa ordem de repetição duplicada, vazia, desconhecida ou com um único estado", () => {
  const {ui, settings: receive} = openAction("repeat");
  receive({schemaVersion: 2, repeatOrder: ["None", "None"]});
  assert.equal(ui.field("#repeat-order").value, "None,Playlist,Track");
  for (const value of ["", "None", "None,None", "Off,Track", "None,Playlist,Track,None"]) {
    ui.option("#repeat-order", value);
    ui.tick(300);
    ui.hide();
    assert.deepEqual(ui.writes(), []);
    assert.match(ui.saveStatus.textContent, /limites/);
  }
  ui.option("#repeat-order", "Playlist,Track");
  ui.tick(240);
  assert.deepEqual(ui.writes()[0].repeatOrder, ["Playlist", "Track"]);
});

test("modos exclusivos preservam a ordem anterior e configurações ficam por contexto", () => {
  const all = openAction("repeat", "pressionar");
  const one = openAction("repeat", "soltar");
  all.settings({schemaVersion: 2, repeatMode: "cycle", repeatOrder: ["None", "Track"]});
  one.settings({debug: true});
  all.ui.option("#repeat-mode", "all");
  assert.ok(all.ui.field("#repeat-order-row").hidden);
  assert.ok(all.ui.field("#repeat-order").disabled);
  one.ui.option("#repeat-mode", "one");
  all.ui.tick(240);
  one.ui.tick(240);
  assert.equal(all.ui.writes()[0].repeatMode, "all");
  assert.deepEqual(all.ui.writes()[0].repeatOrder, ["None", "Track"]);
  assert.equal(one.ui.writes()[0].repeatMode, "one");
  assert.deepEqual(one.ui.writes()[0].repeatOrder, ["None", "Playlist", "Track"]);
  all.settings(all.ui.writes()[0]);
  all.ui.option("#repeat-mode", "cycle");
  assert.equal(all.ui.field("#repeat-order").value, "None,Track");
});

test("discordância na ordem de um eco v2 nunca confirma a gravação de repetição", () => {
  const {ui, settings: receive} = openAction("repeat");
  receive({schemaVersion: 2, repeatOrder: ["None", "Track", "Playlist"]});
  ui.option("#repeat-order", "None,Track");
  ui.tick(240);
  receive({...ui.writes()[0], repeatOrder: ["Track", "Playlist"]});
  assert.match(ui.saveStatus.textContent, /outra configuração/);
  assert.equal(ui.field("#repeat-order").value, "Playlist,Track");
});

test("versão futura desativa opções da repetição e impede a gravação", () => {
  const {ui, settings: receive} = openAction("repeat");
  receive({});
  ui.option("#repeat-order", "None,Track");
  receive({schemaVersion: 3, repeatOrder: ["Automatic"]});
  assert.ok(ui.field("#repeat-order").disabled);
  assert.ok(ui.field("#repeat-mode").disabled);
  ui.tick(240);
  ui.hide();
  assert.equal(ui.writes().length, 1);
  assert.deepEqual(ui.writes()[0].repeatOrder, ["None", "Track"]);
});

test("aleatório preserva seu comportamento sem oferecer campos das outras ações", () => {
  const {ui, settings: receive} = openAction("shuffle");
  receive({schemaVersion: 1, revision: 2, debugLogging: true});
  assert.ok(ui.field("#repeat-options").hidden);
  assert.ok(ui.field("#volume-options").hidden);
  assert.deepEqual(ui.writes(), []);
});

test("eco com ordem inválida não confirma a ordem padrão enviada", () => {
  const {ui, settings: receive} = openAction("repeat");
  receive({});
  ui.option("#repeat-order", "None,Track");
  ui.tick(240);
  receive({...ui.writes()[0], repeatOrder: []});
  assert.match(ui.saveStatus.textContent, /outra configuração/);
  assert.equal(ui.field("#repeat-order").value, "None,Playlist,Track");
});

test("Play/Pause preserva estilos inativos e opções dinâmicas ao editar os fundos disponíveis", () => {
  const ui = inspector(true);
  const play = action.replace(".next", ".playpause");
  ui.init(JSON.stringify({action: play, context: target}));
  ui.socket.open();
  const asset = "a".repeat(64);
  ui.config({...settings(true, 4), extensao: "preservada", visual: {
    schemaVersion: 1, background: {asset, scale: 135}, gradientColor: "#205080",
    backgroundColor: "#183150", pauseDarken: 65, coverCrop: false, showArtist: true,
    showProgress: true, text: "Texto independente", pluginExt: 8,
  }}, target, play);
  assert.equal(ui.field("#visual-mode").value, "solid"); // Camada de fundo legada da 3B.
  for (const mode of ["cover", "gradient", "image", "solid", "cover"]) {
    ui.option("#visual-mode", mode);
    ui.tick(240);
    const saved = ui.writes().at(-1);
    assert.equal(saved.visual.backgroundMode, mode);
    assert.equal(saved.visual.backgroundUsesMode, true);
    assert.deepEqual(saved.visual.background, {asset, scale: 135});
    assert.equal(saved.visual.gradientColor, "#205080");
    assert.equal(saved.visual.backgroundColor, "#183150");
    assert.equal(saved.visual.pauseDarken, 65);
    assert.equal(saved.visual.coverCrop, false);
    assert.equal(saved.visual.text, "Texto independente");
    assert.equal(saved.visual.showArtist, true);
    assert.equal(saved.visual.showProgress, true);
    assert.equal(saved.visual.pluginExt, 8);
    assert.equal(saved.extensao, "preservada");
    assert.equal(saved.debugLogging, true);
    assert.equal(ui.field("#visual-cover-section").hidden, mode !== "cover");
    assert.equal(ui.field("#visual-pause-darken").disabled, mode !== "cover");
    assert.equal(ui.options("#visual-layer").includes("background"), mode === "image");
    assert.equal(ui.field("#visual-show-progress").disabled, false);
    assert.equal(ui.field("#visual-show-artist").disabled, false);
    ui.config(saved, target, play);
  }
  ui.click("#visual-reset-cover");
  ui.tick(240);
  const restored = ui.writes().at(-1);
  assert.equal(restored.visual.pauseDarken, undefined);
  assert.equal(restored.visual.coverCrop, undefined);
  assert.equal(restored.visual.showProgress, true);
  assert.equal(restored.visual.background.asset, asset);
});

test("prévia Play/Pause simulada ignora resposta desatualizada e não altera o player ou autosave", () => {
  const ui = inspector(true);
  const play = action.replace(".next", ".playpause");
  ui.init(JSON.stringify({action: play, context: target}));
  ui.socket.open();
  ui.config(settings(false, 0), target, play);
  assert.equal(ui.field("#visual-mode").value, "cover");
  ui.choose("#visual-preview-state", "playing");
  ui.tick(100);
  const playing = ui.socket.sent.at(-1).payload;
  ui.choose("#visual-preview-state", "paused");
  ui.tick(100);
  const paused = ui.socket.sent.at(-1).payload;
  assert.equal(playing.state, "playing");
  assert.equal(paused.state, "paused");
  assert.equal(paused.command, "visual-preview");
  const deliver = (request, context) => ui.socket.message({event: "sendToPropertyInspector", context, payload: {
    visualPreview: {request, state: "Pausado", image: "data:image/png;base64,AA=="},
  }});
  deliver(playing.request, target);
  deliver(paused.request, "outro");
  assert.equal(ui.field("#visual-preview").hidden, true);
  deliver(paused.request, target);
  assert.equal(ui.field("#visual-preview").hidden, false);
  ui.choose("#visual-preview-state", "empty");
  ui.tick(240);
  assert.equal(ui.socket.sent.at(-1).payload.state, "empty");
  assert.deepEqual(ui.writes(), []);
  assert.ok(ui.socket.sent.every(({event, payload}) => event !== "sendToPlugin" || payload.command === "visual-preview"));
});

test("Play/Pause bloqueia aparência e a prévia no encoder", () => {
  const ui = inspector(true);
  const play = action.replace(".next", ".playpause");
  ui.init(JSON.stringify({action: play, context: target}));
  ui.socket.open();
  ui.config(settings(false, 0), target, play,
    {...square, coordinates: {column: 2, row: 3}});
  ui.tick(240);
  assert.equal(ui.field("#visual-options").hidden, true);
  assert.equal(ui.field("#visual-show-progress").disabled, true);
  assert.match(ui.field("#visual-surface-note").textContent, /não tem LCD/);
  assert.ok(!ui.socket.sent.some(({payload}) => payload?.command === "visual-preview"));
});

test("Play/Pause permite ajustar a capa Spotify na prévia Atual e conserva o escurecimento", () => {
  const play = action.replace(".next", ".playpause");
  const ui = inspector(true);
  ui.init(JSON.stringify({action: play, context: target}));
  ui.socket.open();
  ui.config({...settings(false, 0), visual: {schemaVersion: 1, pauseDarken: 73}}, target, play);
  ui.tick(140);
  const deliver = (intactArtwork) => {
    const request = ui.socket.sent.at(-1).payload.request;
    ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {visualPreview: {
      request, intactArtwork, state: "Pausado", image: "data:image/png;base64,AA==",
    }}});
  };
  deliver(true);
  assert.doesNotMatch(ui.field("#visual-preview-status").textContent, /Capa preservada/);
  assert.equal(ui.field("#visual-cover-crop").disabled, false);
  assert.equal(ui.field("#visual-pause-darken").disabled, false);
  assert.equal(ui.field("#visual-pause-darken").value, "73");
  ui.choose("#visual-preview-state", "paused");
  ui.tick(140);
  deliver(false);
  assert.equal(ui.field("#visual-pause-darken").disabled, false);
  assert.equal(ui.field("#visual-pause-darken").value, "73");
  assert.deepEqual(ui.writes(), []);
});

function openVisualControl(kind, data, context = target, geometry = square) {
  const ui = inspector(true);
  const id = action.replace(".next", "." + kind);
  ui.init(JSON.stringify({action: id, context}));
  ui.socket.open();
  ui.config(data, context, id, geometry);
  return {ui, echo: (next) => ui.config(next, context, id, geometry)};
}

function visualCheck(ui, selector, value) {
  ui.field(selector).checked = value;
  ui.field(selector).oninput();
}

test("volume em dois contextos salva modos, barra e duração e usa o passo de comportamento na prévia", () => {
  const up = openVisualControl("volumeup", {schemaVersion: 2, revision: 4, volumeStep: 13,
    volumeLimit: 80, visual: {schemaVersion: 1, controls: {thirdParty: true}}}, "volume+");
  const down = openVisualControl("volumedown", {schemaVersion: 2, revision: 4, volumeStep: 4, volumeLimit: 20}, "volume-");
  up.ui.option("#visual-volume-mode", "pressed");
  up.ui.option("#visual-volume-display-ms", 850);
  visualCheck(up.ui, "#visual-show-bar", true);
  visualCheck(up.ui, "#visual-show-step", true);
  up.ui.click("#visual-advanced");
  up.ui.option("#visual-bar-color", "rgb(90, 170, 245)");
  up.ui.option("#visual-bar-width", 10);
  down.ui.option("#visual-volume-mode", "always");
  for (const {ui} of [up, down]) ui.tick(240);
  const [upSaved] = up.ui.writes();
  const [downSaved] = down.ui.writes();
  assert.deepEqual(upSaved.visual.controls, {thirdParty: true, volumeMode: "pressed",
    volumeMs: 850, showBar: true, showStep: true, barColor: "#5aaaf5", barWidth: 10});
  assert.equal(upSaved.volumeLimit, 80);
  assert.equal(downSaved.volumeStep, 4);
  assert.equal(downSaved.volumeLimit, 20);
  assert.deepEqual(downSaved.visual.controls, {volumeMode: "always"});
  const preview = up.ui.socket.sent.find(({payload}) => payload?.command === "visual-preview");
  assert.equal(preview.payload.volumeStep, 13);
  assert.equal(preview.payload.visual.controls.thirdParty, undefined);
  up.echo(upSaved);
  up.ui.click("#visual-reset-volume-display");
  up.ui.tick(240);
  assert.deepEqual(up.ui.writes().at(-1).visual.controls, {thirdParty: true});
  assert.equal(up.ui.writes().at(-1).volumeStep, 13);
});

test("repetição conserva configurações dos três estados e descarta resposta da prévia anterior", () => {
  const {ui, echo} = openVisualControl("repeat", {schemaVersion: 2, repeatMode: "all",
    repeatOrder: ["Track", "None"], visual: {schemaVersion: 1, controls: {
      off: {color: "#ca7340", future: "preservado"},
      on: {opacity: 80},
    }, stateOn: {asset: "a".repeat(64)}}});
  ui.choose("#visual-control-state", "off");
  visualCheck(ui, "#visual-control-show-text", true);
  ui.option("#visual-control-text", "Sem repetição");
  ui.tick(100);
  const off = ui.socket.sent.at(-1).payload;
  ui.choose("#visual-control-state", "one");
  ui.option("#visual-control-color", "#11ee99");
  ui.option("#visual-control-text", "Uma só");
  ui.tick(100);
  const one = ui.socket.sent.at(-1).payload;
  assert.equal(off.state, "off");
  assert.equal(one.state, "one");
  for (const request of [off.request, one.request]) {
    ui.socket.message({event: "sendToPropertyInspector", context: target,
      payload: {visualPreview: {request, image: "data:image/png;base64,AA=="}}});
    assert.equal(ui.field("#visual-preview").hidden, request === off.request);
  }
  ui.tick(140);
  const saved = ui.writes().at(-1);
  assert.equal(saved.repeatMode, "all");
  assert.deepEqual(saved.repeatOrder, ["None", "Track"]);
  assert.deepEqual(saved.visual.controls.one, {color: "#11ee99", text: "Uma só"});
  assert.equal(saved.visual.controls.off.future, "preservado");
  assert.equal(saved.visual.stateOn.asset, "a".repeat(64));
  echo(saved);
  ui.click("#visual-reset-control-state");
  ui.tick(240);
  const reset = ui.writes().at(-1);
  assert.equal(reset.visual.controls.one, undefined);
  assert.equal(reset.visual.controls.off.text, "Sem repetição");
  assert.equal(reset.visual.controls.showStateText, true);
  assert.equal(reset.visual.stateOn.asset, "a".repeat(64));
});

test("mute permite imagem por estado e impede opções de volume temporário e indicadores", async () => {
  const {ui} = openVisualControl("mute", {schemaVersion: 2, restoreMode: "fixed", restoreVolume: 35,
    visual: {schemaVersion: 1, stateOff: {asset: "b".repeat(64)}}});
  assert.deepEqual(ui.options("#visual-volume-mode"), ["off", "always"]);
  assert.equal(ui.field("#visual-feedback-ms-row").hidden, true);
  assert.equal(ui.field("#visual-indicator-section").hidden, true);
  assert.deepEqual(ui.options("#visual-control-state"), ["off", "on"]);
  ui.choose("#visual-control-state", "on");
  ui.click("#visual-control-image");
  const file = ui.field("#visual-file");
  file.files = [{size: 2, arrayBuffer: async () => Uint8Array.of(1, 2).buffer}];
  await file.onchange();
  const upload = ui.socket.sent.at(-1).payload;
  assert.equal(upload.command, "visual-import");
  ui.socket.message({event: "sendToPropertyInspector", context: target,
    payload: {visualImport: {request: upload.request, asset: "c".repeat(64)}}});
  ui.tick(240);
  const saved = ui.writes().at(-1);
  assert.equal(saved.restoreMode, "fixed");
  assert.equal(saved.restoreVolume, 35);
  assert.equal(saved.visual.stateOff.asset, "b".repeat(64));
  assert.equal(saved.visual.stateOn.asset, "c".repeat(64));
});

test("estados e animações não expõem edição visual no encoder e o Play/Pause exclui o novo formulário", () => {
  const encoder = openVisualControl("shuffle", {}, target, {...square, coordinates: {column: 2, row: 3}}).ui;
  assert.equal(encoder.field("#visual-options").hidden, true);
  assert.equal(encoder.field("#visual-indicator").disabled, true);
  assert.equal(encoder.field("#visual-animate").disabled, true);
  encoder.tick(300);
  assert.ok(encoder.socket.sent.every(({event}) => event !== "sendToPlugin"));
  const {ui} = openVisualControl("playpause", {});
  assert.equal(ui.field("#visual-feedback-section").hidden, true);
  assert.equal(ui.field("#visual-control-state-section").hidden, true);
  assert.equal(ui.field("#visual-progress-section").hidden, false);
});

function personalUI(initial, currentAction = action, geometry = square) {
  const ui = inspector(true, true);
  ui.init(JSON.stringify({action: currentAction, context: target}));
  ui.socket.open();
  ui.config(initial, target, currentAction, geometry);
  ui.field("#personal-panel").open = true;
  ui.field("#personal-panel").ontoggle();
  return ui;
}

function lastPersonal(ui, operation) {
  return ui.socket.sent.findLast(({payload}) => payload?.operation === operation)?.payload;
}

function personalResult(ui, operation, result) {
  const request = lastPersonal(ui, operation).request;
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {personalResult: {request, ...result}}});
}

const personalizationState = {
  revision: 3, status: "ok", images: [], bytes: 0, clipboard: true,
};

test("aparência herdada é exibida e se torna local apenas na primeira gravação", () => {
  const raw = {...settings(true, 4), opaque: "preservado", visual: {schemaVersion: 1, extra: 3},
    themeLink: {follow: true, overrides: ["radius"], future: "preservado"}};
  const ui = personalUI(raw);
  const request = ui.socket.sent.at(-1).payload;
  assert.equal(request.command, "legacy-appearance");
  const deliver = (context) => ui.socket.message({event: "sendToPropertyInspector", context, payload: {
    legacyAppearance: {request: request.request, visual: {...raw.visual, symbolColor: "#dff1ec"}},
  }});
  deliver("outro");
  assert.equal(ui.field("#visual-symbol").disabled, true);
  deliver(target);
  ui.config(raw);
  ui.tick(240);
  assert.equal(ui.field("#visual-symbol").value, "#dff1ec");
  assert.equal(ui.writes().length, 0);
  ui.option("#visual-symbol", "#00aa44");
  ui.tick(240);
  const [written] = ui.writes();
  assert.equal(written.visual.symbolColor, "#00aa44");
  assert.equal(written.visual.extra, 3);
  assert.equal(written.debugLogging, true);
  assert.deepEqual(written.themeLink, {follow: false, overrides: ["radius"], future: "preservado"});
  assert.equal(written.opaque, "preservado");
  assert.equal(written.revision, 5);
  ui.config(written);
  assert.match(ui.saveStatus.textContent, /salva pelo Taurilanzi/);
});

test("cópia mantém o autosave, rejeita confirmação obsoleta e preserva extensões", () => {
  const ui = personalUI({...settings(true, 4), opaque: "preservado",
    visual: {schemaVersion: 1, extra: 3}});
  assert.deepEqual(ui.options("#personal-copy-mode"), ["visual"]);
  assert.deepEqual(ui.options("#personal-export-kind"), ["appearance"]);
  personalResult(ui, "list", {state: personalizationState, fields: {}});
  ui.click("#personal-paste");
  const patch = {visual: {schemaVersion: 1, symbolColor: "#f0d49c"}};
  personalResult(ui, "preview", {token: "previa", type: "action", patch, ignored: ["visual.symbol"]});
  assert.equal(ui.field("#personal-ignored").hidden, false);
  ui.option("#visual-background", "#122233");
  ui.click("#personal-apply");
  assert.equal(lastPersonal(ui, "apply"), undefined);

  ui.click("#personal-paste");
  personalResult(ui, "preview", {token: "nova", type: "action", patch});
  ui.click("#personal-apply");
  assert.equal(lastPersonal(ui, "apply").token, "nova");
  personalResult(ui, "apply", {applied: patch});
  const [written] = ui.writes();
  assert.equal(written.visual.extra, 3);
  assert.equal(written.visual.symbolColor, "#f0d49c");
  assert.equal(written.debugLogging, true);
  assert.equal(written.opaque, "preservado");
});

test("encoder oferece cópia de comportamento sem tema, imagens e prévia", () => {
  const volume = action.replace(".next", ".volumeup");
  const physical = {...square, coordinates: {column: 1, row: 3}};
  const ui = personalUI({schemaVersion: 2, revision: 1, volumeStep: 5, volumeLimit: 80}, volume, physical);
  assert.deepEqual(ui.options("#personal-copy-mode"), ["behavior"]);
  assert.equal(ui.field("#personal-documents").hidden, true);
  assert.equal(ui.field("#personal-library").hidden, true);
  personalResult(ui, "list", {state: personalizationState, fields: {}});
  ui.click("#personal-copy");
  assert.equal(lastPersonal(ui, "copy").mode, "behavior");
  ui.tick(150);
  assert.equal(ui.socket.sent.some(({payload}) => payload?.command === "visual-preview"), false);
});

test("listagem compartilhada rejeita revisão antiga", () => {
  const ui = personalUI(settings(false, 2));
  personalResult(ui, "list", {state: personalizationState, fields: {symbolColor: "Cor"}});
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {personalChanged: true}});
  personalResult(ui, "list", {state: {...personalizationState, revision: 2, clipboard: false}, fields: {}});
  assert.equal(ui.field("#personal-paste").disabled, false);
  assert.equal(ui.writes().length, 0);
});

test("Wide Key preserva extensões e envia prévia real mesmo quando o destino não é LCD largo", () => {
  const id = "io.github.pedrinhofps.greatspotify.widekey";
  const ui = inspector(true, true);
  ui.init(JSON.stringify({action: id, context: target}));
  ui.socket.open();
  ui.config({schemaVersion: 1, extension: {retained: true},
    visual: {schemaVersion: 1, extension: "preservada"}}, target, id, square);
  assert.equal(ui.field("#wide-player-mode").value, "auto");
  assert.equal(ui.field("#wide-preferred-row").hidden, true);
  assert.equal(ui.field("#visual-preview").width, 452);
  assert.deepEqual(ui.options("#visual-mode"), ["cover", "blur", "solid", "transparent", "gradient", "image"]);
  ui.option("#wide-player-mode", "preferred");
  ui.option("#wide-preferred", "firefox");
  const cover = ui.field("#visual-wide-cover");
  cover.checked = false;
  cover.oninput();
  assert.equal(ui.field("#visual-wide-crop-row").hidden, true);
  ui.option("#visual-mode", "image");
  assert.equal(ui.field("#visual-layer").value, "background");
  ui.tick(250);
  const [saved] = ui.writes();
  assert.equal(saved.schemaVersion, 2);
  assert.equal(saved.widePreferred, "firefox");
  assert.equal(saved.visual.showCover, false);
  assert.equal(saved.visual.extension, "preservada");
  assert.deepEqual(saved.extension, {retained: true});
  const request = ui.socket.sent.find(({payload}) => payload?.command === "visual-preview");
  assert.equal(request.payload.wide.widePreferred, "firefox");
  ui.config(saved, target, id, square);
  assert.equal(ui.saveStatus.textContent, "Configuração salva pelo Taurilanzi.");
  ui.click("#visual-reset-wide-content");
  ui.tick(250);
  assert.equal(ui.writes()[1].visual.backgroundMode, "image");
  assert.equal(ui.writes()[1].visual.showCover, undefined);
});

test("Wide Key salva o layout, os indicadores e a animação com restaurações independentes", () => {
  const id = "io.github.pedrinhofps.greatspotify.widekey";
  const ui = inspector(true, true);
  ui.init(JSON.stringify({action: id, context: target}));
  ui.socket.open();
  ui.config({schemaVersion: 2, widePreferred: "firefox",
    visual: {schemaVersion: 1, extension: "preservada"}}, target, id, square);
  assert.equal(ui.field("#visual-wide-blur-row").hidden, true);
  ui.click("#visual-advanced");
  ui.option("#visual-mode", "blur");
  assert.equal(ui.field("#visual-wide-blur-row").hidden, false);
  ui.option("#visual-wide-blur", "74");
  ui.option("#visual-wide-layout", "compact");
  assert.equal(ui.field("#visual-cover-section").hidden, true);
  ui.option("#visual-wide-overflow", "scroll");
  ui.option("#visual-wide-speed", "74");
  ui.option("#visual-wide-title-color", "rgb(240, 210, 160)");
  ui.option("#visual-wide-bar-width", "12");
  ui.option("#wide-animation-ms", "625");
  const volume = ui.field("#visual-wide-volume");
  volume.checked = true;
  volume.oninput();
  assert.equal(ui.field("#visual-wide-unknown-row").hidden, false);
  ui.tick(250);
  const [saved] = ui.writes();
  assert.equal(saved.wideAnimationMs, 625);
  assert.equal(saved.visual.wideLayout, "compact");
  assert.equal(saved.visual.wideBlur, 74);
  assert.equal(saved.visual.wideScrollSpeed, 74);
  assert.equal(saved.visual.wideTitleColor, "#f0d2a0");
  assert.equal(saved.visual.wideBarWidth, 12);
  assert.equal(saved.visual.showVolume, true);
  ui.config(saved, target, id, square);
  ui.click("#visual-reset-wide-layout");
  ui.tick(250);
  const restored = ui.writes()[1];
  assert.equal(restored.visual.wideOverflow, undefined);
  assert.equal(restored.visual.wideBlur, 74);
  assert.equal(restored.visual.extension, "preservada");
  assert.equal(restored.wideAnimationMs, 625);
  ui.config(restored, target, id, square);
  ui.click("#wide-restore-animation");
  ui.tick(250);
  assert.equal(ui.writes()[2].wideAnimationMs, 0);
  assert.equal(ui.writes()[2].widePreferred, "firefox");
});

test("conexão Spotify usa o canal próprio e mantém Client ID fora de settings", async () => {
  const ui = inspector(false, false, true);
  ui.init();
  ui.socket.open();
  const panel = ui.field("#spotify-connection");
  const redirectUri = "http://127.0.0.1:8765/callback";
  panel.open = true;
  panel.ontoggle();
  const packet = (status, context = target) => ui.socket.message({
    event: "sendToPropertyInspector", context, payload: {spotifyConnection: {
      clientId: "", redirectUri, message: "Web API desconectada.", scopes: [], mpris: true,
      connected: false, authorizing: false, cleanup: false, busy: false, ...status,
    }},
  });
  assert.equal(ui.socket.sent.at(-1).payload.operation, "status");
  packet({message: "Fora do contexto"}, "outro-contexto");
  assert.notEqual(ui.field("#spotify-api-status").textContent, "Fora do contexto");
  packet({});
  assert.match(ui.field("#spotify-api-status").textContent, /desconectada/);
  ui.option("#spotify-client-id", "inválido");
  assert.equal(ui.field("#spotify-connect").disabled, true);
  const clientId = "0".repeat(32);
  ui.option("#spotify-client-id", clientId);
  assert.equal(ui.field("#spotify-connect").disabled, false);
  ui.click("#spotify-connect");
  assert.deepEqual(ui.socket.sent.at(-1).payload, {command: "spotify-connection", operation: "connect", clientId});
  const total = ui.socket.sent.length;
  assert.equal(ui.field("#spotify-connect").disabled, true);
  ui.field("#spotify-connect").onclick();
  assert.equal(ui.socket.sent.length, total);
  packet({clientId, authorizing: true});
  assert.match(ui.field("#spotify-connect").textContent, /em andamento/);
  assert.equal(ui.field("#spotify-cancel").disabled, false);
  ui.click("#spotify-cancel");
  assert.equal(ui.socket.sent.at(-1).payload.operation, "cancel");
  packet({clientId, connected: true, scopes: ["user-library-read"], storage: "secure",
    account: {id: "conta-teste", name: "Conta fictícia"}});
  assert.match(ui.field("#spotify-account").textContent, /Conta fictícia/);
  assert.match(ui.field("#spotify-storage").textContent, /cofre/);
  assert.equal(ui.field("#spotify-client-id").disabled, true);
  assert.equal(ui.field("#spotify-connect").textContent, "Atualizar autorização");
  ui.click("#spotify-connect");
  assert.equal(ui.socket.sent.at(-1).payload.operation, "connect");
  ui.click("#spotify-disconnect");
  assert.equal(ui.socket.sent.at(-1).payload.operation, "disconnect");
  await ui.field("#spotify-copy-uri").onclick();
  assert.deepEqual(ui.clipboard, [redirectUri]);
  assert.deepEqual(ui.writes(), []);
});

test("Curtir música simula estados em LCD e mantém autosave por variante", () => {
  const ui = inspector(true, false, true);
  const id = "io.github.pedrinhofps.greatspotify.like";
  ui.init(JSON.stringify({action: id, context: target}));
  ui.socket.open();
  ui.config({...settings(false, 4), visual: {schemaVersion: 1, extension: "preservada",
    controls: {off: {text: "Fora", extension: "local"}, on: {text: "Salva"}}}}, target, id);
  ui.click("#visual-advanced");
  assert.equal(ui.field("#visual-indicator-section").hidden, true);
  ui.field("#visual-control-show-text").checked = true;
  ui.field("#visual-control-show-text").oninput();
  ui.choose("#visual-control-state", "on");
  ui.option("#visual-control-text", "Na biblioteca");
  ui.option("#visual-like-text-color", "105, 226, 189");
  ui.option("#visual-like-text-size", 22);
  ui.option("#visual-mode", "cover");
  ui.choose("#visual-preview-state", "added");
  ui.tick(250);
  const written = ui.writes().at(-1).visual;
  assert.equal(written.extension, "preservada");
  assert.equal(written.controls.off.extension, "local");
  assert.deepEqual(written.controls.on, {text: "Na biblioteca", textColor: "#69e2bd", textSize: 22});
  assert.equal(written.backgroundMode, "cover");
  const preview = ui.socket.sent.findLast((packet) => packet.payload?.command === "visual-preview");
  assert.equal(preview.payload.state, "added");
  assert.equal(ui.socket.sent.some((packet) => packet.payload?.operation === "library-write"), false);
});

test("a confirmação da conta para Curtir fica no fluxo único e fora dos settings", () => {
  const ui = inspector(false, false, true);
  ui.init(JSON.stringify({action: "io.github.pedrinhofps.greatspotify.like", context: target}));
  ui.socket.open();
  const send = (scopes) => ui.socket.message({event: "sendToPropertyInspector", context: target,
    payload: {spotifyConnection: {
      redirectUri: "http://127.0.0.1:8765/callback", clientId: "1".repeat(32), scopes, message: "Conta autorizada.",
      connected: true, generation: 7, account: {id: "conta", name: "Conta de teste"},
    }}});
  send(["user-library-read"]);
  assert.equal(ui.field("#spotify-library").hidden, true);
  send(["user-library-read", "user-library-modify", "playlist-read-private", "playlist-read-collaborative",
    "user-read-playback-state", "user-modify-playback-state"]);
  assert.match(ui.field("#spotify-account").textContent, /Conta de teste/);
  assert.equal(ui.field("#spotify-connect").hidden, true);
  assert.equal(ui.field("#spotify-library").hidden, false);
  ui.field("#spotify-library-confirm").checked = true;
  ui.field("#spotify-library-confirm").onchange();
  assert.deepEqual(ui.socket.sent.at(-1).payload, {command: "spotify-connection", operation: "confirm-library",
    accountId: "conta", generation: 7});
  ui.field("#spotify-library-confirm").checked = false;
  ui.field("#spotify-library-confirm").onchange();
  assert.equal(ui.socket.sent.at(-1).payload.operation, "revoke-library");
  assert.deepEqual(ui.writes(), []);
});

test("vínculo Windows envia só ticket e geração e não altera configurações", () => {
  const ui = inspector(false, false, true);
  ui.init(JSON.stringify({action: "io.github.pedrinhofps.greatspotify.like", context: target}));
  ui.socket.open();
  const send = (computer) => ui.socket.message({event: "sendToPropertyInspector", context: target,
    payload: {spotifyConnection: {
      redirectUri: "http://127.0.0.1:8765/callback", clientId: "0".repeat(32), scopes: [],
      message: "Conta autorizada.", connected: true, generation: 8, account: {id: "lab"}, computer,
    }}});
  send(undefined);
  assert.equal(ui.field("#spotify-bind").hidden, true);
  send({name: "Estúdio", ticket: "fixture"});
  assert.match(ui.field("#spotify-computer").textContent, /Estúdio/);
  ui.click("#spotify-bind");
  assert.deepEqual(ui.socket.sent.at(-1).payload, {command: "spotify-connection", operation: "confirm-computer",
    ticket: "fixture", generation: 8});
  send({bound: true, message: "Computador vinculado"});
  assert.equal(ui.field("#spotify-bind").hidden, true);
  assert.deepEqual(ui.writes(), []);
});

test("Windows exibe o motivo da falha da conta só no contexto ativo", () => {
  const ui = inspector(false, false, true, false, "Win32");
  ui.init(JSON.stringify({action: action.replace(".next", ".like"), context: target}));
  ui.socket.open();
  const field = ui.field("#spotify-diagnostic");
  const send = (diagnostic, context = target) => ui.socket.message({event: "sendToPropertyInspector", context,
    payload: {spotifyConnection: {
      clientId: "1".repeat(32), redirectUri: "http://127.0.0.1:8765/callback", scopes: [],
      message: "Conta autorizada.", connected: true, generation: 3, diagnostic,
    }}});
  send("Biblioteca · HTTP 403");
  assert.equal(field.hidden, false);
  send("Outro contexto", "outro");
  assert.equal(field.textContent, "Biblioteca · HTTP 403");
  send("a".repeat(201));
  assert.ok(field.hidden);
  send("Bloqueio local");
  send(undefined);
  assert.equal(field.textContent, "");
  assert.ok(field.hidden);
  assert.deepEqual(ui.writes(), []);
});

const playlistAction = "io.github.pedrinhofps.greatspotify.playlist";
const playlistUri = "spotify:playlist:" + "P".repeat(22);
const albumUri = "spotify:album:" + "A".repeat(22);

function playlistFixture() {
  const ui = inspector(true, false, true, true);
  ui.init(JSON.stringify({action: playlistAction, context: target}));
  ui.socket.open();
  ui.config({}, target, playlistAction);
  return ui;
}

function playlistReply(ui, request, fields) {
  ui.socket.message({event: "sendToPropertyInspector", context: target, payload: {playlistResponse: {
    request: request.request, operation: request.operation, ...fields,
  }}});
}

function lastPlaylist(ui) {
  return ui.socket.sent.findLast((p) => p.payload?.command === "spotify-playlists")?.payload;
}

test("Playlists retoma a seleção e lista uma vez após o login no inspector aberto", () => {
  const ui = inspector(true, false, true, true, "Win32");
  ui.init(JSON.stringify({action: playlistAction, context: target}));
  ui.socket.open();
  const account = (connected, busy, generation) => ui.socket.message({
    event: "sendToPropertyInspector", context: target, payload: {spotifyConnection: {
      clientId: "2".repeat(32), redirectUri: "http://127.0.0.1:8765/callback", message: "Conta de teste",
      connected, busy, generation, scopes: connected ? ["playlist-read-private"] : [],
    }}});
  account(false, false, 1);
  ui.config({schemaVersion: 2, playlistUri}, target, playlistAction);
  account(true, true, 2);
  assert.equal(lastPlaylist(ui), undefined);
  account(true, false, 2);
  account(true, false, 2);
  const calls = ui.socket.sent.map(p => p.payload).filter(p => p?.command === "spotify-playlists");
  assert.deepEqual(calls.map(p => p.operation), ["resolve", "mine"]);
  assert.equal(calls[0].uri, playlistUri);
  playlistReply(ui, calls[1], {results: [{uri: playlistUri, name: "Lista simulada"}]});
  assert.equal(ui.field("#playlist-mine").value, playlistUri);
  assert.deepEqual(ui.writes(), []);
});

test("Playlists cancela pesquisa anterior, limita a cadência e salva seleção após resolver", () => {
  const ui = playlistFixture();
  ui.choose("#playlist-source", "album");
  ui.option("#playlist-search", "hor");
  ui.tick(349);
  assert.equal(lastPlaylist(ui).operation, "cancel");
  ui.tick(1);
  const first = lastPlaylist(ui);
  assert.equal(first.term, "hor");
  ui.option("#playlist-search", "horizonte");
  playlistReply(ui, first, {results: [{uri: playlistUri, name: "Obsoleto"}], next: 10});
  assert.equal(ui.field("#playlist-results").options.length, 1);
  ui.tick(350);
  playlistReply(ui, lastPlaylist(ui), {results: [{uri: albumUri, name: "Horizonte"}], next: 10});
  assert.equal(ui.field("#playlist-next").disabled, false);
  ui.click("#playlist-next");
  assert.equal(lastPlaylist(ui).offset, 10);
  playlistReply(ui, lastPlaylist(ui), {results: [{uri: albumUri, name: "Horizonte"}], next: null});
  ui.choose("#playlist-results", albumUri);
  ui.click("#playlist-select");
  playlistReply(ui, lastPlaylist(ui), {selected: {uri: albumUri, name: "Horizonte"}});
  ui.tick(250);
  assert.equal(ui.writes()[0].playlistUri, albumUri);
  assert.equal(ui.field("#playlist-link-out").href, "https://open.spotify.com/album/" + "A".repeat(22));
});

test("Minhas playlists recebe páginas em paralelo ao destino e salva a escolha imediatamente", () => {
  const ui = playlistFixture();
  const packet = (payload) => ui.socket.message({event: "sendToPropertyInspector", context: target, payload});
  packet({spotifyConnection: {connected: true, generation: 11, scopes: ["playlist-read-private"]}});
  const mine = lastPlaylist(ui);
  assert.equal(mine.operation, "mine");
  assert.doesNotMatch(markup, /id="playlist-(?:manual|device-mode|memory|again|initial)"/);
  playlistReply(ui, mine, {more: true, results: [{uri: playlistUri, name: "Primeira página"}]});
  const second = "spotify:playlist:" + "Q".repeat(22);
  playlistReply(ui, mine, {more: false, results: [{uri: second, name: "Segunda página"}]});
  assert.equal(ui.field("#playlist-mine").options.length, 3);
  ui.choose("#playlist-mine", second);
  assert.equal(ui.writes().at(-1).playlistUri, second);
  assert.equal(ui.field("#playlist-selected").textContent, "Segunda página");
});

test("Playlists resolve link pela ponte, preserva conteúdo e não exporta confirmação do dispositivo", () => {
  const ui = playlistFixture();
  const link = "https://open.spotify.com/playlist/" + "P".repeat(22);
  ui.option("#playlist-link", link);
  ui.click("#playlist-use-link");
  assert.equal(lastPlaylist(ui).uri, link);
  playlistReply(ui, lastPlaylist(ui), {selected: {uri: playlistUri, name: "Lista fictícia"}});
  ui.tick(250);
  const settings = ui.writes()[0];
  ui.config(settings, target, playlistAction);
  ui.click("#visual-advanced");
  ui.option("#visual-mode", "gradient");
  ui.choose("#visual-preview-state", "paused");
  ui.tick(250);
  assert.equal(ui.writes().at(-1).playlistUri, playlistUri);
  assert.equal(ui.writes().at(-1).visual.backgroundMode, "gradient");
  assert.doesNotMatch(JSON.stringify(ui.writes()), /ticket|Computador|Conta fictícia|device_id/);
  const preview = ui.socket.sent.findLast((p) => p.payload?.command === "visual-preview");
  assert.equal(preview.payload.state, "paused");
  assert.equal(preview.payload.playlistUri, playlistUri);
});

test("Playlists recebe ajustes no encoder com a aparência e a prévia protegidas", () => {
  const ui = inspector(true, false, true, true);
  ui.init(JSON.stringify({action: playlistAction, context: target}));
  ui.socket.open();
  ui.config({schemaVersion: 2, playlistUri, playlistStart: "specific"}, target, playlistAction, {
    controller: "Encoder", width: 196, height: 196, coordinates: {column: 1, row: 0},
  });
  assert.equal(ui.field("#visual-options").hidden, true);
  assert.equal(ui.field("#playlist-content").hidden, false);
  assert.doesNotMatch(markup, /id="playlist-(?:start|track-row|fallback-row)"/);
});

test("Play/Pause mostra cor, fontes e camadas pertinentes e conserva fundo legado", () => {
  const play = action.replace(".next", ".playpause");
  const ui = inspector(true);
  ui.init(JSON.stringify({action: play, context: target}));
  ui.socket.open();
  ui.config({...settings(false, 0), visual: {schemaVersion: 1, backgroundMode: "transparent",
    font: "Fonte local anterior"}}, target, play);
  assert.deepEqual(ui.options("#visual-mode"), ["cover", "solid", "gradient", "image"]);
  assert.equal(ui.field("#visual-mode").value, "");
  assert.deepEqual(ui.options("#visual-preview-state"), ["actual", "playing", "paused", "stopped", "empty", "unavailable"]);
  assert.equal(ui.field("#visual-font").value, "Fonte local anterior");
  assert.equal(ui.field("#visual-font").hidden, false);
  assert.deepEqual(ui.options("#visual-layer"), ["symbol", "noMusic"]);
  ui.choose("#visual-font-family", "DejaVu Serif");
  ui.config(ui.writes().at(-1), target, play);
  ui.option("#visual-symbol-picker", "#22cc88");
  ui.tick(240);
  const visual = ui.writes().at(-1).visual;
  assert.equal(visual.backgroundMode, "transparent");
  assert.equal(visual.symbolColor, "#22cc88");
  assert.equal(visual.font, "DejaVu Serif");
  assert.equal(ui.socket.sent.findLast(p => p.payload?.command === "visual-preview").payload.visual.font, visual.font);
  ui.click("#visual-advanced");
  assert.deepEqual(ui.options("#visual-layer"), ["symbol", "unavailable", "noMusic"]);
  ui.choose("#visual-layer", "unavailable");
  ui.click("#visual-basic");
  assert.deepEqual(ui.options("#visual-layer"), ["symbol", "noMusic"]);
  assert.equal(ui.field("#visual-layer").value, "symbol");
  const icon = ui.field("#visual-show-icon");
  icon.checked = false;
  icon.oninput();
  assert.deepEqual(ui.options("#visual-layer"), ["noMusic"]);
  icon.checked = true;
  icon.oninput();
  assert.deepEqual(ui.options("#visual-layer"), ["symbol", "noMusic"]);
});

for (const kind of ["volumeup", "volumedown", "mute"]) {
  test("Windows migra o volume de " + kind + " sem conta e sem seletor", () => {
    const first = openAction(kind, "primeiro", "Win32", true);
    first.settings({schemaVersion: 2, volumeMethod: "mixer", volumeStep: 7, volumeLimit: 54,
      restoreMode: "fixed", restoreVolume: 27, extension: "manter"});
    assert.match(first.ui.field("#local-volume-status").textContent, /Teste local/);
    assert.ok(first.ui.field("#spotify-connection").hidden);
    assert.ok(!first.ui.socket.sent.some(p => p.payload?.command === "spotify-connection"));
    first.ui.option(kind === "mute" ? "#restore-volume" : "#volume-step", 8);
    first.ui.tick(240);
    const [write] = first.ui.writes();
    assert.equal(write.volumeMethod, undefined);
    assert.equal(write.extension, "manter");
    assert.equal(kind === "mute" ? write.restoreMode : write.volumeLimit, kind === "mute" ? "fixed" : 54);
    assert.ok(openAction(kind).ui.field("#local-volume-status").hidden);
  });
}
test("Windows não mostra aviso de volume na ação Anterior", () => {
  assert.ok(openAction("previous", target, "Win32").ui.field("#local-volume-status").hidden);
});

test("Wide no Windows identifica a origem local e oferece fontes do pacote e do sistema", () => {
  const ui = inspector(true, true, false, false, "Win32");
  const id = "io.github.pedrinhofps.greatspotify.widekey";
  ui.init(JSON.stringify({action: id, context: target}));
  ui.socket.open();
  ui.config({}, target, id, square);
  assert.equal(ui.field("#behavior-title").textContent, "Player do Windows");
  const families = ui.field("#visual-wide-font-family").children.map(item => item.value);
  assert.ok(families.includes("Segoe UI") && families.includes("Noto Sans"));
  assert.ok(!families.includes("Adwaita Mono"));
  assert.equal(ui.writes().length, 0);
});
