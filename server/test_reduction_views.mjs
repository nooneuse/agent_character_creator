// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {newView} from "../web/observation.mjs";
import {size} from "../web/observe_mesh.mjs";
import {features,probes,observe,compare} from "./reduction_views.mjs";

function plate(id,left,right,z=0) {
  return {id,points:new Float64Array([left,-.2,z,right,-.2,z,left,.2,z,right,.2,z]),
    idx:new Uint16Array([0,1,2,2,1,3])};
}
const m={parts:[plate("1/0",-.3,-.05),plate("2/0",.05,.3),plate("3/0",-.1,.2,.1)]};
const view=newView(["局部",0,0,0,1.201,0,0],1);
view.parts[0]={selected:["1/0","2/0"],hidden:["3/0"]};

test("bind to the matching model slot and recompute only from source geometry",()=>{
  const raw=newView(view.camera,2);
  raw.parts[1]=view.parts[0];
  const recipe={version:1,size,projection:"orthographic",sources:["old","match"].map(sha256=>({sha256,type:"model"})),
    views:[raw],results:[{readings:[]}]};
  assert.deepEqual(probes(recipe,"match",m),[view]);
  assert.throws(()=>probes(recipe,"wrong",m),/版本/);
  assert.throws(()=>probes(recipe,"old",m),/没有选件/);
  raw.parts[1]={selected:["404/0"],hidden:[]};
  assert.throws(()=>probes(recipe,"match",m),/部件/);
});

test("pin the two sides of a selected opening, reject closure and measure signed drift",()=>{
  const plan=observe(m,[view]);
  assert.equal(plan.cameras.length,8);
  assert.ok(plan.marks[0].includes(4) && plan.marks[1].includes(4));
  assert.ok(!plan.marks[2].includes(4));
  assert.ok(plan.pixels[2]>0);
  const same=compare(m,m,plan);
  assert.ok(same.angles.every(v=>v.changed===0 && v.switched===0));
  assert.deepEqual(same.gaps[0].shiftMm,[0,0]);
  const edit=last=>({parts:[m.parts[0],plate("2/0",last,.3),m.parts[2]]});
  const moved=compare(m,edit(.06),plan).gaps[0];
  assert.equal(moved.hidden,true);
  assert.ok(Math.abs(moved.shiftMm[1]-10)<1.1);
  assert.throws(()=>compare(m,edit(-.08),plan),/开口消失/);
  assert.throws(()=>observe(m,[{...view,probe:1}]),/没有命中/);
});

test("soft weights distinguish occlusion, contour and folds without replacing an opening lock",()=>{
  const flat=plate("p",0,1);
  const measure=p=>features(p,new Uint8Array([0,1,3,4]),10);
  const a=measure(flat);
  const mask=Buffer.from(a.mask,"base64");
  assert.ok(mask[0]<mask[1] && mask[1]<mask[2] && mask[2]<mask[3]);
  assert.equal(a.opening,1);
  flat.points[11]=.8;
  const b=measure(flat);
  assert.ok(b.bend>a.bend);
  assert.equal(Buffer.from(b.mask,"base64")[3],255);
});
