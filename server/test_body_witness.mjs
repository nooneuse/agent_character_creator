// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { pairedPicks, followPicks, pickChange } from "../web/body_witness.js";

const part=i=>({node:i,primitive:1,id:i+":1",name:"panel"});
const parts=[part(4),part(2)];
const pair={missing:[],reverse:new Map([[parts[1].id,{parts}]]),matches:new Map([[parts[0].id,{parts}]])};
const located=parts.map((p,i)=>({...p,region:"leftElbow",face:[8,9,10+i],barycentric:[.2,.3,.5]}));

test("a click follows the same skinned triangles, even with different local part IDs",()=>{
  const matches=pairedPicks(located,pair);
  const [before,after]=parts.map((p,i)=>{
    const sim={tracker:{position:({part,face,barycentric})=>{
      assert.equal(part.id,p.id);
      assert.deepEqual(barycentric,[.2,.3,.5]);
      return {toArray:()=>[p.node,face[2],0]};
    }}};
    const screen={mmPerPixel:.5,probe:({part,edge,worldM})=>{
      assert.equal(part,p.id);
      assert.equal(worldM[1],edge[2]);
      return {pixel:worldM.slice(0,2),status:"visible"};
    }};
    return followPicks(sim,screen,matches,i);
  });
  assert.deepEqual(pickChange("leftElbow",located,before,after,true),{status:"changed",motionMm:[1,1]});
  assert.deepEqual(pairedPicks(located,{...pair,missing:["incompatible"]}),[]);
  assert.equal(pairedPicks([located[0],{...located[1],node:42}],pair)[1],null);
});

test("screen displacement needs two visible, matched samples and never infers a fix",()=>{
  const a=parts.map((_,source)=>({source,pixel:[4,3],mmPerPixel:2,status:"visible"}));
  const check=(patch,where=located,aligned=true)=>pickChange("leftElbow",where,a,[a[0],{...a[1],...patch}],aligned).status;
  assert.equal(check({pixel:[4.1,3]}),"negligible");
  assert.equal(check({pixel:[4,8]}),"mixed");
  assert.equal(check({status:"blocked"}),"occluded");
  assert.equal(check({status:"outside"}),"boundary");
  assert.equal(check({status:"unknown"}),"unknown");
  assert.equal(check({},located,false),"unknown");
  assert.equal(check({},[located[0],{missing:"no hit"}]),"unknown");
  for (const patch of [{name:"glove"},{region:"rightElbow"},{primitive:0}])
    assert.equal(check({},[located[0],{...located[1],...patch}]),"foreground");
  assert.equal(check({pixel:[NaN,0]}),"unknown");
});
