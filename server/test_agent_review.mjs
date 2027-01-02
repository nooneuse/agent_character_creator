// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {mkdir, mkdtemp, realpath, rm, writeFile, readFile, symlink, readdir} from "node:fs/promises";
import {join} from "node:path";
import {tmpdir} from "node:os";
import {Output} from "../web/part_glb.mjs";
import {sha256} from "../web/part_fit.mjs";
import {agentReview} from "./agent_review.mjs";
import {digest} from "./hair_checkpoint.mjs";
import {runRounds} from "./review_rounds.mjs";
import {summary} from "../web/agent_review.js";

const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=", "base64");
const issue = {kind:"technical", confidence:"confirmed", evidence:"侧面", impact:"缺口"};
async function setup(t, task="expressions", method="independent", workspace=null, schema=1, readonly=false, expressionArt, rigArt) {
  const tmp = await realpath(await mkdtemp(join(tmpdir(),"review ")));
  t.after(()=>rm(tmp,{recursive:true, force:true}));
  const project = join(tmp,"demo"), owner = workspace ? join(project,".rework",workspace) : project;
  const root = workspace ? join(owner,"files") : owner;
  const work = workspace ? join(owner,"scratch") : join(root,"work");
  const files = {
    refs:["images/front.png"], candidates:["candidates/a.glb"], groups:["parts/a.glb","parts/groups.json"],
    hair_rebuild:["parts/hair.glb"], face_topology:["parts/head.glb"], reduction:["parts/a.glb"],
    proportion:["textures/body.glb"], rig:["exports/avatar_preview.vrm"], expressions:["exports/avatar_preview.vrm"],
    release:["exports/avatar.vrm","exports/avatar.blend","exports/bundle.zip"]
  }[task];
  if (((task==="rig" && schema>=2) || (task==="expressions" && expressionArt)) && !readonly && !workspace) files.push("work/character_vrm_ready.blend");
  const local = task === "expressions" && expressionArt === undefined;
  if (local) {
    readonly = true;
    expressionArt = {neutral:null,confirmed:{},missing:[],stale:[],manifest:null};
    await mkdir(project,{recursive:true});
    await writeFile(join(project,"project.json"),JSON.stringify({id:"demo",revision:1,assets:{}}));
  }
  const plan = {project:"demo", schema, task, method, workspace, readonly, expressionArt, rigArt, paths:workspace ? files : undefined};
  if (expressionArt) plan.revision = 1;
  const bytes = Buffer.from(JSON.stringify(plan)), key = await sha256(bytes);
  const dir = join(work,"agent-reviews",key);
  await mkdir(dir,{recursive:true});
  await writeFile(join(dir,"plan.json"),bytes);
  if (workspace && task==="rig") {
    const origin={files:{"exports/avatar_preview.vrm":rigArt?.source ?? "initial"}};
    await writeFile(join(owner,"task.json"),JSON.stringify({task:{origin,review:{key,rigArt}}}));
  }
  const out = new Output();
  out.doc.extensions = {VRMC_vrm:{specVersion:"1.0"}};
  for (const f of files) {
    await mkdir(join(root,f,".."),{recursive:true});
    const data = {png, blend:"BLENDER sample",zip:"PK\x03\x04archive",json:"{}"}[f.split(".").pop()];
    await writeFile(join(root,f),data || out.bytes());
  }
  const asset = join(root,files[0]);
  await writeFile(join(work,"1.png"),png);
  const run = (cmd,...args)=>agentReview([cmd,dir,...args]);
  let host;
  const input = async (cmd, data, comparison=host) => {
    const path = join(tmp,cmd+".txt");
    await writeFile(path,typeof data === "string" ? data : JSON.stringify(data));
    if (cmd !== "submit" || !comparison) return run(cmd,path);
    const hostPath = join(tmp,"host-submit.json");
    await writeFile(hostPath, JSON.stringify(comparison));
    return run(cmd,path,hostPath);
  };
  const self = (changes={}) => input("self", {files:files.map((path,i)=>({path,role:"asset"+i})),
    ...(local && {artComparison:{local:{path:"1.png",result:"match",check:"指定修补"}}}),
    coverage:"正面与侧面",criticalGaps:[],evidence:[{path:"1.png",conditions:"正面 原材质 帧 1"}],...changes});
  const form = async (first=false) => {
    const f = first ? await input("first","待查侧面") : await run("recheck");
    if (f.hostForm) {
      host = JSON.parse(await readFile(f.hostForm));
      for (const row of host.comparisons) {
        row.initial = {state:"checked",check:"左肘 F195 已复核"};
        row.baseline = {state:"checked",check:"原稿侧视 F195 对照"};
        row.protected = {state:"checked",check:"平举和半蹲同帧无退步"};
      }
    }
    return {...JSON.parse(await readFile(f.form)), coverage:"正面、侧面",[task==="expressions" ? "artComparison" : "styleComparison"]:"符合设定",criticalGaps:[]};
  };
  return {run,plan,self,asset,form,work,dir,out,input,host:()=>structuredClone(host)};
}

test("all delivery types use the actual files, self-check never signs independent clearance", async t=>{
  for (const task of ["refs","candidates","groups","hair_rebuild","face_topology","reduction","proportion","rig","expressions","release"]) {
    const {run,plan,self,asset} = await setup(t,task,"self",task==="hair_rebuild"?"a".repeat(32):null);
    await self();
    const report = await run("status");
    assert.equal(summary(plan,report),"自查完成");
    assert.equal(report.technicalClear,undefined);
    await assert.rejects(run("start"));
    await rm(asset);
    await assert.rejects(run("status"));
  }
});
test("hair group guidance follows the blind impression, including at recheck", async t=>{
  for (const task of ["hair_rebuild","groups"]) {
    const {run,self,input} = await setup(t,task);
    await self();
    const start = await run("start");
    assert.doesNotMatch(start.next + await readFile(join(start.blind,"brief.txt"),"utf8"),/hair-form|整组审视/);
    const first = await input("first","再看顶面");
    const form = JSON.parse(await readFile(first.form));
    await input("submit",{...form,coverage:"侧面",styleComparison:"待看顶面",criticalGaps:["顶面"]});
    for (const step of [first,await run("recheck")])
      assert.equal(step.next.includes("docs/hair-form.md"),task==="hair_rebuild");
  }
});

test("blind packet, evidence-only update, changed model and retest", async t=>{
  const {run,plan,self,asset,out,form,work,input} = await setup(t);
  await self();
  assert.match(summary(plan,await run("status")),/独立验收待完成/);
  const {blind} = await run("start");
  assert.deepEqual((await readdir(blind)).sort(),["1.png","brief.txt"]);
  assert.equal((await run("status")).state,"blind");
  const first = await form(true);
  assert.equal((await run("status")).state,"pending");
  const a = await input("submit",{...first,findings:[issue],criticalGaps:["缺后侧"]});
  assert.equal(a.open.length,2);
  assert.equal(a.technicalClear,false);
  await assert.rejects(input("submit",first));
  await writeFile(join(work,"1.png"), Buffer.concat([png,png]));
  await self();
  const next = await form();
  for (const f of next.followUp) Object.assign(f,{result:"fixed",check:"只增加角度"});
  await assert.rejects(input("submit",next),/未变化/);
  for (const f of next.followUp) f.result="open";
  await input("submit",next);
  const third = await form();
  for (const f of third.followUp) Object.assign(f,{result:"open",check:"仍在"});
  assert.equal((await input("submit",third)).reconsider.length,2);
  out.doc.nodes[0].name = "edited";
  await writeFile(asset,out.bytes());
  assert.equal((await run("status")).state,"stale");
  await self();
  const last = await form();
  for (const f of last.followUp) Object.assign(f,{result:f.impact==="关键项待验证"?"cleared":"fixed",check:"已补齐"});
  last.findings = [{...issue,kind:"style"}];
  await assert.rejects(input("submit",last),/不评审美/);
  last.findings = [];
  assert.equal((await input("submit",last)).technicalClear,true);
  assert.equal((await run("status")).advice.length,0);
});
test("reject swapped forms, foreign paths, links and invalid VRM", async t=>{
  const {run,work,self,asset,form,input} = await setup(t);
  await symlink(join(work,"1.png"),join(work,"link.png"));
  for (const path of ["link.png","../work/1.png",asset]) {
    await assert.rejects(self({evidence:[{path,conditions:"正面"}]}));
  }
  await self();
  await run("start");
  await form(true);
  const other = await setup(t);
  await other.self();
  await other.run("start");
  await assert.rejects(input("submit",await other.form(true)),/模板/);
  await writeFile(asset,new Output().bytes());
  await assert.rejects(run("status"),/VRM/);
});
test("a pending form cannot survive a change of deliverable", async t=>{
  const {run,self,asset,out,form,input} = await setup(t);
  await self();
  await run("start");
  const old = await form(true);
  out.doc.nodes[0].name = "updated";
  await writeFile(asset,out.bytes());
  await self();
  await assert.rejects(input("submit",old));
  const fresh = await form();
  await assert.rejects(input("submit",old));
  const result = await input("submit",fresh);
  assert.equal(result.history[0].interrupted,true);
  assert.equal(result.history[0].impression,"待查侧面");
});

