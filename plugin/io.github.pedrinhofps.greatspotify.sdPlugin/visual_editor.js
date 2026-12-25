"use strict";

const VISUAL_KINDS = new Set(["next", "previous", "playpause", "volumeup", "volumedown", "mute", "shuffle", "repeat", "like", "playlist", "widekey"]);
const UNSUPPORTED_IMAGES = new Set(["next", "shuffle", "repeat", "like", "playlist"]);
const IMAGE_LAYERS = ["background", "symbol", "unavailable", "unsupported", "noMusic"];
const STATE_LAYERS = {off: "stateOff", on: "stateOn", one: "stateOne"};
const STATE_ACTIONS = {
  playlist: {off: "Inativa", on: "Em reprodução", one: "Em pausa"},
  like: {off: "Não curtida", on: "Curtida"},
  mute: {off: "Silenciado", on: "Som ativo"},
  shuffle: {off: "Inativo", on: "Ativo"},
  repeat: {off: "Desativada", on: "Repetir tudo", one: "Uma faixa"},
};
const IMAGE_KEYS = ["asset", "crop", "scale", "x", "y", "opacity"];
const ASSET_ID = /^[a-f0-9]{64}$/;
const VISUAL_SCHEMA = 1;
const PREVIEW_DELAY = 100;
const UPLOAD_LIMIT = 768 * 1024;

function readColor(raw) {
  const text = raw.trim();
  if (/^#[a-f0-9]{6}$/i.test(text)) return text.toLowerCase();
  const match = /^(?:rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)|(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3}))$/i.exec(text);
  if (!match) return null;
  const channels = match.slice(1).filter((value) => value !== undefined).map(Number);
  return channels.every((value) => value <= 255)
    ? "#" + channels.map((value) => value.toString(16).padStart(2, "0")).join("") : null;
}

function integerBetween(min, max) {
  return (value) => /^-?\d{1,4}$/.test(value) && Number(value) >= min && Number(value) <= max ? Number(value) : null;
}

function oneOf(choices) {
  return (value) => choices.includes(value) ? value : null;
}

function setMenuOptions(select, options, preferred = select.value) {
  // O menu nativo do WebKitGTK pode exibir opções com o atributo hidden.
  const current = Array.from(select.options);
  if (current.length !== options.length || current.some((option, i) => option !== options[i])) {
    select.replaceChildren(...options);
  }
  select.value = options.some((option) => option.value === preferred) ? preferred : options[0]?.value ?? "";
}

function textValue(max, fallback = "") {
  return (value) => {
    if (value.length > max) return null;
    const clean = value.replace(/[\u0000-\u001f\u007f-\u009f\uD800-\uDFFF]/gu, "");
    return fallback ? clean.trim() || fallback : clean;
  };
}

const aligned = oneOf(["left", "center", "right"]);
const visualField = (section, id, key, initial, parse, options = {}) =>
  ({section, id, key, initial, parse, ...options});
const VISUAL_FIELDS = [
  visualField("background", "mode", "backgroundMode", "solid", oneOf(["solid", "transparent", "gradient"])),
  visualField("background", "background", "backgroundColor", "#141820", readColor, {color: true, when: "paint"}),
  visualField("background", "gradient", "gradientColor", "#354254", readColor, {color: true, when: "gradient"}),
  visualField("background", "angle", "gradientAngle", 90, integerBetween(0, 359), {advanced: true, when: "gradient"}),
  visualField("background", "radius", "radius", 24, integerBetween(0, 98)),
  visualField("background", "background-opacity", "backgroundOpacity", 100, integerBetween(0, 100), {advanced: true, when: "background"}),
  visualField("background", "darken", "backgroundDarken", 0, integerBetween(0, 100), {advanced: true, when: "background"}),
  visualField("symbol", "symbol", "symbolColor", "#f0f2f5", readColor, {color: true, when: "symbol"}),
  visualField("symbol", "size", "symbolSize", 84, integerBetween(16, 172)),
  visualField("text", "text-visible", "textVisible", true, (value) => value, {checkbox: true}),
  visualField("text", "text", "text", "", textValue(80), {when: "text"}),
  visualField("text", "font", "font", "Sans", textValue(60, "Sans")),
  visualField("text", "text-color", "textColor", "#f0f2f5", readColor, {color: true, when: "typography"}),
  visualField("text", "text-size", "textSize", 19, integerBetween(8, 40), {advanced: true, when: "typography"}),
  visualField("text", "text-align", "textAlign", "center", aligned, {advanced: true, when: "typography"}),
  visualField("text", "text-x", "textX", 0, integerBetween(-100, 100), {advanced: true, when: "typography"}),
  visualField("text", "text-y", "textY", 0, integerBetween(-100, 100), {advanced: true, when: "typography"}),
  visualField("geometry", "symbol-align", "symbolAlign", "center", aligned, {advanced: true}),
  visualField("geometry", "symbol-x", "symbolX", 0, integerBetween(-100, 100), {advanced: true}),
  visualField("geometry", "symbol-y", "symbolY", 0, integerBetween(-100, 100), {advanced: true}),
  visualField("geometry", "symbol-opacity", "symbolOpacity", 100, integerBetween(0, 100), {advanced: true}),
  visualField("geometry", "rotation", "symbolRotation", 0, integerBetween(-180, 180), {advanced: true}),
];
const PLAY_FIELDS = [
  visualField("cover", "cover-crop", "coverCrop", true, (value) => value, {checkbox: true, when: "cover"}),
  visualField("cover", "dim-paused", "dimPaused", true, (value) => value, {checkbox: true, when: "cover"}),
  visualField("cover", "pause-darken", "pauseDarken", 42, integerBetween(0, 100), {when: "dimCover"}),
  visualField("symbol", "show-icon", "showIcon", true, (value) => value, {checkbox: true}),
  visualField("music", "show-title", "showTitle", true, (value) => value, {checkbox: true}),
  visualField("music", "show-artist", "showArtist", false, (value) => value, {checkbox: true}),
  visualField("progress", "show-progress", "showProgress", false, (value) => value, {checkbox: true}),
];
const FONT_FAMILIES = /^Win/i.test(navigator.userAgentData?.platform || navigator.platform || "")
  ? ["Sans", "Serif", "Monospace", "Noto Sans", "DejaVu Sans", "DejaVu Serif", "Segoe UI", "Consolas"]
  : ["Sans", "Serif", "Monospace", "Noto Sans", "DejaVu Serif", "Fira Sans", "Adwaita Mono"];
