// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { textureProgress } from "../web/stage_guide.js";

function group(exists, textured) {
  return { group_glb: { exists }, texture_glb: { exists: textured } };
}

const complete = {
  classified_blend_exists: true,
  groups: { head: group(true, true), hair: group(true, true),
    upper_body: group(true, true), lower_body: group(true, true), accessories: group(false, false) },
};
const assembled = { ...complete, character_blend_exists: true, preview_exists: true };

test("no export or only an orphan texture is not a complete set", () => {
  for (const groups of [{}, { head: group(false, true) }]) {
    const state = textureProgress({ groups });
    assert.equal(state.next, "texture");
    assert.equal(state.ready, false);
    assert.equal(state.canAssemble, false);
  }
});

test("a grey preview is still available during split texture work", () => {
  const missing = { ...group(true, false), parent: "upper_body", name: "衣物" };
  const { upper_body, ...rest } = complete.groups;
  const state = textureProgress({ ...assembled, groups: {
    ...rest, batch1: group(true, true), batch2: missing,
  } });
  assert.equal(state.finished, 4);
  assert.equal(state.total, 5);
  assert.deepEqual(state.missing, [missing]);
  assert.equal(state.next, "texture");
  assert.equal(state.assembled, true);
  assert.equal(state.canAssemble, true);
});

test("4/4 only advances to proportions with a current preview and working model", () => {
  assert.equal(textureProgress(complete).total, 4);
  assert.equal(textureProgress(assembled).next, "proportion");
  for (const change of [{ preview_exists: false }, { character_blend_exists: false }, { preview_stale: true }]) {
    assert.equal(textureProgress({ ...assembled, ...change }).next, "assemble");
  }
  assert.equal(textureProgress({ ...complete, classified_blend_exists: false }).next, "texture");
});

test("broken plans remain visible even if all surviving GLBs have textures", () => {
  const state = textureProgress({ ...assembled, groups: { ...complete.groups, batch: { problem: "缺失" } } });
  assert.equal(state.next, "texture");
  assert.equal(state.problem, "缺失");
  assert.equal(state.current, false);
  assert.equal(state.canAssemble, false);
});
