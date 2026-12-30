// SPDX-License-Identifier: Apache-2.0
import { curveChanges, replayPriority } from "./body_curves.js";
import { shapeWarnings, shapeState, targetStops } from "./body_shape.js";
import { Vector3 } from "three";
import { weights } from "./motion_delta.js";
import { transition } from "./body_transition.js";
import { surfaceContact } from "./body_contact.js";
import { regions } from "./body_regions.js";
import { cueLevel } from "./body_metrics.js";
import { trunkRoles, fieldRecipes, editablePanel, chestShares, lowerArmShare, smooth, checkField,
  guardChange, deltaWeight, withField } from "./body_fields.js";

// Save the exact animated transforms for the requested frame, neighbours,
// protected shots and each action's worst reading. Do not retain every take.
export function keepControls(controls,result,target,focus) {
  const {job,tracks}=result.report, {mode,physics}=job;
  const kind=target.region==="chest"?"order":"width";
  const track=tracks.find(t=>t.region===target.region && t.kind===kind);
  const frames=new Set(focus.map(t=>t.frame));
  if (track?.peak) frames.add(track.peak.frame);
  const watch=guards(target.region);
  for (const t of tracks) if (watch.includes(t.region+"/"+t.kind) && t.peak)
    frames.add(t.peak.frame);
  for (const e of track?.events || []) if (e.peak.level===2) {
    frames.add(e.peak.frame);
    for (let i=0;i<=6;i++) frames.add(Math.round(e.start+i*(e.end-e.start)/6));
  }
  if (job.clip) frames.add(job.clip.frame);
  if (!job.clip && mode===target.mode) for (const offset of [-3,-2,-1,0,1,2,3]) {
    const f=target.frame+offset;
    if (f>=job.start && f<=job.end) frames.add(f);
  }
  for (const frame of frames) {
    const pin=focus.find(t=>t.region===target.region && t.frame===frame);
    const pinned=!!pin, neighbour=mode===target.mode && Math.abs(frame-target.frame)<=3;
    const primary=!job.clip && mode===target.mode && frame===target.frame;
    const priority=replayPriority(pin?.priority,primary,pinned,neighbour);
    controls.push({job:job.id,region:target.region,mode,frame,physics,pose:result.take.frames[Number(physics)][frame],
      priority,pinned,shapeRequired:pinned || neighbour,target:primary});
  }
}

// The inside of an elbow can pinch and the belly can fold as the main
// target fills out. Keep those readings separate even in a single action.
function guards(region) {
  return region==="chest" ? ["abdomen/order","abdomen/squeeze","abdomen/stretch",
    "chest/gap","chest/stretch","chest/squeeze"] :
    [region+"/squeeze",region+"/stretch",region+"/gap"];
}

// Lock the seam and ease into the editable surface. This protects, for
// example, a neckline, badge or armhole on the same atlas as the chest.
function clearance(points,unit,start) {
  const cells=new Map(), key=(x,y,z)=>x+"/"+y+"/"+z;
  const cell=p=>p.toArray().map(v=>Math.floor(v/unit));
  for (const p of points) {
    const k=key(...cell(p));
    if (!cells.has(k)) cells.set(k,[]);
    cells.get(k).push(p);
  }
  return p=>{
    const [x,y,z]=cell(p);
    let distance=unit;
    for (let i=x-1;i<=x+1;i++) for (let j=y-1;j<=y+1;j++) for (let k=z-1;k<=z+1;k++) {
      for (const q of cells.get(key(i,j,k)) || []) distance=Math.min(distance,p.distanceTo(q));
    }
    return smooth(start,1,distance/unit);
  };
}