test("explicit rig blockers survive a clean independent report and never enter the blind packet", async t=>{
  const {run, plan, self:submit, form, input, asset, out} = await setup(t,"rig","independent","b".repeat(32),2,
    false,undefined,{extraLimit:0});
  const self = fields=>submit({rigComparison:[{role:"asset0",notApplicable:"仅挂点物理"}],...fields});
  await assert.rejects(self(), /openP00/);
  const openP00 = ["左肘 F195 夹扁"];
  await self({openP00,criticalGaps:["缺背面"]});
  const {blind} = await run("start");
  assert.doesNotMatch(await readFile(join(blind,"brief.txt"),"utf8"),/左肘|F195|缺背面/);
  await self({openP00});
  assert.equal((await input("submit",await form(true))).technicalClear,false);
  const report = await run("status");
  assert.deepEqual(report.self.openP00,openP00);
  assert.equal(report.technicalClear,false);
  assert.match(summary(plan,report),/不合格.*1 项 P00/);
  out.doc.nodes[0].name = "repaired";
  await writeFile(asset,out.bytes());
  await assert.rejects(self(),/openP00/);
  await self({openP00:[],p00FollowUp:[{id:report.self.p00Items[0].id,result:"fixed",check:"回看左肘原机位和邻帧，外侧恢复承托"}]});
  assert.equal((await run("status")).state,"stale");
  assert.equal((await input("submit",await form())).technicalClear,true);
});

test("rig self-review keeps confirmed P00 separate from missing evidence and free text", async t=>{
  const {run,plan,self} = await setup(t,"rig","self");
  for (const openP00 of [null,"x",[false],["  "]]) await assert.rejects(self({openP00}),/openP00/);
  await self({openP00:["肩根塌陷"],criticalGaps:["缺回程"]});
  assert.match(summary(plan,await run("status")),/不合格/);
  await self({openP00:[],coverage:"补角度排除 P00，确认是遮挡",criticalGaps:["缺回程"]});
  assert.match(summary(plan,await run("status")),/待验证/);
  await self({openP00:[],coverage:"原先怀疑 P00，完整动作已复核"});
  const report = await run("status");
  assert.equal(summary(plan,report),"自查完成");
  assert.equal(report.technicalClear,undefined);
  const other = await setup(t);
  await assert.rejects(other.self({openP00:["肩根"]}),/openP00/);
});

test("rig reviewer gets regression guidance only after first impressions and keeps issue IDs", async t=>{
  const {run,self,input} = await setup(t,"rig","independent",null,2);
  await self({openP00:[]});
  const start = await run("start");
  const blind = await readFile(join(start.blind,"brief.txt"),"utf8");
  assert.match(blind,/先看完整造型/);
  assert.doesNotMatch(start.next + blind,/rig-first-pass|退步|P00|肩根/);
  const first = await input("first","平举时肩根变形");
  const report = JSON.parse(await readFile(first.form));
  const result = await input("submit",{...report,coverage:"平举正面",styleComparison:"符合设定",
    findings:[{...issue,evidence:"平举正面 F0",impact:"P00 肩根塌陷"}],criticalGaps:[]});
  assert.equal(result.technicalClear,false);
  const next = await run("recheck");
  for (const step of [first,next]) assert.match(step.next,/rig-first-pass.*同帧查退步.*保护动作/);
  assert.equal(JSON.parse(await readFile(next.form)).followUp[0].id,result.open[0].id);
});

test("formal rig checks cover the working pair and allow extra candidates, read-only accepts VRM alone", async t=>{
  const {run,plan,self,input,form,work,out} = await setup(t,"rig","independent",null,2);
  const vrm = {role:"preview",path:"exports/avatar_preview.vrm"};
  const scene = {role:"scene",path:"work/character_vrm_ready.blend"};
  const extra = {role:"trial",path:"work/compare.vrm"};
  await writeFile(join(work,"compare.vrm"),out.bytes());
  for (const files of [[vrm],[scene],[extra,scene]])
    await assert.rejects(self({openP00:[],files}),/正式绑骨/);
  await self({openP00:[],files:[vrm,scene,extra]});
  await run("start");
  assert.equal((await input("submit",await form(true))).technicalClear,true);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER edited");
  const stale = await run("status");
  assert.equal(stale.state,"stale");
  assert.doesNotMatch(summary(plan,stale),/通过/);
  const read = await setup(t,"rig","self",null,2,true);
  await read.self({openP00:[]});
  assert.equal((await read.run("status")).self.assets.length,1);
});

test("maker must account for each removed P00 and a clean earlier review cannot sign the new decision", async t=>{
  const {run,self,input,form,plan,work} = await setup(t,"rig","independent",null,2);
  const openP00 = ["左肩","左肘"];
  const {p00Items:[shoulder,elbow]} = await self({openP00});
  await run("start");
  await input("submit",await form(true));
  const cleared = {id:shoulder.id,result:"cleared",check:"背面同帧排除遮挡"};
  await assert.rejects(self({openP00:[]}),/p00FollowUp/);
  for (const p00FollowUp of [[cleared],[cleared,cleared],[cleared,{...cleared,id:elbow.id,check:" "}]])
    await assert.rejects(self({openP00:[],p00FollowUp}),/p00FollowUp/);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER edited");
  await assert.rejects(self({openP00:["左肘"],p00FollowUp:[{...cleared,result:"fixed"}]}),/VRM 未变化/);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER sample");
  const partial = await self({openP00:["左肘","右膝"],p00FollowUp:[cleared]});
  assert.deepEqual(partial.p00Items[0],elbow);
  assert.match(summary(plan,await run("status")),/不合格.*2 项/);
  const pending = await form();
  const p00FollowUp = partial.p00Items.map(({id})=>({id,result:"cleared",check:"补拍原帧反侧排除"}));
  await self({openP00:[],p00FollowUp});
  await assert.rejects(input("submit",pending),/recheck/);
  await self({openP00:[]});
  const report = await run("status");
  assert.equal(report.self.p00FollowUp.length,3);
  assert.equal(report.state,"stale");
  assert.match(summary(plan,report),/自查结论已更新/);
  assert.equal((await input("submit",await form())).technicalClear,true);
  await self({openP00:[]});
  assert.equal((await run("status")).technicalClear,true);
});

test("confirmed reviewer P00 is explicit, persists through recheck, and old versions stay distinct", async t=>{
  const {run,plan,self,input,form,asset,out,work} = await setup(t,"rig","independent",null,2);
  await self({openP00:[],criticalGaps:["缺回程"]});
  await run("start");
  const report = await form(true);
  const blocker = {...issue,p00:true};
  for (const change of [{kind:"style"},{confidence:"likely"},{p00:"true"}])
    await assert.rejects(input("submit",{...report,findings:[{...blocker,...change}]}),/p00/);
  const first = await input("submit",{...report,findings:[blocker]});
  assert.match(summary(plan,first),/不合格.*独审.*1 项 P00/);
  const next = await form();
  assert.equal(next.followUp[0].p00,true);
  assert.match(summary(plan,await run("status")),/不合格/);
  const item = next.followUp[0];
  Object.assign(item,{result:"open",check:"仍在",p00:false});
  await assert.rejects(input("submit",next),/原编号/);
  item.p00 = true;
  await input("submit",next);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER edited");
  await self({openP00:[]});
  const updated = await form();
  assert.doesNotMatch(summary(plan,await run("status")),/不合格/);
  Object.assign(updated.followUp[0],{result:"fixed",check:"只改场景"});
  await assert.rejects(input("submit",updated),/VRM 未变化/);
  out.doc.nodes[0].name = "new preview";
  await writeFile(asset,out.bytes());
  await self({openP00:["右肩"]});
  assert.match(summary(plan,await run("status")),/不合格.*自查.*1 项/);
  const last = await form();
  Object.assign(last.followUp[0],{result:"fixed",check:"回看同帧和邻帧"});
  const done = await input("submit",last);
  assert.equal(done.technicalClear,false);
  assert.doesNotMatch(summary(plan,done),/独审仍有/);
  const other = await setup(t);
  await other.self();
  await other.run("start");
  await assert.rejects(other.input("submit",{...await other.form(true),findings:[blocker]}),/p00/);
});

