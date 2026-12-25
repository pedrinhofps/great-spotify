"use strict";

const MOVEMENTS = {
  left: ["Girar à esquerda", "↶", "volumedown"],
  right: ["Girar à direita", "↷", "volumeup"],
  press: ["Apertar", "↓", "playpause"],
  release: ["Soltar", "↑", "none"],
};
const DIAL_ACTIONS = {
  none: "Nenhuma ação", playpause: "Reproduzir/Pausar", next: "Próxima faixa",
  previous: "Faixa anterior", volumeup: "Aumentar volume", volumedown: "Diminuir volume",
  mute: "Silenciar/Restaurar", shuffle: "Aleatório", repeat: "Repetição",
  like: "Curtir/Descurtir música", playlist: "Reproduzir playlist",
};
const DIAL_FIELDS = {
  volumeStep: "Passo (p.p.)", volumeLimit: "Máximo (%)", volumeMethod: "Método de volume",
  restoreMode: "Ao restaurar", restoreVolume: "Volume fixo (%)",
  previousMode: "Ao voltar", restartThresholdSeconds: "Reiniciar a partir de (s)",
  repeatMode: "Repetição", repeatOrder: "Sequência",
};
function movementFields(action) {
  const fields = Object.entries(ACTION_FIELDS.get(action) ?? {});
  if (["volumeup", "volumedown", "mute"].includes(action)) {
    fields.push(["volumeMethod", {id: "#volume-method", initial: "internal", choices: ["internal", "mixer"]}]);
  }
  return fields;
}

function movement(action, source = {}) {
  const value = action === "like" ? {action, allowRotation: source.allowRotation === true} : {action};
  for (const [name, field] of movementFields(action)) {
    value[name] = validOption(field, source[name]) ? source[name] : field.initial;
  }
  return value;
}

function encoderSettings(raw, kind) {
  const settings = readSettings(raw, Object.entries(ACTION_FIELDS.get(kind) ?? {}), false);
  if (!settings) return null;
  const routes = raw.encoder;
  const legacy = {mute: "press", volumeup: "right", volumedown: "left"};
  if (routes !== undefined && (!object(routes) || routes.version !== 1)) return null;
  const encoder = {version: 1};
  for (const [key, [, , initial]] of Object.entries(MOVEMENTS)) {
    if (!routes) {
      encoder[key] = kind === "encoder" ? movement(initial)
        : legacy[kind] === key ? movement(kind, raw.schemaVersion === 2 ? raw : {}) : movement("none");
      continue;
    }
    const value = routes[key];
    if (!object(value) || typeof value.action !== "string" || !Object.hasOwn(DIAL_ACTIONS, value.action)) return null;
    encoder[key] = movement(value.action, value);
  }
  return {...settings, encoder};
}

// Só completar movimentos livres e somente com uma ação explícita do usuário.
function volumeAdditions(routes) {
  const additions = {};
  for (const [key, action] of Object.entries({left: "volumedown", right: "volumeup", press: "mute"})) {
    if (routes[key].action === "none") additions[key] = movement(action);
  }
  return additions;
}

