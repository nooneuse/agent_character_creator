// SPDX-License-Identifier: Apache-2.0
import {openSession,report,capture,drawPanel,imageMatrix,sheet,format,swatch} from "./observe_render.mjs";
import {size,axes} from "./observe_mesh.mjs";
import {newView,validate} from "./observation.mjs";
import {readViews} from "./comparison_core.js";

const $=id=>document.getElementById(id);
const make=(width,height)=>Object.assign(document.createElement("canvas"),{width,height});
const el=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text});
const pressed=(button,state)=>button.setAttribute("aria-pressed",state);
const main=document.querySelector("main");
let session,view,shot,cache,mode,drag;
function error(message="") {
  $("error").textContent=message;
  $("error").hidden=!message;
}
function download(blob,name) {
  const a=el("a","");
  a.href=URL.createObjectURL(blob);
  a.download=name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}
function show(ready) {
  main.hidden=$("change").hidden=!ready;
  $("open").hidden=ready;
  $("back").hidden=!session;
  error();
}
$("change").onclick=()=>show(false);
$("back").onclick=()=>show(true);
$("open").onsubmit=async event=>{
  event.preventDefault();
  const button=event.submitter ?? $("open").querySelector(".primary");
  button.disabled=true;
  try {
    const files=[];
    for (const id of ["first","second","refs"]) for (const f of $(id).files) {
      if (f.size>512*1024**2 || (id!=="refs" && !/\.(glb|vrm)$/i.test(f.name))) throw Error("请选择有效模型和不超过 512 MiB 的文件。");
      files.push({name:f.name,bytes:new Uint8Array(await f.arrayBuffer())});
    }
    const plan=$("recipe").files[0];
    const next=await openSession(files,b=>createImageBitmap(new Blob([b])),plan?JSON.parse(await plan.text()):undefined);
    if (!plan) {
      const cameras=readViews(new URLSearchParams(location.hash.slice(1)).get("views"));
      if (cameras.length) next.views=cameras.map(c=>newView(c,next.models.length,next.images.length?0:null));
    }
    const initial=[];
    capture(next,next.views[0],make,initial);
    session?.images.forEach(img=>img.close());
    session=next;
    cache=initial;
    $("search").value="";
    $("model").replaceChildren(...session.models.map((_,i)=>new Option("模型 "+(i+1),i)));
    $("preset").replaceChildren(new Option("快速取景",""),...Object.entries(session.models[0].cameras).map(([key,c])=>new Option(c[0],key)));
    $("image").replaceChildren(new Option("不使用参考图",""),...session.images.map((_,i)=>new Option(session.sources[session.models.length+i].name,i)));
    show(true);
    activate(0);
  } catch (e) { error(e.message); }
  finally { button.disabled=false; }
};

const coords=["X · m","Y · m","Z · m","范围 m","水平 °","俯仰 °"].map((title,i)=>{
  const label=el("label",title), input=el("input","");
  input.type="number";
  input.step=i>=4?"5":"0.01";
  input.onchange=()=>{
    const camera=[...view.camera];
    camera[i+1]=input.valueAsNumber;
    setCamera(camera);
  };
  label.append(input);
  $("coords").append(label);
  return input;
});

