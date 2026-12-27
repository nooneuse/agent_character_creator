// SPDX-License-Identifier: Apache-2.0
// Local, append-only checkpoints. Files are never selected by a path from JSON.
import {randomInt,randomUUID} from "node:crypto";
import {mkdir,readFile} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {sha256} from "../web/part_fit.mjs";
import {loadModel} from "../web/observe_mesh.mjs";
import {newView,measure} from "../web/observation.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {json,digest,save,read,exists,publish,load} from "./hair_checkpoint.mjs";
import {recheck,resolveReview} from "./hair_recheck.mjs";
import {checkPlan,checkFace,cameras,selectedParts,panel} from "./hair_panels.mjs";

const usage="node server/hair_review.mjs (start DIR BASE.glb PLAN.json | pair DIR TRIAL.glb | vote DIR BALLOT.json | reveal DIR | finish DIR DECISION.json | recheck DIR FINAL.glb OUT | resolve OUT FINAL.glb REPORT.json)";
const arity={start:4,pair:3,vote:3,reveal:2,finish:3,recheck:4,resolve:4};
const filled=s=>typeof s==="string" && s.trim() && s.length<=2000;

async function snapshot(path,hash) {
  const bytes=await readFile(path);
  const sha=await sha256(bytes);
  check(!hash || hash===sha,"留存的模型已改变，请核对副本。");
  return {bytes,sha,model:loadModel(bytes)};
}

const options=(structures,qualityReview)=>({ready:"",goal:"",keep:"",
  ...(structures && {structures:structures.map(()=>({state:"",...(qualityReview && {quality:""}),evidence:""}))})});
async function anonymous(folder,models,views,{goal,keep,risk,structures,qualityReview},render) {
  const dir=join(folder,"blind"), id=randomUUID(), panels=[];
  await mkdir(dir);
  const brief={goal,keep,risk,views:views.map(c=>[c[0],...c.slice(5)])};
  if (structures) brief.questions=structures.map(s=>s.question);
  if (qualityReview) brief.qualityReview=true;
  await save(join(dir,"brief.json"),json(brief));
  await save(join(dir,"ballot.json"),json({id,A:options(structures,qualityReview),B:options(structures,qualityReview),prefer:"",evidence:""}));
  for (const [i,camera] of views.entries()) {
    // A structure may be absent or out of frame in just one draft.
    const local=i>=views.length-(structures?.length??0);
    const {png}=render(models,camera,undefined,{allowEmpty:local});
    await save(join(dir,(i+1)+".png"),png);
    panels.push(await sha256(png));
  }
  return {id,panels,brief:await digest(brief)};
}

async function ballot(folder,round,input) {
  const {id,A,B,prefer,evidence}=await read(input);
  check(id===round.id,"选票和本轮画面不匹配，请用本轮模板。");
  const brief=await read(join(folder,"blind","brief.json"));
  check(await digest(brief)===round.brief,
    "初始目标或预留视图有变，请核对原计划。");
  check([A,B].every(v=>["yes","no","unsure"].includes(v?.ready) && filled(v.goal) && filled(v.keep)),
    "逐稿填写 ready（yes / no / unsure）、目标和保护项的可见证据。");
  check(["A","B","mixed","neither","unsure","tie"].includes(prefer) && filled(evidence),
    "请填写 prefer（A / B / mixed / neither / unsure / tie）和决定性画面 evidence。");
  for (const [i,sha] of round.panels.entries()) {
    check(await sha256(await readFile(join(folder,"blind",(i+1)+".png")))===sha,"盲选画面已变，请核对备份。");
  }
  function entry({ready,goal,keep,structures}) {
    if (!brief.questions) return {ready,goal,keep};
    check(Array.isArray(structures) && structures.length===brief.questions.length &&
      structures.every(s=>["seen","missing","unsure"].includes(s?.state) && filled(s.evidence)),
      "逐稿按问题顺序填写结构判断 seen / missing / unsure 和画面证据。");
    if (brief.qualityReview) {
      check(structures.every(s=>["pass","revise","unsure"].includes(s.quality) &&
        (s.state==="seen" || s.quality!=="pass")),
        "请独立填写造型判断 quality（pass / revise / unsure）。缺失或未验证不能判 pass。");
    }
    return {ready,goal,keep,structures:structures.map(({state,evidence,quality})=>
      ({state,evidence,...(brief.qualityReview && {quality})}))};
  }
  return {id,A:entry(A),B:entry(B),prefer,evidence};
}

