// SPDX-License-Identifier: Apache-2.0
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { poseInputs } from "../web/joint_plan.js";
import { parseJoint } from "../web/joint_checks.js";
import { scenarios } from "../web/skirt_motion.js";

export function diffOptions([file,...args]) {
  if(!file || file.startsWith("--")) throw Error("请在 --joint-diff 后指定本稿 VRM。");
  const manual=[];
  let mode, id, revision, riskImages=false, pinManual=false;
  for(let i=0;i<args.length;i++) {
    if(args[i]==="--risk-images") riskImages=true;
    else if(args[i]==="--pin-manual") pinManual=true;
    else if(args[i]==="--mode") {
      if(mode || !Object.hasOwn(scenarios,args[++i])) throw Error("请指定一个有效的复查动作。");
      mode=args[i];
    } else if(args[i]==="--project") {
      const name=args[++i];
      if(id || !name || name.startsWith("--") || /[/\\]/.test(name) || [".",".."].includes(name))
        throw Error("请指定一个有效的项目。");
      id=name;
    } else if(args[i]==="--expected-revision") {
      const n=args[++i];
      if(revision!=null || !/^(0|[1-9]\d*)$/.test(n) || !Number.isSafeInteger(Number(n)))
        throw Error("请指定有效的项目版本。");
      revision=Number(n);
    } else manual.push(parseJoint(args[i]));
  }
  if(mode && manual.some(m=>m.mode!==mode)) throw Error("补查帧和所选动作不一致。");
  if(!!id!==(revision!=null)) throw Error("调取姿态需同时指定 --project 和 --expected-revision。");
  if(pinManual && !manual.length) throw Error("锁定机位需要指定复查帧。");
  return {file,riskImages,options:{mode,manual,...(pinManual && {pinManual})},session:id?{id,revision}:null};
}

export async function readPoses(session) {
  if(!session) return [];
  const {id,revision}=session;
  const {stdout}=await promisify(execFile)("python3",
    ["-m","server.cli","poses","list","--id="+id,"--expected-revision="+revision],
    {cwd:new URL("../",import.meta.url),maxBuffer:16*1024*1024,encoding:"utf8"});
  return poseInputs(JSON.parse(stdout),revision);
}

// Every probe and the focal frame of each located historical interval, plus
// a representative shot for each other side and joint. Retain all rows in JSON.
export function imagePicks({order,cases,records},riskImages=false) {
  const saved=new Set(), focus=new Map(records.filter(r=>r.target).map(r=>[r.id,r.shot.frame]));
  return order.filter(i=>{
    const c=cases[i], key=c.side+"-"+c.zone;
    const risk=riskImages && c.tags.some(tag=>tag==="added" || tag==="stronger");
    if(!c.views.length || (saved.has(key) && !risk && !c.manual && !c.entries.some(id=>focus.get(id)===c.frame))) return false;
    saved.add(key);
    return true;
  });
}

export function diffSummary(report,hashes,mode) {
  const {coverage,cases}=report;
  if(report.mode!==mode || report.physics!==false || !cases.length || coverage.length!==2 ||
     coverage.some((c,i)=>c.sha!==hashes[i] || c.selected+c.supplemented!==cases.length))
    throw Error("关节对照不完整 · "+mode);
  const brief=coverage.map(({sha,selected,supplemented,missing})=>({sha,selected,supplemented,missing}));
  const index=cases.map(({side,zone,frame,priority,tags,entries,manual,selected})=>
    ({side,zone,frame,priority,tags,entries,manual,selected}));
  return {coverage:brief,cases:index,order:report.order};
}
