// SPDX-License-Identifier: Apache-2.0
import { scenarios } from "./skirt_motion.js";

// Locate samples, never score the mesh. Use actual bilateral bend of the exported rig
// relative to its trunk, so moving or rotating the whole character has no effect.
export function bendSample(point) {
  const sub = (p,q) => p.map((v,i) => v-q[i]);
  function angle(a,b) {
    const length = Math.hypot(...a)*Math.hypot(...b);
    if (!(length > 1e-10)) throw Error("骨段长度不足，无法定位屈曲阶段。");
    return Math.acos(Math.max(-1,Math.min(1,a.reduce((n,v,i) => n+v*b[i],0)/length))) * 180/Math.PI;
  }
  const trunk = sub(point("hips"),point("spine"));
  return ["left","right"].map(side => {
    const knee = point(side+"LowerLeg");
    const thigh = sub(knee,point(side+"UpperLeg"));
    return {hip:angle(trunk,thigh), knee:angle(thigh,sub(point(side+"Foot"),knee))};
  });
}

export function squatPhases(samples) {
  const bend = samples.map(s => (s[0].hip+s[0].knee+s[1].hip+s[1].knee)/4);
  const max = Math.max(...bend), peak = bend.indexOf(max), end = bend.length-1;
  const base = Math.max(bend[0],bend[end]);
  if (!Number.isFinite(max) || max-base < 10) throw Error("无法辨认下蹲与起身，需手动核对动作和骨骼。");
  // Take the continuous bottom around maximum flexion, not a second repetition.
  let first = peak, last = peak;
  while (first > 0 && bend[first-1] >= max-.04*(max-base)) first--;
  while (last < end && bend[last+1] >= max-.04*(max-base)) last++;
  function nearest(start,stop,ratio) {
    const target = base+ratio*(max-base);
    let best = start;
    for (let i=start;i<=stop;i++) if (Math.abs(bend[i]-target)<Math.abs(bend[best]-target)) best=i;
    return best;
  }
  const ratios = [.12,.38,.5,.64,.88];
  const down = ratios.map(r=>nearest(0,first,r));
  const up = ratios.map(r=>nearest(last,end,r)).reverse();
  const order = [0,...down,first,...up,end];
  if (order.some((v,i)=>i && v<=order[i-1])) throw Error("动作阶段不完整，需手动复核下蹲与起身。");
  return {down,up,first,last,peak,hold:Math.round((first+last)/2),late:Math.round(first+.75*(last-first)),end};
}

const sides = [["left","左",1],["right","右",-1]];
const views = (list,make) => list.flatMap(make);
const pair = make => sides.flatMap(([side,name,sign])=>make(side,name,sign));
function shot(mode,frame,label,region="",angle=0,options={}) {
  const end = scenarios[mode][1];
  if (!Number.isInteger(frame) || frame<0 || frame>end) throw Error("动作帧超出范围 · "+mode);
  const {physics=false, tilt=0, layer="studio", priority="重点"} = options;
  return {label, priority, layer, shot:{mode,frame,region,angle,tilt,physics,
    start:Math.max(0,frame-3),end:Math.min(end,frame+3),crop:{zoom:1,x:0,y:0}}};
}