test("clearing a single maker P00 with the same VRM requires fresh independent verification", async t=>{
  const {run,self,input,form,plan} = await setup(t,"rig","independent",null,2);
  const {p00Items:[item]} = await self({openP00:["左肘 F195 夹扁"]});
  await run("start");
  assert.equal((await input("submit",await form(true))).technicalClear,false);
  await assert.rejects(self({openP00:[]}),/p00FollowUp/);
  await self({openP00:[],p00FollowUp:[{id:item.id,result:"cleared",check:"同帧灰模显示袖口遮挡"}]});
  const stale = await run("status");
  assert.equal(stale.state,"stale");
  assert.match(summary(plan,stale),/待复验/);
  assert.ok(!stale.technicalClear);
  const check = await run("recheck");
  assert.equal(check.p00FollowUp[0].id,item.id);
  const report = JSON.parse(await readFile(check.form));
  const done = await input("submit",{...report,coverage:"已复核袖口遮挡",styleComparison:"保留",criticalGaps:[]});
  assert.equal(done.technicalClear,true);
});

async function pair(t, method) {
  const ctx = await setup(t,"rig",method,null,3);
  const second = join(ctx.work,"B.vrm");
  ctx.out.doc.nodes[0].name = "candidate B";
  await writeFile(second,ctx.out.bytes());
  const files = [{role:"A",path:"exports/avatar_preview.vrm"},
    {role:"scene",path:"work/character_vrm_ready.blend"},{role:"B",path:"work/B.vrm"}];
  async function change(path) {
    ctx.out.doc.nodes[0].name = "edited";
    await writeFile(path,ctx.out.bytes());
  }
  return {...ctx, files, second, change};
}

test("multi-preview maker blockers follow their own VRM even with identical evidence", async t=>{
  const {self,files,asset,second,change} = await pair(t,"self");
  for (const role of [undefined,"scene","wrong"])
    await assert.rejects(self({files,openP00:[{role,evidence:"左肘"}]}),/role/);
  const openP00 = ["A","B"].map(role=>({role,evidence:"左肘"}));
  const {p00Items:[a,b]} = await self({files,openP00});
  const revised = {files,openP00:[openP00[0]],p00FollowUp:[{id:b.id,result:"fixed",check:"左肘同帧"}]};
  await change(asset);
  await assert.rejects(self(revised),/VRM 未变化/);
  await change(second);
  assert.deepEqual((await self(revised)).p00Items,[a]);
});

test("independent P00 on B requires B to change and survives an interrupted round", async t=>{
  const {self,files,asset,second,change,run,form,input} = await pair(t,"independent");
  await self({files,openP00:[]});
  await run("start");
  const first = await form(true);
  const problem = {...issue,p00:true};
  await assert.rejects(input("submit",{...first,findings:[problem]}),/role/);
  await input("submit",{...first,findings:[{...problem,role:"B"}]});
  await change(asset);
  await self({files,openP00:[]});
  const wrong = await form();
  Object.assign(wrong.followUp[0],{result:"fixed",check:"同帧核对",role:"A"});
  await assert.rejects(input("submit",wrong),/原编号/);
  wrong.followUp[0].role = "B";
  await assert.rejects(input("submit",wrong),/VRM 未变化/);
  await change(second);
  await self({files,openP00:[]});
  const correct = await form();
  Object.assign(correct.followUp[0],{result:"fixed",check:"B 稿侧面恢复"});
  assert.equal((await input("submit",correct)).technicalClear,true);
});

test("maker withdrawals enter the actual form, including pre-blind and interrupted checks", async t=>{
  const {run,self,form,input,out,asset} = await setup(t,"rig","independent",null,3);
  const {p00Items:[a,b]} = await self({openP00:["肩根","左肘"]});
  const clear = id => ({id,result:"cleared",check:"补拍确认遮挡"});
  await self({openP00:["左肘"],p00FollowUp:[clear(a.id)]});
  const {blind} = await run("start");
  assert.doesNotMatch(await readFile(join(blind,"brief.txt"),"utf8"),/肩根|左肘|遮挡/);
  const initial = await form(true);
  assert.equal(initial.followUp[0].id,a.id);
  await self({openP00:[],p00FollowUp:[clear(b.id)]});
  await assert.rejects(input("submit",initial),/recheck/);
  const f = await form();
  assert.deepEqual(f.followUp.map(i=>i.id),[a.id,b.id]);
  await assert.rejects(input("submit",{...f,coverage:"只看站立正面",followUp:[]}),/逐项/);
  for (const row of f.followUp) Object.assign(row,{result:"verified",check:"同帧反侧复核"});
  const elbow = f.followUp[1];
  elbow.check = " ";
  await assert.rejects(input("submit",f),/复验依据/);
  Object.assign(elbow,{result:"open",check:"仍夹扁"});
  const result = await input("submit",f);
  assert.equal(result.technicalClear,false);
  assert.equal(result.open[0].id,b.id);
  out.doc.nodes[0].name = "repair";
  await writeFile(asset,out.bytes());
  await self({openP00:[]});
  const next = await form();
  assert.deepEqual(next.followUp.map(i=>i.id),[b.id]);
  Object.assign(next.followUp[0],{result:"fixed",check:"侧面恢复"});
  assert.equal((await input("submit",next)).technicalClear,true);
  assert.deepEqual((await form()).followUp,[]);
});

test("fine rig cannot sign off on a standing shot alone, host blockers survive a clean verdict", async t=>{
  const {plan,run,self,input,form,host} = await setup(t,"rig","independent",null,3);
  await self({openP00:[]});
  await run("start");
  const report = {...await form(true),coverage:"只检查了站立正面"};
  await assert.rejects(input("submit",report,null),/主持人/);
  const h = host();
  for (const key of ["initial","baseline","protected"]) {
    const bad = host();
    delete bad.comparisons[0][key];
    await assert.rejects(input("submit",report,bad),/主持人/);
  }
  h.comparisons[0].baseline = {state:"unavailable",check:"缺少原图"};
  await assert.rejects(input("submit",report,h),/同帧基线/);
  h.comparisons[0].baseline.state = "missing";
  h.findings.push({...issue,p00:true,evidence:"前伸半蹲 F117 侧面"});
  const result = await input("submit",report,h);
  assert.equal(result.technicalClear,false);
  assert.match(summary(plan,result),/主持人仍有 1 项/);
  assert.equal(result.open.length,2);
  const next = await form();
  for (const row of next.followUp) Object.assign(row,{result:"cleared",check:"侧面补证排除遮挡"});
  await assert.rejects(input("submit",next,h),/同轮同版/);
  assert.equal((await input("submit",next)).technicalClear,true);
});

test("missing protection evidence alone blocks, read-only may lack history", async t=>{
  const {run,self,input,form,host} = await setup(t,"rig","independent",null,3,true);
  await self({openP00:[]});
  await run("start");
  const report = await form(true);
  const h = host(), row = h.comparisons[0];
  row.initial.state = row.baseline.state = row.protected.state = "unavailable";
  await assert.rejects(input("submit",report,h),/保护动作/);
  row.protected = {state:"missing",check:"没看半蹲"};
  const result = await input("submit",report,h);
  assert.equal(result.technicalClear,false);
  assert.equal(result.open.length,1);
  assert.match(result.open[0].evidence,/没看半蹲/);
});

