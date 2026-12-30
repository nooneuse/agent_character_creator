// SPDX-License-Identifier: Apache-2.0
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { scenarios } from "../web/skirt_motion.js";
import { fieldRecipes } from "../web/body_fields.js";
import { regions } from "../web/body_regions.js";
import { coverageLabel } from "../web/body_queue.js";
import { cueDescription, screenPages } from "../web/body_plan.js";

function validFrame(mode,frame) {
  return Object.hasOwn(scenarios,mode) && Number.isInteger(frame) && frame>=0 && frame<=scenarios[mode][1];
}

export function parseClip(raw) {
  if (!raw || typeof raw!=="object") throw Error("需要回放取景对象。");
  const {mode,frame,start=frame,end=frame,region="whole",angle,tilt=0,physics,
    layer="studio",crop={zoom:1,x:0,y:0},xy,focus}=raw;
  const views=new Set(["","whole","torso","headNeck","hips","shoulders","leftSleeve","rightSleeve",
    ...Object.values(regions).map(v=>v.view)]);
  if (![start,frame,end].every(f=>validFrame(mode,f)) || start>frame || frame>end ||
      !Number.isFinite(angle) || Math.abs(angle)>180 || !Number.isFinite(tilt) || Math.abs(tilt)>90 ||
      typeof physics!=="boolean" || !views.has(region) || !["studio","clay","ink","base"].includes(layer) ||
      (focus!==undefined && !Object.hasOwn(regions,focus))) throw Error("回放动作、帧段、取景或部位无效。");
  if (!crop || ![crop.zoom,crop.x,crop.y].every(Number.isFinite) || crop.zoom<1 || crop.zoom>16 ||
      Math.max(Math.abs(crop.x),Math.abs(crop.y))>1-1/crop.zoom+1e-8) throw Error("取景裁切超出画面。");
  if (xy!==undefined && (!Array.isArray(xy) || xy.length!==2 ||
      !xy.every(v=>Number.isFinite(v) && v>=0 && v<=1))) throw Error("画面位置 xy 应为从左上角量起的两个比例。");
  return {mode,frame,start,end,region,angle,tilt,physics,layer,crop:{zoom:crop.zoom,x:crop.x,y:crop.y},xy,focus};
}

export async function bodyOptions([command,...args]) {
  const file=command==="--body-diff"?args.shift():null;
  if (command==="--body-diff" && (!file || file.startsWith("--"))) throw Error("请指定修改后的 VRM。");
  const modes=[], clips=[], focus=[];
  let id,revision;
  let images=true, trial, shapeReplay, request;
  for (let i=0;i<args.length;i++) {
    const arg=args[i];
    if (arg==="--project") {
      id=args[++i];
      if (!id || id.startsWith("-") || /[/\\]/.test(id) || [".",".."].includes(id)) throw Error("项目名无效");
    } else if (arg==="--expected-revision") {
      const v=args[++i];
      if (!/^(0|[1-9]\d*)$/.test(v) || !Number.isSafeInteger(Number(v))) throw Error("项目版本无效");
      revision=Number(v);
    } else if (arg==="--mode") {
      const mode=args[++i];
      if (!Object.hasOwn(scenarios,mode) || modes.includes(mode)) throw Error("动作未知或重复。");
      modes.push(mode);
    } else if (arg==="--shape-replay") {
      if (!file || shapeReplay) throw Error("回导轮廓清单仅用于双稿复查。");
      shapeReplay=JSON.parse(await readFile(args[++i],"utf8"));
      if (!Array.isArray(shapeReplay) || !shapeReplay.length || shapeReplay.some(t=>
          !validFrame(t.mode,t.frame) || !Object.hasOwn(regions,t.region) ||
          typeof t.physics!=="boolean" || typeof t.job!=="string")) throw Error("回导轮廓清单无效。");
    } else if (arg==="--clip") {
      const input=JSON.parse(await readFile(args[++i],"utf8"));
      if (!Array.isArray(input) || !input.length) throw Error("请提供回放取景数组。");
      clips.push(...input.map(parseClip));
    } else if (arg==="--focus" || arg==="--try") {
      const [mode,region,f,...extra]=(args[++i] || "").split(":");
      const frame=Number(f);
      if (extra.length || !/^(0|[1-9]\d*)$/.test(f) || !validFrame(mode,frame) || !Object.hasOwn(regions,region))
        throw Error("定点复查需要 动作:部位:有效帧号。");
      const target={mode,region,frame};
      if (arg==="--try") {
        if (trial || file || !["leftElbow","rightElbow","chest"].includes(region))
          throw Error("单稿试验需指定一侧肘部或胸前。");
        trial=target;
      }
      focus.push(target);
    } else if (arg==="--variant" || arg==="--seed") {
      const id=args[++i];
      if(request || !id || (arg==="--seed" && !/^(0|[1-9]\d*)$/.test(id)))
        throw Error("请指定一项有效试验参数。");
      request=arg==="--seed"?{seed:Number(id)}:{variant:id};
    } else if (arg==="--no-images") images=false;
    else throw Error("未知的全身快查参数 · "+arg);
  }
  if (request) {
    if (!trial) throw Error("请用 --try 指定单稿试验。");
    fieldRecipes(trial.region==="chest"?"chest":"elbow",request);
  }
  if (modes.length && focus.some(t=>!modes.includes(t.mode))) throw Error("定点帧不在所选动作中。");
  if (Boolean(id)!==(revision!=null)) throw Error("调取姿态需同时指定项目名与版本。");
  return {file,session:id?{id,revision}:null,options:{modes,clips,focus,images,trial,request,shapeReplay}};
}

