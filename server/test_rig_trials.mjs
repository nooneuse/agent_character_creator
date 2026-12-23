// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { setupRigTrials } from "../web/rig_trials.js";

test("Studio shows both sleeve counts and keeps blocked trials reviewable", async () => {
  const controls = {};
  globalThis.document = { getElementById: id => controls[id] ??= {} };
  globalThis.Option = class {
    constructor(text, value) { this.value = value; }
  };
  setupRigTrials(() => "demo", () => 1, () => assert.fail("unexpected adoption"));
  const { rtChoose, rtBaseline, rtView, rtAdopt, rtRefresh } = controls;
  rtChoose.replaceChildren = first => { rtChoose.value = first.value; };
  rtBaseline.replaceChildren = first => { rtBaseline.value = first.value; };
  rtBaseline.add = () => {};
  const audit = { unweighted: 0, zero_fixed: 0, sleeve_hand_or_finger_verts: 0,
    sleeve_non_arm_verts: 0, operations: [] };
  const clean = { id: "clean", sha: "abc", intent: "baseline", audit, adoption_error: "" };
  const bad = { ...clean, id: "bad", audit: { ...audit, sleeve_non_arm_verts: 7,
    sleeve_violation_examples: { cuff: [{ vertex: 12, bones: ["rightHand"] }] },
    sleeve_hand_or_finger_verts: 3 }, adoption_error: "请先修正袖口权重。" };
  const edited = { ...clean, id: "edited", audit: { ...audit,
    sleeve_shoulder_transitions: { sleeve: { vertices: 8, seam_vertices: 5, sources: ["coat"], bones: ["upperChest"] } },
    waist_chain_deviations: { pendant: { vertices: 39, other_bones: ["leftUpperLeg"] } } } };
  globalThis.fetch = async () => ({ ok: true, json: async () => ({
    revision: 1, trials: [bad, edited, clean, { ...clean, id: "old", stale: true }],
  }) });
  await rtRefresh.onclick();
  const { rtAudit } = controls;
  assert.match(rtAudit.textContent, /衣袖串手 3.*其他骨骼 7/);
  assert.match(rtAudit.textContent, /cuff.*#12.*rightHand/);
  assert.ok(rtAudit.textContent.includes(bad.adoption_error));
  assert.match(rtView.href, /rigTrial=bad/);
  for (const [id, blocked] of [["bad", true], ["edited", false], ["clean", false], ["old", true]]) {
    rtChoose.value = id;
    rtChoose.onchange();
    if (id === "edited") assert.match(rtAudit.textContent, /腰饰 pendant.*39.*leftUpperLeg/);
    else assert.doesNotMatch(rtAudit.textContent, /腰饰/);
    assert.equal(rtAdopt.disabled, true);
    if (id === "edited") assert.match(rtAudit.textContent, /袖山 sleeve.*8.*upperChest.*5.*coat.*放下与抬臂/s);
    else assert.doesNotMatch(rtAudit.textContent, /袖山/);
    rtView.onclick();
    assert.equal(rtAdopt.disabled, blocked);
  }
});
