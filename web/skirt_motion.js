// SPDX-License-Identifier: Apache-2.0
import { attachmentActions, attachmentPose } from "./attachment_motion.js";
import { libraryActions } from "./motion_library.js";

// Preserve the original procedural tests and their published frame numbers.
export function walkPose(phase, setRot, hips, hipsRestY, stride = 1) {
  const s = Math.sin(phase);
  const c = Math.cos(phase);
  // Left leg forward (-rx), Right leg backward (+rx)
  const lThigh = -0.36 * s * stride;
  const rThigh = 0.36 * s * stride;
  const lKnee = Math.max(0, c) * 0.58 * stride + 0.06;
  const rKnee = Math.max(0, -c) * 0.58 * stride + 0.06;

  setRot("leftUpperLeg", lThigh, 0.0, 0.02);
  setRot("rightUpperLeg", rThigh, 0.0, -0.02);
  setRot("leftLowerLeg", lKnee, 0.0, 0.0);
  setRot("rightLowerLeg", rKnee, 0.0, 0.0);
  setRot("leftFoot", -lThigh * 0.35 - lKnee * 0.25, 0.0, 0.0);
  setRot("rightFoot", -rThigh * 0.35 - rKnee * 0.25, 0.0, 0.0);

  // Keep bare UpperArm gentle (ry=+-0.22) and carry sleeve back-sweep roll on LowerArm
  setRot("leftUpperArm", 0.08 + 0.24 * s, -0.22, -0.94);
  setRot("rightUpperArm", 0.08 - 0.24 * s, 0.22, 0.94);
  setRot("leftLowerArm", 0.72, -0.20 - Math.max(0, -s) * 0.20, -0.04);
  setRot("rightLowerArm", 0.72, 0.20 + Math.max(0, s) * 0.20, 0.04);

  // Hips bob + counter torso twist
  if (hips) {
    hips.position.y = hipsRestY + Math.abs(c) * 0.024 - 0.012;
  }
  setRot("hips", 0.02, 0.07 * s, 0.03 * s);
  setRot("spine", 0.03, -0.06 * s, -0.02 * s);
  setRot("chest", 0.02, -0.04 * s, 0.0);
  setRot("head", -0.02, 0.03 * s, 0.0);
}

// Frame zero follows a neutral warm-up. All positions are in metres.
export const FPS = 60;
export const WARMUP = 30;
export const deformationActions = {
  grasp: ["摊手与握拳", 120, { 0: "T 姿势", 30: "摊手", 65: "握拳", 100: "松开" }],
  wrist: ["手腕弯曲与旋转", 150, { 30: "摊手", 60: "屈腕", 90: "伸腕", 120: "旋转" }],
  raise: ["放下与抬臂", 144, { 0: "平举", 48: "放下", 96: "抬高", 144: "平举" }],
  ...Object.fromEntries(Object.entries({ Thumb: "拇指", Index: "食指", Middle: "中指", Ring: "无名指", Little: "小指" })
    .map(([digit, name]) => [digit, ["单指 · " + name, 120, { 30: "摊手", 48: "半弯", 65: "弯曲", 100: "松开" }]])),
};
const recoveryKeys = { 36: "抬腿", 47: "收脚中", 54: "收回", 90: "回落" };
export const dynamicsActions = {
  walk: ["基准行走 · 两周期", 184, { 98: "抬脚", 119: "左迈", 141: "收脚", 163: "右迈" }],
  wide: ["大步行走 · 两周期", 184, { 98: "抬脚", 119: "左迈", 141: "收脚", 163: "右迈" }],
  recover: ["左腿抬起与收脚", 120, recoveryKeys],
  recoverRight: ["右腿抬起与收脚", 120, recoveryKeys],
  stop: ["行走后停步", 168, { 77: "迈步", 98: "收脚", 110: "站定", 150: "回落" }],
  drag: ["静止左右横拖", 180, { 36: "左端", 72: "过中线", 108: "右端", 162: "回落" }],
  brake: ["快速横移与急停", 96, { 15: "横移", 24: "急停", 31: "停后", 84: "回落" }],
  jump: ["轻跳与落地", 120, { 18: "屈膝", 39: "腾空", 54: "落地", 102: "回落" }],
  turn: ["左右转身", 168, { 36: "左转", 72: "转回", 108: "右转", 156: "回落" }],
};
export const scenarios = { ...libraryActions, ...attachmentActions, ...dynamicsActions, ...deformationActions };

