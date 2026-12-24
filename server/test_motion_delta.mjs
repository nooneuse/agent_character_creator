// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const js = name => readFile(new URL("../web/"+name+".js",import.meta.url),"utf8");
const moduleURL = code => "data:text/javascript;base64,"+Buffer.from(code).toString("base64");
let source = await js("motion_delta");
for (const name of ["strain_metrics","attachment_metrics"]) {
  source = source.replace("./"+name+".js", moduleURL(await js(name)));
}
const { changedParts, compareMotion, extrema } = await import(moduleURL(source));

const attr = rows => ({ count:rows.length, getComponent:(i,k) => rows[i][k] });
const coords = [[0,0,0],[1,0,0],[0,1,0]];
function part(name,node,bones,weight) {
  const attributes = {
    position: attr(coords),
    skinIndex: attr(coords.map(() => [0,1,0,0])),
    skinWeight: attr(coords.map(() => [weight,1-weight,0,0])),
  };
  return { id:node+":0", nodeName:name, name, node, primitive:0, mesh:{
    skeleton:{ bones }, isSkinnedMesh:true, bindMatrix:{ equals:() => true },
    geometry:{ attributes, index:{ count:3, getX:i => i } },
  } };
}

test("align by unique name and primitive, ignore local joint slots, refuse ambiguous topology", () => {
  const bones = [{name:"hips"},{name:"spine"}];
  const a = part("a",1,bones,.2), b = part("a",24,[...bones].reverse(),.8);
  const match = () => changedParts([a],[b]).matches.get(a.id);
  assert.equal(match().changed.size,0);
  assert.equal(match().parts[1].id,"24:0");
  assert.equal(changedParts([a],[b,{ ...b, node:3 }]).matches.size,0);
  assert.equal(changedParts([a],[]).missing.length,1);
  b.mesh.geometry.index.getX = i => 2-i;
  assert.equal(match(),undefined);
  b.mesh.geometry.index.getX = i => i;
  b.mesh.geometry.attributes.position = attr([[0,0,0],[1,0,0],[0,2,0]]);
  assert.equal(match(),undefined);
});

test("both directions survive in one mesh, disregarding invalid measurements", () => {
  const sample = (a,b) => ({peaks:[{value:a},{value:b}]});
  const result = extrema([sample(1,4),sample(5,2),sample(3,4),{invalid:true}]);
  assert.deepEqual(result.map(r => r.delta),[3,-3]);
});

// A tiny animated fixture. The patch changes only the shirt. The unchanged
// shoulder pulls away while the hip ornament tracks the shirt more closely.
class Point {
  constructor(x,y,z) { this.set(x,y,z); }
  set(x,y,z) { Object.assign(this,{x,y,z}); return this; }
  clone() { return new Point(this.x,this.y,this.z); }
  addScaledVector(v,k) { return this.set(this.x+k*v.x,this.y+k*v.y,this.z+k*v.z); }
  distanceTo(v) { return Math.hypot(this.x-v.x,this.y-v.y,this.z-v.z); }
  toArray() { return [this.x,this.y,this.z]; }
}

function fixture(copy, degenerate = false) {
  const bones = [{name:"hips"},{name:"spine"},{name:"arm"}];
  const body = part("shirt",copy ? 7 : 1,bones,copy ? .1 : .2);
  const sleeve = part("sleeve",2,bones.slice(1),0);
  const belt = part("belt",3,bones,1);
  const bindPoint = (_,i) => new Point(...coords[i]);
  let pose;
  const tracker = {
    parts:[body,sleeve,belt], bindPoint,
    anchor:(part,vertex) => ({part,vertex}),
    nearest(take,a,ref) {
      assert.equal(copy,false,"never search again in the copy");
      assert.equal(ref,body);
      return {part:ref, face:[0,1,2], barycentric:[.05,.05,.9]};
    },
    position({part,vertex,barycentric}) {
      if (barycentric || part === belt) return new Point(.05,.9,0);
      const p = bindPoint(part,vertex);
      if (part === body && pose) {
        if (pose.action === "raise") p.x += (copy ? .08 : .02)*pose.f;
        if (pose.action === "pickup") {
          p.x += (copy ? .001 : .03)*pose.f;
          if (degenerate && copy && pose.f === 1) p.y = 0;
        }
      }
      return p;
    },
  };
  return { tracker, sha256:copy ? "copy" : "before", hasLibrary:true,
    rawBone:name => bones.find(b => b.name === name),
    screening:() => ({missing:[],zones:[{ label:"肩", region:"leftSleeve", angle:45, actions:["raise"],
      parts:[], pairs:[[{part:sleeve,vertex:0},{part:body,vertex:0}]] }]}),
    simulate(action,attachments,offOnly) {
      assert.equal(offOnly,true);
      return {frames:[[0,1,2].map(f => ({action,f}))]};
    },
    restore:p => { pose=p; },
  };
}
const run = (sims, ctrl = new AbortController(), notify = () => {}) => compareMotion(sims,ctrl.signal,notify);

test("fixed waist surface improves while shoulder regresses, with identical frames and neighbours", async () => {
  const result = await run([fixture(false),fixture(true)]);
  assert.deepEqual(result.sha256,["before","copy"]);
  assert.deepEqual(result.changes.map(c => c.name),["shirt"]);
  const seam = result.results.find(h => h.kind === "seam");
  assert.equal(seam.b.copyId,"7:0");
  assert.deepEqual(seam.samples,[{frame:1,values:[20,80]},{frame:2,values:[40,160]}]);
  const drift = result.results.find(h => h.kind === "drift");
  assert.deepEqual(drift.b.barycentric,[.05,.05,.9]);
  assert.deepEqual(drift.peaks.map(p => Math.round(p.value)),[60,2]);
  assert.ok(drift.delta < 0 && seam.delta > 0);
});

test("no false improvement from collapsed reference triangles, missing clips or cancellation", async () => {
  const result = await run([fixture(false),fixture(true,true)]);
  assert.ok(result.missing.some(s => s.includes("退化")));
  assert.ok(!result.results.some(h => h.kind === "drift"));
  const other = fixture(true);
  other.hasLibrary = false;
  const partial = await run([fixture(false),other]);
  assert.ok(partial.missing.some(s => s.includes("pickup")));
  assert.ok(partial.results.some(h => h.kind === "seam"));
  const ctrl = new AbortController();
  await assert.rejects(run([fixture(false),other],ctrl,() => ctrl.abort()),{name:"AbortError"});
});
