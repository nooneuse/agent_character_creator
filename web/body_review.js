// SPDX-License-Identifier: Apache-2.0
import { followGap } from "./body_evidence.js";
import { bodySession } from "./body_scan.js";
import { reviewRows, coverageText } from "./body_queue.js";
import { bodyCard } from "./body_plan.js";
import { locateSurface } from "./body_surface.js";
import { regions, followUp } from "./body_regions.js";
import { checkPoses, poseInputs } from "./joint_plan.js";
import { listPoses } from "./poses.js";
import { drawRigSheet, sheetCell } from "./rig_views.js";
import { scenarios } from "./skirt_motion.js";

function button(label,active,select) {
  const b=document.createElement("button");
  b.type="button";
  b.className="ghost-btn";
  b.textContent=label;
  b.setAttribute("aria-pressed",String(active));
  b.onclick=select;
  return b;
}

export function bindBodyReview({ui,sims,labels,project,renderer,prepare,jump,currentShot,download,signal}) {
  const el=id=>ui("Body"+id);
  const on=(key,event,fn)=>el(key).addEventListener(event,fn,{signal});
  const pair=el("Pair"), area=el("Area"), filter=el("Filter"), dialog=el("");
  const info=el("Message"), progress=el("Progress"), list=el("List"), box=el("Page"), views=el("Views");
  const groups=sims.length===3?[[0,2],[0,1],[1,2]]:sims.length===2?[[0,1]]:[[0]];
  pair.replaceChildren(...groups.map(group=>new Option(group.map(i=>labels[i]).join(" → "),group.join(","))));
  pair.hidden=groups.length===1;
  el("Open").hidden=false;
  filter.querySelector('[value="risk"]').disabled=sims.length===1;
  area.replaceChildren(new Option("全部部位",""),...Object.entries(regions).map(([k,r])=>new Option(r.label,k)));
  const history=async()=>project?poseInputs(await listPoses(project),project.revision):[];
  let state, original;
  function selection() {return pair.value.split(",").map(Number);}
  function reset() {
    state?.task.abort();
    state=null;
    for (const element of [box,list,views,el("Coverage"),el("Caption"),el("Pick"),el("Check")])
      element.replaceChildren();
    for (const id of ["Save","Jump","Export"]) el(id).disabled=true;
    el("Pause").hidden=true;
    el("Pause").textContent="暂停";
    el("Run").hidden=false;
    progress.value=0;
    info.textContent="";
  }

  function current() {
    const shot=original;
    if (!shot || !Object.hasOwn(scenarios,shot.mode)) return null;
    const {mode,frame}=shot;
    return {mode,frame,physics:shot.physics,clip:{layer:"studio",...shot,
      start:Math.max(0,frame-3),end:Math.min(scenarios[mode][1],frame+3)},description:"当前帧"};
  }

  function show(s,index) {
    const {page,drawn,indices}=s, {label,shot}=page.cells[index];
    s.index=index;
    el("Caption").textContent=[scenarios[shot.mode][0],"F"+shot.frame,label,
      shot.angle+"°"+(shot.tilt?" / "+shot.tilt+"°":""),shot.physics?"物理开":"物理关"].join(" · ");
    el("Pick").textContent="点击图中疑点，查看实际命中的表面、主要骨骼和相邻部位。";
    views.replaceChildren(...page.cells.map((c,i)=>button(c.label,index===i,()=>show(s,i))));
    box.replaceChildren(...drawn.map(({canvas},i)=>{
      const model=indices[i], sim=sims[model], tile=sheetCell(canvas,index);
      const figure=document.createElement("figure"), name=document.createElement("figcaption");
      name.textContent=labels[model]+" · "+sim.sha256.slice(0,12);
      tile.setAttribute("aria-label",name.textContent+" · "+label);
      figure.append(tile,name);
      tile.onclick=e=>{
        const b=tile.getBoundingClientRect();
        const xy=[(e.clientX-b.left)/b.width,(e.clientY-b.top)/b.height];
        const pick=()=>{
          if (state!==s || s.page!==page || s.index!==index) return;
          const hit=locateSurface(sim,shot,xy);
          s.picks.push({sha:sim.sha256,...hit});
          const bones=(hit.weights || []).slice(0,3).map(w=>(w.role || w.bone)+" "+Math.round(w.weight*100)+"%");
          el("Pick").textContent=[labels[model],hit.label,hit.name,...bones,hit.missing || (hit.adjacent
            .map(id=>regions[id].label).join("、")+" 也要看"),hit.region && followUp(hit.region)].filter(Boolean).join(" · ");
        };
        if (s.busy) {s.pick=pick;el("Pick").textContent="本动作处理完后定位…";}
        else pick();
      };
      return figure;
    }));
    el("Save").disabled=el("Jump").disabled=false;
  }

  // Rendering or picking during a joint measurement would seek the same
  // simulator out of order. Commit view changes only between actions.
  async function flush(s) {
    const guard=s.task.signal;
    while (s.pending) {
      const row=s.pending;
      s.pending=null;
      const page=bodyCard(row,row.clip);
      const drawn=[];
      for (const i of s.indices) drawn.push(await drawRigSheet(sims[i],renderer,page,guard));
      guard.throwIfAborted();
      if (s.pending || s.selected!==row.identity) continue;
      Object.assign(s,{page,drawn,row});
      const hit=s.results.find(r=>r.job.id===row.job)?.contact.find(c=>c.region===row.region && c.frame===row.frame);
      const note=hit?.missing || (hit?.values && "局部相交面数 "+hit.values.map(v=>v.faces).join(" → ")+"，另查衣片接触");
      let follow;
      if (row.kind==="gap" && row.points && row.model!=null) {
        const sim=sims[s.indices[row.model]];
        follow=s.follow.get(row.identity);
        if (!follow) {
          follow=followGap(sim,row,row);
          s.follow.set(row.identity,follow);
        }
      }
      el("Check").textContent=[row.description,row.observation,follow?.note || follow?.missing || row.check || page.check,row.command,note].filter(Boolean).join(" · ");
      show(s,row.view && !row.clip?3:1);
    }
    s.pick?.();
    s.pick=null;
  }

  async function choose(s,row) {
    s.pending={...row,identity:s.selected};
    if (s.busy) return;
    s.busy=true;
    try {await flush(s);}
    catch(err) {if (state===s) info.textContent=err.message;}
    finally {s.busy=false;}
  }

  function refresh(s) {
    const rows=reviewRows(s.results,s.plan?.history || [],filter.value,area.value);
    const old=list.scrollTop;
    const identity=r=>JSON.stringify([r.job,r.model,r.region,r.frame,r.kind,r.entry]);
    list.replaceChildren(...rows.map(r=>{
      const active=s.selected===identity(r);
      const label=(r.regions || [r.region]).map(k=>regions[k].label).join("、");
      const b=button(label+" · "+r.description,active,()=>{
        s.selected=identity(r);
        for (const a of list.querySelectorAll("button")) a.setAttribute("aria-pressed",String(a===b));
        choose(s,r);
      });
      b.dataset.priority=r.level || 0;
      const sub=document.createElement("small");
      sub.textContent=[r.both?"两稿":s.indices.length>1 && r.model!=null?labels[s.indices[r.model]]:"",
        scenarios[r.mode][0],"F"+r.frame,r.start<r.end?"段 "+r.start+"–"+r.end:"",
        r.motions>1?"涉及 "+r.motions+" 个动作":"",r.secondary?"含附加骨":""].filter(Boolean).join(" · ");
      b.append(sub);
      return b;
    }));
    if (!rows.length) list.textContent="本范围暂无线索。可切换范围或查看当前帧。";
    list.scrollTop=old;
    if (rows.length && !s.pending && !s.selected) list.firstChild.click();
  }

  function fail(s,err) {
    if (s!==state || s.task.signal.aborted) return;
    reset();
    info.textContent="快查中断 · "+err.message;
  }

  async function run(s) {
    if (s.busy) return;
    const {task,indices,results}=s, guard=task.signal;
    const start=performance.now();
    s.busy=true;
    s.pause=false;
    el("Pause").textContent="暂停";
    el("Pause").hidden=false;
    el("Run").hidden=true;
    try {
      const entries=await history();
      guard.throwIfAborted();
      if (!s.session) {
        s.entries=entries;
        s.session=bodySession(indices.map(i=>sims[i]),{entries});
        s.plan=s.session.summary;
        s.plan.projectRevision=project?.revision??null;
        progress.max=s.plan.jobs.length;
      } else checkPoses(s.entries,entries);
      const {plan,session}=s;
      while (results.length<plan.jobs.length) {
        const i=results.length;
        const update=(job,frame,stage)=>{
          info.textContent=(s.pause?"本动作后暂停 · ":"")+(i+1)+" / "+plan.jobs.length+" · "+scenarios[job.mode][0]+
            (stage?" · 关键姿态 "+stage.i+"/"+stage.n:" · F"+frame);
        };
        update(plan.jobs[i],0);
        const result=await session.run(i,guard,update);
        guard.throwIfAborted();
        results.push(result);
        progress.value=results.length;
        refresh(s);
        el("Coverage").textContent=coverageText(plan);
        await flush(s);
        if (s.pause && results.length<plan.jobs.length) {
          info.textContent="已暂停 · 完成 "+results.length+" / "+plan.jobs.length+" 个动作";
          el("Pause").textContent="继续";
          return;
        }
        await new Promise(resolve=>setTimeout(resolve,0));
        guard.throwIfAborted();
      }
      checkPoses(s.entries,await history());
      guard.throwIfAborted();
      s.complete=true;
      s.session=null;
      el("Pause").hidden=true;
      el("Run").hidden=false;
      el("Run").textContent="重新快查";
      el("Export").disabled=false;
      const frames=results.reduce((a,r)=>a+r.stats[0].frames,0);
      const seconds=((s.ms+performance.now()-start)/1000).toFixed(1);
      info.textContent=plan.jobs.length+" 个动作 · 每稿 "+frames+" 帧 · "+seconds+" 秒 · "+
        (plan.missing.length?"有 "+plan.missing.length+" 项待查":"请复看提示帧和完整动作");
      if (!s.row && !s.selected && filter.value==="first" && !area.value && current()) {
        s.selected="current";
        s.pending={...current(),identity:s.selected};
        await flush(s);
      }
    } catch(err) {fail(s,err);}
    finally {s.ms+=performance.now()-start;s.busy=false;}
  }

  function start() {
    reset();
    el("Run").textContent="开始快查";
    filter.value="first";
    area.value="";
    info.textContent="正在准备静置表面与姿态记录…";
    state={indices:selection(),task:new AbortController(),results:[],picks:[],follow:new Map(),ms:0};
    run(state);
  }
  on("Open","click",()=>{
    original=currentShot();
    prepare();
    dialog.showModal();
    el("Current").disabled=!current();
    if (!state) start();
    else if (state.complete) {
      const s=state;
      history().then(entries=>checkPoses(s.entries,entries)).catch(err=>fail(s,err));
    }
  });
  on("Run","click",start);
  on("Pair","change",start);
  on("Pause","click",()=>{
    if (state.busy) state.pause=true;
    else run(state);
  });
  on("Current","click",()=>{
    if (current() && state) {
      state.selected="current";
      refresh(state);
      choose(state,current());
    }
  });
  for (const id of ["Filter","Area"]) on(id,"change",()=>{
    if (!state) return;
    // A previous elbow must never be shown as the result of, say, an
    // empty thumb filter. Invalidate a render already in progress too.
    Object.assign(state,{selected:null,page:null,drawn:null,row:null,pending:null,pick:null});
    for (const node of [box,views,el("Caption"),el("Pick"),el("Check")]) node.replaceChildren();
    el("Save").disabled=el("Jump").disabled=true;
    list.scrollTop=0;
    refresh(state);
  });
  on("Jump","click",()=>{
    const {page,index,indices}=state;
    dialog.close();
    jump({...page.cells[index],base:indices[0]});
  });
  on("Save","click",()=>{
    for (const [i,{canvas}] of state.drawn.entries())
      download(canvas.toDataURL(),"body-"+sims[state.indices[i]].sha256.slice(0,12)+"-"+state.row.mode+"-"+state.row.frame+".png");
  });
  on("Export","click",()=>{
    const {plan,results,picks,page,drawn}=state;
    const data={plan,results,picks,follow:[...state.follow.values()],page,light:drawn?.map(d=>d.light)};
    download(URL.createObjectURL(new Blob([JSON.stringify(data)],{type:"application/json"})),"body-screen.json");
  });
  on("Close","click",()=>dialog.close());
  on("","close",()=>{if (!state?.complete || state.busy) reset();});
  signal.addEventListener("abort",()=>{dialog.close();reset();},{once:true});
}