test("returning to a maker's known bad VRM reopens it, before or after independent sign-off", async t=>{
  for (const completed of [false,true]) {
    const {self,files,second,change,run,form,input,plan} = await pair(t,"independent");
    const original = await readFile(second);
    const problem = {role:"B",evidence:"左肘夹扁"};
    const {p00Items:[b]} = await self({files,openP00:[problem]});
    await change(second);
    const fix = {id:b.id,result:"fixed",check:"回看左肘"};
    const repaired = await self({files,openP00:[],p00FollowUp:[fix]});
    await run("start");
    const review = await form(true);
    Object.assign(review.followUp[0],{result:"verified",check:"左肘恢复"});
    if (completed) assert.equal((await input("submit",review)).technicalClear,true);
    await writeFile(second,original);
    const restored = await self({files,openP00:[]});
    assert.deepEqual(restored.openP00,[problem]);
    assert.match(summary(plan,await run("status")),/不合格/);
    const next = await form();
    for (const item of next.followUp) Object.assign(item,{result:"verified",check:"错误沿用前稿"});
    if (!completed) await assert.rejects(input("submit",next),/回退/);
    else assert.equal((await input("submit",next)).technicalClear,false);
    assert.notEqual(repaired.p00FollowUp[0].fromSha,repaired.p00FollowUp[0].toSha);
    const cleared = {id:restored.p00Items[0].id,result:"cleared",check:"同帧反侧补证排除"};
    await self({files,openP00:[],p00FollowUp:[cleared]});
    assert.deepEqual((await self({files,openP00:[]})).openP00,[]);
  }
});

test("a resolved independent P00 returns for its exact original file and can be cleared by evidence", async t=>{
  const {self,files,second,change,run,form,input} = await pair(t,"independent");
  const original = await readFile(second);
  await self({files,openP00:[]});
  await run("start");
  const first = await input("submit",{...await form(true),findings:[{...issue,role:"B",p00:true}]});
  await change(second);
  await self({files,openP00:[]});
  const f = await form();
  Object.assign(f.followUp[0],{result:"fixed",check:"回看"});
  await input("submit",f);
  await writeFile(second,original);
  await self({files,openP00:[]});
  const next = await form();
  assert.equal(next.followUp[0]?.id,first.open[0].id);
  assert.match(summary({method:"independent"},await run("status")),/不合格.*回退版本/);
  Object.assign(next.followUp[0],{result:"fixed",check:"回退"});
  await assert.rejects(input("submit",next),/回退/);
  next.followUp[0].result="cleared";
  assert.equal((await input("submit",next)).technicalClear,true);
  assert.deepEqual((await form()).followUp,[]);
});

test("ordinary rig findings from either party follow B, group findings remain possible", async t=>{
  for (const fromHost of [true,false]) {
    const {self,files,asset,second,change,run,form,input,host} = await pair(t,"independent");
    await self({files,openP00:[]});
    await run("start");
    const f = await form(true), h = host();
    const target = fromHost ? h : f;
    target.findings = [{...issue,role:"scene"}];
    await assert.rejects(input("submit",f,h),/role/);
    target.findings = [{...issue,role:"B"}, {...issue,scope:"group"}];
    const a = await input("submit",f,h);
    assert.equal(a.open[0].role,"B");
    await change(asset);
    await self({files,openP00:[]});
    const wrong = await form();
    for (const row of wrong.followUp) Object.assign(row,{result:"fixed",check:"复核"});
    await assert.rejects(input("submit",wrong),/VRM 未变化/);
    wrong.followUp[0].result = "open";
    assert.equal((await input("submit",wrong)).open.length,1);
    await change(second);
    await self({files,openP00:[]});
    const next = await form();
    Object.assign(next.followUp[0],{result:"fixed",check:"B 稿复核"});
    assert.equal((await input("submit",next)).technicalClear,true);
  }
});

test("host comparison gaps keep one ID per role and column across repeated rounds", async t=>{
  const {self,files,run,form,input,host,asset,change} = await pair(t,"independent");
  await self({files,openP00:[]});
  await run("start");
  let ids;
  for (let i=0;i<3;i++) {
    const f = await form(!i), h = host();
    for (const row of h.comparisons) row.protected = {state:"missing",check:"第"+i+"次缺反侧"};
    h.comparisons[0].initial = {state:"missing",check:"缺初检"};
    for (const row of f.followUp) Object.assign(row,{result:"open",check:"仍缺"});
    if (i===1) {
      f.followUp[0].result="cleared";
      await assert.rejects(input("submit",f,h),/缺证/);
      f.followUp[0].result="open";
    }
    const result = await input("submit",f,h);
    ids ??= result.open.map(o=>o.id);
    assert.equal(ids.length,3);
    assert.deepEqual(result.open.map(o=>o.id),ids);
    assert.ok(result.open.every(o=>o.retries===i));
  }
  await change(asset);
  await self({files,openP00:[]});
  const f = await form();
  for (const row of f.followUp) Object.assign(row,{result:"cleared",check:"已补"});
  f.followUp[0].result="fixed";
  await assert.rejects(input("submit",f),/缺证/);
  f.followUp[0].result="cleared";
  assert.equal((await input("submit",f)).technicalClear,true);
});

test("known P00 follows exact B bytes into A, including after sign-off", async t=>{
  for (const source of ["maker","reviewer","host"]) {
    for (const afterFix of [false,true]) {
      const {run,form,self,input,files,second,asset,plan,host,change} = await pair(t,"independent");
      const bad = await readFile(second), good = await readFile(asset);
      assert.notDeepEqual(bad,good);
      const problem = {role:"B",evidence:"左肘 F195 夹扁"};
      const maker = source === "maker";
      const initial = await self({files,openP00:maker ? [problem] : []});
      await run("start");
      const f = await form(true), h = host();
      if (!maker) (source === "host" ? h : f).findings.push({...issue,...problem,p00:true});
      const first = await input("submit",f,h);
      assert.equal(first.technicalClear,false);
      const fix = maker ? [{id:initial.p00Items[0].id,result:"fixed",check:"B 稿已修复"}] : [];
      if (afterFix) {
        await change(second);
        await self({files,openP00:[],p00FollowUp:fix});
        const repaired = await form();
        Object.assign(repaired.followUp[0],{result:maker ? "verified" : "fixed",check:"B 侧面正常"});
        assert.equal((await input("submit",repaired)).technicalClear,true);
      }
      await writeFile(asset,bad);
      await writeFile(second,good);
      const moved = await self({files,openP00:[],p00FollowUp:afterFix ? [] : fix});
      assert.match(summary(plan,await run("status")),/不合格/);
      const next = await form();
      if (maker) {
        assert.deepEqual(moved.openP00,[{...problem,role:"A"}]);
        for (const row of next.followUp) Object.assign(row,{result:"verified",check:"B 同帧正常"});
        assert.equal((await input("submit",next)).technicalClear,false);
      } else {
        const rollback = next.followUp.find(row=>row.role==="A");
        assert.equal(rollback.rollback,true);
        for (const row of next.followUp) Object.assign(row,{result:"fixed",check:"B 同帧正常"});
        await assert.rejects(input("submit",next),/回退/);
        Object.assign(rollback,{result:"cleared",check:"A 反侧确认是遮挡"});
        assert.equal((await input("submit",next)).technicalClear,true);
        assert.deepEqual((await form()).followUp,[]);
      }
    }
  }
});

test("independent gaps stay scoped, keep one ID and require evidence even when another file changes", async t=>{
  const {run,form,self,input,files,asset,change} = await pair(t,"independent");
  await self({files,openP00:[]});
  await run("start");
  const f = await form(true), evidence = "缺肘部反侧 F195";
  for (const gap of [evidence,{role:"scene",evidence},{role:"B",scope:"group",evidence}]) {
    await assert.rejects(input("submit",{...f,criticalGaps:[gap]}),/role/);
  }
  const gaps = [{role:"B",evidence},{role:"A",evidence},{scope:"group",evidence}];
  const first = await input("submit",{...f,criticalGaps:[...gaps,gaps[0]]});
  assert.equal(first.technicalClear,false);
  assert.deepEqual(first.open.map(o=>o.role ?? o.scope),["B","A","group"]);
  const next = await form();
  next.criticalGaps = gaps;
  for (const row of next.followUp) Object.assign(row,{result:"open",check:"反侧仍缺"});
  next.followUp[0].result = "cleared";
  await assert.rejects(input("submit",next),/仍缺证/);
  next.followUp[0].result = "open";
  const again = await input("submit",next);
  assert.deepEqual(again.open.map(o=>o.id),first.open.map(o=>o.id));
  assert.ok(again.open.every(o=>o.retries===1));
  await change(asset);
  await self({files,openP00:[]});
  const last = await form();
  for (const row of last.followUp) Object.assign(row,{result:"cleared",check:"已补两稿 F195 反侧"});
  for (const row of last.followUp) {
    row.result = "fixed";
    await assert.rejects(input("submit",last),/缺证/);
    row.result = "cleared";
  }
  assert.equal((await input("submit",last)).technicalClear,true);
});

