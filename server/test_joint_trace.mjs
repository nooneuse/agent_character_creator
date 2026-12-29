// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { surfacePairs, followChord } from "../web/joint_trace.js";

function tracker(node,modified=false) {
  const named=modified?["leg","hips"]:["hips","leg"];
  const fields=rows=>({count:rows.length,getComponent:(i,j)=>rows[i][j]});
  const positions=[[0,0,0],[.1,0,0],[.1,.1,0],[.2,.1,0]];
  const attributes={position:fields(positions),skinIndex:fields(positions.map(()=>[0,1,0,0])),
    skinWeight:fields(positions.map((_,i)=>modified?[i===0?.4:1,i===0?.6:0,0,0]:[0,1,0,0]))};
  const part={node,nodeName:"leg",name:"leg",id:node+":0",primitive:0,mesh:{
    isSkinnedMesh:true,bindMatrix:{equals:()=>true},skeleton:{bones:named.map(name=>({name}))},
    geometry:{attributes,index:{count:6,getX:i=>[0,1,2,2,1,3][i]}}}};
  return {parts:[part],bindPoint(_,i) {
    return {v:positions[i],lerp(q,t){this.v=this.v.map((x,k)=>x*(1-t)+t*q.v[k]); return this;},
      distanceTo(q){return Math.hypot(...this.v.map((x,k)=>x-q.v[k]));}};
  }};
}
const point=(id,edge,t=.5)=>({part:id+":0",edge,t,worldM:[0,0,0]});
test("material points travel both ways by matched primitive, edge and fraction, never by screen location",()=>{
  const pairs=surfacePairs([tracker(1),tracker(23,true)]);
  const a=point(1,[0,1]),b=point(23,[2,3]);
  assert.deepEqual(pairs.parts,[{name:"leg",ids:["1:0","23:0"],primitive:0,edited:1}]);
  assert.deepEqual(pairs.edgeAt(0,a),{part:"23:0",edge:[0,1],t:.5});
  assert.deepEqual(pairs.edgeAt(1,b),{part:"1:0",edge:[2,3],t:.5});
  assert.deepEqual(pairs.influence(0,a),{edited:[0],weights:[[["leg",1]],[["leg",.7],["hips",.3]]]});
  assert.equal(pairs.location(a,b).kind,"different");
  assert.ok(Math.abs(pairs.location(a,b).bindMm-Math.sqrt(20000))<1e-6);
  assert.equal(pairs.location(a,point(23,[1,2])).kind,"adjacent");
  assert.deepEqual(pairs.location(a,point(23,[1,0])),{kind:"edge",bindMm:0});
});
test("retopology, duplicate nodes and changed geometry never borrow peer indices",()=>{
  for(const mutate of [
    t=>t.parts[0].mesh.geometry.index.getX=i=>[0,2,1,1,2,3][i],
    t=>t.parts.push({...t.parts[0],node:55}),
    t=>t.parts[0].mesh.geometry.attributes.position.getComponent=()=>0,
    t=>t.parts[0].nodeName="different",
  ]) {
    const after=tracker(1);
    mutate(after);
    const pairs=surfacePairs([tracker(1),after]);
    const p=point(1,[0,1]);
    assert.equal(pairs.location(p,p).kind,"unmatched");
    assert.ok(pairs.missing.length);
    assert.deepEqual(followChord([p],q=>pairs.edgeAt(0,q),()=>assert.fail()),[{missing:"topology"}]);
  }
});
test("keep both flanks and the invisible centre distinct from missing samples",()=>{
  const p=point(1,[0,1]);
  const chord=followChord([p,p,p],q=>q,(()=>{
    let i=0; return ()=>[null,{status:"blocked"},{status:"visible"}][i++];
  })());
  assert.deepEqual(chord,[{missing:"patch"},{status:"blocked"},{status:"visible"}]);
});
