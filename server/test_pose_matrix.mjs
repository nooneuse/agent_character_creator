// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { partitionPatch } from "../web/weight_patch.js";
import { fields, matrixTarget, measureFields, responseMatrix } from "../web/pose_matrix.js";
import { renderRig } from "./rig_views.mjs";

test("partition the original bounded footprint on the bind edge, without doubling shared vertices",()=>{
  const s={vertices:[0,.01,.0025,-.004,.02].map(x=>({bindM:[x,0,0]}))};
  const patch={step:.02,edits:s.vertices.map((_,id)=>({id,fraction:id<2?.02:.01}))};
  const row=mix=>{
    const field=partitionPatch(patch,s,[0,1],mix);
    return s.vertices.map((_,i)=>field.edits.find(q=>q.id===i)?.fraction??0);
  };
  const a=row([1,0]), b=row([0,1]);
  assert.deepEqual(a,[.02,0,.0075,.01,0]);
  assert.deepEqual(a.map((v,i)=>v+b[i]),row([1,1]));
  assert.deepEqual(row([1,-1]).map(v=>Math.round(v*1000)),[20,-20,5,10,-10]);
  for(const bad of [[1,2],[NaN,.1],[0,0],[.1],["1",1]]) assert.throws(()=>row(bad));
  assert.deepEqual(partitionPatch(patch,s,[0,0],[1,1]).blocked,["edge"]);
});

function control(mix) {
  const source={mode:"raise",zone:"shoulder",frame:11,side:"left",sha:"fixture"};
  const [a,b]=mix;
  const controls=[0,-1,1,0].map(sign=>({sign,frames:[11,15].map(frame=>({
    frame,phase:"lowering",priority:"P0",views:[{angle:0,mmPerPixel:.5,shot:{frame,angle:0},
      metrics:{fold:frame===11?6-sign*(a+b):2+sign*(a-b),narrow:null}}]
  }))}));
  return {source,mix,controls,restored:true,point:0,limit:.01,patch:{mix,roles:["leftUpperArm","leftShoulder"]}};
}

test("record both signs independently in every pose and retain unknowns",async()=>{
  const m=await measureFields(control);
  assert.deepEqual(m.rows[0].values,[8,4,7,5,7,5]);
  assert.deepEqual(m.rows[1].values,Array(6).fill(null));
  assert.deepEqual(m.rows[2].values,[2,2,1,3,3,1]);
  assert.equal(m.columns.length,6);
  for(const edit of [
    t=>t.source.sha="other",t=>t.patch.roles.reverse(),t=>t.controls[2].frames.pop(),
    t=>t.controls[0].frames[0].views[0].metrics.fold=2,t=>t.controls[2].frames[0].views[0].shot.angle=5,
    t=>t.controls[3].frames[0].views[0].metrics.fold=12
  ]) {
    const trials=fields.map(q=>control(q.mix));
    edit(trials[1]);
    assert.throws(()=>responseMatrix(trials));
  }
  const locked=await measureFields(mix=>({...control(mix),controls:[],blocked:["inner"]}));
  assert.deepEqual(locked.blocked,["inner"]);
  assert.equal(locked.trials.length,1);
  assert.deepEqual(locked.rows,[]);
});

test("the explicit target is stable even if a protected frame comes earlier",async()=>{
  const first=control([1,1]).source;
  assert.equal(matrixTarget([first,{...first,frame:3}]),first);
  assert.throws(()=>matrixTarget([first,{...first}]),/重复/);
  for(const x of ["raise:left:hip:3","crouch:left:shoulder:3","raise:right:shoulder:3"])
    await assert.rejects(renderRig(["missing","unused","--pose-matrix","raise:left:shoulder:11",x]),/同一动作/);
});

test("opposite local bone rankings give the same signed pair in either traversal order",async()=>{
  const {experimentFor}=await import("../web/joint_structure.js");
  const {transferPatch}=await import("../web/weight_patch.js");
  const vertices=[.7,.65,.35,.3,.5].map((x,vertex)=>({vertex,bindM:[vertex*.004,0,0],
    weights:[{role:"hips",bone:"H",value:x},{role:"leftUpperLeg",bone:"L",value:1-x}]
      .sort((a,b)=>b.value-a.value)}));
  function point(ids) {
    const p={ids,part:"3:0",focus:true,primary:true,issue:"support",limits:[],rings:[ids,[4],[]]};
    return {...p,experiment:experimentFor(p,vertices)};
  }
  const a=point([0,1]), b=point([2,3]);
  const run=(p,q,mix)=>transferPatch({vertices,partner:{vertices,points:[q]}},p,300,.02,mix);
  const patch=run(a,b,[.5,-.25]), peer=run(b,a,[-.25,.5]);
  assert.deepEqual(patch.roles,["hips","leftUpperLeg"]);
  assert.deepEqual(peer.roles,patch.roles);
  assert.deepEqual(peer.edits,patch.edits);
  assert.deepEqual(patch.edits.slice(0,4).map(q=>q.fraction),[.01,.01,-.005,-.005]);
  assert.equal(patch.edits.length,5);
  assert.deepEqual(b.experiment.transfers[0].roles,["leftUpperLeg","hips"]);
});

test("two patches keep shared vertices unique and bounded, independent of traversal order",async()=>{
  const {pairedPatch}=await import("../web/weight_patch.js");
  const patch=ids=>({step:.02,roles:["hips","leftUpperLeg"],edits:ids.map(id=>({id,vertex:id,fraction:.02}))});
  const a=patch([1,2]), b=patch([2,3]);
  assert.deepEqual(pairedPatch(a,b).edits,patch([1,2,3]).edits);
  assert.deepEqual(pairedPatch(a,b,[1,-1]).edits.map(q=>q.id),[1,3]);
  assert.deepEqual(pairedPatch(a,b,[.5,1]).edits,pairedPatch(b,a,[1,.5]).edits);
  assert.ok(pairedPatch(a,{...b,roles:["chest","neck"]}).blocked);
  await assert.rejects(renderRig(["x","y","--pose-pair","raise:left:shoulder:3"]),/两个不同/);
});
