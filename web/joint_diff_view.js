// SPDX-License-Identifier: Apache-2.0
import { listPoses, describePose } from "./poses.js";
import { scenarios } from "./skirt_motion.js";
import { rigPlan } from "./rig_views.js";
import { scans } from "./rig_profiles.js";
import { parseJoint, zones } from "./joint_checks.js";
import { signals } from "./profile_metrics.js";
import { checkPoses, poseInputs, pairPlan } from "./joint_plan.js";
import { surfacePairs } from "./joint_trace.js";
import { compareJoints } from "./joint_review.js";
import { changes, limitations } from "./joint_changes.js";
import { areaName, drawJointDiff, rowAt, signalText } from "./joint_diff_sheet.js";

const options=(select,items)=>select.replaceChildren(...items.map(([id,name])=>new Option(name,id)));
const sources={
  historical:["有姿态记录",c=>c.entries.length],
  manual:["指定帧",c=>c.manual],
  first:["仅基线自动选中",c=>c.selected[0] && !c.selected[1]],
  second:["仅本稿自动选中",c=>!c.selected[0] && c.selected[1]],
  urgent:["任一稿优先排查",c=>c.rigs.some(r=>r.outcome==="urgent")],
  ...Object.fromEntries(["P00","P0","P1","P2"].map(p=>[p,[p,c=>c.priority===p]])),
  ...Object.fromEntries(Object.entries(changes).map(([k,title])=>[k,[title,c=>c.tags.includes(k)]])),
};
const rowLabel=c=>[areaName(c),"F"+c.frame,c.priority,signalText(c)||c.tags.map(k=>changes[k]).join(" · ")].filter(Boolean).join("  ");