test("single rig reviewer can still report a gap as text and clear it on the same preview", async t=>{
  const {run,form,self,input} = await setup(t,"rig","independent",null,3);
  await self({openP00:[]});
  await run("start");
  const first = await input("submit",{...await form(true),criticalGaps:["缺反侧"]});
  assert.equal(first.open[0].role,"asset0");
  const next = await form();
  Object.assign(next.followUp[0],{result:"cleared",check:"已补反侧"});
  assert.equal((await input("submit",next)).technicalClear,true);
});

test("Studio keeps unchanged A blockers visible while B awaits review, without counting stale B", async t=>{
  for (const source of ["host","reviewer"]) {
    const {self,files,run,form,input,host,asset,second,change,plan} = await pair(t,"independent");
    await self({files,openP00:[]});
    await run("start");
    const f = await form(true), h = host();
    for (const role of ["A","B"]) (source==="host" ? h : f).findings.push({...issue,p00:true,role});
    assert.match(summary(plan,await input("submit",f,h)),/不合格.*2 项 P00/);
    await change(second);
    await self({files,openP00:[]});
    for (const state of ["stale","pending"]) {
      if (state==="pending") await form();
      const report = await run("status");
      assert.equal(report.state,state);
      assert.match(summary(plan,report),source==="host" ? /不合格.*主持人仍有 1 项 P00/ : /不合格.*独审仍有 1 项 P00/);
    }
    await change(asset);
    await self({files,openP00:[]});
    assert.doesNotMatch(summary(plan,await run("status")),/不合格|通过/);
  }
});

async function expressionFixture(t, readonly=false) {
  const sha = await sha256(png);
  const row = {sha256:sha,path:"work/expression_art/happy.png",notes:{direction:"闭眼张口大笑"}};
  const manifest = JSON.stringify({happy:row});
  const art = {manifest:await sha256(Buffer.from(manifest)),neutral:{path:"images/head_front.png",sha256:sha},
    confirmed:{happy:row},missing:[],stale:[]};
  const fixture = await setup(t,"expressions","independent",null,1,readonly,art);
  const {work,asset} = fixture;
  const register = (path, revision) => writeFile(join(work,"../project.json"),
    JSON.stringify({id:"demo",revision,assets:{head_front:{path}}}));
  await register(art.neutral.path,1);
  await mkdir(join(work,"expression_art"));
  await mkdir(join(work,"../images"));
  await writeFile(join(work,"../images/head_front.png"),png);
  await writeFile(join(work,"expression_art.json"),manifest);
  await writeFile(join(work,"expression_art/happy.png"),png);
  await writeFile(join(work,"pair.png"),png);
  const measurement = {inputs:{preset:"happy",sha256:await sha256(await readFile(asset))},
    aligned:true,pair_sha256:sha,target:row,neutral:art.neutral,bands:{eye:[{unverified:"occluded"}]}};
  const item = {path:"pair.png",measurements:"measurements.json",check:"睫毛和口型",result:"match"};
  return {...fixture,register,measurement,item,row};
}

test("expression fixes must change the affected preview", async t=>{
  const {self,work,measurement,item,run,form,input,asset,out} = await expressionFixture(t);
  const files = [{role:"preview",path:"exports/avatar_preview.vrm"},
    {role:"scene",path:"work/character_vrm_ready.blend"}];
  const scene = join(work,"character_vrm_ready.blend");
  const compare = async () => {
    measurement.inputs.sha256 = await sha256(await readFile(asset));
    await writeFile(join(work,item.measurements),JSON.stringify(measurement));
    await self({files,artComparison:{happy:{...item,manual:"查斜侧"}}});
  };
  await writeFile(scene,"BLENDER first");
  await compare();
  await run("start");
  await input("submit",{...await form(true),findings:[issue]});
  await writeFile(scene,"BLENDER only");
  await compare();
  const retry = async () => {
    const report = await form();
    Object.assign(report.followUp[0],{result:"fixed",check:"复看原机位"});
    return input("submit",report);
  };
  await assert.rejects(retry(),/预览 VRM 未变化/);
  out.doc.nodes[0].name = "fixed";
  await writeFile(asset,out.bytes());
  await compare();
  assert.equal((await retry()).technicalClear,true);
});

test("expression rechecks track the last submitted open preview, not the first or interrupted one", async t=>{
  const {self,work,measurement,item,run,form,input,asset,out} = await expressionFixture(t);
  const send = async name=>{
    out.doc.nodes[0].name = name;
    const bytes = out.bytes();
    await writeFile(asset,bytes);
    measurement.inputs.sha256 = await sha256(bytes);
    await writeFile(join(work,item.measurements),JSON.stringify(measurement));
    await self({artComparison:{happy:{...item,manual:"斜侧"}}});
    return measurement.inputs.sha256;
  };
  const first = await send("a");
  await run("start");
  await input("submit",{...await form(true),findings:[issue]});
  const second = await send("b");
  const b = await form();
  Object.assign(b.followUp[0],{result:"open",check:"第二版仍在"});
  const record = await input("submit",b);
  assert.equal(record.history[0].open[0].previewSha,first);
  assert.equal(record.open[0].previewSha,second);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER only");
  await send("b");
  const bad = await form();
  Object.assign(bad.followUp[0],{result:"fixed",check:"仅场景变了"});
  await assert.rejects(input("submit",bad),/预览 VRM 未变化/);
  await send("c");
  await form(); // No verdict for this submission.
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER updated");
  await send("c");
  const good = await form();
  Object.assign(good.followUp[0],{result:"fixed",check:"第三版复验"});
  assert.equal((await input("submit",good)).technicalClear,true);
});

test("multi-model expression findings require an explicit reviewed role and never target references", async t=>{
  for (const readonly of [false,true]) {
    const {self,work,measurement,item,run,form,input,asset,out} = await expressionFixture(t,readonly);
    const files = [{role:"delivery",path:"exports/avatar_preview.vrm"},
      {role:"trial",path:"work/trial.vrm"},{role:"base",path:"work/base.vrm",referenceOnly:true}];
    if (!readonly) files.push({role:"scene",path:"work/character_vrm_ready.blend"});
    for (const key of ["trial","base"]) {
      out.doc.nodes[0].name = key;
      await writeFile(join(work,key+".vrm"),out.bytes());
    }
    const compare = async () => {
      measurement.inputs.sha256 = await sha256(await readFile(asset));
      await writeFile(join(work,item.measurements),JSON.stringify(measurement));
      return self({files,artComparison:{happy:{...item,role:"delivery",manual:"原图"}}});
    };
    if (!readonly) {
      files[0].referenceOnly=true;
      await assert.rejects(compare(),/referenceOnly/);
      delete files[0].referenceOnly;
    }
    await compare();
    files[1].referenceOnly=true;
    await assert.rejects(compare(),/原交付清单/);
    delete files[1].referenceOnly;
    await run("start");
    const first = await form(true);
    await assert.rejects(input("submit",{...first,findings:[
      {...issue,kind:"art",preset:"happy",role:"trial"}]}),/送验稿件不符/);
    const submit = role=>input("submit",{...first,findings:[{...issue,role}]});
    for (const role of [undefined,"base","unknown"]) await assert.rejects(submit(role),/role/);
    assert.equal((await submit("trial")).open[0].role,"trial");
    out.doc.nodes[0].name = "changed";
    await writeFile(asset,out.bytes());
    await compare();
    const report = await form();
    Object.assign(report.followUp[0],{result:"fixed",check:"只改交付稿"});
    await assert.rejects(input("submit",report),/预览 VRM 未变化/);
    Object.assign(report.followUp[0],{result:"cleared",check:"原试稿另取斜侧，排除误报"});
    assert.equal((await input("submit",report)).technicalClear,true);
  }
});

