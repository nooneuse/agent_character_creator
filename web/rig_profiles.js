// SPDX-License-Identifier: Apache-2.0
import { Vector3 } from "three";
import { bendSample } from "./rig_poses.js";
import { FPS } from "./skirt_motion.js";
import { profileAxis, envelope, notch, support, runs, signals, selectEvents, profileShot, timelineRows, triangleVertexMask } from "./profile_metrics.js";

const zones = {
  hip:["髋","UpperLeg","LowerLeg","Hip",[135,110]],
  knee:["膝","LowerLeg","Foot","Leg",[90,120]],
  shoulder:["肩","UpperArm","LowerArm","Sleeve",[0,45]],
  elbow:["肘","LowerArm","Hand","Elbow",[45,90]]
};
export const scans = {crouch:["hip","knee"],raise:["shoulder"],pickup:["elbow"]};
const xyz = node => new Vector3().setFromMatrixPosition(node.matrixWorld);
const round = x => Math.round(x*1e6)/1e6;

// Select once in T pose. Never reselect by proximity after the limbs meet.
// The overview leaves a small margin at the midline to suppress side switches.
// A cut needs the whole ipsilateral ring, including the inner thigh.
export function jointPatch(sim,side,zone,{section=false}={}) {
  const [,base,distal] = zones[zone], sign = side==="left"?1:-1;
  const joint = sim.rawBone(side+base), end = sim.rawBone(side+distal);
  if (!joint || !end) return;
  const center = xyz(joint), size = xyz(end).distanceTo(center), mid = xyz(sim.rawBone("hips"));
  if (!(size>1e-5)) return;
  const axis=xyz(end).sub(center).normalize();
  const allowed=new Set((zone==="hip" || zone==="knee"
    ? ["hips","spine","chest",side+"UpperLeg",side+"LowerLeg",side+"Foot"]
    : ["spine","chest","upperChest",side+"Shoulder",side+"UpperArm",side+"LowerArm",side+"Hand"])
    .map(sim.rawBone).filter(Boolean));
  const clipped=new Set();
  const p = new Vector3(), refs=[], edges=[], limb=[], parts=[], triangles=[];
  for (const part of sim.tracker.parts) {
    const {mesh}=part;
    if (!mesh.isSkinnedMesh || !mesh.visible) continue;
    const {index,attributes}=mesh.geometry;
    const map=new Int32Array(attributes.position.count).fill(-1);
    const used=triangleVertexMask(index,map.length);
    const selected = new Set();
    for (let i=0;i<map.length;i++) {
      if(!used[i]) continue;
      mesh.getVertexPosition(i,p).applyMatrix4(mesh.matrixWorld);
      if(p.distanceTo(center)>size*.87 || sign*(p.x-mid.x)<size*(section?0:.025)) continue;
      // Exclude hanging arms, hair and loose secondary bones in the T pose.
      const skin=attributes.skinIndex, weight=attributes.skinWeight;
      let best=0,bone;
      for(let k=0;k<4;k++) {
        const w=weight.getComponent(i,k);
        if(w>best) {best=w;bone=mesh.skeleton.bones[skin.getComponent(i,k)];}
      }
      if(!bone || !allowed.has(bone)) continue;
      map[i]=refs.length;
      refs.push({part,i,rest:p.clone(),distance:p.distanceTo(center)/size,distal:p.clone().sub(center).dot(axis)>size*.035});
    }
    const at = i=>map[index?index.getX(i):i];
    for(let i=0;i+2<(index?.count??map.length);i+=3) {
      const tri=[at(i),at(i+1),at(i+2)];
      if(tri.includes(-1)) {
        if(section) for(const k of tri) if(k>=0) clipped.add(k);
        continue;
      }
      if(section) triangles.push(...tri);
      for(let k=0;k<3;k++) {
        const a=tri[k],b=tri[(k+1)%3];
        const key=Math.min(a,b)*refs.length+Math.max(a,b);
        if(selected.has(key)) continue;
        selected.add(key);
        edges.push(a,b);
        if(refs[a].distal && refs[b].distal) limb.push(a,b);
      }
    }
    if(selected.size) parts.push({id:part.id,name:part.name});
  }
  if(!edges.length) return;
  const positions=refs.map(()=>new Vector3());
  function update() {
    const origin=xyz(joint);
    refs.forEach(({part:{mesh},i},j)=>mesh.getVertexPosition(i,positions[j]).applyMatrix4(mesh.matrixWorld)
      .sub(origin).multiplyScalar(1/size));
    return {origin,axis:xyz(end).sub(origin).multiplyScalar(1/size)};
  }
  return {sign,size,refs,positions,edges,limb,parts,update,triangles,joint,clipped,allowed};
}

