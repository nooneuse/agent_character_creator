// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { attachmentActions, motionSummary, stoppedAt, sampleFrames, crossingRanges } from "../web/attachment_motion.js";
import { poseAt } from "../web/skirt_motion.js";
import { intersections } from "../web/attachment_crossing.js";

function stance(id, f) {
  const root = { position:{x:0}, rotation:{y:0} }, bones = {};
  poseAt(id,f,root,{},1,(name,...angles)=>{ bones[name]=angles; });
  return { root,bones };
}

test("attachment actions reverse, then hold a reproducible resting stance", () => {
  for (const [id,[,end]] of Object.entries(attachmentActions)) {
    const stop = stoppedAt[id];
    const rest = stance(id,0);
    assert.deepEqual(stance(id,stop).bones,rest.bones);
    for (let f=stop; f<=end; f++) assert.deepEqual(stance(id,f),stance(id,stop));
    assert.ok(end-stop>=90);
  }
  assert.ok(stance("quickLook",26).bones.head[1]>.6);
  assert.equal(stance("quickLook",26).root.rotation.y,0);
  assert.ok(stance("reversal",28).root.rotation.y>.9);
  assert.ok(stance("reversal",54).root.rotation.y<-.9);
  let x=0;
  for (let f=0; f<=36; f++) {
    const next=stance("sideStop",f).root.position.x;
    assert.ok(next>=x && next-x<.023);
    x=next;
  }
  assert.ok(x>.5);
});

test("separate the main peak from motion after stop, preserve a late bump", () => {
  const d = Array(163).fill(0);
  d[32]=100; d[36]=20; d[40]=83; d[160]=35;
  const summary=motionSummary(d,"sideStop");
  assert.equal(summary.peakFrame,32);
  assert.equal(summary.afterFrame,40);
  assert.equal(summary.endMm,0);
  assert.equal(summary.lastHalfSecondMaxMm,35);
  assert.ok(!("afterFrame" in motionSummary(d,"run")));
  assert.equal(motionSummary([],"run"),null);
  assert.equal(motionSummary([NaN],"run"),null);
  assert.deepEqual(sampleFrames(attachmentActions.sideStop,16,[summary,{peakFrame:30,closestFrame:39}]),
    [0,16,24,30,32,36,39,40,66,162]);
});

function mesh(points, count=1) {
  const axes = [0,1,2].map(k=>points.map(p=>p[k]));
  return {points,indices:Array(count).fill([0,1,2]).flat(),lo:axes.map(a=>Math.min(...a)),hi:axes.map(a=>Math.max(...a))};
}

test("proper triangle crossings are symmetric and counted once per pair", () => {
  const base=mesh([[0,0,0],[2,0,0],[0,2,0]],15);
  const cut=mesh([[.4,.3,-1],[.4,.3,1],[.7,.5,1]]);
  for (const r of [intersections(base,cut),intersections(cut,base)]) {
    assert.equal(r.pairs,15);
    assert.equal(r.point[2],0);
    assert.ok(r.point[0] < 1);
  }
});

test("disjoint, shared-edge, degenerate, and coplanar surfaces do not count", () => {
  const base=mesh([[0,0,0],[2,0,0],[0,2,0]]);
  for (const tri of [
    [[.3,.3,2],[0,1,1],[1,0,1]], [[1.6,1.6,-1],[2,2,1],[2,1.9,1]],
    [[0,0,0],[2,0,0],[0,2,1]], [[0,0,0],[1,0,0],[0,1,0]],
    [[1,0,0],[1,0,0],[1,0,0]], [[.5,.5,-1],[.5,.5,1],[.5,.5,2]],
  ]) assert.deepEqual(intersections(base,mesh(tri)),{pairs:0,point:null});
});

test("contact ranges only join consecutive hits and jump to the most crossing pairs", () => {
  const hits = [{ f:0,pairs:1 }, { f:2,pairs:3 }, { f:3,pairs:5 }, { f:4,pairs:0 }, { f:5,pairs:1 }];
  assert.deepEqual(crossingRanges(hits).map(r=>[r.start,r.end,r.focus.f]),[[0,0,0],[2,3,3],[5,5,5]]);
});
