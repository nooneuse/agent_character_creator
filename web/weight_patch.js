// SPDX-License-Identifier: Apache-2.0
// A bounded two-way perturbation. Neither the renderer nor a sibling
// primitive may see a modified attribute, even on abort.
import { triangleVertexMask } from "./profile_metrics.js";
import { seamRadius } from "./strain_metrics.js";

const distance=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]));
const slots=[0,1,2,3];

// Partition the existing falloff by projection along its bind-space edge.
// The two fields sum to the original trial. Never add overlapping deltas
// after clipping: each vertex receives one bounded, signed transfer.
export function partitionPatch(patch,s,seeds,mix,wide=false) {
  if(!Array.isArray(mix) || mix.length!==2 || !mix.every(v=>Number.isFinite(v) && Math.abs(v)<=1) ||
    !mix.some(v=>v!==0)) throw Error("两端试调系数必须在 ±1 内，且不能全为零。");
  const [a,b]=seeds.map(k=>s.vertices[k].bindM);
  const axis=b.map((x,i)=>x-a[i]), den=axis.reduce((n,x)=>n+x*x,0);
  if(!(den>1e-12)) return {blocked:["edge"]};
  const edits=[];
  for(const e of patch.edits) {
    const v=s.vertices[e.id].bindM;
    const t=Math.min(1,Math.max(0,axis.reduce((n,x,i)=>n+x*(v[i]-a[i]),0)/den));
    // A wide trial flattens the radial falloff within the SAME validated
    // ring. Do not add vertices, reuse a new influence or approach zero.
    let cap=e.fraction;
    if(wide) {
      const r=patch.radiusMm;
      const d=1000*Math.min(distance(v,a),distance(v,b));
      const weights=s.vertices[e.id].weights;
      cap=Math.min(patch.step*Math.max(0,1-(d/r)**2),...patch.roles.map(k=>weights.find(w=>w.role===k).value/2));
    }
    const fraction=cap*((1-t)*mix[0]+t*mix[1]);
    if(Math.abs(fraction)>1e-6) edits.push({...e,fraction});
  }
  return edits.length?{...patch,mix,edits,...(wide?{wide:true}:{})}:{blocked:["tiny"]};
}

// Two independently inspected neighbourhoods can overlap. The union
// has one fixed outer boundary and a single allowance per shared vertex.
export function pairedPatch(a,b,mix=[1,1]) {
  if(a.blocked || b.blocked) return {blocked:a.blocked||b.blocked};
  // Local roles are ranked by the first seed's weights. Both inputs are
  // unsigned symmetric allowances. Orient them once, before applying mix,
  // so reversing the sites never reverses the actual transfer.
  const roles=[...a.roles].sort(), other=[...b.roles].sort();
  if(roles.length!==2 || other.length!==2 || roles[0]===roles[1] ||
     roles.some((role,i)=>role!==other[i]) || mix.length!==2 ||
     !mix.every(x=>Number.isFinite(x) && Math.abs(x)<=1) || !mix.some(Boolean))
    return {blocked:["pair"]};
  const rows=new Map();
  for(const [j,patch] of [a,b].entries()) for(const e of patch.edits) {
    if(!rows.has(e.id)) rows.set(e.id,{id:e.id,vertex:e.vertex,f:[0,0]});
    const r=rows.get(e.id);
    if(r.vertex!==e.vertex) return {blocked:["identity"]};
    r.f[j]=e.fraction;
  }
  const edits=[];
  for(const {id,vertex,f:[x,y]} of rows.values()) {
    const fraction=Math.max(x,y)*((mix[0]*x+mix[1]*y)/(x+y));
    if(Math.abs(fraction)>1e-6) edits.push({id,vertex,fraction});
  }
  edits.sort((x,y)=>x.id-y.id);
  return {roles,step:Math.max(a.step,b.step),mix,paired:true,edits};
}

