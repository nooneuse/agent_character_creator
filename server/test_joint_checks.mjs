// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { assessJoint, parseJoint, landmarks, casesFor, reviewGroups } from "../web/joint_checks.js";
import { poseSheets } from "../web/rig_poses.js";
import { renderRig } from "./rig_views.mjs";

const phases={down:[49,60,63,68,79],up:[221,232,237,240,251],first:85,last:215,peak:112,hold:150,late:183,end:299};
const plan={phases,sheets:poseSheets(phases)};
test("quiet landmarks, single-frame events, long holds and explicit frames share one case per side",()=>{
  const manual=parseJoint("crouch:right:hip:236");
  const report={mode:"crouch",phases,tracks:[{zone:"hip",side:"right",angle:-135,events:[
    {metric:"fold",start:248,peak:248,end:248},
    {metric:"fold",start:234,peak:236,end:240},
    {metric:"drop",start:150,peak:181,end:210}]}]};
  const requests=[...landmarks(plan),manual];
  const cases=casesFor(report,requests,true);
  const sameFrame=cases.filter(c=>c.frame===236);
  assert.deepEqual(sameFrame.map(c=>[c.side,c.zone,c.sources]),[
    ["left","hip",["strip"]],["right","hip",["strip","manual","peak"]]]);
  assert.equal(cases.find(c=>c.frame===248).priority,"P1");
  assert.equal(cases.find(c=>c.frame===181).priority,"P0");
  assert.equal(cases.filter(c=>c.frame===phases.peak).length,4);
  assert.equal(casesFor(report,[manual],false).length,1);
  assert.ok(requests.some(q=>q.mode==="raise" && q.zone==="shoulder" && q.frame===96));
  assert.ok(requests.some(q=>q.mode==="run" && q.zone==="elbow"));
});
test("quiet hip strips retain all neighbours on their own side without duplicating peaks or knees",()=>{
  const jobs=casesFor({mode:"crouch",phases,tracks:[]},landmarks(plan),true);
  for(const side of ["left","right"]) {
    const strip=jobs.filter(c=>c.side===side && c.sources.includes("strip"));
    assert.ok(strip.every(c=>c.zone==="hip"));
    assert.deepEqual(strip.map(c=>c.frame),[phases.late,phases.up[2],phases.up[4]]
      .flatMap(f=>Array.from({length:7},(_,i)=>f+i-3)));
    assert.equal(strip.find(c=>c.frame===181).priority,"P0");
    assert.equal(strip.find(c=>c.frame===248).priority,"P1");
  }
});
test("manual targets are exact; reject invalid scopes before model access",async()=>{
  assert.equal(parseJoint("run:left:elbow:3").frame,3);
  for(const v of ["crouch:right:hip:300","raise:both:elbow:0","raise:left:foot:24",
    "idle:right:hip:2:1","raise:left:knee:0.3","__proto__:left:knee:0","../../:left:knee:1"]) {
    await assert.rejects(renderRig(["missing","dir","--joints",v]),/关节取景/);
  }
});
function observation(metric,{value=.025,contactMm=1,loss=0,status="visible"}={}) {
  const points=Array.from({length:["fold","inner"].includes(metric)?3:2},()=>({
    part:"leg",worldM:[0,0,0],restM:[0,0,0],visibility:{status},contactMm,reference:{radiusMm:50,station:.25},
    trace:[0,1,2].map(()=>({radiusMm:50-loss}))}));
  return {value,points,adjacent:[value,value,value]};
}
function review(readings,changes={}) {
  return assessJoint({zone:"knee",phase:"蹲底",scaleMm:300,
    views:[90,120].map(angle=>({shot:{angle},readings})),contact:{opposed:3},
    cuts:[.92,.98,1].map(area=>({area})),reference:{angle:0,cuts:[1,1,1].map(area=>({area}))},
    history:[96,100,104].map(angle=>({angle})),...changes});
}
test("a deep inner fold with local contact can be kept, a remote contact cannot excuse it",()=>{
  const r=review({inner:observation("inner",{value:.13,loss:14})});
  assert.equal(r.outcome,"fold");
  assert.ok(r.flags.includes("close"));
  const remote=review({inner:observation("inner",{contactMm:48,loss:14})});
  assert.equal(remote.outcome,"unknown");
  const straight=review({inner:observation("inner",{loss:10})},{history:[0,1,2].map(angle=>({angle}))});
  assert.equal(straight.outcome,"unknown");
  const combined=review({inner:observation("inner"),narrow:observation("narrow",{value:.1})},
    {cuts:[.55,.6,.9].map(area=>({area}))});
  assert.equal(combined.outcome,"urgent");
  assert.ok(combined.flags.includes("collapse"));
});
test("a held drop plus a tracked radial loss stays actionable despite contact, even outside P0",()=>{
  const drop=observation("drop",{loss:10});
  const result=review({drop},{zone:"hip",phase:"下蹲"});
  assert.equal(result.outcome,"urgent");
  assert.ok(result.flags.includes("loss"));
  const layers=review({drop},{zone:"hip",cuts:[{area:null},{area:null},{area:null}]});
  assert.equal(layers.outcome,"unknown");
  assert.ok(layers.flags.includes("layers"));
  assert.ok(layers.flags.includes("loss"));
  assert.equal(layers.issues.length,2);
  drop.points.forEach(p=>p.trace[1]=null);
  assert.equal(review({drop},{zone:"hip"}).outcome,"check");
});
test("one-frame steps survive triage, hidden samples or incomplete rings cannot prove a natural fold",()=>{
  const fold=observation("fold",{value:.006});
  fold.adjacent=[.003,.006,.004];
  const step=review({fold},{zone:"hip",phase:"近站立"});
  assert.ok(step.flags.includes("twoViews"));
  assert.equal(step.issues[0].sustained,false);
  const hidden=review({inner:observation("inner",{status:"blocked"})});
  assert.equal(hidden.outcome,"unknown");
  assert.ok(hidden.flags.includes("hidden"));
  const missing=review({inner:observation("inner")},{cuts:[null,null,1].map(area=>({area}))});
  assert.equal(missing.outcome,"unknown");
  assert.equal(review({}).outcome,"unknown");
  assert.equal(review({inner:observation("inner")},{seam:{gapMm:5}}).outcome,"check");
});

