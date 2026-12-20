// SPDX-License-Identifier: Apache-2.0
// Data credits, frame ranges and binary layout: motions/README.md.
// Offsets refer to the original samples. Playback and inspection use 60 Hz.
function clip(group, label, source, offset, count, period, keys, angle, transition = 0) {
  return { group, label, source, offset, count, period, keys, angle, transition };
}

export const library = {
  stride: clip("日常", "自然行走", "accad", 0, 80, 74,
    { 74: "左迈", 92: "过渡", 111: "右迈", 129: "收脚" }, 45),
  stroll: clip("日常", "文静行走", "100style", 0, 80, 82,
    { 82: "左迈", 102: "过渡", 123: "右迈", 143: "收脚" }, 45),
  idle: clip("日常", "自然站立", "100style", 80, 300, 300,
    { 0: "站定", 75: "观察", 150: "呼吸", 225: "回看" }, 0, 30),
  sway: clip("日常", "重心轻摆", "accad", 80, 300, 300,
    { 30: "右移", 90: "过中线", 150: "左移", 240: "回摆" }, 0, 40),
  wave: clip("互动", "单手轻挥", "100style", 380, 300, 300,
    { 42: "抬手", 101: "轻挥", 181: "回摆", 255: "放下" }, 0, 30),
  waveHigh: clip("互动", "举高手挥", "100style", 680, 300, 300,
    { 45: "抬臂", 100: "举高", 171: "挥手", 251: "放下" }, 0, 30),
  reach: clip("互动", "单手上举", "100style", 980, 300, 300,
    { 42: "抬臂", 72: "过肩", 150: "上举", 247: "收回" }, 0, 30),
  stretch: clip("互动", "伸懒腰", "accad", 1930, 300, 300,
    { 85: "抬臂", 120: "上举", 180: "伸展", 237: "收回" }, 0, 40),
  leftTurn: clip("移动", "向左转身", "accad", 380, 300, 300,
    { 60: "起步", 140: "转向", 180: "侧身", 255: "迈步" }, 0, "once"),
  aboutTurn: clip("移动", "走步回身", "accad", 680, 300, 300,
    { 75: "向前", 150: "转身", 180: "回身", 250: "向后" }, 0, "once"),
  jog: clip("移动", "自然跑", "100style", 1280, 50, 50,
    { 55: "左迈", 65: "换步", 80: "右迈", 90: "换步" }, 90),
  run: clip("移动", "大步跑", "accad", 980, 50, 50,
    { 45: "抬腿", 56: "落脚", 72: "跨步", 85: "换步" }, 90),
  squat: clip("身体", "前伸半蹲", "100style", 1330, 300, 300,
    { 66: "前伸", 112: "半蹲", 146: "停留", 234: "起身" }, 45, 30),
  crouch: clip("身体", "深蹲起身", "accad", 1030, 300, 300,
    { 65: "屈膝", 112: "深蹲", 172: "停留", 231: "起身" }, 45),
  pickup: clip("身体", "俯身搬取", "accad", 1330, 300, 300,
    { 86: "前倾", 122: "下探", 168: "收臂", 212: "起身" }, 90, 54),
  lift: clip("身体", "弯腰提起", "accad", 1630, 300, 300,
    { 80: "前倾", 124: "弯腰", 154: "提起", 210: "回正" }, 90, 60),
};

export const libraryActions = Object.fromEntries(Object.entries(library).map(([id, c]) =>
  [id, [c.label, c.period < 300 ? 2 * c.period : c.period - 1, c.keys]]));

export function addMotionOptions(select) {
  const groups = new Map();
  for (const [id, { group, label }] of Object.entries(library)) {
    if (!groups.has(group)) {
      const el = document.createElement("optgroup");
      el.label = group;
      select.append(el);
      groups.set(group, el);
    }
    groups.get(group).append(new Option(label, id));
  }
}

// Insertion order matches the packed rotation tracks.
const parents = { hips: null, spine: "hips", chest: "spine", upperChest: "chest", neck: "upperChest", head: "neck" };
for (const side of ["left", "right"]) {
  parents[side + "Shoulder"] = "upperChest";
  parents[side + "UpperArm"] = side + "Shoulder";
  parents[side + "LowerArm"] = side + "UpperArm";
  parents[side + "Hand"] = side + "LowerArm";
  parents[side + "UpperLeg"] = "hips";
  parents[side + "LowerLeg"] = side + "UpperLeg";
  parents[side + "Foot"] = side + "LowerLeg";
  parents[side + "Toes"] = side + "Foot";
}
const bones = Object.keys(parents);
const stride = 3 + bones.length * 4;

export function decodeBank(source, buffer) {
  const end = Math.max(...Object.values(library).filter(c => c.source === source).map(c => c.offset + c.count));
  if (buffer.byteLength !== end * stride * 2) throw Error("内置动作数据长度有误，请刷新。");
  const view = new DataView(buffer);
  return Float32Array.from({ length: buffer.byteLength / 2 }, (_, i) => view.getInt16(i * 2, true) / 32767);
}

let pending;
export function loadMotions() {
  pending ??= Promise.all(["accad", "100style"].map(async source => {
    const response = await fetch("/motions/" + source + ".bin");
    if (!response.ok) throw Error("无法载入内置动作，请刷新。");
    return [source, decodeBank(source, await response.arrayBuffer())];
  })).then(Object.fromEntries).catch(error => { pending = null; throw error; });
  return pending;
}

// Periodic clips wrap through sample zero. Other gestures ease back to the start
// only in live playback. A turn holds its final heading until explicitly replayed.
export function sampleFrames(c, frame) {
  const once = c.transition === "once";
  const t = once ? Math.min(frame, c.period - 1) : frame % (c.period + c.transition);
  if (once && t >= c.period - 1) return [c.count - 1, c.count - 1, 0];
  if (c.transition && t >= c.period - 1) {
    const u = (t - c.period + 1) / (c.transition + 1);
    return [c.count - 1, 0, u * u * (3 - 2 * u)];
  }
  const x = t * c.count / c.period, a = Math.floor(x);
  return [a, (a + 1) % c.count, x - a];
}

export function bindMotions(humanoid, banks) {
  const nodes = Object.fromEntries(bones.map(name => [name, humanoid.getNormalizedBoneNode(name)]));
  const hips = nodes.hips, rest = hips.position.clone();
  const q = hips.quaternion.clone(), next = q.clone();
  // An optional bone can be absent. Compose its rotation into each surviving
  // child in parent-first order so the hand and head keep their orientation.
  const tracks = [];
  for (const [name, node] of Object.entries(nodes)) {
    if (!node) continue;
    const offsets = [];
    let bone = name;
    do {
      offsets.unshift(3 + 4 * bones.indexOf(bone));
      bone = parents[bone];
    } while (bone && !nodes[bone]);
    tracks.push({ node, offsets });
  }
  return (id, frame) => {
    const c = library[id], values = banks[c.source];
    const [i, j, mix] = sampleFrames(c, frame);
    const a = (c.offset + i) * stride, b = (c.offset + j) * stride;
    for (const { node, offsets } of tracks) {
      node.quaternion.identity();
      for (const k of offsets) {
        q.fromArray(values, a + k).normalize();
        next.fromArray(values, b + k).normalize();
        node.quaternion.multiply(q.slerp(next, mix));
      }
    }
    const delta = k => (values[a + k] * (1 - mix) + values[b + k] * mix) * rest.y;
    hips.position.set(rest.x + delta(0), rest.y + delta(1), rest.z + delta(2));
  };
}