function ease(t) {
  t = Math.max(0, Math.min(1, t));
  return t * t * (3 - 2 * t);
}

export function poseAt(action, f, root, hips, restY, rotate) {
  if (Object.hasOwn(attachmentActions, action)) return attachmentPose(action, f, root, rotate);
  if (action === "raise") {
    const z = -1.42 * ease(f/48) + 2.3 * ease((f-48)/48) - .88 * ease((f-96)/48);
    rotate("leftUpperArm", 0, 0, z);
    rotate("rightUpperArm", 0, 0, -z);
  } else if (Object.hasOwn(deformationActions, action)) {
    const wrist = action === "wrist";
    const ready = ease(f/30) * ease(((wrist ? 150 : 120) - f)/20);
    const curl = wrist ? 0 : ease((f-30)/35) * ease((100-f)/35);
    const pulse = mid => ease((f-mid+30)/30) * ease((mid+30-f)/30);
    handPose((name, x, y, z) => {
      if (wrist && name.endsWith("Hand")) {
        x -= 1.2 * pulse(120);
        y += (name.startsWith("left") ? 1 : -1) * .78 * (pulse(60)-pulse(90));
      }
      rotate(name, x*ready, y*ready, z*ready);
    }, curl, action === "grasp" ? null : action);
  } else if (["walk", "wide", "stop"].includes(action)) {
    const amount = ease(f / 12) * (action === "stop" ? ease((110 - f) / 12) : 1);
    const phase = Math.max(0, f - 12) * Math.PI / 43;
    walkPose(phase, (name, x, y, z) => rotate(name, x * amount, y * amount, z * amount),
      hips, restY, action === "wide" ? 1.55 : 1);
    hips.position.y = restY + (hips.position.y - restY) * amount;
  } else if (action === "recover" || action === "recoverRight") {
    const side = action === "recover" ? "left" : "right";
    const lift = ease(f / 30) * ease((54 - f) / 18);
    rotate(side+"UpperLeg", -0.87 * lift, 0, 0);
    rotate(side+"LowerLeg", 1.35 * lift, 0, 0);
    rotate(side+"Foot", -0.24 * lift, 0, 0);
  } else if (action === "jump") {
    const t = (f - 24) / 30;
    const bend = ease(f / 18) * ease((24 - f) / 6) + ease((f - 54) / 6) * ease((78 - f) / 18);
    hips.position.y = restY - 0.06 * bend + Math.max(0, 0.72 * t * (1 - t));
    for (const side of ["left", "right"]) {
      rotate(side + "UpperLeg", -0.4 * bend, 0, 0);
      rotate(side + "LowerLeg", 0.8 * bend, 0, 0);
      rotate(side + "Foot", -0.4 * bend, 0, 0);
    }
  } else if (action === "brake") {
    root.position.x = 0.78 * Math.min(1, f / 24) ** 2;
  } else {
    const sweep = ease(f / 36) - 2 * ease((f - 36) / 72) + ease((f - 108) / 36);
    if (action === "turn") root.rotation.y = sweep * Math.PI / 3;
    else root.position.x = sweep * 0.46;
  }
}

export function sheetFrames(action, frame, adjacent) {
  const [, end, keys] = scenarios[action];
  if (!adjacent) return Object.keys(keys).map(Number);
  const start = Math.min(end - 3, Math.max(0, frame - 1));
  return [start, start + 1, start + 2, start + 3];
}

