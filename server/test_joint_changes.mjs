// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { changeReport, jointChange, widthJobs, withWidths } from "../web/joint_changes.js";
import { diffOptions, diffSummary } from "./joint_diff.mjs";
import { renderRig } from "./rig_views.mjs";
import { seamCandidates } from "../web/strain_metrics.js";

const row={side:"right",zone:"hip",priority:"P0",frame:20,selected:[true,false],entries:[],manual:false};
const match={location:()=>({kind:"edge",bindMm:0}),influence:()=>({edited:[2]})};
const point=(i,radiusMm)=>({part:"hip",t:.5,edge:[i,i+1],restM:[0,0,0],visibility:{status:"visible"},
  reference:{radiusMm:50},trace:[{radiusMm:42},{radiusMm},{radiusMm:43}]});
function sample(value,flags=[],outcome="check",radius=40,key="fold") {
  const points=r=>[0,1,2].map(i=>point(i,r));
  return {...row,flags,outcome,phase:"half",scaleMm:300,
    history:[19,20,21].map(frame=>({angle:90,frame,axis:[0,1,0]})),
    views:[-135,-110].map(angle=>({shot:{angle},n:384,mmPerPixel:.5,
      readings:{[key]:{points:points(radius),value}},fromPeer:{[key]:points(radius)}}))};
}

test("a new crossing, missing cut or contact transition survives otherwise quiet projections",()=>{
  const a=sample(.001), b=sample(.001);
  a.cuts=b.cuts=[{area:1},{area:1},{area:1}];
  a.ratios=b.ratios=[1,1,1];
  a.contact=b.contact={state:"near"};
  assert.deepEqual(jointChange(row,[a,b],match).tags,["quiet"]);
  b.cuts=[...a.cuts.slice(0,2),{area:null,selfIntersection:true}];
  b.ratios=[1,1,null];
  b.contact={state:"crossing"};
  const result=jointChange(row,[a,b],match);
  assert.deepEqual(result.signals.map(s=>s.key),["selfIntersection","section","contact"]);
  assert.deepEqual(result.tags,["added"]);
  assert.deepEqual(result.rigs[1].sections.intersections,[2]);
  assert.deepEqual(jointChange(row,[b,b],match).signals,[]);
  b.outcome="unknown";
  assert.deepEqual(jointChange(row,[a,b],match).tags,["unknown","added"]);
  const migrated={...b,cuts:b.cuts.toReversed(),ratios:b.ratios.toReversed()};
  assert.deepEqual(jointChange(row,[b,migrated],match).signals.map(s=>s.indices),[[0],[0]]);
  assert.deepEqual(jointChange(row,[a,{...b,phase:"other"}],match).signals,[]);
});

test("measure both anchors in baseline order, with separate changes per metric and per view",()=>{
  const a=sample(.04,["loss"]), b=sample(.02,["collapse"],"urgent",42);
  b.views[1].readings.fold.value=.06;
  const c=jointChange(row,[a,b],match);
  assert.deepEqual(c.signals.map(s=>[s.key,s.change]),[["loss","absent"],["collapse","added"]]);
  assert.deepEqual(c.tags,["absent","added","weaker","stronger"]);
  assert.deepEqual(c.views.map(v=>v.metrics[0].deltaMm),[-6,6]);
  for(const p of c.views[0].metrics[0].anchors.flat()) {
    assert.deepEqual(p.states.map(s=>s.inwardMm[1]),[10,8]);
    assert.equal(p.deltaInwardMm,-2);
  }
  assert.equal("score" in c,false);
  assert.equal("passed" in c,false);
});

test("a migrating silhouette with a blocked old peak is never graded by subtracting the two depths",()=>{
  const a=sample(.03,["loss"]), b=sample(.006,[],"check",38);
  b.views[0].fromPeer.fold[1].visibility.status="blocked";
  const shifted={...match,location:()=>({kind:"different",bindMm:67.2})};
  const c=jointChange(row,[a,b],shifted);
  const metric=c.views[0].metrics[0];
  assert.deepEqual(metric.mm,[9,1.8]);
  assert.deepEqual(metric.reasons,["visibility","location"]);
  assert.equal(metric.anchors[0][1].deltaInwardMm,undefined);
  assert.equal(metric.anchors[1][1].deltaInwardMm,2);
  assert.equal(metric.deltaMm,undefined);
  assert.deepEqual(c.tags,["absent","switched","unknown"]);
  assert.equal(c.signals[0].key,"loss");
  assert.ok(!c.tags.includes("weaker"));
});

