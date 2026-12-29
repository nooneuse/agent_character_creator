// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {join} from "node:path";
import {tmpdir} from "node:os";
import {mkdtemp,readFile,writeFile,rm} from "node:fs/promises";
import {createRequire} from "node:module";
import {Output,store} from "../web/part_glb.mjs";
import {loadModel} from "../web/observe_mesh.mjs";
import {checkPlan} from "./hair_panels.mjs";
import {structure,validateIntent,analyze,init,openings,exportBudget} from "./hair_structure.mjs";
import {section} from "./hair_sections.mjs";

const item={question:"主束是否压住内层？",impact:"改变侧面轮廓",evidence:"线条在交界处消失",
  hypothesis:"两层交叠",alternative:"同一片上的颜色",test:"斜侧能看到次层的起点"};
const intent={structures:[item]};
const record={sha:"before",intent};
function head() {
  const out=new Output();
  out.doc.nodes[0].children=[];
  for (const [i,name] of ["Inner","Outer","Loose","Clip","Ear"].entries()) {
    const x=i===4?.22:0, z=i*.01;
    const POSITION=store(out,new Float32Array([x-.08,-.08,z,x+.08,-.08,z,x,.08,z]),"VEC3",5126);
    const mesh=out.add("meshes",{primitives:[{attributes:{POSITION}}]});
    out.doc.nodes[0].children.push(out.add("nodes",{name,mesh}));
  }
  return out.bytes();
}
const model=loadModel(head());
const layers={inner:["1/0"],main:["2/0"],accents:["3/0"],cover:["4/0"],
  angles:[[0,0]],cuts:[["y",0],["x",1]]};
function recipe() {
  const spec=init(record,model,"hash");
  spec.groupViews=spec.groupViews.slice(0,1);
  Object.assign(spec.checks[0],layers);
  return spec;
}

test("only explicitly budgeted GLB primitives count, with indexed and unindexed triangles",()=>{
  const parts=[...model.parts,{id:"6/0",idx:new Uint16Array([0,1,2,0,2,3])}];
  const selection={parts:["1/0","6/0"],planned:2};
  assert.deepEqual(exportBudget(parts,selection),{...selection,modelTriangles:7,actual:3,difference:1});
  assert.equal(exportBudget(parts).actual,null);
  assert.equal(exportBudget(parts,{...selection,planned:4}).difference,-1);
  for (const bad of [null,{parts:[],planned:0},{parts:["1/0","1/0"]},{parts:["wrong"]},
    {...selection,planned:1.5},{...selection,planned:-1}]) assert.throws(()=>exportBudget(parts,bad));
});

test("group background hints only locate enclosed regions, never change the projection",()=>{
  const ids=Uint16Array.from([
    0,1,1,1,1,1,
    0,1,0,0,1,1,
    1,1,1,1,0,1,
    1,0,1,1,1,1,
    1,0,1,1,1,1,
    1,0,1,1,1,1]);
  const before=ids.slice();
  assert.deepEqual(openings(ids,6),{count:2,boxes:[
    {pixels:2,left:2,top:1,right:3,bottom:1},{pixels:1,left:4,top:2,right:4,bottom:2}
  ]});
  assert.deepEqual(ids,before);
  ids[2]=0;
  assert.equal(openings(ids,6).count,1);
});

test("visible marks and inferred paths are distinct and bound to supplied images",()=>{
  const images=[{width:100,height:200}];
  const mark={image:0,kind:"seen",points:[[0,0],[99,199]]};
  const validate=marks=>validateIntent({structures:[{...item,marks}]},images);
  validate([mark,{...mark,kind:"inferred"}]);
  validateIntent(intent,[]);
  for (const marks of [[],[{...mark,image:1}],[{...mark,kind:"guess"}],[{...mark,points:[[0,0],[100,199]]}]])
    assert.throws(()=>validate(marks));
  for (const x of [[],[item,item],[{...item,impact:""}],[{...item,alternative:item.hypothesis}]])
    assert.throws(()=>validateIntent({structures:x},[]));
});

test("stages restore accents and ornaments without removing unlisted anatomy",async()=>{
  const spec=recipe(), bytes=model.parts.map(p=>p.points.slice());
  const [r]=(await analyze(record,spec,model,"hash")).results;
  assert.deepEqual(r.views[0].rows.map(v=>v.visible.flat()),layers.inner.concat(layers.main,layers.accents,layers.cover).map(id=>[id]));
  assert.deepEqual(r.views[0].rows.map(v=>v.hidden.length),[3,2,1,0]);
  assert.deepEqual(r.unseen,["1/0","2/0","3/0"]);
  assert.deepEqual(r.sections.map(s=>s.segments),[4,0]);
  assert.deepEqual(model.parts.map(p=>p.points),bytes);
  const one=recipe();
  Object.assign(one.checks[0],{...layers,main:[],accents:[],cover:[],focus:[.2,0,0,.15]});
  const [single]=(await analyze(record,one,model,"hash")).results;
  assert.deepEqual(single.unseen,["1/0"]);
  assert.equal(single.sections[0].segments,0);
  assert.deepEqual(single.views[0].camera.slice(1,5),[.2,0,0,.15]);
});