function targets(model,region,reading) {
  const {surface,sim}=model;
  const selected=[];
  function rolesAt(p) {
    const before={};
    for (const [bone,w] of weights(p.part,p.i)) {
      const role=sim.boneRoles.get(bone);
      if (!role) return;
      before[role]=w;
    }
    return before;
  }
  function add(p,field) {
    const before=rolesAt(p);
    if (before) selected.push({p,before,field});
  }
  if (region==="chest") {
    const id=reading.points[0].part;
    const part=surface.parts.find(p=>p.id===id);
    if (!part || !trunkRoles.every(k=>sim.rawBone(k))) return [];
    // Respect fixed arm influences on the SAME garment too. Otherwise
    // pressure can move from the abdomen to the armpit on forward bends.
    const height=surface.frame.height;
    const other=surface.parts.filter(q=>q.id!==id).flatMap(q=>q.ids.map(i=>q.refs[i].rest));
    const locked=part.ids.filter(i=>!editablePanel(rolesAt(part.refs[i]) || {}));
    const seam=clearance(other,.036*height,.28);
    const fixed=clearance(locked.map(i=>part.refs[i].rest),.061*height,0);
    for (const i of part.ids) {
      const p=part.refs[i];
      if (p.h<=.12 || p.h>=.81 || p.z<=0 || Math.abs(p.x)>=1.34) continue;
      const border=seam(p.rest), lock=fixed(p.rest);
      if (border>0 && lock>0) add(p,(before,f)=>{
        // Change the falloff around fixed influences only at the front.
        // Never cross the seam mask or edit a locked point.
        const gain=(f.spread || 0)*smooth(.22,.34,p.z);
        const support=lock*(1+gain)/(1+gain*lock);
        return chestShares(before,p,Math.min(border,support),f);
      });
    }
  } else {
    const side=regions[region].side, upper=side+"UpperArm", lower=side+"LowerArm";
    const {vertices}=surface.zones[region].window;
    const {length,axis}=surface.frame.segments.get(upper);
    const dir=new Vector3(...reading.restDirection);
    const pivot=surface.frame.bones.get(lower);
    const parts=new Set(reading.points.map(p=>p.part));
    for (const {a,b} of surface.zones[region].seams) {
      if (parts.has(a.part.id) || parts.has(b.part.id)) {
        parts.add(a.part.id);parts.add(b.part.id);
      }
    }
    for (const p of vertices) {
      if (!parts.has(p.part.id)) continue;
      const offset=p.rest.clone().sub(pivot);
      const radial=offset.dot(dir)*1000/reading.restMm, along=offset.dot(axis)/length;
      add(p,(before,field)=>{
        if (Object.keys(before).length!==2 || !before[upper] || !before[lower]) return before;
        const w=lowerArmShare(before[lower],radial,along,field);
        return {[upper]:1-w,[lower]:w};
      });
    }
  }
  return selected;
}

function proposal(model,selected,field) {
  const parts=new Map();
  let size=0,maxStep=0;
  for (const {p,before,field:apply} of selected) {
    const after=apply(before,field), change=deltaWeight(before,after);
    if (change<1e-5) continue;
    if (change>.65 || ++size>4096) return null;
    maxStep=Math.max(change,maxStep);
    const {node,primitive,meshIndex,nodeName:name,id}=p.part;
    if (!name) return null;
    if (!parts.has(id)) parts.set(id,{part:{node,primitive,meshIndex,name},edits:[]});
    parts.get(id).edits.push({vertex:p.i,bindM:model.sim.tracker.bindPoint(p.part,p.i).toArray(),before,after});
  }
  if (!size || parts.size>4) return null;
  return {parts:[...parts.values()],size,maxStep};
}

