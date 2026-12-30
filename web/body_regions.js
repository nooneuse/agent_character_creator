// SPDX-License-Identifier: Apache-2.0
// All sides belong to the character. Regions are for finding a surface in
// replay, not a prescription for bone weights or a garment segmentation.
export const sides = ["left", "right"];
const centre = {
  head:["头", "headNeck", 45], neck:["颈", "headNeck", 90],
  chest:["胸前", "torso", 90], back:["上背", "torso", 135],
  abdomen:["腹部", "torso", 90], waist:["后腰", "torso", 135],
  pelvis:["骨盆", "hips", 135],
};
const paired = {
  Flank:["腰胸侧", "torso", 45], Shoulder:["肩腋", "Sleeve", 0],
  UpperArm:["上臂", "Elbow", 60], Elbow:["肘", "Elbow", 75],
  Forearm:["前臂", "Arm", 60], Wrist:["腕", "Hand", 45], Hand:["手掌", "Hand", 45],
  Thumb:["拇指", "Hand", 45], Index:["食指", "Hand", 45], Middle:["中指", "Hand", 45],
  Ring:["无名指", "Hand", 45], Little:["小指", "Hand", 45],
  Hip:["髋", "Hip", 135], Thigh:["大腿", "Leg", 90], Knee:["膝", "Leg", 90],
  Calf:["小腿", "Leg", 90], Ankle:["踝", "Foot", 90], Foot:["足", "Foot", 45],
};
export const regions = Object.fromEntries(Object.entries(centre).map(([id, [label, view, angle]]) =>
  [id, {label, view, angle, side:null, area:id}]));
for (const side of sides) {
  const left = side === "left";
  for (const [area, [text, view, angle]] of Object.entries(paired)) {
    regions[side+area] = {label:(left ? "左" : "右")+text, side, area,
      view:view === "torso" ? view : side+view, angle:left ? angle : -angle};
  }
}

const chains = [
  ["head","neck","chest","abdomen","pelvis"], ["neck","back","waist","pelvis"],
  ...sides.flatMap(s => [
    ["neck",s+"Shoulder",s+"UpperArm",s+"Elbow",s+"Forearm",s+"Wrist",s+"Hand"],
    ["pelvis",s+"Hip",s+"Thigh",s+"Knee",s+"Calf",s+"Ankle",s+"Foot"],
    ["chest",s+"Flank","abdomen"], ["back",s+"Flank","waist"],
    ["chest",s+"Shoulder","back"],
    ...["Thumb","Index","Middle","Ring","Little"].map(k => [s+"Hand",s+k]),
  ]),
];

export function neighbours(region) {
  const adjacent = new Set();
  for (const chain of chains) {
    const i = chain.indexOf(region);
    if (i < 0) continue;
    if (i) adjacent.add(chain[i-1]);
    if (i+1 < chain.length) adjacent.add(chain[i+1]);
  }
  return [...adjacent];
}

// The central transition belongs to the joint on BOTH sides of a split
// sleeve or trouser leg. A vertex can be 100% upperArm and still be elbow.
export function limbArea(role, along) {
  const digit = /^(Thumb|Index|Middle|Ring|Little)/.exec(role);
  if (digit) return digit[1];
  if (role === "Shoulder") return "Shoulder";
  if (role === "Toes") return "Foot";
  if (role === "Hand" || role === "Foot") {
    return along < .12 ? (role === "Hand" ? "Wrist" : "Ankle") : role;
  }
  const areas = {
    UpperArm:["Shoulder","UpperArm","Elbow"], LowerArm:["Elbow","Forearm","Wrist"],
    UpperLeg:["Hip","Thigh","Knee"], LowerLeg:["Knee","Calf","Ankle"],
  }[role];
  return areas?.[along < .24 ? 0 : along > .78 ? 2 : 1];
}

export function trunkArea(x, height, depth) {
  if (height < .12) return "pelvis";
  if (height > .93) return "neck";
  if (Math.abs(x) > .7 && Math.abs(depth) < .115) return (x > 0 ? "left" : "right")+"Flank";
  if (height > .48) return depth >= 0 ? "chest" : "back";
  return depth >= 0 ? "abdomen" : "waist";
}

export function followUp(region) {
  const area = regions[region]?.area;
  if (area === "Elbow") return "看上臂到前臂的承托、内折和外侧肘尖，另查袖片接触";
  if (area === "Knee") return "看膝前支撑与膝窝贴合，核对伸直和蹲底";
  if (area === "Hip" || area === "pelvis") return "看两侧髋前连续性和后臀体量，复看站立、半蹲和蹲底";
  if (area === "Shoulder") return "看肩峰和腋下，分辨袖子重叠与肩部塌陷";
  if (["chest","abdomen","back","waist","Flank"].includes(area))
    return "看躯干上下表面是否折回，换侧面确认与手臂、衣片的遮挡";
  if (area === "head" || area === "neck") return "看耳下、后颈和衣领，区分发丝遮挡与真实开缝";
  return "沿相邻骨段追踪两端，换机位确认束压、遮挡和断口";
}
