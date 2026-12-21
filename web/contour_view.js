// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { sliceProfiles, compareProfiles, signedMm } from "./face_contour.js";
import { drawDetailSheet } from "./expression_details.js";

// Use glTF node identity, including all material primitives of a split node.
// A front ray vote suggests a surface only. Let the user correct either side.
export function chooseSurface(model, frame, select) {
  const { scene, parser } = model, byNode = new Map(), lookup = new Map();
  scene.traverse(o => {
    if (!o.isMesh || !o.visible || !o.geometry.attributes.position) return;
    let node = o;
    while (node.parent && node.parent !== scene && parser.associations.get(node)?.nodes == null) node = node.parent;
    if (parser.associations.get(node)?.nodes == null) node = o;
    if (!byNode.has(node)) byNode.set(node, { name: node.name, meshes: [], votes: 0 });
    const part = byNode.get(node);
    part.meshes.push(o);
    lookup.set(o, part);
  });
  const meshes = [...lookup.keys()], ray = new THREE.Raycaster();
  ray.ray.direction.set(0, 0, -1);
  for (const y of [.10, .17, .22]) {
    for (const x of [-.12, 0, .12]) {
      ray.ray.origin.copy(frame.center).addScaledVector(new THREE.Vector3(x, -y, 1), frame.span);
      const hit = ray.intersectObjects(meshes, false).find(h => ![h.object.material].flat()[h.face.materialIndex]?.isOutline);
      if (hit) lookup.get(hit.object).votes++;
    }
  }
  const parts = [...byNode.values()];
  const options = parts.map((p, i) => new Option("#" + i + " " + (p.name || "网格"), i));
  select.replaceChildren(new Option("请选择脸部网格", ""), ...options);
  const best = parts.reduce((max, p) => Math.max(max, p.votes), 0);
  if (best >= 3) select.value = parts.findIndex(p => p.votes === best);
  return parts;
}

function geometry(part, center) {
  const point = new THREE.Vector3();
  return part.meshes.map(mesh => {
    const g = mesh.geometry, positions = new Float64Array(g.attributes.position.count * 3);
    for (let i = 0; i < positions.length / 3; i++) {
      mesh.getVertexPosition(i, point).applyMatrix4(mesh.matrixWorld).sub(center).toArray(positions, 3*i);
    }
    return { positions, indices: g.index?.array };
  });
}

function overlay(image, scan, span, crop) {
  const ctx = image.getContext("2d"), scale = image.width * crop.zoom / span;
  const x = p => image.width / 2 + (p - crop.x) * scale;
  const y = p => image.height / 2 - (p - crop.y) * scale;
  for (const [key, color] of [["originalX", "#00cabc"], ["currentX", "#f24153"]]) {
    ctx.beginPath();
    let start = true;
    for (const point of scan.trace) {
      if (!point) { start = true; continue; }
      ctx[start ? "moveTo" : "lineTo"](x(point[key]), y(point.y));
      start = false;
    }
    ctx.lineWidth = 6;
    ctx.strokeStyle = "#ffffffbb";
    ctx.stroke();
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.stroke();
  }
  const peak = scan.peak;
  ctx.setLineDash([9, 6]);
  ctx.strokeStyle = "#5e477d";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, y(peak.y));
  ctx.lineTo(image.width, y(peak.y));
  ctx.stroke();
}

// Shares the inspector's camera, renderer, export and click-to-zoom controls.
// Reuse neutral geometry scans while changing angle, zoom or lighting.
export function contourView(el, current, original, eyes, shift, jump) {
  const selects = [el("Before"), el("After")];
  const originalEyes = { ...eyes, center: eyes.center.clone().add(shift) };
  const parts = [chooseSurface(original, originalEyes, selects[0]), chooseSurface(current, eyes, selects[1])];
  const strip = el("Scan");
  let cache, angle;
  function angles(scans, peakAngle) {
    strip.replaceChildren();
    const max = Math.abs(scans.find(s => s.angle === peakAngle).peak.deltaMm);
    for (const sign of [-1, 1]) {
      const line = document.createElement("div");
      const label = document.createElement("span");
      label.textContent = sign < 0 ? "左斜侧 −" : "右斜侧 +";
      line.append(label);
      for (const s of scans.filter(s => Math.sign(s.angle) === sign)) {
        const btn = document.createElement("button");
        btn.dataset.angle = s.angle;
        btn.disabled = !s.peak;
        btn.textContent = Math.abs(s.angle) + "°";
        btn.title = s.peak ? s.angle + "° · " + signedMm(s.peak.deltaMm) : "共同取样不足";
        btn.setAttribute("aria-label", btn.title);
        const fraction = s.peak && max > .001 ? Math.abs(s.peak.deltaMm) / max : 0;
        btn.style.setProperty("--extent", Math.round(fraction * 100) + "%");
        btn.onclick = () => { angle = s.angle; jump(); };
        line.append(btn);
      }
      strip.append(line);
    }
  }
  return function draw(ctx, result, capture, title, crop) {
    const chosen = selects.map((s, i) => parts[i][s.value]);
    if (!chosen.every(Boolean)) throw Error("请为两版各选一个脸部网格。");
    const key = [result.region, ...selects.map(s => s.value)].join("/");
    const center = new THREE.Vector3().fromArray(result.center);
    const [bottom, top] = { eyes: [-.21, -.045], mouth: [-.54, .44], face: [-.30, .30] }[result.region]
      .map(v => v * result.span);
    if (cache?.key !== key) {
      const pair = chosen.map((part, i) => sliceProfiles(geometry(part, i ? center : center.clone().add(shift)), bottom, top));
      const analysis = compareProfiles(...pair, bottom, top);
      if (analysis.peakAngle == null) throw Error("共同取样不足，请核对两版脸部网格或更换取景。");
      cache = { ...analysis, key };
      angle = analysis.peakAngle;
      angles(cache.scans, angle);
    }
    const scan = cache.scans.find(s => s.angle === angle);
    for (const btn of strip.querySelectorAll("button")) btn.setAttribute("aria-pressed", +btn.dataset.angle === angle);
    const { peak } = scan;
    const offset = { ...crop, x: crop.x + (peak.originalX + peak.currentX) / 2, y: crop.y + peak.y };
    const span = result.region === "mouth" ? result.span : result.span * .44;
    const view = { frame: { center, span }, offset, shift };
    const width = 720, height = 540;
    const images = [true, false].map(ref => capture({}, width, height, angle, ref, null, view));
    const combined = document.createElement("canvas");
    combined.width = width;
    combined.height = height;
    combined.getContext("2d").drawImage(images[1], 0, 0);
    overlay(combined, scan, span, offset);
    const rows = [{ label: (angle > 0 ? "+" : "") + angle + "°", weights: {} }];
    const cols = ["原件", "当前预览", "青 · 原件    红 · 当前    峰值 " + signedMm(peak.deltaMm)];
    const sheet = drawDetailSheet(ctx, { title: title + "   ·   原件 SHA " + result.reference.sha256.slice(0, 12)
      + "   ·   " + crop.zoom + "×", width, height, cols, rows, render: (_, j) => j === 2 ? combined : images[j] });
    return { ...sheet, angle, span, crop: offset, band: [bottom, top], peak, trace: scan.trace,
      peakAngle: cache.peakAngle, scans: cache.scans.map(({ angle, valid, peak }) => ({ angle, valid, peak })),
      surfaces: chosen.map(({ name, votes }, i) => ({ name, votes, index: +selects[i].value })) };
  };
}
