// SPDX-License-Identifier: Apache-2.0
import { Vector3 } from "three";
import { contactPatch, sectionAt } from "./joint_geometry.js";
import { seamCandidates, seamPeak, strainFrame } from "./strain_metrics.js";
import { jointPatch } from "./rig_profiles.js";

const stations=[.22,.29,.36];

// Initialise in the same T pose as the scan. Membership, seam pairs, twist
// reference and material points stay fixed even if two limbs later overlap.
export function prepareJoint(sim,side,zone) {
  const patch=jointPatch(sim,side,zone,{section:true});
  if(!patch) return null;
  const {joint,refs,positions,size,edges,triangles}=patch;
  const {axis}=patch.update();
  const direction=new Vector3(0,0,1);
  if(Math.abs(direction.dot(axis))>.95) direction.set(0,1,0);
  direction.transformDirection(joint.matrixWorld.clone().invert());
  const parent=zone==="knee"?side+"UpperLeg":zone==="elbow"?side+"UpperArm":"spine";
  const station=positions.map(p=>p.dot(axis));
  const index=new Map(refs.map(({part,i},k)=>[part.id+"/"+i,k]));
  const proximal=[], distal=[], limb=[];
  for(let k=0;k<triangles.length;k+=3) {
    const tri=triangles.slice(k,k+3);
    // Require separation along the extended limb, not separate materials.
    if(tri.every(i=>station[i]<-.02)) proximal.push(...tri);
    if(tri.every(i=>station[i]>.07)) distal.push(...tri);
    if(tri.every(i=>station[i]>0)) limb.push(...tri);
  }
  const grouped=new Map(), world=refs.map(()=>new Vector3()), bind=refs.map(r=>r.rest);
  refs.forEach(({part:{id}},i)=>{
    if(!grouped.has(id)) grouped.set(id,{id,ids:[],positions:world,bind,edges:[]});
    grouped.get(id).ids.push(i);
  });
  for(let i=0;i<edges.length;i+=2) {
    const a=edges[i], b=edges[i+1], length=bind[a].distanceTo(bind[b]);
    if(length>size*.004 && refs[a].distance<.48 && refs[b].distance<.48)
      grouped.get(refs[a].part.id).edges.push({a,b,length});
  }
  const parts=[...grouped.values()], pairs=seamCandidates(parts);
  function sample(frame) {
    const {axis,origin}=patch.update();
    axis.normalize();
    const base=new Vector3().setFromMatrixPosition(sim.rawBone(parent).matrixWorld);
    const incoming=zone==="elbow" || zone==="knee"?origin.clone():new Vector3().setFromMatrixPosition(sim.rawBone("hips").matrixWorld);
    incoming.sub(base);
    const angle=incoming.lengthSq()>0 && axis.lengthSq()>0?incoming.angleTo(axis)*180/Math.PI:null;
    const u=axis.clone().cross(direction.clone().transformDirection(joint.matrixWorld)).normalize();
    const v=u.clone().cross(axis).normalize();
    const points=positions.map((p,i)=>{
      world[i].copy(p).multiplyScalar(size).add(origin);
      return p.toArray();
    });
    const local=positions.map(p=>[p.dot(u),p.dot(axis),p.dot(v)]);
    const cuts=stations.map(s=>sectionAt({points:local,triangles:limb},s));
    const {report:contact,witnesses}=contactPatch({points,indices:proximal},{points,indices:distal},size*1000);
    if(contact?.closest) {
      contact.closest.faces=contact.closest.faces.map((face,k)=>{
        const ids=(k?distal:proximal).slice(3*face,3*face+3);
        return {part:refs[ids[0]].part.id,vertices:ids.map(i=>refs[i].i)};
      });
    }
    const strain=strainFrame(parts);
    const seam=pairs && seamPeak(pairs,frame,null);
    if(seam) for(const p of [seam.a,seam.b]) p.vertex=refs[p.vertex].i;
    if(strain.worst) for(const k of ["a","b"]) strain.worst[k]=refs[strain.worst[k]].i;
    // A silhouette may switch faces. Follow the original deformed edge,
    // not the next frame's deepest notch. Distances are to witness samples.
    function follow({part,edge,t}) {
      const [a,b]=edge.map(i=>index.get(part+"/"+i));
      if(a==null || b==null) return null;
      const xyz=local[a].map((x,k)=>x+(local[b][k]-x)*t);
      const worldM=points[a].map((x,k)=>origin.getComponent(k)+size*(x+(points[b][k]-x)*t));
      return {worldM,station:xyz[1],radiusMm:Math.hypot(xyz[0],xyz[2])*size*1000,
        contactMm:contactDistance(worldM)};
    }
    function contactDistance(worldM) {
      if(!witnesses.length) return null;
      const p=new Vector3(...worldM).sub(origin).multiplyScalar(1/size);
      let min=Infinity;
      for(const q of witnesses) min=Math.min(min,(p.x-q[0])**2+(p.y-q[1])**2+(p.z-q[2])**2);
      return Math.sqrt(min)*size*1000;
    }
    return {angle,cuts,contact,follow,strain,seam,seamPairs:pairs?.length??null};
  }
  return {reference:sample(0),sample};
}
