// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {mkdtemp,readFile,writeFile,rm,readdir} from "node:fs/promises";
import {join} from "node:path";
import {tmpdir} from "node:os";
import {Output,store} from "../web/part_glb.mjs";
import {loadModel} from "../web/observe_mesh.mjs";
import {review} from "./hair_review.mjs";
import {checkFace,checkPlan,cameras} from "./hair_panels.mjs";

function model(x,shift=0) {
  const out=new Output();
  out.doc.nodes[0].children=[];
  for (const [name,p] of [["Face",shift],["Forelock",x]]) {
    const POSITION=store(out,new Float32Array([p,-.1,0,p+.1,-.1,0,p,.1,0]),"VEC3",5126);
    const mesh=out.add("meshes",{primitives:[{attributes:{POSITION}}]});
    out.doc.nodes[0].children.push(out.add("nodes",{name,mesh}));
  }
  return out.bytes();
}
const plan={face:"Face",goal:"打开颊缝",keep:"主面连续",risk:"出现暗坑",held:[-55,5],
  details:[{camera:["局部",0,0,0,.5,-50,5],selected:["Forelock"],lines:[["x",430,400]]}]};

// Exercise the same checkpoint code on machines with no optional canvas package.
function trace(models) {
  return {png:Buffer.from(models.map(m=>Math.round(100*m.parts[1].points[0]))),
          frames:models.map(()=>({ids:[]}))};
}
async function setup(t,extra={}) {
  const tmp=await mkdtemp(join(tmpdir(),"hair vote "));
  t.after(()=>rm(tmp,{recursive:true,force:true}));
  const dir=join(tmp,"new review");
  const read=async name=>JSON.parse(await readFile(join(dir,name),"utf8"));
  const put=async (name,data)=>{
    const path=join(tmp,name);
    await writeFile(path,JSON.stringify(data));
    return path;
  };
  const base=join(tmp,"known-good.glb"),trial=join(tmp,"new-model.glb");
  await writeFile(base,model(.1));
  await writeFile(trial,model(.2));
  const start=["start",dir,base,await put("plan.json",{...plan,...extra})];
  await review(start);
  const run=(command,...files)=>review([command,dir,...files],trace);
  async function vote(round,prefer,ready="yes") {
    const text={ready,goal:"端点位置可见",keep:"高光连续"};
    return put(round+".json",{...await read(round+"/blind/ballot.json"),A:text,B:text,
      prefer,evidence:"预留角度颊缝出现较早"});
  }
  return {base,trial,dir,start,read,put,run,vote};
}

test("blind, swapped, diagnosis, reveal, then a separate decision, without overwriting either input",async t=>{
  const {base,trial,dir,read,run,vote,put}=await setup(t);
  await run("pair",trial);
  const original=await readFile(join(dir,"pair/blind/1.png"));
  const visible=await read("pair/blind/brief.json");
  assert.deepEqual(Object.keys(visible),["goal","keep","risk","views"]);
  assert.deepEqual(visible.views[1],["预留",-55,5]);
  assert.deepEqual((await readdir(join(dir,"pair/blind"))).sort(),
    ["1.png","2.png","3.png","4.png","5.png","6.png","ballot.json","brief.json"]);
  assert.doesNotMatch(JSON.stringify(visible),/Face|Forelock|glb|sha|base|trial|430/);
  await assert.rejects(run("reveal"),/缺少/);
  await assert.rejects(run("vote",join(dir,"pair/blind/ballot.json")),/逐稿/);
  const first=await vote("pair","A");
  await run("vote",first);
  assert.deepEqual(original,(await readFile(join(dir,"cross/blind/1.png"))).reverse());
  await assert.rejects(run("vote",first),/不匹配/);
  await assert.rejects(run("reveal"),/缺少/);
  await run("vote",await vote("cross","B"));
  const [detail]=await read("check/details/readings.json");
  assert.deepEqual(detail.visibleSelection,[false,false]);
  assert.equal(detail.samples[0].A,null);
  assert.equal(detail.samples[0].sameNodes,null);
  const result=await run("reveal");
  assert.equal(result.initial.A,original[0]===10?"base":"trial");
  assert.equal(result.initial.A,result.swap.B);
  assert.equal(result.comparison.stable,true);
  const decision={...await read("reveal/decision.json"),next:"mix",gain:"发尖错落",loss:"开口较晚",
    reason:"主束较暗",transfer:"只借末端"};
  await assert.rejects(run("finish",await put("other.json",{...decision,id:"mismatch"})),/不匹配/);
  await assert.rejects(run("finish",await put("empty.json",{...decision,reason:""})),/填写/);
  await run("finish",await put("real.json",decision));
  assert.equal((await read("finish/record.json")).record.next,"mix");
  assert.deepEqual(await readFile(base),await readFile(join(dir,"base.glb")));
  assert.deepEqual(await readFile(trial),await readFile(join(dir,"pair/trial.glb")));
  await assert.rejects(run("reveal"),/已/);
});

