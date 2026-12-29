// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { envelope, notch, guidePath, guideHandles, support, runs, selectEvents, timelineHit, timelineRows, profileShot } from "../web/profile_metrics.js";
import { renderRig } from "./rig_views.mjs";
import { scenarios } from "../web/skirt_motion.js";

const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,a+" != "+b);
function strip(heights, xs=[-.5,0,.5]) {
  const edges=xs.slice(1).flatMap((_,i)=>[i,i+1]);
  return envelope(edges,xs,heights);
}

test("a stationary dent survives interpolation, reversing edges and reflection",()=>{
  const x=[-.05,0,.05], y=[.2,.16,.2];
  const p=strip(y,x), d=notch(p,[-2,2],5);
  close(d.value,.0125);
  close(d.points[2].t,.3125);
  close(notch(strip(y,[...x].reverse()),[-2,2],5).value,d.value);
  close(notch(strip(y.map(v=>-v),x),[-2,2],5,false).value,d.value);
  close(notch(strip([.16,.2,.16],x),[-2,2],5).value,0);
  close(notch(strip([.1,.2,.3]),[-20,20],16).value,0);
});

test("incomplete windows and a distant contour switch are not measured as notches",()=>{
  const missing=envelope([0,1,2,3],[-.5,-.01,.01,.5],[.2,.1,.1,.2]);
  assert.equal(notch(missing,[-2,2],16),null);
  const switched=envelope([0,1,2,3],[-.5,0,0,.5],[.2,.2,.32,.32]);
  assert.equal(notch(switched,[0,0],16),null);
  assert.equal(support(strip([.1,.1,.1],[-.1,0,.1])).width,null);
});

test("projected thickness can stay fixed while the upper edge sinks",()=>{
  const ref=envelope([0,1,2,3],[0,.5,0,.5],[.1,.1,-.1,-.1]);
  const dent=envelope([0,1,2,3],[0,.5,0,.5],[.05,.15,-.15,-.05]);
  close(support(ref).width.value,.2);
  close(support(dent).width.value,.2);
  close(support(ref).drop.value,0);
  close(support(dent).drop.value,.0275);
});

test("keep sustained holds, isolated spikes and phase boundaries, never bridge a missing frame",()=>{
  const frames=[.03,.03,.04,null,.03,.03,0,.05].map((drop,frame)=>
    ({frame,phase:frame<5?"蹲底":"停留后段",values:{drop}}));
  const events=runs(frames,"drop");
  assert.deepEqual(events.map(e=>[e.start,e.peak,e.end]),[[0,2,2],[4,4,4],[5,5,5],[7,7,7]]);
  assert.equal(selectEvents({zone:"hip",events})[0].peak,7);
  assert.deepEqual(runs(frames,"jump"),[]);
});

test("timeline selects a real frame and mode, including missing measurements and the final frame",()=>{
  const track={frames:Array(300),angle:-135,region:"rightHip",zone:"hip"};
  const rows=timelineRows([track]);
  assert.equal(rows.length,5);
  assert.equal(timelineHit(rows,319,90),undefined);
  assert.equal(timelineHit(rows,1520,90),undefined);
  assert.equal(timelineHit(rows,320,87),undefined);
  const hit=timelineHit(rows,320+236*4,90);
  assert.equal(hit.frame,236);
  assert.equal(hit.key,"fold");
  assert.equal(timelineHit(rows,1519,90).frame,299);
  const shots=[0,236,299].map(i=>profileShot("crouch",track,i));
  assert.deepEqual(shots.map(s=>[s.start,s.end]),[[0,3],[233,239],[296,299]]);
  execFileSync("python3",["-c","import json,sys; from server.services.poses import _shot; [_shot(s) for s in json.load(sys.stdin)]"],
    {input:JSON.stringify(shots),cwd:new URL("../",import.meta.url)});
});

test("timeline hits both edges of every painted cell, including subpixel pointers",()=>{
  for(const mode of ["raise","crouch","pickup"]) {
    const count=scenarios[mode][1]+1;
    const rows=timelineRows([{zone:"shoulder",frames:Array(count)}]);
    for(let frame=0;frame<count;frame++) {
      const left=320+Math.round(1200*frame/count);
      const right=320+Math.round(1200*(frame+1)/count);
      for(const x of [left,left+.1,(left+right)/2,right-.1])
        assert.equal(timelineHit(rows,x,90).frame,frame,mode+" at "+x);
    }
    assert.equal(timelineHit(rows,319.9,90),undefined);
    assert.equal(timelineHit(rows,1520,90),undefined);
  }
});

test("reject ambiguous profile commands before reading a model",async()=>{
  await assert.rejects(renderRig(["m","out","--profile"]),/--profiles/);
  await assert.rejects(renderRig(["m","out","--profiles","x"]),/--profiles/);
});

test("the guide follows the measured side past the chord and stops before gaps and jumps",()=>{
  const p=envelope([0,1,1,2,3,4,5,6],
    [-.2,0,.2,.2,.5,-.5,-.3],[.2,.16,.2,.5,.5,.4,.4]);
  const hit=notch(p,[-1,1],5);
  const [left,right]=hit.trace();
  assert.ok(left.at(-1).x<hit.points[0].x && right.at(-1).x>hit.points[2].x);
  close(left.at(-1).x,-.2);
  assert.ok(right.at(-1).x<.2);
  const lower=notch(strip([-.2,-.16,-.2]),[-1,1],5,false);
  assert.ok(lower.trace().flat().every(p=>p.y<0));
});

test("arc handles at an acute turn stay tangent and do not extend a missing branch",()=>{
  const c={x:0,y:0};
  const path=guidePath(c,[[{x:96,y:-28}],[{x:96,y:28}]]);
  assert.equal(path.length,7);
  assert.equal(path[3],c);
  close(Math.hypot(path[0].x,path[0].y),66);
  const h=guideHandles(path,[path[2],c,path[4]]);
  close(h[3].x,0);
  close(h[3].y,22*.14);
  const broad=guideHandles(path,[{x:-1,y:0},c,{x:1,y:0}]);
  close(broad[3].y,8.8);
  const hip=guideHandles(path,[{x:-1,y:0},c,{x:.14,y:1}]);
  assert.ok(h[3].y<hip[3].y && hip[3].y<broad[3].y);
  for(const i of [0,1,2,4,5,6]) assert.deepEqual(h[i],broad[i]);
  const short=guidePath(c,[[],[{x:8,y:0}]]);
  assert.deepEqual(short,[c,{x:8,y:0}]);
  assert.deepEqual(guideHandles([c],[c,c,c]),[{x:0,y:0}]);
});
