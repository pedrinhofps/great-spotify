const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const {runInNewContext} = require("node:vm");
const bundle = path.join(__dirname, "../plugin/io.github.pedrinhofps.greatspotify.sdPlugin");
const code = ["playlist_editor.js", "encoder_editor.js", "inspector.js"]
  .map(file => readFileSync(path.join(bundle, file), "utf8")).join("\n");
const {encoderSettings, movement, actions, volumeAdditions} = runInNewContext(code +
  "\n({encoderSettings,movement,volumeAdditions,actions:Object.keys(DIAL_ACTIONS)})");
const read = (raw, action = "encoder") => encoderSettings(raw, action)?.encoder;

test("Completar volume não altera comandos existentes, passos ou soltura", () => {
  const old = read({schemaVersion: 2, volumeStep: 4, volumeMethod: "mixer"}, "volumeup");
  old.release = movement("previous");
  const result = {...old, ...volumeAdditions(old)};
  assert.equal(old.left.action, "none");
  assert.equal(result.left.action, "volumedown");
  assert.equal(result.right.volumeMethod, "mixer");
  assert.equal(result.right.volumeStep, 4);
  assert.equal(result.press.action, "mute");
  assert.equal(result.release.action, "previous");
  assert.equal(Object.keys(volumeAdditions(result)).length, 0);
});

test("As quatro escolhas iniciais e as onze opções de movimento", () => {
  const routes = read({});
  assert.equal(routes.left.action, "volumedown");
  assert.equal(routes.right.volumeStep, 10);
  assert.equal(routes.press.action, "playpause");
  assert.equal(routes.release.action, "none");
  assert.equal(actions.length, 11);
  for (const action of actions) {
    for (const key of ["left", "right", "press", "release"]) {
      const value = movement(action);
      assert.deepEqual(read({encoder: {...routes, [key]: value}})[key], value);
    }
  }
});

test("Independência, migração e método explícito", () => {
  const value = {schemaVersion: 2, volumeStep: 2, volumeLimit: 10, volumeMethod: "mixer"};
  const saved = read(value, "volumedown");
  assert.equal(saved.left.volumeMethod, "mixer");
  assert.equal(saved.left.volumeStep, 2);
  assert.equal(saved.right.action, "none");
  assert.equal(read({}, "mute").press.action, "mute");
  assert.equal(read({}, "next").press.action, "none");
  const other = read({encoder: saved}, "volumedown");
  other.left.volumeLimit = 90;
  assert.equal(saved.left.volumeLimit, 10);
  assert.equal(read({}).right.volumeMethod, "internal");
});

test("Não sobrescrever versão futura, painel ou ação recursiva", () => {
  assert.equal(read({schemaVersion: 3}), undefined);
  for (const bad of [{version: 2}, {press: {action: "widekey"}}, {left: {action: "encoder"}}]) {
    assert.equal(read({encoder: {...read({}), ...bad}}), undefined);
  }
  assert.equal(movement("like").allowRotation, false);
});