function sampler(area,zone,angle,guides) {
  const {sign,positions,edges,limb,refs,size}=area;
  const arm=zone==="shoulder";
  const n=positions.length,x=new Float64Array(n),y=new Float64Array(n),
    u=new Float64Array(n),v=new Float64Array(n);
  const axisX=profileAxis(zone,sign,angle);
  const projected=p=>axisX(p.x,p.z);
  let reference, previous;
  return ({origin,axis},frame)=>{
    const dx=projected(axis),dy=axis.y,len=Math.hypot(dx,dy);
    for(let i=0;i<n;i++){
      x[i]=projected(positions[i]); y[i]=positions[i].y;
      if(len>.55) {
        u[i]=(x[i]*dx+y[i]*dy)/len;
        v[i]=(y[i]*dx-x[i]*dy)/len;
      }
    }
    const silhouette=arm?envelope(edges,x,y):envelope(edges,y,x);
    const window=arm?[-42,84]:[-24,54];
    // Ignore extrema at the artificial boundary of the local spherical crop.
    function local(result) {
      return result && result.points.every(({a,b})=>
        positions[a].length()<.76 && positions[b].length()<.76 &&
        refs[a].distance<.78 && refs[b].distance<.78) ? result : null;
    }
    const fold=local(notch(silhouette,window,5)), hollow=local(notch(silhouette,window,16));
    const inner=arm ? local(notch(envelope(edges,y,x),[-96,-8],10))
      : zone==="hip" ? null : local(notch(silhouette,window,10,false));
    const {width,drop}=len>.55?support(envelope(limb,u,v)):{};
    const section=local(width);
    if(frame===0) reference=section;
    const narrow=section && reference && {value:reference.value-width.value,points:width.points};
    const jump=section && previous && {value:Math.abs(previous.value-width.value),points:width.points};
    previous=section;
    const readings={fold,hollow,inner,drop:zone==="hip" && dx>.65*len?local(drop):null,narrow,jump};
    function locate({a,b,t}) {
      const A=refs[a],B=refs[b];
      const p=positions[a].clone().lerp(positions[b],t);
      return {part:A.part.id,edge:[A.i,B.i],t:round(t),
        restM:A.rest.clone().lerp(B.rest,t).toArray().map(round),
        worldM:p.multiplyScalar(size).add(origin).toArray().map(round)};
    }
    const values={}, points={};
    for(const [id,r] of Object.entries(readings)) {
      values[id]=r?round(r.value):null;
      if(!r || (guides && values[id]<signals[id].level)) continue;
      points[id]=r.points.map(locate);
      if(guides && r.trace) {
        const branches=r.trace().map(branch=>{
          const world=[];
          for(const {a,b,t} of branch) {
            if(refs[a].distance>=.78 || refs[b].distance>=.78) break;
            const p=positions[a].clone().lerp(positions[b],t);
            if(p.length()>=.76) break;
            world.push(p.multiplyScalar(size).add(origin));
          }
          return world;
        });
        guides.set(points[id],branches);
      }
    }
    return {originM:origin.toArray().map(round),axis:axis.toArray().map(round),values,points,width:section?round(section.value):null,projectedLength:round(len)};
  };
}

function phase(mode,i,p) {
  if(mode==="crouch") {
    const halfDown=p.down[2];
    return i<halfDown-3?"下蹲":i<=halfDown+3?"下蹲半程":i<p.first?"入底":
      i<=p.hold?"蹲底":i<=p.last?"停留后段":i<p.up[2]-3?"起身":i<=p.up[2]+3?"起身半程":
      i<p.up[4]-3?"伸直":i<=p.up[4]+3?"近站立":"站定";
  }
  if(mode==="raise") return i<=48?"放下":i<=96?"抬臂":"回平";
  return mode==="pickup"?"搬取":mode;
}