function activate(index) {
  const next=session.views[index];
  try { capture(session,next,make,cache); }
  catch (e) {
    $("views").value=session.views.indexOf(view);
    return error(e.message);
  }
  view=next;
  mode="line";
  drag=null;
  $("pictures").replaceChildren();
  for (let i=view.image===null?0:-1;i<session.models.length;i++) {
    const fig=el("figure",""), canvas=make(size,size);
    const name=session.sources[i<0 ? session.models.length+view.image:i].name;
    fig.append(el("figcaption",(i<0?"参考图":"模型 "+(i+1))+"　"+name),canvas);
    canvas.dataset.index=i;
    bind(canvas,i);
    $("pictures").append(fig);
  }
  $("marks").replaceChildren();
  view.marks.forEach((m,i)=>{
    const row=el("div",""), name=el("input","");
    row.className="row";
    name.value=m.name;
    name.maxLength=28;
    name.setAttribute("aria-label","ABC"[i]+" 名称");
    name.onchange=()=>{
      edit(()=>m.name=name.value.trim());
      name.value=view.marks[i].name;
    };
    row.append(el("b","ABC"[i]),name);
    for (const side of ["image","model"]) {
      const b=el("button","");
      b.id=side+i;
      b.onclick=()=>{mode=side+i; draw();};
      row.append(b);
    }
    $("marks").append(row);
  });
  sync();
  list();
  draw();
}
function sync() {
  $("views").replaceChildren(...session.views.map((v,i)=>new Option((i+1)+" · "+v.camera[0],i)));
  $("views").value=session.views.indexOf(view);
  $("remove").disabled=session.views.length===1;
  $("copy").disabled=session.views.length>=16;
  $("image").value=view.image??"";
  $("axis").value=view.axis;
  $("name").value=view.camera[0];
  $("qualitative").checked=view.qualitative;
  $("opacity").value=view.opacity*100;
  coords.forEach((node,i)=>node.value=+view.camera[i+1].toPrecision(8));
}
function edit(change) {
  const previous=structuredClone(view);
  try {
    change();
    validate(view,session.models,session.images);
    draw();
    return true;
  } catch (e) {
    const index=session.views.indexOf(view);
    session.views[index]=previous;
    activate(index);
    error(e.message);
    return false;
  }
}
function setCamera(camera) {
  if (camera.every((n,i)=>n===view.camera[i])) return;
  edit(()=>{
    view.camera=camera;
    view.ends=[];
    view.marks.forEach(m=>m.model=null);
    mode="line";
  });
  sync();
}
$("angles").onclick=e=>{
  if (e.target.matches("button")) setCamera([...view.camera.slice(0,5),+e.target.value,0]);
};
$("preset").onchange=e=>{
  if (e.target.value) setCamera([...session.models[0].cameras[e.target.value]]);
  e.target.value="";
};
$("views").onchange=e=>activate(+e.target.value);
$("copy").onclick=()=>{
  session.views.push(structuredClone(view));
  activate(session.views.length-1);
};
$("remove").onclick=()=>{
  const index=session.views.indexOf(view);
  activate(index===0?1:0);
  if (view===session.views[index]) return;
  session.views.splice(index,1);
  sync();
};
$("name").onchange=()=>{
  edit(()=>view.camera[0]=$("name").value.trim());
  sync();
};
$("image").onchange=e=>{
  view.image=e.target.value===""?null:+e.target.value;
  view.marks.forEach(m=>m.image=null);
  view.ends=[];
  activate(session.views.indexOf(view));
};
$("axis").onchange=e=>{
  view.axis=e.target.value;
  view.ends=[];
  draw();
};
for (const id of ["at","probe","opacity"]) $(id).oninput=e=>{
  view[id]=+e.target.value/(id==="opacity"?100:1);
  if (id==="at") view.ends=[];
  draw();
};
$("qualitative").onchange=e=>{view.qualitative=e.target.checked; draw();};
$("gray").onclick=()=>{view.gray=!view.gray; draw();};
$("all").onclick=()=>{edit(()=>view.parts.forEach(p=>p.hidden=[])); list();};
for (const id of ["ends","line","pick"]) $(id).onclick=()=>{
  mode=id;
  if (id==="ends") view.ends=[];
  draw();
};

const filtered=()=>session.models[+$("model").value].parts.map((p,i)=>({...p,i})).filter(p=>
  (p.id+" "+p.name).toLowerCase().includes($("search").value.trim().toLowerCase()));