test("plans without expression art cannot issue a current verdict", async t=>{
  const {run,self} = await setup(t,"expressions","independent",null,1,false,null);
  assert.equal((await run("status")).technicalClear,false);
  await assert.rejects(self(),/刷新任务包/);
});

test("expression status follows the registered head even when the previous PNG remains", async t=>{
  const {run,work,input,self,form,register,measurement,item} = await expressionFixture(t);
  await writeFile(join(work,item.measurements),JSON.stringify(measurement));
  await self({artComparison:{happy:{...item,manual:"原图核对眼尾"}}});
  await run("start");
  await input("submit",await form(true));
  await register("images/head_front.png",2);
  assert.equal((await run("status")).technicalClear,true);
  await writeFile(join(work,"../images/head_front.jpg"),Buffer.from([255,216,255,0]));
  await register("images/head_front.jpg",3);
  assert.deepEqual(await run("status"),{state:"stale",technicalClear:false,changedTargets:true});
  await assert.rejects(run("recheck"),/有变/);
});

test("expression measurements must refer to the delivery preview or the specified read-only role", async t=>{
  for (const readonly of [false,true]) {
    const {self,work,item,measurement,out} = await expressionFixture(t,readonly);
    const files = [{role:"old",path:"work/old.vrm"},{role:"new",path:"exports/avatar_preview.vrm"}];
    if (!readonly) files.push({role:"scene",path:"work/character_vrm_ready.blend"});
    out.doc.nodes[0].name = "old";
    const old = out.bytes();
    await writeFile(join(work,"old.vrm"),old);
    const older = {...measurement,inputs:{...measurement.inputs,sha256:await sha256(old)}};
    await writeFile(join(work,item.measurements),JSON.stringify(older));
    const submit = (role, list=files) => self({files:list,artComparison:{happy:{...item,role,manual:"原图"}}});
    await assert.rejects(submit("new"),/同版/);
    if (readonly) {
      await assert.rejects(submit(),/role/);
      assert.equal((await submit("old")).artComparison.happy.role,"old");
    } else {
      await assert.rejects(submit("old"),/avatar_preview/);
      await assert.rejects(submit("old",files.slice(0,1)),/avatar_preview/);
      await writeFile(join(work,item.measurements),JSON.stringify(measurement));
      assert.equal((await submit("new")).artComparison.happy.role,"new");
    }
  }
});

test("a role switch invalidates both an approved expression and a pending report without changing the VRMs", async t=>{
  const {run,self,work,form,input,item,measurement,out} = await expressionFixture(t,true);
  const files = [{role:"A",path:"work/other.vrm"},{role:"B",path:"exports/avatar_preview.vrm"}];
  out.doc.nodes[0].name = "other";
  const other = out.bytes();
  await writeFile(join(work,"other.vrm"),other);
  const compare = async (role, manual="眼尾") => {
    const measurements = role+".json";
    const sha = role === "A" ? await sha256(other) : measurement.inputs.sha256;
    await writeFile(join(work,measurements),JSON.stringify({...measurement,inputs:{preset:"happy",sha256:sha}}));
    return self({files,artComparison:{happy:{...item,role,measurements,manual}}});
  };
  const initial = await compare("A");
  await run("start");
  await input("submit",await form(true));
  assert.equal((await compare("A","补充原图说明")).version,initial.version);
  assert.equal((await run("status")).technicalClear,true);
  assert.notEqual((await compare("B")).version,initial.version);
  const stale = await run("status");
  assert.equal(stale.state,"stale");
  assert.equal(stale.technicalClear,false);
  assert.deepEqual(stale.history[0].expressionRoles,{happy:"A"});
  const pending = await form();
  await compare("A");
  await assert.rejects(input("submit",pending),/已变化/);
  assert.equal((await run("status")).state,"stale");
  const reopened = await form();
  await input("submit",{...reopened,findings:[{...issue,role:"A"}]});
  await compare("B");
  const retry = await run("recheck");
  assert.deepEqual(retry.expressionRoles,{happy:"B"});
  const report = JSON.parse(await readFile(retry.form));
  Object.assign(report,{coverage:"正侧",artComparison:"B 的大笑",criticalGaps:[]});
  Object.assign(report.followUp[0],{result:"fixed",check:"换到 B"});
  await assert.rejects(input("submit",report),/未变化/);
  Object.assign(report.followUp[0],{result:"cleared",check:"复核 B 斜侧无缺口"});
  assert.equal((await input("submit",report)).technicalClear,true);
  assert.deepEqual((await run("status")).history.at(-1).expressionRoles,{happy:"B"});
});

test("production expression review pins both the scene and the preview", async t=>{
  const {work,run,self,item,measurement} = await expressionFixture(t);
  const artComparison = {happy:{...item,manual:"核对原图"}};
  await writeFile(join(work,item.measurements),JSON.stringify(measurement));
  await assert.rejects(self({files:[{role:"draft",path:"exports/avatar_preview.vrm"}],artComparison}),/blend/);
  await self({artComparison});
  assert.equal((await run("status")).state,"self");
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER changed");
  assert.equal((await run("status")).state,"stale");
});

test("readonly expression gaps can identify a model or the group", async t=>{
  const {run,self,work,form,input,item,measurement,out} = await expressionFixture(t,true);
  const files = [{role:"A",path:"work/other.vrm"},{role:"B",path:"exports/avatar_preview.vrm"}];
  await writeFile(join(work,"other.vrm"),out.bytes());
  await writeFile(join(work,item.measurements),JSON.stringify(measurement));
  await self({files,artComparison:{happy:{...item,role:"B",manual:"原图"}}});
  await run("start");
  const report = await input("submit",{...await form(true),criticalGaps:["侧面",{role:"B",evidence:"眼角"}]});
  assert.equal(report.technicalClear,false);
  assert.equal(report.open[0].scope,"group");
  assert.equal(report.open[1].role,"B");
});

test("a pre-binding expression record using a baseline VRM needs a fresh self check", async t=>{
  const {self,run,dir,work,item,measurement,out,input,form} = await expressionFixture(t);
  out.doc.nodes[0].name = "baseline";
  const old = out.bytes();
  await writeFile(join(work,"old.vrm"),old);
  const files = [{role:"old",path:"work/old.vrm"},{role:"preview",path:"exports/avatar_preview.vrm"},{role:"scene",path:"work/character_vrm_ready.blend"}];
  const path = join(work,item.measurements);
  await writeFile(path,JSON.stringify(measurement));
  await self({files,artComparison:{happy:{...item,manual:"原图"}}});
  // Recreate a sealed record from the previous format, with no per-preset role.
  const recordPath = join(dir,"self-1/record.json");
  const {record} = JSON.parse(await readFile(recordPath));
  record.version = record.assetVersion;
  delete record.assetVersion;
  delete record.artComparison.happy.role;
  const seal = async () => writeFile(recordPath,JSON.stringify({record,sha:await digest(record)}));
  await seal();
  assert.equal((await run("status")).state,"self");
  measurement.inputs.sha256 = await sha256(old);
  await writeFile(path,JSON.stringify(measurement));
  record.artComparison.happy.measurements.sha = await sha256(await readFile(path));
  await seal();
  assert.equal((await run("status")).changedProof,true);
  await assert.rejects(run("start"),/重新自查/);

  // Pre-binding rounds signed only the file list. Replaying the old verdict
  // must remain impossible even after the maker corrects the measurement.
  const legacy = (cmd,opts={})=>runRounds(cmd,join(dir,"review"),{
    key:"version", expression:true, binding:record.binding, fingerprint:async()=>record.version,...opts});
  await legacy("start",{views:[join(work,"1.png")],subject:"表情"});
  const impression = join(work,"first.txt");
  await writeFile(impression,"首看");
  const oldRound = await legacy("first",{impression});
  const report = JSON.parse(await readFile(oldRound.form));
  const answer = join(work,"answer.json");
  await writeFile(answer,JSON.stringify({...report,coverage:"全脸",artComparison:"原稿",criticalGaps:[]}));
  assert.equal((await legacy("submit",{report:answer})).technicalClear,true);
  measurement.inputs.sha256 = record.assets[1].sha;
  await writeFile(path,JSON.stringify(measurement));
  await self({files,artComparison:{happy:{...item,manual:"正式预览"}}});
  const status = await run("status");
  assert.equal(status.state,"stale");
  assert.equal(status.technicalClear,false);
  assert.equal((await input("submit",await form())).technicalClear,true);
});

