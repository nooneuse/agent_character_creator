// SPDX-License-Identifier: Apache-2.0
import { Vector2 } from "three";
import { bendSample, squatPhases, poseSheets } from "./rig_poses.js";
import { scenarios, FPS } from "./skirt_motion.js";
import { lightingSnapshot } from "./preview_lighting.js";

const size = 380, gap = 10, caption = 56, top = 100;
const layers = {studio:"原材质", clay:"灰模", base:"底色", ink:"剪影"};
const font = 'system-ui, sans-serif';

export function rigPlan(sim) {
  if (!sim.hasLibrary) throw Error("动作库缺失，请补齐内置动作后重试。");
  const take = sim.simulate("crouch",false,true);
  const samples = take.frames[0].map(frame=>{
    sim.restore(frame);
    return bendSample(name=>{
      const node = sim.rawBone(name);
      if (!node) throw Error("缺少骨骼 · "+name);
      return node.matrixWorld.elements.slice(12,15);
    });
  });
  const missing = [];
  for (const side of ["left","right"]) {
    for (const bone of ["Shoulder","Toes","ThumbDistal","IndexDistal","MiddleDistal","RingDistal","LittleDistal"]) {
      if (!sim.rawBone(side+bone)) missing.push(side+bone);
    }
  }
  const phases = squatPhases(samples);
  return {sha:sim.sha256, fps:FPS, phases, missing, sheets:poseSheets(phases),
    status:"待目视复查。未覆盖连续动作、物理重置和遮挡内侧，缺少的骨骼单独核对。"};
}

function layout(i,cols) {
  return {x:gap+(i%cols)*(gap+size),y:top+Math.floor(i/cols)*(gap+size+caption)};
}

export function sheetIndex(canvas,event) {
  const cols = (canvas.width-gap)/(size+gap);
  const box = canvas.getBoundingClientRect();
  const x = (event.clientX-box.left)*canvas.width/box.width;
  const y = (event.clientY-box.top)*canvas.height/box.height;
  const index = Math.floor((y-top)/(size+caption+gap))*cols+Math.floor((x-gap)/(size+gap));
  const p = layout(index,cols);
  if (index>=0 && x>=p.x && x<p.x+size && y>=p.y && y<p.y+size+caption) return index;
}

// Simulate in chronological order, then seek. Keep only one additional clip in memory.
export async function drawRigSheet(sim,renderer,page,signal) {
  const canvas = document.createElement("canvas");
  const cols = page.columns || 4;
  canvas.width = (gap+size)*cols+gap;
  canvas.height = top+Math.ceil(page.cells.length/cols)*(gap+size+caption);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#101e30";
  ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle = "#eff6ff";
  ctx.font = "bold 30px "+font;
  ctx.fillText(page.title,20,41);
  ctx.fillStyle = "#76e3cf";
  ctx.font = "19px monospace";
  ctx.fillText("SHA "+sim.sha256.slice(0,12)+"   /   "+FPS+" fps",canvas.width-356,39);
  ctx.font = "19px "+font;
  ctx.fillStyle = "#c6d9ed";
  ctx.fillText(page.check,20,79,canvas.width-40);
  const light = lightingSnapshot();
  for (const mode of new Set(page.cells.map(c=>c.shot.mode))) {
    signal.throwIfAborted();
    const take = sim.simulate(mode,false,!page.cells.some(c=>c.shot.mode===mode && c.shot.physics));
    for (const [i,{shot,layer,label,priority}] of page.cells.entries()) {
      if (shot.mode!==mode) continue;
      signal.throwIfAborted();
      const {x,y} = layout(i,cols);
      const {frame,angle,physics} = shot;
      const ratio = renderer.getPixelRatio();
      const original = renderer.getSize(new Vector2());
      try {
        renderer.setDrawingBufferSize(size,size,1);
        const view = {...shot,silhouette:layer==="ink", surface:layer==="ink"?null:layer};
        sim.draw(ctx,take,frame,Number(physics),x,y,size,view,renderer);
        if (renderer.getContext().isContextLost()) throw Error("渲染中断，请重新载入预览。");
      } finally {
        renderer.setDrawingBufferSize(original.x,original.y,ratio);
      }
      ctx.fillStyle = "#1c324b";
      ctx.fillRect(x,y+size,size,caption);
      ctx.fillStyle = priority==="P0"?"#79f1d3":"#edf5ff";
      ctx.font = "bold 18px "+font;
      ctx.fillText([priority,label,"F"+frame,angle+"°"].join("   "),x+12,y+size+23,size-24);
      ctx.fillStyle = "#c5d7e9";
      ctx.font = "16px "+font;
      ctx.fillText([scenarios[mode][0],layers[layer],physics?"物理开":"物理关"].join("  ·  "),x+12,y+size+46,size-24);
      if (i%3===2) await new Promise(resolve=>setTimeout(resolve,0));
    }
  }
  signal.throwIfAborted();
  return {canvas,light};
}

