// SPDX-License-Identifier: Apache-2.0
// Agent-only renderer. No browser UI, image service or model export.
import * as T from "three";
import {RoomEnvironment} from "three/addons/environments/RoomEnvironment.js";
import {loadSimulation} from "./skirt_simulation.js";
import {scenarios} from "./skirt_motion.js";

const size = 1024;
function canvas(w=size,h=size) {
  const c = document.createElement("canvas");
  c.width=w; c.height=h;
  return c.getContext("2d");
}
const png = ctx => ctx.canvas.toDataURL().split(",")[1];

// Diagnostic colour is a joint hint. A boundary can move when weights change.
function segment(name) {
  if (/UpperArm/.test(name)) return 0x1262ea;
  if (/LowerArm/.test(name)) return 0x10b899;
  if (/UpperLeg/.test(name)) return name.startsWith("left") ? 0x235aff : 0x10ce65;
  if (/LowerLeg/.test(name)) return 0x00b8af;
  if (/Foot|Toes/.test(name)) return 0xffc443;
  if (/head|neck|Eye|jaw/.test(name)) return 0x737c8d;
  return 0xff8736;
}

function diagnostic(mesh, roles) {
  const {geometry,material,userData:meta} = mesh;
  const {position,skinIndex,skinWeight} = geometry.attributes;
  const colors = new Float32Array(position.count*3), torso = new Uint8Array(position.count);
  const color = new T.Color();
  const names = mesh.skeleton?.bones.map(b=>roles.get(b) || "") || [];
  for(let i=0;i<position.count;i++) {
    let role="", max=0;
    if(skinWeight && skinIndex) for(let k=0;k<4;k++) {
      const weight=skinWeight.getComponent(i,k);
      if(weight>max) {
        role=names[skinIndex.getComponent(i,k)] || "";
        max=weight;
      }
    }
    const trunk = meta.acc_rig_group==="torso" || /^(hips|spine|chest|upperChest)$/.test(role);
    const other = meta.acc_source==="head" || (!role && !trunk);
    torso[i] = !other && trunk;
    const suit = meta.acc_material_group==="upper_clothes" && trunk;
    color.setHex(other ? 0x737c8d : suit ? 0x9736ce : trunk ? 0xff8736 : segment(role)).toArray(colors,i*3);
  }
  const geo=geometry.clone();
  geo.setAttribute("color",new T.BufferAttribute(colors,3));
  const paint=m=>new T.MeshStandardMaterial({roughness:.94,side:m.side,vertexColors:true,envMapIntensity:.35});
  const mat=Array.isArray(material)?material.map(paint):paint(material);
  return {mesh,geometry,material,geo,mat,torso,color:geo.attributes.color};
}

// Isolate bind-space triangles. Do not sample the collapsed skinned silhouette.
function chestPanels(parts,rest,delta) {
  const up=new T.Vector3().setFromMatrixPosition(rest.neck || rest.head);
  const root=new T.Vector3().setFromMatrixPosition(rest.hips);
  up.sub(root);
  const len=up.lengthSq(), point=new T.Vector3();
  const panels=[];
  for(const {mesh,geo,mat,torso} of parts) {
    if(!mesh.isSkinnedMesh || !torso.some(Boolean)) continue;
    const pos=geo.attributes.position, index=geo.index, faces=[];
    const ids=new Uint32Array(3);
    for(let i=0;i<(index?.count ?? pos.count);i+=3) {
      let height=0, trunk=0;
      for(let j=0;j<3;j++) {
        const id=ids[j]=index ? index.getX(i+j) : i+j;
        trunk+=torso[id];
        height+=point.fromBufferAttribute(pos,id).applyMatrix4(mesh.bindMatrix).sub(root).dot(up)/(3*len);
      }
      if(trunk>=2 && height>=.18 && height<=1) faces.push(...ids);
    }
    if(!faces.length) continue;
    const patch=geo.clone();
    patch.clearGroups();
    patch.setIndex(faces);
    const part=new T.Mesh(patch,Array.isArray(mat)?mat[0]:mat);
    part.matrixAutoUpdate=false;
    part.matrix.multiplyMatrices(delta,mesh.bindMatrix);
    panels.push(part);
  }
  return panels;
}

