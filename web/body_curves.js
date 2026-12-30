// SPDX-License-Identifier: Apache-2.0
// One continuous projected branch in mm. Increasing x follows the branch,
// increasing y points out of the body. Never interpolate across a missing edge.
export function traceCurve(points, span) {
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
  if (arc.at(-1)<span-1e-6) return missing;
  // Equal arc steps keep a near-vertical limb from dominating the result.
  const n=32, samples=[];
  let j=1;
  for (let i=0;i<=n;i++) {
    const t=span*i/n;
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
