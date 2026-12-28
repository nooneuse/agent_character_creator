// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { checkedPreview, vrmProgress, previewVersions, previewTriangles } from "../web/vrm_guide.js";

const skeleton = { character_blend_exists: true, rig_input_meta_exists: true, rig_fbx_exists: true };
const bound = { ...skeleton, vrm_ready_blend_exists: true, preview_vrm_exists: true };

test("an FBX needs the matching assembly and export metadata", () => {
  for (const field of Object.keys(skeleton)) {
    const state = vrmProgress({ ...skeleton, [field]: false });
    assert.equal(state.rig, "prepare");
    assert.equal(state.skeleton, false);
  }
  assert.equal(vrmProgress(skeleton).rig, "inspect");
});

test("a running or uncertain rig job takes precedence over another submission", () => {
  for (const status of ["running", "unknown", "success", "failed", "cancelled", "error"]) {
    const job = { stage: "rig", status, job_id: "test" };
    const state = vrmProgress(skeleton, { other: { stage: "uv" }, job });
    const pending = ["running", "unknown"].includes(status);
    assert.equal(state.pending, pending ? job : undefined);
    assert.equal(state.rig, pending ? "prepare" : "inspect");
  }
});

test("old reports and unreadable corrections cannot recommend a rebuild", () => {
  const check = rig_inspection => vrmProgress({ ...skeleton, rig_inspection });
  assert.equal(check({ counts: { raw: 0 }, stale: true }).inspected, false);
  assert.equal(check({ counts: { raw: 2 } }).inspected, true);
  assert.equal(check({ unreadable: true }).invalid, true);
  assert.equal(check({ correction: { state: "invalid" } }).invalid, true);
});

test("offer trial review only with its inputs, current preview takes priority", () => {
  assert.equal(vrmProgress({ has_rig_trials: true }).rig, "prepare");
  const trial = vrmProgress({ ...skeleton, has_rig_trials: true });
  assert.equal(trial.rig, "review");
  assert.equal(trial.preview, false);
  assert.equal(trial.expr, "make");
  assert.equal(vrmProgress({ ...bound, has_rig_trials: true }).preview, true);
});

test("gaze alone does not count as making the 13 expressions", () => {
  const state = vrmProgress({ ...bound, vrm_check: { base_expression_count: 0, bound_expression_count: 4 } });
  assert.equal(state.expr, "make");
  assert.equal(state.label, "基础表情 0 / 13");
  assert.equal(state.hasExpressions, false);
});

test("keep partial, legacy and preview-only results available for inspection", () => {
  for (const n of [3, 13]) {
    const state = vrmProgress({ ...bound, vrm_check: { base_expression_count: n, bound_expression_count: n + 4 } });
    assert.equal(state.expr, "review");
    assert.equal(state.partial, n < 13);
    assert.equal(state.label, `基础表情 ${n} / 13`);
  }
  assert.equal(vrmProgress({ ...bound, vrm_check: { bound_expression_count: 17 } }).label, "绑定 17 项");
  const legacy = vrmProgress({ preview_vrm_exists: true });
  assert.equal(legacy.rig, "review");
  assert.equal(legacy.expr, "review");
  assert.equal(legacy.editable, false);
  assert.equal(legacy.label, "表情数量未确认");
});

test("master, release and current trials are independent viewport sources", () => {
  const files = {vrm_preview:"published", vrm_master:"working", release_vrm:"published"};
  const rows = previewVersions(files, [{workspace:"trial",actual:80,met:true},
    {workspace:"miss",actual:84,met:false}, {workspace:"old",stale:true}]);
  assert.deepEqual(rows.map(r => r.key), ["master","release","trial","miss"]);
  assert.match(rows[3].label, /未达标/);
  assert.equal(rows[0].url, "working");
  assert.equal(files.vrm_preview, "published");
  assert.deepEqual(previewVersions({vrm_preview:"old"}).map(r => r.key), ["master"]);
  assert.deepEqual(previewVersions({}), []);
});

test("triangle count follows active scene instances and primitives, ignoring lines and orphan meshes", () => {
  const doc = {scene:1, scenes:[{nodes:[3]}, {nodes:[0]}],
    nodes:[{children:[1,2]}, {mesh:0}, {mesh:0}, {mesh:1}],
    meshes:[{primitives:[{indices:0},{attributes:{POSITION:1}},{mode:1,indices:0},{mode:5,indices:0}]}],
    accessors:[{count:6},{count:9}]};
  assert.equal(previewTriangles(doc), (2+3+4)*2);
});

test("inspection bytes must match the candidate that was checked", async () => {
  const url = "data:application/octet-stream,abc";
  const hash = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
  assert.equal(await (await checkedPreview(url,hash)).text(), "abc");
  await assert.rejects(checkedPreview(url,"other"), /已变化/);
});