export async function runBody(page,plan,output,sha,start,{images,trial}) {
  const timing={readyMs:Math.round(performance.now()-start),firstCueMs:null,firstUrgentMs:null};
  const files=[], shown=new Set();
  for (const [i,job] of plan.jobs.entries()) {
    const bytes=await page.evaluate(i=>window.bodyJob(i),i);
    const {versions,stats,comparison}=JSON.parse(bytes);
    if (versions.length!==plan.models.length || versions.some((v,i)=>v.sha!==plan.models[i].sha ||
        v.job.id!==job.id || !v.tracks.length)) throw Error("快查版本或动作不符。");
    const elapsedMs=Math.round(performance.now()-start);
    for (const [k,s] of stats.entries()) {
      if (s.events) timing.firstCueMs??=elapsedMs;
      if (s.urgent) timing.firstUrgentMs??=elapsedMs;
      console.error("+"+elapsedMs+"ms",versions.length===1?"本稿":k?"副本":"原件",job.id,s.frames+" 帧",
        s.first.slice(0,3).map(cueDescription).join(" / ") || "未触发，仍需目视");
      for (const cue of s.first) {
        const key=[k,cue.region,cue.kind].join("/");
        if (cue.level!==2 || !cue.observation || shown.has(key)) continue;
        shown.add(key);
        console.error("  ",cueDescription(cue),cue.observation,cue.probe || "按指定机位复查");
      }
    }
    for (const [k,v] of versions.entries()) for (const f of v.focus) if (f.follow)
      console.error(job.id,"第"+(k+1)+"稿",f.region,"F"+f.frame,f.follow.note || f.follow.missing);
    for (const m of comparison?.view || []) {
      if (m.status) console.error(job.id,m.region,"机位投影",m.status,m.deltaMm?.toFixed(2)??"未测","mm");
      if (m.pick) console.error(job.id,m.region,"定点位移",m.pick.status,
        m.pick.motionMm?.map(v=>v.toFixed(2)).join(" / ")??"未测","mm");
    }
    for (const [k,v] of versions.entries()) if (v.postures) {
      const urgent=v.postures.first.filter(c=>c.outcome==="urgent");
      if (urgent.length) {
        timing.firstCueMs??=elapsedMs;
        timing.firstUrgentMs??=elapsedMs;
      }
      console.error(job.id,"第"+(k+1)+"稿",v.postures.rows.length+" 个关键部位帧",urgent.length+" 组优先复查",
        urgent.slice(0,3).map(c=>c.command+" "+c.phase).join(" / "));
    }
    const name=job.id+".json";
    await writeFile(join(output,name),bytes,{flag:"wx"});
    files.push({file:name,sha256:sha(bytes),elapsedMs});
  }
  Object.assign(plan,await page.evaluate(()=>window.bodySummary()),{timing,files,sheets:[],
    status:"线索仅供定位。分区采样无法确认可见性、穿插或交付质量。"});
  for (const [i,rows] of plan.bilateral.entries()) for (const {region,pick,coverage} of rows)
    console.error("第"+(i+1)+"稿",regions[region].label,coverageLabel(coverage),
      pick ? [pick.job,"F"+pick.frame,...pick.flags].join(" ") : "未取得独立读数");
  timing.screenMs=Math.round(performance.now()-start);
  if (trial) {
    const data=await page.evaluate(()=>window.bodyTrial());
    const {source,status,choice,reason,request,variants}=JSON.parse(data);
    if (source.sha!==plan.sha) throw Error("试验版本不符");
    await writeFile(join(output,"trial.json"),data,{flag:"wx"});
    plan.trial={file:"trial.json",sha256:sha(data),source,status,request,selected:choice?.id,count:variants?.length,reason};
    console.error("独立权重试验",status,choice?.size || reason || "查看 trial.json");
  }
  if (images) for (const [i,sheet] of screenPages(plan).entries()) {
    for (const [model,source] of plan.models.entries()) {
      const {png,light}=await page.evaluate(v=>window.bodyImage(v),{model,sheet});
      const image=Buffer.from(png,"base64"), name="view-"+(i+1)+"-"+(model+1)+".png";
      await writeFile(join(output,name),image,{flag:"wx"});
      plan.sheets.push({...sheet,model,sha:source.sha,image:name,imageSha256:sha(image),light});
      console.error(name,sheet.title);
    }
  }
  timing.evidenceMs=Math.round(performance.now()-start);
}
