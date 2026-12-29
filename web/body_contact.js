// SPDX-License-Identifier: Apache-2.0
import { transition } from "./body_transition.js";
import { crossing, visitPairs } from "./attachment_crossing.js";

// Only the selected surface at a few suspect frames. Use exactly the same
// rest patch on both versions, even if a vertex now follows another bone.
export function localPatch(surface,region) {
  const ids=new Map(), vertices=[], faces=[], indices=[];
  const local=p=>{
    if (!ids.has(p)) {ids.set(p,vertices.length);vertices.push(p);}
    return ids.get(p);
  };
  const parts=new Set(surface.zones[region].points.map(p=>p.part.id));
  for (const {id,refs,ids:used} of surface.parts) {
    if (!parts.has(id)) continue;
    const {index,attributes}=refs[used[0]].part.mesh.geometry;
    const n=index?.count ?? attributes.position.count;
    for (let i=0;i<n;i+=3) {
      const tri=[i,i+1,i+2].map(k=>refs[index?index.getX(k):k]);
      if (tri.some(p=>!p) || !tri.some(p=>p.region===region)) continue;
      if (faces.length>=10000) return {missing:"局部超过一万面，需缩小范围"};
      faces.push({part:id,index:i/3});
      indices.push(...tri.map(local));
    }
  }
  if (!faces.length) return {missing:"没有可复查的蒙皮面"};
  return {vertices,rest:vertices.map(p=>p.rest.toArray()),faces,indices};
}

// Exclude topological neighbours AND their duplicate vertices along a UV
// or garment seam. Never skip a pair merely because it touches in motion.
export function localContact(patch,points) {
  const {faces,indices,rest}=patch;
  const mesh={points,indices}, hits=new Set(), examples=[];
  let within=0, between=0;
  function neighbours(i,j) {
    for (let u=3*i;u<3*i+3;u++) for (let v=3*j;v<3*j+3;v++) {
      if (indices[u]===indices[v]) return true;
      const a=rest[indices[u]], b=rest[indices[v]];
      if ((a[0]-b[0])**2+(a[1]-b[1])**2+(a[2]-b[2])**2<1e-12) return true;
    }
    return false;
  }
  try {
    const found=visitPairs(mesh,mesh,0,(p,q)=>{
      const i=p.index, j=q.index;
      if (i>=j || neighbours(i,j)) return;
      const hit=crossing(p.tri,q.tri);
      if (!hit) return;
      hits.add(i);hits.add(j);
      const same=faces[i].part===faces[j].part;
      if (same) within++; else between++;
      if (examples.length<4) examples.push({a:faces[i],b:faces[j],worldM:hit});
    });
    if (!found) return {missing:"局部缺少有效三角面"};
  } catch (err) {
    return {missing:err.message};
  }
  return {triangles:faces.length,within,between,faces:hits.size,examples};
}

export function surfaceContact(original,region,model=original,pair=null) {
  original.patches??=new Map();
  if (!original.patches.has(region)) original.patches.set(region,localPatch(original.surface,region));
  const patch=original.patches.get(region);
  if (patch.missing) return patch;
  const points=patch.vertices.map(p=>{
    const part=pair ? pair.matches.get(p.part.id).parts[1] : p.part;
    return model.sim.tracker.position({part,vertex:p.i}).toArray();
  });
  return localContact(patch,points);
}

export function inspectContact(models,results,pair,focus) {
  const checks=[];
  for (const {region,frame} of focus) {
    if (checks.some(c=>c.region===region && c.frame===frame)) continue;
    if (pair?.missing.length) {checks.push({region,frame,missing:"部件未配对"});continue;}
    const values=models.map((model,i)=>{
      results[i].at(frame);
      return surfaceContact(models[0],region,model,i?pair:null);
    });
    const local=pair && transition(models[0].surface,region);
    const stretch=local?.compare(local.read(models[0]),local.read(models[1],pair));
    const missing=values.find(v=>v.missing)?.missing || stretch?.missing;
    // Separate interpenetration from a loss of body support. An increase
    // needs review but is not proof of worsening anatomy.
    const more=pair && !missing && ["within","between"].some(k=>values[1][k]>values[0][k]);
    checks.push({region,frame,values,more:!!more,missing,stretch});
  }
  return checks;
}
