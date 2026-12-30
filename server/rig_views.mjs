// SPDX-License-Identifier: Apache-2.0
// Local contact sheets with the same motion engine and framing as Studio.
// No listening socket. Load only Studio script dependencies before exposing the VRM.
import { createRequire } from "node:module";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { bodyOptions, runBody } from "./body_screen.mjs";
import { checkPoses } from "../web/joint_plan.js";
import { diffOptions, diffSummary, imagePicks, readPoses } from "./joint_diff.mjs";
import { matrixTarget } from "../web/pose_matrix.js";
import { parseJoint } from "../web/joint_checks.js";

const root = new URL("../web/",import.meta.url);
const origin = "http://127.0.0.1";
const sha = bytes => createHash("sha256").update(bytes).digest("hex");

async function readModel(file) {
  const model=await readFile(file);
  if (model.length<24 || model.toString("ascii",0,4)!=="glTF" || model.readUInt32LE(8)!==model.length ||
      JSON.parse(model.toString("utf8",20,20+model.readUInt32LE(12))).extensions?.VRMC_vrm?.specVersion!=="1.0")
    throw Error("需要导出的 VRM 1.0。");
  return model;
}

export function trialOptions(extra,pair) {
  let limit=.02, sign, mix, wide=false;
  const site={}, seen=new Set();
  while(extra[1]?.startsWith("--")) {
    const key=extra[1], value=extra[2];
    if(seen.has(key)) throw Error("试验参数重复 "+key);
    seen.add(key);
    if(key==="--max-step-pp") {
      limit=Number(value)/100;
      if(!(limit>=.001 && limit<=.02)) throw Error("端点步长上限须在 0.1 至 2 个百分点之间。");
    } else if(key==="--point" || (pair && key==="--partner-point")) {
      if(!/^(0|[1-9]\d*)$/.test(value) || !Number.isSafeInteger(Number(value))) throw Error("取样点须为非负整数。");
      site[key==="--point"?"point":"partnerPoint"]=Number(value);
    } else if(key==="--direction" && extra[0]==="--weight-trial") {
      if(!["negative","positive"].includes(value)) throw Error("请指定 positive 或 negative。");
      sign=value==="positive"?1:-1;
    } else if(key==="--mix" && (pair || extra[0]==="--pose-search")) {
      mix=extra.slice(2,4).map(v=>v.trim()?Number(v):NaN);
      if(mix.length!==2 || !mix.every(v=>Number.isFinite(v) && Math.abs(v)<=1) || !mix.some(Boolean))
        throw Error("需要两个 ±1 以内的系数，不能全为零。");
    } else if(key==="--wide" && extra[0]==="--pose-search") {
      wide=true;
    } else if(key==="--bones") {
      const bones=extra.slice(2,4);
      if(new Set(bones).size!==2 || bones.some(b=>!/^[a-zA-Z][a-zA-Z0-9]*$/.test(b)))
        throw Error("请指定两个不同的人形骨角色。");
      site.bones=bones;
    } else throw Error("不支持的试验参数 "+key);
    extra.splice(1,key==="--wide"?1:key==="--bones" || key==="--mix"?3:2);
  }
  if(wide && !mix) throw Error("缓降需同时指定 --mix。");
  if((mix || sign) && (site.point==null || !site.bones || pair && site.partnerPoint==null))
    throw Error("指定执行方向或组合时请明确取样点和骨对，双区还需第二处取样点。");
  return {limit,site,sign,request:mix?{mix,wide}:undefined};
}

