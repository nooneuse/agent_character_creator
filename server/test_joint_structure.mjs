// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { inspectStructure, structureIndex, structureCase, structureFrames, weightShift } from "../web/joint_structure.js";
import { renderRig } from "./rig_views.mjs";

const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,[a,b]);
const vec=x=>({x,y:0,z:0,toArray:()=>[x,0,0],distanceTo:b=>Math.abs(b.x-x)});
function fixture() {
  const bones=[{name:"pelvis"},{name:"thigh"}];
  const roles=new Map([[bones[0],"hips"],[bones[1],"leftUpperLeg"]]);
  const fractions=[.1,.2,.7,.65,.4,.1,.9];
  const attributes={
    skinIndex:{getComponent:(_,i)=>i},
    skinWeight:{getComponent:(n,i)=>[fractions[n],1-fractions[n],0,0][i]}
  };
  const part={id:"3:0",mesh:{skeleton:{bones},geometry:{attributes}}};
  const refs=fractions.map((_,i)=>({i,part,rest:vec(.1+i*.01)}));
  // Last vertex is coincident with vertex 5, outside the two-ring window.
  refs[6].rest=refs[5].rest;
  const patch={refs,edges:[0,1,1,2,2,3,3,4,4,5],allowed:new Set(bones),clipped:new Set()};
  const points=[[0,1],[3,4],[4,5]].map(edge=>({edge,part:part.id,t:.25,visibility:{status:"visible"},
    restM:[.1025+edge[0]*.01,0,0],worldM:[edge[0]===0?.095:.1025+edge[0]*.01,0,0]}));
  const c={side:"left",zone:"hip",frame:4,scaleMm:300,flags:["loss"],issues:[{angle:135,metric:"fold",tag:"turn",lossPoint:0}],
    views:[{shot:{angle:135},readings:{fold:{points}}}]};
  const frames=[null,4].map(frame=>({frame,originM:[0,0,0],axis:[0,1,0],
    at:k=>[refs[k].rest.x-(k===0 && frame===4 ? .01 : 0),0,0]}));
  const run=cuts=>structureCase(c,structureIndex(patch,roles,{bindPoint:(_,i)=>refs[i].bind||refs[i].rest}),frames,cuts);
  return {run,patch,roles,c,points};
}

test("track the actual support flank through two edge rings and preserve the original seed weights",()=>{
  const {run}=fixture(), s=run(), p=s.points[0];
  assert.deepEqual(p.rings,[[0,1],[2],[3]]);
  assert.ok(p.focus && p.primary && p.loss);
  assert.equal(s.points[1].experiment,null);
  assert.deepEqual(p.extremes.transition,"1/2");
  close(s.links["1/2"].weightShift,.5);
  close(p.influences[0].value,.875);
  assert.equal(p.influences[0].role,"leftUpperLeg");
  assert.deepEqual(p.trace.map(f=>f.inwardMm),[0,7.5]);
  assert.deepEqual(p.experiment.transfers,[{roles:["leftUpperLeg","hips"],maxSymmetricFraction:.1}]);
  assert.deepEqual(s,run());
  close(weightShift([["a",.1],["b",.9]],[["b",.9],["a",.1]]),0);
});

test("check every support against the selected seed, even without inward loss",()=>{
  for(const [metric,primary,other,change] of [
    ["fold",0,2,{worldM:[.16,0,0]}], // Near the centre, far from the selected flank.
    ["drop",0,1,{restM:[.20,0,0]}],
    ["hollow",1,0,{part:"suit"}],
  ]) {
    const {c,points,run,patch}=fixture();
    patch.refs.pop(); // Isolate support checks from the coincident pair.
    c.issues=[{metric,angle:135,tag:metric,...(metric==="fold"?{lossPoint:0}:{})}];
    c.views[0].readings={[metric]:{points:metric==="drop"?points.slice(0,2):points}};
    assert.ok(run().points[primary].experiment);
    Object.assign(points[other],change);
    const p=run().points[primary];
    assert.deepEqual(p.warnings,["separate"]);
    assert.ok(p.experiment);
    assert.equal(p.trace.length,2);
    assert.deepEqual(p.supportGaps.map(g=>g.index),[other]);
    assert.equal(p.supportGaps[0].otherPart,!!change.part);
  }
  const {points,run}=fixture();
  points[0].worldM=points[0].restM=[0,0,0];
  for(const p of points.slice(1)) { p.worldM=[.06,0,0]; p.restM=[.09,0,0]; }
  assert.ok(run().points[0].experiment);
});

