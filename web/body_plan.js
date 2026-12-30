// SPDX-License-Identifier: Apache-2.0
import { firstPriority } from "./body_curves.js";
import { observation, nextCheck } from "./body_evidence.js";
import { referenceFrames } from "./joint_plan.js";
import { scenarios } from "./skirt_motion.js";
import { library } from "./motion_library.js";
import { cues, moreExtreme, cueLevel } from "./body_metrics.js";
import { regions, followUp } from "./body_regions.js";

export const defaultModes=[...new Set(["lift","raise","crouch","pickup","run","grasp","wrist","stride",
  ...Object.keys(scenarios)])];

export function screeningPlan(hasLibrary, {modes=[],clips=[]}={}) {
  const jobs=[], missing=[];
  const add=entry=>{
    if (!hasLibrary && Object.hasOwn(library,entry.mode)) {
      missing.push(entry.mode+" · 动作库缺失"); return;
    }
    jobs.push(entry);
  };
  for (const [index,clip] of clips.entries())
    add({id:"clip-"+(index+1),mode:clip.mode,start:clip.start,end:clip.end,physics:clip.physics,clip});
  for (const mode of (modes.length?modes:defaultModes))
    add({id:mode,mode,start:0,end:scenarios[mode][1],physics:false});
  if (!jobs.length) throw Error("没有可测动作 · "+missing.join("、"));
  return {jobs,missing,excluded:defaultModes.filter(m=>modes.length && !modes.includes(m))};
}

// A click takes precedence over a camera label. Never substitute a
// guessed body part for a missed click or a wide torso/whole-body shot.
export function clipFocus(clip,located) {
  const ids=new Set();
  if (clip.focus) ids.add(clip.focus);
  else if (!clip.xy && Object.hasOwn(regions,clip.region)) ids.add(clip.region);
  for (const hit of located) if (hit.region) ids.add(hit.region);
  return [...ids].map(region=>({region,frame:clip.frame}));
}

// Revisit historical anchors even if this model never crosses a threshold.
// Only the explicit area, pose eligibility and shot enter this plan.
export function bodyHistory(entries,jobs) {
  const result=[];
  const explicit=new Map(Object.entries(regions).map(([k,r])=>[r.label,k]));
  for (const {id,area,shot,priority,kind,motion_stale,blocked} of entries) {
    const {records:[record]}=referenceFrames([{id,area,shot,priority,kind,motion_stale,blocked}]);
    const row={id,priority,kind,shot,blocked,regions:[]};
    result.push(row);
    if (!shot || motion_stale || (record.skip && record.skip!=="部位待核对") || !jobs.some(j=>!j.clip && j.mode===shot.mode)) {
      row.missing=record.skip || "未测该动作"; continue;
    }
    if (record.target && !record.target.byCamera) {
      const {zone,sides}=record.target;
      row.regions=sides.map(s=>s+zone[0].toUpperCase()+zone.slice(1));
    } else if (explicit.has(area)) {
      const id=explicit.get(area), r=regions[id];
      const limb=/^(left|right)(.+)$/.exec(shot.region);
      if (limb && (limb[1]!==r.side || ![r.view,"torso"].includes(shot.region))) {
        row.missing="部位与机位冲突，待核对"; continue;
      }
      row.regions.push(id);
    }
    if (!row.regions.length) row.missing=record.skip || "位置需在原机位确定";
  }
  return result;
}

// A current watch and a historical pin can refer to the same frame.
// Apply the watch default before merging, never promote history alone.
export function mergeHistoryFocus(focus,history,mode) {
  for (const row of history) {
    if (row.shot?.mode!==mode) continue;
    for (const region of row.regions) {
      const frame=row.shot.frame;
      let entry=focus.find(t=>t.frame===frame && t.region===region);
      if (!entry) {
        entry={mode,frame,region,historyOnly:true};
        focus.push(entry);
      }
      (entry.history??=[]).push(row.id);
      entry.priority=firstPriority(entry.priority,row.priority,entry.historyOnly ? undefined : "P0");
    }
  }
}

export function postureChanges(a,b) {
  if (!a && !b) return [];
  const out=[];
  for (let i=0;i<Math.max(a?.rows.length || 0,b?.rows.length || 0);i++) {
    const left=a?.rows[i],right=b?.rows[i];
    const p=left || right;
    const same=left && right && left.command===right.command && left.phase===right.phase;
    const state=!same || right.outcome==="unknown" || left.outcome==="unknown" ? "unknown" :
      right.outcome==="urgent" && left.outcome!=="urgent" ? "risk" :
      left.outcome==="urgent" ? (right.outcome==="urgent"?"persists":"replay") : "observe";
    out.push({region:p.region,kind:"posture",frame:p.frame,state,phase:p.phase,
      before:left?.outcome,after:right?.outcome});
  }
  return out;
}