export function tryBody(model,target,controls,request={}) {
  const {region}=target, pattern=region==="chest"?"chest":"elbow";
  const kind=pattern==="chest"?"order":"width";
  const probe=model.probes.find(t=>t.region===region && t.kind===kind);
  const source={sha:model.sim.sha256,...target};
  const blocked=reason=>({source,status:"unsupported",reason});
  const index=controls.findIndex(t=>t.target);
  if (!probe || index<0 || !["leftElbow","rightElbow","chest"].includes(region))
    return blocked("目标部位或参考帧不可用");
  const watch=guards(region);
  const adjacent=model.probes.filter(p=>watch.includes(p.region+"/"+p.kind));
  const boundary=transition(model.surface,region);
  const read=()=>controls.map(({pose,target,shapeRequired})=>{
    model.update(pose);
    const sample=probe.sample(shapeRequired);
    const main=Number.isFinite(sample?.value) ?
      {...sample,level:cueLevel(region,kind,sample.value,sample.confirmations)} : null;
    const others=adjacent.map(t=>{
      const {value,currentMm,confirmations,displacement,points,secondary}=t.sample() || {};
      return {region:t.region,kind:t.kind,value,currentMm,points,secondary,confirmations,
        level:cueLevel(t.region,t.kind,value,confirmations,displacement)};
    });
    const contact=target && surfaceContact(model,region);
    return {main,others,contact,edges:target && boundary?.read(model)};
  });
  const before=read();
  const anchor=before[index].main;
  if (!anchor?.points?.length || (kind==="width" && (!anchor.restDirection || !(anchor.restMm>0))))
    return blocked("缺少原始测量点或方向，无法定位试验范围");
  const schedule=fieldRecipes(pattern,request);
  const selected=targets(model,region,before[index].main);
  const variants=[];
  let choice=null, seedReadings;
  function evaluate({id,field,parent},n) {
    const change=proposal(model,selected,field);
    if (!change) {
      variants.push({id,field,parent,blocked:"超出试验范围或缺少可动点",reasons:[]});
      return;
    }
    const after=withField(model.sim,change,read);
    const checks=controls.map(({pose,...c},i)=>({...c,before:before[i].main,after:after[i].main}));
    const reasons=checkField(kind,checks);
    const baseline=before[index].main?.shape;
    if (!baseline || baseline.missing) reasons.push("原目标形态缺测");
    reasons.push(...targetStops(region,after[index].main));
    const shapeRisks=[];
    for (const {job,mode,frame,physics,target,shapeRequired,before:a,after:b} of checks) {
      if (!shapeRequired) continue;
      const flags=[...shapeWarnings(region,a,b),...curveChanges(region,a?.shape,b?.shape,true)];
      if (flags.length) shapeRisks.push({job,mode,frame,physics,target,flags,state:flags.some(f=>/缺测|不可比/.test(f))?"unknown":shapeState(flags)});
    }
    // Both passes use the identical controls and probe order. Keep the
    // requested parent in memory, including non-warning rows.
    const risks=[],guardChanges=[];
    for (const [i,r] of after.entries()) for (const [j,b] of r.others.entries()) {
      const {job,mode,frame,physics}=controls[i];
      const where=[job,frame,b.region,b.kind].join("/");
      const original=guardChange(before[i].others[j],b);
      if (original) {
        risks.push({job,mode,frame,physics,...original});
        if (!original.reviewOnly && (b.level===2 || original.missing))
          reasons.push(where+" · "+original.issue);
      }
      if (parent===undefined || !seedReadings) continue;
      const change=guardChange(seedReadings[i].others[j],b);
      if (!change) continue;
      guardChanges.push({job,mode,frame,physics,...change});
      if (!change.reviewOnly) reasons.push(where+" · 相对结构稿"+change.issue);
    }
    const contact=[before[index].contact,after[index].contact];
    if (contact.some(t=>!t || t.missing)) reasons.push("局部三角面不足，需单独复看");
    const stretch=boundary?.compare(before[index].edges,after[index].edges);
    if (!stretch || stretch.missing) reasons.push("缺少局部过渡边复查");
    else if (stretch.count) reasons.push("相邻点被拉开，查保护边界和局部尖折");
    if (parent!==undefined && !seedReadings) reasons.push("结构稿无法试调，仅与原稿比较");
    const result={id,field,parent,size:change.size,maxStep:change.maxStep,checks,reasons,shapeRisks,
      risks,guardChanges,contact,stretch};
    if (n===schedule.seed) seedReadings=after;
    if (n===schedule.selected) choice={...change,index:n,id};
    variants.push(result);
  }
  schedule.rows.forEach(evaluate);
  if (JSON.stringify(read())!==JSON.stringify(before)) throw Error("原权重恢复后读数不符。");
  const reason=schedule.selected==null?undefined:variants[schedule.selected].blocked;
  return {source,kind,variants,restored:true,request,choice,reason,
    status:reason?"unsupported":choice?"candidate":"review"};
}