test("expression art stays outside blind review and changed targets or evidence invalidate the review", async t=>{
  const {run,work,input,self,measurement,item,row} = await expressionFixture(t);
  const submitSelf = () => self({artComparison:{happy:item}});
  await assert.rejects(self(),/artComparison/);
  await writeFile(join(work,item.measurements),JSON.stringify({...measurement,pair_sha256:"bad"}));
  await assert.rejects(submitSelf(),/同版/);
  await writeFile(join(work,item.measurements),JSON.stringify({...measurement,target:{...row,notes:{}}}));
  await assert.rejects(submitSelf(),/同版/);
  await writeFile(join(work,item.measurements),JSON.stringify({...measurement,bands:{}}));
  await assert.rejects(submitSelf(),/采样列/);
  await writeFile(join(work,item.measurements),JSON.stringify(measurement));
  await assert.rejects(submitSelf(),/未测列/);
  item.manual = "完整图复看眼尾";
  await submitSelf();
  const initial = await run("start");
  assert.equal(initial.targets,undefined);
  assert.match(await readFile(join(initial.blind,"brief.txt"),"utf8"),/全脸原貌、过渡和峰值/);
  assert.doesNotMatch(await readFile(join(initial.blind,"brief.txt"),"utf8"),/闭眼张口|happy.png/);
  const first = await input("first","复核眼尾");
  assert.equal(first.targets.happy.notes.direction,"闭眼张口大笑");
  const form = JSON.parse(await readFile(first.form));
  assert.ok("artComparison" in form && !("styleComparison" in form));
  const report = {...form,coverage:"斜侧与联动",artComparison:"原图笑口上缘偏差",criticalGaps:[],findings:[issue]};
  assert.equal((await input("submit",report)).technicalClear,false);
  await writeFile(join(work,item.measurements),"{}");
  assert.equal((await run("status")).changedProof,true);
  await writeFile(join(work,"expression_art.json"),"{}");
  assert.equal((await run("status")).changedTargets,true);
  await assert.rejects(run("recheck"),/有变/);
});
test("expression defaults are checked before a player resets the right eye", async t=>{
  const {run,self,asset} = await setup(t);
  const out = new Output();
  const names = ["blink","blinkRight","happy","sad","angry","relaxed","lookLeft","lookRight","lookUp","lookDown","surprised"];
  const zeros = names.map(()=>0);
  const mesh = {primitives:[{targets:names.map(()=>({}))}], extras:{targetNames:names}, weights:names.map(()=>1)};
  Object.assign(out.doc,{
    extensions:{VRMC_vrm:{specVersion:"1.0"}}, meshes:[mesh],
    nodes:[{name:"head__Sclera_R",mesh:0},{name:"left",mesh:0,weights:zeros}], scenes:[{nodes:[0,1]}]
  });
  await writeFile(asset,out.bytes());
  const report = await self();
  const {active} = report.initialMorphs[0];
  assert.deepEqual(active.map(row=>row.name),["head__Sclera_R"]);
  assert.deepEqual(active[0].keys.map(k=>k.name),names);
  assert.deepEqual((await run("status")).self.initialMorphs,report.initialMorphs);
  mesh.weights = zeros;
  await writeFile(asset,out.bytes());
  assert.equal((await run("status")).state,"stale");
  assert.deepEqual((await self()).initialMorphs[0].active,[]);
  out.doc.nodes[0].weights = [...zeros.slice(0,-1),.3];
  await writeFile(asset,out.bytes());
  const [row] = (await self()).initialMorphs[0].active;
  assert.equal(row.source,"node");
  assert.deepEqual(row.keys,[{index:10,name:"surprised",value:.3}]);
  out.doc.nodes[0].weights = [1];
  await writeFile(asset,out.bytes());
  await assert.rejects(self(),/默认权重/);
});

test("landmark drift requires both original frames and a same-version manual check", async t=>{
  const {self,work,measurement,item,run,input,form} = await expressionFixture(t);
  const happy = {...item,frames:["1.png","pair.png"]};
  const send = () => self({artComparison:{happy}});
  const sha = measurement.pair_sha256;
  const write = hashes => writeFile(join(work,item.measurements),
    JSON.stringify({...measurement,aligned:false,frame_sha256:hashes}));
  await write([sha,sha]);
  await assert.rejects(send(),/定位不可靠/);
  happy.manual = "复看未标记满幅及中性原帧，鼻尖高光偏移，眼线和嘴角对照原图。";
  await write([sha,"wrong"]);
  await assert.rejects(send(),/同版/);
  await write([sha,sha]);
  await send();
  await run("start");
  const report = await input("submit",await form(true));
  assert.equal(report.technicalClear,true);
  assert.equal(report.expressionReview.targets.happy.evidence,"manual");
  assert.equal(report.expressionReview.targets.happy.sampling,"unaligned");
  await writeFile(join(work,"1.png"),"changed");
  assert.equal((await run("status")).changedProof,true);
});

test("expression differences stay distinct from structural findings and missing evidence", async t=>{
  const {self,run,input,form,plan} = await expressionFixture(t);
  const happy = {result:"different",path:"1.png",check:"眼线较细"};
  const send = details=>self({artComparison:{happy},...details});
  assert.equal((await send()).expressionReview.pending,true);
  await run("start");
  const first = await form(true);
  await assert.rejects(input("submit",{...first,findings:[{...issue,kind:"art",preset:"blink"}]}),/preset/);
  const a = await input("submit",first);
  assert.deepEqual(a.self.criticalGaps,[]);
  assert.deepEqual(a.expressionReview.gaps,[]);
  assert.equal(a.expressionReview.structure,"noIssuesReported");
  assert.equal(a.expressionReview.delivery,"difference");
  assert.equal(a.technicalClear,false);
  assert.match(summary(plan,a),/照图有差异/);
  assert.doesNotMatch(summary(plan,a),/待验证|0 项|通过/);
  happy.result = "unverified";
  await send();
  const b = await run("status");
  assert.equal(b.expressionReview.delivery,"needsEvidence");
  assert.equal(b.expressionReview.targets.happy.evidence,"insufficient");
  assert.equal(b.technicalClear,false);
  await send({structureIssues:["口周断裂"]});
  assert.equal((await run("status")).expressionReview.structure,"issues");
});

test("reviewer art findings keep preset and role through recheck", async t=>{
  const {self,run,input,form} = await setup(t);
  await self();
  await run("start");
  const first = await input("submit",{...await form(true),findings:[{...issue,kind:"art",preset:"local"}]});
  assert.equal(first.technicalClear,false);
  assert.deepEqual(first.expressionReview.targets.local.differences,["1.1"]);
  assert.deepEqual(first.expressionReview.issues,[]);
  const again = await form();
  assert.equal(again.followUp[0].preset,"local");
  Object.assign(again.followUp[0],{result:"open",check:"仍有偏差"});
  const next = await input("submit",{...again,findings:[issue],criticalGaps:["待查侧面"]});
  assert.deepEqual(next.expressionReview.issues,["2.1"]);
  assert.deepEqual(next.expressionReview.gaps,["2.2"]);
  assert.deepEqual(next.expressionReview.artIssues,[{id:"1.1",preset:"local",role:"asset0"}]);
});

