// SPDX-License-Identifier: Apache-2.0
import { Vector3, Quaternion } from "three";
import { crestCurve, rootEdges } from "./body_curves.js";
import { address, point, position } from "./body_surface.js";
import { sectionWidths, trunkPairs, trunkOrder, bodyLayer, edgeAlert, seamAnchor } from "./body_metrics.js";
import { bendShape, panelShape } from "./body_shape.js";
import { sides } from "./body_regions.js";

function edgeProbes(surface, add) {
  const {frame,zones}=surface;
  for (const {id,test,pairs} of Object.values(zones)) {
    if (!test.length && !pairs.length) continue;
    const extreme=(kind,edges,low)=>()=>{
      let value=low?Infinity:-Infinity, candidate, distance, confirmations=0;
      let alert;
      for (const e of edges) {
        const d=e.a.now.distanceTo(e.b.now);
        const n=kind==="gap" ? d/frame.height : d/e.length;
        if (kind==="gap" ? n>.006 :
            Math.abs(d-e.length)>.005*frame.height && (low?n<.38:n>2.1)) confirmations++;
        if (low ? n<value : n>value) {value=n;candidate=e;distance=d;}
        if (kind!=="gap") {
          const size=Math.abs(d-e.length)/frame.height;
          if (size>(alert?.size ?? .13) && edgeAlert(kind,n,2,size)) alert={n,e,d,size};
        }
      }
      if (alert && edgeAlert(kind,alert.n,confirmations,alert.size)) {
        value=alert.n;candidate=alert.e;distance=alert.d;
      }
      if (!candidate) return;
      return {value,confirmations,displacement:Math.abs(distance-candidate.length)/frame.height,
        seam:kind==="gap"?seamAnchor(candidate.a,candidate.b):undefined,
        secondary:!bodyLayer(candidate.a) || !bodyLayer(candidate.b),
        points:[address(candidate.a),address(candidate.b)],
        restMm:candidate.length*1000,currentMm:distance*1000};
    };
    const primary=e=>bodyLayer(e.a) && bodyLayer(e.b);
    const body=test.filter(primary), layers=test.filter(e=>!primary(e));
    surface.meta.coverage[id].primaryEdges=body.length;
    if (body.length) {
      add(id,"stretch",extreme("stretch",body,false));
      add(id,"squeeze",extreme("squeeze",body,true));
    } else if (layers.length) surface.meta.missing.push(id+" · 仅采到有附加骨影响的边");
    if (layers.length) {
      add(id,"layerStretch",extreme("stretch",layers,false));
      add(id,"layerSqueeze",extreme("squeeze",layers,true));
    }
    if (pairs.length) add(id,"gap",extreme("gap",pairs,false));
  }
}

// Move a rest direction with its supporting bone. Translation and whole
// character rotation must not change a measurement.
function transported(bone, direction) {
  const local=direction.clone().applyQuaternion(bone.getWorldQuaternion(new Quaternion()).invert());
  const q=new Quaternion();
  return ()=>local.clone().applyQuaternion(bone.getWorldQuaternion(q));
}

// Reuse the same primary skin edges in both poses. Extra skinning is
// deferred to detailed replay, never paid for on the fast frame sweep.
function contour(edges,accept,origin,axis,normal,span,anchorRegion) {
  const ids=new Map(),indices=[];
  const id=p=>{
    if (!ids.has(p)) ids.set(p,ids.size);
    return ids.get(p);
  };
  for (const {a,b} of edges) {
    if (bodyLayer(a) && bodyLayer(b) && accept(a) && accept(b)) indices.push(id(a),id(b));
  }
  const points=[...ids.keys()];
  const anchors=anchorRegion ? points.filter(p=>p.region===anchorRegion) : points;
  const anchor=anchors.reduce((best,p)=>!best ||
    p.rest.distanceToSquared(origin)<best.rest.distanceToSquared(origin) ? p : best,null);
  if (!anchor) return ()=>({missing:"无外缘参照"});
  const v=new Vector3();
  function project(rest,u,n) {
    const x=[], y=[];
    if (!rest) for (const p of points) position(p);
    const key=rest?"rest":"now";
    for (const p of points) {
      v.subVectors(p[key],anchor[key]);
      x.push(v.dot(u)*1000);
      y.push(v.dot(n)*1000);
    }
    return crestCurve(indices,x,y,span*1000);
  }
  const reference=project(true,axis,normal);
  return rotation=>({...project(false,axis.clone().applyQuaternion(rotation),
    normal.clone().applyQuaternion(rotation)),reference});
}