// Also available to a browser-only agent. A single source prevents mixing a
// baseline camera, hidden parts or a reference SHA into a first-build sheet.
export function bindRigViews({ui,sim,renderer,signal,prepare,jump,download}) {
  const dialog = ui("PoseBook"), menu = ui("PoseBookMenu"), info = ui("PoseBookInfo"), box = ui("PoseBookPage");
  const save = ui("PoseBookSave"), json = ui("PoseBookJson"), focus = ui("PoseBookFrame");
  const events = {signal};
  let plan, task;
  function reset() {
    task?.abort();
    save.disabled = json.disabled = focus.disabled = true;
    save.onclick = json.onclick = focus.onchange = null;
    focus.replaceChildren(new Option("定位到原动作…",""));
    box.replaceChildren();
  }
  async function render() {
    reset();
    const local = task = new AbortController();
    const page = plan.sheets[menu.selectedIndex];
    info.textContent = "取景中 · "+page.title;
    try {
      const {canvas,light} = await drawRigSheet(sim,renderer,page,local.signal);
      if (local.signal.aborted) return;
      info.textContent = "点画面回到同帧复查 · "+plan.status+
        (plan.missing.length ? " 缺骨 "+plan.missing.join("、") : "");
      const seek = i=>{
        if (!page.cells[i]) return;
        dialog.close();
        jump(page.cells[i]);
      };
      canvas.style.minWidth = (page.columns || 4)*182+"px";
      canvas.onclick = event=>seek(sheetIndex(canvas,event));
      page.cells.forEach(({label,shot},i)=>focus.add(new Option(label+" F"+shot.frame+" · "+shot.angle+"° · "+layers[page.cells[i].layer],i)));
      focus.onchange = ()=>seek(focus.value);
      box.replaceChildren(canvas);
      const name = sim.sha256.slice(0,12)+"-"+page.id;
      save.onclick = ()=>download(canvas.toDataURL(),name+".png");
      json.onclick = ()=>download(URL.createObjectURL(new Blob([JSON.stringify({...plan,sheets:[page],light},null,2)],
        {type:"application/json"})),name+".json");
      save.disabled = json.disabled = focus.disabled = false;
    } catch (err) {
      if (!local.signal.aborted) info.textContent = "未出图 · "+err.message;
    }
  }
  ui("PoseBookOpen").hidden = false;
  ui("PoseBookOpen").addEventListener("click",()=>{
    prepare();
    dialog.showModal();
    try {
      if (!plan) {
        plan = rigPlan(sim);
        menu.replaceChildren(...plan.sheets.map((p,i)=>new Option((i+1)+" · "+p.title,p.id)));
      }
      render();
    } catch (err) { info.textContent = "未取景 · "+err.message; }
  },events);
  menu.replaceChildren();
  reset();
  menu.addEventListener("change",render,events);
  ui("PoseBookClose").addEventListener("click",()=>dialog.close(),events);
  dialog.addEventListener("close",reset,events);
  signal.addEventListener("abort",()=>{ dialog.close(); reset(); },{once:true});
}