// Depth-tested part IDs protect occluders even when a hand shares the skin colour.
function hint(ctx,mask,parts,renderer,scene,camera) {
  const path=new Path2D();
  mask.forEach(([u,v])=>path.lineTo(u,v));
  path.closePath();
  const pixels=ctx.getImageData(0,0,size,size), p=pixels.data;
  const material=new T.MeshBasicMaterial({side:T.DoubleSide,vertexColors:true});
  for(const {mesh,geo,torso} of parts) {
    const ids=new Float32Array(torso.length*3);
    for(let i=0;i<torso.length;i++) ids.fill(torso[i],i*3,i*3+3);
    geo.setAttribute("color",new T.BufferAttribute(ids,3));
    mesh.material=material;
  }
  const background=scene.background;
  try {
    // Include the empty spaces between broken triangles inside the user patch.
    scene.background=new T.Color(0xffffff);
    renderer.render(scene,camera);
    ctx.drawImage(renderer.domElement,0,0);
  } finally {
    scene.background=background;
    material.dispose();
    for(const {mesh,geo,mat,color} of parts) {geo.setAttribute("color",color); mesh.material=mat;}
  }
  const ids=ctx.getImageData(0,0,size,size).data;
  let count=0;
  for(let i=0;i<p.length;i+=4) {
    if(ids[i]===255 && ids[i+1]===255 && ids[i+2]===255 &&
        ctx.isPointInPath(path,i/4%size,Math.floor(i/4/size))) {
      p[i]=p[i+1]=p[i+2]=171;
      count++;
    }
  }
  if(!count) throw Error("遮罩未覆盖躯干，请重新核对。");
  ctx.putImageData(pixels,0,0);
  return png(ctx);
}

function lockCamera(lock) {
  const camera=new T.OrthographicCamera();
  camera.matrixAutoUpdate=false;
  camera.matrix.fromArray(lock.world);
  camera.projectionMatrix.fromArray(lock.projection);
  camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
  camera.updateMatrixWorld(true);
  return camera;
}

export async function createSession(url) {
  const renderer=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
  renderer.setDrawingBufferSize(size,size,1);
  const pmrem=new T.PMREMGenerator(renderer);
  const environment=pmrem.fromScene(new RoomEnvironment(),.04).texture;
  pmrem.dispose();
  const sim=await loadSimulation(url,{environment},new AbortController().signal,true);
  if(!sim.hasLibrary) throw Error("缺少本地动作库。");
  let scene=sim.rawBone("hips");
  while(scene.parent) scene=scene.parent;
  scene.updateMatrixWorld(true);
  const rest=Object.fromEntries([...sim.boneRoles].map(([b,name])=>[name,b.matrixWorld.clone()]));
  const parts=[];
  scene.traverseVisible(m=>{if(m.isMesh) parts.push(diagnostic(m,sim.boneRoles));});
  function render({mode,region,frame,angle,tilt,zoom,x,y,mask},locked) {
    if(!Object.hasOwn(scenarios,mode) || frame>scenarios[mode][1]) throw Error("未找到动作或帧 "+mode+" "+frame);
    const take=sim.simulate(mode,true,true);
    const ctx=canvas(), images={};
    const camera=sim.draw(ctx,take,frame,0,0,0,size,{region,angle,tilt,crop:{zoom,x,y},
      surface:"studio",camera:locked && lockCamera(locked)},renderer);
    images.native=png(ctx);
    const lock={world:camera.matrixWorld.toArray(),projection:camera.projectionMatrix.toArray()};
    const paint=()=>{
      renderer.render(scene,camera);
      ctx.clearRect(0,0,size,size);
      ctx.drawImage(renderer.domElement,0,0);
      return png(ctx);
    };
    let guide=null, panels=[];
    try {
      for(const {mesh,geo,mat} of parts) Object.assign(mesh,{geometry:geo,material:mat});
      images.color=paint();
      if(!locked && region==="torso") {
        if(mask) images.masked=hint(ctx,mask,parts,renderer,scene,camera);
        const bone=rest.chest?"chest":rest.upperChest?"upperChest":null;
        if(bone) {
          const delta=sim.rawBone(bone).matrixWorld.clone().multiply(rest[bone].clone().invert());
          panels=chestPanels(parts,rest,delta);
          if(panels.length) {
            for(const {mesh} of parts) mesh.visible=false;
            scene.add(...panels);
            images.rigid=paint();
            guide={bone,delta:delta.toArray(),faces:panels.reduce((sum,m)=>sum+m.geometry.index.count/3,0)};
          }
        }
      }
      return {lock,guide,images};
    } finally {
      for(const p of panels) {scene.remove(p); p.geometry.dispose();}
      for(const {mesh,material,geometry} of parts) Object.assign(mesh,{material,geometry,visible:true});
    }
  }
  return {sha:sim.sha256, render};
}

export async function board(columns) {
  const w=560, ctx=canvas(w*columns.length,w+48);
  ctx.fillStyle="#131c2b"; ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height);
  ctx.font="20px sans-serif";
  for(const [i,[label,data]] of columns.entries()) {
    ctx.fillStyle=data ? "#dbebf6" : "#ffcc88";
    ctx.fillText(label,w*i+14,31);
    if(!data) continue;
    const img=new Image();
    img.src="data:image/png;base64,"+data;
    await img.decode();
    const scale=w/Math.max(img.width,img.height);
    ctx.drawImage(img,w*i+(w-img.width*scale)/2,48+(w-img.height*scale)/2,img.width*scale,img.height*scale);
  }
  return png(ctx);
}