function encoderEditor(form, kind, send, save) {
  const create = (tag, text, style) => {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    if (style) element.className = style;
    if (tag === "button") element.type = "button";
    return element;
  };
  const panel = create("section", "", "dial-panel");
  const header = create("header");
  const icon = create("img");
  icon.src = "catalog/" + kind + ".svg";
  icon.alt = "";
  header.append(icon, create("h1", "Movimentos do encoder"));
  panel.append(header);
  if (kind !== "encoder") {
    panel.append(create("p", "Ação no Taurilanzi: " + DIAL_ACTIONS[kind] +
      ". Escolha abaixo o que cada movimento faz.", "hint"));
  }
  form.prepend(panel);
  const status = document.querySelector("#save-status");
  panel.after(status);
  const cards = new Map();
  const playlistPanel = document.querySelector("#playlist-content");
  const uri = document.querySelector("#playlist-uri");
  let editor, active, connection, volumeAvailable, enabled = false;
  const complete = create("button", "Completar volume e mudo", "subtle");
  complete.id = "dial-volume";
  function additions() {
    return volumeAdditions(Object.fromEntries([...cards].map(([key, card]) => [key, card.value])));
  }
  complete.onclick = () => {
    if (!enabled) return;
    for (const [key, value] of Object.entries(additions())) render(cards.get(key), value);
    save(true);
  };

  function selectPlaylist(card) {
    if (!editor) {
      editor = playlistEditor(send, () => {
        if (!active) return;
        active.value.playlistUri = uri.value;
        active.update();
        save(true);
      });
      document.querySelector("#playlist-advanced").hidden = true;
    }
    if (active !== card) {
      editor.switchMovement();
      active = card;
    }
    card.fields.append(playlistPanel);
    playlistPanel.hidden = false;
    uri.value = card.value.playlistUri;
    editor.enable(enabled);
    editor.connection(connection);
    editor.show();
  }

  function refresh() {
    complete.hidden = !["mute", "volumeup", "volumedown"].includes(kind) || !Object.keys(additions()).length;
    const needsAccount = [...cards.values()].some(({value}) =>
      value.volumeMethod === "internal" || ["like", "playlist"].includes(value.action));
    document.querySelector("#spotify-connection").hidden = !needsAccount;
  }

  function render(card, value) {
    // O editor compartilhado procura os campos por ID até na confirmação
    // assíncrona. Mantenha-o no documento ao reconstruir os controles.
    if (active === card) {
      form.append(playlistPanel);
      if (value.action !== "playlist") {
        editor.switchMovement();
        playlistPanel.hidden = true;
        active = null;
      }
    }
    card.value = value;
    card.note = null;
    const {action} = value;
    card.choice.value = action;
    card.fields.replaceChildren();
    card.update();
    const hint = (text) => card.fields.append(create("p", text, "hint"));
    if (action === "like") {
      hint("Exige permissão na seção Conta Spotify.");
      if (["left", "right"].includes(card.key)) {
        const row = create("label", "Permitir que o giro altere a biblioteca", "setting-row");
        const check = create("input");
        check.type = "checkbox";
        check.checked = value.allowRotation;
        check.onchange = () => { value.allowRotation = check.checked; card.update(); save(true); };
        row.append(check);
        card.fields.append(row);
        hint("Um passo pode remover a música das curtidas. Só o primeiro giro por faixa será aceito.");
      }
    }
    if (action === "playlist") {
      hint("Começa na primeira faixa, neste computador confirmado.");
      const pick = create("button", "Selecionar playlist", "subtle");
      pick.onclick = () => selectPlaylist(card);
      card.fields.append(pick);
      if (!active || active === card) selectPlaylist(card);
    }
    const conditional = [];
    function update() {
      for (const [row, [name, expected]] of conditional) row.hidden = value[name] !== expected;
      card.update();
      refresh();
    }
    for (const [name, field] of movementFields(action)) {
      if (field.content) continue;
      const label = name === "volumeLimit" && action === "volumedown" ? "Mínimo (%)" : DIAL_FIELDS[name];
      const row = create("label", "", "setting-row");
      const input = document.querySelector(field.id).cloneNode(true);
      input.id = "dial-" + card.key + "-" + name;
      input.removeAttribute("aria-describedby");
      input.disabled = false;
      input.value = String(value[name]);
      input.oninput = () => {
        if (!enabled) return;
        value[name] = field.order ? input.value.split(",") : field.choices ? input.value : input.valueAsNumber;
        update();
        save();
      };
      input.onchange = () => { if (enabled) { input.oninput(); save(true); } };
      row.append(create("span", label), input);
      card.fields.append(row);
      if (field.when) conditional.push([row, field.when]);
    }
    if (action === "mute") hint("O último volume é memorizado por destino.");
    if (value.volumeMethod) {
      const note = create("p", "", "hint");
      card.fields.append(note);
      card.note = note;
    }
    update();
  }

  for (const [key, [label, arrow, initial]] of Object.entries(MOVEMENTS)) {
    const area = create("details", "", "dial-card");
    const summary = create("summary");
    const title = create("span", label);
    const result = create("small");
    summary.append(create("b", arrow), title, result);
    const body = create("fieldset");
    const choice = create("select");
    choice.id = "dial-" + key;
    choice.setAttribute("aria-label", label);
    for (const [action, text] of Object.entries(DIAL_ACTIONS)) {
      choice.append(new Option(text, action));
    }
    const fields = create("div", "", "dial-fields");
    const reset = create("button", "Restaurar movimento", "subtle");
    reset.id = choice.id + "-reset";
    body.append(choice, fields, reset);
    area.append(summary, body);
    panel.append(area);
    const card = {key, choice, body, fields, value: movement(initial), update() {
      const v = this.value;
      const step = v.volumeStep && Number.isInteger(v.volumeStep) ? " · " + v.volumeStep + " p.p." : "";
      const blocked = v.action === "like" && !v.allowRotation && ["left", "right"].includes(key);
      result.textContent = DIAL_ACTIONS[v.action] + step + (blocked ? " · bloqueado" : "");
      if (this.note) this.note.textContent = volumeHint(v.volumeMethod, volumeAvailable);
    }};
    cards.set(key, card);
    function replace(action) {
      if (!enabled) return;
      render(card, movement(action));
      save(true);
    }
    choice.onchange = () => replace(choice.value);
    reset.onclick = () => replace(initial);
    area.ontoggle = () => {
      if (area.open && card.value.action === "playlist") selectPlaylist(card);
    };
  }
  const reset = create("button", "Restaurar encoder", "subtle");
  reset.id = "dial-reset";
  reset.onclick = () => {
    if (!enabled) return;
    for (const [key, card] of cards) render(card, movement(MOVEMENTS[key][2]));
    save(true);
  };
  panel.append(complete, reset);
  return {
    draft() {
      const encoder = {version: 1};
      for (const [key, {value}] of cards) {
        if (!movementFields(value.action).every(([name, field]) => validOption(field, value[name]))) return null;
        encoder[key] = {...value};
      }
      return encoder;
    },
    show(routes) {
      for (const [key, card] of cards) {
        if (!card.choice.value || !sameVisual(card.value, routes[key]) || !card.ready) {
          render(card, {...routes[key]});
          card.ready = true;
        }
      }
      refresh();
    },
    enable(ready) {
      enabled = ready;
      for (const card of cards.values()) card.body.disabled = !ready;
      reset.disabled = !ready;
      complete.disabled = !ready;
      editor?.enable(ready);
    },
    receive(payload) {
      if (object(payload.volumeAvailable)) {
        volumeAvailable = payload.volumeAvailable;
        for (const card of cards.values()) card.update();
      }
      if (payload.spotifyConnection) connection = payload.spotifyConnection;
      if (active) {
        editor.connection(payload.spotifyConnection);
        editor.receive(payload.playlistResponse);
        editor.execution(payload.playlistExecution);
      }
    },
    close() { editor?.close(); },
  };
}
