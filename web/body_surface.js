// SPDX-License-Identifier: Apache-2.0
import { Vector3 } from "three";
import { bodyLayer } from "./body_metrics.js";
import { weights } from "./motion_delta.js";
import { triangleVertexMask } from "./profile_metrics.js";
import { edgeSet, seamCandidates } from "./strain_metrics.js";
import { limbArea, neighbours, regions, sides, trunkArea } from "./body_regions.js";

export const point = bone => new Vector3().setFromMatrixPosition(bone.matrixWorld);
export const address = p => ({part:p.part.id, name:p.part.nodeName, vertex:p.i, role:p.role});
export const position = p => p.part.mesh.getVertexPosition(p.i,p.now).applyMatrix4(p.part.mesh.matrixWorld);

function visible({mesh}) {
  for (let o=mesh; o; o=o.parent) if (!o.visible) return false;
  const m=mesh.material;
  return m?.visible !== false && !(m?.transparent && m.opacity === 0);
}

function rigFrame(sim) {
  const bones=new Map([...sim.boneRoles].filter(([b])=>b).map(([b,role])=>[role,point(b)]));
  const hips=bones.get("hips"), neck=bones.get("neck") ?? bones.get("head");
  const y=neck.clone().sub(hips), height=y.length();
  const x=bones.get("leftUpperArm").clone().sub(bones.get("rightUpperArm"));
  const half=x.length()/2;
  if (!(height>1e-5 && half>1e-5)) throw Error("无法确定躯干长度或肩宽。");
  y.normalize();
  const z=x.cross(y).normalize();
  if (z.lengthSq()<.9) throw Error("无法分辨肩轴与胸廓纵轴。");
  const left=y.clone().cross(z);
  const segments=new Map();
  for (const side of sides) for (const parts of [["UpperArm","LowerArm","Hand"],["UpperLeg","LowerLeg","Foot"]]) {
    for (const i of [0,1]) {
      const start=bones.get(side+parts[i]), end=bones.get(side+parts[i+1]);
      const direction=end.clone().sub(start), length=direction.length();
      if (!(length>1e-5)) continue;
      const axis=direction.normalize();
      segments.set(side+parts[i], {start,axis,length});
      if (i===1) segments.set(side+parts[2], {start:end,axis,length});
    }
  }
  return {bones,hips,up:y,left,front:z,height,half,segments};
}

function locate(frame, role, rest) {
  const v=rest.clone().sub(frame.hips);
  const x=v.dot(frame.left)/frame.half, h=v.dot(frame.up)/frame.height, z=v.dot(frame.front)/frame.height;
  let region;
  const match=/^(left|right)(.+)$/.exec(role);
  if (role==="head" || role==="jaw" || role.endsWith("Eye")) region="head";
  else if (role==="neck") region="neck";
  else if (match) {
    const s=frame.segments.get(role);
    const along=s ? v.copy(rest).sub(s.start).dot(s.axis)/s.length : Infinity;
    const area=limbArea(match[2],along);
    if (area && (s || !/^(Upper|Lower)/.test(match[2]))) region=match[1]+area;
  } else if (["hips","spine","chest","upperChest"].includes(role)) region=trunkArea(x,h,z);
  return {region,x,h,z};
}

// Include the entire original triangle in a pick. The ray is cast through
// the actual replay camera, before returning to the neutral pose for labels.
export function locateSurface(sim, shot, xy, take) {
  const frames=take || sim.simulate(shot.mode,false,!shot.physics);
  const {camera}=sim.frameCamera(frames,shot.frame,Number(shot.physics),shot);
  const hit=sim.tracker.pick(camera,{x:2*xy[0]-1,y:1-2*xy[1]},sim.tracker.parts.filter(visible),true);
  if (!hit) return {shot,xy,missing:"射线未命中可见三角面，检查取景或换机位"};
  const worldM=sim.tracker.position(hit).toArray();
  const {part, info}=hit;
  const influences=info.weights.map(w=>({...w,role:sim.boneRoles.get(part.mesh.skeleton.bones[w.joint]) ?? null}));
  const result={shot,xy,worldM,...info,weights:influences};
  const role=influences[0]?.role;
  if (!role) return {...result,missing:"前景未绑定人形骨，可能被衣物或饰件遮挡"};
  sim.restore(sim.simulate("raise",false,true).frames[0][0]);
  const frame=rigFrame(sim);
  const {region}=locate(frame,role,sim.tracker.position(hit));
  if (!regions[region]) return {...result,missing:"无法定位人形区间"};
  return {...result,region,label:regions[region].label,adjacent:neighbours(region)};
}