test("a missing selection in a detail view leaves both votes reviewable",async t=>{
  const {dir,trial,run,vote,read}=await setup(t);
  await run("pair",trial);
  await run("vote",await vote("pair","A"));
  await review(["vote",dir,await vote("cross","B")],(models,camera,selected,options)=>{
    assert.equal(options.allowEmpty,true);
    return {png:Buffer.from("detail"),frames:[{ids:[2]},{ids:[1,0]}]};
  });
  const [detail]=await read("check/details/readings.json");
  assert.deepEqual(detail.visibleSelection,[true,false]);
  assert.equal(detail.samples[0].secondMinusFirst,null);
  assert.equal((await run("reveal")).comparison.stable,true);
});

test("switching preference or readiness is recorded even if both votes choose the left column",async t=>{
  const {trial,run,vote}=await setup(t);
  await run("pair",trial);
  await run("vote",await vote("pair","A"));
  await run("vote",await vote("cross","A","no"));
  assert.deepEqual((await run("reveal")).comparison,
    {initial:"A",afterSwap:"B",changed:["A","B"],stable:false});
});

test("failed captures can be retried, reused paths and tampered versions are rejected",async t=>{
  const {base,trial,dir,run,vote,start}=await setup(t);
  await assert.rejects(review(start),/已有/);
  await assert.rejects(run("pair",base),/相同/);
  await writeFile(trial,model(.2,.01));
  await assert.rejects(run("pair",trial),/脸/);
  await writeFile(trial,model(.2));
  await assert.rejects(review(["pair",dir,trial],()=>{throw Error("模拟失败");}),/模拟失败/);
  await run("pair",trial);
  const first=await vote("pair","unsure");
  await writeFile(join(dir,"pair/blind/1.png"),"changed");
  await assert.rejects(run("vote",first),/画面已变/);
  await writeFile(join(dir,"pair/trial.glb"),model(.35));
  await assert.rejects(run("vote",first),/模型已改变/);
  await writeFile(join(dir,"record.json"),'{"record":{}}');
  await assert.rejects(run("vote",first),/记录已改变/);
});

test("portrait cameras use the shared face while the full view contains both drafts",()=>{
  const models=[loadModel(model(4)),loadModel(model(.2))];
  checkFace(models,plan.face);
  assert.throws(()=>checkFace(models,"unknown"),/找不到/);
  const [full,held]=cameras(models,plan);
  assert.ok(full[4]>4 && held[4]<.5);
  assert.deepEqual(held.slice(5),plan.held);
  assert.deepEqual(cameras(models,plan),cameras([...models].reverse(),plan));
  for (const edit of [{goal:" "},{held:[0,0]},{held:[1,90]},{details:[{camera:[]}]},
    {details:[{camera:held,lines:[["x",0,0]]}]}]) assert.throws(()=>checkPlan({...plan,...edit}));
});

test("blind close-ups keep private names out and report shared omissions even with a stable preference",async t=>{
  const camera=["private-part",0,0,0,.25,-39,7];
  const structures=["分缝层次可见？","外轮廓连续？"].map(question=>({question,camera}));
  const {trial,run,vote,read,put}=await setup(t,{structures});
  await run("pair",trial);
  const brief=await read("pair/blind/brief.json");
  assert.deepEqual(brief.questions,structures.map(s=>s.question));
  assert.deepEqual(brief.views.at(-1),["结构 2",-39,7]);
  assert.doesNotMatch(JSON.stringify(brief),/private-part|Forelock/);
  await assert.rejects(run("vote",await vote("pair","A")),/结构判断/);
  for (const round of ["pair","cross"]) {
    const ballot=await read(round+"/blind/ballot.json");
    for (const side of ["A","B"]) {
      assert.equal(ballot[side].structures.length,2);
      Object.assign(ballot[side],{ready:"unsure",goal:"位置可见",keep:"主面完整",structures:[
        {state:"missing",evidence:"斜角没有看到内层"},
        {state:side==="A"?"seen":"unsure",evidence:"耳边高光"}]});
    }
    await run("vote",await put(round+"-filled.json",{...ballot,prefer:round==="pair"?"A":"B",evidence:"留白"}));
  }
  const {comparison}=await run("reveal");
  assert.equal(comparison.stable,false);
  assert.equal(comparison.structures[0].stable,true);
  assert.deepEqual(comparison.structures[0].sharedOmission,[true,true]);
  assert.deepEqual(comparison.structures[1].afterSwap,["unsure","seen"]);
  assert.deepEqual(comparison.structures[1].sharedOmission,[false,false]);
  for (const bad of [[],[...structures,structures[0]],[{question:"q",camera:[]}]]){
    assert.throws(()=>checkPlan({...plan,structures:bad}));
  }
});

