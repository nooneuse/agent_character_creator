// SPDX-License-Identifier: Apache-2.0
import { cues } from "./body_metrics.js";
import { compareCues, findings, shortlist } from "./body_plan.js";
import { regions } from "./body_regions.js";
import { labels, outcomes } from "./joint_checks.js";

const changes={risk:"可能退步",unknown:"无法确认",persists:"两稿都有",replay:"需看改善",observe:"定点复查"};

// Build the queue from each performed action only. A missing reading or
// an empty filter is not success. Keep the model that triggered the row.
export function reviewRows(results,history,filter,area) {
  const rows=[];
  function push(r) {
    if (!area || r.region===area) rows.push(r);
  }
  for (const {job,versions,comparison,contact} of results) {
    const head={mode:job.mode,physics:job.physics,job:job.id};
    if (filter==="history") {
      for (const h of history) {
        if (h.missing || h.shot?.mode!==job.mode || job.clip) continue;
        for (const region of h.regions) push({...head,region,frame:h.shot.frame,physics:h.shot.physics,
          clip:h.shot,description:"历史帧 · "+(h.priority || "待复看"),entry:h.id});
      }
      continue;
    }
    if (filter==="risk") {
      for (const c of contact || []) {
        if (c.stretch?.count) push({...head,region:c.region,frame:c.frame,kind:"transition",level:2,
          description:"过渡区出现新拉伸",check:"核对保护边界和局部尖折，最长增量 "+c.stretch.worst.gainMm.toFixed(1)+" mm"});
        if (!c.more && !c.missing) continue;
        push({...head,region:c.region,frame:c.frame,kind:"contact",level:1,description:c.missing || "局部相交增加",
          check:"分开核对内侧接触、表面自交与整体承托。交叠数量无法说明穿入深度。"});
      }
      for (const c of [...(comparison?.entries || []),...(comparison?.posture || []),...(comparison?.shapes || [])]) {
        if (c.state==="observe") continue;
        push({...head,...c,description:changes[c.state]+" · "+(c.sideIssue || cues[c.kind]?.label || c.phase),
          level:c.state==="risk"?2:c.state==="unknown"?1:0});
      }
      continue;
    }
    for (const [model,v] of versions.entries()) {
      if (filter==="shapes") {
        for (const r of v.shapes || []) push({...head,model,...r,
          clip:job.clip?.frame===r.frame && job.clip.focus===r.region ? job.clip : undefined,
          description:r.flags.join("、") || (r.missing?"缺测":r.kind==="support"?"外缘承托":"形态复查")});
      } else if (filter==="points") {
        for (const t of v.postures?.rows || []) push({...head,model,...t,level:t.outcome==="urgent"?2:1,
          description:[t.phase,t.priority,outcomes[t.outcome]].filter(Boolean).join(" · "),
          check:t.flags.map(k=>labels[k]).join("。")});
      } else {
        for (const c of findings(v)) push({...c,model,description:cues[c.kind].label});
      }
    }
  }
  if (filter==="first") {
    const picks=results[0]?.versions.flatMap((_,i)=>shortlist(rows.filter(r=>r.model===i))) || [];
    const important=reviewRows(results,history,"points",area).filter(r=>r.level===2);
    const groups=new Map();
    for (const t of important) {
      const k=[t.model,t.region,t.phase].join("/");
      if (!groups.has(k)) groups.set(k,t);
    }
    const unique=new Map();
    for (const r of [...picks.sort(compareCues),...groups.values()]) {
      const key=[r.region,r.job,r.frame,r.description,r.level,r.kind==="gap"?r.model:""].join("/");
      if (!unique.has(key)) unique.set(key,r);
      else Object.assign(unique.get(key),{model:null,both:true});
    }
    return [...unique.values()].sort((a,b)=>b.level-a.level);
  }
  if (filter==="all") rows.sort(compareCues);
  else if (filter!=="history") rows.sort((a,b)=>b.level-a.level);
  return rows;
}

export function coverageLabel(c) {
  if (!c?.total) return "无复查样本";
  const reference=c.references==null ? "" : "，静置弧线 "+c.references+"/"+c.total;
  return "结构 "+c.structure+"/"+c.total+"，完整弧线 "+c.curves+"/"+c.total+reference;
}

export function coverageText(plan) {
  const lines=[];
  for (const [i,m] of plan.models.entries()) {
    const read=Object.keys(m.coverage).filter(r=>plan.counts[i][r+"/stretch"]);
    const label=r=>regions[r].label;
    lines.push(m.sha.slice(0,12)+" · "+read.length+"/"+Object.keys(regions).length+" 个分区有采样边 · "+
      m.vertices+" 个采样点 · "+m.ignored.length+" 条排除记录");
    lines.push(read.map(label).join("、"));
    const bilateral=plan.bilateral?.[i];
    if (bilateral) lines.push("分侧复看 · "+bilateral.map(({region,pick})=>label(region)+" "+
      (pick ? pick.job+" F"+pick.frame : "缺测")).join("、"));
    for (const {region,coverage} of bilateral || [])
      if (coverage) lines.push(label(region)+" · "+coverageLabel(coverage));
    const excluded=read.filter(r=>m.coverage[r].excludedSecondaryEdges);
    if (excluded.length) lines.push("测关节宽度时已排除附加骨影响的采样边 · "+excluded.map(label).join("、"));
    if (m.missing.length) lines.push(m.missing.join("、"));
  }
  const jobs=plan.reports.length;
  if (jobs!==plan.jobs.length) lines.push("还有 "+(plan.jobs.length-jobs)+" 个动作未查");
  if (plan.missing.length) lines.push("待查 · "+plan.missing.join("、"));
  if (plan.excluded.length) lines.push("未选择 · "+plan.excluded.join("、"));
  const pending=plan.history.filter(r=>r.missing);
  if (pending.length) lines.push("姿态记录待定位 · "+pending.map(r=>r.id.slice(0,8)+" "+r.missing).join("、"));
  return lines.join("\n");
}
