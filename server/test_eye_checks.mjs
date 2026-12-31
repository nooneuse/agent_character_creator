// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { eyeCases, gazeLabel, selectionIssue, missingInput, eyePixels, openControlIssue,
  cornerPixels, summarizeEyes } from "../web/eye_checks.js";

test("closures keep the mood, with an open control matching each camera and gaze", () => {
  const samples = eyeCases("closure");
  assert.equal(samples.filter(s => s.control).length, 27);
  assert.equal(samples.filter(s => !s.control).length, 189);
  for (let i = 0; i < samples.length; i += 8) {
    const control = samples[i];
    assert.deepEqual(control.weights, {});
    assert.ok(control.control);
    for (const s of samples.slice(i+1, i+8)) {
      assert.equal(s.angle, control.angle);
      assert.equal(gazeLabel(s), gazeLabel(control));
      assert.ok(s.weights.blink === 1 || s.weights.happy === 1);
    }
    assert.deepEqual(samples[i+7].weights, { relaxed: 1, blink: 1 });
  }
});

test("corner samples mirror gaze, not just camera direction", () => {
  const cases = eyeCases("corner");
  assert.equal(cases.length, 158);
  assert.equal(cases.filter(s => s.baseline).length, 30);
  assert.equal(new Set(cases.map(s => s.angle)).size, 30);
  assert.deepEqual(cases.slice(0, 10).filter(s => s.x).map(gazeLabel), ["↗", "↙", "↖", "↘"]);
  assert.equal(cases[1].weights.blink, .5);
});

test("surprise exposes both iris rims at half and full weight with downward gaze", () => {
  const samples = eyeCases("corner"), info = {surprised:{binds:1}};
  for (const angle of [-45, 45]) for (const weight of [.5, 1]) {
    const pair = samples.filter(s => s.angle === angle && !s.x && s.weights.surprised === weight);
    assert.deepEqual(pair.map(s=>s.y), [0,-1]);
    assert.deepEqual(pair.map(gazeLabel), ["居中","↓"]);
    assert.equal(missingInput(pair[0],info,[]), "");
    assert.equal(missingInput(pair[1],info,["lookDown"]), "");
    assert.equal(missingInput(pair[1],info,["lookUp","lookRight"]), "缺少视线方向");
  }
});

test("missing inputs and merged gaze meshes must not silently substitute another pose or just sclera", () => {
  assert.ok(selectionIssue(["skin", "eye"], [0]));
  assert.ok(selectionIssue(["skin"], []));
  assert.equal(selectionIssue(["skin", "eye"], [1]), "");
  const s = eyeCases("corner")[2];
  const info = { surprised: { binds: 1 } };
  assert.ok(missingInput(s, info, ["lookLeft"]));
  assert.ok(missingInput(s, {}, ["lookLeft", "lookUp"]));
  assert.equal(missingInput(s, info, ["lookLeft", "lookUp"]), "");
  assert.equal(missingInput(eyeCases("corner")[0], {}, []), "");
});

test("difference marks RGB at threshold, ignores alpha and measures both halves", () => {
  const a = new Uint8ClampedArray(32), b = a.slice(), marked = a.slice();
  b[3] = 255; b[4] = 4; b[8] = 5; b[17] = 25;
  const result = eyePixels(a, b, 4, 2, marked);
  assert.deepEqual(result, { count: 2, halves: [1, 1], box: [0, 0, 2, 1] });
  assert.equal(marked[0], 0);
  assert.equal(marked[8], 255);
  assert.ok(openControlIssue({ count: 100, halves: [100, 0] }, 100, 100));
  assert.ok(openControlIssue({ count: 6000, halves: [3000, 3000] }, 100, 100));
  assert.equal(openControlIssue(result, 4, 2), "");
});

test("a corner slit needs two sides on one scanline, not the outside or a margin", () => {
  const mask = new Uint8ClampedArray(4 * 7 * 2);
  for (const i of [1, 4, 6, 8]) mask.set(i === 4 ? [0, 80, 200, 255] : [255, 90, 80, 255], i * 4);
  const marked = mask.slice();
  assert.deepEqual(cornerPixels(mask, 7, 2, marked), { count: 3, widest: 2, skin: 3, eye: 1, box: [2, 0, 5, 0] });
  assert.equal(marked[0], 0);
  assert.equal(marked[8], 255);
  assert.equal(marked[7*4], 0);
  assert.equal(marked[13*4], 0);
});

test("peak list keeps a representative per pose and excludes controls and unverified frames", () => {
  const samples = [{ label: "a", count: 2 }, { label: "b", count: 0 },
    { label: "a", count: 7 }, { label: "a", count: 20, issue: "missing" },
    { label: "ref", count: 50, control: true }, { label: "c", issue: "absent" }];
  assert.deepEqual(summarizeEyes(samples), { hits: 2, measured: 3, total: 5, peaks: [samples[2], samples[1]] });
});
