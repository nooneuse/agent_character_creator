// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import {hairViews} from "./hair_views.mjs";
import assert from "node:assert/strict";
import {Output,store} from "../web/part_glb.mjs";
import {newView,alignment,restore,measure,scan} from "../web/observation.mjs";
import {loadModel,axes,raster,size} from "../web/observe_mesh.mjs";
import {openSession,report,imageMatrix} from "../web/observe_render.mjs";

const cam=["袖口",0,0,0,1.201,0,0];
function fixture(edit=()=>{}) {
  const out=new Output(), d=out.doc;
  d.nodes[0].children=[];
  for (const [name,lo,hi,z] of [["上衣",-.21,-.11,0],["袖口",.11,.22,0],["袖边",.32,.36,0],["遮挡",.1,.24,.1]]) {
    const POSITION=store(out,new Float32Array([lo,-.2,z,hi,-.2,z,lo,.2,z,hi,.2,z]),"VEC3",5126);
    const indices=store(out,new Uint16Array([0,1,2,2,1,3]),"SCALAR",5123);
    const mesh=out.add("meshes",{primitives:[{attributes:{POSITION},indices}]});
    d.nodes[0].children.push(out.add("nodes",{name,mesh}));
  }
  edit(out,d);
  return out.bytes();
}
const selected=["1/0","2/0","3/0"];
test("depth, both boundaries, hidden occluder, independent gap selection, missing edge",()=>{
  const model=loadModel(fixture());
  const v=newView(cam,1);
  v.parts[0].selected=selected;
  const read=()=>measure(v,[model],[raster(model,cam,v.parts[0].hidden)]).readings[0];
  const blocked=read();
  assert.equal(blocked.gaps.length,1);
  assert.deepEqual(blocked.focus.parts,["1/0","3/0"]);
  v.parts[0].hidden=["4/0"];
  const free=read();
  assert.equal(free.gaps.length,2);
  assert.deepEqual(free.focus.parts,["1/0","2/0"]);
  assert.ok(Math.abs(free.focus.widthMm-220)<=1);
  v.probe=865;
  assert.ok(Math.abs(read().focus.widthMm-100)<=1);
  v.probe=500;
  v.parts[0].selected=["2/0"];
  assert.equal(read().focus,null);
  v.parts[0].selected=[];
  assert.deepEqual(read().coverage,[]);
});

test("vertical line does not count the exterior or join gaps across a narrow detail",()=>{
  const ids=new Uint16Array(7*7);
  for (const y of [0,1,3,6]) ids[y*7+4]=1;
  const {coverage,gaps}=scan(ids,[{id:"cuff"}],["cuff"],"y",4,7);
  assert.deepEqual(gaps.map(g=>g.pixels),[[1.5,2.5],[3.5,5.5]]);
  assert.deepEqual(coverage.map(c=>c.clipped),[true,false,true]);
});

test("aligned rotated reference, third point warning and signed differences",()=>{
  const m=loadModel(fixture()), v=newView(cam,2,0);
  for (const p of v.parts) Object.assign(p,{selected,hidden:["4/0"]});
  v.marks[0]={name:"左肩",image:[10,100],model:[500,600]};
  v.marks[1]={name:"右肩",image:[10,0],model:[700,600]};
  v.ends=[500,700];
  const normal=raster(m,cam,["4/0"]);
  const edited=raster(loadModel(fixture((_,d)=>d.nodes[1].translation=[.02,0,0])),cam,["4/0"]);
  const read=()=>measure(v,[m,m],[normal,edited]);
  const r=read();
  assert.equal(r.fit.quality,"未用第三点校验");
  assert.equal(r.reference.ratio,1);
  assert.deepEqual(r.reference.imagePixels,[[10,100],[10,0]]);
  assert.equal(r.secondMinusFirst.startMm,20);
  assert.equal(r.secondMinusFirst.endMm,0);
  assert.equal(r.secondMinusFirst.widthMm,-20);
  assert.ok(r.readings[0].focus.ratio>1);
  v.marks[2]={name:"衣角",image:[30,50],model:[600,640]};
  assert.equal(alignment(v).residual,0);
  v.marks[2].model[0]+=12;
  assert.equal(read().fit.quality,"仅定性");
  assert.deepEqual(read().modelMinusReference,[null,null]);
  assert.deepEqual(imageMatrix({width:size,height:size},null,true),[1,0,0,1,0,0]);
});