const WIDE_BACKGROUNDS = ["solid", "transparent", "gradient", "image", "cover", "blur"];
const ARTWORK_TRANSFORMS = new Set([
  "coverCrop", "dimPaused", "pauseDarken", "likeCoverCrop", "likeCoverDarken",
  "playlistCoverCrop", "playlistCoverDarken", "cropCover", "dimCover", "wideDim",
  "wideBlur", "wideCoverRadius", "autoAccent",
]);
const WIDE_TEXT = [
  ["playback", "Playback", 16, ""], ["title", "Title", 29, "#f3f7f6"],
  ["artist", "Artist", 20, "#cbdbdb"], ["album", "Album", 16, "#a5b7b8"],
  ["custom", "Custom", 16, "#cbd6d5"], ["volume", "Volume", 14, "#cbd6d5"],
  ["shuffle", "Shuffle", 14, "#cbd6d5"], ["repeat", "Repeat", 14, "#cbd6d5"],
  ["like", "Like", 14, "#cbd6d5"], ["elapsed", "Elapsed", 15, "#cbd6d5"], ["remaining", "Remaining", 15, "#cbd6d5"],
  ["duration", "Duration", 15, "#cbd6d5"],
];
const WIDE_ORDER = ["Playback", "Title", "Artist", "Album", "Custom", "Indicators", "Progress", "Times"];
const optionalColor = (value) => value.trim() ? readColor(value) : "";
const WIDE_CONTENT = [
  ["wide-cover", "showCover", true], ["wide-crop", "cropCover", true, "thumbnail"],
  ["wide-title", "showTitle", true], ["wide-artist", "showArtist", true],
  ["wide-album", "showAlbum", false], ["wide-playback", "showPlayback", true],
  ["wide-progress", "showProgress", true], ["wide-elapsed", "showElapsed", true],
  ["wide-duration", "showDuration", true], ["wide-remaining", "showRemaining", false],
  ["wide-idle", "showIdle", true], ["wide-error", "showError", true],
  ["wide-volume", "showVolume", false], ["wide-shuffle", "showShuffle", false],
  ["wide-repeat", "showRepeat", false], ["wide-like", "showLike", false], ["wide-unknown", "showUnknown", false, "indicators"],
].map(([id, key, initial, when]) => visualField(
  ["showProgress", "showElapsed", "showDuration", "showRemaining"].includes(key) ? "wide-progress"
    : key === "cropCover" ? "cover" : "wide-content", id, key, initial,
  (value) => value, {checkbox: true, when, advanced: ["wide-idle", "wide-error"].includes(id)}));
const WIDE_FIELDS_VISUAL = [
  ...VISUAL_FIELDS.filter(({section}) => section === "background").map((field) => ({
    ...field,
    ...({mode: {parse: oneOf(WIDE_BACKGROUNDS)}, background: {initial: "#10151c"},
      radius: {initial: 0, advanced: true}}[field.id] ?? {}),
  })),
  ...WIDE_CONTENT,
  visualField("background", "wide-blur", "wideBlur", 55, integerBetween(0, 100), {when: "blur"}),
  visualField("background", "wide-auto-accent", "autoAccent", false, (value) => value, {checkbox: true}),
  visualField("cover", "wide-cover-position", "wideCoverPosition", "auto", oneOf(["auto", "left", "right"])),
  visualField("cover", "wide-cover-size", "wideCoverSize", 158, integerBetween(48, 168)),
  visualField("cover", "wide-cover-radius", "wideCoverRadius", 12, integerBetween(0, 84), {advanced: true}),
  visualField("wide-layout", "wide-layout", "wideLayout", "classic", oneOf(["classic", "reverse", "compact", "center", "metadata"])),
  visualField("wide-layout", "wide-align", "wideAlign", "auto", oneOf(["auto", "left", "center", "right"]), {advanced: true}),
  visualField("wide-layout", "wide-margin", "wideMargin", 16, integerBetween(6, 40), {advanced: true}),
  visualField("wide-layout", "wide-gap", "wideGap", 16, integerBetween(0, 32), {advanced: true}),
  visualField("wide-layout", "wide-overflow", "wideOverflow", "ellipsis", oneOf(["ellipsis", "clip", "scroll"]), {when: "title"}),
  visualField("wide-layout", "wide-speed", "wideScrollSpeed", 32, integerBetween(8, 96), {when: "scroll"}),
  ...WIDE_ORDER.map((key, index) => visualField("wide-layout", "wide-" + key.toLowerCase() + "-order",
    "wide" + key + "Order", 10 * (index + 1), integerBetween(0, 99), {advanced: true, when: key})),
  visualField("wide-type", "wide-font", "font", "Inter, Noto Sans, Sans", textValue(60, "Inter, Noto Sans, Sans")),
  visualField("wide-type", "wide-text", "wideText", "", textValue(80)),
  ...WIDE_TEXT.flatMap(([id, key, size, color]) => [
    visualField("wide-type", "wide-" + id + "-color", "wide" + key + "Color",
      color, color ? readColor : optionalColor, {when: key, color: true, rowId: "wide-" + id + "-style-row"}),
    visualField("wide-type", "wide-" + id + "-size", "wide" + key + "Size",
      size, integerBetween(8, 40), {when: key}),
  ]),
  visualField("wide-progress", "wide-bar-width", "wideBarWidth", 6, integerBetween(1, 20), {when: "Progress", advanced: true}),
  visualField("wide-progress", "wide-bar-color", "wideBarColor", "", optionalColor, {color: true, when: "Progress", advanced: true}),
  visualField("background", "wide-accent", "accent", "#67e8ba", readColor, {color: true}),
  visualField("cover", "dim-paused", "dimCover", false, (value) => value, {checkbox: true, when: "thumbnail"}),
  visualField("cover", "pause-darken", "wideDim", 42, integerBetween(0, 100), {when: "wideDim"}),
];
const controlField = (section, id, key, initial, parse, options = {}) =>
  visualField(section, id, key, initial, parse, {...options, scope: options.scope ?? "controls"});
