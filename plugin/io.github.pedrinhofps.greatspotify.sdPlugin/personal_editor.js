"use strict";

const PERSONAL_JSON_LIMIT = 640 * 1024;
const PNG_DATA = /^data:image\/png;base64,[a-zA-Z0-9+/=]+$/;

function mergePersonalSettings(base, patch) {
  return Object.fromEntries([...new Set([...Object.keys(base), ...Object.keys(patch)])].map((key) => [
    key, !Object.hasOwn(patch, key) ? base[key] :
      object(base[key]) && object(patch[key]) ? mergePersonalSettings(base[key], patch[key]) : patch[key],
  ]));
}

function personalEditor(panel, send, draft, apply, setImage, getLayer, behavior) {
  const get = (id) => document.querySelector("#personal-" + id);
  const status = get("status");
  const review = get("review");
  const imageList = get("image-list");
  const imageName = get("image-name");
  const thumbnail = get("thumbnail");
  const json = get("json");
  const download = get("download");
  const pending = new Map();
  let sequence = Math.floor(Math.random() * 2 ** 42) * 1024;
  let state;
  let labels;
  let square = false;
  let writable = false;
  let lastThumbnail;

  function tell(value) {
    status.textContent = value;
  }

  function request(operation, data = {}, route = operation) {
    const request = ++sequence;
    clearTimeout(pending.get(route)?.timeout);
    const packet = {command: "personal", request, operation, revision: state?.revision, ...data};
    if (send("sendToPlugin", packet)) {
      const timeout = setTimeout(() => {
        pending.delete(route);
        tell("O plugin não respondeu. Atualize a seção ou tente novamente.");
      }, operation === "list" ? 5000 : 10000);
      pending.set(route, {request, timeout, packet});
      return true;
    }
    tell("Não foi possível comunicar com o plugin.");
    return false;
  }

  const load = () => request("list");

  function options(input, entries, empty) {
    const previous = input.value;
    input.replaceChildren();
    for (const [value, title] of entries.length ? entries : [["", empty]]) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = title;
      input.append(option);
    }
    if (entries.some(([value]) => value === previous)) input.value = previous;
  }

  function renderState(message) {
    const incoming = message.state;
    if (!object(incoming) || !Number.isSafeInteger(incoming.revision) || incoming.revision < (state?.revision ?? 0)) return;
    state = incoming;
    labels = message.fields;
    get("paste").disabled = !state.clipboard;
    if (state.status === "incompatible") tell("O arquivo compartilhado pertence a uma versão incompatível.");
    if (state.status === "backup") tell("Personalização recuperada da cópia anterior.");
    if (state.status === "invalid") tell("Arquivo compartilhado inválido. Os valores iniciais foram carregados.");
    updateImages();
  }

  function updateImages() {
    const query = get("search").value.toLocaleLowerCase("pt-BR").trim();
    const entries = (state?.images ?? []).filter(({name}) => name.toLocaleLowerCase("pt-BR").includes(query));
    options(imageList, entries.map(({id, name}) => [id, name]), "Nenhuma imagem encontrada");
    showImage();
  }

  function showImage() {
    const item = state?.images.find(({id}) => id === imageList.value);
    const usage = {active: "Usada por botão ativo", shared: "Vinculada a uma configuração antiga",
      free: "Sem vínculos", unknown: "Pode estar vinculada a um botão salvo"};
    get("usage").textContent = [item ? usage[item.usage] : "", state ? `${(state.bytes / 1024 ** 2).toFixed(2)} de 24 MiB · ${state.images.length} de 128 imagens` : ""]
      .filter(Boolean).join(" · ");
    get("image-remove").disabled = item?.usage !== "free";
    get("image-select").disabled = get("image-rename").disabled = !item;
    if (lastThumbnail === item?.id && item) return;
    lastThumbnail = item?.id;
    imageName.value = item?.name ?? "";
    thumbnail.hidden = true;
    if (item && get("library").open) request("thumbnail", {asset: item.id});
    else lastThumbnail = undefined;
  }

  function dismiss() {
    review.hidden = true;
    get("review-image").hidden = true;
    get("review-image").removeAttribute("src");
    get("ignored").hidden = true;
    get("apply").onclick = null;
  }

  function confirm(text, action, {image = "", ignored = [], label = "Confirmar"} = {}) {
    dismiss();
    review.hidden = false;
    get("review-text").textContent = text;
    if (PNG_DATA.test(image)) {
      get("review-image").src = image;
      get("review-image").hidden = false;
    }
    get("ignored-list").replaceChildren();
    for (const field of ignored) {
      const item = document.createElement("li");
      item.textContent = labels?.[field.replace(/^visual\./, "")] ?? field;
      get("ignored-list").append(item);
    }
    get("ignored").hidden = ignored.length === 0;
    get("apply").textContent = label;
    get("apply").onclick = () => {
      dismiss();
      action();
    };
    get("apply").focus();
  }

  function actionRequest(operation, data = {}) {
    if (!writable || !state) return;
    const settings = draft();
    if (typeof data.json === "string" && (data.json.length > PERSONAL_JSON_LIMIT ||
        new TextEncoder().encode(data.json).length > PERSONAL_JSON_LIMIT)) {
      tell("O JSON excede o limite de 640 KiB.");
      return;
    }
    if (!settings) {
      tell("Corrija os valores do botão antes de continuar.");
      return;
    }
    request(operation, {settings, ...data});
  }

  function receive(payload) {
    if (payload.personalChanged === true && !panel.hidden && panel.open) load();
    const response = payload.personalResult;
    if (!object(response)) return;
    const entry = [...pending].find(([, value]) => value.request === response.request);
    if (!entry) return;
    const [route, {timeout, packet}] = entry;
    clearTimeout(timeout);
    pending.delete(route);
    if (typeof response.error === "string") {
      tell(response.error);
      return;
    }
    if (response.state) renderState(response);
    if (response.copied) {
      get("paste").disabled = false;
      tell("Configuração copiada para a área de transferência do Great Spotify.");
    }
    if (response.thumbnail && response.asset === imageList.value && PNG_DATA.test(response.thumbnail)) {
      thumbnail.hidden = false;
      thumbnail.src = response.thumbnail;
    }
    if (response.changed) {
      tell("Alteração compartilhada salva.");
      if (response.asset) lastThumbnail = undefined;
      load();
    }
    if (response.selected && ASSET_ID.test(response.selected) && packet.layer === getLayer()) {
      setImage(response.selected);
      tell("Imagem selecionada na camada deste botão.");
    }
    if (typeof response.json === "string") {
      json.value = response.json;
      if (download.href) URL.revokeObjectURL(download.href);
      download.href = URL.createObjectURL(new Blob([response.json], {type: "application/json"}));
      download.hidden = false;
      tell("JSON gerado. Baixe o arquivo ou copie o conteúdo.");
    }
    if (typeof response.token === "string") {
      const text = response.patch?.visual ? "Aplicar a aparência local a este botão?"
        : "Aplicar as configurações compatíveis ao botão atual?";
      if (!Object.keys(response.patch ?? {}).length) {
        tell("Nenhum campo da origem é compatível com este botão.");
      }
      confirm(text, () => {
        if (!sameVisual(packet.settings, draft())) {
          tell("O botão mudou após a prévia. Gere uma nova prévia.");
          return;
        }
        request("apply", {token: response.token, settings: packet.settings});
      }, {image: response.image, ignored: response.ignored, label: "Aplicar configuração"});
    }
    if (object(response.applied)) {
      if (!sameVisual(packet.settings, draft())) {
        tell("O botão mudou depois da confirmação. Confira a configuração.");
      } else if (Object.keys(response.applied).length) {
        apply(response.applied);
        tell("Configuração aplicada ao botão. Confira o estado do salvamento.");
      } else {
        tell("Operação concluída.");
        load();
      }
    }
  }

  panel.addEventListener("toggle", ({target}) => {
    if (target.tagName === "DETAILS") target.firstElementChild?.setAttribute("aria-expanded", String(target.open));
  }, true);
  panel.ontoggle = () => { if (panel.open && writable) load(); };
  get("library").ontoggle = showImage;
  get("copy").onclick = () => actionRequest("copy", {mode: get("copy-mode").value});
  get("paste").onclick = () => actionRequest("preview", {target: "clipboard", mode: get("copy-mode").value});
  get("export").onclick = () => actionRequest("export", {target: get("export-kind").value});
  get("import").onclick = () => actionRequest("preview", {target: "json", json: json.value});
  get("json-file").onchange = async ({target}) => {
    const file = target.files?.[0];
    target.value = "";
    if (!file) return;
    if (file.size > PERSONAL_JSON_LIMIT) {
      tell("O JSON excede o limite de 640 KiB.");
      return;
    }
    try { json.value = await file.text(); } catch { tell("Não foi possível ler o arquivo JSON."); }
  };
  get("search").oninput = updateImages;
  imageList.onchange = showImage;
  get("image-select").onclick = () => request("image-select", {asset: imageList.value, layer: getLayer()});
  get("image-rename").onclick = () => request("image-rename", {asset: imageList.value, name: imageName.value});
  get("image-remove").onclick = () => {
    const asset = imageList.value;
    confirm("Remover esta imagem sem vínculos da biblioteca?", () => request("image-remove", {asset}));
  };
  get("image-file").onchange = async ({target}) => {
    const file = target.files?.[0];
    target.value = "";
    if (!file) return;
    if (file.size > UPLOAD_LIMIT) {
      tell("A imagem excede o limite de 768 KiB.");
      return;
    }
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      let buffer = "";
      for (let offset = 0; offset < bytes.length; offset += 8192) {
        buffer += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
      }
      const label = file.name.replace(/\.[^.]+$/, "").slice(0, 64);
      request("image-import", {name: label, data: btoa(buffer)});
    } catch {
      tell("Não foi possível ler a imagem.");
    }
  };
  get("cancel").onclick = dismiss;
  const copyMode = get("copy-mode");
  const copyModes = Array.from(copyMode.options);
  const exportKind = get("export-kind");
  const exportKinds = Array.from(exportKind.options);
  return {
    receive,
    setSurface(surface) {
      square = surface === "square" || surface === "wide-preview";
      panel.hidden = !square && (surface !== "physical" || !behavior);
      for (const id of ["library", "documents"]) get(id).hidden = !square;
      setMenuOptions(copyMode, copyModes.filter(({value}) =>
        square ? behavior || value === "visual" : value === "behavior"));
      setMenuOptions(exportKind, exportKinds.filter(({value}) => behavior || value === "appearance"));
    },
    enable(value) {
      const was = writable;
      writable = value;
      panel.inert = !writable;
      if (writable && !was && panel.open && !panel.hidden) load();
    },
    close() {
      writable = false;
      panel.inert = true;
      for (const {timeout} of pending.values()) clearTimeout(timeout);
      pending.clear();
      if (download.href) URL.revokeObjectURL(download.href);
      dismiss();
    },
  };
}