// Observe only the private playback instance. Keep solver order, arguments and
// corrections intact. A joint may visit several colliders in a single step.
export function observeContacts(joints, sample, run) {
  let current;
  const originals = [];
  function intercept(obj, key, wrap) {
    const original = obj[key];
    const own = Object.hasOwn(obj, key);
    if (typeof original !== "function") throw Error("当前 VRM 运行时无法记录碰撞。");
    originals.push(() => { if (own) obj[key] = original; else delete obj[key]; });
    obj[key] = wrap(original);
  }
  try {
    const shapes = new Map();
    for (const joint of joints) {
      intercept(joint, "update", original => function (...args) {
        current = joint;
        try { return original.apply(this, args); }
        finally { current = null; }
      });
      for (const group of joint.colliderGroups) {
        for (const collider of group.colliders) shapes.set(collider.shape, collider);
      }
    }
    for (const [shape, collider] of shapes) {
      intercept(shape, "calculateCollision", original => function (...args) {
        const distance = original.apply(this, args);
        if (current) {
          if (!Number.isFinite(distance)) throw Error("碰撞间距无效。");
          sample(current, collider, distance);
        }
        return distance;
      });
    }
    run();
  } finally {
    originals.reverse().forEach(restore => restore());
  }
}

export function contactStats() {
  return { minMm: null, closestFrame: null, closestJoint: null, closestCollider: null, hitFrames: [] };
}

export function record(stats, frame, joint, collider, metres) {
  const mm = metres * 1000;
  if (stats.minMm === null || mm < stats.minMm) {
    Object.assign(stats, { minMm: mm, closestFrame: frame, closestJoint: joint, closestCollider: collider });
  }
  if (mm < 0 && stats.hitFrames.at(-1) !== frame) stats.hitFrames.push(frame);
}

// Match by unique names. A missing or ambiguous chain has no numeric baseline.
export function pairedChains(reports) {
  const names = new Set(reports.flatMap(report => report.chains.map(c => c.name)));
  return [...names].map(name => ({
    name,
    sides: reports.map(report => {
      const matches = report.chains.filter(c => c.name === name);
      return matches.length === 1 ? { chain: matches[0] } : { issue: matches.length ? "重名 · 无法配对" : "缺失" };
    }),
  }));
}

export function handPose(setRot, fist, digit = null) {
  // Bring forearms forward (-ry on left, +ry on right) and supinate palms (+rx) toward camera
  setRot("leftUpperArm", 0.15, -0.30, -0.95);
  setRot("rightUpperArm", 0.15, 0.30, 0.95);
  setRot("leftLowerArm", 0.0, -0.55, 0.10);
  setRot("rightLowerArm", 0.0, 0.55, -0.10);
  setRot("leftHand", 0.75, 0.0, 0.0);
  setRot("rightHand", 0.75, 0.0, 0.0);

  const curlAngles = [1.35, 1.50, 1.15];

  ["Index", "Middle", "Ring", "Little"].forEach((finger) => {
    ["Proximal", "Intermediate", "Distal"].forEach((seg, sIdx) => {
      const ang = digit && finger !== digit ? 0 : fist * curlAngles[sIdx];
      setRot(`left${finger}${seg}`, 0.0, 0.0, -ang);
      setRot(`right${finger}${seg}`, 0.0, 0.0, ang);
    });
  });

  if (digit && digit !== "Thumb") fist = 0;
  // Sweep thumb across (+X) and toward (-Z) over curled index & middle fingers
  setRot("leftThumbMetacarpal", 0.58 * fist, 0.72 * fist, -0.20 * fist);
  setRot("leftThumbProximal", 0.25 * fist, 0.48 * fist, -0.32 * fist);
  setRot("leftThumbDistal", 0.15 * fist, 0.38 * fist, -0.42 * fist);
  setRot("rightThumbMetacarpal", 0.58 * fist, -0.72 * fist, 0.20 * fist);
  setRot("rightThumbProximal", 0.25 * fist, -0.48 * fist, 0.32 * fist);
  setRot("rightThumbDistal", 0.15 * fist, -0.38 * fist, 0.42 * fist);
}
