// SPDX-License-Identifier: Apache-2.0
// Intersect the original indexed edges with parallel cuts. The resulting
// span is a projection, not a cross-sectional area or a volume.
export function sectionWidths(edges, x, y, step=0) {
  const radius=step>0 ? 2 : 0;
  const bins=Array.from({length:2*radius+1},(_,i)=>({
    at:(i-radius)*step, low:Infinity, high:-Infinity, count:0,
  }));
  for (let e=0;e<edges.length;e+=2) {
    const a=edges[e], b=edges[e+1], u=y[a], v=y[b];
    if (u===v) continue;
    for (let i=0;i<bins.length;i++) {
      const bin=bins[i];
      if ((u<bin.at && v<bin.at) || (u>bin.at && v>bin.at)) continue;
      const t=(bin.at-u)/(v-u), value=x[a]+(x[b]-x[a])*t;
      if (value<bin.low) {bin.low=value; bin.outside=e;}
      if (value>bin.high) {bin.high=value; bin.inside=e;}
      bin.count++;
    }
  }
  if (!bins.every(b=>b.count>=3 && Number.isFinite(b.high-b.low) && b.high-b.low>1e-7)) return null;
  for (const bin of bins) bin.width=bin.high-bin.low;
  return bins;
}

// Exclude secondary-driven layers only from thickness and trunk order.
// Keep measuring their edges and contacts as part of the visible outfit.
export const bodyLayer=p=>(p.secondary ?? 0)<.02;

// Points already have relative anatomical coordinates. Use the same
// primitive and the same signed side throughout a vertical track. Never
// choose the next sample in a bent pose (a hand may cover the torso).
export function trunkPairs(points) {
  const pairs=[], used=new Set();
  for (const panel of ["front","back","left","right"]) {
    const flank=panel==="left" || panel==="right";
    const sign=panel==="back" || panel==="right" ? -1 : 1;
    const columns=flank ? [-.055,.005,.065] : [-.8,-.55,-.3,-.1,.1,.3,.55,.8];
    const surface=points.filter(p=>bodyLayer(p) && p.h>.09 && p.h<.94 && Math.abs(p.x)<1.5 &&
      (flank ? sign*p.x>.4 : sign*p.z>.045));
    for (const column of columns) {
      const strip=surface.filter(p=>Math.abs((flank?p.z:p.x)-column)<(flank?.036:.135));
      const pick=h=>{
        let best=null, min=Infinity;
        for (const p of strip) {
          if (Math.abs(p.h-h)>.044 || (!flank && column*p.x<=0)) continue;
          const along=(p.h-h)/.044, across=((flank?p.z:p.x)-column)/(flank?.036:.135);
          const depth=(flank?p.x*.25:p.z)*sign;
          const cost=along*along+across*across-2*depth;
          if (cost<min) {best=p;min=cost;}
        }
        return best;
      };
      for (let i=0;i<=12;i++) {
        const h=.14+.05*i;
        const a=pick(h), b=pick(h+.11);
        if (!a || !b || a.part!==b.part || b.h-a.h<.064 ||
            Math.abs(a.z-b.z)>.16 || Math.abs(a.x-b.x)>.24) continue;
        const key=[a.part.id,a.i,b.i,panel].join("/");
        if (used.has(key)) continue;
        used.add(key);
        const upper=(a.h+b.h)/2>.48;
        const region=flank ? panel+"Flank" : panel==="front" ?
          (upper?"chest":"abdomen") : (upper?"back":"waist");
        const slope=Math.abs(flank ? a.x-b.x : a.z-b.z)/(b.h-a.h);
        pairs.push({a,b,upper,region,panel,column,slope});
      }
    }
  }
  return pairs;
}

// Keep the raw minimum, but an oblique line must not displace an
// independently corroborated reversal. Count distinct columns only.
export function trunkOrder(tracks,rib,lumbar,aspect) {
  const columns=new Set();
  let extreme, supported;
  for (const pair of tracks) {
    const {a:{now:a},b:{now:b},length,upper,panel}=pair;
    const project=axis=>((b.x-a.x)*axis.x+(b.y-a.y)*axis.y+(b.z-a.z)*axis.z)/length;
    const value=project(upper?rib:lumbar), alternate=project(upper?lumbar:(rib || lumbar));
    if (value<(extreme?.value ?? Infinity)) extreme={pair,value,alternate};
    const slope=pair.slope*(panel==="front" || panel==="back" ? 1 : aspect);
    if (value<.35 && slope<.5 && alternate<.42) {
      columns.add(pair.column);
      if (!supported || value<supported.value) supported={pair,value,alternate};
    }
  }
  if (!extreme) return;
  const best=supported && cueLevel(supported.pair.region,"order",supported.value,columns.size)===2
    ? supported : extreme;
  return {...best,confirmations:best.pair===supported?.pair?columns.size:0,
    extreme:best.pair!==extreme.pair?extreme:undefined};
}

