// SPDX-License-Identifier: Apache-2.0
import { guidance } from "./pose_diagnosis.js";
import { fixedNotch, reasons } from "./weight_plan.js";
import { signals } from "./profile_metrics.js";

const limits={
  format:"蒙皮格式待核",identity:"权重或部件身份不一致",tiny:"两向余量过小",
  shared:"权重缓冲区共用",split:"完整网格发现重合点",pair:"此点不支持指定的骨对或联合范围",noSignal:"没有可做双向试验的共用骨对",
  separate:"支撑点跨件或距离过远",compound:"需联合复查两侧或邻帧",
  selfIntersection:"当前帧或平举参考截面自交，先复核",
  external:"含选区外骨骼",jointSeam:"本关节另有接缝提示",support:"支撑点可见性待核",
  edge:"原边不在选区",clipped:"选区边界截断邻域",seams:"同位点过多，接缝未核",
  visibility:"遮挡或归属待核",layers:"先核对分层",inner:"保留自然内折复查",
  weights:"骨名或权重待核",auxiliary:"含非人形骨",opposite:"含对侧影响",coincident:"同位点需分开核对"
};
const pct=x=>(x*100).toFixed(2)+"%";
const mix=ws=>ws?.map(w=>(w.role||w.bone||"未知")+" "+pct(w.value)).join(" · ")||"待核";
function element(tag,text) {
  const node=document.createElement(tag);
  node.textContent=text;
  return node;
}

export function showStructure(box,c,onSelect,run) {
  const s=c.structure;
  if(!s.points.length) {
    box.replaceChildren(element("p","没有可追踪的轮廓点，另查原动作、接缝和遮挡。"));
    return;
  }
  const {poses,points,vertices,source}=s;
  const at=poses.findIndex(p=>p.frame===source.frame);
  const list=element("select","");
  list.setAttribute("aria-label","机位与实测点");
  for(const [i,p] of points.entries()) {
    const pos=p.loss?"持续内收点":p.primary?"主点":"旁点 "+(p.index+1);
    list.add(new Option("#"+i+" · "+source.shots[p.view].angle+"° · "+signals[p.metric].name+" · "+pos,i));
  }
  list.selectedIndex=Math.max(0,points.findIndex(p=>p.focus));
  const detail=element("div","");
  box.replaceChildren(list,detail);
  function update() {
    const p=points[list.selectedIndex];
    onSelect(p);
    const notes=[...p.limits,...(p.warnings||[])].map(k=>limits[k]||k).join(" · ");
    const summary=element("strong",s.parts[p.part]?.name+"  /  "+p.part+"  ·  边 "+p.edge.join("–"));
    detail.replaceChildren(summary);
    if(p.ids) {
      const {transition,shortestRatio,longestRatio}=p.extremes;
      const pair=e=>vertices[e.a].vertex+"–"+vertices[e.b].vertex;
      const e=s.links[transition];
      const ratio=k=>s.links[k].lengthMm[at]/s.links[k].restMm;
      const stats=[
        "沿边插值  "+mix(p.influences),
        "相对平举内收 "+p.trace[at].inwardMm.toFixed(2)+" mm",
        e?"两圈内最大权重差 "+pair(e)+"  "+pct(e.weightShift):"权重差待查",
        shortestRatio && longestRatio?"边长比 "+ratio(shortestRatio).toFixed(2)+"–"+ratio(longestRatio).toFixed(2)+" ×":"边长比待查",
        p.seams?"同位候选 "+p.seams.length+" 对":null
      ];
      detail.append(element("p",stats.filter(Boolean).join("　")));
      const table=element("details","");
      table.append(element("summary","查看端点、相邻两圈、同位点与姿态轨迹"));
      const rows=p.rings.flatMap((ring,i)=>ring.map(id=>{
        const r=vertices[id];
        return (i?"第 "+i+" 圈":"端点")+"　"+r.vertex+"　"+mix(r.weights);
      }));
      for(const gap of p.supportGaps||[]) {
        rows.push("测点 "+(gap.index+1)+(gap.otherPart?"（跨件）":"")+"　距所选点 "+gap.worldMm.toFixed(2)+
          " mm，平举 "+gap.restMm.toFixed(2)+" mm");
      }
      for(const k of p.seams||[]) {
        const {a,b,lengthMm}=s.seams[k];
        const name=i=>vertices[i].id+" #"+vertices[i].vertex;
        rows.push("同位　"+name(a)+" ↔ "+name(b)+"　"+lengthMm[at].toFixed(3)+" mm");
      }
      rows.push("同一点相对平举的内收量（mm）· 仅所选机位核过可见性");
      rows.push(poses.slice(1).map(({frame},i)=>"F"+frame+"  "+p.trace[i+1].inwardMm.toFixed(2)).join("　"));
      table.append(element("pre",rows.join("\n")));
      detail.append(table);
    }
    if(!p.experiment) {
      detail.append(element("p",notes || "对照点，仅供回查。"));
    } else {
      if(notes) detail.append(element("p","另查 · "+notes));
      const pairs=p.experiment.transfers.map(t=>t.roles.join(" / ")).join("、");
      detail.append(element("p","可试骨对 · "+pairs));
      const point=list.selectedIndex;
      const multi=c.weightTrial?.point===point;
      if(multi) {
        if(c.poseMatrix) detail.append(element("strong","单区对照"));
        showTrial(detail,c.weightTrial,p);
      }
      if(multi && c.weightTrial.blocked) return;
      if(multi && c.poseMatrix) { showMatrix(detail,c.poseMatrix); return; }
      const button=element("button",multi?"试算多姿态组合":"在内存中试调权重");
      button.className="ghost-btn";
      button.type="button";
      const info=element("span",multi?"  同动作双机位，最多 18 组，可关闭中止":"  只读对照，保留原模型");
      button.onclick=async()=>{
        const steps={baseline:"复现基线",negative:"反向试验",positive:"正向试验",restore:"核对还原"};
        button.disabled=true;
        try {
          await run((name,n)=>info.textContent="  "+(n?"第 "+n+" 组 · ":"")+steps[name]+"…",multi,point);
          if(detail.isConnected) update();
        } catch(error) {
          info.textContent="  试验未完成 · "+error.message;
          button.disabled=false;
        }
      };
      detail.append(button,info);
    }
  }
  list.onchange=update;
  update();
}

