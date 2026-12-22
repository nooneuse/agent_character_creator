// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { backgrounds, presets, previewBackground, resolveLighting } from "../web/lighting_settings.js";

const source = readFileSync(new URL("../web/theme.js", import.meta.url), "utf8");

// Run the blocking head script before attaching the picker, as on first paint.
function load({ scheme, saved, blocked, noMedia } = {}) {
  const root = { dataset: {} }, picker = { add() {} };
  const document = Object.assign(new EventTarget(), { documentElement: root, querySelector: () => picker });
  const window = new EventTarget();
  const media = { light: new EventTarget(), dark: new EventTarget() };
  function report(value) {
    for (const [name, query] of Object.entries(media)) query.matches = name === value;
    media.light.dispatchEvent(new Event("change"));
  }
  report(scheme);
  if (!noMedia) window.matchMedia = q => q.includes("dark") ? media.dark : media.light;
  const localStorage = {
    getItem() { if (blocked) throw Error("private"); return saved; },
    setItem(key, value) { if (blocked) throw Error("private"); saved = value; },
  };
  const changes = [];
  window.addEventListener("studio-theme-change", () => changes.push(root.dataset.theme));
  runInNewContext(source, { document, window, localStorage, Event, Option: class {} });
  const first = root.dataset.theme;
  document.dispatchEvent(new Event("DOMContentLoaded"));
  const choose = value => { picker.value = value; picker.onchange(); };
  const sync = newValue => window.dispatchEvent(Object.assign(new Event("storage"), {
    key: "studio.theme.v1", newValue,
  }));
  return { first, changes, report, choose, sync, picker, saved: () => saved };
}

test("auto tracks reported light and dark, dark fallback only for missing signals", () => {
  const t = load({ scheme: "light", saved: "invalid" });
  assert.equal(t.first, "light");
  assert.equal(t.picker.value, "auto");
  t.report("dark");
  t.report("light");
  t.report(undefined);
  assert.deepEqual(t.changes, ["light", "dark", "light", "dark"]);
  assert.equal(load({ noMedia: true }).first, "dark");
});

test("saved override paints immediately and syncs across tabs without writing it back", () => {
  const t = load({ scheme: "light", saved: "dark" });
  assert.equal(t.first, "dark");
  t.report("dark");
  t.report("light");
  t.sync("light");
  assert.equal(t.picker.value, "light");
  assert.equal(t.saved(), "dark");
  t.report("dark");
  t.choose("auto");
  assert.equal(t.saved(), "auto");
  assert.deepEqual(t.changes, ["dark", "light", "dark"]);
});

test("blocked browser storage still allows a manual theme", () => {
  const t = load({ blocked: true, scheme: "dark" });
  t.choose("light");
  t.report("dark");
  assert.deepEqual(t.changes, ["dark", "light"]);
});

test("live backgrounds respect manual pins and leave inspection settings unchanged", () => {
  for (const profile of ["candidates", "groups", "assembly", "vrm"]) {
    const reference = resolveLighting(profile, presets.original);
    assert.equal(previewBackground(profile, "auto", "light"), reference.background);
    assert.equal(previewBackground(profile, "auto", "dark"), backgrounds.dark);
    for (const [choice, color] of Object.entries(backgrounds)) {
      for (const theme of ["dark", "light"]) assert.equal(previewBackground(profile, choice, theme), color);
    }
    assert.deepEqual(resolveLighting(profile, presets.original), reference);
  }
});