test("invalid role assignments, swapped arguments and stale model or plan are rejected",async()=>{
  await assert.rejects(analyze(record,recipe(),model,"other"),/模型/);
  await assert.rejects(analyze({...record,sha:"other"},recipe(),model,"hash"),/计划/);
  for (const bad of [{inner:["4/0"]},{main:["bogus"]},{question:"changed"},{angles:[]},
    {angles:[[0,100]]},{cuts:[["t",2]]},{focus:[0,0,0,-1]},{inner:[],main:[]}]){
    const spec=recipe();
    Object.assign(spec.checks[0],bad);
    await assert.rejects(analyze(record,spec,model,"hash"));
  }
  for (const groupViews of [[],[["bad"]],null]) {
    await assert.rejects(analyze(record,{...recipe(),groupViews},model,"hash"),/机位/);
  }
});

test("world cuts work on indexed and open surfaces, clip lines and skip tangents and coplanar faces",()=>{
  const triangle={id:"a",points:[-2,0,1, 2,0,1, 0,1,1],idx:[0,1,2]};
  const cut=(axis,at,mesh=triangle)=>{
    const hits=[];
    const result=section([mesh],[[],["a"]],[0,0,1,2],[axis,at],(...args)=>hits.push(args));
    return {result,hits};
  };
  assert.deepEqual(cut("y",0).hits,[[[-1,0],[1,0],1]]);
  assert.equal(cut("y",0).result.counts[0].clipped,1);
  assert.equal(cut("y",1).hits.length,0);
  assert.equal(cut("z",1).result.counts[0].coplanar,1);
  assert.deepEqual(cut("x",0,{...triangle,idx:null}).hits,[[[0,0],[0,1],1]]);
  const diagonal={id:"a",points:[-2,.8,1, -.8,2,1, 0,0,0]};
  assert.equal(cut("z",1,diagonal).hits.length,0);
});

let graphics;
try { graphics=createRequire(import.meta.url)("@napi-rs/canvas"); } catch {}

test("an opening outside the selected lock is marked only on the diagnostic copy",{skip:!graphics},async t=>{
  const tmp=await mkdtemp(join(tmpdir(),"hair group "));
  t.after(()=>rm(tmp,{recursive:true,force:true}));
  const file=join(tmp,"intent.json"),glb=join(tmp,"head.glb"),spec=join(tmp,"spec.json"),out=join(tmp,"shots");
  await writeFile(file,JSON.stringify(intent));
  const {record}=await structure(["plan",file,join(tmp,"plan")]);
  const model=new Output();
  model.doc.nodes[0].children=[];
  for (const [x,y,w,h] of [[-1,-1,2,.8],[-1,.2,2,.8],[-1,-.2,.8,.4],[.2,-.2,.8,.4],[1,1,.2,.2]]) {
    const quad=[x,y,0,x+w,y,0,x+w,y+h,0,x,y,0,x+w,y+h,0,x,y+h,0];
    const POSITION=store(model,new Float32Array(quad),"VEC3",5126);
    const mesh=model.add("meshes",{primitives:[{attributes:{POSITION}}]});
    model.doc.nodes[0].children.push(model.add("nodes",{mesh}));
  }
  await writeFile(glb,model.bytes());
  const recipe=await structure(["init",record,glb]);
  recipe.groupViews=[["整头",0,0,0,3,0,0]];
  Object.assign(recipe.checks[0],{main:["5/0"],angles:[[0,0]]});
  await writeFile(spec,JSON.stringify(recipe));
  const result=await structure(["run",record,spec,out,glb]);
  const [g]=JSON.parse(await readFile(result.report)).group;
  assert.equal(g.openings.count,1);
  const {left,top}=g.openings.boxes[0];
  const ctx=graphics.createCanvas(1201,1201).getContext("2d");
  for (const prefix of ["","openings-"]) {
    ctx.drawImage(await graphics.loadImage(await readFile(join(out,prefix+g.image))),0,0);
    const [r,green]=ctx.getImageData(left-4,top-4,1,1).data;
    assert.equal(r>green,!!prefix);
  }
});
test("plan works without a model or graphics dependency and rejects changed records",async t=>{
  const tmp=await mkdtemp(join(tmpdir(),"hair intent "));
  t.after(()=>rm(tmp,{recursive:true,force:true}));
  const file=join(tmp,"intent.json"),dir=join(tmp,"saved"),glb=join(tmp,"head.glb");
  await writeFile(file,JSON.stringify(intent));
  const result=await structure(["plan",file,dir]);
  await assert.rejects(structure(["plan",file,dir]),/已有/);
  await writeFile(glb,head());
  assert.equal((await structure(["init",result.record,glb])).checks[0].question,item.question);
  const saved=JSON.parse(await readFile(result.record));
  saved.record.intent.structures[0].test="rewritten";
  await writeFile(result.record,JSON.stringify(saved));
  await assert.rejects(structure(["init",result.record,glb]),/记录已变化/);
});