test("a self-intersecting section stays visible in a bounded experiment",()=>{
  const {c,run}=fixture();
  c.flags.push("incomplete");
  c.cuts=[{area:1},{area:1},{area:null}];
  assert.ok(run().points[0].experiment);
  const invalid=[{area:1},{area:1},{selfIntersection:true}];
  const reference=run(invalid);
  c.cuts=invalid;
  for(const s of [reference,run()]) for(const p of s.points) {
    assert.ok(p.warnings.includes("selfIntersection"));
    assert.equal(!!p.experiment,!p.limits.length);
    assert.equal(p.trace.length,2);
  }
});

test("shared POSITION buffers contribute only actual triangle vertices to joint patches and seams",async()=>{
  // Exercise the browser patch builder without downloading Three.js.
  class Vector3 {
    constructor(x=0,y=0,z=0) { Object.assign(this,{x,y,z}); }
    setFromMatrixPosition(m) { return Object.assign(this,m); }
    applyMatrix4() { return this; } // identity
    clone() { return new Vector3(this.x,this.y,this.z); }
    toArray() { return [this.x,this.y,this.z]; }
    sub(p) { this.x-=p.x; this.y-=p.y; this.z-=p.z; return this; }
    normalize() { return this; } // unit bone
    dot(p) { return this.x*p.x+this.y*p.y+this.z*p.z; }
    distanceTo(p) { return Math.hypot(this.x-p.x,this.y-p.y,this.z-p.z); }
  }
  const url=new URL("../web/rig_profiles.js",import.meta.url);
  const source=(await readFile(url,"utf8")).replace('import { Vector3 } from "three";',Vector3.toString())
    .replaceAll('from "./','from "'+new URL(".",url).href);
  const {jointPatch}=await import("data:text/javascript;base64,"+Buffer.from(source).toString("base64"));
  const bones=[{name:"hips",matrixWorld:new Vector3()},{name:"leftUpperLeg",matrixWorld:new Vector3(.1)},
    {name:"leftLowerLeg",matrixWorld:new Vector3(.1,-1)}];
  const positions=Array.from({length:6},(_,i)=>new Vector3(.1+i*.01,-.11,i%2*.01));
  const attributes={position:{count:6},skinIndex:{getComponent:(_,j)=>j},
    skinWeight:{getComponent:(_,j)=>[.4,.6,0,0][j]}};
  const part=(id,ids)=>({id,mesh:{isSkinnedMesh:true,visible:true,skeleton:{bones},
    geometry:{attributes,index:ids && {count:ids.length,getX:i=>ids[i]}},
    getVertexPosition:(i,p)=>Object.assign(p,positions[i])}});
  const tracker={parts:[part("3:0",[0,1,2]),part("3:1",[3,4,5])],bindPoint:(_,i)=>positions[i]};
  const build=()=>jointPatch({tracker,rawBone:n=>bones.find(b=>b.name===n)},"left","hip",{section:true});
  const roles=new Map(bones.map(b=>[b,b.name]));
  const patch=build(),index=structureIndex(patch,roles,tracker);
  assert.deepEqual(index.rows.map(r=>[r.id,r.vertex]),positions.map((_,i)=>[i<3?"3:0":"3:1",i]));
  assert.deepEqual(index.pairs,[]);
  const {c,points}=fixture();
  for(const [i,p] of points.entries()) p.edge=[i,(i+1)%3];
  const frames=[null,4].map(frame=>({frame,originM:[0,0,0],axis:[0,-1,0],at:i=>positions[i].toArray()}));
  assert.ok(structureCase(c,index,frames).points[0].experiment);
  tracker.parts[1]=part("3:1",[0,4,5]);
  assert.deepEqual(structureIndex(build(),roles,tracker).pairs,[[0,3]]);
  tracker.parts=[part("3:0",null)];
  assert.equal(build().refs.length,6);
});

test("separate split indices and layered parts never connect via proximity, even in the same primitive",()=>{
  for(const split of [true,false]) {
    const {patch,run,c}=fixture();
    patch.refs[6].rest=vec(.100001);
    if(!split) patch.refs[6].part={...patch.refs[6].part,id:"4:0"};
    c.seam={a:{id:"3:0",vertex:0},b:{id:patch.refs[6].part.id,vertex:6}};
    const s=run(),p=s.points[0];
    assert.deepEqual(p.seams,["0/6"]);
    assert.equal(s.jointSeam,"0/6");
    assert.ok(!p.rings.flat().includes(6));
    assert.equal(s.vertices[6].id,patch.refs[6].part.id);
    close(s.seams["0/6"].weightShift,.8);
    assert.equal(p.experiment,null);
    assert.ok(p.limits.includes("coincident"));
  }
});

