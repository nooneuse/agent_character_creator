// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { edgeSet, strainFrame, seamCandidates, seamPeak, seamRadius, screenMinMm } from "./strain_metrics.js";

const colors = [0x3866ad, 0x16c2bc, 0xffdf75, 0xff8837, 0xc91b52].map(c => new THREE.Color(c));
const stops = [1, 1.1, 1.25, 1.5, 2];
const neutral = new THREE.Color(0xcdd3e0);
const point = node => node.getWorldPosition(new THREE.Vector3());

function tint(value, out) {
  if (value < 0) return neutral;
  if (value <= 1) return colors[0];
  for (let i = 1; i < stops.length; i++) {
    if (value <= stops[i]) {
      return out.lerpColors(colors[i-1], colors[i], (value-stops[i-1]) / (stops[i]-stops[i-1]));
    }
  }
  return colors.at(-1);
}

function region(part, inside, minMm, paint = true) {
  const { mesh } = part;
  if (!mesh.isSkinnedMesh || (paint && !mesh.visible)) return;
  const { index, attributes } = mesh.geometry;
  const n = attributes.position.count;
  const included = new Uint8Array(n), bind = [], p = new THREE.Vector3();
  for (let i = 0; i < n; i++) {
    mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld);
    if (!inside(p)) continue;
    included[i] = 1;
    // Raw GLTF POSITION in bind space, before the runtime aligns the fingers.
    bind[i] = new THREE.Vector3().fromBufferAttribute(attributes.position, i).applyMatrix4(mesh.bindMatrix);
  }
  if (!bind.length) return;
  const edges = edgeSet(index?.count ?? n, i => index ? index.getX(i) : i, included,
    (a, b) => bind[a].distanceTo(bind[b]), minMm / 1000);
  if (!edges.length) return;
  const ids = [...new Set(edges.flatMap(e => [e.a, e.b]))];
  const positions = [];
  for (const i of ids) positions[i] = new THREE.Vector3();
  if (!paint) return { ...part, bind, ids, edges, positions };
  // Give each primitive its own color attribute, even for instanced geometry.
  const geometry = mesh.geometry.clone();
  const color = new THREE.BufferAttribute(new Float32Array(n*3), 3);
  geometry.setAttribute("color", color);
  for (let i = 0; i < n; i++) neutral.toArray(color.array, i*3);
  return { ...part, bind, ids, edges, geometry, color, positions, values: new Float32Array(n) };
}

export function inspectDeformation(vrm, tracker, restore, take, options, rest) {
  const { side, focus, minMm } = options;
  const poses = take.frames[0];
  // The first motion-capture frame can already be bent. Select the region at rest.
  restore(take.report.motion ? rest : poses[0]);
  const bone = name => vrm.humanoid.getRawBoneNode(side + name);
  const hand = bone("Hand"), middle = bone("MiddleProximal"), elbow = bone("LowerArm");
  const joint = focus === "shoulder" ? bone("UpperArm") : hand;
  if (!hand || !elbow || !joint) throw Error("当前侧缺少所需手臂骨骼。");
  const center = () => focus === "palm" && middle ? point(hand).lerp(point(middle), .71) : point(joint);
  const length = point(hand).distanceTo(point(elbow));
  if (!(length > 0)) throw Error("无法根据前臂长度定位。");
  const radius = length * (focus === "shoulder" ? .72 : focus === "palm" ? .62 : .42);
  const origin = center();
  const parts = tracker.parts.map(p => region(p, v => v.distanceTo(origin) <= radius, minMm)).filter(Boolean);
  if (!parts.length) throw Error("该范围没有可测量的蒙皮边，请换部位或降低最短边长。");
  const sample = paint => {
    for (const { mesh, ids, positions } of parts) {
      for (const i of ids) mesh.getVertexPosition(i, positions[i]).applyMatrix4(mesh.matrixWorld);
    }
    return strainFrame(parts, paint);
  };
  const candidates = seamCandidates(parts);
  const seam = { radiusMm: seamRadius*1000, count: candidates?.length ?? null, peak: null };
  const frames = poses.map((pose, frame) => {
    restore(pose);
    const result = sample(false);
    if (candidates) seam.peak = seamPeak(candidates, frame, seam.peak);
    return result;
  });
  if (seam.peak) {
    for (const p of [seam.peak.a, seam.peak.b]) {
      p.bindPositionM = parts.find(part => part.id === p.id).bind[p.vertex].toArray();
    }
  }
  const missing = [...new Set(["Thumb", "Index", "Middle", "Ring", "Little"].flatMap(digit =>
    ["Proximal", digit === "Thumb" ? "Metacarpal" : "Intermediate", "Distal"].map(segment => digit+segment)
  ).filter(name => !bone(name)))];
  const report = { ...options, physics: false, baseline: "bind", seam, radiusMm: radius*1000, missing,
    parts: parts.map(({ id, name, edges }) => ({ id, name, edges: edges.length })), frames };
  const heat = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, toneMapped: false });
  const context = new THREE.MeshBasicMaterial({ color: neutral, side: THREE.DoubleSide, toneMapped: false });
  const byMesh = new Map(parts.map(p => [p.mesh, p]));
  function render(stage, draw) {
    sample(true);
    const original = [], tmp = new THREE.Color();
    try {
      stage.traverseVisible(mesh => {
        if (!mesh.isMesh) return;
        original.push([mesh, mesh.geometry, mesh.material]);
        const p = byMesh.get(mesh);
        mesh.material = p ? heat : context;
        if (!p) return;
        mesh.geometry = p.geometry;
        for (const i of p.ids) tint(p.values[i], tmp).toArray(p.color.array, i*3);
        p.color.needsUpdate = true;
      });
      draw();
    } finally {
      for (const [mesh, geometry, material] of original) Object.assign(mesh, { geometry, material });
    }
  }

  function marker(ctx, camera, x, y, size, frame) {
    const edge = frames[frame].worst;
    if (!edge) return;
    const part = parts.find(p => p.id === edge.id);
    const vertex = i => part.mesh.getVertexPosition(i, new THREE.Vector3()).applyMatrix4(part.mesh.matrixWorld);
    const p = vertex(edge.a).lerp(vertex(edge.b), .5).project(camera);
    ctx.save();
    ctx.beginPath();
    ctx.rect(x, y, size, size);
    ctx.clip();
    ctx.beginPath();
    ctx.arc(x+(p.x+1)*size/2, y+(1-p.y)*size/2, 14, 0, Math.PI*2);
    ctx.strokeStyle = "white";
    ctx.lineWidth = 5;
    ctx.stroke();
    ctx.strokeStyle = "#712345";
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();
  }
  return { center, span: radius*2.25, report, render, marker, dispose() {
    for (const p of parts) p.geometry.dispose();
    heat.dispose();
    context.dispose();
  } };
}

