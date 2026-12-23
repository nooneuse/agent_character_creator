// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { setupRework } from "../web/rework.js";

const assembly = ["character.blend", "character_assembly_base.blend", "assembly_params.json",
  "proportion_state.json", "preview_head.glb", "preview_body.glb"].map(name => "work/" + name);
const source = "textures/texture_batch123_01.glb";
const project = { id: "demo", revision: 8, tab: "proportion" };

function fixture(t, choices) {
  const controls = {}, requests = [];
  let open;
  const element = () => ({
    children: [], classList: { toggle() {} }, add() {}, showModal() {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren() { this.children = []; },
    querySelectorAll(selector) {
      return this.children.flatMap(label => label.children ?? [])
        .filter(child => child.type === "checkbox" && (selector !== ":checked" || child.checked));
    },
  });
  globalThis.document = {
    getElementById: id => controls[id] ??= element(), createElement: element,
    addEventListener(name, handler) { if (name === "texture-polish") open = handler; },
  };
  globalThis.Option = class {};
  const fetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    requests.push([url, JSON.parse(options.body)]);
    return { ok: true, json: async () => ({ choices, tasks: [] }) };
  };
  t.after(() => {
    globalThis.fetch = fetch;
    delete globalThis.Option;
    delete globalThis.document;
  });
  setupRework(() => project);
  return {
    controls, requests, open: hint => open({ detail: { project: project.id, revision: project.revision, ...hint } }),
    selected: () => controls.rwFiles.querySelectorAll(":checked").map(box => box.value).sort(),
  };
}

test("hair and clothing open editable assembly drafts with only a revision-checked list request", async t => {
  const { controls, requests, open, selected } = fixture(t, [...assembly, source, "work/other.json"]);
  for (const mode of ["hair", "clothing"]) {
    await open({ mode });
    assert.equal(controls.rwStage.value, "proportion");
    assert.equal(controls.rwCreate.disabled, false);
    assert.deepEqual(selected(), [...assembly].sort());
    assert.match(controls.rwGoal.value, mode === "hair" ? /发丝/ : /服饰/);
    assert.match(controls.rwPreserve.value, /UV/);
  }
  assert.deepEqual(requests, Array(2).fill(["/api/projects/demo/rework",
    { action: "list", expected_revision: 8, stage: "proportion" }]));
});

test("stale, cross-project and unknown assembly hints cannot select a partial draft", async t => {
  const { controls, open, selected } = fixture(t, assembly);
  for (const change of [{ revision: 7 }, { project: "other" }, { mode: "unknown" }]) {
    await open({ mode: "hair", ...change });
    assert.deepEqual(selected(), []);
    assert.equal(controls.rwCreate.disabled, true);
  }
  await open({ mode: "clothing" });
  assert.equal(controls.rwCreate.disabled, false);
});

test("a missing assembly file leaves no partial selection", async t => {
  const incomplete = fixture(t, assembly.slice(1));
  await incomplete.open({ mode: "clothing" });
  assert.deepEqual(incomplete.selected(), []);
  assert.equal(incomplete.controls.rwCreate.disabled, true);
});

test("UV inspection still selects just the requested source texture", async t => {
  const { controls, open, selected } = fixture(t, [...assembly, source]);
  await open({ path: source, group: "batch123", part: "collar" });
  assert.deepEqual(selected(), [source]);
  assert.match(controls.rwGoal.value, /collar/);
  assert.equal(controls.rwCreate.disabled, false);
});
