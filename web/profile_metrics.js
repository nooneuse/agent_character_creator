// SPDX-License-Identifier: Apache-2.0
// Orthographic silhouettes of a selected surface, not a depth/visibility test.
// Units are fractions of the local bone length. Intersect edges, not vertex bins.
const density = 320, radius = 160;

// Project both a newly sampled silhouette and a fixed material chord
// on the same axis. Positive points forward for legs and outward for arms.
export function profileAxis(zone,sign,angle) {
  const rad=angle*Math.PI/180, co=Math.cos(rad), si=Math.sin(rad);
  const dir=(zone==="shoulder" || zone==="elbow"?1:-1)*sign;
  return (x,z)=>dir*(co*x-si*z);
}

// A glTF primitive can share the entire POSITION accessor with its siblings.
// Mark before spatial clipping so vertices on clipped faces still count.
export function triangleVertexMask(index,count) {
  const used=new Uint8Array(count);
  if(!index) return used.fill(1,0,count-count%3);
  const end=index.count-index.count%3;
  for(let i=0;i<end;i++) used[index.getX(i)]=1;
  return used;
}

export function envelope(edges, x, y) {
  const n = 2*radius+1;
  const high = new Float64Array(n).fill(-Infinity), low = new Float64Array(n).fill(Infinity);
  const top = new Int32Array(n).fill(-1), bottom = new Int32Array(n).fill(-1);
  for (let e=0; e<edges.length; e+=2) {
    const a = edges[e], b = edges[e+1];
    const u = x[a]*density+radius, v = x[b]*density+radius;
    const first = Math.max(0,Math.ceil(Math.min(u,v))), last = Math.min(n-1,Math.floor(Math.max(u,v)));
    if (u===v) continue; // Adjacent non-parallel edges supply the endpoints.
    for (let i=first;i<=last;i++) {
      const h = y[a]+(y[b]-y[a])*((i-u)/(v-u));
      if (h>high[i]) {high[i]=h; top[i]=e;}
      if (h<low[i]) {low[i]=h; bottom[i]=e;}
    }
  }
  function sample(i, upper=true) {
    const e = (upper?top:bottom)[i];
    if (e==null || e<0) return null;
    const a = edges[e], b = edges[e+1], t = (i-radius)/density;
    return {a,b,t:(t-x[a])/(x[b]-x[a]),x:t,y:(upper?high:low)[i]};
  }
  return {high,low,sample};
}

function complete(values,from,to) {
  for(let i=from;i<=to;i++) {
    if(!Number.isFinite(values[i])) return false;
    // A jump between distant silhouettes is not a measured contour.
    if(i>from && Math.abs(values[i]-values[i-1])>.075) return false;
  }
  return true;
}

// Signed distance from chord to profile along the sampling direction.
// A steady depression can be conspicuous even when the time derivative is zero.
export function notch(profile, window, half, upper=true) {
  const y = upper?profile.high:profile.low;
  let best = -Infinity, at;
  for(let i=radius+window[0];i<=radius+window[1];i++) {
    if(!complete(y,i-half,i+half)) continue;
    if(Math.max(Math.abs(y[i-half]-y[i]),Math.abs(y[i+half]-y[i]))>4.5*half/density) continue;
    const depth = ((y[i-half]+y[i+half])/2-y[i])*(upper?1:-1);
    if(depth>best) {best=depth; at=i;}
  }
  if(at==null) return null;
  return {value:Math.max(0,best),points:[at-half,at,at+half].map(i=>profile.sample(i,upper)),
    trace:()=>contourBranches(profile,at,upper)};
}

// Walk from the measured point in both directions. Stop before any missing
// scanline or silhouette switch. These extra samples never enter the metrics.
function contourBranches(profile,at,upper) {
  return [-1,1].map(direction=>{
    let prev=profile.sample(at,upper), length=0;
    const points=[];
    for(let i=at+direction;length<.45;i+=direction) {
      const next=profile.sample(i,upper);
      if(!next || Math.abs(next.y-prev.y)>.075) break;
      length+=Math.hypot(next.x-prev.x,next.y-prev.y);
      points.push(next);
      prev=next;
    }
    return points;
  });
}

// Resample in screen space so differently foreshortened limbs get comparable
// guide lengths. Short branches end at the last real sample, never extrapolate.
export function guidePath(center,branches) {
  function walk(samples) {
    const path=[];
    let prev=center, length=0, target=22;
    for(const p of samples) {
      const d=Math.hypot(p.x-prev.x,p.y-prev.y);
      while(length+d>=target) {
        const t=(target-length)/d;
        path.push({x:prev.x+(p.x-prev.x)*t,y:prev.y+(p.y-prev.y)*t});
        if(target>=66) return path;
        target+=22;
      }
      length+=d;
      prev=p;
    }
    if(length>target-17) path.push(prev);
    return path;
  }
  return [...walk(branches[0]).reverse(),center,...walk(branches[1])];
}

