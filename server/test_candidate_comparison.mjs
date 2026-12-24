// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { candidateLabel, comparisonSlots, chooseSlot, comparisonGroups } from "../web/candidate_comparison.js";

const heads = Array.from({ length: 9 }, (_, i) => "candidate_head_0" + (i + 1));
const items = heads.map((slot, i) => ({ slot, selected: i === 4 }));

test("preserve role and number, keep custom names intact", () => {
  assert.equal(candidateLabel(heads[8]), "头部 09");
  assert.equal(candidateLabel("candidate_body_11"), "身体 11");
  assert.equal(candidateLabel("draft-head"), "draft-head");
});

test("open the page containing the focused slot, including a repaired ninth version", () => {
  assert.deepEqual(comparisonSlots(heads, [], heads[5]), heads.slice(4, 8));
  assert.deepEqual(comparisonSlots(heads, undefined, heads[8]), heads.slice(-4));
  assert.deepEqual(comparisonSlots([], heads.slice(0, 4), heads[2]), []);
});

test("replace only the focused cell and preserve the order on returning from single view", () => {
  const original = heads.slice(0, 4);
  const mixed = chooseSlot(original, heads[1], heads[8]);
  assert.deepEqual(original, heads.slice(0, 4));
  assert.deepEqual(mixed, [heads[0], heads[8], heads[2], heads[3]]);
  assert.equal(chooseSlot(mixed, heads[2], heads[8]), mixed);
  assert.deepEqual(comparisonSlots(heads, mixed, heads[2]), mixed);
});

test("drop deleted files without filling deliberately empty cells", () => {
  const kept = comparisonSlots(heads.slice(1), [heads[8], heads[0], heads[4]], heads[0]);
  assert.deepEqual(kept, [heads[8], heads[4]]);
  assert.deepEqual(chooseSlot(kept, heads[4], heads[2]), [heads[8], heads[4], heads[2]]);
});

test("a known import need not match a numeric range and must honor the active filter", () => {
  const recent = [heads[3], heads[4], heads[6], heads[8]];
  const groups = comparisonGroups(items, recent);
  assert.deepEqual(groups[0], { label: "刚导入", slots: recent });
  assert.ok(groups.some(g => g.slots.join() === heads.slice(4, 8).join()));
  assert.ok(!comparisonGroups(items, ["candidate_body_01", "candidate_body_02"]).some(g => g.label === "刚导入"));
});

test("quick groups include the adopted version and never duplicate slots or groups", () => {
  const groups = comparisonGroups(items);
  assert.deepEqual(groups.at(-1).slots, [heads[4], ...heads.slice(-3)]);
  assert.equal(new Set(groups.map(g => g.slots.join())).size, groups.length);
  for (const { slots } of groups) {
    assert.ok(slots.length >= 2 && slots.length <= 4);
    assert.equal(new Set(slots).size, slots.length);
  }
});