test("drawing to blockout to shared blind camera, without rewriting any inputs",{skip:!graphics},async t=>{
  const tmp=await mkdtemp(join(tmpdir(),"hair layers "));
  t.after(()=>rm(tmp,{recursive:true,force:true}));
  const file=join(tmp,"intent.json"),dir=join(tmp,"saved"),glb=join(tmp,"head.glb");
  const png=join(tmp,"ref.png"),spec=join(tmp,"spec.json"),out=join(tmp,"shots");
  const marks=[{image:0,kind:"inferred",points:[[10,10],[70,70]]}];
  await writeFile(file,JSON.stringify({structures:[{...item,marks}]}));
  const image=graphics.createCanvas(90,90).toBuffer("image/png");
  await writeFile(png,image);
  const {record}=await structure(["plan",file,dir,png]);
  await writeFile(glb,head());
  const recipe=await structure(["init",record,glb]);
  assert.ok(recipe.groupViews.some(camera=>camera[6]>=70));
  delete recipe.groupViews; // Pre-existing recipes get the same default coverage.
  assert.equal(recipe.parts[0].triangles,1);
  recipe.parts[0].triangles=99;
  recipe.budget={parts:["1/0","2/0"],planned:2};
  Object.assign(recipe.checks[0],layers);
  await writeFile(spec,JSON.stringify(recipe));
  const run=["run",record,spec,out,glb];
  await writeFile(spec,JSON.stringify({...recipe,sha256:"stale"}));
  await assert.rejects(structure(run),/模型版本/);
  await writeFile(spec,JSON.stringify(recipe));
  const result=await structure(run);
  const report=JSON.parse(await readFile(result.report));
  assert.equal(report.group.length,9);
  assert.equal(result.firstLook,join(out,report.group[0].image));
  assert.equal((await graphics.loadImage(await readFile(result.firstLook))).width,1201);
  assert.deepEqual(result.checks[0].emptyCuts,[["x",1]]);
  await assert.rejects(structure(run),/已有/);
  for (const path of [join(dir,"reference-1.png"),join(out,"1-view-1.png"),join(out,"1-cut-1.png")])
    assert.ok((await graphics.loadImage(await readFile(path))).width);
  const assessment=JSON.parse(await readFile(join(out,"assessment.json")));
  assert.equal(assessment.sha256,recipe.sha256);
  assert.equal(assessment.plan,recipe.plan);
  assert.equal(assessment.assessment[0].question,item.question);
  assert.equal(assessment.group.firstLook,"");
  assert.deepEqual(assessment.sectionChoices,[]);
  assert.equal(assessment.budget.actual,2);
  assert.equal(assessment.budget.difference,0);
  assert.deepEqual(assessment.budget,report.budget);
  assert.equal(assessment.group.recheck,"");
  const fields=JSON.parse(await readFile(join(out,"review-fields.json")));
  assert.equal(assessment.assessment[0].quality,"");
  assert.equal(fields.qualityReview,true);
  checkPlan({...fields,goal:"a",keep:"b",risk:"c",face:"anchor",held:[38,-5]});
  assert.deepEqual(await readFile(png),image);
  assert.deepEqual(await readFile(glb),Buffer.from(head()));
});

test("identical front outlines can hide a raised outer lock or a continuous fringe",async()=>{
  const sheet=(id,z)=>({id,points:[-.1,.1,z,.1,.1,z,.1,-.1,z,-.1,-.1,z],idx:[0,1,2,2,3,0]});
  const capture=async layered=>{
    const parts=[sheet("1/0",0)];
    if (layered) parts.push(sheet("2/0",.06));
    const spec=recipe();
    Object.assign(spec.checks[0],{main:layered?["2/0"]:[],accents:[],cover:[],
      focus:[0,0,0,.3],angles:[[0,0],[50,0]],cuts:[["y",0]]});
    let area;
    const report=await analyze(record,spec,{parts},"hash",{layer(frame,step){
      if (step===3 && area===undefined) area=frame.ids.reduce((n,id)=>n+Number(id!==0),0);
    }});
    return {area,...report.results[0]};
  };
  const flat=await capture(false),raised=await capture(true);
  assert.equal(flat.area,raised.area);
  assert.deepEqual(flat.sections[0].counts.map(c=>c.id),["1/0"]);
  assert.deepEqual(raised.sections[0].counts.map(c=>c.id),["1/0","2/0"]);
  assert.deepEqual(raised.views[0].rows.at(-1).visible.flat(),["2/0"]);
  assert.deepEqual(raised.views[1].rows.at(-1).visible.flat(),["1/0","2/0"]);
});