function trunkProbes(surface,add) {
  const {frame,sim,zones,track,meta}=surface;
  const areas=["chest","back","abdomen","waist","leftFlank","rightFlank"];
  const pairs=trunkPairs(areas.flatMap(id=>zones[id].points));
  const upper=sim.rawBone("upperChest") || sim.rawBone("chest");
  if (!upper) meta.missing.push("缺少胸骨，未测胸背上下次序");
  const anterior=p=>p.h>.24 && p.h<.84 && Math.abs(p.x)<.96 && p.z>0;
  const crest=zones.chest.points.filter(p=>anterior(p) && bodyLayer(p)).sort((a,b)=>b.z-a.z)[0];
  const trace=crest && contour([...zones.chest.edges,...zones.abdomen.edges],
    p=>anterior(p) && p.part===crest.part,crest.rest,frame.up.clone().negate(),frame.front,.20*frame.height);
  for (const p of pairs) {
    p.length=p.b.rest.clone().sub(p.a.rest).dot(frame.up);
    track(p.a);track(p.b);
  }
  for (const area of areas) {
    const tracks=pairs.filter(p=>p.region===area && (!p.upper || upper));
    meta.coverage[area].tracks=tracks.length;
    if (!tracks.length) {meta.missing.push(area+" · 无同片上下点"); continue;}
    const rib=upper && transported(upper,frame.up);
    const lumbar=transported(sim.rawBone("spine"),frame.up);
    function describe({pair,value,alternate}) {
      return {value,points:[address(pair.a),address(pair.b)],alternate,
        axis:pair.upper?"rib":"lumbar",column:pair.column,panel:pair.panel,
        restMm:pair.length*1000,currentMm:pair.length*value*1000};
    }
    const inverse=upper?.getWorldQuaternion(new Quaternion()).invert();
    const front=tracks.filter(p=>p.a.h<.64 && Math.abs(p.column)<.8);
    add(area,"order",(shape=false)=>{
      const r=trunkOrder(tracks,rib?.(),lumbar(),frame.half/frame.height);
      if (!r) return;
      const panel=shape && area==="chest" && upper ?
        panelShape(front,upper.getWorldQuaternion(new Quaternion()).multiply(inverse)) : undefined;
      if (panel && !panel.missing) panel.curves=[trace ?
        trace(upper.getWorldQuaternion(new Quaternion()).multiply(inverse)) : {missing:"缺少胸前同片轮廓"}];
      return {...describe(r),shape:panel,confirmations:r.confirmations,extreme:r.extreme && describe(r.extreme)};
    });
  }
}

