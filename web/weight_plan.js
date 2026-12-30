// SPDX-License-Identifier: Apache-2.0
import { profileAxis } from "./profile_metrics.js";
import { concerns, locationLimitMm, structuralRisks } from "./joint_changes.js";
import { transferPatch } from "./weight_patch.js";

const round=n=>Math.round(n*1000)/1000;
const visible=q=>q?.visibility==="visible";
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const allSeen=points=>points.length>0 && points.every(visible);
const at=(row,frame)=>row.frames.find(q=>q.frame===frame);

// Reproject the same three *material* points in the sampler's axes. After
// deformation they may no longer be equidistant on the horizontal axis.
// Do not extrapolate through a reversal or use another silhouette peak.
export function fixedNotch(points,angle,side,zone) {
  if(points.length!==3 || points.some(p=>!p.worldM)) return null;
  const axisX=profileAxis(zone,side==="left"?1:-1,angle);
  const [[a,u],[b,v],[c,w]]=points.map(({worldM:[x,y,z]})=>{
    const h=axisX(x,z);
    return zone==="shoulder"?[h,y]:[y,h];
  });
  if(!(a<b && b<c)) return null;
  return round(1000*(u+(w-u)*(b-a)/(c-a)-v));
}

export function supportMoves(before,after,limit) {
  if(before.length!==after.length) return true;
  return after.some((r,k)=>{
    const old=before[k];
    if(r.part!==old.part || !r.edge.some(i=>old.edge.includes(i)) ||
       old.bindM?.length!==3 || r.bindM?.length!==3) return true;
    const mm=1000*Math.hypot(...old.bindM.map((x,i)=>x-r.bindM[i]));
    return !(mm<=limit);
  });
}

function response(rows,frame,p,basis,limit,anchor) {
  const original=at(rows[0],frame).views[p.view].envelope;
  const moved=supportMoves(anchor,original,limit);
  const probes=rows.map(row=>{
    const q=at(row,frame),v=q?.views[p.view];
    if(!v) return null;
    const fixedMm=basis==="inward"?v.fixed[p.index]?.fromBaselineMm:
      fixedNotch(v.fixed,v.angle,q.side,q.zone);
    return {fixedMm:fixedMm??null,envelopeMm:v.metrics[p.metric],
      visible:allSeen(v.fixed) && allSeen(v.envelope),separate:v.separate,
      shifted:moved || supportMoves(original,v.envelope,limit)};
  });
  // A consistent sign only says which way the local geometry responds.
  // Require opposite responses larger than coordinate rounding noise.
  const [base,neg,pos]=probes.map(q=>q?.fixedMm);
  const sign=![base,neg,pos].every(Number.isFinite)?0:
    pos<base-.01 && neg>base+.01?1:neg<base-.01 && pos>base+.01?-1:0;
  return {frame,probes,sign};
}

// A signed field may move vertices in both directions in a single control.
export function transfers({roles:[a,b],edits},sign) {
  const count=direction=>edits.filter(e=>Math.sign(e.fraction)*sign===direction).length;
  return [{from:b,to:a,vertices:count(1)},{from:a,to:b,vertices:count(-1)}].filter(q=>q.vertices);
}

export function compareProbes([base,negative,positive],sign) {
  const changed=sign>0?positive:negative;
  const pair=[base,changed], limitations=[];
  if(pair.some(q=>!Number.isFinite(q.envelopeMm))) limitations.push("reading");
  if(pair.some(q=>!q.visible)) limitations.push("visibility");
  if(pair.some(q=>q.shifted || q.separate)) limitations.push("support");
  return {beforeMm:base.envelopeMm,afterMm:changed.envelopeMm,limitations};
}

export const reasons={
  reading:"目标缺测",
  changed:"来源、机位或对照不一致",unclear:"原点响应不明确",neighbours:"邻帧未一致支持",
  visibility:"对照点遮挡或缺测",support:"支撑点换面、分离或绑定位置偏移过大",projection:"原点与轮廓走势冲突",
  weak:"轮廓响应不足半像素",overshoot:"固定点已越过参照",regression:"其他姿态出现结构风险"
};

function watchFrames(base,next) {
  const checks=[];
  for(const a of base.frames) {
    const b=at(next,a.frame);
    const add=(reason,risk,detail={})=>checks.push({frame:a.frame,priority:a.priority,reason,risk,...detail});
    for(const cue of [...Object.keys(concerns),"layers","incomplete"])
      if(b.flags.includes(cue) && !a.flags.includes(cue)) add(cue,true);
    for(const {key,...detail} of structuralRisks(a,b)) add(key,true,detail);
    for(const [i,v] of a.views.entries()) {
      const other=b.views[i],eps=v.mmPerPixel/2;
      for(const [metric,x] of Object.entries(v.metrics)) {
        const y=other.metrics[metric];
        if(x==null || y==null) {
          if(x!==y) add("coverage",false,{angle:v.angle,metric});
        } else if(y>x+eps) {
          // The two extrema may be unrelated. Retain the new reading for
          // paired review, never infer a defect from a scalar alone.
          add("increase",false,{angle:v.angle,metric,beforeMm:x,afterMm:y});
        }
      }
    }
  }
  return checks;
}