test("missing support on one flank, close but unrelated edges, changed poses and layers withhold numerical comparison",()=>{
  for(const [cause,modify] of [
    ["patch", b=>b.views[0].fromPeer.fold[0]={missing:"patch"}],
    ["topology", (b,m)=>m.location=()=>({kind:"unmatched"})],
    ["edge", (b,m)=>m.location=()=>({kind:"different",bindMm:.05})],
    ["visibility", b=>b.views[0].fromPeer.fold[2].visibility.status="outside"],
    ["reading", b=>delete b.views[0].readings.fold],
    ["pose", b=>b.history[2].angle+=15],
    ["pose", b=>b.scaleMm+=1],
    ["pose", b=>b.history[0].axis=[1,0,0]],
    ["evidence", b=>b.outcome="unknown"],
  ]) {
    const b=sample(.001), map={...match};
    modify(b,map);
    const c=jointChange(row,[sample(.025,["loss"]),b],map);
    const item=c.views[0].metrics[0];
    assert.ok(item.reasons.includes(cause),cause);
    assert.equal(item.deltaMm,undefined);
    assert.ok(c.tags.includes("unknown"));
  }
  const c=jointChange(row,[sample(.1,["loss"]),{...row,views:[],flags:[],outcome:"unknown"}],match);
  assert.deepEqual(c.signals,[{key:"loss",active:[true,false],change:"unknown"}]);
  assert.deepEqual(c.tags,["unknown"]);
  assert.throws(()=>jointChange(row,[sample(.1),{...sample(.1),views:sample(.1).views.reverse()}],match),/机位/);
});

test("seam overflow on either or both sides is unknown without suppressing a valid fold delta",()=>{
  const bind=[{x:0,y:0,z:0,distanceTo:()=>0}];
  const parts=[0,1,2].map(()=>({ids:[0],bind}));
  const pairs=seamCandidates(parts,1);
  assert.equal(pairs,null);
  const overflow={...sample(.02),seamPairs:pairs?.length??null};
  const gap={...sample(.04,["seam"]),seamPairs:3,seam:{gapMm:5}};
  const clean={...sample(.001),seamPairs:0};
  for(const [a,b,active] of [[gap,overflow,[true,null]],[overflow,gap,[null,true]],
      [overflow,overflow,[null,null]],[clean,overflow,[false,null]]]) {
    const c=jointChange(row,[a,b],match);
    assert.deepEqual(c.signals,[{key:"seam",active,change:"unknown",reason:"seamLimit"}]);
    assert.ok(c.tags.includes("unknown"));
    assert.notEqual(c.views[0].metrics[0].deltaMm,undefined);
  }
  assert.deepEqual(jointChange(row,[gap,overflow],match).tags,["unknown","weaker"]);
  assert.equal(jointChange(row,[gap,clean],match).signals[0].change,"absent");
  assert.deepEqual(jointChange(row,[clean,clean],match).tags,["quiet"]);
});

test("subthreshold fold and drop still expose migration and occlusion in the case filters",()=>{
  for(const key of ["fold","drop"]) {
    const rigs=[.001,.002].map(n=>sample(n,[],"observe",40,key));
    const moved={...match,location:()=>({kind:"different",bindMm:25})};
    assert.deepEqual(jointChange(row,rigs,moved).tags,["switched"]);
    rigs[1].views[0].fromPeer[key][0].visibility.status="blocked";
    const c=jointChange(row,rigs,moved);
    assert.deepEqual(c.tags,["switched","unknown"]);
    assert.deepEqual(c.views[0].metrics[0].active,[false,false]);
    assert.deepEqual(jointChange(row,rigs,match).tags,["unknown"]);
  }
});

test("inner folds stay visible for review and small sampling jitter is not called a regression",()=>{
  const fold=v=>sample(v,["close"],"fold",45,"inner");
  assert.deepEqual(jointChange(row,[fold(.12),fold(.13)],match).tags,["fold"]);
  assert.deepEqual(jointChange(row,[sample(.02),sample(.0204)],match).tags,["retained"]);
  assert.deepEqual(jointChange(row,[sample(.02),sample(.02)],match).views[0].metrics[0].deltaMm,0);
});

