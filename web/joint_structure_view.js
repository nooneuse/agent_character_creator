// SPDX-License-Identifier: Apache-2.0
import { signals } from "./profile_metrics.js";

const limits={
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

export function showStructure(box,s,onSelect) {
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
    list.add(new Option(source.shots[p.view].angle+"° · "+signals[p.metric].name+" · "+pos,i));
  }
  list.selectedIndex=Math.max(0,points.findIndex(p=>p.focus));
  const detail=element("div","");
  box.replaceChildren(list,detail);
  function update() {
    const p=points[list.selectedIndex];
    onSelect(p);
    const notes=p.limits.map(k=>limits[k]).join(" · ");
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
        shortestRatio?"边长比 "+ratio(shortestRatio).toFixed(2)+"–"+ratio(longestRatio).toFixed(2)+" ×":"边长比待查",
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
        rows.push("旁点 "+(gap.index+1)+(gap.otherPart?"（跨件）":"")+"　距主点 "+gap.worldMm.toFixed(2)+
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
    detail.append(element("p",(notes||"核对两侧支撑与原动作")+"。只读定位，未试改权重。"));
  }
  list.onchange=update;
  update();
}
