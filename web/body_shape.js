// SPDX-License-Identifier: Apache-2.0
import { traceCurve } from "./body_curves.js";
import { envelope } from "./profile_metrics.js";

// Transient chord readings for comparing the shared part of two branches.
// Reports only need the peak and the interval of valid chord centres.
const profile=Symbol("chord heights");
const lostWindow="原凹陷测窗缺失";
const covers=(branch,i)=>Number.isInteger(i) && branch.window[0]<=i && i<=branch.window[1];

function sharedDent(branch,other) {
  if (covers(other,branch.peak)) return branch.dentMm;
  let max=0;
  for (const [p,h] of branch[profile] || []) if (covers(other,p)) max=Math.max(max,h);
  return max;
}

// Bend plane, in units of the rest diameter. Split the inner contour
// at its actual turn. A normal V must never count as a dent in a branch.
export function bendShape(edges,x,y,base,angle) {
  if (!(base.width>0 && base.low<0 && base.high>0 && angle>=30 && angle<=147))
    return {missing:"静置截线或屈曲角不足"};
  const scale=2*base.width;
  const {high,low}=envelope(edges,y.map(v=>v/scale),x.map(v=>v/scale));
  // envelope spans two diameters, with 160 intervals per diameter.
  const density=high.length-1,mid=density/2;
  const reach=Math.round(density/8),halfChord=Math.round(.06875*density);
  let inner=mid, outer=mid;
  for (let i=mid-reach;i<=mid+reach;i++) {
    if (!Number.isFinite(high[i]-low[i])) return {missing:"肘膝中心截线缺失"};
    if (high[i]<high[inner]) inner=i;
    if (low[i]<low[outer]) outer=i;
  }
  if (Math.abs(inner-mid)===reach) return {missing:"内折在测窗边缘"};
  if (Math.abs(outer-mid)===reach) return {missing:"外尖在测窗边缘"};
  const branches=[],curves=[];
  for (const [points,turn,sign] of [[high,inner,1],[low,outer,-1]]) {
    for (const direction of [-1,1]) {
      const at=d=>points[turn+direction*d];
      const heights=new Map();
      const grid=d=>turn-mid+direction*d;
      let dent=0, peak=0;
      let end=Math.min(Math.round(.38*density),mid-10-Math.abs(turn-mid));
      for (let d=1;d<=end;d++) {
        if (!Number.isFinite(at(d)) || Math.abs(at(d)-at(d-1))>.04) {end=d-1;break;}
      }
      if (end<2*halfChord+6) return {missing:"轮廓不连续或有遮挡切换"};
      // Perpendicular distance to a local chord, on one branch only.
      for (let d=halfChord+1;d<=end-halfChord;d++) {
        const a=at(d-halfChord), b=at(d+halfChord);
        const h=sign*((a+b)/2-at(d))/Math.hypot(1,(b-a)*density/(2*halfChord));
        heights.set(grid(d),Math.max(0,h)*scale*1000);
        if (h>dent) {dent=h;peak=d;}
      }
      const window=[grid(halfChord+1),grid(end-halfChord)].sort((a,b)=>a-b);
      const mm=scale*1000;
      const curve=traceCurve(Array.from({length:end+1},(_,d)=>[d*mm/density,sign*at(d)*mm]),.25*mm);
      curves.push(curve);
      branches.push({samples:end,window,peak:peak ? grid(peak) : null,[profile]:heights,
        dentMm:dent*scale*1000,offsetMm:direction*peak*scale*1000/density});
    }
  }
  const mm=scale*1000;
  // The two adjoining segments define an opening. A hollow centre can
  // coexist with a healthy span. Record the two sides independently.
  const recess=((high[inner-reach]+high[inner+reach])/2-high[inner])*mm;
  const prominence=((low[outer-reach]+low[outer+reach])/2-low[outer])*mm;
  const half=angle*Math.PI/360;
  return {angle,curves,dentMm:Math.max(...branches.map(b=>b.dentMm)),recessMm:recess,tipMm:prominence,
    inside:high[inner]*scale/base.high, outside:low[outer]*scale/base.low,
    inset:recess/(.125*mm*Math.tan(half)),branches};
}

// Follow the same front panel in rib coordinates, including oblique
// pairs which can rotate flat without ever reversing vertical order.
export function panelShape(pairs,rotation) {
  const columns=new Map();
  for (const {a,b,column} of pairs) {
    const ref=b.rest.clone().sub(a.rest).applyQuaternion(rotation);
    const span=ref.length();
    if (!(span>1e-6)) continue;
    const v=b.now.clone().sub(a.now);
    const error=v.distanceTo(ref)/span;
    if (!Number.isFinite(error)) return {missing:"衣片坐标无效"};
    if (error>(columns.get(column)?.error ?? -1))
      columns.set(column,{column,error,ratio:v.length()/span});
  }
  const rows=[...columns.values()].sort((a,b)=>b.error-a.error);
  if (rows.length<2) return {missing:"胸廓同片纵列不足"};
  return {drift:rows[1].error,worst:rows[0],columns:rows.length};
}

// Keep the evidence separate. Limits are prompts for replay and guards on
// automated edits, never a score or a licence to flatten a natural fold.
export function shapeFlags(region,r) {
  const s=r?.shape;
  if (!s || s.missing) return [s?.missing || "形态缺测"];
  if (region==="chest") return s.drift>.34 ? ["胸廓前片偏离"] : [];
  const flags=[];
  if (s.dentMm>.02*r.restMm) flags.push("转折旁局部内陷");
  if (s.inside<.86 && s.inset>1.6) flags.push("内折过深");
  if (s.outside<.80) flags.push("外缘承托不足");
  if (s.angle>=60 && s.tipMm<.015*r.restMm) flags.push("外尖偏平");
  return flags;
}

