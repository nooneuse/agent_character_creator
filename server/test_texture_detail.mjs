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
  let open, hair;
  const element = () => ({
    get valueAsNumber() { return Number(this.value); },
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
    addEventListener(name, handler) {
      if (name === "texture-polish") open = handler;
      if (name === "hair-rebuild") hair = handler;
    },
  };
  globalThis.Option = class {};
  const fetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    const payload = JSON.parse(options.body);
    requests.push([url, payload]);
    // Stop after capturing the form submission. No workspace is needed for a request test.
    if (payload.action === "create") return { ok: false, json: async () => ({ error: "test" }) };
    return { ok: true, json: async () => ({ choices, tasks: [] }) };
  };
  t.after(() => {
    globalThis.fetch = fetch;
    delete globalThis.Option;
    delete globalThis.document;
  });
  setupRework(() => project);
  return {
    rebuild: hint => hair({ detail: { project: project.id, revision: project.revision, ...hint } }),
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

test("editing both fields preserves the mode, which clears for other kinds of rework", async t => {
  const { controls, requests, open } = fixture(t, [...assembly, source]);
  const submit = async () => {
    controls.rwGoal.value = "减弱高光";
    controls.rwPreserve.value = "蓝色不变";
    await controls.rwCreate.onclick();
    const body = requests.at(-1)[1];
    assert.equal(body.action, "create");
    assert.equal(body.goal, "减弱高光");
    assert.equal(body.preserve, "蓝色不变");
    return body;
  };
  for (const mode of ["hair", "clothing"]) {
    await open({ mode });
    const body = await submit();
    assert.equal(body.texture_detail, mode);
    assert.deepEqual(body.paths.sort(), [...assembly].sort());
  }
  controls.rigArtExtraLimit.value = "0";
  controls.rwStage.value = "rig";
  await controls.rwStage.onchange();
  assert.equal(controls.rwGoal.value, "减弱高光");
  assert.equal(controls.rwRigLimitRow.hidden, false);
  const rig = await submit();
  assert.equal(rig.texture_detail, undefined);
  assert.equal(rig.rig_art_extra_limit, 0);
  controls.rwRigLimit.value = "5";
  assert.equal((await submit()).rig_art_extra_limit, 5);
  await open({ mode: "hair" });
  assert.equal(controls.rwRigLimitRow.hidden, true);
  assert.equal((await submit()).rig_art_extra_limit, undefined);
  await open({ path: source, group: "batch123", part: "collar" });
  const uv = await submit();
  assert.equal(uv.texture_detail, undefined);
  assert.deepEqual(uv.paths, [source]);
});

test("hair rebuild is isolated from texture polish and pins only the segmented head", async t => {
  const head = "parts/parts_head_segmented.glb";
  const { controls, requests, open, rebuild, selected } = fixture(t, [head, "parts/parts_body_segmented.glb", ...assembly]);
  await open({ mode: "hair" });
  await rebuild({revision: 7});
  assert.equal(controls.rwCreate.disabled, true);
  await rebuild();
  assert.equal(controls.rwStage.value, "groups");
  assert.equal(controls.rwHairMode.value, "whole");
  assert.deepEqual(selected(), [head]);
  controls.rwHairMode.value = "local";
  controls.rwHairMode.onchange();
  assert.equal(controls.rwGoal.value, "");
  controls.rwGoal.value = "重建耳前鬓发";
  await controls.rwCreate.onclick();
  assert.equal(requests.at(-1)[1].hair_rebuild, "local");
  assert.equal(requests.at(-1)[1].texture_detail, undefined);
  await open({ mode: "hair" });
  assert.equal(controls.rwHairForm.hidden, true);
  await controls.rwCreate.onclick();
  assert.equal(requests.at(-1)[1].hair_rebuild, undefined);
  assert.equal(requests.at(-1)[1].texture_detail, "hair");
});

test("hybrid preferences are scoped to this hair form and cleared for independent design",async t=>{
  const {controls:c,requests,rebuild,open}=fixture(t,["parts/parts_head_segmented.glb",...assembly]);
  await rebuild();
  c.rwHairBack.value="keep";
  c.rwHairLocked.value=" head__face \n\nhead__hat";
  c.rwHairFree.value="发尾";
  await c.rwCreate.onclick();
  const plan=requests.at(-1)[1].hair_design;
  assert.equal(plan.method,"hybrid");
  assert.deepEqual(plan.regions,{front:"lock",crown:"sheet",back:"keep",braid:"auto"});
  assert.deepEqual(plan.locked,["head__face","head__hat"]);
  assert.equal(plan.free,"发尾");
  c.rwHairMethod.value="reference";
  c.rwHairMethod.onchange();
  assert.ok(c.rwHairZones.hidden);
  await c.rwCreate.onclick();
  assert.deepEqual(requests.at(-1)[1].hair_design.regions,{});
  await open({mode:"hair"});
  await c.rwCreate.onclick();
  assert.equal(requests.at(-1)[1].hair_design,undefined);
});