function samples(list,n) {
  if (list.length<=n) return list;
  return Array.from({length:n},(_,i)=>list[Math.floor((i+.5)*list.length/n)]);
}

export function bodySurface(sim) {
  sim.restore(sim.simulate("raise",false,true).frames[0][0]);
  const frame=rigFrame(sim);
  const zones=Object.fromEntries(Object.keys(regions).map(id=>[id,{id,points:[],edges:[],seams:[]}]));
  const parts=[], ignored=[], missing=[];
  for (const part of sim.tracker.parts) {
    const {mesh}=part;
    if (!visible(part) || !mesh.isSkinnedMesh) {
      ignored.push({id:part.id,reason:visible(part)?"非蒙皮":"隐藏"});
      continue;
    }
    const {index,attributes}=mesh.geometry, n=attributes.position.count;
    const used=triangleVertexMask(index,n), refs=new Array(n), ids=[], bind=[];
    let other=0;
    for (let i=0;i<n;i++) {
      if (!used[i]) continue;
      const w=weights(part,i);
      let best=0, role;
      for (const [bone,value] of w) if (value>best) {
        best=value;
        role=sim.boneRoles.get(bone);
      }
      if (!role) {other++; continue;}
      const rest=mesh.getVertexPosition(i,new Vector3()).applyMatrix4(mesh.matrixWorld);
      if (!Number.isFinite(rest.lengthSq())) throw Error("静置表面含无效坐标 · "+part.id);
      const c=locate(frame,role,rest), zone=zones[c.region];
      if (!zone) {other++; continue;}
      let secondary=0;
      for (const [bone,value] of w) if (!sim.boneRoles.has(bone)) secondary+=value;
      const p={part,i,rest,now:rest.clone(),role,secondary,...c};
      zone.points.push(p);
      refs[i]=p;
      ids.push(i);
      // A POSITION accessor may describe mirrored or instanced shoes
      // in identical local coordinates. Compare skinned neutral positions.
      bind[i]=rest;
    }
    if (other) ignored.push({id:part.id,vertices:other,reason:"主骨非人形或骨段不足"});
    if (!ids.length) continue;
    const edges=edgeSet(index?.count ?? n,i=>index ? index.getX(i) : i,refs,
      (a,b)=>refs[a].rest.distanceTo(refs[b].rest),0);
    for (const {a,b,length} of edges) {
      const edge={a:refs[a], b:refs[b], length};
      zones[refs[a].region].edges.push(edge);
      if (refs[a].region!==refs[b].region) zones[refs[b].region].edges.push(edge);
    }
    parts.push({id:part.id,refs,ids,bind});
  }
  const pairs=seamCandidates(parts);
  if (!pairs) missing.push("跨件同位点超出上限，未查接边");
  for (const [p,q] of pairs || []) {
    const a=p.part.refs[p.vertex], b=q.part.refs[q.vertex];
    const seam={a,b,length:a.rest.distanceTo(b.rest)};
    zones[a.region].seams.push(seam);
    if (a.region!==b.region) zones[b.region].seams.push(seam);
  }

  const sampleSet=new Set(), coverage={};
  const track=p=>sampleSet.add(p);
  for (const zone of Object.values(zones)) {
    const edges=zone.edges.filter(e=>e.length>frame.height*.003);
    // Sample both across a change of dominant bone and across the rest
    // of the zone. Keep selection fixed, including during self-contact.
    const primary=edges.filter(e=>bodyLayer(e.a) && bodyLayer(e.b));
    const moving=edges.filter(e=>!bodyLayer(e.a) || !bodyLayer(e.b));
    zone.test=[...new Set([...samples(primary,36),...samples(primary.filter(e=>e.a.role!==e.b.role),24),
      ...samples(moving,24)])];
    zone.pairs=samples(zone.seams,64);
    for (const {a,b} of [...zone.test,...zone.pairs]) {track(a);track(b);}
    coverage[zone.id]={points:zone.points.length,secondary:zone.points.filter(p=>!bodyLayer(p)).length,
      edges:edges.length,sampled:zone.test.length,
      seamCandidates:zone.seams.length,seams:zone.pairs.length};
    if (!zone.test.length) missing.push(regions[zone.id].label+" · 无可测边");
  }
  return {sim,frame,zones,track,sampleSet,parts,meta:{coverage,ignored,missing,
    heightMm:frame.height*1000,halfShoulderMm:frame.half*1000}};
}
