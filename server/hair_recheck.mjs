// SPDX-License-Identifier: Apache-2.0
// Compare the final export with the baseline only after both votes and finish.
import {readFile} from "node:fs/promises";
import {join} from "node:path";
import {sha256} from "../web/part_fit.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {json,load,read,save,publish} from "./hair_checkpoint.mjs";

export async function recheck(out,decision,result,base,final,render) {
  const {plan,comparison,views}=result;
  const prompts=[plan.risk,decision.loss].flatMap(text=>text.split(/\r?\n/).filter(line=>line.trim()));
  prompts.push(...(comparison.structures??[]).map(s=>s.question));
  const items=prompts.map(question=>({question,status:"",original:"",neighbor:""}));
  const shots=[...views];
  // Turn towards the front without changing the anchor or scale.
  for (const {camera} of plan.structures??[]) {
    const [title,x,y,z,span,yaw,pitch]=camera;
    shots.push([title+" · 邻角",x,y,z,span,yaw+(yaw>0?-15:15),pitch]);
  }
  const record=await publish(out,async stage=>{
    const panels=[];
    for (const [i,camera] of shots.entries()) {
      const {png}=render([base.model,final.model],camera,undefined,{allowEmpty:true});
      await save(join(stage,(i+1)+".png"),png);
      panels.push(await sha256(png));
    }
    // Keep both ballots available for issues discovered before the decision.
    const prior=(comparison.structures??[]).map(({question},i)=>({
      question,
      initial:["A","B"].map(k=>result.first[k].structures[i]),
      afterSwap:["B","A"].map(k=>result.second[k].structures[i])
    }));
    const report={decision:decision.sha,final:final.sha,initial:result.initial,prior,items};
    await save(join(stage,"report.json"),json(report));
    return {...report,base:base.sha,shots,panels,comparison};
  });
  return {shots:record.shots,next:"A 为底稿，B 为最终导出。另存 report.json，逐项填写原角度、邻角证据和处理结果，再用 resolve 留档。"};
}

export async function resolveReview(out,model,file) {
  const record=await load(out);
  const {decision,final,items}=await read(file);
  check(final===record.final && decision===record.decision &&
    await sha256(await readFile(model))===final,"模型或取舍有变，请核对复拍版本。");
  check(Array.isArray(items) && items.length===record.items.length,"请逐项复核风险、退步和原问题。");
  const filled=s=>typeof s==="string" && s.trim() && s.length<=2000;
  const answers=items.map(({question,status,original,neighbor},i)=>{
    check(question===record.items[i].question && ["fixed","kept","open"].includes(status) &&
      filled(original) && filled(neighbor),"保留原问题顺序，逐项填写 fixed / kept / open 及原角度和邻角证据。");
    return {question,status,original,neighbor};
  });
  for (const [i,hash] of record.panels.entries()) {
    check(await sha256(await readFile(join(out,(i+1)+".png")))===hash,"复拍图有变，请核对留档。");
  }
  await publish(join(out,"resolution"),async()=>({parent:record.sha,final,items:answers}));
  return {open:answers.filter(item=>item.status==="open").map(item=>item.question)};
}
