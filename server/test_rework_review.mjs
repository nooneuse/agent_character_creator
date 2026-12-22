// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { weightShots, reviewHint, scopeText, renderSummary } from "../web/rework_review.js";

test("use the dominant affected limb for the camera, keep hips in frame for shared seams", () => {
  const left = weightShots({ hips: 4, leftUpperLeg: 13, rightUpperLeg: 9 });
  assert.deepEqual(left[0], { mode: "squat", region: "hips", frame: 112, angle: 90 });
  const right = weightShots({ hips: 9, leftUpperLeg: 46, rightUpperLeg: 48 });
  assert.deepEqual(right[1], { mode: "run", region: "hips", frame: 45, angle: -90 });
  assert.equal(weightShots({ rightLowerLeg: 20 })[0].region, "rightLeg");
  assert.equal(weightShots({ leftIndexDistal: 3 })[0].region, "leftHand");
  assert.equal(weightShots({ rightShoulder: 1 })[0].mode, "raise");
  assert.equal(weightShots({ neck: 1 })[0].mode, "head");
  assert.equal(weightShots({ custom: 1 })[0].mode, "walk");
});

test("scope warnings keep source counts separate and never equate a missing report with a clean result", () => {
  const task = { paths: ["a.blend"] };
  const diff = { sources: [], expected: { material: ["coat"] }, counts: { unexpected: 4 },
    review: { counts: { unexpected: 2 } }, binding_counts: { unexpected: 5 } };
  assert.match(reviewHint({ task, diff }), /2 项.*4 条.*5 件/);
  assert.match(reviewHint({ task, diff_stale:true }), /失效/);
  assert.match(reviewHint({ task }), /尚未比较/);
  assert.match(reviewHint({ task, diff: { ...diff, expected:{} } }), /未声明/);
  assert.equal(scopeText({ skin:["A","B"] }), "蒙皮权重 · A、B");
});

test("confirmation retains expected discrepancies and skips routine or format-specific changes", t => {
  const element = () => ({
    children: [], textContent: "",
    replaceChildren() { this.children = []; },
    append(...nodes) { this.children.push(...nodes); },
    get childElementCount() { return this.children.length; },
    get text() { return [this.textContent, ...this.children.map(node => node.text)].join(" "); },
  });
  globalThis.document = { createElement: element };
  t.after(() => { delete globalThis.document; });
  const item = (key, name, a, b, discrepancy) => ({ key, name, scope: "expected", discrepancy,
    sources: [{ state: a }, { state: b }] });
  const items = [item("skin", "coat", "added", "removed", true),
    item("mesh", "leg", "changed", "unreported", true),
    item("skeleton", "node/hips", "changed", "format_specific", false),
    item("mesh", "hat", "changed", "changed", false)];
  const diff = { expected: { mesh: ["*"], skin: ["*"], skeleton: ["*"] }, counts: {}, binding_counts: {},
    sources: ["a.vrm", "a.blend"].map(path => ({ path, issues: [], groups: [] })),
    review: { items, discrepancies: 2 } };
  const panel = element();
  renderSummary(panel, { diff });
  assert.match(panel.text, /node\/hips.*两种格式记录方式不同/);
  renderSummary(panel, { diff }, true);
  assert.match(panel.text, /有 2 项在不同文件中的记录有差异/);
  assert.match(panel.text, /预期内.*coat.*VRM · 新增.*a.blend · 移除/);
  assert.match(panel.text, /leg.*未检出此项/);
  assert.doesNotMatch(panel.text, /node\/hips|hat|范围外/);
});