const familyOrder=["width","order","gap","support","stretch","squeeze","layerStretch","layerSqueeze"];
export function compareCues(a,b) {
  if (a.level!==b.level) return b.level-a.level;
  if (a.kind!==b.kind) return familyOrder.indexOf(a.kind)-familyOrder.indexOf(b.kind);
  return (cues[a.kind].low?1:-1)*(a.value-b.value);
}

export function findings({job,tracks}) {
  const rows=[];
  for (const {region,kind,events} of tracks) for (const {start,end,peak} of events) {
    const {frame,value,currentMm,restMm,level,secondary}=peak;
    const seam=peak.seam ?? (kind==="gap" && peak.points ?
      peak.points.map(p=>p.part+"/"+p.vertex).sort().join("-") : undefined);
    rows.push({job:job.id,mode:job.mode,physics:job.physics,region,kind,level,seam,secondary,
      frame,start,end,value,currentMm,restMm,view:peak.view,check:followUp(region),
      points:kind==="gap"?peak.points:undefined,
      observation:observation(kind,peak),probe:nextCheck(job,region,kind,peak)});
  }
  return rows.sort(compareCues);
}

// A seam between two zones can be the same pair of vertices, and the
// same bend can show up dozens of times. Keep every interval in tracks.
// Show different families and regions first, then additional cues.
export function shortlist(rows,limit=8) {
  const selected=[], seen=new Set(), counts=new Map();
  const ordered=rows.slice().sort(compareCues);
  const group=r=>r.seam || r.region+"/"+r.kind;
  for (const r of rows) {
    const key=group(r);
    if (!counts.has(key)) counts.set(key,{motions:new Set(),intervals:new Set(),regions:new Set()});
    const c=counts.get(key);
    c.motions.add(r.mode);
    c.intervals.add([r.job,r.start,r.end].join("/"));
    c.regions.add(r.region);
  }
  for (const level of [2,1]) for (const key of [r=>r.kind,r=>r.region,group]) {
    const used=new Set(selected.map(key));
    for (const r of ordered) {
      if (selected.length>=limit) return selected;
      if (r.level!==level || seen.has(group(r)) || used.has(key(r))) continue;
      used.add(key(r));seen.add(group(r));
      const c=counts.get(group(r));
      selected.push({...r,motions:c.motions.size,intervals:c.intervals.size,regions:[...c.regions]});
    }
  }
  return selected;
}

export function cueDescription(row) {
  return (row.regions || [row.region]).map(r=>regions[r].label).join("、")+" · "+cues[row.kind].label+
    (row.secondary && !row.kind.startsWith("layer")?"（含附加骨）":"")+" · "+scenarios[row.mode][0]+" F"+row.frame;
}

export function brief(report) {
  const rows=findings(report);
  return {frames:report.job.end-report.job.start+1,events:rows.length,
    urgent:rows.filter(r=>r.level===2).length,first:shortlist(rows),ms:report.ms};
}

export function samplePairs(a,b) {
  const events=new Map();
  for (const [i,t] of [a,b].entries()) for (const {peak} of t?.report().events || []) {
    if (!events.has(peak.frame)) events.set(peak.frame,[]);
    events.get(peak.frame).push(i);
  }
  return events;
}

export function compareValue(kind, before, after, aligned) {
  if (!aligned || !before || !after) return "unknown";
  const d=after.value-before.value;
  // Compare the signal AND its actual size. A tiny numerical win is not
  // evidence that the original visible defect was addressed.
  const tolerance=kind==="gap"?.001:.015;
  if (Math.abs(d)<tolerance && Math.abs(after.currentMm-before.currentMm)<.5) return "negligible";
  return moreExtreme(kind,after.value,before.value) ? "stronger" : "weaker";
}

export function changeState({kind,region,delta,before,after,sideIssue}) {
  if (delta==="unknown" || !before || !after) return "unknown";
  if (sideIssue) return "risk";
  const active=r=>cueLevel(region,kind,r.value,r.confirmations,r.displacement);
  const a=active(before), b=active(after);
  if (b>a || (b && delta==="stronger")) return "risk";
  if (a && b) return "persists";
  if (a) return "replay";
  return "observe";
}

export function projectionChange(a,b,compatible) {
  const deltaMm=Number.isFinite(a?.widthMm+b?.widthMm) ? b.widthMm-a.widthMm : null;
  if (!compatible || deltaMm==null) return {status:"unknown"};
  const visible=a.visible && b.visible, clipped=a.clipped || b.clipped;
  const status=!visible?"occluded":clipped?"boundary":Math.abs(deltaMm)<.5?"negligible":"changed";
  return {deltaMm,visible,clipped,status};
}