test("preserve P00 and the unfavourable frame even when other frames improve",()=>{
  const rows=[row,{...row,priority:"P1",frame:21},{...row,priority:"P00",frame:22,entries:["pinned"]}];
  const reports=["old","new"].map((sha,i)=>({sha,mode:"crouch",fps:60,physics:false,missing:[],
    cases:rows.map(({frame},j)=>({...sample(.02,i===j?[j?"twoViews":"loss"]:[],i===j?"urgent":"check"),frame}))}));
  const report=changeReport(rows,reports,match,[{id:"pinned"}]);
  assert.equal(report.order[0],2);
  assert.equal(report.cases[1].signals[0].change,"added");
  assert.equal(report.cases[0].signals[0].change,"absent");
  assert.equal(report.coverage[1].supplemented,3);
  assert.equal(diffSummary(report,["old","new"],"crouch").cases.length,3);
  assert.throws(()=>diffSummary(report,["new","old"],"crouch"),/不完整/);
  reports[1].cases[0].side="left";
  assert.throws(()=>changeReport(rows,reports,match,[]),/不一致/);
});

test("validate joint diff scope and additive probes before reading either VRM",async()=>{
  const opt=diffOptions(["b","--mode","raise","raise:left:shoulder:7"]);
  assert.equal(opt.options.manual[0].frame,7);
  for(const args of [[],["b","--mode","../crouch"],["b","--mode","raise","crouch:left:hip:1"],
    ["b","--mode","raise","--mode","raise"],["b","raise:right:hip:-1"],["b","--profiles"]])
    await assert.rejects(renderRig(["a","out","--joint-diff",...args]),/指定|不一致/);
});

test("width deltas also require support in the previous or start frame, without adding cases",()=>{
  const frames=Array.from({length:21},()=>({values:{}}));
  frames[20].values={narrow:.15,jump:.08};
  const expanded=widthJobs([{report:{tracks:[{...row,frames}]}}],[row]);
  assert.deepEqual(expanded.map(c=>c.frame),[0,19,20]);
  for(const [metric,base] of [["jump",19],["narrow",0]]) {
    const rigs=[.2,.11].map(amount=>{
      const cases=expanded.map(({frame})=>{
        const c=sample(amount,[],"check",44,frame===20?metric:"narrow");
        c.frame=frame;
        for(const v of c.views) {
          v.shot.frame=frame;
          v.widthMm=frame===20?40:40+300*amount;
        }
        return c;
      });
      const result=withWidths(cases,[row]);
      assert.equal(result.length,1);
      return result[0];
    });
    const item=()=>jointChange(row,rigs,match).views[0].metrics[0];
    assert.equal(item().reference.shot.frame,base);
    assert.deepEqual(item().reference.widthsMm,[[40,40],[100,73]]);
    assert.equal(item().deltaMm,-27);
    rigs[1].views[0].widths[metric].points[0].moved=true;
    const moved={...match,location:(a,b)=>({kind:"edge",bindMm:b.moved?20:0})};
    const c=jointChange(row,rigs,moved);
    assert.deepEqual(c.views[0].metrics[0].reference.reasons,["location"]);
    assert.ok(c.tags.includes("switched") && c.tags.includes("unknown"));
    rigs[1].views[0].widths[metric].other[1].visibility.status="blocked";
    assert.equal(item().deltaMm,undefined);
    assert.deepEqual(item().reference.reasons,["visibility"]);
  }
});

test("explicit quiet widths retain both anchor groups and reference frames without extra alerts",()=>{
  const frames=Array.from({length:21},()=>({values:{narrow:-.005,jump:.001}}));
  const scans=[{report:{tracks:[{...row,frames}]}}];
  assert.equal(widthJobs(scans,[row]).length,1);
  const job={...row,manual:true};
  const expanded=widthJobs(scans,[job]);
  assert.deepEqual(expanded.map(c=>c.frame),[0,19,20]);
  for(const [key,reference] of [["narrow",0],["jump",19]]) {
    const rigs=[-.005,-.003].map(x=>withWidths(expanded.map(({frame})=>{
      const c=sample(x,[],"check",44,key);
      c.frame=frame;
      for(const v of c.views) {
        v.shot.frame=frame;
        v.widthMm=40;
      }
      return c;
    }),[job])[0]);
    const result=jointChange(job,rigs,match);
    assert.deepEqual(result.tags,["quiet"]);
    for(const view of result.views) {
      const [m]=view.metrics;
      assert.equal(m.reference.shot.frame,reference);
      assert.deepEqual(m.active,[false,false]);
      assert.deepEqual(m.anchors.map(g=>g.map(p=>p.states.length)),[[2,2,2],[2,2,2]]);
    }
  }
});