// After both votes, always restore the first order. Do not disclose filenames,
// source hashes or which draft was made last during the diagnostic pass.
async function inspect(folder,models,{details},held,render) {
  const dir=join(folder,"details"), readings=[];
  await mkdir(dir);
  for (const [i,{camera,selected,lines=[]}] of (details?.length ? details : [{camera:held}]).entries()) {
    const chosen=models.map(m=>selectedParts(m,selected));
    // A cropped detail can lose a tip entirely. Preserve both votes and
    // explicitly mark unobserved selections instead of blocking the reveal.
    await save(join(dir,(i+1)+"-gray.png"),render(models,camera,undefined,{allowEmpty:true}).png);
    const {png,frames}=render(models,camera,chosen,{allowEmpty:true});
    await save(join(dir,(i+1)+"-parts.png"),png);
    const visibleSelection=frames.map((f,j)=>{
      const selected=new Set(chosen[j]);
      return f.ids.some(id=>id && selected.has(models[j].parts[id-1].id));
    });
    const view=newView(camera,2);
    chosen.forEach((ids,j)=>view.parts[j].selected=ids);
    const samples=lines.map(([axis,at,probe])=>{
      const {readings,secondMinusFirst}=measure({...view,axis,at,probe},models,frames);
      const [A,B]=readings.map(r=>r.focus);
      const names=(gap,i)=>gap?.parts.map(id=>models[i].parts.find(p=>p.id===id).nodeName);
      const owners=[names(A,0),names(B,1)];
      const sameNodes=A && B ? owners[0].every((name,j)=>name===owners[1][j]) : null;
      return {axis,at,probe,A,B,owners,sameNodes,secondMinusFirst:sameNodes?secondMinusFirst:null};
    });
    readings.push({camera,visibleSelection,samples});
  }
  await save(join(dir,"readings.json"),json(readings));
}

function compare(first,second,structures) {
  const toFirst={A:"B",B:"A"};
  const changed=["A","B"].filter(k=>first[k].ready!==second[toFirst[k]].ready);
  const swapped=toFirst[second.prefer]??second.prefer;
  const result={initial:first.prefer,afterSwap:swapped,changed,
    stable:!changed.length && swapped===first.prefer};
  if (structures) {
    result.structures=structures.map(({question},i)=>{
      const initial=[first.A,first.B].map(v=>v.structures[i].state);
      const afterSwap=[second.B,second.A].map(v=>v.structures[i].state);
      const bothMissing=states=>states.every(s=>s==="missing");
      const item={question,initial,afterSwap,stable:initial.every((state,j)=>state===afterSwap[j]),
        sharedOmission:[bothMissing(initial),bothMissing(afterSwap)]};
      if (first.A.structures[i].quality) {
        const before=[first.A,first.B].map(v=>v.structures[i].quality);
        const after=[second.B,second.A].map(v=>v.structures[i].quality);
        item.quality={initial:before,afterSwap:after,
          sharedRevision:[before,after].map(row=>row.every(q=>q==="revise"))};
        if (before.some((q,j)=>q!==after[j])) item.stable=false;
      }
      return item;
    });
    if (result.structures.some(s=>!s.stable)) result.stable=false;
  }
  return result;
}