function consistent(t,s) {
  if(!t.restored || !s.poses.length || !same(t.source,s.source) || t.source.physics!==false ||
    !same(t.controls.map(r=>r.name),s.protocol.controls) ||
    !same(t.controls.map(r=>r.sign),[0,-1,1,0])) return false;
  const base=t.controls[0].frames;
  const target=at(t.controls[0],s.source.frame);
  if(!target || new Set(base.map(f=>f.frame)).size!==base.length ||
    !same(target.views.map(v=>v.shot),s.source.shots)) return false;
  if(!same(base,t.controls[3].frames) || !s.poses.slice(1).every(q=>at(t.controls[0],q.frame))) return false;
  return t.controls.every(row=>row.frames.length===base.length && row.frames.every((f,i)=>
    f.frame===base[i].frame && f.side===s.source.side && f.zone===s.source.zone && f.views.length===2 &&
    f.views.every((v,j)=>same(v.shot,base[i].views[j].shot) && v.shot.frame===f.frame &&
      v.shot.mode===s.source.mode && v.shot.physics===false && v.angle===v.shot.angle &&
      v.mmPerPixel>0 && v.mmPerPixel===base[i].views[j].mmPerPixel)));
}

// Generated only from a fresh in-memory trial. This describes a bounded
// experiment on a separate copy, never a score, a pass or an adoption.
export function weightPlan({weightTrial:t,structure:s,scaleMm},requestedSign) {
  const header={schema:1,source:s.source,point:t.point};
  if(t.blocked) return {...header,status:"blocked",reasons:t.blocked};
  const p=s.points[t.point],{frame}=s.source;
  if(!p?.experiment || (t.site?.point!=null && t.site.point!==t.point) || !consistent(t,s) || !same(t.patch,transferPatch(s,p,scaleMm,t.limit,t.mix,t.wide,t.site)))
    return {...header,status:"blocked",reasons:["changed"]};
  const basis=p.loss || !p.primary || p.metric==="drop" || ["jump","narrow"].includes(p.metric)?"inward":"chord";
  const rows=t.controls.slice(0,3);
  const anchor=at(rows[0],frame).views[p.view].envelope;
  const near=[frame-1,frame,frame+1].filter(f=>at(rows[0],f))
    .map(f=>response(rows,f,p,basis,locationLimitMm(scaleMm),anchor));
  const {probes}=near.find(q=>q.frame===frame);
  const [first,second]=t.patch.roles;
  const eps=at(rows[0],frame).views[p.view].mmPerPixel/2;
  // near[].sign describes BOTH controls. Each response below depends
  // only on the baseline and the control actually under review.
  const responses=[-1,1].map(sign=>{
    const notes=new Set(t.warnings);
    const index=sign>0?2:1;
    const {limitations}=compareProbes(probes,sign);
    for(const reason of limitations) notes.add(reason);
    if(near.length===1) notes.add("neighbours");
    for(const q of near) {
      if(q.frame===frame) continue;
      const [original]=q.probes, trial=q.probes[index];
      if(compareProbes(q.probes,sign).limitations.length || !Number.isFinite(original.fixedMm) ||
         !Number.isFinite(trial.fixedMm) || trial.fixedMm<0 || trial.fixedMm>=original.fixedMm-.01 ||
         trial.envelopeMm>original.envelopeMm)
        notes.add("neighbours");
    }
    const [base]=probes, changed=probes[index];
    if(changed.fixedMm<0) notes.add("overshoot");
    if(!Number.isFinite(base.fixedMm) || !Number.isFinite(changed.fixedMm) ||
       Math.abs(base.fixedMm-changed.fixedMm)<=.01) notes.add("unclear");
    if(!limitations.length) {
      if((Number.isFinite(base.fixedMm) && changed.fixedMm>base.fixedMm) || changed.envelopeMm>=base.envelopeMm) notes.add("projection");
      else if(base.envelopeMm-changed.envelopeMm<eps) notes.add("weak");
    }
    const checks=watchFrames(rows[0],rows[index]);
    const direction=t.mix?{transfers:transfers(t.patch,sign)}:{from:sign>0?second:first,to:sign>0?first:second};
    if(checks.some(q=>q.risk)) notes.add("regression");
    return {sign,...direction,checks,reasons:[...notes]};
  });
  const result={...header,basis,near,responses};
  // A decrease is a measurement. Only an explicit sign can create an edit.
  if(requestedSign==null) return {...result,status:"review",reasons:[]};
  const chosen=responses.find(r=>r.sign===requestedSign);
  if(!chosen) throw Error("试调方向必须为正向或反向。");
  const {checks,reasons,...direction}=chosen;
  const edits=t.patch.edits.map(({id,fraction})=>{
    const {vertex,bindM,weights}=s.vertices[id];
    const before=Object.fromEntries(weights.map(w=>[w.role,w.value]));
    return {vertex,bindM,before,fraction};
  });
  return {...result,status:"candidate",checks,reasons,direction,proposal:{part:s.parts[p.part],edits}};
}