export async function renderRig([file,output,...extra]) {
  const start=performance.now();
  const body=["--body","--body-diff"].includes(extra[0])?await bodyOptions(extra):null;
  const profiles = extra.length===1 && extra[0]==="--profiles";
  const pair=extra[0]==="--pose-pair";
  const search=pair || extra[0]==="--pose-search";
  const matrix=search || extra[0]==="--pose-matrix";
  const trial=matrix || extra[0]==="--weight-trial";
  const {limit,site,sign,request}=trial?trialOptions(extra,pair):{};
  const structure=trial || extra[0]==="--structure";
  if(structure && extra.length<2) throw Error("结构定位需要指定动作、侧别、关节和帧号。");
  const joints = structure || extra[0]==="--joints";
  const diff = extra[0]==="--joint-diff" ? diffOptions(extra.slice(1)) : null;
  if (!file || !output || (extra.length && !profiles && !joints && !diff && !body))
    throw Error("node server/rig_views.mjs MODEL.vrm NEW_DIR [--body | --body-diff AFTER.vrm | --profiles | --joints [MODE:SIDE:ZONE:FRAME ...] | --structure MODE:SIDE:ZONE:FRAME ... | --weight-trial [--point N] [--bones A B] [--direction positive|negative] [--max-step-pp N] MODE:SIDE:ZONE:FRAME ... | --pose-pair [--point N --partner-point M --bones A B --mix X Y] TARGET OTHER [GUARD ...] | --pose-search [--point N --bones A B --mix X Y [--wide]] [--max-step-pp N] MODE:SIDE:ZONE:FRAME ... | --pose-matrix [--max-step-pp N] MODE:SIDE:ZONE:FRAME ... | --joint-diff AFTER.vrm [--risk-images] [--pin-manual] [--project ID --expected-revision N] [--mode MODE] [MODE:SIDE:ZONE:FRAME ...]]");
  const compareSession=body || diff;
  if(compareSession) compareSession.options.entries=await readPoses(compareSession.session);
  const targets = joints ? extra.slice(1).map(parseJoint) : [];
  const focus=matrix?matrixTarget(targets):null;
  if(pair && (targets.length<2 || targets[1].frame===focus.frame)) throw Error("双区域需要两个不同目标帧。");
  const other=pair?targets[1]:null;
  const files=diff?[file,diff.file]:body?.file?[file,body.file]:[file];
  const models=await Promise.all(files.map(readModel));
  const hashes=models.map(sha);
  let chromium;
  try { ({chromium} = createRequire(import.meta.url)("playwright")); }
  catch { throw Error("找不到本地 Playwright。可用 Studio 的「全身关键姿态」，见 docs/rig-first-pass.md。"); }
  const index = await readFile(new URL("index.html",root),"utf8");
  const map = index.match(/<script type="importmap">[\s\S]*?<\/script>/)[0];
  const browser = await chromium.launch({executablePath:process.env.ACC_CHROME || undefined,
    args:["--enable-unsafe-swiftshader","--disable-background-networking"]});
  try {
    const context = await browser.newContext({serviceWorkers:"block"});
    const page = await context.newPage();
    let ready = false;
    const banks = {};
    await context.route("**/*",async route=>{
      const request = route.request(), url = new URL(request.url());
      if (request.method()!=="GET" || url.search) return route.abort();
      if (!ready && request.resourceType()==="script" &&
          /^https:\/\/cdn\.jsdelivr\.net\/npm\/(three@0\.170\.0|@pixiv\/three-vrm@3)\/[\w./-]+\.js$/.test(url.href))
        return route.continue();
      if (url.origin!==origin) return route.abort();
      const path = url.pathname.slice(1);
      if (!ready && !path) return route.fulfill({contentType:"text/html",body:"<!doctype html><meta charset=utf-8>"+map});
      if (!ready && /^[a-z_]+\.(m?js)$/.test(path))
        return route.fulfill({contentType:"application/javascript",body:await readFile(new URL(path,root))});
      if (ready && /^motions\/(accad|100style)\.bin$/.test(path)) {
        const body = await readFile(new URL(path,root));
        banks[path] = sha(body);
        return route.fulfill({contentType:"application/octet-stream",body});
      }
      return route.abort();
    });
    page.on("crash",()=>console.error("浏览器渲染进程退出。"));
    page.on("requestfailed",r=>console.error("未载入",new URL(r.url()).pathname.slice(-50)));
    await page.goto(origin);
    await page.evaluate(async ({profiles,joints,targets,structure,trial,limit,site,sign,request,focus,search,other,compare,body})=>{
      const screen=body && await import("/body_scan.js");
      const THREE = await import("three");
      const {RoomEnvironment} = await import("three/addons/environments/RoomEnvironment.js");
      const {loadSimulation} = await import("/skirt_simulation.js");
      const {coordinate}=await import("/pose_search.js");
      const {measureFields}=await import("/pose_matrix.js");
      const {weightTrial}=await import("/weight_trial.js");
      const {inspectStructure}=await import("/joint_structure.js");
      const {scanProfiles,scans,jointPatch} = await import("/rig_profiles.js");
      const {landmarks}=await import("/joint_checks.js");
      const {reviewJoints,compareJoints}=await import("/joint_review.js");
      const {pairPlan}=await import("/joint_plan.js");
      const {surfacePairs}=await import("/joint_trace.js");
      const {drawJointDiff}=await import("/joint_diff_sheet.js");
      const {drawJointSheet}=await import("/joint_sheet.js");
      const {rigPlan,drawRigSheet} = await import("/rig_views.js");
      const renderer = new THREE.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
      const pmrem = new THREE.PMREMGenerator(renderer);
      const environment = pmrem.fromScene(new RoomEnvironment(),.04).texture;
      pmrem.dispose();
      const signal = new AbortController().signal;
      const blocks = [], sims=[];
      window.appendBlock = text=>blocks.push(Uint8Array.from(atob(text),c=>c.charCodeAt(0)));
      window.prepare = async()=>{
        const url = URL.createObjectURL(new Blob(blocks));
        blocks.length = 0;
        const sim = await loadSimulation(url,{environment},signal,true);
        URL.revokeObjectURL(url);
        if(body) {
          sims.push(sim);
          if(body.pair && sims.length===1) return {sha:sim.sha256};
          const session=screen.bodySession(sims,body);
          window.bodyJob=async i=>JSON.stringify(await session.run(i,signal));
          window.bodySummary=()=>session.summary;
          if(body.trial) window.bodyTrial=()=>JSON.stringify(session.trial());
          window.bodyImage=async ({model,sheet})=>{
            const {canvas,light}=await drawRigSheet(sims[model],renderer,sheet,signal);
            return {png:canvas.toDataURL("image/png").split(",")[1],light};
          };
          return {sha:body.pair?sims.map(s=>s.sha256):sim.sha256,...session.summary};
        }
        if(compare) {
          sims.push(sim);
          if(sims.length===1) return {sha:sim.sha256};
          const plans=sims.map(rigPlan);
          const map=surfacePairs(sims.map(s=>s.tracker));
          const selection=pairPlan(plans,scans,compare);
          selection.pinManual=compare.pinManual;
          window.compare=async mode=>{
            window.jointImage=null;
            const result=await compareJoints(sims,plans,selection,map,mode,signal);
            window.jointImage=index=>{
              const {canvas,light}=drawJointDiff(sims,renderer,result,index);
              return {png:canvas.toDataURL("image/png").split(",")[1],light};
            };
            return JSON.stringify(result.report);
          };
          return {schema:1,sha:plans.map(p=>p.sha),fps:plans[0].fps,physics:false,modes:selection.modes,
            phases:plans.map(p=>p.phases),sheets:[],records:selection.records,
            missing:plans.flatMap((p,i)=>p.missing.map(bone=>i+"/"+bone)),
            status:"两稿独立选帧后互补。请分项回看提示、未验证和实际动作。"};
        }
        const plan = rigPlan(sim);
        window.scan = async mode=>{
          const {report,page}=await scanProfiles(sim,mode,plan.phases,signal);
          const {canvas,light}=await drawRigSheet(sim,renderer,page,signal);
          return {report,light,png:canvas.toDataURL("image/png").split(",")[1]};
        };
        if (profiles) plan.modes = Object.keys(scans);
        if (joints) {
          const auto=!targets.length;
          const requests=auto?landmarks(plan):targets;
          plan.modes=[...new Set([...(auto?Object.keys(scans):[]),...requests.map(t=>t.mode)])];
          window.joints=async mode=>{
            window.jointImage=null;
            const result=await reviewJoints(sim,plan,mode,requests,auto,signal);
            if(focus) {
              const i=result.report.cases.findIndex(c=>c.frame===focus.frame);
              const c=result.report.cases[i];
              if(!c) throw Error("未找到矩阵目标。");
              const j=other?result.report.cases.findIndex(q=>q.frame===other.frame):-1;
              const second=result.report.cases[j];
              if(other && !second) throw Error("第二处目标缺失。");
              if(second) second.structure=inspectStructure(sim,plan,result,j,jointPatch);
              const run=(mix,wide,sign)=>weightTrial(sim,plan,result,i,signal,
                {limit,mix,wide,partner:second?.structure,site,sign});
              const partner=second && {structure:second.structure,
                run:(mix,sign)=>weightTrial(sim,plan,result,j,signal,{limit,mix,partner:c.structure,sign,
                  site:{...site,point:site.partnerPoint,partnerPoint:site.point}})};
              c.poseMatrix=search?await coordinate(run,()=>c.structure,c.scaleMm,targets.slice(1).map(q=>q.frame),partner,request):
                await measureFields(run);
            } else if(structure) for(const [i,c] of result.report.cases.entries()) {
              if(trial) c.weightTrial=await weightTrial(sim,plan,result,i,signal,{limit,site,sign});
              else c.structure=inspectStructure(sim,plan,result,i,jointPatch);
            }
            window.jointImage=index=>{
              const {canvas,light}=drawJointSheet(sim,renderer,result,index);
              return {png:canvas.toDataURL("image/png").split(",")[1],light};
            };
            return JSON.stringify(result.report);
          };
        }
        window.paint = async index=>{
          const {canvas,light} = await drawRigSheet(sim,renderer,plan.sheets[index],signal);
          return {png:canvas.toDataURL("image/png").split(",")[1],light};
        };
        return plan;
      };
    },{profiles,joints,targets,structure,trial,limit,site,sign,request,focus,search,other,compare:diff?.options,body:body && {...body.options,pair:!!body.file}});
    ready = true;
    await context.setOffline(true);
    console.error("已离线，载入本地 VRM…");
    const chunk = 2**20;
    let plan;
    for(const [index,model] of models.entries()) {
      for (let i=0;i<model.length;i+=chunk)
        await page.evaluate(text=>window.appendBlock(text),model.subarray(i,i+chunk).toString("base64"));
      plan=await page.evaluate(()=>window.prepare());
      if(JSON.stringify(plan.sha)!==JSON.stringify(index?hashes:hashes[0])) throw Error("模型摘要不符。");
    }
    await mkdir(output);
    async function saveJointImage(mode,entry,index) {
      const {png,light}=await page.evaluate(i=>window.jointImage(i),index);
      const image=Buffer.from(png,"base64"), name=[mode,entry.side,entry.zone,entry.frame].join("-")+".png";
      await writeFile(join(output,name),image,{flag:"wx"});
      Object.assign(entry,{image:name,imageSha256:sha(image),light});
    }
    if(body) await runBody(page,plan,output,sha,start,body.options);
    else if(diff) {
      plan.projectRevision=diff.session?.revision??null;
      for(const mode of plan.modes) {
        const bytes=await page.evaluate(mode=>window.compare(mode),mode);
        const report=JSON.parse(bytes), file=mode+".json";
        const sheet=diffSummary(report,hashes,mode);
        await writeFile(join(output,file),bytes,{flag:"wx"});
        for(const i of imagePicks(report,diff.riskImages)) await saveJointImage(mode,sheet.cases[i],i);
        plan.sheets.push({file,sha256:sha(bytes),...sheet});
        sheet.coverage.forEach(({missing},i)=>plan.missing.push(...missing.map(m=>[i,mode,m.side,m.zone].join("/"))));
        console.error(file,sheet.cases.length,"个部位帧 · 双向补测",sheet.coverage.map(c=>c.supplemented));
      }
    } else if (joints) {
      plan.sheets=[];
      plan.status="关节证据按帧复查。记录未验证项，不合并为总分。";
      for(const mode of plan.modes) {
        const bytes=await page.evaluate(mode=>window.joints(mode),mode);
        const report=JSON.parse(bytes), file=mode+".json";
        if(report.sha!==plan.sha || report.mode!==mode || !report.cases.length) throw Error("关节检查不完整 · "+mode);
        await writeFile(join(output,file),bytes,{flag:"wx"});
        const cases=report.cases.map(({side,zone,frame,priority,outcome,flags})=>({side,zone,frame,priority,outcome,flags}));
        if(structure) for(const [i,c] of report.cases.entries()) {
          const s=c.structure;
          if(!s) continue;
          if(c.poseMatrix) cases[i].matrix={columns:c.poseMatrix.columns.length,rows:c.poseMatrix.rows.length,
            blocked:c.poseMatrix.blocked,status:c.poseMatrix.status,request:c.poseMatrix.request,
            steps:c.poseMatrix.diagnosis?.steps};
          cases[i].structure={points:s.points.length,missing:s.missing,
            focus:s.points.findIndex(p=>p.focus),point:c.weightTrial?.point,trials:c.weightTrial?.restored?1:0,
            blocked:c.weightTrial?.blocked,plan:c.weightTrial?.plan.status};
        }
        // One example per side and joint on a broad scan. Explicit requests
        // get every available image. Always retain all cases in the report.
        const saved=new Set();
        const picks=targets.length?cases.keys():report.groups.map(g=>g.index);
        for(const i of picks) {
          const entry=cases[i], key=entry.side+"-"+entry.zone;
          if(!report.cases[i].views.length || (!targets.length && saved.has(key))) continue;
          await saveJointImage(mode,entry,i);
          saved.add(key);
        }
        plan.sheets.push({file,sha256:sha(bytes),cases,groups:report.groups,missing:report.missing});
        plan.missing.push(...report.missing.map(({side,zone})=>mode+"/"+side+"/"+zone));
        console.error(file,cases.length,"个部位帧，归为",report.groups.length,"组",report.missing);
      }
    } else if (profiles) {
      plan.sheets = [];
      plan.status = "轮廓扫描仅供定位，需核对覆盖范围、连续动作、遮挡和接触。";
      for (const mode of plan.modes) {
        const {report,light,png}=await page.evaluate(id=>window.scan(id),mode);
        const image=Buffer.from(png,"base64");
        await writeFile(join(output,mode+".png"),image,{flag:"wx"});
        const bytes=JSON.stringify(report);
        const file=mode+".json";
        await writeFile(join(output,file),bytes,{flag:"wx"});
        plan.sheets.push({file,sha256:sha(bytes),image:mode+".png",imageSha256:sha(image),light,
          missing:report.missing,segments:report.tracks.reduce((n,t)=>n+t.events.length,0)});
        plan.missing.push(...report.missing.map(({side,zone})=>mode+"/"+side+"/"+zone));
        console.error(file,report.missing);
      }
    } else for (const [index,sheet] of plan.sheets.entries()) {
      const {png,light} = await page.evaluate(i=>window.paint(i), index);
      const bytes = Buffer.from(png,"base64");
      const name = String(index+1).padStart(2,"0")+"-"+sheet.id+".png";
      await writeFile(join(output,name),bytes,{flag:"wx"});
      Object.assign(sheet,{file:name,sha256:sha(bytes),light});
      console.error(name,sheet.title);
    }
    if(compareSession) {
      checkPoses(compareSession.options.entries,await readPoses(compareSession.session));
      plan.projectRevision=compareSession.session?.revision??null;
    }
    for(const [i,path] of files.entries())
      if (sha(await readFile(path))!==hashes[i]) throw Error("出图期间 VRM 变动，请重新取景。");
    await writeFile(join(output,"manifest.json"),JSON.stringify({...plan,banks},null,2)+"\n",{flag:"wx"});
    return {sha:plan.sha,output,pages:plan.sheets.length,missing:plan.missing,phases:plan.phases,status:plan.status};
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try { console.log(JSON.stringify(await renderRig(process.argv.slice(2)),null,2)); }
  catch (err) { console.error(err.message); process.exitCode = 1; }
}