const checkbox = (value) => value;
const stateColor = optionalColor;
const CONTROL_FIELDS = [
  controlField("feedback", "animate", "animate", true, checkbox, {checkbox: true}),
  controlField("feedback", "animation-ms", "animationMs", 240, integerBetween(100, 1000), {advanced: true, when: "animate"}),
  controlField("feedback", "animation-intensity", "animationIntensity", 65, integerBetween(10, 100), {advanced: true, when: "animate"}),
  controlField("feedback", "feedback-ms", "feedbackMs", 520, integerBetween(0, 3000)),
];
const LIKE_FIELDS = [
  controlField("symbol", "like-symbol", "likeSymbol", "circle", oneOf(["circle", "plain", "heart"])),
  controlField("cover", "cover-crop", "likeCoverCrop", true, checkbox, {checkbox: true, when: "cover"}),
  controlField("cover", "like-cover-darken", "likeCoverDarken", 0, integerBetween(0, 100), {when: "cover"}),
  controlField("music", "show-title", "likeTitle", false, checkbox, {checkbox: true}),
  controlField("music", "show-artist", "likeArtist", false, checkbox, {checkbox: true}),
  controlField("control-state", "like-text-color", "textColor", "", optionalColor,
    {scope: "variant", color: true, when: "stateText"}),
  controlField("control-state", "like-text-size", "textSize", "", (value) => value === "" ? 0 : integerBetween(8, 40)(value),
    {scope: "variant", when: "stateText"}),
  controlField("control-state", "like-glow", "glow", false, checkbox, {checkbox: true}),
  controlField("feedback", "like-animation", "likeAnimation", true, checkbox, {checkbox: true}),
  controlField("feedback", "like-animation-ms", "likeAnimationMs", 550, integerBetween(100, 1500),
    {advanced: true, when: "likeAnimation"}),
  controlField("feedback", "like-intensity", "likeIntensity", 70, integerBetween(10, 100),
    {advanced: true, when: "likeAnimation"}),
  controlField("feedback", "like-error", "likeError", true, checkbox, {checkbox: true}),
];
const DISPLAY_VOLUME_FIELDS = [
  controlField("volume-display", "volume-mode", "volumeMode", "off", oneOf(["off", "always", "pressed"])),
  controlField("volume-display", "show-step", "showStep", false, checkbox, {checkbox: true}),
  controlField("volume-display", "volume-display-ms", "volumeMs", 1000, integerBetween(250, 5000), {when: "temporary"}),
  controlField("volume-display", "show-bar", "showBar", false, checkbox, {checkbox: true}),
  controlField("volume-display", "bar-color", "barColor", "#9adbd4", readColor, {color: true, advanced: true, when: "bar"}),
  controlField("volume-display", "bar-width", "barWidth", 6, integerBetween(2, 16), {advanced: true, when: "bar"}),
];
const STATE_FIELDS = [
  controlField("control-state", "control-show-text", "showStateText", false, checkbox, {checkbox: true}),
  controlField("control-state", "control-text", "text", "", textValue(60), {scope: "variant", when: "stateText"}),
  controlField("control-state", "control-color", "color", "", stateColor, {scope: "variant", color: true}),
  controlField("control-state", "control-opacity", "opacity", 100, integerBetween(0, 100), {scope: "variant", advanced: true}),
];
const LIGHT_FIELDS = [
  controlField("indicator", "indicator", "indicator", true, checkbox, {checkbox: true}),
  controlField("indicator", "glow", "glow", false, checkbox, {checkbox: true}),
  controlField("indicator", "indicator-color", "indicatorColor", "#9adbd4", readColor, {color: true, when: "lightColor"}),
  controlField("indicator", "indicator-size", "indicatorSize", 10, integerBetween(4, 32), {advanced: true, when: "light"}),
  controlField("indicator", "indicator-x", "indicatorX", 84, integerBetween(0, 100), {advanced: true, when: "light"}),
  controlField("indicator", "indicator-y", "indicatorY", 16, integerBetween(0, 100), {advanced: true, when: "light"}),
];
const LAYER_FIELDS = [
  visualField("layer", "crop", "crop", false, (value) => value === "true", {advanced: true, when: "image"}),
  visualField("layer", "image-scale", "scale", 100, integerBetween(10, 400), {advanced: true, when: "image"}),
  visualField("layer", "image-x", "x", 0, integerBetween(-100, 100), {advanced: true, when: "image"}),
  visualField("layer", "image-y", "y", 0, integerBetween(-100, 100), {advanced: true, when: "image"}),
  visualField("layer", "image-opacity", "opacity", 100, integerBetween(0, 100), {advanced: true, when: "image"}),
];

function inspectorSurface(packet) {
  const {coordinates, controller, width, height} = packet.payload;
  if (controller === "Encoder") return "physical";
  if (!coordinates || controller !== "Keypad" || !validId(packet.device)) return null;
  const {column, row} = coordinates;
  if (row === 3 && Number.isInteger(column) && column >= 0 && column < 5) return "physical";
  if (width === 196 && height === 196 && Number.isInteger(row) && Number.isInteger(column)
      && row >= 0 && row < 3 && column >= 0 && column < 5 && row * 5 + column < 13) return "square";
  return "other";
}