// Explicit roles keep the requested order, including across two sites.
// The largest symmetric allowance is only a starting probe when omitted.
export function transferPatch(s,p,scaleMm,limit=.02,mix,wide,site={}) {
  if(s.partner) {
    const b=site.partnerPoint==null?s.partner.points.find(q=>q.focus):s.partner.points[site.partnerPoint];
    if(!p?.experiment || !b?.experiment || p.part!==b.part ||
       !p.rings[1].some(i=>b.rings[1].includes(i) || b.ids.includes(i)) ||
       p.ids.some(i=>b.ids.includes(i))) return {blocked:["pair"]};
    const pair=pairedPatch(transferPatch({...s,partner:null},p,scaleMm,limit,undefined,false,site),
      transferPatch(s.partner,b,scaleMm,limit,undefined,false,site),mix);
    return !pair.blocked && site.bones ? {...pair,roles:site.bones} : pair;
  }
  if(!Number.isFinite(limit) || limit<.001 || limit>.02) throw Error("端点步长上限须在 0.1 至 2 个百分点之间。");
  const e=p?.experiment;
  if(!e || p.limits.length)
    return {blocked:p?.limits.length?p.limits:["noSignal"]};
  const bones=site.bones;
  const pair=bones==null ? e.transfers.reduce((a,b)=>
    b.maxSymmetricFraction>a.maxSymmetricFraction?b:a) :
    e.transfers.find(t=>Array.isArray(bones) && bones.length===2 && t.roles.every(r=>bones.includes(r)));
  if(!pair) return {blocked:["pair"]};
  const roles=bones??pair.roles;
  const step=Math.min(limit,pair.maxSymmetricFraction/2);
  const radiusMm=Math.min(22,.08*scaleMm);
  if(!(step>=.001 && radiusMm>0)) return {blocked:["tiny"]};
  const seeds=e.seeds.map(i=>s.vertices[i]);
  const edits=[];
  for(const id of [...e.seeds,...e.context]) {
    const row=s.vertices[id];
    const pair=roles.map(role=>row.weights.find(w=>w.role===role)?.value||0);
    const d=Math.min(...seeds.map(a=>distance(row.bindM,a.bindM)))*1000;
    const fraction=Math.min(step*Math.max(0,1-d/radiusMm)**2,...pair.map(w=>w/2));
    if(fraction>1e-6) edits.push({id,vertex:row.vertex,fraction});
  }
  if(!e.seeds.every(id=>edits.some(r=>r.id===id))) return {blocked:["tiny"]};
  const patch={roles,step,radiusMm,edits};
  return mix?partitionPatch(patch,s,e.seeds,mix,wide):patch;
}

function isolated(part,attribute) {
  const {mesh}=part;
  // The pose matrices are shared read-only. CPU skinning reads through
  // the shadow geometry. Never replace an attribute on the live mesh.
  const geometry=Object.create(mesh.geometry);
  geometry.attributes={...geometry.attributes,skinWeight:attribute};
  const shadow=Object.create(mesh);
  shadow.geometry=geometry;
  return {...part,mesh:shadow};
}

// Recheck the entire tracker in the reference pose. Laterality, dominant
// bone and crop filters used to measure a joint can exclude a seam partner.
function splitOrShared(tracker,target,rows) {
  const source=target.mesh.geometry.attributes.skinWeight.array;
  for(const part of tracker.parts) {
    const {mesh}=part,{index,attributes}=mesh.geometry;
    const used=triangleVertexMask(index,attributes.position.count);
    const buffer=attributes.skinWeight?.array;
    const shared=buffer && source.buffer===buffer.buffer &&
      source.byteOffset<buffer.byteOffset+buffer.byteLength && buffer.byteOffset<source.byteOffset+source.byteLength;
    if(shared && part!==target) return "shared";
    for(let i=0;i<used.length;i++) {
      if(!used[i]) continue;
      const rest=tracker.position({part,vertex:i}).toArray();
      const bind=mesh.isSkinnedMesh?tracker.bindPoint(part,i).toArray():null;
      for(const row of rows) {
        if(part===target && row.vertex===i) continue;
        if(Math.abs(rest[0]-row.restM[0])<=seamRadius && distance(rest,row.restM)<=seamRadius ||
           bind && Math.abs(bind[0]-row.bindM[0])<=seamRadius && distance(bind,row.bindM)<=seamRadius)
          return "split";
      }
    }
  }
}

