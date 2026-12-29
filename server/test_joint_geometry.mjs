// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {contactPatch,sectionAt} from "../web/joint_geometry.js";
import {intersections} from "../web/attachment_crossing.js";

const tri=(points,indices=[0,1,2])=>({points,indices,lo:[-1,-1,-1],hi:[1,1,1]});
const plane=tri([[0,0,0],[1,0,0],[0,1,0]]);
const over=z=>tri([[.2,.2,z],[.2,.3,z],[.3,.2,z]]);
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-7,`${a} vs ${b}`);

test("bounded contact distinguishes missing, apart, close, coplanar touch and strict crossing",()=>{
  const testAt=b=>contactPatch(plane,b,300).report;
  assert.equal(testAt(tri([[0,0,0],[0,0,0],[0,0,0]])),null);
  assert.equal(testAt(over(.05)).state,"apart");
  assert.equal(testAt(over(.05)).distanceMm,null);
  assert.equal(testAt(over(.02)).state,"apart");
  near(testAt(over(.02)).distanceMm,6);
  const close=testAt(over(.005));
  assert.equal(close.state,"near");
  assert.equal(close.opposed,1);
  near(close.distanceMm,1.5);
  assert.equal(testAt(over(0)).state,"touching");
  assert.equal(intersections(plane,over(0)).pairs,0);
  const cuts=tri([[.2,.2,-.05],[.3,.3,.05],[.3,.2,-.01]]);
  assert.equal(testAt(cuts).state,"crossing");
  assert.equal(intersections(plane,cuts).pairs,1);
});
test("closest points may lie inside two edges and facing away does not supply contact support",()=>{
  const a=tri([[-1,0,0],[1,0,0],[0,-1,0]]);
  const b=tri([[0,-.5,.003],[0,.5,.003],[0,.5,.5]]);
  const r=contactPatch(a,b,400);
  near(r.report.distanceMm,1.2);
  assert.equal(r.witnesses.length,0);
  const c=over(.005);
  c.indices.reverse();
  assert.equal(contactPatch(plane,c,300).witnesses.length,0);
});
test("tree subdivision keeps proximal and distal face identities in order",()=>{
  const points=Array.from({length:25},(_,i)=>over(i===13?.004:.06).points).flat();
  const hit=contactPatch(plane,tri(points,points.map((_,i)=>i)),200).report.closest;
  assert.deepEqual(hit.faces,[0,13]);
  near(hit.proximal[2],0);
  near(hit.distal[2],.004);
});
function box(width,offset=0) {
  const points=[0,1].flatMap(y=>[[-width,y,-1],[width,y,-1],[width,y,1],[-width,y,1]].map(([x,y,z])=>[x+offset,y,z]));
  const triangles=[0,1,2,3].flatMap(i=>{const j=(i+1)%4;return [i,j,i+4,i+4,j,j+4]});
  return {points,triangles};
}
test("a closed cut keeps dimensions; multiple layers, open or off-limb cuts have no invented area",()=>{
  const full=box(2),cut=sectionAt(full,.23);
  near(cut.width,4); near(cut.depth,2); near(cut.area,8);
  assert.equal(sectionAt(box(2,4),.23).area,null);
  const open={...full,triangles:full.triangles.slice(3)};
  assert.equal(sectionAt(open,.23).area,null);
  assert.equal(sectionAt(open,.23).open,true);
  const outer=box(3,8);
  const both={points:full.points.concat(outer.points),triangles:full.triangles.concat(outer.triangles.map(i=>i+8))};
  assert.equal(sectionAt(both,.23).rings,2);
  assert.equal(sectionAt(both,.23).area,null);
});

test("a folded section is not allowed to subtract its own area",()=>{
  const cut=box(1);
  for(const p of cut.points) if(p[2]>0) p[0]=-p[0]*.7;
  const result=sectionAt(cut,.29);
  assert.equal(result.selfIntersection,true);
  assert.equal(result.area,null);
});
