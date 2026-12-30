// SPDX-License-Identifier: Apache-2.0
import { envelope } from "./profile_metrics.js";

// One continuous projected branch in mm. Increasing x follows the branch,
// increasing y points out of the body. Never interpolate across a missing edge.
export function traceCurve(points, span, centre=null) {
  const missing={missing:"连续弧长不足或投影断开"};
  if (!(span>0 && Number.isFinite(span)) || points.length<5) return missing;
  const arc=[0];
  for (let i=0;i<points.length;i++) {
    const [x,y]=points[i];
    if (!Number.isFinite(x+y)) return missing;
    if (!i) continue;
    const [u,v]=points[i-1], d=Math.hypot(x-u,y-v);
    if (x<=u || d>span/6) return missing;
    arc.push(arc[i-1]+d);
  }
  const start=centre===null ? 0 : arc[centre]-span/2;
  if (!Number.isFinite(start) || start < -1e-6 || arc.at(-1)<start+span-1e-6) return missing;
  // Equal arc steps keep a near-vertical limb from dominating the result.
  const n=32, samples=[];
  let j=1;
  for (let i=0;i<=n;i++) {
    const t=Math.min(arc.at(-1),Math.max(0,start+span*i/n));
    while (j<arc.length-1 && arc[j]<t) j++;
    const w=(t-arc[j-1])/(arc[j]-arc[j-1]);
    samples.push(points[j].map((v,k)=>points[j-1][k]*(1-w)+v*w));
  }
  const angle=(a,b)=>Math.atan2(b[1]-a[1],b[0]-a[0])*180/Math.PI;
  function sag(a,b,c) {
    const x=c[0]-a[0],y=c[1]-a[1];
    return (x*(b[1]-a[1])-y*(b[0]-a[0]))/Math.hypot(x,y);
  }
  let hollowMm=0,crestMm=0,jumpDeg=0,turnDeg=0,reversals=0,last=0;
  for (let i=4;i<=n-4;i++) {
    const a=samples[i-4], b=samples[i], c=samples[i+4];
    const h=sag(a,b,c), delta=angle(a,b)-angle(b,c);
    hollowMm=Math.max(hollowMm,-h);
    crestMm=Math.max(crestMm,h);
    jumpDeg=Math.max(jumpDeg,Math.abs(delta));
    if (i%4) continue;
    turnDeg+=Math.abs(delta);
    if (Math.abs(delta)<3) continue;
    if (last*delta<0) reversals++;
    last=delta;
  }
  return {spanMm:span,hollowMm,crestMm,jumpDeg,turnDeg,reversals,
    concentration:turnDeg>1 ? Math.min(1,jumpDeg/turnDeg) : 0,
    bowMm:sag(samples[0],samples[n/2],samples[n]),
    entryDeg:angle(samples[0],samples[4]),exitDeg:angle(samples[n-4],samples[n])};
}

// Projection overlap is not a mesh connection. Flood only the component
// containing the original landmark, after filtering out secondary layers.
export function rootEdges(root,adjacent,near,distance,primary) {
  const accepts=p=>primary(p) && (p.region===root.id || p.region===adjacent.id && near(p));
  const inside=adjacent.edges.filter(({a,b})=>a.region===adjacent.id && b.region===adjacent.id);
  const edges=[...root.edges,...inside].filter(({a,b})=>a.part===b.part && accepts(a) && accepts(b));
  const links=new Map();
  let anchor;
  for (const {a,b} of edges) for (const [p,q] of [[a,b],[b,a]]) {
    if (!links.has(p)) links.set(p,[]);
    links.get(p).push(q);
    if (p.region===root.id && (!anchor || distance(p)<distance(anchor))) anchor=p;
  }
  if (!anchor) return [];
  const reached=new Set([anchor]);
  for (const p of reached) for (const q of links.get(p)) reached.add(q);
  return edges.filter(e=>reached.has(e.a));
}