test("visible but flawed in both drafts, then verify the actual final export",async t=>{
  const camera=["private",0,0,0,.25,90,0];
  const structures=[{question:"颊边主面可追踪吗？",camera}];
  assert.throws(()=>checkPlan({...plan,qualityReview:true}),/structures/);
  assert.throws(()=>checkPlan({...plan,structures,qualityReview:"yes"}),/qualityReview/);
  const {base,dir,trial,run,read,put}=await setup(t,{structures,qualityReview:true});
  const out=join(dir,"final");
  await run("pair",trial);
  await assert.rejects(run("recheck",trial,out),/缺少/);
  for (const round of ["pair","cross"]) {
    const ballot=await read(round+"/blind/ballot.json");
    assert.equal(ballot.A.structures[0].quality,"");
    for (const side of ["A","B"]) {
      Object.assign(ballot[side],{ready:"no",goal:"见到眼尾",keep:"颊尖可见"});
      Object.assign(ballot[side].structures[0],{state:"seen",quality:"revise",evidence:"眼尾向后折"});
    }
    Object.assign(ballot,{prefer:"neither",evidence:"两侧都绕眼"});
    const bad=structuredClone(ballot);
    delete bad.B.structures[0].quality;
    await assert.rejects(run("vote",await put("bad.json",bad)),/quality/);
    Object.assign(bad.B.structures[0],{state:"unsure",quality:"pass"});
    await assert.rejects(run("vote",await put("bad.json",bad)),/quality/);
    await run("vote",await put("ballot.json",ballot));
  }
  const {comparison}=await run("reveal");
  assert.equal(comparison.stable,true);
  assert.deepEqual(comparison.structures[0].sharedOmission,[false,false]);
  assert.deepEqual(comparison.structures[0].quality.sharedRevision,[true,true]);
  const decision={...await read("reveal/decision.json"),next:"rebuild",gain:"眼神",loss:"发根断口\n侧面急弯",
    reason:"保留睫尾",transfer:"眼尾层次"};
  await run("finish",await put("choice.json",decision));
  const final=join(dir,"revision.glb");
  await writeFile(final,model(.3,.01));
  await assert.rejects(run("recheck",final,out),/脸/);
  await writeFile(final,model(.3));
  const {shots}=await run("recheck",final,out);
  assert.deepEqual(shots.at(-2).slice(5),[90,0]);
  assert.deepEqual(shots.at(-1).slice(5),[75,0]);
  assert.deepEqual([...await readFile(join(out,"1.png"))],[10,30]);
  const report=await read("final/report.json");
  assert.deepEqual(report.items.map(i=>i.question),[plan.risk,"发根断口","侧面急弯",structures[0].question]);
  assert.equal(report.prior[0].afterSwap[1].evidence,"眼尾向后折");
  const resolve=(model,file)=>review(["resolve",out,model,file]);
  await assert.rejects(resolve(final,await put("report.json",report)),/邻角/);
  for (const [i,item] of report.items.entries())
    Object.assign(item,{status:["fixed","open","fixed","kept"][i],original:"主面顺下",neighbor:"侧面仍有断口"});
  const file=await put("report.json",report);
  await assert.rejects(resolve(base,file),/版本/);
  const png=join(out,"1.png"),bytes=await readFile(png);
  await writeFile(png,"changed");
  await assert.rejects(resolve(final,file),/复拍图/);
  await writeFile(png,bytes);
  assert.deepEqual(await resolve(final,file),{open:["发根断口"]});
  await assert.rejects(resolve(final,file),/留档/);
});

test("quality changes are compared in the original order independently of visibility",async t=>{
  const structures=[{question:"颊尖？",camera:["局部",0,0,0,.25,-90,0]}];
  const {trial,run,read,put}=await setup(t,{structures,qualityReview:true});
  await run("pair",trial);
  for (const round of ["pair","cross"]) {
    const ballot=await read(round+"/blind/ballot.json");
    for (const side of ["A","B"]) {
      Object.assign(ballot[side],{ready:"unsure",goal:"见到眼尾",keep:"颊尖可见"});
      Object.assign(ballot[side].structures[0],{state:"seen",quality:side==="A"?"pass":"revise",evidence:"颊尖附近"});
    }
    await run("vote",await put("ballot.json",{...ballot,prefer:"unsure",evidence:"待查"}));
  }
  const {comparison}=await run("reveal");
  assert.deepEqual(comparison.structures[0].quality.afterSwap,["revise","pass"]);
  assert.equal(comparison.stable,false);
});
