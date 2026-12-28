// SPDX-License-Identifier: Apache-2.0
// Exercise the Studio rebuild button without HTTP, Blender or a DOM library.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { createVrmPipelineController } from "../web/stage_vrm_pipeline.js";

const guard = await readFile(new URL("../web/impact.js", import.meta.url));
const { guardedFetch } = await import("data:text/javascript;base64," + guard.toString("base64"));

test("expression build only sends the confirmed operation, revision and preview token", async () => {
  let build, approve = false, asks = 0, needs = true;
  const elements = { exprBuildLocalBtn: { addEventListener(event, fn) { build = fn; } }, exprStatus: {} };
  globalThis.document = { getElementById: (id) => elements[id] };
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push([url, JSON.parse(init.body)]);
    return { ok: true, json: async () => ({ revision: 11, impact: { token: "abc", needs_confirmation: needs } }) };
  };
  const controller = createVrmPipelineController({
    getRevision: () => 9, onMutated() {},
    guardedFetch: (url, init) => guardedFetch(url, init, () => { asks++; return approve; }),
  });
  controller.loadProjectData({ project: { id: "demo" } });
  const preview = ["/api/projects/demo/impact", {
    action: "preview", expected_revision: 9, operation: "expressions/build", options: {},
  }];
  const submit = ["/api/projects/demo/expressions/build", { expected_revision: 9, impact_token: "abc" }];
  await build();
  assert.deepEqual(requests.splice(0), [preview]);
  approve = true;
  await build();
  assert.deepEqual(requests.splice(0), [preview, submit]);
  needs = false;
  await build();
  assert.deepEqual(requests, [preview, submit]);
  assert.equal(asks, 2);
});

test("face trial waits for opt-in, successful publication and the new project revision", async () => {
  let build, revision = 3, result = null;
  const elements = {exprBuildLocalBtn: {addEventListener(event, fn) { build = fn; }},
    exprStatus: {}, frFirst: {checked: true}};
  globalThis.document = {getElementById: id => elements[id]};
  const trials = [];
  const controller = createVrmPipelineController({
    getRevision: () => revision,
    guardedFetch: async () => result,
    onMutated: rev => { revision = rev; },
    reduceExpressions: async session => {
      assert.equal(elements.exprBuildLocalBtn.disabled, true);
      trials.push(session);
    },
  });
  controller.loadProjectData({project:{id:"demo"}});
  await build();
  result = {ok:false, json:async () => ({error:"guarded"})};
  await build();
  assert.deepEqual(trials, []);
  result = {ok:true, json:async () => ({revision:5})};
  await build();
  assert.deepEqual(trials, [{id:"demo", revision:5, review:{}}]);
  assert.equal(elements.exprBuildLocalBtn.disabled, false);
  elements.frFirst.checked = false;
  await build();
  assert.equal(trials.length, 1);
});

test("Stage 6 distinguishes unverified mouth coverage from sampled zero stretch", () => {
  const pills = {};
  globalThis.document = { getElementById: (id) => id === "exprStatusPills" ? pills : null };
  const controller = createVrmPipelineController({});
  function render(mouth_aa) {
    controller.loadProjectData({ project: { id: "demo" }, stage56_vrm: { vrm_check: { mouth_aa } } });
    return pills.innerHTML;
  }
  assert.doesNotMatch(render(undefined), /aa /);
  for (const status of ["inconclusive", "not_sampled"]) {
    assert.match(render({ status, sampled_faces: 0, stretched_faces: null }), /覆盖未确认/);
  }
  for (const count of [0, 2]) {
    const html = render({ status: "sampled", sampled_faces: 42, stretched_faces: count });
    assert.ok(html.includes(`aa 采样 42 面 · 疑似拉伸 ${count} 面`));
  }
});

test("directional bindings cannot fill a missing base expression", () => {
  const pills = {};
  globalThis.document = { getElementById: (id) => id === "exprStatusPills" ? pills : null };
  const controller = createVrmPipelineController({});
  const vrm_check = { bound_expression_count: 16, base_expression_count: 12 };
  controller.loadProjectData({ project: { id: "demo" }, stage56_vrm: { vrm_check } });
  assert.match(pills.innerHTML, /表情 12\/13/);
  assert.doesNotMatch(pills.innerHTML, /16\/13/);
});

test("a delayed expression result must not update another project's progress or preview", async () => {
  let build, finish;
  const elements = {
    exprBuildLocalBtn: { addEventListener(event, fn) { build = fn; } },
    exprStatus: {}, exprStatusPills: {},
  };
  globalThis.document = { getElementById: id => elements[id] };
  const updates = [];
  const controller = createVrmPipelineController({
    getRevision: () => 5,
    guardedFetch: () => new Promise(resolve => { finish = resolve; }),
    onMutated: revision => updates.push(revision),
    onVrmUpdated: data => updates.push(data),
  });
  controller.loadProjectData({ project: { id: "first" } });
  const pending = build();
  controller.loadProjectData({ project: { id: "second" },
    stage56_vrm: { vrm_check: { base_expression_count: 3 } } });
  finish({ ok: true, json: async () => ({
    revision: 6, stage56_vrm: { vrm_check: { base_expression_count: 13 } },
  }) });
  await pending;
  assert.deepEqual(updates, []);
  assert.match(elements.exprStatusPills.innerHTML, /表情 3\/13/);
  assert.equal(elements.exprStatus.textContent, "");
  assert.equal(elements.exprBuildLocalBtn.disabled, false);
});

test("successful rebuild notifies only for actual checks and preserves the caller's response", async t => {
  const events = [];
  const old = { fetch: globalThis.fetch, document: globalThis.document, CustomEvent: globalThis.CustomEvent };
  t.after(() => Object.assign(globalThis, old));
  globalThis.CustomEvent = class { constructor(type, { detail }) { Object.assign(this, { type, detail }); } };
  globalThis.document = { dispatchEvent: e => events.push(e) };
  for (const count of [0, 2]) {
    const result = { revision: 7, rechecks: count ? { preview: { checks: [{}, {}] } } : {} };
    globalThis.fetch = async url => new Response(JSON.stringify(url.endsWith("/impact") ?
      { impact: { token: "sample", needs_confirmation: true, checks: [{}] } } : result));
    const response = await guardedFetch("/api/projects/demo/expressions/build",
      { body: JSON.stringify({ expected_revision: 6 }) }, () => true);
    assert.deepEqual(await response.json(), result);
  }
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "studio-recheck");
  assert.deepEqual(events[0].detail, { id: "demo", count: 2 });
});