function bendProbe(surface,side,area) {
  const {frame,sim,zones,track,meta}=surface, arm=area==="Elbow";
  const region=side+area;
  const roles=(arm?["UpperArm","LowerArm","Hand"]:["UpperLeg","LowerLeg","Foot"]).map(role=>side+role);
  const proximal=frame.segments.get(roles[0]);
  if (!proximal || !frame.segments.has(roles[1])) return;
  const {axis,length}=proximal;
  const origin=frame.bones.get(roles[1]), sign=side==="left"?1:-1;
  const allowed=new Set(roles.slice(0,2));
  const near=p=>allowed.has(p.role) && p.x*sign>0 && p.rest.distanceTo(origin)<.55*length &&
    Math.abs(p.rest.clone().sub(origin).dot(axis))<.42*length;
  const ids=new Map(), vertices=[], edges=[];
  const index=p=>{
    if (!ids.has(p)) {ids.set(p,vertices.length);vertices.push(p);track(p);}
    return ids.get(p);
  };
  let skipped=0;
  const areas=arm?["UpperArm","Elbow","Forearm"]:["Thigh","Knee","Calf"];
  for (const name of areas) for (const e of zones[side+name].edges) {
    if (e.a.region!==side+name || !near(e.a) || !near(e.b)) continue;
    if (!bodyLayer(e.a) || !bodyLayer(e.b)) {skipped++;continue;}
    edges.push(index(e.a),index(e.b));
  }
  meta.coverage[region].sectionEdges=edges.length/2;
  meta.coverage[region].excludedSecondaryEdges=skipped;
  if (edges.length<6) return;
  const [parent,pivot,tip]=roles.map(sim.rawBone);
  zones[region].window={vertices,edges,pivot,length};
  const restRotation=parent.getWorldQuaternion(new Quaternion());
  const rest=vertices.map(p=>p.rest.clone().sub(origin)), y0=rest.map(p=>p.dot(axis));
  const x=new Float64Array(rest.length), y=new Float64Array(rest.length), v=new Vector3();
  return (shape=false)=>{
    const center=point(pivot), u=center.clone().sub(point(parent)).normalize();
    const l=point(tip).sub(center).normalize();
    const angle=Math.acos(Math.max(-1,Math.min(1,u.dot(l))))*180/Math.PI;
    if (angle<30) return {reason:"未达屈曲区间"};
    if (angle>147) return {reason:"深屈角平分线不稳定"};
    // Offer a second camera perpendicular to this bend. A side view
    // alone can point straight down a waving forearm.
    const eye=u.clone().cross(l).normalize();
    if (eye.dot(center.clone().sub(point(sim.rawBone("hips"))))<0) eye.negate();
    const view={angle:Math.round(Math.atan2(eye.x,eye.z)*180/Math.PI),
      tilt:Math.round(Math.asin(Math.max(-.86,Math.min(.86,eye.y)))*180/Math.PI)};
    const normal=l.clone().sub(u).normalize(), tangent=l.add(u).normalize();
    const direction=normal.clone().addScaledVector(u,-normal.dot(u)).normalize()
      .applyQuaternion(parent.getWorldQuaternion(new Quaternion()).invert()).applyQuaternion(restRotation);
    for (let i=0;i<x.length;i++) x[i]=rest[i].dot(direction);
    const base=sectionWidths(edges,x,y0)?.[0];
    if (!base || base.low>=0 || base.high<=0) return {reason:"静置截线不足或骨心在外"};
    for (let i=0;i<x.length;i++) {
      v.subVectors(vertices[i].now,center);
      x[i]=v.dot(normal);y[i]=v.dot(tangent);
    }
    const bins=sectionWidths(edges,x,y,.08*base.width);
    if (!bins) return {reason:"未覆盖关节中心五条截线"};
    const b=bins.reduce((p,q)=>p.width<=q.width?p:q);
    const edge=i=>[address(vertices[edges[i]]),address(vertices[edges[i+1]])];
    const restPoints=[...edge(base.outside),...edge(base.inside)];
    return {value:b.width/base.width,angle,view,
      shape:shape ? bendShape(edges,x,y,base,angle) : undefined,restPoints,restDirection:direction.toArray(),confirmations:bins.filter(d=>d.width<.85*base.width).length,
      restMm:base.width*1000,currentMm:b.width*1000,
      outsideMm:-b.low*1000,insideMm:b.high*1000,restOutsideMm:-base.low*1000,restInsideMm:base.high*1000,
      offsetMm:b.at*1000,widthsMm:bins.map(d=>d.width*1000),points:[...edge(b.outside),...edge(b.inside)]};
  };
}