// Unit tangents keep the handle long enough at the tip of a narrow fold.
// Cap it by the shorter adjacent span to avoid overshooting truncated guides.
export function guideHandles(path, measured) {
  // Use the original chord samples before 22 px resampling softens the turn.
  // Keep broad bends (>=120°) unchanged, easing into a tighter tip at 90°.
  const [start,center,end]=measured;
  const ax=start.x-center.x, ay=start.y-center.y;
  const bx=end.x-center.x, by=end.y-center.y;
  const product=Math.hypot(ax,ay)*Math.hypot(bx,by);
  const cosine=product>0 ? (ax*bx+ay*by)/product : -1;
  const sharpness=Math.max(0,Math.min(1,1+2*cosine));
  return path.map((p,i)=>{
    const a=path[i-1] || p, b=path[i+1] || p;
    const dx=b.x-a.x, dy=b.y-a.y;
    const span=Math.hypot(dx,dy);
    const left=i ? Math.hypot(p.x-a.x,p.y-a.y) : Infinity;
    const right=i+1<path.length ? Math.hypot(b.x-p.x,b.y-p.y) : Infinity;
    const tension=p===center && i>0 && i+1<path.length ? .4-.26*sharpness : .4;
    const scale=span ? Math.min(left,right)*tension/span : 0;
    return {x:dx*scale,y:dy*scale};
  });
}

// Moving toward the joint along the limb's upper edge. Also report projected
// thickness on a fixed relative station. Projection alone cannot establish volume.
export function support(profile) {
  const a = radius+58, b = radius+102, mid = radius+80;
  const {high,low,sample} = profile;
  const drop = complete(high,a,b) ? {value:high[b]-high[a],points:[sample(a),sample(b)]} : null;
  const width = Number.isFinite(high[mid]-low[mid])
    ? {value:high[mid]-low[mid],points:[sample(mid),sample(mid,false)]} : null;
  return {drop,width};
}

export const signals = {
  inner:{name:"内缘转折",level:.012}, fold:{name:"短折点",level:.005}, hollow:{name:"宽凹陷",level:.018},
  drop:{name:"近端下沉",level:.021}, narrow:{name:"投影变薄",level:.09}, jump:{name:"帧间跳变",level:.018}
};

// Preserve separate peaks through a long hold and on either side of a reversal.
// Missing frames break a run. Do not impute zero or join disconnected evidence.
export function runs(frames,metric) {
  const result=[];
  let event;
  for(const f of frames) {
    const amount=f.values[metric];
    if(amount==null || amount<signals[metric].level) {event=null; continue;}
    if(!event || f.phase!==event.phase || f.frame!==event.end+1) {
      event={metric,phase:f.phase,start:f.frame,end:f.frame,peak:f.frame,amount};
      result.push(event);
    }
    event.end=f.frame;
    if(amount>event.amount) {event.amount=amount; event.peak=f.frame;}
  }
  return result;
}

// A bounded overview per region, not a score. Keep every run for review.
export function selectEvents(track) {
  const best=(phase,metric)=>track.events.filter(e=>(!phase || e.phase===phase) && (!metric || e.metric===metric))
    .sort((a,b)=>b.amount/signals[b.metric].level-a.amount/signals[a.metric].level)[0];
  const slots=track.zone==="hip"
    ? [["停留后段","drop"],["起身半程","fold"],["近站立","fold"]]
    : [[null,"fold"],[null,"inner"],[null,"narrow"]];
  const picks=slots.map(([phase,metric])=>best(phase,metric)).filter(Boolean);
  for(const metric of ["hollow","jump","fold"]) {
    if(picks.length>=slots.length) break;
    const event=best(null,metric);
    if(event && !picks.includes(event)) picks.push(event);
  }
  return picks;
}

export function profileShot(mode,track,frame) {
  return {mode,region:track.region,frame,angle:track.angle,tilt:0,physics:false,
    start:Math.max(0,frame-3),end:Math.min(track.frames.length-1,frame+3),crop:{zoom:1,x:0,y:0}};
}

export function timelineRows(tracks) {
  return tracks.flatMap(track=>Object.keys(signals)
    .filter(key=>key==="drop"?track.zone==="hip":key!=="inner" || track.zone!=="hip")
    .map(key=>({track,key})));
}

export function timelineX(frame,count) {
  return 320+Math.round(1200*frame/count);
}

export function timelineHit(rows,x,y) {
  const row=rows[Math.floor((y-88)/26)];
  const count=row?.track.frames.length;
  if(!count || !(x>=timelineX(0,count) && x<timelineX(count,count))) return;
  // Match the painted half-open intervals even after CSS scaling.
  let frame=0,end=count;
  while(end-frame>1) {
    const mid=Math.floor((frame+end)/2);
    if(timelineX(mid,count)<=x) frame=mid;
    else end=mid;
  }
  return {...row,frame};
}