// One extremum per frame per independently interpretable signal. Keep
// single-frame events and gaps. Never bridge an unmeasured interval.
export const cues={
  width:{label:"关节中心收窄",low:true},
  order:{label:"上下间距缩短或反转",low:true},
  support:{label:"外缘承托减弱",low:true},
  gap:{label:"跨件同位点分开"},
  stretch:{label:"采样边拉长"},
  squeeze:{label:"采样边缩短",low:true},
  layerStretch:{label:"附加骨区域拉长"},
  layerSqueeze:{label:"附加骨区域缩短",low:true},
};

// A UV seam can have duplicate vertices that win different samples on
// the two sides. Group the same physical anchor within 0.1 mm for display
// only. All original indices, sides and times remain in the action report.
export function seamAnchor(a,b) {
  const parts=[a.part.id,b.part.id].sort();
  const xyz=["x","y","z"].map(k=>Math.round((a.rest[k]+b.rest[k])*5000));
  return [...parts,...xyz].join("/");
}

export function moreExtreme(kind, a, b) {
  return cues[kind].low ? a<b : a>b;
}

// A large, isolated spike anywhere on the figure deserves an early look.
// Ratios on tiny triangles alone stay out of the urgent queue.
export function edgeAlert(kind,value,confirmations,displacement) {
  return (displacement>.22 || displacement>.13 && confirmations>=2) &&
    (kind==="stretch" && value>4 || kind==="squeeze" && value<.13);
}

export function cueLevel(region,kind,value,confirmations=1,displacement=0) {
  // Triage thresholds only. A normal inner fold, layered garment or even
  // one long triangle can trigger an inspection. Never infer acceptance.
  if (kind==="layerStretch" || kind==="layerSqueeze") {
    const type=kind==="layerStretch"?"stretch":"squeeze";
    return Math.min(1,cueLevel(region,type,value,confirmations,displacement));
  }
  if (kind==="width") {
    const elbow=region.endsWith("Elbow");
    if (value<.56 || (value<(elbow?.76:.68) && confirmations>=3)) return 2;
    return value<(elbow?.83:.76) ? 1 : 0;
  }
  if (kind==="order") {
    if (value<.25 && confirmations>=2) return 2;
    return value<.42 ? 1 : 0;
  }
  if (kind==="support") return value<.50 && confirmations>=2 ? 2 : value<.68 ? 1 : 0;
  if (kind==="gap") return value>.08 || value>.016 && confirmations>=2 ? 2 : value>.006 ? 1 : 0;
  if (edgeAlert(kind,value,confirmations,displacement)) return 2;
  if (confirmations<2 && displacement<.035) return 0;
  if (kind==="stretch") return value>2.1 ? 1 : 0;
  if (kind==="squeeze") return value<.38 ? 1 : 0;
  return 0;
}

export function stream(region, kind, sample) {
  const events=[], missing={};
  let active=null, peak=null, flexion, measured=0;
  function read(frame) {
    const result=sample();
    if (!Number.isFinite(result?.value)) {
      const reason=result?.reason || "缺测";
      missing[reason]=(missing[reason]||0)+1;
      active=null;
      return;
    }
    const {value,confirmations}=result;
    measured++;
    if (kind==="width" && result.angle>(flexion?.angle ?? 0)) flexion={frame,angle:result.angle};
    const level=cueLevel(region,kind,value,confirmations,result.displacement);
    const record=()=>({frame,level,...result});
    if (!peak || moreExtreme(kind,value,peak.value)) peak=record();
    if (!level) {active=null;return;}
    if (!active || frame!==active.end+1) {
      active={start:frame,end:frame,peak:record()};
      events.push(active);
    }
    active.end=frame;
    if (level>active.peak.level || (level===active.peak.level && moreExtreme(kind,value,active.peak.value)))
      active.peak=record();
  }
  return {region,kind,read,report:()=>({region,kind,measured,missing,peak,events,...(flexion?{flexion}:{})})};
}