function toggle(index,key,id) {
  const p=view.parts[index], set=new Set(p[key]);
  if (set.has(id)) set.delete(id);
  else set.add(id);
  edit(()=>p[key]=[...set]);
}
function list() {
  const index=+$("model").value;
  const rows=filtered().map(({id,name,i})=>{
    const row=el("div","");
    row.className="row";
    for (const key of ["selected","hidden"]) {
      const box=el("input","");
      box.type="checkbox";
      box.checked=view.parts[index][key].includes(id);
      box.setAttribute("aria-label",(key==="selected"?"测量 ":"隐藏 ")+id+" "+name);
      box.onchange=()=>toggle(index,key,id);
      row.append(box);
    }
    const dot=el("i","");
    dot.style.backgroundColor=swatch(i);
    row.append(dot,el("span",id+"  "+name));
    return row;
  });
  $("parts").replaceChildren(...rows);
}
$("model").onchange=$("search").oninput=list;
$("bulk").onclick=e=>{
  if (!e.target.matches("button")) return;
  const key=e.target.value==="hide"?"hidden":"selected", p=view.parts[+$("model").value];
  edit(()=>p[key]=e.target.value==="clear"?[]:[...new Set([...p[key],...filtered().map(p=>p.id)])]);
  list();
};

const lens=make(168,168);
lens.hidden=true;
lens.id="lens";
document.body.append(lens);
function bind(canvas,index) {
  function point(e) {
    const r=canvas.getBoundingClientRect();
    return [e.clientX-r.left,e.clientY-r.top].map(n=>Math.max(0,Math.min(size-1,n*size/r.width)));
  }
  canvas.onwheel=e=>{
    if (index<0 || !e.shiftKey) return;
    e.preventDefault();
    const camera=[...view.camera];
    camera[4]*=Math.exp(Math.sign(e.deltaY)*.12);
    setCamera(camera);
  };
  canvas.onpointerdown=e=>{
    lens.hidden=true;
    const p=point(e), [x,y]=p.map(Math.round);
    if (index>=0 && e.shiftKey) {
      drag={pan:p,camera:[...view.camera]};
    } else if (mode==="pick") {
      if (index<0) return;
      const id=shot.frames[index].ids[y*size+x];
      if (id) {
        $("model").value=index;
        toggle(index,"selected",session.models[index].parts[id-1].id);
        list();
      }
      return;
    } else if (mode==="line") {
      if (index<0 && !shot.result.fit.transform) return;
      drag={line:true};
      move(e);
    } else if (mode==="ends") {
      if (index>=0) return;
      edit(()=>{
        view.ends.push(view.axis==="x"?p[0]:p[1]);
        view.ends.sort((a,b)=>a-b);
        if (view.ends.length===2) mode="line";
      });
      return;
    } else {
      const i=+mode.at(-1), side=mode.slice(0,-1);
      if ((side==="image")!==(index<0)) return;
      if (index<0) {
        const [s,,,,u,v]=imageMatrix(session.images[view.image],null,true);
        p[0]=(p[0]-u)/s;
        p[1]=(p[1]-v)/s;
      }
      edit(()=>{
        view.marks[i][side]=p;
        view.ends=[];
        mode=side==="image"?"model"+i:"line";
      });
      return;
    }
    canvas.setPointerCapture(e.pointerId);
  };
  function move(e) {
    if (!drag) return;
    const p=point(e);
    if (drag.pan) {
      const c=[...drag.camera], basis=axes(c);
      for (let k=0;k<3;k++) for (let j=0;j<2;j++) c[k+1]-=(p[j]-drag.pan[j])*c[4]/size*basis[j][k];
      setCamera(c);
    } else {
      const [a,b]=p.map(Math.round);
      const [at,probe]=view.axis==="x"?[b,a]:[a,b];
      if (view.at!==at) view.ends=[];
      Object.assign(view,{at,probe});
      draw();
    }
  }
  canvas.onpointermove=e=>{
    move(e);
    const show=!drag && ((mode==="ends" || mode.startsWith("image")) ? index<0 : mode.startsWith("model") && index>=0);
    lens.hidden=!show;
    if (!show) return;
    const [x,y]=point(e);
    lens.style.left=(e.clientX+190<innerWidth?e.clientX+16:e.clientX-182)+"px";
    lens.style.top=Math.max(0,Math.min(innerHeight-172,e.clientY-84))+"px";
    const c=lens.getContext("2d");
    c.fillStyle="#1b1f30";
    c.fillRect(0,0,168,168);
    c.drawImage(canvas,x-35,y-35,70,70,0,0,168,168);
    c.fillStyle="#fe4762";
    c.fillRect(83,0,2,168);
    c.fillRect(0,83,168,2);
  };
  canvas.onpointerleave=()=>lens.hidden=true;
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>drag=null;
}

