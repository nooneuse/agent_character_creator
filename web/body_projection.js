// SPDX-License-Identifier: Apache-2.0
import { followPicks } from "./body_witness.js";
import { envelope } from "./profile_metrics.js";
import { point } from "./body_surface.js";
import { posedSurfaces, viewAt, visibleSurface } from "./joint_view.js";

// Revisit the *delivery* projection. The narrowest horizontal row at the
// elbow can stay exactly the same even after a bisector cut has widened.
function screenWidth(window,screen,reference) {
  const {vertices,edges,pivot,length}=window;
  const center=screen.project(point(pivot).toArray());
  const unit=.30*length*1000;
  const scale=screen.mmPerPixel/unit;
  const projected=vertices.map(p=>screen.project(p.now.toArray()));
  const x=projected.map(p=>(p[0]-center[0])*scale), y=projected.map(p=>(p[1]-center[1])*scale);
  const profile=envelope(edges,y,x);
  let width=Infinity, at;
  for (let i=32;i<=288;i++) {
    const d=profile.high[i]-profile.low[i];
    if (!(d>0 && Number.isFinite(d))) return {missing:"画面横截线不完整，换侧面复看"};
    if (d<width) {width=d;at=i;}
  }
  function row(index) {
    const endpoints=[false,true].map(upper=>{
      const {a,b,t}=profile.sample(index,upper);
      const p=vertices[a],q=vertices[b],worldM=p.now.clone().lerp(q.now,t).toArray();
      const witness={part:p.part.id,edge:[p.i,q.i],t,worldM};
      return {...witness,...screen.probe(witness)};
    });
    return {widthMm:(profile.high[index]-profile.low[index])*unit,offsetMm:(index-160)/320*unit,
      index,endpoints,visible:endpoints.every(p=>p.status==="visible")};
  }
  return {...row(at),clipped:at===32 || at===288,reference:reference==null?undefined:row(reference)};
}

export function deliveryView(model,result,shot,focus,picks,previous) {
  const {sim,surface}=model;
  if (!focus.length) return [];
  result.at(shot.frame);
  const {camera}=sim.frameCamera(result.take,shot.frame,Number(shot.physics),shot);
  const framing=viewAt(camera,shot,point(sim.rawBone("hips")).toArray());
  const screen=visibleSurface(posedSurfaces(sim.tracker),framing);
  const tracked=followPicks(sim,screen,picks,previous?1:0);
  return focus.map(({region},i)=>{
    const window=surface.zones[region]?.window;
    const data={region,framing,tracked};
    if (window) data.width=screenWidth(window,screen,previous?.[i].width?.index);
    const points=[];
    for (const t of result.series) if (t.region===region) {
      const r=result.measure(region+"/"+t.kind,shot.frame,true);
      for (const p of r?.points || []) {
        const witness={part:p.part,worldM:p.worldM,edge:[p.vertex]};
        points.push({kind:t.kind,vertex:p.vertex,...witness,...screen.probe(witness)});
      }
    }
    return {...data,points};
  });
}
