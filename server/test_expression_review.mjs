// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {mkdtemp, readFile, readdir, rm, writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {Output} from "../web/part_glb.mjs";
import {runRounds} from "./review_rounds.mjs";
import {sha256} from "../web/part_fit.mjs";

async function review([cmd, dir, input, ...args]) {
  return runRounds(cmd, dir, {key:"vrm", fingerprint:async()=>sha256(await readFile(input)),
    expression:true, subject:"这份角色表情与眼神", guide:"expression-review",
    views:args, impression:input, report:args[0]});
}

const finding = (kind, confidence) => ({kind, confidence, evidence: "半眨，左转 30°，见图 2", impact: "眼尾断开"});
const read = async path => JSON.parse(await readFile(path, "utf8"));

async function setup(t) {
  const tmp = await mkdtemp(join(tmpdir(), "expression check "));
  t.after(() => rm(tmp, {recursive:true, force:true}));
  const dir = join(tmp, "sample");
  const run = (cmd,...args) => review([cmd,dir,...args]);
  const put = async (name,data) => {
    const path = join(tmp,name);
    await writeFile(path,data);
    return path;
  };
  const out = new Output();
  out.doc.extensions = {VRMC_vrm: {specVersion:"1.0"}};
  const model = await put("before.vrm",out.bytes());
  out.doc.nodes[0].name = "second";
  const next = await put("after.vrm",out.bytes());
  const image = await put("eyelid-fix.png",Buffer.from("89504e470d0a1a0a", "hex"));
  const first = await put("impression.md","想看侧面。\n");
  const {blind} = await run("start",model,image);
  const form = async (vrm) => {
    const request = vrm ? await run("recheck",vrm) : await run("first",first);
    return {...await read(request.form),coverage:"整脸与斜侧，见 1.png",artComparison:"造型遵从设定",criticalGaps:[]};
  };
  const submit = async (report,vrm=model) => run("submit",vrm,await put("filled.json",JSON.stringify(report)));
  return {dir,blind,run,model,next,first,form,submit};
}

test("the first look omits paths and verdicts, preserves the impression and detects changed inputs", async t => {
  const {dir,blind,run,model,next,first,form,submit} = await setup(t);
  assert.deepEqual((await readdir(blind)).sort(), ["1.png","brief.txt"]);
  assert.doesNotMatch(await readFile(join(blind,"brief.txt"),"utf8"), /eyelid|before|修复|眼尾/);
  await assert.rejects(run("submit",model,first),/第一印象/);
  const report = await form();
  await writeFile(first,"edited");
  assert.equal((await read(join(dir,"round-1/record.json"))).record.impression, "想看侧面。\n");
  await assert.rejects(form(),/已有/);
  await assert.rejects(submit(report,next),/VRM 已变化/);
  await writeFile(join(blind,"1.png"),"edited");
  await assert.rejects(submit(report),/首看图/);
});

test("extra context in the blind packet requires a fresh first look", async t => {
  const {blind,form} = await setup(t);
  await writeFile(join(blind,"history.md"),"previous review");
  await assert.rejects(form(),/首看材料/);
});

test("expression reviewers report fidelity instead of personal preferences", async t => {
  const {form,submit,run,model,next,dir} = await setup(t);
  const report = await form();
  for (const missing of [{coverage:" "},{artComparison:""},{criticalGaps:null},{findings:[{}]}])
    await assert.rejects(submit({...report,...missing}));
  const second = await setup(t);
  await assert.rejects(submit(await second.form()),/模板/);
  report.findings = [finding("style","confirmed"),finding("style","likely"),finding("note","confirmed")];
  await assert.rejects(submit(report), /不评审美/);
  report.findings = [finding("note","confirmed")];
  const result = await submit(report);
  assert.equal(result.technicalClear,true);
  assert.equal(result.advice.length,0);
  assert.equal(result.notes.length,1);
  assert.deepEqual(await run("status",model),result);
  await assert.rejects(submit(report),/已有/);
  await assert.rejects(run("status",next),/不一致/);
  await writeFile(join(dir,"round-1/result/record.json"),'{"record":{}}');
  await assert.rejects(run("status",model),/记录已改变/);
});

test("same reviewer retests open findings, new regressions and gaps, including two failed repairs", async t => {
  const {form,submit,run,model,next} = await setup(t);
  const report = await form();
  report.findings = ["confirmed","likely","uncertain"].map(c=>finding("technical",c));
  report.criticalGaps = ["未验证回正"];
  const initial = await submit(report);
  assert.equal(initial.technicalClear,false);
  assert.equal(initial.open.length,4);
  const pass = (item,i) => ({...item,result:i===0?"open":"cleared",check:"同角度慢放与邻帧"});
  const retry = await form(next);
  await assert.rejects(run("status",model),/尚未提交/);
  await assert.rejects(form(model),/尚未提交/);
  await assert.rejects(submit({...retry,followUp:[]},next),/逐项复验/);
  retry.followUp = retry.followUp.map(pass);
  retry.followUp[1].result = "fixed";
  await assert.rejects(submit({...retry,followUp:retry.followUp.slice().reverse()},next),/原编号/);
  retry.findings = [finding("technical","confirmed")];
  assert.deepEqual((await submit(retry,next)).open.map(o=>o.id),["1.1","2.1"]);
  const third = await form(next);
  await assert.rejects(submit(retry,next),/模板/);
  third.followUp = third.followUp.map(pass);
  const still = await submit(third,next);
  assert.deepEqual(still.reconsider,["1.1"]);
  assert.equal(still.technicalClear,false);
  const last = await form(next);
  await assert.rejects(submit(last,next),/复验依据/);
  last.followUp[0].result = "fixed";
  last.followUp[0].check = "30° 和邻角眼尾连续";
  await assert.rejects(submit(last,next),/VRM 未变化/);
  last.followUp[0].result = "cleared";
  assert.equal((await submit(last,next)).technicalClear,true);
});