export async function review(args,render=panel) {
  const [cmd,dir,input,planFile]=args;
  check(args.length===arity[cmd] && args.every(Boolean),usage);
  if (cmd==="resolve") return resolveReview(dir,input,planFile);
  if (cmd==="start") {
    const plan=await read(planFile);
    check(json(plan).length<=65536,"评审计划过长，请精简目标和局部机位。");
    checkPlan(plan);
    const base=await snapshot(input);
    checkFace([base.model],plan.face);
    for (const d of plan.details??[]) selectedParts(base.model,d.selected);
    await publish(dir,async d=>{
      await save(join(d,"base.glb"),base.bytes);
      return {version:1,id:randomUUID(),plan,base:base.sha};
    });
    return "目标、预留角度和满意稿已另存。试做后用 pair 加入新稿。";
  }
  const start=await load(dir), {plan}=start;
  const pair=join(dir,"pair"), cross=join(dir,"cross"), checkup=join(dir,"check");
  const base=await snapshot(join(dir,"base.glb"),start.base);
  if (cmd==="pair") {
    const trial=await snapshot(input);
    check(base.sha!==trial.sha,"两份输入完全相同，无需盲选。");
    const models=[base.model,trial.model], reversed=!!randomInt(2);
    checkFace(models,plan.face);
    if (reversed) models.reverse();
    for (const d of plan.details??[]) selectedParts(trial.model,d.selected);
    const views=cameras(models,plan);
    await publish(pair,async d=>{
      await save(join(d,"trial.glb"),trial.bytes);
      return {parent:start.sha,trial:trial.sha,reversed,views,...await anonymous(d,models,views,plan,render)};
    });
    return "只看 pair/blind，另存填好的 ballot.json，用 vote 记录初判。";
  }
  const p=await load(pair,start);
  const trial=await snapshot(join(pair,"trial.glb"),p.trial);
  const models=p.reversed ? [trial.model,base.model] : [base.model,trial.model];
  if (cmd==="vote" && !await exists(cross)) {
    const first=await ballot(pair,p,input);
    await publish(cross,async d=>({parent:p.sha,first,
      ...await anonymous(d,models.reverse(),p.views,plan,render)}));
    return "初判已保存。只看 cross/blind，按当前排布独立填写另一张选票，再运行 vote。";
  }
  const c=await load(cross,p);
  if (cmd==="vote") {
    const second=await ballot(cross,c,input);
    await publish(checkup,async d=>{
      await inspect(d,models,plan,p.views[1],render);
      return {parent:c.sha,second};
    });
    return "复判已保存。按初判顺序查看 check/details，复查局部后用 reveal 揭晓。";
  }
  const s=await load(checkup,c);
  const reveal=join(dir,"reveal");
  if (cmd==="reveal") {
    const order=p.reversed?["trial","base"]:["base","trial"];
    const record=await publish(reveal,async d=>{
      await save(join(d,"decision.json"),json({id:s.second.id,next:"",gain:"",loss:"",transfer:"",reason:""}));
      return {parent:s.sha,plan,views:p.views,base:start.base,trial:p.trial,
        initial:{A:order[0],B:order[1]},swap:{A:order[1],B:order[0]},
        first:c.first,second:s.second,comparison:compare(c.first,s.second,plan.structures)};
    });
    return {initial:record.initial,swap:record.swap,comparison:record.comparison,
      next:"详见 reveal/record.json。另存填好的 reveal/decision.json，用 finish 留下取舍。"};
  }
  const result=await load(reveal,s);
  if (cmd==="recheck") {
    const decision=await load(join(dir,"finish"),result);
    const final=await snapshot(input);
    checkFace([base.model,final.model],plan.face);
    return recheck(planFile,decision,result,base,final,render);
  }
  const {id,next,gain,loss,transfer,reason}=await read(input);
  check(id===s.second.id,"取舍和本轮评审不匹配，请使用本次揭晓的模板。");
  check(["base","trial","mix","rebuild","unsure"].includes(next) &&
    [gain,loss,transfer,reason].every(filled),"请填写 next（base / trial / mix / rebuild / unsure）、收益、损失、移植项和理由。");
  await publish(join(dir,"finish"),async()=>({parent:result.sha,next,gain,loss,transfer,reason}));
  if (plan.qualityReview) return "取舍已保存。请用 recheck 复拍最终导出件，逐项说明遗留问题。未替换或采用。";
  return "取舍已保存。满意稿在 base.glb，试做稿在 pair/trial.glb。仅供下一轮试做，未替换或采用。";
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try {
    const result=await review(process.argv.slice(2));
    console.log(typeof result==="string" ? result : json(result).trim());
  }
  catch (error) { console.error(error.message); process.exitCode=1; }
}
