// SPDX-License-Identifier: Apache-2.0
import { createFlow } from "./flow_guide.js";
import { repairOptions } from "./attachment_repair.js";
import { anchors, describe, inspect, install } from "./part_package.mjs";
import { neutral, recipe, sha256 } from "./part_fit.mjs";

const ui = id=>document.getElementById(id);
const params=new URLSearchParams(location.search);
const pid=params.get("project"), revision=Number(params.get("revision"));
const api="/api/projects/"+encodeURIComponent(pid);
let target,hash,view,active,prepared,dirty=false,rows=[];
let available=[];
const draw=createFlow(document.querySelector("aside"), "部件组装步骤",
  {add:"添加部件",tune:"调整位置",review:pid?"验收接回":"下载试装"},visit);
let step="add";
function visit(next) {
  step=next;
  ui("prepare").hidden=!pid || !!prepared;
  const progress=rows.length ? `已添加 ${rows.length} 个部件` : "可选阶段";
  const disabled=rows.length ? [] : ["tune","review"];
  const done=rows.length ? ["add"] : [];
  const tune=["微调位置与挂点 →",()=>visit("tune")];
  const add=["选择部件包 .accpart",()=>ui("files").click()];
  if (step==="add") {
    draw(step,{progress,done,disabled,title:target?"为角色添加附件":pid?"读取当前角色":"选择要试装的角色",
      hint:target?"可以同时添加翅膀、尾巴等部件。没有部件包时，可从其他模型制作。"
        :pid?"需要第五、六阶段生成的预览。没有附件也可以直接去发布。":"先打开本地 VRM，再添加部件。试装只生成新文件。",
      action:target?(rows.length?tune:add):pid?["返回表情制作",()=>location.assign("/?"+new URLSearchParams({project:pid,tab:"expressions"}))]
        :["选择本地 VRM",()=>ui("base").click()]});
  } else if (step==="tune") {
    draw(step,{progress,done,disabled,title:"检查位置和动作跟随",
      hint:"选择部件调整挂点、角度和大小，播放动作检查贴合。隐藏的部件也会一起装入。",
      action:[pid?"去生成验收副本 →":"去下载试装版 →",()=>visit("review")],
      more:[["继续添加",()=>visit("add")]]});
  } else {
    draw(step,{progress,done,disabled,
      title:prepared?"先看动作，再决定是否接回":pid?"在副本中验收组装":"保留原版，下载试装结果",
      hint:prepared?"检查贴合、碰撞和表情。可选做物理修复，确认接回后才会更新角色。"
        :pid?"生成可编辑的验收副本和预览。不会改动当前项目里的正式模型。":"本地试装不写入项目。要接回角色，请从 Studio 的部件组装入口打开。",
      action:prepared?"dynamic":pid?"prepare":"download",more:[tune]});
  }
}
if (pid) {
  ui("skip").hidden=false;
  ui("skip").href="/?"+new URLSearchParams({project:pid,tab:"vrm"});
}
function plan(parts=rows) {
  // Old clients ignore extra fields, so require v2 when dropping an override would change the fit.
  const entries=parts.map(({id,name,pose,recommended,anchor,original})=>({
    id,name,pose,recommended,...(anchor===original?{}:{anchor})
  }));
  return {version:entries.some(p=>p.anchor)?2:1,target:hash,parts:entries};
}
const build=()=>install(target,rows.map(p=>p.bytes),plan());
const status=(text,error=false)=>{
  ui("status").textContent=text;
  ui("status").classList.toggle("error",error);
};
function changed(value=true) {
  dirty=value;
  ui("state").textContent=value?"有未保存调整":"";
  const wasPrepared=!!prepared;
  prepared=null; ui("review").hidden=true;
  if (wasPrepared) visit(rows.length?"tune":"add");
}
function busy(message) {
  ui("loading").textContent=message;
  ui("loading").hidden=!message;
  document.querySelector("main").inert=!!message;
  document.querySelector("header").inert=!!message;
}
async function run(message,fn) {
  busy(message); status("");
  try { await fn(); }
  catch(e) {status(e.message,true); console.error(e);}
  finally {busy("");}
}
function download(name,data) {
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([data]));
  a.download=name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),60000);
}
function draft(write) {
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open("acc-fitting",1);
    open.onupgradeneeded=()=>open.result.createObjectStore("drafts");
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result, tx=db.transaction("drafts",write?"readwrite":"readonly");
      const store=tx.objectStore("drafts"), key=JSON.stringify([pid,hash]);
      const request=write?store.put({plan:plan(),active:active?.id,files:rows.map(p=>p.bytes)},key):store.get(key);
      tx.oncomplete=()=>resolve(request.result);
      tx.onabort=()=>reject(tx.error);
      db.close();
    };
  });
}
function files(id,fn) {
  ui(id).onchange=e=>{
    const selection=[...e.target.files];
    e.target.value="";
    if (selection.length) run("正在读取文件…",()=>fn(selection));
  };
}
const read=async f=>new Uint8Array(await f.arrayBuffer());
async function item(bytes) {
  const {id,name,anchor,springs,source,usage}=await inspect(bytes);
  return {bytes,id,name,anchor,original:anchor,source,usage,count:springs.length,pose:[...neutral],recommended:[...neutral],hidden:false};
}
function applyPlan(next,input) {
  const settings=recipe(input,hash,next.map(p=>p.id));
  return next.map((p,i)=>({...p,...settings[i],anchor:settings[i].anchor??p.original}));
}
const labels={hips:"骨盆",spine:"脊柱",chest:"胸部",upperChest:"上胸",neck:"颈部",head:"头部",jaw:"下颌"};
function choices(select,p) {
  select.replaceChildren();
  if (!p) return;
  for (const key of available) {
    const text=labels[key]?labels[key]+" · "+key:key;
    select.add(new Option(text+(key===p.original?"（默认）":""),key));
  }
  select.value=p.anchor;
}
async function chooseMissing(p) {
  const dialog=ui("choose");
  ui("missing").textContent=p.name+" 的默认挂点 "+p.original+" 在这个角色上不存在。要让它跟随哪根骨骼？";
  choices(ui("alternative"),p);
  ui("confirmAnchor").disabled=true;
  ui("alternative").onchange=()=>{ui("confirmAnchor").disabled=!ui("alternative").value;};
  dialog.returnValue="";
  const closed=new Promise(resolve=>dialog.onclose=resolve);
  dialog.showModal();
  await closed;
  if (dialog.returnValue!=="ok") return false;
  p.anchor=ui("alternative").value;
  return true;
}
function moveTo(anchor,pose) {
  return run("正在更新挂点…",async()=>{
    try {
      const adjusted=pose??view.relocate(active,anchor);
      const next=rows.map(p=>p===active?{...p,anchor,pose:[...adjusted]}:p);
      const close=ui("focus").classList.contains("active");
      await replace(next,active.id);
      if (close) view.focus();
      changed();
    } finally {ui("anchor").value=active.anchor;}
  });
}
function fields() {
  for (const control of ui("values").querySelectorAll("input")) {
    const i=+control.dataset.index;
    const value=active?.pose[i]??neutral[i];
    control.value=control.type==="number"?Math.round(value*1000)/1000:value;
  }
}
function render() {
  ui("items").replaceChildren();
  if (!rows.length) ui("items").textContent="从 .accpart 文件添加双翼、尾巴或其他附件。";
  for (const p of rows) {
    const card=document.createElement("div");
    card.className="item"+(p===active?" active":"");
    const button=(label,fn)=>{
      const b=document.createElement("button");
      b.textContent=label;
      b.onclick=fn;
      card.append(b);
      return b;
    };
    const title=button(p.name,()=>{active=p; render();});
    title.className="title";
    title.title=p.source.name+" · "+p.usage;
    const caption=document.createElement("small");
    caption.textContent=p.anchor+" · "+p.count+" 条物理链";
    title.append(caption);
    button(p.hidden?"显示":"隐藏",()=>{p.hidden=!p.hidden;render();});
    button("移除",()=>run("正在更新部件…",async()=>{
      await replace(rows.filter(q=>q!==p),p===active?null:active.id);
      changed();
    }));
    ui("items").append(card);
  }
  ui("usage").textContent=active ? active.source.name+" · "+active.usage : "";
  choices(ui("anchor"),active);
  ui("anchorNote").textContent=!active ? "" : active.anchor===active.original ?
    "更换后移到新挂点，保留静置朝向和缩放。" :
    "原挂点 "+active.original+"。物理中心与碰撞体沿用包内设置，请播放动作检查。";
  view.select(active);
  fields();
  ui("tune").disabled=!active;
  ui("save").disabled=!target;
  ui("files").disabled=!target;
  ui("focus").disabled=!active;
  for (const id of ["plan","recipe","prepare","download","compare"]) ui(id).disabled=!rows.length;
}
async function replace(next,selected) {
  const proposed=plan(next);
  const bytes=next.length ? await install(target,next.map(p=>p.bytes),proposed) : target;
  await view.load(bytes,next);
  rows=next;
  active=rows.find(p=>p.id===selected)??rows[0];
  visit(rows.length?"tune":"add");
  render();
}
async function load(bytes,title) {
  const info=describe(bytes);
  if (info.kind!=="VRM") throw Error("请选择 VRM 1.0 底模。");
  const previous=[target,hash,available];
  available=anchors.filter(k=>info.anchors.includes(k));
  hash=await sha256(bytes); target=bytes;
  try {await replace([]);}
  catch(e) {[target,hash,available]=previous;throw e;}
  changed(false);
  ui("project").textContent=title;
  try {
    const saved=await draft(false);
    if (saved?.files.length) {
      const next=await Promise.all(saved.files.map(item));
      await replace(applyPlan(next,saved.plan),saved.active);
      status("已恢复上次保存的草稿。");
    }
  } catch(e) {status("未能恢复草稿 · "+e.message,true);}
}
function setupFields() {
  const axes=["X","Y","Z"];
  for (let i=0;i<7;i++) {
    if (i%3===0) {
      const h=document.createElement("h3");
      h.textContent=["位移　mm","旋转　°","等比缩放　%"][i/3];
      ui("values").append(h);
    }
    const line=document.createElement("div"), axis=document.createElement("b");
    line.className="setting"; line.append(axis);
    axis.textContent=i===6?"%":axes[i%3];
    axis.style.color=i===6?"var(--accent)":["var(--pink)","var(--ok)","var(--blue)"][i%3];
    const slider=document.createElement("input"), number=document.createElement("input");
    for (const c of [slider,number]) {
      c.type=c===slider?"range":"number"; c.dataset.index=i;
      const max=i<3?(c===slider?150:3000):i<6?(c===slider?90:360):(c===slider?180:500);
      c.min=i===6?(c===slider?30:5):-max; c.max=max; c.step=c===slider ? .1 : "any";
      c.setAttribute("aria-label",["位移","旋转","缩放"][Math.floor(i/3)]+axis.textContent+(c===slider?"滑杆":"数值"));
      c.oninput=()=>{
        if (!c.value || +c.value<c.min*1 || +c.value>c.max*1) return;
        active.pose[i]=+c.value;
        (c===slider?number:slider).value=c.value;
        view.edit(false); changed();
      };
      c.onchange=()=>{fields();view.edit(true);};
      line.append(c);
    }
    ui("values").append(line);
  }
}
async function post(route,body) {
  const res=await fetch(api+"/"+route,{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({...body,expected_revision:revision})});
  const data=await res.json();
  if (!res.ok) throw Error([data.error,data.detail].filter(Boolean).join(" ").slice(0,800));
  return data;
}
function base64(bytes) {
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(",")[1]);
    reader.onerror=()=>reject(reader.error);
    reader.readAsDataURL(new Blob([bytes]));
  });
}
function createRepair(selection) {
  return run("正在保留手调快照并创建修复副本…",async()=>{
    const {workspace,token}=prepared;
    const data=await post("rework",{action:"repair",workspace,token,...selection});
    const card=document.createElement("div");
    const title=document.createElement("b");
    title.textContent=data.task.goal;
    const open=document.createElement("a");
    open.href="/?"+new URLSearchParams({project:pid,tab:"expressions",reviewWorkspace:data.task.workspace});
    open.target="_blank"; open.rel="noopener";
    open.textContent="查看与验收 ↗";
    const copy=document.createElement("button");
    copy.textContent="复制任务包";
    const text=document.createElement("textarea");
    text.readOnly=true; text.hidden=true; text.value=data.agent_instruction;
    text.setAttribute("aria-label","附件物理修复任务包");
    copy.onclick=async()=>{
      try {
        await navigator.clipboard.writeText(text.value);
        copy.textContent="已复制";
      } catch {
        text.hidden=false; text.select(); status("请手动复制选中的任务包。");
      }
    };
    card.append(title,copy,open,text);
    ui("repairs").prepend(card);
    status("修复副本已创建。交给 Agent 后，在「查看与验收」里比较两版。");
    card.scrollIntoView({block:"nearest"});
  });
}
async function project() {
  const res=await fetch(api,{cache:"no-store"});
  if (!res.ok || (await res.json()).project.revision!==revision)
    throw Error("项目版本已变，请刷新 Studio 后重新打开。");
}
async function start() {
  const {viewer}=await import("./fit_view.mjs");
  view=await viewer(()=>{fields();changed();});
  setupFields();
  ui("local").hidden=!!pid;
  visit("add");
  render();
  files("base",async ([file])=>{
    if (dirty && !confirm("切换底模会放弃未保存调整，继续吗？")) return;
    await load(await read(file),file.name);
  });
  files("files",async items=>{
    const additions=await Promise.all(items.map(async f=>item(await read(f))));
    for (const p of additions) if (!available.includes(p.anchor) && !await chooseMissing(p)) return;
    await replace([...rows,...additions],additions[0].id);
    changed();
  });
  files("recipe",async ([file])=>{
    const next=applyPlan(rows,JSON.parse(await file.text()));
    await replace(next,active.id);
    changed(); status("已载入安装方案。");
  });
  ui("anchor").onchange=e=>moveTo(e.target.value);
  ui("restore").onclick=()=>{
    if (active.anchor!==active.original && available.includes(active.original))
      return moveTo(active.original,active.recommended);
    active.pose=[...active.recommended];
    fields(); view.edit(true); changed();
  };
  ui("save").onclick=()=>run("正在保存草稿…",async()=>{
    await draft(true);
    dirty=false; ui("state").textContent="已保存"; status("重新打开同一底模时自动恢复。");
  });
  ui("plan").onclick=()=>download("assembly.json",JSON.stringify(plan(),null,2));
  ui("download").onclick=()=>run("正在生成试装 VRM…",async()=>download("try-on.vrm",await build()));
  ui("prepare").onclick=()=>run("正在副本里组装 Blender 工程并重新导出…",async()=>{
    if (rows.some(p=>p.hidden) && !confirm("隐藏的部件也会装进副本，要继续吗？")) return;
    if (rows.reduce((n,p)=>n+p.bytes.length,0)>89*1024**2) throw Error("部件总大小超过 89 MiB，请分批组装。");
    const packages=await Promise.all(rows.map(p=>base64(p.bytes)));
    prepared=await post("parts/prepare",{plan:plan(),packages});
    ui("pair").hidden=!prepared.comparison;
    ui("pair").href=prepared.comparison||"#";
    ui("dynamic").href=prepared.viewer+(prepared.attachment_options ? "&compare=reversal" : "");
    ui("repairs").replaceChildren();
    repairOptions(ui("repair"),prepared.attachment_options,createRepair);
    ui("review").hidden=false;
    visit("review");
    status("验收副本已就绪。也可在第六阶段「局部返工」里找回。");
    document.querySelector(".flow-head").scrollIntoView({block:"nearest"});
  });
  ui("accept").onclick=()=>run("正在保护原版并接回…",async()=>{
    if (!prepared || !confirm("接回手调组装版？将保护当前版本并更新工程和预览。若有修复副本，它们将无法再直接接回。")) return;
    const {workspace,token}=prepared;
    const data=await post("rework",{action:"accept",workspace,token});
    dirty=false;
    location.replace("/?"+new URLSearchParams({project:pid,tab:"vrm",revision:data.revision}));
  });
  window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue="";}});
  if (pid) {
    ui("parts").href+=location.search;
    await project();
    const res=await fetch(api+"/files/exports/avatar_preview.vrm",{cache:"no-store"});
    if (!res.ok) throw Error("尚无预览 VRM。请先完成绑骨、表情，或直接跳过组装。");
    const bytes=new Uint8Array(await res.arrayBuffer());
    await project();
    await load(bytes,pid+" · rev "+revision);
  } else status("请选择本地 VRM 试装。接回项目时请从 Studio 打开。");
}
run("正在加载角色与内置动作…",start);
