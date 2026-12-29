// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { matchSamples } from "../web/body_sampling.js";

function sample(id,i,j,flip=false) {
  const refs=[0,1,2].map(n=>({part:{id},i:n,rest:{n,distanceTo:p=>Math.abs(p.n-n)}}));
  const edge=(a,b)=>({a:refs[a],b:refs[b],length:Math.abs(a-b)});
  const flank={test:[edge(i,j)],pairs:[flip?edge(2,0):edge(0,2)]};
  const used=new Set();
  return {zones:{flank},parts:[{id,refs}],track:p=>used.add(p),used,meta:{coverage:{flank:{}}}};
}

function pairing(x,y) {
  const node={parts:[x.parts[0],y.parts[0]]};
  return {matches:new Map([["a",node]]),reverse:new Map([["b",node]]),missing:[]};
}

test("shared edge and seam samples include both rigs even if the dominant bone changed",()=>{
  const a=sample("a",0,1), b=sample("b",1,2,true), p=pairing(a,b);
  matchSamples(a,b,p);
  assert.deepEqual(p.missing,[]);
  for (const [s,id] of [[a,"a"],[b,"b"]]) {
    assert.deepEqual(s.zones.flank.test.map(e=>[e.a.i,e.b.i,e.length]),[[0,1,1],[1,2,1]]);
    assert.equal(s.zones.flank.pairs.length,1);
    assert.equal(s.used.size,3);
    for (const point of s.used) assert.equal(point.part.id,id);
    assert.deepEqual(s.meta.coverage.flank,{pairedEdges:2,pairedSeams:1});
  }
});

test("an untracked counterpart keeps the comparison unverified",()=>{
  const a=sample("a",0,1), b=sample("b",1,2), p=pairing(a,b);
  b.parts[0].refs[0]=null;
  matchSamples(a,b,p);
  assert.equal(p.missing.length,1);
  assert.equal(a.zones.flank.test.length,1);
  assert.equal(b.zones.flank.test.length,1);
});