test("catch a split already open at the reference pose, without welding or treating it as an edge",()=>{
  const {patch,run}=fixture();
  patch.refs[6].bind=vec(.1);
  const s=run(),p=s.points[0],pair=s.seams["0/6"];
  assert.equal(pair.bindMm,0);
  assert.equal(pair.restMm,50);
  assert.equal(pair.lengthMm[1],60);
  assert.ok(!s.links["0/6"]);
  assert.equal(p.experiment,null);
});

test("distinguish observation warnings from invalid geometry or weights",()=>{
  for(const [why,change] of [
    ["visibility",f=>f.points[0].visibility.status="blocked"],
    ["support",f=>f.points[1].visibility.status="unknown"],
    ["inner",f=>f.c.outcome="fold"],["layers",f=>f.c.flags.push("layers")],
    ["separate",f=>f.c.issues[0].separate=[{index:2}]],
    ["compound",f=>{ f.c.issues[0].metric="jump"; f.c.views[0].readings={jump:{points:f.points}}; }],
    ["weights",f=>f.patch.refs[0].part.mesh.skeleton.bones.push({name:"pelvis"})],
    ["external",f=>f.patch.allowed.delete([...f.roles.keys()][0])],
    ["clipped",f=>f.patch.clipped.add(1)],
    ["opposite",f=>f.roles.set([...f.roles.keys()][1],"rightUpperLeg")],
    ["auxiliary",f=>f.roles.delete([...f.roles.keys()][0])],
    ["weights",f=>[...f.roles.keys()][0].name="thigh"],
    ["jointSeam",f=>f.c.flags.push("seam")],
    ["edge",f=>f.points[0].edge=[0,4]],
  ]) {
    const f=fixture(); change(f);
    const p=f.run().points[0];
    const warning=["inner","layers","separate","compound","jointSeam"].includes(why);
    assert.ok((warning?p.warnings:p.limits).includes(why),why);
    assert.equal(!!p.experiment,warning,why);
  }
  const f=fixture(); f.c.issues=[];
  f.patch.refs.pop();
  const points=f.run().points;
  assert.ok(points.every(p=>p.experiment && !p.issue));
  assert.ok(points.some(p=>!p.primary && !p.focus));
});

test("select both directions of the actual crouch and never invent adjacent frames",()=>{
  const plan={sheets:[],phases:{down:[2,4],up:[15,17],peak:8,hold:9,late:10}};
  assert.deepEqual(structureFrames(plan,"crouch",{frame:0},19),[0,1,2,4,8,9,10,15,17,19]);
  assert.deepEqual(structureFrames(plan,"raise",{frame:10},10),[0,9,10]);
});

test("reject mismatched source and restore the requested pose even on diagnostic failure",async()=>{
  const plan={sha:"a",fps:60}, report={...plan,mode:"raise",physics:false,
    cases:[{frame:1,views:[{shot:{mode:"raise",frame:1,physics:false}}]}]};
  const take={report:{action:"raise",fps:60,sha256:"a"},frames:[[0,1]]};
  const restores=[],sim={sha256:"a",restore:f=>restores.push(f),simulate:()=>take};
  const check=()=>inspectStructure(sim,plan,{report,take},0,()=>{throw Error("stop");});
  assert.throws(check,/stop/);
  assert.deepEqual(restores,[0,1]);
  for(const bad of [{sha:"b"},{physics:true},{mode:"run"},{fps:30}])
    assert.throws(()=>inspectStructure(sim,plan,{take,report:{...report,...bad}},0),/不一致/);
  assert.deepEqual(restores,[0,1]);
  await assert.rejects(renderRig(["model","folder","--structure"]),/指定动作/);
  await assert.rejects(renderRig(["model","folder","--structure","raise:left:hip:-1"]),/关节取景/);
});

test("single-rig review offers structure on demand and serves both local modules",async()=>{
  const load=path=>readFile(new URL(path,import.meta.url),"utf8");
  const [html,handler]=await Promise.all([load("../web/index.html"),load("http_api/handler.py")]);
  for(const name of ["rgStructure","rgStructureOpen"]) assert.equal(html.split('id="'+name+'"').length,2);
  for(const mod of ["joint_structure","joint_structure_view"]) assert.ok(handler.includes('"/'+mod+'.js"'));
});
