// SPDX-License-Identifier: Apache-2.0
// All spans are fractions of arc length. The cutoffs locate places worth
// looking at. They do not rate a hairstyle or prescribe a smoothing operation.
import {requireValue as check} from "../web/part_glb.mjs";

const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const add=(a,b)=>a.map((v,i)=>v+b[i]);
const mul=(a,k)=>a.map(v=>v*k);
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const cross=([x,y,z],[u,v,w])=>[y*w-z*v,z*u-x*w,x*v-y*u];
const len=v=>Math.hypot(...v);
const unit=v=>mul(v,1/(len(v)||1));
const degrees=180/Math.PI;
const angle=(a,b)=>len(a) && len(b) ? degrees*Math.acos(Math.max(-1,Math.min(1,dot(unit(a),unit(b))))) : 0;
const spans=[.025,.06,.12];

function path(points) {
  check(points.length>=3 && points.length<=16384 && points.every(p=>Array.isArray(p) &&
    p.length===points[0].length && [2,3].includes(p.length) && p.every(Number.isFinite)),
  "走势需要至少三个有效的有序点。");
  const arc=[0];
  for (let i=1;i<points.length;i++) {
    const length=len(sub(points[i],points[i-1]));
    check(length>0 && Number.isFinite(length),"路径相邻点重合或距离无效。");
    arc.push(arc.at(-1)+length);
  }
  const length=arc.at(-1), stations=arc.map(d=>d/length);
  // Include the actual knots so sparse cage corners don't fall between samples.
  const probes=[...new Set([...stations,...Array.from({length:127},(_,i)=>(i+1)/128)])];
  function interval(t) {
    let lo=0,hi=stations.length-1;
    while (lo+1<hi) {
      const mid=(lo+hi)>>1;
      if (stations[mid]<t) lo=mid;
      else hi=mid;
    }
    return lo;
  }
  function at(t,values=points) {
    const lo=interval(t), k=(t-stations[lo])/(stations[lo+1]-stations[lo]);
    return add(mul(values[lo],1-k),mul(values[lo+1],k));
  }
  return {length,stations,probes,interval,at};
}

// Compare each local turn with one over twice the span. On a circular arc the
// angle doubles, at a corner it stays nearly constant. Keep only local peaks.
function peaks(line,signal,minimum=0) {
  const found=[];
  for (const u of line.probes) {
    for (const span of spans) {
      const h=Math.max(span,minimum/line.length);
      if (u<2*h || u>1-2*h) continue;
      const event=signal(u,h);
      if (event) found.push({u,span:h,point:line.at(u),...event});
    }
  }
  const out=[];
  for (const p of found.sort((a,b)=>b.excess-a.excess || a.span-b.span)) {
    if (out.some(q=>Math.abs(q.u-p.u)<Math.max(.045,q.span,p.span))) continue;
    const {excess,...hint}=p;
    out.push(hint);
  }
  return out.sort((a,b)=>a.u-b.u);
}

function turn(deg,wide,limit) {
  const excess=2*deg-wide;
  if (deg>=limit && excess>Math.max(14,deg*.6)) return {degrees:deg,wideDegrees:wide,excess};
}

// On coarse cages a regular arc is a polygon. Compare signed circumcircle
// curvature at adjacent knots so its evenly spaced turns do not all light up.
function uniformArc(points,line) {
  const xyz=points.map(p=>p.length===2?[...p,0]:p);
  const k=xyz.map((p,i)=>{
    if (!i || i===xyz.length-1) return null;
    const a=sub(p,xyz[i-1]),b=sub(xyz[i+1],p), chord=len(add(a,b));
    return chord ? mul(cross(unit(a),unit(b)),2/chord) : null;
  });
  return u=>{
    const j=line.interval(u),i=u-line.stations[j]<line.stations[j+1]-u?j:j+1;
    const near=[k[i-1],k[i+1]].filter(Boolean);
    return k[i] && near.length && near.every(q=>len(sub(k[i],q))<.18*len(k[i]));
  };
}

export function bends(points,minimum=0) {
  const line=path(points);
  const steady=uniformArc(points,line);
  const hints=peaks(line,(u,h)=>{
    const p=line.at(u);
    const change=d=>angle(sub(p,line.at(u-d)),sub(line.at(u+d),p));
    const candidate=turn(change(h),change(2*h),26);
    if (candidate && !steady(u)) return candidate;
  },minimum);
  return {length:line.length,hints};
}