export function shapeText(region,r) {
  const s=r?.shape;
  if (!s || s.missing) return s?.missing || "形态缺测";
  if (region==="chest") return s.columns+" 列，第二大相对偏移 "+Math.round(100*s.drift)+"%";
  return "内外承托相对静置 "+Math.round(s.inside*100)+"% / "+Math.round(s.outside*100)+
    "%，内折深度 "+s.recessMm.toFixed(1)+" mm，外尖突出 "+s.tipMm.toFixed(1)+
    " mm，内缘近端 / 远端、外缘近端 / 远端内陷 "+s.branches.map(b=>b.dentMm.toFixed(1)).join(" / ")+" mm";
}

export function shapeWarnings(region,before,after) {
  const a=before?.shape,b=after?.shape;
  if (!a || !b || a.missing || b.missing) return ["形态缺测"];
  const prior=shapeFlags(region,before);
  const flags=shapeFlags(region,after).filter(f=>!prior.includes(f));
  if (region==="chest") {
    if (b.drift>.34 && b.drift>a.drift+.04) flags.push("胸前形变加剧");
    return flags;
  }
  if (b.inside<a.inside-.08 && b.inset>1.6) flags.push("内折加深");
  if (b.outside<a.outside-.08 && b.outside<.9) flags.push("外缘变薄");
  if (b.tipMm<a.tipMm-.02*before.restMm) flags.push("外尖变平");
  const threshold=.02*before.restMm;
  for (const [i,u] of a.branches.entries()) {
    const v=b.branches[i];
    if (u.dentMm>threshold && !covers(v,u.peak)) flags.push(lostWindow);
    // Only compare chords present in both projections. A newly exposed
    // dent outside the shared interval also needs an independent look.
    if (v.dentMm>threshold && !covers(u,v.peak)) flags.push("新增测区有凹陷");
    if (sharedDent(v,u)>Math.max(threshold,sharedDent(u,v)+.012*before.restMm)) flags.push("分支出现新凹陷");
  }
  return [...new Set(flags)];
}

export function shapeState(flags) {
  return flags.some(f=>["形态缺测",lostWindow,"新增测区有凹陷"].includes(f)) ? "unknown":"risk";
}

export function shapeConcern(a,b,required) {
  if (a.missing && b.missing && !required) return null;
  const flags=shapeWarnings(a.region,a,b);
  if (!flags.length) return null;
  const reasons=[...flags,a.shape?.missing,b.shape?.missing].filter(Boolean);
  return {region:a.region,frame:a.frame,kind:"shape",state:shapeState(flags),
    sideIssue:[...new Set(reasons)].join("、")};
}

// Every model contributes its own extrema. Do not pair sides by time:
// a one-handed wave can occur well after the other arm's worst frame.
export function shapeFrames(reports,focus) {
  const keys=new Map();
  const add=(region,kind,frame)=>{
    if (Number.isInteger(frame)) keys.set([region,kind,frame].join("/"),{region,kind,frame});
  };
  for (const {tracks} of reports) for (const t of tracks) {
    if (!["width","support"].includes(t.kind) && !(t.kind==="order" && t.region==="chest")) continue;
    add(t.region,t.kind,t.peak?.frame);
    add(t.region,t.kind,t.flexion?.frame);
    for (const e of t.events || []) if (e.peak.level===2) add(t.region,t.kind,e.peak.frame);
    for (const f of focus) if (f.region===t.region) add(t.region,t.kind,f.frame);
  }
  return [...keys.values()];
}

// A guard on the requested repair only. Never override the existing
// cross-pose, edge stretch and fixed influence checks to win this test.
export function targetStops(region,r) {
  if (!r?.shape || r.shape.missing) return ["目标形态缺测"];
  const flags=shapeFlags(region,r).filter(f=>f!=="转折旁局部内陷");
  if (region==="chest") return flags;
  const s=r.shape;
  if (s.inside<.88 || s.outside<.82 || s.inset>1.72) flags.push("内外转折未恢复");
  if (s.branches.some(t=>t.dentMm>.032*r.restMm)) flags.push("转折旁深坑");
  return flags;
}

// Keep an independent replay for each side, even when the other limb
// dominated the short queue. Do not infer a missing side by symmetry.
export function bilateralReviews(reports,model) {
  const entries=[];
  for (const area of ["Shoulder","Elbow","Hip","Knee"]) for (const side of ["left","right"]) {
    const region=side+area;
    const rows=reports.flatMap(r=>(r.shapes?.[model] || []).filter(s=>s.region===region)
      .map(s=>({...s,job:r.id})));
    const measured=rows.filter(s=>!s.missing && Number.isFinite(s.value));
    const best=measured.sort((a,b)=>b.level-a.level || a.value-b.value)[0];
    const bend=area==="Elbow" || area==="Knee";
    const complete=c=>Number.isFinite(c?.spanMm) && !c.missing;
    const curves=rows.filter(({shape})=>shape?.curves?.length===(bend?4:1) && shape.curves.every(complete));
    const references=bend ? null : rows.filter(({shape})=>complete(shape?.curves?.[0]?.reference)).length;
    const structure=rows.filter(r=>Number.isFinite(r.value)).length;
    const coverage={total:rows.length,structure,curves:curves.length,references};
    entries.push({region,coverage,samples:measured.length,missing:rows.length-measured.length,
      pick:best && {job:best.job,frame:best.frame,level:best.level,flags:best.flags,value:best.value}});
  }
  return entries;
}