// Fixed outer landmarks at the root of a limb, independently of the
// naturally compressed inner side. Include both shoulder cap and hip.
function rootProbe(surface,side,area) {
  const {sim,frame,zones,track,meta}=surface;
  const region=side+area, arm=area==="Shoulder", name=side+(arm?"UpperArm":"UpperLeg");
  const segment=frame.segments.get(name);
  if (!segment) return;
  const {start,axis,length}=segment, outward=arm ? frame.up : frame.left.clone().multiplyScalar(side==="left"?1:-1);
  const samples=[];
  for (const fraction of [.04,.12,.2]) {
    const rows=zones[region].points.filter(p=>p.role===name && bodyLayer(p) &&
      Math.abs(p.rest.clone().sub(start).dot(axis)/length-fraction)<.055);
    for (const tilt of [-.65,0,.65]) {
      const dir=outward.clone().addScaledVector(frame.front,tilt).normalize();
      let best=null, distance=0;
      for (const p of rows) {
        const d=p.rest.clone().sub(start).dot(dir);
        if (d>distance) {distance=d;best=p;}
      }
      if (!best || distance<.035*length) continue;
      track(best);
      const ref=best.rest.clone().sub(start);
      const radius=ref.addScaledVector(axis,-ref.dot(axis)).length();
      if (radius>1e-6) samples.push({p:best,distance,radius,axis:transported(sim.rawBone(name),dir)});
    }
  }
  meta.coverage[region].landmarks=samples.length;
  if (samples.length<3) return;
  const along=transported(sim.rawBone(name),axis);
  // Only the outside, never the armpit or the anterior hip fold.
  const bone=sim.rawBone(name), inverse=bone.getWorldQuaternion(new Quaternion()).invert();
  const normal=outward.clone().addScaledVector(axis,-axis.dot(outward)).normalize();
  // Cutting off every edge at the region boundary can create a false
  // step on a continuous sleeve. Keep the landmark in the original zone.
  const adjacent=side+(arm?"UpperArm":"Thigh");
  const origin=start.clone().addScaledVector(axis,.115*length).addScaledVector(normal,.18*length);
  const edges=rootEdges(zones[region],zones[adjacent],
    p=>p.rest.clone().sub(start).dot(axis)<.38*length,
    p=>p.rest.distanceToSquared(origin),bodyLayer);
  const trace=contour(edges,()=>true,origin,axis,normal,.15*length,region);
  return (shape=false)=>{
    const center=point(sim.rawBone(name)), direction=along(), close=new Set();
    let value=Infinity, best;
    for (const t of samples) {
      const v=t.p.now.clone().sub(center);
      const n=v.dot(t.axis())/t.distance;
      // Twist alone can move a landmark to another side of a sleeve.
      // Require radial loss as well before promoting it to the first page.
      const radial=v.addScaledVector(direction,-v.dot(direction)).length()/t.radius;
      if (radial<.68 && n<.68) close.add(t.p);
      if (n<value) {value=n;best=t;}
    }
    if (!best) return;
    return {value,shape:shape ? {curves:[trace(bone.getWorldQuaternion(new Quaternion()).multiply(inverse))]} : undefined,points:[address(best.p)],confirmations:close.size,
      restMm:best.distance*1000,currentMm:value*best.distance*1000};
  };
}

export function bodyProbes(surface) {
  const probes=[];
  const add=(region,kind,sample)=>{
    if (!sample) surface.meta.missing.push(region+" · "+kind+" 取样不足");
    else probes.push({region,kind,sample});
  };
  edgeProbes(surface,add);
  trunkProbes(surface,add);
  for (const side of sides) {
    for (const area of ["Elbow","Knee"]) add(side+area,"width",bendProbe(surface,side,area));
    for (const area of ["Shoulder","Hip"]) add(side+area,"support",rootProbe(surface,side,area));
  }
  return probes;
}
