// SPDX-License-Identifier: Apache-2.0
import { parseJoint } from "../web/joint_checks.js";
import { scenarios } from "../web/skirt_motion.js";

export function diffOptions([file,...args]) {
  if(!file || file.startsWith("--")) throw Error("请在 --joint-diff 后指定本稿 VRM。");
  const manual=[];
  let mode;
  for(let i=0;i<args.length;i++) {
    if(args[i]==="--mode") {
      if(mode || !Object.hasOwn(scenarios,args[++i])) throw Error("请指定一个有效的复查动作。");
      mode=args[i];
    } else manual.push(parseJoint(args[i]));
  }
  if(mode && manual.some(m=>m.mode!==mode)) throw Error("补查帧和所选动作不一致。");
  return {file,options:{mode,manual}};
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
