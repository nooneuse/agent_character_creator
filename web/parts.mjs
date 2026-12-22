// SPDX-License-Identifier: Apache-2.0
import { anchors, describe, inspect, pack, install } from "./part_package.mjs";

const ui = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const project = params.get("project"), revision = params.get("revision");
let source, target;
const selected = new Set(), parts = new Map();

function element(tag,text) {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

for (const role of anchors) ui("mounts").append(element("option",role));

function run(side,action) {
  return async () => {
    const status = ui(side+"Status");
    ui(side).disabled = true;
    status.className = "";
    status.textContent = "正在本地处理…";
    try {
      status.textContent = await action() || "";
    } catch (e) {
      status.className = "error";
      status.textContent = e.message;
    } finally {
      ui(side).disabled = false;
    }
  };
}

function download(bytes,name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));
  link.download = name.replace(/[^\p{L}\p{N}_.-]/gu,"_");
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),60000);
}

async function current() {
  const url = "/api/projects/" + encodeURIComponent(project);
  async function preview() {
    const res = await fetch(url,{cache:"no-store"});
    if (!res.ok) throw new Error("当前项目不可用，请重新打开。");
    const data = await res.json();
    if (String(data.project.revision)!==revision) throw new Error("项目版本已变，请从 Studio 重新打开。");
    const path = data.files?.vrm_preview;
    if (!path?.startsWith(url+"/files/")) throw new Error("当前项目还没有预览 VRM。");
    return path;
  }
  const path = await preview();
  const response = await fetch(path,{cache:"no-store"});
  if (!response.ok) throw new Error("无法读取预览 VRM。");
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (await preview()!==path) throw new Error("预览已变更，请重新打开。");
  return {name:project,revision:Number(revision),bytes};
}

function models(side,input,set) {
  const button = ui(input==="source" ? "currentSource" : "currentTarget");
  const choose = read => run(side,async () => {
    set(null);
    ui(input+"Name").textContent = "尚未选择";
    const file = await read();
    const description = describe(file.bytes);
    if (input==="target" && description.kind!=="VRM") throw new Error("目标需要 VRM 1.0。");
    set({...file,...description,name:file.name});
    ui(input+"Name").textContent = file.name + (file.revision!=null ? " · rev "+file.revision : "") +
      " · " + description.nodes.length + " 个网格";
  });
  if (project && revision) {
    button.hidden = false;
    button.textContent = project + " · rev " + revision;
    button.onclick = choose(current);
  }
  ui(input).onchange = choose(async () => {
    const [file] = ui(input).files;
    ui(input).value = "";
    return {name:file.name,bytes:new Uint8Array(await file.arrayBuffer())};
  });
}

function matches() {
  const query = ui("filter").value.toLowerCase().trim();
  return (source?.nodes ?? []).filter(({i,name,group}) =>
    (i+" "+name+" "+group).toLowerCase().includes(query));
}

function count() {
  ui("count").textContent = "已选 " + selected.size + " 件";
  ui("clear").disabled = ui("pack").disabled = !selected.size;
  ui("exportStatus").textContent = "";
}

function showNodes() {
  const list = ui("list"), rows = matches();
  list.replaceChildren();
  ui("all").disabled = !rows.length;
  if (!rows.length) list.append(element("p",source ? "没有匹配的网格" : "请先选择源模型"));
  for (const {i,name,group} of rows) {
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type="checkbox";
    box.checked=selected.has(i);
    box.onchange=()=>{ if (box.checked) selected.add(i); else selected.delete(i); count(); };
    label.append(box,"#"+i+"　"+name,element("small",group));
    list.append(label);
  }
  count();
}

models("export","source",file=>{
  source=file;
  selected.clear();
  ui("filter").value=ui("mount").value="";
  ui("mountRow").hidden=file?.kind!=="GLB";
  ui("anchorHint").hidden=!ui("mountRow").hidden;
  showNodes();
});
models("import","target",file=>{ target=file; showParts(); });
ui("filter").oninput=showNodes;
ui("all").onclick=()=>{ for (const {i} of matches()) selected.add(i); showNodes(); };
ui("clear").onclick=()=>{ selected.clear(); showNodes(); };
ui("pack").onclick=run("export",async ()=>{
  const name = ui("name").value.trim();
  const bytes = await pack(source.bytes,{name,source:source.name,revision:source.revision,
    anchor:source.kind==="GLB" ? ui("mount").value.trim() : undefined,
    nodes:[...selected],usage:ui("usage").value.trim()});
  const info = await inspect(bytes);
  download(bytes,name+".accpart");
  return "已导出 " + name + " · "+info.anchor+" · "+info.springs.length+" 条物理链";
});

function showParts() {
  ui("total").textContent=parts.size+" 个部件";
  ui("install").disabled=!parts.size || !target;
  const list = ui("parts");
  list.replaceChildren();
  if (!parts.size) list.append(element("p","添加后可查看来源、挂点和物理链。"));
  for (const {info} of parts.values()) {
    const card = document.createElement("article"), top = document.createElement("div");
    const remove = element("button","移除");
    remove.onclick=()=>{parts.delete(info.id); showParts(); ui("importStatus").textContent="";};
    top.append(element("strong",info.name),remove);
    const details = document.createElement("details"), src = info.source;
    details.append(element("summary",src.name+(src.revision!=null ? " · rev "+src.revision : "")+" · 来源与使用范围"),
      element("p",info.usage),element("p","源文件 SHA-256　"+src.sha256));
    if (src.rights?.authors?.length) details.append(element("p","原作者　"+src.rights.authors));
    if (src.rights?.modification) details.append(element("p","原许可修改条件　"+src.rights.modification));
    if (typeof src.rights?.allowRedistribution==="boolean")
      details.append(element("p",src.rights.allowRedistribution ? "原许可允许再分发" : "原许可禁止再分发"));
    card.append(top, element("p",info.anchor+"　·　"+info.meshes+" 个网格　·　"+info.images+" 张图像　·　"+
      info.springs.length+" 条物理链"),details);
    list.append(card);
  }
}

ui("bundles").onchange=run("import",async ()=>{
  const files = [...ui("bundles").files];
  ui("bundles").value="";
  const additions = new Map();
  for (const file of files) {
    const bytes = new Uint8Array(await file.arrayBuffer()), info = await inspect(bytes);
    if (parts.has(info.id) || additions.has(info.id)) throw new Error("本批未添加，重复部件 " + info.name);
    additions.set(info.id,{bytes,info});
  }
  for (const [id,part] of additions) parts.set(id,part);
  showParts();
});
ui("install").onclick=run("import",async ()=>{
  const bytes = await install(target.bytes,[...parts.values()].map(p=>p.bytes));
  download(bytes,target.name.replace(/\.vrm$/i,"")+"-tryon.vrm");
  return "已生成试装副本，原角色未修改。";
});
