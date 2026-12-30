// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { localContact, localPatch, inspectContact } from "../web/body_contact.js";
import { pulledEdge, transition } from "../web/body_transition.js";

const p=[[0,0,0],[1,0,0],[0,1,0],[.25,.25,-.5],[.25,.25,.5],[1,.2,.5]];
function sample(part) {
  return {indices:[0,1,2,3,4,5],rest:p,faces:[{part:"upper",index:0},{part,index:4}]};
}

test("local contact separates a fold from two parts and filters seam duplicates",()=>{
  let r=localContact(sample("lower"),p);
  assert.equal(r.between,1);
  assert.equal(r.within,0);
  assert.equal(r.faces,2);
  assert.equal(r.examples.length,1);
  assert.deepEqual(r.examples[0].worldM,[.25,.25,0]);
  r=localContact(sample("upper"),p);
  assert.equal(r.within,1);
  assert.equal(r.between,0);
  const duplicate=sample("upper");
  duplicate.rest=[...p.slice(0,5),[.00000001,1,0]];
  assert.equal(localContact(duplicate,p).faces,0);
  const touching=[...p.slice(0,3),[.25,.25,0],...p.slice(4)];
  assert.equal(localContact(sample("upper"),touching).faces,0);
  assert.ok(localContact(sample("upper"),p.map(()=>[0,0,0])).missing);
});

test("replay uses source triangles and matches their identities across different file indices",()=>{
  const part={id:"A",mesh:{geometry:{attributes:{position:{count:6}}}}},other={id:"B"};
  const refs=p.map((q,i)=>({part,rest:{toArray:()=>q},i,region:"chest"}));
  const surface={zones:{chest:{points:refs},waist:{points:[]}},parts:[{id:"A",refs,ids:[0,1,2,3,4,5]}]};
  assert.equal(localPatch(surface,"chest").indices.length,6);
  assert.ok(localPatch(surface,"waist").missing);
  const models=[part,other].map((obj,i)=>({surface,sim:{tracker:{position:({part,vertex})=>{
    assert.equal(part,obj);
    return {toArray:()=>!i && vertex===3?[.25,.25,.1]:p[vertex]};
  }}}}));
  const focuses=Array(2).fill({region:"chest",frame:27}), runs=models.map(()=>({at:f=>assert.equal(f,27)}));
  const pair={matches:new Map([["A",{parts:[part,other]}]]),missing:[]};
  const checks=inspectContact(models,runs,pair,focuses);
  assert.equal(checks.length,1);
  assert.equal(checks[0].more,true);
  assert.deepEqual(checks[0].values.map(v=>v.faces),[0,2]);
  assert.ok(inspectContact(models,runs,{missing:["B"]},focuses)[0].missing);
  assert.equal(inspectContact([models[0]],runs,null,focuses)[0].more,false);
});

test("a newly stretched anchor blocks a trial, an opening fold and rigid drift do not",()=>{
  for (const k of [.001,1,100]) {
    const pulls=(...args)=>pulledEdge(...args.map(v=>v*k));
    assert.ok(pulls(7,7.01,11.88,336,0,8.93));
    assert.ok(pulls(7,7.01,11.88,336,8.93,.15));
    assert.ok(!pulls(7,7.01,7.1,336,8.93,0));
    assert.ok(!pulls(7,3,11.88,336,0,8.93));
    assert.ok(!pulls(7,7,11.88,336,12,16.88));
    assert.ok(!pulls(7,12,12.2,336,.1,.3));
  }
});

test("revisit adjoining abdomen edges, track the same endpoints, fail on invalid positions",()=>{
  const part={id:"top"}, paired={id:"top2"};
  const a={part,i:8,region:"chest"}, b={part,i:3,region:"abdomen"};
  const edge={a,b,length:.007};
  const zones={chest:{edges:[]},abdomen:{edges:[edge,edge]}};
  const walker=transition({zones,frame:{height:.336}},"chest");
  const tracker=offset=>({sim:{tracker:{position:({part:p,vertex})=>{
    const x=vertex===8?0:.007+(p===paired?offset:0);
    return {x,distanceTo:v=>Math.abs(x-v.x)};
  }}}});
  const pair={matches:new Map([["top",{parts:[part,paired]}]])};
  const read=n=>walker.read(tracker(n),pair);
  const before=walker.read(tracker(.02));
  const r=walker.compare(before,read(.009));
  assert.equal(r.count,1);
  assert.equal(r.edges,1);
  assert.equal(r.worst.part,"top");
  assert.deepEqual(r.worst.edge,[8,3]);
  assert.deepEqual(r.worst.regions,["chest","abdomen"]);
  assert.ok(Math.abs(r.worst.gainMm-9)<1e-9);
  assert.equal(walker.compare(before,read(.0001)).count,0);
  assert.ok(walker.compare(before,read(NaN)).missing);
});