export function prepareTransfers(sim,s,p,scaleMm,limit,mix,wide,site) {
  const patch=transferPatch(s,p,scaleMm,limit,undefined,false,site);
  if(patch.blocked) return patch;
  const part=sim.tracker.parts.find(q=>q.id===p.part);
  if(!part?.mesh.isSkinnedMesh || !part.nodeName ||
    sim.tracker.parts.some(q=>q.nodeName===part.nodeName && q.node!==part.node))
    return {blocked:["identity"]};
  const attrs=part.mesh.geometry.attributes,{skinIndex,skinWeight}=attrs;
  if(!(skinWeight?.array instanceof Float32Array) || skinWeight.isInterleavedBufferAttribute ||
    skinWeight.normalized || skinWeight.itemSize!==4 || skinIndex?.itemSize!==4 ||
    Object.keys(attrs).some(k=>/^(joints|weights)_[1-9]/i.test(k))) return {blocked:["format"]};
  const baseline=skinWeight.array.slice();
  // Even for a single field, reject splits on the full original patch.
  const rows=patch.edits.map(e=>s.vertices[e.id]);
  const unsafe=splitOrShared(sim.tracker,part,rows);
  if(unsafe) return {blocked:[unsafe]};
  const selected=mix?transferPatch(s,p,scaleMm,limit,mix,wide,site):patch;
  if(selected.blocked) return selected;
  const fractions=new Map(selected.edits.map(e=>[e.id,e.fraction]));
  const changes=[];
  for(const [j,row] of rows.entries()) {
    const i=row.vertex;
    const indices=slots.filter(k=>baseline[4*i+k]>0);
    const names=indices.map(k=>part.mesh.skeleton.bones[skinIndex.getComponent(i,k)]);
    if(row.id!==part.id || distance(sim.tracker.bindPoint(part,i).toArray(),row.bindM)>1e-6 ||
      distance(sim.tracker.position({part,vertex:i}).toArray(),row.restM)>1e-6 ||
      indices.length!==row.weights.length || new Set(names).size!==indices.length ||
      slots.some(k=>!Number.isFinite(baseline[4*i+k]) || baseline[4*i+k]<0) ||
      names.some((bone,n)=>!row.weights.some(w=>w.bone===bone?.name && w.role===sim.boneRoles.get(bone) &&
        w.value===baseline[4*i+indices[n]]))) return {blocked:["identity"]};
    for(const [k,role] of patch.roles.entries()) {
      const slot=indices[names.findIndex(b=>sim.boneRoles.get(b)===role)];
      if(slot==null) return {blocked:["identity"]};
      changes.push({offset:4*i+slot,delta:(k?-1:1)*(fractions.get(patch.edits[j].id)||0)});
    }
  }
  function fork(sign) {
    const copy=skinWeight.clone();
    if(copy.array.buffer===skinWeight.array.buffer) throw Error("未隔离权重缓冲区。");
    copy.array.set(baseline);
    for(const {offset,delta} of changes) {
      copy.array[offset]+=sign*delta;
      if(!(copy.array[offset]>0 && copy.array[offset]<=1)) throw Error("试验超出原权重范围。");
    }
    const parts=sim.tracker.parts.map(q=>q===part?isolated(part,copy):q);
    return {...sim,tracker:{...sim.tracker,parts}};
  }
  const intact=()=>skinWeight===part.mesh.geometry.attributes.skinWeight &&
    baseline.every((v,i)=>Object.is(v,skinWeight.array[i]));
  return {patch:selected,fork,intact};
}

export async function controls(prepared,measure,signal) {
  const rows=[];
  try {
    for(const [name,sign] of [["baseline",0],["negative",-1],["positive",1],["restore",0]]) {
      signal.throwIfAborted();
      const result=await measure(prepared.fork(sign),name);
      signal.throwIfAborted();
      rows.push({name,sign,...result});
    }
    if(JSON.stringify(rows[0].frames)!==JSON.stringify(rows[3].frames)) throw Error("还原读数与基线不一致，请重查。");
    return rows;
  } finally {
    if(!prepared.intact()) throw Error("原权重已变化，请重新载入。");
  }
}
