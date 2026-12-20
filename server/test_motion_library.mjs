// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { library, libraryActions, sampleFrames, bindMotions, decodeBank } from "../web/motion_library.js";

const banks = {};
for (const name of ["accad", "100style"]) {
  const data = await readFile(new URL("../web/motions/" + name + ".bin", import.meta.url));
  banks[name] = decodeBank(name, data.buffer.slice(data.byteOffset, data.byteOffset + data.length));
}

test("all 16 clips cover disjoint, complete bank ranges with unit rotations", () => {
  assert.equal(Object.keys(library).length, 16);
  for (const [name, bank] of Object.entries(banks)) {
    let start = 0;
    for (const c of Object.values(library).filter(c => c.source === name).sort((a,b) => a.offset - b.offset)) {
      assert.equal(c.offset, start);
      start += c.count;
      assert.equal(Object.keys(c.keys).length, 4);
    }
    assert.equal(start * 91, bank.length);
    for (let i = 0; i < bank.length; i += 91) {
      for (let j = i + 3; j < i + 91; j += 4) {
        assert.ok(Math.abs(Math.hypot(...bank.subarray(j, j + 4)) - 1) < .00004);
      }
    }
    assert.throws(() => decodeBank(name, bank.buffer.slice(0, 10)));
  }
});

test("review frames use original samples, live turns hold and gestures return smoothly", () => {
  for (const [id, c] of Object.entries(library)) {
    const end = libraryActions[id][1];
    for (let f = 0; f <= end; f++) {
      const [i, j, mix] = sampleFrames(c, f);
      assert.ok(i >= 0 && i < c.count && j >= 0 && j < c.count && mix >= 0 && mix <= 1);
      if (c.count === c.period) assert.equal(i, f % c.period);
    }
    if (["leftTurn", "aboutTurn"].includes(id)) {
      assert.deepEqual(sampleFrames(c, 1200), [299, 299, 0]);
    } else {
      const period = c.period + c.transition;
      assert.deepEqual(sampleFrames(c, period), [0, 1, 0]);
      const [, next, mix] = sampleFrames(c, period - .01);
      assert.equal(next, 0);
      assert.ok(mix > .98);
    }
  }
});

// Record the order of quaternion composition without depending on Three.js in Node.
class Trace {
  clone() { return new Trace(); }
  identity() { this.sources = []; }
  fromArray(values, index) { this.sources = [index]; return this; }
  normalize() { return this; }
  slerp() { return this; }
  multiply(q) { this.sources.push(...q.sources); }
}

test("rest offsets survive repeats, and missing spine/shoulder tracks flow to the right children", () => {
  const position = { x: .1, y: 1.5, z: -.05, clone() { return { ...this }; },
    set(x,y,z) { Object.assign(this, { x,y,z }); } };
  const nodes = {};
  const play = bindMotions({ getNormalizedBoneNode(name) {
    if (["upperChest", "leftShoulder", "neck"].includes(name)) return null;
    return nodes[name] = { position, quaternion: new Trace() };
  } }, banks);
  play("stride", 0);
  assert.deepEqual(nodes.head.quaternion.sources, [15,19,23]);
  assert.deepEqual(nodes.leftUpperArm.quaternion.sources, [15,27,31]);
  assert.deepEqual(nodes.rightShoulder.quaternion.sources, [15,59]);
  assert.deepEqual(nodes.leftUpperLeg.quaternion.sources, [43]);
  const start = [position.x, position.y, position.z];
  assert.deepEqual(start, [.1, 1.5, -.05].map((v, i) => v + 1.5 * banks.accad[i]));
  play("crouch", 112);
  assert.ok(position.y < .8);
  play("stride", 148);
  assert.deepEqual([position.x, position.y, position.z], start);
});