function transferText(row) {
  if(!row.transfers) return row.from+" → "+row.to;
  return row.transfers.map(q=>q.from+" → "+q.to+" ("+q.vertices+" 点)").join(" / ");
}

function showTrial(detail,trial,p) {
  if(trial.blocked) {
    detail.append(element("p","未试调 · "+trial.blocked.map(k=>limits[k]||k).join(" · ")));
    return;
  }
  const {roles,step,edits}=trial.patch, {plan}=trial;
  const chord=plan.basis==="chord";
  const control=trial.mix?"请求系数 ["+trial.mix.join(", ")+"]":"正向 "+roles[1]+" → "+roles[0];
  detail.append(element("p",control+"　端点 ±"+(step*100).toFixed(2)+
    " 个百分点 · "+edits.length+" 个顶点 · 仅内存试验，已还原"));
  const table=element("table","");
  const head=table.createTHead().insertRow();
  for(const name of ["对照",chord?"原三点弦高 · mm":"原点内收 · mm",signals[p.metric].name+" · mm","轮廓边"])
    head.append(element("th",name));
  const body=table.createTBody();
  for(const row of trial.controls) {
    const tr=body.insertRow();
    const v=row.frames.find(f=>f.frame===trial.source.frame).views[p.view];
    const fixed=v.fixed[p.index], tip=v.envelope[p.index];
    const label={baseline:"原稿",negative:"反向",positive:"正向",restore:"还原"}[row.name];
    const visible=q=>q?.visibility==="visible";
    const edge=tip?.edge.join("–");
    const changed=tip && (tip.part!==p.part || edge!==p.edge.join("–"));
    const measured=chord?fixedNotch(v.fixed,v.angle,trial.source.side,trial.source.zone):fixed?.fromBaselineMm;
    const seen=chord?v.fixed.every(visible):visible(fixed);
    for(const value of [label,seen && measured!=null?measured.toFixed(3):"遮挡或缺测",
      v.metrics[p.metric]?.toFixed(3)??"缺测",
      !visible(tip)?"待核":edge+(changed?" · 换边":"")]) tr.insertCell().textContent=value;
  }
  const basis=chord?"沿原投影轴追踪原来三个点的弦高。":"原点沿用原稿平举参照。";
  detail.append(table,element("p",basis+"轮廓逐次重测，换边或遮挡时需另查支撑。"));
  if(plan.near?.some(q=>!q.sign)) detail.append(element("p","双向响应不明确的帧 · "+plan.near.filter(q=>!q.sign).map(q=>"F"+q.frame).join("、")));
  for (const r of plan.responses||[]) {
    const codes=r.reasons.map(k=>reasons[k]||limits[k]||k).join(" · ");
    detail.append(element("p",transferText(r)+"　"+(codes||"仍需同帧复看")));
  }
  const checks=(plan.responses||[]).flatMap(r=>r.checks.map(c=>({...c,sign:r.sign})));
  if(checks.length) {
    const extra=element("details","");
    extra.append(element("summary","另查 "+checks.length+" 项变化 · 含邻近姿态"));
    const describe=q=>{
      const header=(q.sign>0?"正向 ":"反向 ")+(q.priority||"待核")+" F"+q.frame+"  ";
      if(q.metric) return header+q.angle+"°  "+signals[q.metric].name+"  "+
        (q.reason==="coverage"?"测量范围变化":q.beforeMm+" → "+q.afterMm+" mm");
      return header+({contact:"接触状态变化",section:"截面缺测",selfIntersection:"截面自交",
        layers:"分层待查",incomplete:"截面不完整",loss:"持续内收",twoViews:"双机位台阶",
        seam:"同位点分离",collapse:"截面与投影收窄"}[q.reason]||q.reason);
    };
    extra.append(element("pre",checks.map(describe).join("\n")));
    detail.append(extra);
  }
}

