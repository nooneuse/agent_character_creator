// SPDX-License-Identifier: Apache-2.0
// Exercise the Studio rebuild button without HTTP, Blender or a DOM library.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/stage_vrm_pipeline.js", import.meta.url));
const { createVrmPipelineController } = await import("data:text/javascript;base64," + source.toString("base64"));

test("first build submits directly, existing backups and previews require confirmation", async () => {
  let build;
  const button = { addEventListener(event, listener) { if (event === "click") build = listener; } };
  const elements = { exprBuildLocalBtn: button, exprStatus: {} };
  globalThis.document = { getElementById: (id) => elements[id] };
  const controller = createVrmPipelineController({ getRevision: () => 9, onMutated() {} });
  const requests = [];
  let confirmations = 0;
  let approve = false;
  globalThis.window = { confirm() { confirmations++; return approve; } };
  globalThis.fetch = async (url, options) => {
    requests.push([url, options.method, JSON.parse(options.body)]);
    return { ok: true, json: async () => ({ revision: 11 }) };
  };
  const expected = [["/api/projects/demo/expressions/build", "POST", { expected_revision: 9 }]];

  controller.loadProjectData({ project: { id: "demo" } });
  await build();
  assert.equal(confirmations, 0);
  assert.deepEqual(requests, expected);

  for (const preview of [
    { stage56_vrm: { pre_expressions_backup_exists: true } },
    { stage56_vrm: { preview_vrm_exists: true } },
    { files: { vrm_preview: "/api/projects/demo/files/exports/registered.vrm" } },
  ]) {
    controller.loadProjectData({ project: { id: "demo" }, ...preview });
    confirmations = 0;
    requests.length = 0;
    approve = false;
    await build();
    assert.equal(confirmations, 1);
    assert.deepEqual(requests, []);

    approve = true;
    await build();
    assert.equal(confirmations, 2);
    assert.deepEqual(requests, expected);
  }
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
