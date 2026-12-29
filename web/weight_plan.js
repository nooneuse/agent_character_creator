// SPDX-License-Identifier: Apache-2.0
import { concerns } from "./joint_changes.js";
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
  const arm=zone==="shoulder", sign=(arm || zone==="elbow"?1:-1)*(side==="left"?1:-1);
  const r=angle*Math.PI/180;
  const [[a,u],[b,v],[c,w]]=points.map(({worldM:[x,y,z]})=>{
    const h=sign*(Math.cos(r)*x-Math.sin(r)*z);
    return arm?[h,y]:[y,h];
  });
  if(!(a<b && b<c)) return null;
  return round(1000*(u+(w-u)*(b-a)/(c-a)-v));
}

function response(rows,frame,p,basis) {
  const probes=rows.map(row=>{
    const q=at(row,frame),v=q?.views[p.view];
    if(!v) return null;
    const fixedMm=basis==="inward"?v.fixed[p.index]?.fromBaselineMm:
      fixedNotch(v.fixed,v.angle,q.side,q.zone);
    return {fixedMm:fixedMm??null,envelopeMm:v.metrics[p.metric],
      visible:allSeen(v.fixed) && allSeen(v.envelope),separate:v.separate,
      shifted:v.envelope.some((r,k)=>{
        const old=at(rows[0],frame).views[p.view].envelope[k];
        return !old || r.part!==old.part || !r.edge.some(i=>old.edge.includes(i));
      })};
  });
  // A consistent sign only says which way the local geometry responds.
  // Require opposite responses larger than coordinate rounding noise.
  const [base,neg,pos]=probes.map(q=>q?.fixedMm);
  const sign=![base,neg,pos].every(Number.isFinite)?0:
    pos<base-.01 && neg>base+.01?1:neg<base-.01 && pos>base+.01?-1:0;
  return {frame,probes,sign};
}

export const reasons={
  changed:"来源、机位或对照不一致",unclear:"双向响应不明确",neighbours:"邻帧未一致支持",
  visibility:"对照点遮挡或缺测",support:"支撑点换面或分离",projection:"原点与轮廓走势冲突",
  weak:"轮廓响应不足半像素",overshoot:"固定点已越过参照",regression:"其他姿态出现结构风险"
};

function watchFrames(base,next) {
  const checks=[];
  for(const a of base.frames) {
    const b=at(next,a.frame);
    const add=(reason,stop,detail={})=>checks.push({frame:a.frame,priority:a.priority,reason,stop,...detail});
    for(const cue of [...Object.keys(concerns),"layers","incomplete"])
      if(b.flags.includes(cue) && !a.flags.includes(cue)) add(cue,true);
    if(b.selfIntersection && !a.selfIntersection) add("selfIntersection",true);
    if(a.ratios.some((v,i)=>v!=null && b.ratios[i]==null)) add("section",true);
    if(a.contact!==b.contact) add("contact",true,{before:a.contact,after:b.contact});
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
export function weightPlan({weightTrial:t,structure:s,scaleMm}) {
  const header={schema:1,source:s.source,point:t.point};
  if(t.blocked) return {...header,status:"blocked",reasons:t.blocked};
  const p=s.points[t.point],{frame}=s.source;
  if(!p?.experiment || !p.focus || !consistent(t,s) || !same(t.patch,transferPatch(s,p,scaleMm)))
    return {...header,status:"blocked",reasons:["changed"]};
  const basis=p.loss || p.metric==="drop"?"inward":"chord";
  const rows=t.controls.slice(0,3);
  const near=[frame-1,frame,frame+1].filter(f=>at(rows[0],f)).map(f=>response(rows,f,p,basis));
  const {sign,probes}=near.find(q=>q.frame===frame);
  const notes=new Set();
  if(!probes.every(q=>q.visible && Number.isFinite(q.envelopeMm))) notes.add("visibility");
  if(probes.some(q=>q.separate || q.shifted)) notes.add("support");
  if(!sign) return {...header,basis,near,status:"inconclusive",reasons:[...notes,"unclear"]};
  const [first,second]=t.patch.roles;
  const direction={sign,from:sign>0?second:first,to:sign>0?first:second};
  const other=near.filter(q=>q.frame!==frame);
  if(!other.length || !other.every(q=>q.sign===sign) ||
    !other.some(q=>q.probes.every(x=>x.visible && !x.separate && !x.shifted))) notes.add("neighbours");
  const index=sign>0?2:1;
  const [base]=probes, chosen=probes[index];
  const eps=at(rows[0],frame).views[p.view].mmPerPixel/2;
  if(chosen.fixedMm<0) notes.add("overshoot");
  if(chosen.envelopeMm>=base.envelopeMm || probes[3-index].envelopeMm<base.envelopeMm)
    notes.add("projection");
  else if(base.envelopeMm-chosen.envelopeMm<eps) notes.add("weak");
  const checks=watchFrames(rows[0],rows[index]);
  if(checks.some(q=>q.stop)) notes.add("regression");
  const result={...header,basis,near,direction,checks,reasons:[...notes]};
  if(notes.size) return {...result,status:"review"};
  const edits=t.patch.edits.map(({id,fraction})=>{
    const {vertex,bindM,weights}=s.vertices[id];
    const before=Object.fromEntries(weights.map(w=>[w.role,w.value]));
    return {vertex,bindM,before,fraction};
  });
  return {...result,status:"candidate",proposal:{part:s.parts[p.part],edits}};
}
