// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { bodyOptions } from "./body_screen.mjs";
import { parseJoint } from "../web/joint_checks.js";
import { observation, nextCheck, followGap } from "../web/body_evidence.js";

test("two sides of a hinge and support changes stay explicit",()=>{
  const r={angle:61,restInsideMm:31,restOutsideMm:21,insideMm:23,outsideMm:14,restMm:52,currentMm:37,
    restPoints:[{part:"a"}],points:[{part:"b"}]};
  assert.match(observation("width",r),/内侧 31.0 → 23.0.*外侧 21.0 → 14.0.*边界分件不同/);
  assert.doesNotMatch(observation("width",{...r,points:r.restPoints}),/分件不同/);
  assert.equal(observation("width",{}),undefined);
});

test("torso reversal needs both axes and detached anchors expose both actual roles",()=>{
  const r={restMm:40,currentMm:-6,value:-.15,alternate:-.3,confirmations:4};
  assert.match(observation("order",r),/两个方向都反序.*4/);
  assert.match(observation("order",{...r,alternate:.4}),/查投影/);
  assert.match(observation("gap",{restMm:0,currentMm:81,points:[{role:"head"},{role:"spine"}]}),/head . spine/);
});

test("route exact joints and surfaces without treating a screenshot as a trial",async()=>{
  const job={mode:"lift"}, peak={frame:24,level:2};
  for (const [region,kind,expected] of [
    ["leftElbow","width","--body --try lift:leftElbow:24"],["chest","order","--body --try lift:chest:24"],
    ["rightKnee","width","--structure lift:right:knee:24"],["neck","gap","--body --focus lift:neck:24"],
  ]) {
    assert.equal(nextCheck(job,region,kind,peak),expected);
    const args=expected.split(" ");
    if (args[0]==="--body") {
      const {options}=await bodyOptions(args);
      assert.deepEqual(options.focus,[{mode:"lift",region,frame:24}]);
    } else assert.equal(parseJoint(args[1]).zone,"knee");
    assert.equal(nextCheck({...job,physics:true},region,kind,peak),undefined);
    assert.equal(nextCheck({...job,clip:{}},region,kind,peak),undefined);
    assert.equal(nextCheck(job,region,kind,{...peak,level:1}),undefined);
  }
});

test("a located gap reuses the same two part vertices under both physics states",()=>{
  const take={report:{action:"lift",sha256:"one"},frames:[[{},{}],[{},{}]]};
  const sample=gapMm=>({frames:[{gapMm:0},{gapMm,driftMm:null}],maxGapMm:gapMm,gapFrame:1});
  const tracker={parts:[{id:"7:0"},{id:"8:0"}],anchor:(p,vertex)=>p && {part:p,vertex},
    measure(recording,a,b) {
      assert.equal(recording,take);
      assert.deepEqual([a.part.id,a.vertex,b.part.id,b.vertex],["7:0",15,"8:0",24]);
      return {a:{node:7,primitive:0,vertex:15},b:{node:8,primitive:0,vertex:24},
        off:sample(32),on:sample(39)};
    }};
  const sim={sha256:"one",tracker,simulate:()=>take};
  const reading={points:[{part:"7:0",vertex:15},{part:"8:0",vertex:24}],currentMm:32};
  const shot={mode:"lift",frame:1,physics:false};
  const r=followGap(sim,shot,reading);
  assert.match(r.note,/A 7:0 #15、B 8:0 #24/);
  assert.equal(r.off.gapMm,32);
  assert.equal(r.on.gapMm,39);
  assert.equal(r.on.driftMm,null);
  const on={...shot,physics:true};
  assert.ok(followGap(sim,on,reading).missing);
  assert.ok(!followGap(sim,on,{...reading,currentMm:39}).missing);
  assert.ok(followGap({...sim,sha256:"two"},shot,reading).missing);
  assert.ok(followGap(sim,{...shot,frame:2},reading).missing);
  assert.ok(followGap(sim,shot,{...reading,points:[reading.points[0],{part:"9:0",vertex:24}]}).missing);
});