// The origin follows the same rest landmark. A moving maximum could
// jump to the next bulge and conceal a notch at the original landmark.
export function crestCurve(edges,x,y,span) {
  const width=span*1.6;
  const {high}=envelope(edges,x.map(a=>a/width),y.map(b=>b/width));
  const n=high.length-1;
  // Stop each side independently. Missing edges beyond the two half-arcs
  // are irrelevant, but neither half can borrow length from the other.
  const step=width/n, mid=n/2;
  const half=dir=>{
    const rows=[];
    let length=0;
    for (let d=1;d<=mid && length<span/2-1e-6;d++) {
      const i=mid+dir*d;
      length+=Math.hypot(step,(high[i]-high[i-dir])*width);
      rows.push([dir*d*step,high[i]*width]);
    }
    return rows;
  };
  const left=half(-1), right=half(1);
  return traceCurve([...left.reverse(),[0,high[mid]*width],...right],span,left.length);
}

// Replay cues, not targets for a sculpt. A naturally flat or concave
// rest panel is not required to become convex. Bend measurements never cross
// the vertex between halves, so a sharp hinge is allowed.
function labelsFor(region) {
  return /Elbow$|Knee$/.test(region) ? ["内近","内远","外近","外远"] : [region==="chest"?"胸前":"外缘"];
}

function measured(c,bend) {
  return !!(c && !c.missing && (bend || c.reference && !c.reference.missing));
}

// Both solo replay and pairwise checks use these exact per-branch cues.
function branchFlags(c,bend,label) {
  const ref=c.reference, flags=[];
  const convex=ref && ref.bowMm>.03*ref.spanMm && ref.hollowMm<.005*ref.spanMm;
  if (convex && (c.bowMm<0 || c.hollowMm>ref.hollowMm+.004*c.spanMm))
    flags.push(label+"原凸弧反凹");
  if (bend && c.hollowMm>.012*c.spanMm && c.reversals) flags.push(label+"支线反折");
  if (c.jumpDeg>Math.max(18,(ref?.jumpDeg || 0)+9) && (c.concentration>.56 || c.reversals>=2))
    flags.push(label+"转折集中");
  return flags;
}

export function curveCues(region,shape) {
  const labels=labelsFor(region), bend=labels.length>1;
  const flags=[], notes=[];
  for (const [i,label] of labels.entries()) {
    const c=shape?.curves?.[i];
    if (!measured(c,bend)) {
      flags.push(label+"弧线缺测");
      continue;
    }
    notes.push(label+"反凹 "+c.hollowMm.toFixed(2)+" mm / 转角 "+Math.round(c.jumpDeg)+"°");
    flags.push(...branchFlags(c,bend,label));
  }
  return {flags,text:notes.join("，")};
}

const tiers=["P00","P0","P1","P2"];
export const firstPriority=(...values)=>tiers.find(p=>values.includes(p));
export function replayPriority(explicit,target,pinned,neighbour) {
  const fallback=target ? "P0" : neighbour ? "P1" : "P2";
  const protectedPose=pinned && !tiers.includes(explicit) ? "P0" : explicit;
  return firstPriority(protectedPose,fallback);
}

// A gain on one branch must never hide a loss on another. Unobserved
// original panels can become measurable again when a fold is unwrapped.
export function curveChanges(region,a,b,required=false) {
  const previous=a?.curves || [], next=b?.curves || [];
  const labels=labelsFor(region), bend=labels.length>1;
  const flags=[];
  for (const [i,label] of labels.entries()) {
    const x=previous[i],y=next[i];
    if (!measured(y,bend)) {
      if (required || measured(x,bend)) flags.push(label+"弧线缺测");
      continue;
    }
    if (!measured(x,bend)) {
      flags.push(label+"原稿缺测，恢复可测，改善程度待确认");
      continue;
    }
    const prior=branchFlags(x,bend,label);
    flags.push(...branchFlags(y,bend,label).filter(f=>!prior.includes(f)));
    if (Math.abs(x.spanMm-y.spanMm)>.02*x.spanMm) flags.push(label+"弧长不可比");
    else {
      if (y.hollowMm>x.hollowMm+.006*x.spanMm) flags.push(label+"反凹加深");
      if (y.jumpDeg>Math.max(18,x.jumpDeg+9) && y.concentration>x.concentration+.1)
        flags.push(label+"切向突变");
      if (x.bowMm>.015*x.spanMm && y.bowMm<-.01*y.spanMm) flags.push(label+"凸弧反转");
    }
  }
  return flags;
}