function visualEditor(root, kind, send, changed, restoreBehavior, volumeStep, wideOptions) {
  const get = (id) => document.querySelector("#visual-" + id);
  const note = get("surface-note");
  const state = get("preview-state");
  const preview = get("preview");
  const previewStatus = get("preview-status");
  let intactArtwork = false;
  const status = get("status");
  const layer = get("layer");
  const file = get("file");
  const remove = get("remove");
  const restoreAction = get("reset-action");
  const supported = UNSUPPORTED_IMAGES.has(kind);
  const play = kind === "playpause";
  const wide = kind === "widekey";
  const like = kind === "like";
  const playlist = kind === "playlist";
  const font = get(wide ? "wide-font" : "font");
  const family = get(wide ? "wide-font-family" : "font-family");
  const families = wide ? ["Inter, Noto Sans, Sans", ...FONT_FAMILIES] : FONT_FAMILIES;
  for (const value of [...families, ""]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value || "Outra fonte instalada…";
    family.append(option);
  }
  const contextual = like || playlist;
  const targetSurface = wide ? "wide-preview" : "square";
  const variableVolume = kind === "volumeup" || kind === "volumedown";
  const hasVolume = variableVolume || kind === "mute";
  const hasIndicator = kind === "shuffle" || kind === "repeat" || playlist;
  const variants = STATE_ACTIONS[kind];
  const variant = get("control-state");
  const layerOptions = Array.from(layer.options);
  const layerNames = wide ? ["background", "unavailable", "noMusic"] : [...IMAGE_LAYERS, ...Object.keys(variants ?? {}).map((key) => STATE_LAYERS[key])];
  const localFields = play || wide ? [] : CONTROL_FIELDS.filter(({key}) => kind !== "mute" || key !== "feedbackMs");
  if (hasVolume) {
    localFields.push(...DISPLAY_VOLUME_FIELDS.filter(({key}) => variableVolume || !["volumeMs", "showStep"].includes(key))
      .map((field) => !variableVolume && field.key === "volumeMode" ? {...field, parse: oneOf(["off", "always"])} : field));
  }
  if (variants) localFields.push(...STATE_FIELDS.filter(({key}) => hasIndicator || like || key !== "opacity"));
  if (hasIndicator) localFields.push(...LIGHT_FIELDS.map((field) =>
    playlist && field.key === "indicator" ? {...field, initial: false} : field));
  if (like) localFields.push(...LIKE_FIELDS);
  if (playlist) localFields.push(
    controlField("symbol", "show-icon", "playlistShowSymbol", false, (value) => value, {checkbox: true}),
    ...LIKE_FIELDS.filter(({key, scope}) =>
    scope === "variant" || ["likeCoverCrop", "likeCoverDarken", "likeTitle", "likeArtist", "likeError"].includes(key))
    .map((field) => ({...field, initial: field.key === "likeError" ? false : field.initial,
      key: {likeCoverCrop: "playlistCoverCrop", likeCoverDarken: "playlistCoverDarken",
      likeTitle: "playlistName", likeArtist: "playlistCount", likeError: "playlistError"}[field.key] ?? field.key})));
  const styleFields = wide ? WIDE_FIELDS_VISUAL : play || contextual ? [...VISUAL_FIELDS.map((field) => field.key === "backgroundMode" ? {
    ...field, initial: play || playlist ? "cover" : "solid", parse: oneOf(["cover", "solid", "transparent", "gradient", "image"]),
  } : field), ...(play ? PLAY_FIELDS : [])] : VISUAL_FIELDS;
  const fields = [...styleFields, ...localFields, ...LAYER_FIELDS].map((field) => ({
    ...field, input: get(field.id), row: get(field.rowId ?? field.id + "-row"),
    picker: field.color ? get(field.id + "-picker") : null,
  }));
  const resets = ["background", "symbol", "images", "text", "geometry", "states", "all"];
  if (play) resets.push("cover", "music", "progress");
  if (wide) resets.push("cover", "wide-content", "wide-layout", "wide-type", "wide-progress");
  for (const section of localFields.map(({section}) => section)) {
    if (!resets.includes(section)) resets.push(section);
  }
  const invalid = new Set();
  const removed = new Map();
  let working;
  let editable = false;
  let compatible = true;
  let surface = null;
  let mode = "basic";
  let sequence = 0;
  let queuedPreview;
  let previewRequest;
  let previewTimer;
  let previewDeadline;
  let uploadRequest;
  let uploadDeadline;
  let requestedLayer;

  const ready = () => editable && compatible && surface === targetSurface;

  function backgroundMode() {
    if (working?.backgroundMode) return working.backgroundMode;
    if (playlist) return "cover";
    if (!play || (working?.background?.asset && !working.backgroundUsesMode)) return "solid";
    return "cover";
  }

  function hasLayer(name) {
    if (name === "unsupported") return supported;
    if (name === "noMusic") return play || wide || like;
    if (name === "background" && contextual) return backgroundMode() === "image";
    if (name === "background" && wide) return backgroundMode() === "image";
    if (name === "background" && play) {
      const mode = backgroundMode();
      return mode === "image" || (mode !== "cover" && Boolean(working?.background?.asset) && !working.backgroundUsesMode);
    }
    return layerNames.includes(name);
  }

  function updateLayers(preferred = layer.value, refreshFields = false) {
    const previous = layer.value;
    const choices = layerOptions.filter(({value}) => {
      const visibleSymbol = !(play && working?.showIcon === false && ["symbol", "unavailable"].includes(value));
      const basic = ["background", "symbol"].includes(value) || value === "noMusic" && (wide || play || like);
      return hasLayer(value) && visibleSymbol && (basic || mode === "advanced" || working?.[value]?.asset);
    });
    setMenuOptions(layer, choices, preferred);
    if (refreshFields || layer.value !== previous) {
      for (const field of fields.filter(({section}) => section === "layer")) {
        invalid.delete(field.id);
        display(field);
      }
    }
  }

  function conditions() {
    const background = backgroundMode();
    const text = working?.textVisible !== false;
    const controls = working?.controls;
    return {
      paint: background !== "transparent" && (wide || background !== "cover"),
      blur: background === "blur",
      gradient: background === "gradient",
      background: background !== "transparent" || Boolean(working?.background?.asset),
      symbol: !working?.symbol?.asset,
      text,
      typography: text || play && (working?.showTitle !== false || working?.showArtist === true)
        || playlist && (controls?.playlistName || controls?.playlistCount)
        || !play && (controls?.showStateText || controls?.showStep || ["always", "pressed"].includes(controls?.volumeMode)),
      animate: controls?.animate !== false,
      likeAnimation: controls?.likeAnimation !== false,
      temporary: controls?.volumeMode === "pressed",
      bar: controls?.showBar === true,
      stateText: controls?.showStateText === true,
      light: controls?.indicator ?? !playlist,
      lightColor: (controls?.indicator ?? !playlist) || controls?.glow === true,
      image: Boolean(working?.[layer.value]?.asset),
      cover: background === "cover",
      dimCover: background === "cover" && working?.dimPaused !== false,
      thumbnail: working?.showCover !== false && working?.wideLayout !== "compact",
      wideDim: working?.showCover !== false && working?.wideLayout !== "compact" && working?.dimCover === true,
      title: working?.showTitle !== false,
      scroll: working?.showTitle !== false && working?.wideOverflow === "scroll",
      ...Object.fromEntries(WIDE_TEXT.map(([id, key]) => [key, key === "Custom" ? Boolean(working?.wideText)
        : working?.["show" + key] ?? ["Playback", "Title", "Artist", "Elapsed", "Duration"].includes(key)])),
      Progress: working?.showProgress !== false,
      Indicators: Boolean(working?.showVolume || working?.showShuffle || working?.showRepeat || working?.showLike),
      indicators: Boolean(working?.showVolume || working?.showShuffle || working?.showRepeat || working?.showLike),
      Times: working?.showElapsed !== false || working?.showDuration !== false || working?.showRemaining === true,
    };
  }

  function visible(field, flags) {
    if (play && working?.showIcon === false && field.key !== "showIcon"
        && (field.section === "symbol" || field.section === "geometry")) return false;
    return (!field.advanced || mode === "advanced") && (!field.when || flags[field.when]);
  }

  function enable(value) {
    editable = value;
    const active = ready();
    updateLayers();
    if (play || contextual) {
      get("cover-section").hidden = backgroundMode() !== "cover";
    }
    if (wide) {
      get("cover-section").hidden = working?.showCover === false || working?.wideLayout === "compact";
      get("wide-art-note").hidden = !["cover", "blur"].includes(backgroundMode()) && !working?.autoAccent
        && get("cover-section").hidden;
    }
    const flags = conditions();
    for (const field of fields) {
      const relevant = visible(field, flags);
      if (field.row) field.row.hidden = !relevant;
      const unavailableForArt = state.value === "actual" && intactArtwork && ARTWORK_TRANSFORMS.has(field.key);
      field.input.disabled = !active || !relevant || unavailableForArt;
      if (field.picker) field.picker.disabled = field.input.disabled;
      if ((!relevant || unavailableForArt) && invalid.delete(field.id)) display(field);
    }
    family.disabled = font.disabled;
    state.disabled = layer.disabled = !active;
    variant.disabled = get("control-image").disabled = !active;
    file.disabled = !active || Boolean(uploadRequest);
    remove.disabled = !active || (!flags.image && !removed.has(layer.value));
    remove.textContent = flags.image ? "Remover imagem" : "Restaurar imagem retirada";
    get("reset-layer").disabled = !active || !flags.image;
    get("edit-states").disabled = !active;
    restoreAction.disabled = !active || !restoreBehavior;
    for (const section of resets) get("reset-" + section).disabled = !active;
  }

  function display(field) {
    let initial = field.key === "crop" && ["background", "noMusic"].includes(layer.value) ? true : field.initial;
    if (play && backgroundMode() === "cover" && field.key === "radius") initial = 0;
    let source = working;
    if (field.section === "layer") source = working?.[layer.value];
    if (field.scope === "controls") source = working?.controls;
    if (field.scope === "variant") {
      source = working?.controls?.[variant.value];
      if (field.key === "text") initial = variants?.[variant.value] ?? initial;
    }
    if (field.key === "playlistShowSymbol") {
      initial = Boolean(working?.symbol?.asset)
        || VISUAL_FIELDS.some(({key, initial}) => key.startsWith("symbol")
          && working?.[key] !== undefined && working[key] !== initial)
        || Boolean(working?.controls?.[variant.value]?.color);
    }
    const stored = source?.[field.key];
    let value = field.key === "backgroundMode" ? backgroundMode() : stored ?? initial;
    if (contextual && field.key === "textSize" && field.scope === "variant" && value === 0) value = "";
    if (field.checkbox) {
      field.input.checked = value === true;
    } else {
      const input = String(value);
      const parsed = field.parse(input);
      field.input.value = parsed === null ? String(initial) : String(parsed);
      if (field.picker) field.picker.value = field.input.value || "#f0f2f5";
      if (field.input === font) {
        family.value = families.includes(font.value) ? font.value : "";
        font.hidden = Boolean(family.value);
      }
    }
    field.input.removeAttribute("aria-invalid");
  }

  family.onchange = () => {
    if (family.disabled) return;
    font.hidden = Boolean(family.value);
    if (!family.value) {
      font.focus();
      return;
    }
    font.value = family.value;
    font.oninput();
    font.onchange();
  };

  function show(style) {
    working = style;
    compatible = style === undefined || (object(style) && style.schemaVersion === VISUAL_SCHEMA);
    if (!compatible) {
      closeVisualRequests();
      previewStatus.textContent = "A versão da aparência requer um plugin compatível.";
    }
    invalid.clear();
    for (const field of fields) display(field);
    enable(editable);
  }

  function draft() {
    return invalid.size ? null : working;
  }

  function setMode(value) {
    mode = value;
    root.dataset.mode = value;
    get("basic").setAttribute("aria-pressed", String(value === "basic"));
    get("advanced").setAttribute("aria-pressed", String(value === "advanced"));
    enable(editable);
  }

  function setSurface(value) {
    if (!value || value === surface) return;
    surface = value;
    root.hidden = value !== targetSurface;
    note.hidden = value === targetSurface;
    note.textContent = value === "physical" ? "Este controle físico não tem LCD."
      : value === "other" ? "A aparência compartilhada está disponível nas teclas LCD quadradas." : "";
    if (value !== targetSurface) closeVisualRequests();
    enable(editable);
  }

  function refresh(force = false) {
    if (!ready()) return;
    if (force === true) queuedPreview = undefined;
    const style = draft();
    if (style === null) {
      queuedPreview = undefined;
      previewRequest = undefined;
      clearTimeout(previewTimer);
      clearTimeout(previewDeadline);
      return;
    }
    let visual = null;
    if (style) {
      visual = {schemaVersion: VISUAL_SCHEMA};
      for (const {key} of styleFields) if (Object.hasOwn(style, key)) visual[key] = style[key];
      if (play && Object.hasOwn(style, "backgroundUsesMode")) visual.backgroundUsesMode = style.backgroundUsesMode;
      for (const name of layerNames) {
        if (object(style[name])) visual[name] = Object.fromEntries(
          Object.entries(style[name]).filter(([key]) => IMAGE_KEYS.includes(key)),
        );
      }
      if (!play && object(style.controls)) {
        visual.controls = {};
        for (const field of localFields.filter(({scope}) => scope === "controls")) {
          if (Object.hasOwn(style.controls, field.key)) visual.controls[field.key] = style.controls[field.key];
        }
        for (const key of Object.keys(variants ?? {})) {
          if (object(style.controls[key])) {
            visual.controls[key] = Object.fromEntries(Object.entries(style.controls[key]).filter(
              ([option]) => localFields.some((field) => field.scope === "variant" && field.key === option),
            ));
          }
        }
      }
    }
    const requestStyle = {visual, state: state.value};
    if (wide) requestStyle.wide = wideOptions?.();
    if (playlist) Object.assign(requestStyle, wideOptions?.());
    const method = document.querySelector("#volume-method-row");
    if (method && !method.hidden) requestStyle.volumeMethod = document.querySelector("#volume-method").value;
    if (variableVolume) {
      const step = volumeStep?.();
      if (Number.isInteger(step) && step >= 1 && step <= 100) requestStyle.volumeStep = step;
    }
    if (sameVisual(queuedPreview, requestStyle)) return;
    queuedPreview = requestStyle;
    previewRequest = undefined;
    clearTimeout(previewTimer);
    clearTimeout(previewDeadline);
    previewTimer = setTimeout(() => {
      if (!ready()) return;
      const request = ++sequence;
      if (!send("sendToPlugin", {command: "visual-preview", request, ...requestStyle})) {
        previewStatus.textContent = "Não foi possível solicitar a prévia.";
        queuedPreview = undefined;
        return;
      }
      previewRequest = request;
      previewDeadline = setTimeout(() => {
        previewRequest = undefined;
        queuedPreview = undefined;
        previewStatus.textContent = "O plugin não respondeu à prévia.";
      }, RESPONSE_TIMEOUT);
    }, PREVIEW_DELAY);
  }

  function inputChanged(field) {
    if (!ready() || field.input.disabled) return;
    const value = field.parse(field.checkbox ? field.input.checked : field.input.value);
    if (value === null) {
      invalid.add(field.id);
      field.input.setAttribute("aria-invalid", "true");
    } else {
      invalid.delete(field.id);
      field.input.removeAttribute("aria-invalid");
      if (field.picker) field.picker.value = value || "#f0f2f5";
      working = {schemaVersion: VISUAL_SCHEMA, ...working};
      if (field.section === "layer") {
        working[layer.value] = {...working[layer.value], [field.key]: value};
      } else if (field.scope === "variant") {
        working.controls = {...working.controls, [variant.value]: {...working.controls?.[variant.value], [field.key]: value}};
      } else if (field.scope === "controls") {
        working.controls = {...working.controls, [field.key]: value};
      } else {
        working[field.key] = value;
        if (wide && field.key === "backgroundMode") chooseLayer(value === "image" ? "background" : "noMusic");
        if (contextual && field.key === "backgroundMode") chooseLayer(value === "image" ? "background" : "symbol");
        if (play && field.key === "backgroundMode") {
          working.backgroundUsesMode = true;
          chooseLayer(value === "image" ? "background" : "symbol");
        }
      }
    }
    enable(editable);
    changed();
  }

  function chooseLayer(value) {
    if (!hasLayer(value)) return;
    updateLayers(value, true);
    enable(editable);
  }

  function setAsset(name, asset) {
    working = {schemaVersion: VISUAL_SCHEMA, ...working, [name]: {...working?.[name], asset}};
    chooseLayer(layer.value);
    changed();
  }

  function reset(section) {
    if (!ready()) return;
    const result = {schemaVersion: VISUAL_SCHEMA, ...working};
    for (const field of styleFields) {
      if (field.section === section || section === "all") {
        delete result[field.key];
        invalid.delete(field.id);
      }
    }
    if (play && (section === "background" || section === "all")) result.backgroundUsesMode = true;
    if (object(result.controls)) {
      const controls = {...result.controls};
      for (const field of localFields) {
        if (field.section !== section && section !== "all") continue;
        invalid.delete(field.id);
        if (field.scope === "controls" && (section !== "control-state" || field.key !== "showStateText")) delete controls[field.key];
      }
      if (section === "control-state" || section === "all") {
        for (const name of section === "all" ? Object.keys(variants ?? {}) : [variant.value]) {
          if (!object(controls[name])) continue;
          const look = {...controls[name]};
          for (const field of localFields.filter(({scope}) => scope === "variant")) delete look[field.key];
          if (Object.keys(look).length) controls[name] = look;
          else delete controls[name];
        }
      }
      if (Object.keys(controls).length) result.controls = controls;
      else delete result.controls;
    }
    const layers = {
      images: wide ? layerNames : ["background", "symbol"], states: play ? ["unavailable", "noMusic"] : ["unavailable", "unsupported"],
      "control-state": [STATE_LAYERS[variant.value]], layer: [layer.value],
      all: layerNames.filter((name) => play || wide || name !== "noMusic"),
    }[section] ?? [];
    if (uploadRequest && layers.includes(requestedLayer)) finishUpload("");
    for (const name of layers) {
      if (!object(result[name])) continue;
      const values = {...result[name]};
      for (const key of IMAGE_KEYS) if (section !== "layer" || key !== "asset") delete values[key];
      if (Object.keys(values).length) result[name] = values;
      else delete result[name];
      if (section !== "layer") removed.delete(name);
    }
    if (layers.includes(layer.value)) {
      for (const field of LAYER_FIELDS) invalid.delete(field.id);
    }
    working = result;
    for (const field of fields) {
      if (field.section === section || section === "all" || (field.section === "layer" && layers.includes(layer.value))) display(field);
    }
    enable(editable);
    changed();
  }

  async function importFile() {
    const selected = file.files?.[0];
    const name = layer.value;
    if (!selected || !ready() || uploadRequest || !hasLayer(name)) return;
    file.value = "";
    if (selected.size < 1 || selected.size > UPLOAD_LIMIT) {
      status.textContent = "Selecione uma imagem de até 768 KiB.";
      return;
    }
    requestedLayer = name;
    const request = uploadRequest = ++sequence;
    enable(editable);
    status.textContent = "Validando imagem…";
    try {
      const bytes = new Uint8Array(await selected.arrayBuffer());
      if (uploadRequest !== request || !ready()) return;
      if (bytes.length < 1 || bytes.length > UPLOAD_LIMIT) throw new Error();
      let data = "";
      for (let offset = 0; offset < bytes.length; offset += 8192) {
        data += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
      }
      if (!send("sendToPlugin", {command: "visual-import", request, data: btoa(data)})) throw new Error();
      uploadDeadline = setTimeout(() => finishUpload("O plugin não confirmou a importação."), RESPONSE_TIMEOUT);
    } catch {
      if (uploadRequest === request) finishUpload("Não foi possível ler ou enviar a imagem.");
    }
  }

  function finishUpload(message) {
    clearTimeout(uploadDeadline);
    uploadRequest = undefined;
    status.textContent = message;
    enable(editable);
  }

  function receive(payload) {
    if (!ready()) return;
    if (payload.visualStateChanged === true && state.value === "actual") {
      queuedPreview = undefined;
      refresh();
    }
    const frame = payload.visualPreview;
    if (previewRequest !== undefined && object(frame) && frame.request === previewRequest
        && typeof frame.image === "string" && /^data:image\/png;base64,[a-z0-9+/=]+$/i.test(frame.image)) {
      previewRequest = undefined;
      clearTimeout(previewDeadline);
      preview.src = frame.image;
      preview.hidden = false;
      intactArtwork = !play && frame.intactArtwork === true;
      const note = intactArtwork && (wide
        ? "Miniatura preservada. Recorte, escurecimento da capa, desfoque e destaque extraído ficam indisponíveis para esta imagem."
        : "Capa preservada em área própria. Recorte e escurecimento da capa ficam indisponíveis para esta imagem.");
      previewStatus.textContent = [frame.state, note, frame.lcd === false && "Envio ao LCD ainda não confirmado."]
        .filter(Boolean).join(" · ");
      enable(editable);
    }
    const imported = payload.visualImport;
    if (uploadRequest && object(imported) && imported.request === uploadRequest) {
      if (typeof imported.asset === "string" && ASSET_ID.test(imported.asset)) {
        removed.delete(requestedLayer);
        setAsset(requestedLayer, imported.asset);
        finishUpload("Imagem importada.");
      } else {
        const error = imported.error;
        finishUpload(typeof error === "string" && error.length <= 180 ? error : "Imagem não importada.");
      }
    }
  }

  function closeVisualRequests() {
    clearTimeout(previewTimer);
    clearTimeout(previewDeadline);
    clearTimeout(uploadDeadline);
    uploadRequest = previewRequest = queuedPreview = undefined;
    preview.hidden = true;
    preview.removeAttribute("src");
    previewStatus.textContent = "";
    status.textContent = "";
  }

  for (const field of fields) {
    field.input.oninput = () => inputChanged(field);
    field.input.onchange = () => {
      if (ready() && !field.input.disabled) changed(true);
    };
    field.input.onblur = () => {
      if (field.color && !invalid.has(field.id)) display(field);
    };
    if (field.picker) {
      field.picker.oninput = () => {
        field.input.value = field.picker.value;
        inputChanged(field);
      };
      field.picker.onchange = field.input.onchange;
    }
  }
  for (const section of resets) get("reset-" + section).onclick = () => reset(section);
  restoreAction.hidden = !restoreBehavior;
  restoreAction.onclick = () => {
    if (restoreAction.disabled) return;
    restoreBehavior();
    reset("all");
  };
  get("reset-layer").onclick = () => reset("layer");
  get("edit-states").onclick = () => {
    setMode("advanced");
    chooseLayer(play && working?.showIcon === false ? "noMusic" : "unavailable");
    const section = layer.closest("details");
    if (section) section.open = true;
    layer.focus();
  };
  for (const level of ["basic", "advanced"]) {
    get(level).onclick = () => {
      const hadInvalidFields = invalid.size > 0;
      setMode(level);
      if (hadInvalidFields && !invalid.size) changed();
    };
  }
  get("preview-unsupported").hidden = !supported;
  for (const id of ["mode-cover", "mode-image", "preview-playing", "preview-paused",
    "preview-stopped", "preview-empty", "music-section", "progress-section"]) get(id).hidden = !play;
  get("preview-ready").hidden = play || wide || contextual;
  for (const name of ["liked", "unliked"]) get("preview-" + name).hidden = !wide;
  for (const name of ["no-music", "auth", "added", "loading", "working", "quota"]) {
    get("preview-" + name).hidden = !like;
  }
  if (play) {
    get("mode-transparent").hidden = true;
    get("symbol-section").open = true;
    get("symbol-label").textContent = "Cor do Play/Pause";
  }
  if (playlist) {
    for (const id of ["mode-cover", "mode-image", "music-section", "preview-auth"]) get(id).hidden = false;
    for (const name of ["active", "inactive", "paused", "unknown", "connection", "album", "track", "context"]) {
      get("preview-playlist-" + name).hidden = false;
    }
    for (const [id, label] of [["show-icon", "Exibir símbolo"], ["show-title", "Exibir nome do conteúdo"], ["show-artist", "Exibir quantidade de músicas ou itens"]]) {
      for (const node of get(id + "-row").childNodes ?? []) {
        if (node.nodeType === 3 && node.textContent.trim()) node.textContent = label + " ";
      }
    }
  }
  if (like) {
    for (const id of ["mode-cover", "mode-image", "music-section"]) get(id).hidden = false;
    for (const id of ["dim-paused", "pause-darken"]) get(id + "-row").hidden = true;
    get("preview-error").textContent = "Falha de conexão (exemplo)";
    get("preview-error").value = "connection";
  }
  if (wide) {
    root.dataset.kind = "wide";
    get("wide-content").hidden = false;
    get("wide-content").open = true;
    get("cover-section").open = true;
    for (const id of ["mode-blur", "wide-layout-section", "wide-type-section", "wide-progress-section"]) get(id).hidden = false;
    get("cover-crop-row").hidden = true;
    get("cover-crop").disabled = true;
    get("background-title").textContent = "Aparência";
    get("preview-title").textContent = "Pré-visualização";
    get("preview-unavailable").textContent = "Player indisponível (exemplo)";
    get("preview-empty").textContent = "Sem mídia (exemplo)";
    get("mode-cover").textContent = "Capa em tela inteira";
    get("layer-no-music").textContent = "Sem mídia";
    get("layer-unavailable").textContent = "Player indisponível";
    preview.width = 452;
    preview.height = 196;
    preview.alt = "Prévia da Wide Key";
    for (const id of ["symbol", "text", "states", "geometry"]) get(id + "-section").hidden = true;
    for (const id of ["mode-cover", "mode-image", "preview-playing",
      "preview-paused", "preview-empty"]) get(id).hidden = false;
  }
  for (const [section, visible] of Object.entries({
    "volume-display": hasVolume, "control-state": Boolean(variants), indicator: hasIndicator, feedback: !play && !wide,
  })) get(section + "-section").hidden = !visible;
  for (const id of ["show-step", "volume-display-ms"]) get(id + "-row").hidden = !variableVolume;
  get("volume-mode-pressed").hidden = !variableVolume;
  get("feedback-ms-row").hidden = play || wide || kind === "mute";
  get("control-opacity-row").hidden = !hasIndicator && !like;
  for (const name of Object.keys(STATE_LAYERS)) {
    const nameLabel = variants?.[name];
    const previewOption = get("preview-" + name);
    const editOption = get("control-" + name);
    const layerOption = get("layer-state-" + name);
    previewOption.hidden = editOption.hidden = !nameLabel;
    if (nameLabel) {
      previewOption.textContent = nameLabel + " (exemplo)";
      editOption.textContent = nameLabel;
      layerOption.textContent = "Imagem · " + nameLabel;
    }
  }
  for (const name of ["low", "high"]) get("preview-" + name).hidden = !variableVolume;
  for (const name of ["pressed", "error"]) get("preview-" + name).hidden = play || wide;
  get("preview-temporary-volume").hidden = !variableVolume;
  for (const select of [get("mode"), state, variant, get("volume-mode")]) {
    setMenuOptions(select, Array.from(select.options).filter((option) => !option.hidden));
  }
  variant.value = "off";
  variant.onchange = () => {
    if (!ready() || !Object.hasOwn(variants ?? {}, variant.value)) return;
    const hadInvalid = invalid.size > 0;
    for (const field of fields.filter(({scope}) => scope === "variant")) {
      invalid.delete(field.id);
      display(field);
    }
    state.value = variant.value;
    enable(editable);
    if (hadInvalid) changed();
    else refresh();
  };
  get("control-image").onclick = () => {
    if (!ready() || !variants?.[variant.value]) return;
    setMode("advanced");
    chooseLayer(STATE_LAYERS[variant.value]);
    const section = layer.closest("details");
    if (section) section.open = true;
    layer.focus();
  };
  state.value = "actual";
  state.onchange = () => {
    intactArtwork = false;
    enable(editable);
    refresh();
  };
  layer.value = wide ? "noMusic" : play ? "symbol" : "background";
  layer.onchange = () => { chooseLayer(layer.value); changed(); };
  file.onchange = importFile;
  remove.onclick = () => {
    if (!ready() || remove.disabled) return;
    const current = working?.[layer.value]?.asset;
    if (current) {
      removed.set(layer.value, current);
      setAsset(layer.value, "");
      status.textContent = "Imagem retirada desta camada.";
    } else if (removed.has(layer.value)) {
      const asset = removed.get(layer.value);
      removed.delete(layer.value);
      setAsset(layer.value, asset);
      status.textContent = "Imagem restaurada.";
    }
  };
  root.hidden = note.hidden = true;
  closeVisualRequests();
  show();
  setMode("basic");
  return {show, setSurface, enable, draft, refresh, receive, compatible: () => compatible,
    getLayer() { return ready() && hasLayer(layer.value) ? layer.value : null; },
    useImage(asset) {
      if (ready() && hasLayer(layer.value)) setAsset(layer.value, asset);
    },
    close() {
    editable = false;
    closeVisualRequests();
    enable(false);
  }};
}
