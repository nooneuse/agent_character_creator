// SPDX-License-Identifier: Apache-2.0
import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { createLights } from "./preview_lighting.js";
import { presets, previewBackground } from "./lighting_settings.js";
import { library, bindMotions, loadMotions, addMotionOptions } from "./motion_library.js";
import { dynamicsActions, poseAt, scenarios, FPS, WARMUP } from "./skirt_motion.js";
import { attachmentActions } from "./attachment_motion.js";
import { placement } from "./part_fit.mjs";

const ui = id=>document.getElementById(id);
const V = T.Vector3, rad = Math.PI/180;
const actions = {...scenarios,rest:["T 姿势",0,{0:"静置"}]};

export async function viewer(onEdit) {
  const canvas = document.querySelector("canvas");
  const renderer = new T.WebGLRenderer({canvas,antialias:true,preserveDrawingBuffer:true});
  renderer.setPixelRatio(Math.min(1.6,devicePixelRatio));
  const scene = new T.Scene(), root = new T.Group();
  scene.add(root);
  const lights = createLights(scene,"vrm");
  const env = new RoomEnvironment(), pm = new T.PMREMGenerator(renderer);
  scene.environment = pm.fromScene(env,.04).texture;
  pm.dispose(); env.dispose();
  const camera = new T.OrthographicCamera(-1,1,1,-1,.01,50);
  const tool = new TransformControls(camera,canvas);
  scene.add(tool.getHelper());
  tool.setSize(.68);
  const orbit = new OrbitControls(camera,canvas);
  const proxy = new T.Object3D();
  const banks = await loadMotions();
  let avatar,hips,hipY,animate,initial,parts=[],current,mode="off",holding=false;
  let action="stride",frame=92,playing=false,focus=false,dirty=true,last=0;
  const tracked = new V();
  const mark = ()=>{dirty=true;};
  orbit.addEventListener("change",mark);
  tool.addEventListener("change",mark);
  new ResizeObserver(mark).observe(canvas);
  function refreshLighting() {
    lights.update(false,presets[ui("light").value]);
    scene.background.set(previewBackground("vrm",ui("bg").value,document.documentElement.dataset.theme));
    mark();
  }
  ui("light").onchange=ui("bg").onchange=refreshLighting;
  window.addEventListener("studio-theme-change",refreshLighting);
  refreshLighting();

  function adjust(p) {
    const trs = placement(p.pivot,p.pose);
    p.mount.position.fromArray(trs.translation);
    p.mount.quaternion.fromArray(trs.rotation);
    p.mount.scale.fromArray(trs.scale);
    if (p===current && !tool.dragging) {
      proxy.position.fromArray(p.pivot).add(new V(...p.pose.slice(0,3)).multiplyScalar(.001));
      proxy.quaternion.copy(p.mount.quaternion);
      proxy.scale.copy(p.mount.scale);
    }
  }
  function visibility() {
    for (const p of parts) for (const mesh of p.meshes) mesh.visible = !holding && !p.hidden;
    if (current && !current.hidden && !holding && !playing && mode!=="off") {
      tool.setMode(mode);
      tool.setSpace("local");
      tool.attach(proxy);
    } else tool.detach();
    ui("tag").textContent=holding ? "原版" : current ? current.name+" · "+current.anchor : "原角色";
    mark();
  }
  function select(p) {
    current=p;
    proxy.removeFromParent();
    if (p) { p.mount.parent.add(proxy); adjust(p); }
    else focus=false;
    visibility();
  }
  function pause() {
    playing=false;
    ui("play").textContent="播放";
    visibility();
  }
  function step(f) {
    if (library[action]) animate(action,f);
    else if (action!=="rest") poseAt(action,f,root,hips,hipY,
      (b,x,y,z)=>avatar.humanoid.getNormalizedBoneNode(b)?.rotation.set(x,y,z));
    root.updateMatrixWorld(true);
    if (ui("physics").checked) avatar.update(1/FPS);
    else { avatar.humanoid.update(); avatar.nodeConstraintManager?.update(); }
  }
  function seek(f,restart=false) {
    if (!avatar) return;
    const end = actions[action][1];
    f=T.MathUtils.clamp(Math.round(f),0,end);
    if (restart || f<frame) {
      for (const [o,p,q,s] of initial) {o.position.copy(p); o.quaternion.copy(q); o.scale.copy(s);}
      for (const p of parts) adjust(p);
      if (library[action]) animate(action,0);
      if (attachmentActions[action]) poseAt(action,0,root,hips,hipY,
        (b,x,y,z)=>avatar.humanoid.getNormalizedBoneNode(b)?.rotation.set(x,y,z));
      avatar.humanoid.update();
      root.updateMatrixWorld(true);
      avatar.springBoneManager?.reset();
      if (ui("physics").checked) for (let j=0;j<(attachmentActions[action] ? FPS*2 : WARMUP);j++) step(0);
      frame=-1;
    }
    while (frame<f) step(++frame);
    ui("seek").value=frame;
    ui("frame").textContent="F"+frame+" / "+end;
    mark();
  }
  function changeAction(name,f=0) {
    pause();
    action=name;
    ui("motion").value=name;
    ui("seek").max=actions[name][1];
    ui("play").disabled=name==="rest";
    ui("keys").replaceChildren();
    for (const [key,label] of Object.entries(actions[name][2])) {
      const b=document.createElement("button");
      b.textContent=label+" · F"+key;
      b.onclick=()=>{pause(); seek(+key);};
      ui("keys").append(b);
    }
    seek(f,true);
  }
  tool.addEventListener("dragging-changed",e=>{
    orbit.enabled=!e.value;
    if (!e.value && current) {adjust(current); seek(frame,true);}
  });
  tool.addEventListener("objectChange",()=>{
    const old=current.pose;
    const offset=proxy.position.clone().sub(new V(...current.pivot)).multiplyScalar(1000).toArray();
    const angles=proxy.rotation.toArray().slice(0,3).map(a=>a/rad);
    const scale=proxy.scale.toArray().sort((a,b)=>Math.abs(b-old[6]/100)-Math.abs(a-old[6]/100))[0];
    const next=mode==="scale" ? [...old.slice(0,6),T.MathUtils.clamp(scale*100,5,500)] :
      mode==="rotate" ? [...old.slice(0,3),...angles,old[6]] :
        [...offset.map(n=>T.MathUtils.clamp(n,-3000,3000)),...old.slice(3)];
    current.pose=next.map(n=>Math.round(n*100)/100);
    adjust(current); mark(); onEdit();
  });
  function aim(angle) {
    const d=angle*rad;
    camera.position.copy(orbit.target).add(new V(Math.sin(d)*4,.36,Math.cos(d)*4));
    orbit.update();
    for (const b of document.querySelectorAll("[data-angle]")) b.classList.toggle("active",+b.dataset.angle===angle);
    mark();
  }
  function follow() {
    const dest=focus && current ? proxy.getWorldPosition(new V()) : hips.getWorldPosition(new V());
    if (!focus) dest.y-=.10;
    camera.position.add(dest.clone().sub(tracked));
    orbit.target.add(dest.clone().sub(tracked));
    tracked.copy(dest);
    orbit.update();
  }
  function framing(close) {
    focus=close && !!current;
    ui("focus").classList.toggle("active",focus);
    camera.zoom=1;
    orbit.target.copy(tracked);
    orbit.update(); mark();
  }
  function draw() {
    if (!avatar) return;
    if (!tool.dragging) follow();
    const w=canvas.clientWidth, h=canvas.clientHeight, aspect=w/h;
    if (!w || !h) return;
    const size=focus ? Math.max(.54,.48/aspect) : Math.max(1.98,1.85/aspect);
    Object.assign(camera,{top:size/2,bottom:-size/2,left:-size*aspect/2,right:size*aspect/2});
    camera.updateProjectionMatrix();
    const sz=renderer.getSize(new T.Vector2());
    if (sz.x!==w || sz.y!==h) renderer.setSize(w,h,false);
    renderer.render(scene,camera);
    dirty=false;
  }
  function loop(t) {
    if (playing && avatar) {
      const duration=1000/(FPS*Number(ui("speed").value));
      const n=Math.min(8,Math.floor((t-last)/duration));
      if (n>0) {
        last=Math.max(last+n*duration,t-duration);
        seek(frame===actions[action][1] ? 0 : frame+n);
      }
    }
    if (dirty && avatar) draw();
    requestAnimationFrame(loop);
  }
  addMotionOptions(ui("motion"));
  for (const id of [...Object.keys(attachmentActions),...Object.keys(dynamicsActions),"raise","rest"])
    ui("motion").add(new Option(actions[id][0],id));
  ui("motion").onchange=e=>changeAction(e.target.value);
  ui("play").onclick=()=>{
    if (playing) return pause();
    if (!avatar) return;
    playing=true; last=performance.now(); ui("play").textContent="暂停"; visibility();
  };
  ui("prev").onclick=()=>{ pause(); seek(frame-1); };
  ui("next").onclick=()=>{ pause(); seek(frame+1); };
  ui("seek").oninput=e=>{pause(); seek(+e.target.value);};
  ui("physics").onchange=ui("reset").onclick=()=>seek(frame,true);
  for (const b of document.querySelectorAll("[data-angle]")) b.onclick=()=>aim(+b.dataset.angle);
  const buttons=document.querySelectorAll("[data-tool]");
  function setTool(next) {
    mode=next;
    pause();
    for (const item of buttons) item.classList.toggle("active",item.dataset.tool===next);
  }
  for (const b of buttons) b.onclick=()=>setTool(b.dataset.tool);

  // Only a tap on the background dismisses the handles. Orbit and gizmo drags
  // can both finish over empty space, including after returning to the start.
  let tap;
  const travelled=e=>Math.hypot(e.clientX-tap.x,e.clientY-tap.y)>4;
  canvas.addEventListener("pointerdown",e=>{
    tap=e.isPrimary && e.button===0 && tool.object && !tool.dragging ?
      {id:e.pointerId,x:e.clientX,y:e.clientY} : null;
  });
  canvas.addEventListener("pointermove",e=>{if (tap && travelled(e)) tap=null;});
  canvas.addEventListener("pointercancel",()=>{tap=null;});
  canvas.addEventListener("pointerup",e=>{
    const dismiss=tap && tap.id===e.pointerId && !travelled(e) && tool.object && !tool.dragging;
    tap=null;
    if (!dismiss) return;
    const rect=canvas.getBoundingClientRect();
    const ray=new T.Raycaster();
    ray.setFromCamera(new T.Vector2(2*(e.clientX-rect.left)/rect.width-1,
      1-2*(e.clientY-rect.top)/rect.height),camera);
    const meshes=[];
    avatar.scene.traverseVisible(o=>{
      if (!o.isMesh) return;
      // A cached skinned bound may still describe the previous pose.
      if (o.isSkinnedMesh) {
        o.computeBoundingSphere();
        if (o.boundingBox) o.computeBoundingBox();
      }
      meshes.push(o);
    });
    if (!ray.intersectObjects(meshes,false).length) setTool("off");
  });
  ui("compare").onpointerdown=e=>{
    e.currentTarget.setPointerCapture(e.pointerId); holding=true; visibility();
  };
  ui("compare").onlostpointercapture=()=>{holding=false; visibility();};
  ui("focus").onclick=()=>framing(true);
  ui("whole").onclick=()=>framing(false);
  aim(145);
  requestAnimationFrame(loop);

  // Convert in the bind pose. Sampling the active action here would bake a
  // head turn or a crouch into the saved installation.
  let rest;
  function relocate(p,anchor) {
    const delta=rest.get(anchor).clone().invert().multiply(rest.get(p.anchor));
    const pivot=new V(...p.pivot);
    const offset=new V(...p.pose.slice(0,3)).multiplyScalar(.001)
      .add(pivot).applyQuaternion(delta).sub(pivot).multiplyScalar(1000);
    const rotation=delta.multiply(new T.Quaternion(...placement(p.pivot,p.pose).rotation));
    const angles=new T.Euler().setFromQuaternion(rotation,"XYZ");
    const values=[...offset.toArray(),...angles.toArray().slice(0,3).map(a=>a/rad)];
    return [...values.map(x=>Math.round(x*1e6)/1e6),p.pose[6]];
  }
  async function load(bytes,rows) {
    pause();
    const loader=new GLTFLoader().register(parser=>new VRMLoaderPlugin(parser));
    const gltf=await loader.parseAsync(bytes.buffer,"");
    const next=gltf.userData.vrm;
    if (!next) throw Error("请选择 VRM 1.0 角色。");
    const nodes=gltf.parser.json.nodes;
    const orientations=new Map();
    for (const role of Object.keys(gltf.parser.json.extensions.VRMC_vrm.humanoid.humanBones)) {
      const bone=next.humanoid.getRawBoneNode(role);
      if (bone) orientations.set(role,bone.getWorldQuaternion(new T.Quaternion()).normalize());
    }
    for (const p of rows) {
      const i=nodes.findIndex(n=>n.extras?.accPart?.id===p.id);
      const data=nodes[i].extras.accPart;
      p.pivot=data.pivot;
      p.mount=await gltf.parser.getDependency("node",i);
      p.meshes=await Promise.all(data.meshes.map(j=>gltf.parser.getDependency("node",j)));
    }
    select(null);
    if (avatar) {root.remove(avatar.scene); VRMUtils.deepDispose(avatar.scene);}
    avatar=next; rest=orientations;
    parts=rows;
    root.position.set(0,0,0); root.quaternion.identity();
    root.add(avatar.scene);
    hips=avatar.humanoid.getNormalizedBoneNode("hips");
    hipY=hips.position.y;
    animate=bindMotions(avatar.humanoid,banks);
    initial=[];
    root.traverse(o=>{
      if (o.isMesh) o.frustumCulled=false;
      else initial.push([o,o.position.clone(),o.quaternion.clone(),o.scale.clone()]);
    });
    changeAction(action,frame);
    framing(false);
  }
  return {load,select,visibility,relocate,focus:()=>framing(true),edit(done) {
    pause(); adjust(current); if (done) seek(frame,true); mark();
  }};
}