function showMatrix(detail,m) {
  const {steps,rows}=m.diagnosis;
  detail.append(element("strong","多姿态 · 双向实测，按动作和机位复查"));
  if(m.blocked) detail.append(element("p",m.blocked.map(k=>limits[k]||k).join(" · ")));
  const notes=element("details","");
  notes.open=true;
  notes.append(element("summary","查看各组冲突和排查建议"));
  for(const k of steps) notes.append(element("p",guidance[k]));
  if(!m.blocked) {
    const more={increase:"保护帧增大",added:"保护帧新增提示",coverage:"覆盖变化",single:"单区暂缓",
      missingGuard:"缺少保护帧",extent:"范围待核"};
    const body=element("pre","");
    body.textContent=rows.map(({index,sign,peer,codes,changes,risks,support})=>{
      const group=peer?m.paired.find(q=>q.index===index):m;
      const d=group.readings.find(r=>r.index===index && r.sign===sign);
      const frames=new Set([...changes,...risks,...support].map(q=>"F"+q.frame));
      const msg=codes.length?codes.map(k=>reasons[k]||limits[k]||more[k]||k).join(" · "):"待复查";
      const gain=targetText(d);
      const pair=d.mix?" ["+d.mix.join(", ")+"]":"";
      return (index+1)+(peer?" 第二处":"")+(d.wide?" 缓降":" 原衰减")+pair+"　"+transferText(d)+"　"+gain+"　"+msg+" "+[...frames].join(" ")+"\n"+
        "  P1 / P2 另查 "+d.p1+" / "+d.p2+" 项，保护帧微增 "+d.smallRises.length+" 项";
    }).join("\n");
    notes.append(body);
    notes.append(element("p","向量为 A、B 两端的有符号系数。各组独立还原。按导出记录核对两机位和邻帧，跨动作另查。"));
  }
  detail.append(notes);
}

export function targetText({target,decreaseMm}) {
  if(decreaseMm!=null) return (decreaseMm>=0?"目标减小 ":"目标增大 ")+Math.abs(decreaseMm)+" mm";
  if(target.limitations.includes("reading")) return "目标缺测";
  return "不可直接比较 ("+target.beforeMm+" / "+target.afterMm+" mm · "+
    target.limitations.map(k=>reasons[k]).join(" · ")+")";
}