export function coverageGaps(models,counts) {
  const missing=[];
  for (const [i,m] of models.entries()) {
    for (const reason of m.missing) missing.push(i+"/"+reason);
    for (const [zone,c] of Object.entries(m.coverage)) {
      if (c.sectionEdges && !counts[i][zone+"/width"]) missing.push(i+"/"+zone+" · 未获得有效屈曲截线");
    }
  }
  return missing;
}

export function bodyCard(row,clip) {
  const info=regions[row.region], {mode,frame}=row;
  const end=scenarios[mode][1], angle=info?.angle ?? 60, region=info?.view ?? "whole";
  const zoom=["Elbow","chest","back","waist","abdomen","Flank"].includes(info?.area)?2:1;
  const local={mode,frame,physics:!!row.physics,angle,region,tilt:0,
    start:Math.max(0,frame-2),end:Math.min(end,frame+2),crop:{zoom,x:0,y:0}};
  const alternate=angle>90 ? angle-40 : angle<-90 ? angle+40 : angle+(angle<0?-30:30);
  const label=info?.label || "全身", subject=clip || local;
  const cells=[
    {label:"完整造型",layer:"studio",shot:{...local,region:"whole",angle:subject.angle,crop:{zoom:1,x:0,y:0}}},
    {label:clip?"指定画面":label,layer:clip?.layer || "studio",shot:subject},
    {label:label+" · 去色",layer:"clay",shot:local},
    {label:"第二机位",layer:"clay",shot:{...local,angle:alternate,...row.view}},
    {label:"前帧",layer:"studio",shot:{...local,frame:Math.max(0,frame-1)}},
    {label:"后帧",layer:"studio",shot:{...local,frame:Math.min(end,frame+1)}},
    {label:"另一侧",layer:"studio",shot:{...local,
      region:info?.side ? region.replace(info.side,info.side==="left"?"right":"left") : region,
      angle:-angle}},
    {label:"剪影",layer:"ink",shot:local},
  ];
  return {title:label+" · "+(cues[row.kind]?.label || "定点复看"),columns:4,
    check:info ? followUp(row.region) : "回看完整动作，换角度确认前景遮挡",cells};
}

export function screenPages(plan) {
  const pages=[], seen=new Set();
  function add(row) {
    const clip=plan.jobs.find(j=>j.id===row.job)?.clip;
    const source=clip && row.frame===clip.frame?clip:null;
    const key=JSON.stringify([source,row.mode,row.frame,row.region,!!row.physics,row.view]);
    if (seen.has(key)) return;
    seen.add(key);
    pages.push(bodyCard(row,source));
  }
  for (const report of plan.reports) {
    const job=plan.jobs.find(j=>j.id===report.id);
    for (const t of report.focus) if (!t.historyOnly) add({...t,job:job.id,mode:job.mode,physics:job.physics});
    if (job.clip && !report.focus.length) add({...job,frame:job.clip.frame,job:job.id});
  }
  // Collapse duplicate crops, keeping distinct physics and views. Include
  // one new warning per region before the lower-priority detail cues.
  const represented=new Set();
  for (const r of plan.reports) {
    const job=plan.jobs.find(j=>j.id===r.id);
    for (const c of r.concerns || []) {
      if (c.state!=="risk" || represented.has(c.region) || represented.size>=4) continue;
      represented.add(c.region);
      add({...c,job:r.id,mode:job.mode,physics:job.physics});
    }
  }
  for (const list of plan.first) for (const item of list.slice(0,4)) add(item);
  // One shared strip for each set of two-view checks. Preserve the frame
  // numbers even when the two versions have different peak times.
  for (const r of plan.reports) if (r.landmarks?.length) {
    const cells=[], keys=new Set();
    for (const group of r.landmarks) for (const t of group) {
      if (!["urgent","check"].includes(t.outcome)) continue;
      const key=t.region+"/"+t.phase;
      if (keys.has(key)) continue;
      keys.add(key);
      const {label,angle,view:region}=regions[t.region], {frame,priority}=t;
      const mode=r.id;
      cells.push({label:label+" "+t.phase,priority,layer:"studio",shot:{mode,region,angle,frame,tilt:0,
        physics:false,crop:{zoom:1,x:0,y:0},start:Math.max(0,frame-3),end:Math.min(scenarios[mode][1],frame+3)}});
    }
    if (cells.length) pages.push({title:scenarios[r.id][0]+" · 关键姿态",cells,columns:4,
      check:"每个部位和阶段展示一个提示帧。按报告中的帧组和两侧机位复核自然接触与可见性。"});
  }
  if (!pages.length) add({...plan.jobs[0],frame:plan.jobs[0].start,job:plan.jobs[0].id});
  return pages;
}