export function bindJointDiff({ui,sims,links,labels,renderer,signal,prepare,jump,download,currentShot}) {
  const el=id=>ui("Diff"+id);
  const dialog=el(""), mode=el("Mode"), pair=el("Pair"), target=el("Target"), frame=el("Frame");
  const box=el("Page"), info=el("Info"), group=el("Filter"), area=el("Area"), sample=el("Case");
  const metric=el("Metric"), marks=el("Marks"), seek=el("Jump"), session=links[0].poseSession;
  const on=(node,name,fn)=>node.addEventListener(name,fn,{signal});
  const refs=async()=>session?poseInputs(await listPoses(session),session.revision):[];
  const sides=()=>pair.value.split(",").map(Number);
  const models=()=>sides().map(i=>sims[i]);
  const coverage=report=>report.coverage.map((p,i)=>"AB"[i]+" 补测 "+p.supplemented).join(" · ");
  let task, result, shots=[], sheet, name;
  const current=()=>result.report.cases[Number(sample.value)];
  function busy(value) {
    el("Run").hidden=value;
    el("Cancel").hidden=!value;
    for(const control of [pair,mode,target]) control.disabled=value;
    frame.disabled=value || !target.value;
  }
  function reset(message="") {
    task?.abort();
    busy(false);
    result=sheet=null;
    shots=[];
    box.replaceChildren();
    info.textContent=message;
    el("Result").hidden=el("Save").disabled=el("Json").disabled=true;
  }
  function replay(shot) {
    if(!shot) return;
    dialog.close();
    jump({shot,base:sides()[0],layer:"studio"});
  }
  function render() {
    box.replaceChildren();
    sheet=null;
    el("Save").disabled=true;
    if(sample.selectedIndex<0 || !current().views.length) return;
    try {
      sheet=drawJointDiff(models(),renderer,result,Number(sample.value),{metric:metric.value,marks:marks.checked});
      sheet.canvas.title="点击上排或下排，回看对应机位和邻帧";
      sheet.canvas.onclick=e=>{
        const rect=sheet.canvas.getBoundingClientRect();
        const row=rowAt((e.clientY-rect.top)/rect.height*sheet.canvas.height);
        if(row!=null) replay(current().views[row]?.shot);
      };
      box.append(sheet.canvas);
      el("Save").disabled=false;
    } catch(err) { box.textContent=err.message; }
  }
  function show() {
    const c=sample.selectedIndex<0?null:current();
    el("Prev").disabled=sample.selectedIndex<=0;
    el("Next").disabled=!c || sample.selectedIndex===sample.options.length-1;
    const records=result.report.records.filter(r=>c?.entries.includes(r.id));
    const items=[["","回看原动作…"]];
    shots=[];
    function add(shot,label) {
      if(shots.some(s=>JSON.stringify(s)===JSON.stringify(shot))) return;
      items.push([String(shots.length),label+" · "+shot.angle+"° · F"+shot.frame+(shot.physics?" · 物理开":" · 物理关")]);
      shots.push(shot);
    }
    for(const v of c?.views||[]) add(v.shot,"同机位");
    for(const v of c?.views||[]) for(const m of v.metrics) {
      if(m.reference?.shot) add(m.reference.shot,signals[m.metric].name+"参照帧");
    }
    for(const r of records) {
      add(r.shot,r.area+"记录机位");
      if(r.verification) add({...r.shot,...r.verification},r.area+"复验机位");
    }
    options(seek,items);
    seek.disabled=!shots.length;
    const available=new Set(c?.views.flatMap(v=>v.metrics.map(m=>m.metric)));
    options(metric,[["","优先线索"],...[...available].map(m=>[m,signals[m].name])]);
    el("Reason").textContent=!c?"当前筛选没有取样":limitations[c.limitReason] ||
      [c.manual?"指定帧":"",records.length?records.length+" 条姿态记录":"",...c.tags.map(t=>changes[t])].filter(Boolean).join(" · ");
    render();
  }
  function filter(prefer) {
    const {order,cases}=result.report;
    const subset=order.filter(i=>(!group.value || sources[group.value][1](cases[i])) &&
      (!area.value || areaName(cases[i])===area.value));
    options(sample,subset.map(i=>[i,rowLabel(cases[i])]));
    if(subset.includes(prefer)) sample.value=String(prefer);
    show();
  }
  function display(entries) {
    const {report}=result;
    const {order,cases,records,correspondence}=report;
    name=report.coverage.map(c=>c.sha.slice(0,12)).join("-")+"-"+report.mode;
    const missed=records.filter(r=>r.skip);
    const notes=records.map(r=>{
      const hint=r.skip || (r.target.byCamera?"按机位推测部位，待核对":"已纳入帧段");
      const elsewhere=r.reference && !report.coverage.some(c=>c.sha===r.reference);
      return describePose(r)+" · "+hint+(elsewhere?" · 历史参照另行回放":"");
    });
    for(const [i,rig] of report.coverage.entries()) {
      for(const m of rig.missing) notes.push("AB"[i]+" 缺少选区 · "+areaName(m));
      for(const bone of rig.missingBones) notes.push("AB"[i]+" 缺少骨骼 · "+bone);
    }
    notes.push(...correspondence.missing);
    const history=el("History");
    history.hidden=!notes.length;
    history.querySelector("ul").replaceChildren(...notes.map(s=>{
      const li=document.createElement("li"); li.textContent=s; return li;
    }));
    history.querySelector("summary").textContent="姿态记录 "+entries.length+" 条 · 未纳入 "+missed.length+
      " 条 · 未对应分件 "+correspondence.missing.length+" 项";
    history.open=missed.some(r=>r.priority==="P00" && r.skip!=="本次未选该动作");
    info.textContent=[cases.length+" 个部位帧",coverage(report),session?"姿态库 rev "+session.revision:"未连接姿态库",
      "点击上下排回看邻帧"].join(" · ");
    options(area,[["","全部部位"],...[...new Set(cases.map(areaName))].map(t=>[t,t])]);
    const filters=Object.entries(sources).map(([key,[label,fn]])=>[key,label,cases.filter(fn).length]);
    options(group,[["","全部变化与来源"],...filters.filter(f=>f[2]).map(([k,s,n])=>[k,s+" ("+n+")"])]);
    el("Result").hidden=el("Json").disabled=false;
    filter(order.find(i=>cases[i].manual));
  }

  async function run() {
    reset("正在核对版本和姿态记录…");
    const controller=task=new AbortController();
    const guard=controller.signal;
    busy(true);
    try {
      const entries=await refs();
      guard.throwIfAborted();
      const selected=models();
      if(sides().some(i=>links[i].sha && links[i].sha!==sims[i].sha256)) throw Error("模型摘要变化，请重新打开对照。");
      const manual=target.value?[parseJoint([mode.value,target.value,frame.value].join(":"))]:[];
      const plans=selected.map(rigPlan);
      const selection=pairPlan(plans,scans,{entries,manual,mode:mode.value});
      const map=surfacePairs(selected.map(s=>s.tracker));
      const measured=await compareJoints(selected,plans,selection,map,mode.value,guard,(i,done,n)=>{
        if(!guard.aborted) info.textContent="AB"[i]+"  "+(n?"核对原点与新轮廓  "+done+" / "+n:"扫描轮廓…");
      });
      checkPoses(entries,await refs());
      guard.throwIfAborted();
      result=measured;
      result.entries=entries;
      result.report.projectRevision=session?.revision??null;
      display(entries);
    } catch(err) {
      if(!guard.aborted) reset("未完成对照 · "+err.message);
    } finally {
      if(task===controller) busy(false);
    }
  }

  options(pair,(sims.length===3?[[0,2],[0,1],[1,2]]:[[0,1]]).map(([i,j])=>[i+","+j,"A "+labels[i]+"  →  B "+labels[j]]));
  options(mode,[...ui("Mode").options].filter(o=>Object.hasOwn(scenarios,o.value)).map(o=>[o.value,o.text]));
  options(target,[["","自动选帧与姿态记录"],...zones.flatMap(zone=>["left","right"].map(side=>
    [side+":"+zone,"加查"+areaName({zone,side})]))]);
  marks.checked=false;
  el("Open").hidden=false;
  on(el("Open"),"click",()=>{
    prepare();
    dialog.showModal();
    const shot=currentShot();
    if(!result) {
      mode.value=Object.hasOwn(scenarios,shot.mode)?shot.mode:"crouch";
      frame.max=scenarios[mode.value][1];
      frame.value=shot.mode===mode.value?shot.frame:0;
      reset("选择动作。图册与姿态记录未覆盖的动作，需加查一处。");
      return;
    }
    // Keep a single cached action for returning from playback, only while
    // its source records and the two immutable previews remain the same.
    const old=result;
    el("Result").hidden=el("Save").disabled=el("Json").disabled=true;
    const guard=(task=new AbortController()).signal;
    refs().then(entries=>{
      if(guard.aborted) return;
      checkPoses(old.entries,entries);
      seek.value="";
      el("Result").hidden=el("Json").disabled=false;
      render();
    }).catch(err=>{ if(!guard.aborted) reset(err.message); });
  });
  on(el("Form"),"submit",e=>{e.preventDefault(); run();});
  on(el("Cancel"),"click",()=>reset("已停止检查。"));
  on(el("Close"),"click",()=>dialog.close());
  on(dialog,"close",()=>{task?.abort(); busy(false);});
  on(mode,"change",()=>{
    frame.max=scenarios[mode.value][1];
    frame.value=Math.min(frame.valueAsNumber||0,Number(frame.max));
    reset();
  });
  for(const control of [pair,target]) on(control,"change",()=>reset());
  on(frame,"input",()=>reset());
  for(const control of [group,area]) on(control,"change",()=>filter());
  on(sample,"change",show);
  on(metric,"change",render);
  on(marks,"change",render);
  for(const [id,d] of [["Prev",-1],["Next",1]]) on(el(id),"click",()=>{sample.selectedIndex+=d; show();});
  on(seek,"change",()=>{if(seek.value) replay(shots[Number(seek.value)]);});
  on(el("Save"),"click",()=>download(sheet.canvas.toDataURL(),name+"-"+sample.value+".png"));
  on(el("Json"),"click",()=>{
    const record={...result.report,index:sample.selectedIndex<0?null:Number(sample.value),light:sheet?.light,
      metric:metric.value,marks:marks.checked};
    download(URL.createObjectURL(new Blob([JSON.stringify(record)],{type:"application/json"})),name+".json");
  });
  signal.addEventListener("abort",()=>{dialog.close(); reset();},{once:true});
}