export function poseSheets(p) {
  const pages = [];
  function sheet(id,title,check,cells) {
    pages.push({id,title,check,cells});
  }
  const hips = (f,label,a,priority="P0",extra={}) => shot("crouch",f,label,a>0?"leftHip":"rightHip",a,{priority,...extra});
  const on = {physics:true};
  sheet("body","全身 · 动作幅度与轮廓","先独立看完整造型，确认站姿、对侧跟随和关节活动。遮挡处另查。",[
    shot("grasp",0,"T 姿势","whole"), ...[0,90,180].map(a=>shot("idle",0,"站立","whole",a,{priority:"P0"})),
    shot("reach",150,"单臂上举","whole",0),shot("squat",112,"前伸半蹲","whole",90,{priority:"P0"}),
    shot("crouch",p.peak,"蹲底","whole",-90,{priority:"P0"}),shot("pickup",122,"俯身搬取","whole",135),
    shot("stride",74,"左迈","whole",45,on),shot("stride",111,"右迈","whole",-45,on),
    shot("run",72,"跨步","whole",90,on),shot("stretch",180,"伸展","whole",180,on)
  ]);
  sheet("shoulder","肩峰 · 腋下 · 胸侧","比较放下、过肩、抬高和收回。留意肩峰凹陷、袖山开缝、衣领与胸侧牵拉。",
    views([0,180],a=>[48,72,96,144].map((f,i)=>shot("raise",f,["放下","上抬","高举","回平"][i],"shoulders",a)))
      .concat([42,72,150,247].map((f,i)=>shot("reach",f,["抬臂","过肩","上举","收回"][i],"shoulders",-45))));
  sheet("sleeve","肩袖 · 同位复核","同一帧对照原材质、底色、灰模及背面。区分暗线、折角和真正的断口。",
    pair((side,n,s)=>[...["studio","base","clay"].map(layer=>shot("raise",96,n+"腋下",side+"Sleeve",s*45,{layer})),
      shot("raise",96,n+"肩后",side+"Sleeve",s*135)]));
  sheet("elbow","肘窝 · 前臂 · 袖口","看屈肘、收臂和恢复时的夹断、尖角和袖口串动。斜视确认手臂与躯干分离。",
    pair((side,n,s)=>[86,122,168,212].map(f=>shot("pickup",f,n+"肘",side+"Elbow",s*90)))
      .concat(pair((side,n,s)=>[45,85].map(f=>shot("run",f,n+"摆臂",side+"Elbow",s*55)))));
  sheet("hands","掌缘 · 指根 · 手腕","十指有权重仍要看小指侧和拇指。比较两侧握拳、松开、屈伸及袖口。",
    pair((side,n,s)=>[30,48,65,100].map((f,i)=>shot("grasp",f,n+["摊手","半握","握拳","松开"][i],side+"Hand",s*45))
      .concat([shot("grasp",65,n+"掌缘",side+"Hand",-s*55),
        ...[60,90,120].map(f=>shot("wrist",f,n+"腕",side+"Hand",s*45))])));
  sheet("torso","胸前 · 腰部 · 挂点","跟踪胸前折角、腰带漂移和衣身牵拉。改腰后也要回看两肩。",
    [74,92,111,129].map(f=>shot("stride",f,"行走","torso",0))
      .concat([86,122,168,212].map(f=>shot("pickup",f,"俯身","hips",45)),
        [30,90,150,240].map(f=>shot("sway",f,"移重","torso",-45,on))));
  sheet("hip","髋部 · 三个关键姿态","分别确认站立、双向半蹲和蹲底。沿大腿上缘追到接触处，独立看接缝、贴合与轮廓。",
    views([90,135,-90,-135],a=>[hips(0,"起始",a),hips(p.down[2],"下蹲半程",a),
      hips(p.peak,"蹲底",a),hips(p.up[2],"起身半程",a)]));
  for (const [,n,s] of sides) {
    const names = ["刚下蹲","将半蹲","半蹲","过半蹲","近蹲底"];
    const sequence = [0,...p.down,p.first,p.hold,p.late,p.last,...p.up,p.end];
    const labels = ["站立",...names,"入底","停留","停留后段","离底","刚起身","将半蹲","半蹲","过半蹲","近站立","站立"];
    sheet(s===1?"left":"right",n+"髋 · 下蹲与起身","按时间顺序追踪上缘、前髋和臀部。半程按本角色的屈髋屈膝幅度估算，核实实际姿势。",
      sequence.map((f,i)=>hips(f,labels[i],s*135,[0,3,6,7,8,9,12,15].includes(i)?"P0":"P1")));
  }
  sheet("contact","腿根 · 接触与支撑","横看同帧原材质、灰模、剪影和物理开。大腿提前下沉时即使已经相交也需复查。",
    pair((side,n,s)=>views([p.late,p.up[2]],f=>[{}, {layer:"clay"},{layer:"ink"},on].map(o=>hips(f,n+"髋",s*135,"P0",o)))));
  sheet("knee","膝前 · 膝窝 · 小腿","膝前不应出现尖点。观察膝窝夹扁、小腿体积和对侧牵动，留意衣料遮挡。",
    pair((side,n,s)=>[shot("squat",112,n+"半蹲",side+"Leg",s*90,{priority:"P0"}),shot("crouch",p.peak,n+"蹲底",side+"Leg",s*90,{priority:"P0"}),
      shot("crouch",p.up[2],n+"起身",side+"Leg",s*135,{priority:"P0"}),shot("run",72,n+"跨步",side+"Leg",s*90)]));
  const strides = pair((side,n,s)=>[74,92,111,129].map(f=>shot("stride",f,n+"足",side+"Foot",s*90)));
  const recovery = pair((side,n,s)=>{
    const left = side==="left", mode = left ? "recover" : "recoverRight";
    return views([30,47],f=>[
      shot(mode,f,n+(f===30?"抬腿":"收脚"),side+"Foot",s*90),
      shot(mode,f,left?"右脚支撑":"左脚支撑",left?"rightFoot":"leftFoot",-s*90)
    ]);
  });
  sheet("feet","足跟 · 前掌 · 靴口","末两行同帧对照主动脚与支撑脚，检查对侧牵动。跟随机位不能判断离地高度，另看固定地面。",
    [...strides,...recovery]);
  sheet("motion","头颈 · 发饰 · 衣摆","每两行比较物理关与开。分开检查横拖、行走停步和横移急停，复看惯性与回落。",
    views([false,true],physics=>[26,51,72,162].map(f=>shot("quickLook",f,"头颈","headNeck",45,{physics})))
      .concat(views([false,true],physics=>[shot("drag",36,"左拖","hips",0,{physics}),shot("drag",108,"右拖","hips",0,{physics}),
        shot("stop",110,"站定","hips",135,{physics}),shot("stop",150,"停步回落","hips",135,{physics})]),
      views([false,true],physics=>[[15,"横移"],[24,"急停"],[36,"停后惯性"],[84,"急停回落"]]
        .map(([f,label])=>shot("brake",f,label,"hips",135,{physics})))));
  // A joint-angle landmark and the visible fold need not peak together.
  for (const [side,n,s] of sides) {
    const cells = [];
    for (const [f,label,priority] of [[p.late,"停留后段","P0"],[p.up[2],"起身半蹲","P0"],[p.up[4],"接近站立","P1"]]) {
      for (let offset=-3;offset<=3;offset++) {
        const frame = f+offset;
        if (frame>=0 && frame<=p.end) cells.push(hips(frame,label,s*135,priority));
      }
    }
    pages.push({id:side+"-strip",title:n+"髋 · 连续帧",columns:7,
      check:"逐行对照蹲底后段、起身半蹲、接近站立。沿大腿上缘追到腹侧，再看外侧台阶。",cells});
  }
  return pages;
}