function sizeChanges(line,values) {
  const floor=Math.max(...values.map(v=>v[0]))*.1;
  return peaks(line,(u,h)=>{
    const w=line.at(u,values)[0];
    const a=line.at(u-h,values)[0],b=line.at(u+h,values)[0];
    const scale=Math.max(floor,w,a,b);
    const gap=Math.abs(a+b-2*w);
    const wide=Math.abs(line.at(u-2*h,values)[0]+line.at(u+2*h,values)[0]-2*w);
    // Linear taper vanishes in the second difference. A smooth quadratic
    // has four times the difference at the larger scale.
    if (gap>.24*scale && wide<2.55*gap) return {before:a,at:w,after:b,excess:gap/scale};
  });
}

// Compare section directions after transporting one to the other's tangent.
// A plain bend without roll must not be diagnosed as a twist.
function roll(a,b,x,y) {
  const v=cross(a,b), c=dot(a,b);
  if (c<-.999999) return null;
  const moved=add(add(x,cross(v,x)),mul(cross(v,cross(v,x)),1/(1+c)));
  return angle(moved,y);
}

export function analyzeCage({form,rows,profile}) {
  const lock=form==="lock", bevel=profile==="bevel";
  const count=bevel?10:lock?6:5;
  check((lock || form==="sheet" && !bevel) && Array.isArray(rows) && rows.length>=3 && rows.length<=4096 &&
    rows.every(row=>Array.isArray(row) && row.length===count &&
      row.every(p=>Array.isArray(p) && p.length===3 && p.every(Number.isFinite))),
  "请提供 3～4096 排放样截面，发片每排 5 点，普通发束 6 点，bevel 发束 10 点。");
  const ridge=bevel?3:2, rightEdge=bevel?6:4, back=bevel?8:5;
  const center=rows.map(r=>mul(add(r[0],r[rightEdge]),.5)), line=path(center);
  const widths=rows.map(r=>sub(r[rightEdge],r[0]));
  const depth=rows.map((r,i)=>{
    const d=sub(r[ridge],lock?r[back]:center[i]), width=unit(widths[i]);
    return [len(sub(d,mul(width,dot(width,d))))];
  });
  check(widths.every(w=>len(w)>0),"有截面左右边重合。");
  const hints=[];
  function collect(channel,events) {
    for (const e of events) hints.push({channel,...e});
  }
  collect("center",bends(center).hints);
  for (const [index,channel] of [[0,"left"],[rightEdge,"right"],[ridge,"ridge"]]) {
    collect(channel,bends(rows.map(row=>row[index])).hints);
  }
  collect("width",sizeChanges(line,widths.map(w=>[len(w)])));
  collect("depth",sizeChanges(line,depth));

  function frame(t,d) {
    const tangent=unit(sub(line.at(t+d),line.at(t-d))), w=line.at(t,widths);
    return [tangent,unit(sub(w,mul(tangent,dot(tangent,w))))];
  }
  collect("twist",peaks(line,(u,h)=>{
    function change(d) {
      const [a,x]=frame(u-d,h/2),[b,y]=frame(u+d,h/2);
      return roll(a,b,x,y);
    }
    const deg=change(h/2),wide=change(1.5*h);
    if (deg!=null && wide!=null) return turn(deg,wide,35);
  }));

  // Look across the surface too. A pinched interior control row may leave
  // both edges, the ridge and even the total thickness unchanged.
  // Bevel rows follow the closed perimeter, including the last strip back to 0.
  for (let j=0;j<(bevel?count:rightEdge);j++) {
    const left=rows.map(r=>r[j]),right=rows.map(r=>r[(j+1)%count]);
    const steady=uniformArc(left.map((l,i)=>mul(add(l,right[i]),.5)),line);
    collect("strip"+(j+1),peaks(line,(u,h)=>{
      const p=t=>mul(add(line.at(t,left),line.at(t,right)),.5);
      const across=sub(line.at(u,right),line.at(u,left));
      const a=p(u);
      function change(d) {
        return angle(cross(across,sub(a,p(u-d))),cross(across,sub(p(u+d),a)));
      }
      const hint=turn(change(h),change(2*h),32);
      if (hint && !steady(u)) return {...hint,point:a,axis:"along"};
      // A raised interior rail can rotate the section normal and then return
      // while the centre and the two adjacent longitudinal tangents barely move.
      const tangent=sub(p(u+h),p(u-h));
      const normal=t=>cross(sub(line.at(t,right),line.at(t,left)),tangent);
      const delta=d=>angle(normal(u),add(unit(normal(u-d)),unit(normal(u+d))));
      const tilt=turn(delta(h),delta(2*h),28);
      if (tilt) return {...tilt,point:a,axis:"across"};
    }));
  }
  return {length:line.length,hints};
}