export async function scanProfiles(sim,mode,phases,signal,detailZones=null,probes=null) {
  signal.throwIfAborted();
  const take=sim.simulate(mode,false,true), frames=take.frames[0];
  const tracks=[],missing=[],areas=[],poses=[],guides=detailZones?null:new Map();
  sim.restore((mode==="raise"?take:sim.simulate("raise",false,true)).frames[0][0]);
  // A fixed comparison needs the reference width, each requested frame,
  // its neighbours and the width preceding the first neighbour. Keep the
  // original frame numbers. Never run event detection across such gaps.
  const wanted=probes?new Set([0,...probes.flatMap(q=>[-2,-1,0,1].map(d=>q.frame+d))]):null;
  for(const zone of detailZones || scans[mode]) for(const side of ["left","right"]) {
    if(probes && !probes.some(q=>q.zone===zone && q.side===side)) continue;
    const area=jointPatch(sim,side,zone);
    if(!area) {missing.push({zone,side}); continue;}
    const [label,base,distal,region,angles]=zones[zone];
    const cameras=angles.map(a=>{
      const angle=a*area.sign;
      const track={side,zone,label:(area.sign===1?"左":"右")+label,angle,region:side+region,
        anchor:side+base,distal:side+distal,scaleMm:round(area.size*1000),
        parts:area.parts,frames:[]};
      tracks.push(track);
      return {track,read:sampler(area,zone,angle,guides)};
    });
    areas.push({area,cameras});
  }
  for(const [i,pose] of frames.entries()) {
    if(wanted && !wanted.has(i)) continue;
    signal.throwIfAborted();
    sim.restore(pose);
    const stage=phase(mode,i,phases);
    poses.push({frame:i,phase:stage,bend:bendSample(name=>xyz(sim.rawBone(name)).toArray())});
    for(const {area,cameras} of areas) {
      const basis=area.update();
      for(const {track,read} of cameras) track.frames[i]={frame:i,phase:stage,...read(basis,i)};
    }
    if(i%8===7) await new Promise(resolve=>setTimeout(resolve,0));
  }
  for(const track of tracks) {
    track.coverage=Object.fromEntries(Object.keys(signals).map(key=>
      [key,track.frames.filter(f=>f.values[key]!=null).length]));
    if(wanted) continue;
    track.events=Object.keys(signals).flatMap(id=>runs(track.frames,id));
    const selected=selectEvents(track);
    for(const e of track.events) {
      e.inOverview=selected.includes(e);
      e.mm=round(e.amount*track.scaleMm);
      e.shot=profileShot(mode,track,e.peak);
    }
  }
  const report={schema:1,context:{contact:null,occlusion:null,designIntent:null},
    sha:sim.sha256,mode,phases,fps:FPS,physics:false,signals,missing,poses,tracks,
    status:"仅供定位。遮挡、接触、自然挤压和缺陷归属待复查。"};
  return detailZones?{report,take}:{report,page:profilePage(report,guides)};
}

function profilePage(report,guides) {
  const {mode,tracks}=report, cells=[], links=[];
  for(const track of tracks) {
    for(const event of track.events) {
      const {metric,peak,shot}=event;
      const points=track.frames[peak].points[metric];
      const label=track.label+" "+signals[metric].name+" "+event.mm.toFixed(1)+" mm";
      links.push({shot,label:label+" · "+event.phase+" F"+event.start+"–"+event.end,layer:"studio"});
      if(event.inOverview)
        cells.push({shot,label,points,guide:guides.get(points),priority:"",layer:"studio"});
    }
  }
  const rows=timelineRows(tracks);
  return {rows,offset:100+rows.length*26,id:"profile-"+mode,title:"轮廓扫描 · "+({raise:"举臂",crouch:"深蹲",pickup:"搬取"})[mode],
    check:"抽看 "+cells.length+" 格 / "+links.length+" 段 · 青圈定位，弧线示意当前轮廓，不代表修形目标。请回到原动作换角度复核。",
    cells,links};
}