test("unrelated extrema in the second camera cannot corroborate the same step",()=>{
  for(const other of [{worldM:[0,.05,0]},{part:"belt"}]) {
    const views=[-135,-110].map(angle=>({shot:{angle},readings:{fold:observation("fold")}}));
    Object.assign(views[1].readings.fold.points[1],other);
    const step=review({},{views,zone:"hip",phase:"近站立"});
    assert.equal(step.outcome,"check");
    assert.ok(!step.flags.includes("twoViews"));
  }
});
test("the sustained loss can be on the flank rather than the centre of a fold",()=>{
  const fold=observation("fold");
  fold.points[0].trace.forEach(q=>q.radiusMm-=12);
  const result=review({fold},{zone:"hip"});
  assert.equal(result.issues[0].lossPoint,0);
  fold.points[0].visibility.status="blocked";
  assert.equal(review({fold},{zone:"hip"}).issues[0].lossPoint,null);
  const drop=observation("drop");
  drop.points[1].trace.forEach(q=>q.radiusMm-=12);
  assert.equal(review({drop},{zone:"hip"}).issues[0].lossPoint,null);
});
test("a projected neighbour must belong to the same local surface in both poses",()=>{
  for(const change of [{part:"suit"},{worldM:[0,0,.092]},{restM:[0,0,.11]}]) {
    const fold=observation("fold");
    Object.assign(fold.points[0],change);
    fold.points[0].trace.forEach(q=>q.radiusMm-=12);
    const run=()=>review({fold},{zone:"hip"});
    const separated=run();
    assert.equal(separated.outcome,"check");
    assert.equal(separated.issues[0].lossPoint,null);
    assert.equal(separated.issues[0].separate[0].index,0);
    assert.equal(separated.issues[0].separate[0].otherPart,!!change.part);
    // A rejected first flank cannot hide real support loss on the other side.
    Object.assign(fold.points[2],{worldM:[0,0,.045],restM:[0,0,.068]});
    fold.points[2].trace.forEach(q=>q.radiusMm-=12);
    assert.equal(run().issues[0].lossPoint,2);
    assert.equal(run().outcome,"urgent");
  }
});
test("grouping preserves all frames, sides and phases and does not downrank a P2 structural warning",()=>{
  const sample={side:"left",zone:"hip",phase:"蹲底",outcome:"urgent",priority:"P0",events:[],flags:["loss"]};
  const cases=[{...sample,frame:0,outcome:"check",flags:["turn"]},
    {...sample,frame:71,phase:"入底",priority:"P2"},{...sample,frame:112},
    {...sample,frame:123,events:[{}]},{...sample,frame:124,side:"right"}];
  const groups=reviewGroups(cases);
  assert.deepEqual(groups.map(g=>g.frames),[[112,123],[124],[71],[0]]);
  assert.equal(groups[0].index,3);
});