function draw() {
  shot=capture(session,view,make,cache);
  error();
  const r=shot.result, fit=r.fit;
  const raw=mode.startsWith("image");
  for (const canvas of $("pictures").querySelectorAll("canvas")) {
    drawPanel(canvas,session,view,shot,+canvas.dataset.index,raw);
  }
  for (const id of ["ends","line","pick"]) pressed($(id),mode===id);
  pressed($("gray"),view.gray);
  $("at").value=view.at;
  $("probe").value=view.probe;
  $("ends").disabled=$("opacity").disabled=!fit.transform;
  view.marks.forEach((m,i)=>{
    for (const side of ["image","model"]) {
      const b=$(side+i);
      b.disabled=side==="image" && view.image===null;
      b.textContent=(side==="image"?"原图":"模型")+(m[side]?" ✓":"");
      pressed(b,mode===b.id);
    }
  });
  $("hint").textContent=({line:"拖动定位，白点选取开口",pick:"点击模型切换测量部件",ends:"在对齐图上依次点开口两端"})[mode] ??
    ("点选"+(raw?"原图":"模型")+"中的 "+view.marks[+mode.at(-1)].name);
  $("quality").textContent=fit.quality+(fit.residual!=null?" · C 点偏差为 AB 的 "+(100*fit.residual).toFixed(1)+"%":"");
  const table=el("table","");
  function row(values,header=false,delta=false) {
    const tr=table.insertRow();
    if (delta) tr.className="delta";
    for (const value of values) tr.append(el(header?"th":"td",value));
  }
  row(["投影 · mm",...view.axis==="x"?["左界","右界"]:["上界","下界"],"净宽","净宽 / AB"],true);
  function reading(label,span,delta=false) {
    const f=n=>n==null?"—":(delta && n>0?"+":"")+n.toFixed(2);
    row([label,f(span?.startMm),f(span?.endMm),span?f(span.widthMm):"未测",span?.ratio?.toFixed(3)??"—"],false,delta);
  }
  if (view.image!==null) reading("参考图 · 换算",r.reference);
  r.readings.forEach((m,i)=>reading("模型 "+(i+1),m.focus));
  if (r.secondMinusFirst) reading("模型 2 − 1",r.secondMinusFirst,true);
  r.modelMinusReference.forEach((d,i)=>{if (d) reading("模型 "+(i+1)+" − 图",d,true);});
  $("readings").replaceChildren(table);
  $("note").textContent=["二维可见投影，非三维截面。",fit.baseline?"原点为 AB 中点。":"原点为画面中心。",
    "+ 向右或向下。",r.mmPerPixel.toFixed(4)+" mm/px。",
    view.parts.some(p=>!p.selected.length)?"请在部件中选中开口两侧。":"",
    ...new Set(session.models.flatMap(m=>m.warnings))].join(" ");
  $("ranges").replaceChildren();
  r.readings.forEach(({coverage,gaps},i)=>{
    for (const [label,spans] of [["覆盖",coverage],["空隙",gaps]]) {
      $("ranges").append(el("b","模型 "+(i+1)+" · "+label+" "+spans.length+" 段"));
      for (const s of spans) {
        const names=s.parts.map(id=>session.models[i].parts.find(p=>p.id===id).name);
        $("ranges").append(el("div",format(s)+"　"+names.join(" → ")+(s.clipped?"（画面截断）":"")));
      }
    }
  });
}
$("png").onclick=()=>{
  const out=sheet(session,view,shot,make);
  out.toBlob(b=>download(b,"observation.png"));
};
$("save").onclick=()=>{
  try {
    const results=session.views.map(v=>v===view?shot.result:capture(session,v,make).result);
    download(new Blob([JSON.stringify(report(session,results),null,2)],{type:"application/json"}),"observation.json");
  } catch (e) { error(e.message); }
};