test("maker structure findings survive resubmission and require an evidenced disposition", async t=>{
  const {plan,run,self,input,form,work,measurement,item,asset,out} = await expressionFixture(t);
  const send = async extra=>{
    measurement.inputs.sha256 = await sha256(await readFile(asset));
    await writeFile(join(work,item.measurements),JSON.stringify(measurement));
    return self({artComparison:{happy:{...item,manual:"同机位复核"}},...extra});
  };
  const problem = "满幅笑嘴角断层";
  await send({structureIssues:[problem]});
  await run("start");
  const first = await input("submit",await form(true));
  assert.equal(first.technicalClear,false);
  await send({});
  const pending = await run("status");
  assert.deepEqual(pending.expressionReview.issues,[problem]);
  assert.equal(pending.technicalClear,false);
  assert.match(summary(plan,pending),/结构或联动待处理/);
  await assert.rejects(send({structureIssues:[]}),/structureFollowUp/);
  const close = (result,check,issue=problem)=>send({structureIssues:[],structureFollowUp:[{issue,result,check}]});
  await assert.rejects(close("cleared"," "),/复验依据/);
  await assert.rejects(close("cleared","斜侧复看","另一项"),/structureFollowUp/);
  await writeFile(join(work,"character_vrm_ready.blend"),"BLENDER changed");
  await assert.rejects(close("fixed","只改场景"),/预览 VRM 未变化/);
  out.doc.nodes[0].name = "fixed";
  await writeFile(asset,out.bytes());
  await close("fixed","已导出并重看两侧嘴角");
  assert.equal((await run("status")).state,"stale");
  assert.equal((await input("submit",await form())).technicalClear,true);
  await send({structureIssues:[problem]});
  await close("cleared","分层复核，疑似断口是发丝遮挡");
  await send({});
  const changed = await run("status");
  assert.equal(changed.state,"stale");
  assert.equal(changed.technicalClear,false);
  const final = await input("submit",await form());
  assert.equal(final.technicalClear,true);
  assert.equal(final.self.structureFollowUp.at(-1).result,"cleared");
});

test("pending expression review retains open findings without attributing old defects to a new export", async t=>{
  const {plan,run,self,input,form,asset,out} = await setup(t);
  await self();
  await run("start");
  await input("submit",{...await form(true),criticalGaps:["待查反侧"],
    findings:[issue,{...issue,kind:"art",preset:"local"}]});
  await form();
  const same = await run("status");
  assert.equal(same.state,"pending");
  assert.deepEqual(same.expressionReview.issues,["1.1"]);
  assert.deepEqual(same.expressionReview.targets.local.differences,["1.2"]);
  assert.deepEqual(same.expressionReview.gaps,["1.3"]);
  assert.match(summary(plan,same),/结构.*照图.*待验证.*待提交/);
  out.doc.nodes[0].name = "changed";
  await writeFile(asset,out.bytes());
  await self();
  const retry = await form();
  const changed = await run("status");
  assert.deepEqual(changed.expressionReview.issues,[]);
  assert.deepEqual(changed.expressionReview.previousOpen,["1.1","1.2","1.3"]);
  assert.match(summary(plan,changed),/上版.*3 项.*待复核/);
  for (const f of retry.followUp) Object.assign(f,{result:"cleared",check:"分层复验排除"});
  const done = await input("submit",retry);
  assert.deepEqual(done.expressionReview.previousOpen,[]);
  assert.equal(done.technicalClear,true);
});

test("explicit original frames stay bound for different and unverified expressions", async t=>{
  for (const result of ["different","unverified"]) {
    const {self,work,measurement,item,run,input,form} = await expressionFixture(t);
    const full = Buffer.concat([png,Buffer.from("full")]);
    await writeFile(join(work,"full.png"),full);
    await writeFile(join(work,item.measurements),JSON.stringify({...measurement,aligned:false,
      frame_sha256:[await sha256(full),await sha256(png)]}));
    const send = frames=>self({artComparison:{happy:{...item,result,manual:"核对原帧",frames}}});
    await assert.rejects(send(["1.png","full.png"]),/同版/);
    const saved = await send(["full.png","1.png"]);
    assert.equal(saved.artComparison.happy.frames.length,2);
    await run("start");
    assert.equal((await input("submit",await form(true))).technicalClear,false);
    await writeFile(join(work,"full.png"),png);
    assert.equal((await run("status")).changedProof,true);
  }
});

test("rig references pin the delivered preview and stay outside blind impressions",async t=>{
  const {plan,reserve,record,inspect}=await import("./rig_art.mjs");
  const source=await sha256(Buffer.from("accepted"));
  const {self,work,run,asset,input}=await setup(t,"rig","independent","abc",3,false,undefined,{extraLimit:0,source});
  const src=join(work,"src"), out=join(work,"out");
  await mkdir(src); await mkdir(out);
  const config={only:["hand"]}, shot=plan(config).shots[0];
  const lock={world:Array(16).fill(1),projection:Array(16).fill(2)};
  const images={color:await sha256(png),native:await sha256(png)};
  const before=Buffer.concat([png,Buffer.from("old")]);
  const base={schema:1,model:source,config,rows:[{shot,images:{...images,native:await sha256(before)},lock,guide:null}]};
  const data={...base,source:base.model,model:await sha256(await readFile(asset))};
  await writeFile(join(src,"source.json"),JSON.stringify(base));
  for(const dir of [src,out]) for(const name of ["color","native"])
    await writeFile(join(dir,"hand-"+name+".png"),png);
  await writeFile(join(src,"hand-native.png"),before);
  const compare=Buffer.concat([png,png]);
  await writeFile(join(out,"hand-compare.png"),compare);
  const target=join(work,"goal.png");
  await writeFile(target,Buffer.concat([png,png,png]));
  await reserve(src,"hand");
  const receipt=await record(src,"hand",target);
  data.sourceId=(await inspect(src)).id;
  data.rows=[{shot,lock,guide:null,target:receipt.target,images:{...images,compare:await sha256(compare)}}];
  const path=join(out,"comparison.json");
  const rigComparison=[{role:"asset0",source:"src",comparison:"out",checks:{hand:{result:"different",check:"掌缘保留"}}}];
  await writeFile(path,JSON.stringify({...data,model:"wrong"}));
  await assert.rejects(self({openP00:[],rigComparison}),/rigComparison/);
  await writeFile(path,JSON.stringify(data));
  await assert.rejects(self({openP00:[],rigComparison,evidence:[{path:"goal.png",conditions:"误用参照"}]}),/首看/);
  await writeFile(join(work,"copy.png"),before);
  await assert.rejects(self({openP00:[],rigComparison,evidence:[{path:"copy.png",conditions:"误用修前"}]}),/首看/);
  // A coherent pair from another model must still fail, even when the delivered VRM matches.
  const {self:foreign,work:other}=await setup(t,"rig","self","abc",3,false,undefined,
    {extraLimit:2,source:await sha256(Buffer.from("other"))});
  const {cp}=await import("node:fs/promises");
  for(const d of ["src","out"]) await cp(join(work,d),join(other,d),{recursive:true});
  await assert.rejects(foreign({openP00:[],rigComparison}),/rigComparison/);
  await self({openP00:[],rigComparison});
  const start=await run("start");
  assert.doesNotMatch(JSON.stringify(start),/rigComparisons|hand-compare|掌缘/);
  const first=await input("first","先看全身");
  assert.equal(first.rigComparisons[0].comparison,"out");
  assert.doesNotMatch(JSON.stringify(first),/掌缘/);
  await writeFile(join(src,"hand-target.png"),png);
  assert.equal((await run("status")).state,"stale");
  await assert.rejects(run("recheck"),/证据/);
});

test("missing rig art is explicit and only scoped work may skip non-body repairs",async t=>{
  const full=await setup(t,"rig","self",null,3,false,undefined,{extraLimit:0});
  await assert.rejects(full.self({openP00:[]}),/rigComparison/);
  const skip={openP00:[],rigComparison:[{role:"asset0",notApplicable:"仅弹簧"}]};
  await assert.rejects(full.self(skip));
  const gap=await full.self({openP00:[],rigComparison:[{role:"asset0",unavailable:"宿主无生图"}]});
  assert.deepEqual(gap.criticalGaps,["asset0 · 宿主无生图"]);
  const local=await setup(t,"rig","self","abc",3,false,undefined,{extraLimit:0});
  assert.deepEqual((await local.self(skip)).criticalGaps,[]);
});

test("superseded rig reviews cannot start, submit or self-check in a current workspace",async t=>{
  const {work,run,self}=await setup(t,"rig","independent","abc",3,false,undefined,{extraLimit:2});
  await self({openP00:[],rigComparison:[{role:"asset0",unavailable:"临时缺证"}]});
  const path=join(work,"..","task.json");
  const record=JSON.parse(await readFile(path));
  record.task.review.key="new";
  await writeFile(path,JSON.stringify(record));
  assert.equal((await run("status")).state,"stale");
  for(const cmd of ["self","start","submit","recheck","first"])
    await assert.rejects(run(cmd,...(["self","submit","first"].includes(cmd)?["unused"]:[])),/刷新任务包/);
});