// Fixed rest-space windows. Never reselect vertices from a posed hand.
export function screeningZones(vrm, tracker) {
  const zones = [], missing = [];
  const bone = name => {
    const node = vrm.humanoid.getRawBoneNode(name);
    return node && point(node);
  };
  function add(label, view, angle, actions, inside, checkSeams = false) {
    if (!inside) return missing.push(label + "缺少定位骨骼或尺度");
    const parts = tracker.parts.map(p => region(p, inside, screenMinMm, false)).filter(Boolean);
    if (!parts.length) return missing.push(label + "没有可测蒙皮边");
    const pairs = checkSeams ? seamCandidates(parts) : [];
    if (!pairs) missing.push(label + "同位点过多，未测接缝");
    else if (checkSeams && !pairs.length) missing.push(label + "未匹配到跨分件同位点");
    zones.push({ label, region: view, angle, actions, parts, pairs, edges: parts.reduce((n,p) => n+p.edges.length, 0) });
  }
  for (const [side, label, sign] of [["left","左",1], ["right","右",-1]]) {
    const shoulder = bone(side+"UpperArm"), wrist = bone(side+"Hand"), elbow = bone(side+"LowerArm");
    const radius = wrist && elbow && wrist.distanceTo(elbow)*.72;
    add(label+"肩袖", side+"Sleeve", sign*45, ["raise"], shoulder && radius &&
      (p => p.distanceTo(shoulder) <= radius), true);

    // Project the little knuckle perpendicular to the palm axis. This also
    // works with a rolled wrist and does not trust finger weights to pick the palm.
    const little = bone(side+"LittleProximal"), middle = bone(side+"MiddleProximal");
    const along = middle && wrist && middle.clone().sub(wrist);
    const length = along?.length();
    const outer = little && length && little.clone().sub(wrist);
    if (outer) outer.addScaledVector(along, -outer.dot(along)/(length*length));
    const width = outer?.length();
    if (width && (!bone(side+"LittleIntermediate") || !bone(side+"LittleDistal"))) {
      missing.push(label+"小指指节不全，无法验证完整屈指运动");
    }
    const v = new THREE.Vector3();
    add(label+"掌缘", side+"Hand", sign*116, ["grasp","stride"], width && (p => {
      v.subVectors(p, wrist);
      const u = v.dot(along)/(length*length);
      return u >= .12 && u <= .97 && v.dot(outer) >= .45*width*width && v.length() <= length*1.3;
    }));
  }
  const hips = bone("hips"), neck = bone("neck");
  const height = neck && hips && neck.y - hips.y;
  add("躯干", "shoulders", 45, ["stride","run"], height > 0 && (p =>
    p.y > hips.y && p.y < neck.y && Math.hypot(p.x-hips.x, p.z-hips.z) < height*.46));
  return { zones, missing };
}
