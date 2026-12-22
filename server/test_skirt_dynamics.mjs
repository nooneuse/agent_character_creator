// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";

import { pairedChains, handPose, scenarios, poseAt, sheetFrames, observeContacts, contactStats, record }
  from "../web/skirt_motion.js";
import { attachmentActions } from "../web/attachment_motion.js";
import { library } from "../web/motion_library.js";

function pose(action, frame) {
  const root = { position: { x: 0 }, rotation: { y: 0 } };
  const hips = { position: { y: 1 } };
  const bones = {};
  poseAt(action, frame, root, hips, 1, (name, ...angles) => { bones[name] = angles; });
  return { x: root.position.x, turn: root.rotation.y, height: hips.position.y, bones };
}

test("fixed keys and four adjacent frames stay in the recording at both ends", () => {
  for (const [id, [, end]] of Object.entries(scenarios)) {
    const keys = sheetFrames(id, 0, false);
    assert.equal(new Set(keys).size, 4);
    assert.ok(keys.every(f => f >= 0 && f <= end));
    assert.deepEqual(sheetFrames(id, 0, true), [0, 1, 2, 3]);
    assert.deepEqual(sheetFrames(id, end, true), [end - 3, end - 2, end - 1, end]);
    if (library[id]) continue; // Motion capture starts in the recorded pose.
    const start = pose(id, 0);
    assert.equal(start.height, 1);
    assert.equal(start.x, 0);
    if (attachmentActions[id]) continue; // Resting arms, not T-pose.
    assert.ok(Object.values(start.bones).flat().every(v => v === 0));
  }
});

test("two strides repeat, wide walk increases reach and stop returns to rest", () => {
  const reach = (id, f) => pose(id, f).bones.leftUpperLeg[0];
  assert.ok(Math.abs(reach("walk", 33) - reach("walk", 119)) < 1e-12);
  assert.ok(reach("wide", 119) < reach("walk", 119));
  assert.ok(reach("walk", 119) < 0 && reach("walk", 163) > 0);
  assert.ok(Object.values(pose("stop", 110).bones).flat().every(v => v === 0));
  assert.ok(reach("recover", 36) < reach("recover", 47));
  assert.equal(Math.abs(reach("recover", 54)), 0);
  assert.ok(pose("jump", 39).height > 1 && pose("jump", 60).height < 1);
  assert.ok(pose("turn", 36).turn > 0 && pose("turn", 108).turn < 0);
});

test("horizontal tests translate the root without moving a leg", () => {
  assert.equal(pose("drag", 36).x, -pose("drag", 108).x);
  assert.ok(pose("drag", 36).x > 0);
  assert.deepEqual(pose("drag", 180), pose("drag", 0));
  assert.ok(pose("brake", 23).x < pose("brake", 24).x);
  assert.deepEqual(pose("brake", 24), pose("brake", 96));
  assert.deepEqual(pose("brake", 24).bones, {});
});

test("shared collider measurements stay per joint and leave solver methods untouched", () => {
  class Shape {
    calculateCollision(m) { return m; }
  }
  const collider = { shape: new Shape() };
  const joint = { colliderGroups: [{ colliders: [collider] }],
    update(d) { return collider.shape.calculateCollision(d); } };
  const other = { ...joint }, update = joint.update;
  const samples = [];
  assert.throws(() => observeContacts([joint, other], (...args) => samples.push(args), () => {
    assert.equal(joint.update(0.04), 0.04);
    other.update(-0.005);
    collider.shape.calculateCollision(-1);
    throw Error("abort playback");
  }), /abort playback/);
  assert.deepEqual(samples, [[joint, collider, 0.04], [other, collider, -0.005]]);
  assert.equal(joint.update, update);
  assert.equal(other.update, update);
  assert.ok(!Object.hasOwn(collider.shape, "calculateCollision"));
});

test("minimum clearance includes misses, counts distinct negative frames and retains the closest pair", () => {
  const stats = contactStats();
  assert.equal(stats.minMm, null);
  record(stats, 0, "a", 0, 0.015);
  assert.equal(stats.minMm, 15);
  assert.equal(stats.closestFrame, 0);
  record(stats, 1, "a", 0, 0);
  record(stats, 2, "a", 1, -0.001);
  record(stats, 2, "b", 3, -0.003);
  record(stats, 5, "a", 1, -0.002);
  assert.deepEqual(stats, { minMm: -3, closestFrame: 2, closestJoint: "b", closestCollider: 3, hitFrames: [2, 5] });
});

test("paired review aligns peaks by name and never counts duplicate or absent chains as zero", () => {
  const rows = pairedChains([
    { chains: [{ name: "a", closestFrame: 0 }, { name: "b" }, { name: "b" }] },
    { chains: [{ name: "b" }, { name: "a", closestFrame: 13 }, { name: "c" }] },
  ]);
  assert.deepEqual(rows[0].sides.map(side => side.chain.closestFrame), [0, 13]);
  assert.match(rows[1].sides[0].issue, /重名/);
  assert.match(rows[2].sides[0].issue, /缺失/);
});

test("hand comparison uses the live preview endpoints for both hands", () => {
  const pose = {};
  const apply = (key, ...angles) => { pose[key] = angles; };
  handPose(apply, 1);
  assert.equal(pose.leftIndexDistal[2], -pose.rightIndexDistal[2]);
  assert.ok(pose.rightThumbProximal[2] > 0);
  handPose(apply, 0);
  assert.ok(pose.leftLittleDistal.every(angle => angle === 0));
  assert.ok(pose.rightThumbProximal.every(angle => angle === 0));
});

test("hand inspection preserves the live pose and isolates each digit", () => {
  for (const [frame, fist] of [[30,0], [65,1]]) {
    const bones = {};
    handPose((name, ...angles) => { bones[name] = angles; }, fist);
    assert.deepEqual(pose("grasp", frame).bones, bones);
  }
  const digits = ["Thumb", "Index", "Middle", "Ring", "Little"];
  for (const digit of digits) {
    const { bones } = pose(digit, 65);
    for (const side of ["left", "right"]) for (const name of digits) {
      assert.equal(bones[side+name+"Distal"].some(v => v !== 0), digit === name);
    }
  }
  assert.ok(pose("wrist", 60).bones.leftHand[1] * pose("wrist", 90).bones.leftHand[1] < 0);
  assert.ok(pose("wrist", 120).bones.leftHand[0] < 0);
  const arm = f => pose("raise", f).bones.leftUpperArm[2];
  assert.ok(arm(48) < 0 && arm(96) > 0 && Math.abs(arm(144)) < 1e-9);
});
