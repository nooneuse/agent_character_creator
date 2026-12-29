// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { adjudicate, coordinate, forecast, queue } from "../web/pose_search.js";
import { measureFields } from "../web/pose_matrix.js";

const point={view:0,metric:"fold"}, source={frame:10,zone:"hip",shots:[{angle:135}]};
const structure=()=>({points:[point]});

// Both together deepen the fold in pose 2. B alone worsens the target.
// A alone causes a small regression there. A and a *negative* dose of B
// can protect both poses. The actual controls may refute this estimate.
function run(mix) {
  const [a,b]=mix;
  const controls=[0,-1,1,0].map(sign=>{
    const depths=[8-sign*(4*a-b),8+sign*(a+2*b),6];
    const frames=depths.map((fold,k)=>({frame:10+k,priority:k===2?"P2":"P0",views:[{
      angle:135,shot:{frame:10+k},mmPerPixel:1,metrics:{fold},
      supports:{fold:[{edge:[1,2],bindM:[0,0,0],part:"x",visibility:"visible"}]}
    }]}));
    return {sign,frames};
  });
  const plan={proposal:{},status:"candidate",reasons:[],direction:{sign:1},
    near:[{frame:10,probes:controls.slice(0,3).map(row=>({envelopeMm:row.frames[0].views[0].metrics.fold}))}]};
  return {point:0,source,controls,mix,plan,restored:true,patch:{mix,roles:["u","l"],edits:[{},{}]}};
}

test("only a remeasured pair may compensate two opposing pose demands",async()=>{
  const m=await coordinate(run,structure,300);
  assert.ok(m.selected>=3);
  const d=m.decisions[m.selected];
  assert.ok(d.mix[0]>0 && d.mix[1]<0);
  assert.ok(d.gain>0);
  assert.deepEqual(d.stops,[]);
  assert.ok(m.decisions[0].stops.includes("increase"));
  assert.ok(m.tests.length<=6);
  assert.equal(m.columns.length,m.trials.length*2);
});

test("a predicted gain can neither authorize an untested plan nor erase a single guard",async()=>{
  const m=await coordinate(mix=>{
    const t=run(mix);
    if(mix[1]<0) t.controls[2].frames[1].views[0].metrics.fold=15;
    return t;
  },structure,300);
  assert.equal(m.selected,null);
  assert.equal(m.status,"review");
  assert.equal((await coordinate(run,structure,300,[88])).selected,null);
  const blocked=await coordinate(()=>({source,blocked:["inner"],controls:[]}),structure,300);
  assert.equal(blocked.selected,null);
  assert.equal(blocked.status,"blocked");
});

test("explicit lower-priority guards reserve the short remeasurement queue too",async()=>{
  const initial=await measureFields(run);
  const conflict=initial.rows.find(q=>q.frame===11);
  conflict.priority="P2";
  conflict.values=Array(6).fill(conflict.baseline+5);
  assert.ok(queue(initial,point).length>0);
  assert.deepEqual(queue(initial,point,null,[11]),[]);
});

test("weak responses, missing supports, adverse changes in the other view and P00 always stay separate",async()=>{
  const initial=await measureFields(run);
  assert.equal(forecast({baseline:null,values:[]},[1,1]),null);
  assert.equal(forecast({baseline:2,values:[0,0,0,1,null,4]},[1,-1]),null);
  assert.deepEqual(queue({...initial,rows:initial.rows.map(q=>({...q,mmPerPixel:100}))},point),[]);
  for(const [reason,mutate] of [
    ["visibility",v=>{v.metrics.fold=6;v.supports.fold[0].visibility="blocked"}],
    ["support",v=>{v.metrics.fold=6;v.supports.fold[0].bindM[0]=.03}],
    ["coverage",v=>v.metrics.fold=null],["increase",v=>v.metrics.fold=8.6]
  ]) {
    const t=run([1,-.5]);
    for(const r of t.controls) {
      const f=r.frames[1]; f.priority="P00";
      f.views.push({...structuredClone(f.views[0]),angle:110});
    }
    mutate(t.controls[2].frames[1].views[1]);
    assert.ok(adjudicate(t,300).stops.includes(reason),reason);
  }
  const blocked=run([1,-.5]);
  blocked.plan.reasons=["regression"];
  assert.ok(adjudicate(blocked,300).stops.includes("regression"));
  const p2=run([1,-.5]);
  p2.controls[2].frames[2].views[0].metrics.fold=7;
  assert.equal(adjudicate(p2,300).p2,1);
  assert.ok(adjudicate(p2,300,[12]).stops.includes("increase"));
});

test("two distinct target regions need separate material witnesses for the exact same edit",async()=>{
  const structure={source:{...source,frame:11},points:[{...point,focus:true}]};
  function pair(mix,other=false) {
    const t=run(mix);
    t.source=other?structure.source:source;
    for(const c of t.controls) c.frames[1].views[0].metrics.fold=c.frames[0].views[0].metrics.fold;
    t.plan.near[0].frame=t.source.frame;
    return t;
  }
  const main=()=>({points:[point]});
  const secondary=mix=>pair(mix,true);
  const good=await coordinate(m=>pair(m),main,300,[11],{structure,run:secondary});
  assert.equal(good.selected,0);
  for(const edit of [t=>t.plan.reasons.push("neighbours"),t=>t.plan.direction.sign=-1]) {
    const result=await coordinate(m=>pair(m),main,300,[11],{structure,run(mix){
      const t=secondary(mix); edit(t); return t;
    }});
    assert.equal(result.selected,null);
  }
  await assert.rejects(coordinate(m=>pair(m),main,300,[11],{structure,run(mix){
    const t=secondary(mix); t.patch.edits.pop(); return t;
  }}),/同一编辑/);
});
