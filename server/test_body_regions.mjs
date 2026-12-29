// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { limbArea, trunkArea, neighbours, regions } from "../web/body_regions.js";

test("a sleeve endpoint identifies the elbow from either bone",()=>{
  assert.equal(limbArea("UpperArm",.96),"Elbow");
  assert.equal(limbArea("LowerArm",.06),"Elbow");
  assert.equal(limbArea("LowerArm",.51),"Forearm");
  assert.deepEqual(neighbours("leftElbow"),["leftUpperArm","leftForearm"]);
  assert.equal(regions.leftElbow.angle,-regions.rightElbow.angle);
  assert.equal(limbArea("UpperLeg",.97),"Knee");
  assert.equal(limbArea("LowerLeg",.1),"Knee");
});

test("relative landmarks distinguish chest, back, flanks, abdomen and pelvis",()=>{
  assert.equal(trunkArea(.45,.65,.3),"chest");
  assert.equal(trunkArea(.45,.65,-.27),"back");
  assert.equal(trunkArea(.9,.33,.05),"leftFlank");
  assert.equal(trunkArea(-.9,.33,.05),"rightFlank");
  assert.equal(trunkArea(.3,.3,.2),"abdomen");
  assert.equal(trunkArea(0,.3,-.22),"waist");
  assert.equal(trunkArea(.6,-.1,.18),"pelvis");
});

test("digits, hands, ankles and toes have distinct replay regions",()=>{
  assert.equal(limbArea("ThumbMetacarpal",0),"Thumb");
  assert.equal(limbArea("LittleDistal",1),"Little");
  assert.equal(limbArea("Hand",.3),"Hand");
  assert.equal(limbArea("Hand",.04),"Wrist");
  assert.equal(limbArea("Foot",0),"Ankle");
  assert.equal(limbArea("Toes",0),"Foot");
  for (const name of Object.keys(regions)) {
    assert.ok(neighbours(name).length>0);
    for (const n of neighbours(name)) assert.ok(neighbours(n).includes(name));
  }
});