test("orthographic scale, back view and right camera axis",()=>{
  const m=loadModel(fixture());
  function gap(span,yaw) {
    const camera=[...cam.slice(0,4),span,yaw,0];
    return scan(raster(m,camera,["4/0"]).ids,m.parts,selected,"x",600).gaps[0];
  }
  assert.deepEqual(gap(1.201,180).parts,["3/0","2/0"]);
  const [lo,hi]=gap(2.402,0).pixels;
  assert.ok(Math.abs(hi-lo-110)<=1);
  assert.equal(axes([...cam.slice(0,5),90,0])[0][2],-1);
});

test("nested transforms and skin bind matrices respect the default morph",()=>{
  const m=loadModel(fixture((out,d)=>{
    d.nodes[0].scale=[2,2,2];
    d.nodes[1].translation=[.01,0,0];
    const joint=out.add("nodes",{translation:[0,1,0]});
    d.nodes[0].children.push(joint);
    d.nodes[2].skin=out.add("skins",{joints:[joint],inverseBindMatrices:store(out,
      new Float32Array([1,0,0,0,0,1,0,0,0,0,1,0,0,-.5,0,1]),"MAT4",5126)});
    const p=d.meshes[1].primitives[0];
    p.attributes.JOINTS_0=store(out,new Uint8Array(16),"VEC4",5121);
    p.attributes.WEIGHTS_0=store(out,new Uint8Array(16).map((_,i)=>i%4?0:255),"VEC4",5121,{normalized:true});
    d.nodes[2].weights=[.5];
    p.targets=[{POSITION:store(out,new Float32Array(12).fill(.1),"VEC3",5126)}];
  }));
  assert.ok(Math.abs(m.parts[0].points[0]+.4)<1e-6);
  assert.ok(Math.abs(m.parts[1].points[1]-.7)<1e-6);
});

test("replay is read-only, deterministic, version-bound and rejects invalid marks, views and parts",async()=>{
  const bytes=fixture(), copy=bytes.slice(), files=[{name:"test.glb",bytes}];
  await assert.rejects(openSession(files,null,null),/版本/);
  const session=await openSession(files);
  const v=newView(cam,1);
  v.parts[0].selected=selected;
  session.views=[v,structuredClone(v)];
  const shoot=s=>s.views.map(view=>measure(view,s.models,[raster(s.models[0],view.camera,[])]));
  const plan=report(session,shoot(session));
  const replay=await openSession(files,null,JSON.parse(JSON.stringify(plan)));
  assert.deepEqual(shoot(replay),plan.results);
  assert.deepEqual(bytes,copy);
  assert.throws(()=>restore(plan,[],session.models,[]),/版本/);
  for (const update of [
    v=>v.camera[4]=0,v=>v.parts[0].hidden=["42/0"],v=>v.at=size,
    v=>v.marks[0].model=[-1,2],v=>v.ends=[100,200],v=>v.probe=NaN
  ]) {
    const bad=structuredClone(plan);
    update(bad.views[1]);
    assert.throws(()=>restore(bad,session.sources,session.models,[]));
  }
  assert.throws(()=>loadModel(fixture((_,d)=>d.buffers[0].uri="bad")),/内嵌/);
});

test("hair cameras frame both heads, disambiguate sides and leave alignment explicit",()=>{
  const models=[loadModel(fixture()),loadModel(fixture((_,d)=>d.nodes[1].translation=[2,1,.25]))];
  const views=hairViews(models);
  assert.equal(views.length,9);
  assert.deepEqual(views.map(v=>v.camera.slice(5)),[[0,0],[0,0],[45,0],[-45,0],[90,0],[-90,0],[180,0],[180,70],[0,-60]]);
  assert.equal(views[0].gray,true);
  assert.deepEqual(views[1].parts.map(x=>x.selected),models.map(m=>m.parts.map(p=>p.id)));
  for (const {camera,image} of views) {
    assert.equal(image,null);
    for(const axis of axes(camera).slice(0,2)) for(const m of models) for(const {points} of m.parts){
      for(let i=0;i<points.length;i+=3) {
        const distance=axis.reduce((s,n,k)=>s+n*(points[i+k]-camera[1+k]),0);
        assert.ok(Math.abs(distance)<camera[4]/2);
      }
    }
  }
  assert.equal(hairViews([models[0]])[0].parts.length,1);
});
