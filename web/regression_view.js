// SPDX-License-Identifier: Apache-2.0

// The CSS-scaled canvas has a shared caption strip above one to three square views.
export function panelPoint(event, rect, size, header, sides = [0, 1]) {
  const x = (event.clientX - rect.left) / rect.width * sides.length;
  const y = ((event.clientY - rect.top) / rect.height * (size + header) - header) / size;
  if (!(x >= 0 && x < sides.length && y >= 0 && y < 1)) return null;
  const side = Math.floor(x);
  return { side: sides[side], pointer: { x: 2 * (x - side) - 1, y: 1 - 2 * y } };
}

// Center in the original panel's NDC. Keep a zoomed crop inside that frame.
export function cropAt(zoom, x = 0, y = 0) {
  if (zoom === 1) return { zoom, x: 0, y: 0 };
  const limit = 1 - 1 / zoom;
  const clamp = v => Math.max(-limit, Math.min(limit, v));
  return { zoom, x: clamp(x), y: clamp(y) };
}

export function focusAt(crop, pointer) {
  return cropAt(Math.max(2, crop.zoom), crop.x + pointer.x / crop.zoom, crop.y + pointer.y / crop.zoom);
}

export function applyCrop(camera, { zoom, x, y }) {
  const half = (camera.right - camera.left) / 2;
  camera.left = (x - 1 / zoom) * half;
  camera.right = (x + 1 / zoom) * half;
  camera.top = (y + 1 / zoom) * half;
  camera.bottom = (y - 1 / zoom) * half;
  camera.updateProjectionMatrix();
}

// Keep the actual animated material's alpha (cutouts, transparent hair and outlines).
// Colorize only this panel, then put white behind it. No material swaps.
export function drawSilhouette(ctx, stage, renderer, paint, x, y, size, height = size) {
  const background = stage.background, alpha = renderer.getClearAlpha();
  ctx.save();
  try {
    stage.background = null;
    renderer.setClearAlpha(0);
    paint();
    ctx.beginPath();
    ctx.rect(x, y, size, height);
    ctx.clip();
    ctx.clearRect(x, y, size, height);
    ctx.drawImage(renderer.domElement, x, y, size, height);
    ctx.globalCompositeOperation = "source-in";
    ctx.fillStyle = "#242942";
    ctx.fillRect(x, y, size, height);
    ctx.globalCompositeOperation = "destination-over";
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(x, y, size, height);
  } finally {
    ctx.restore();
    stage.background = background;
    renderer.setClearAlpha(alpha);
  }
}

// PNG and JSON describe the same rendered frame, including asymmetric hiding.
export function comparisonName({ project, mode, shot, frame, angle, region, physics, sources, display, silhouette, crop, surface, tilt, material }) {
  const base = [project, mode, shot?.label || "F" + frame, angle].join("-");
  if (shot) return base;
  const suffix = [];
  if (display && display !== "both") suffix.push(display);
  if (surface) suffix.push(surface);
  if (tilt) suffix.push("tilt" + tilt);
  if (material?.uv?.pixel) suffix.push("uv", material.uv.side, ...material.uv.pixel);
  if (material?.enhanced) suffix.push("boost");
  if (silhouette) suffix.push("silhouette");
  if (crop?.zoom > 1) suffix.push(crop.zoom + "x", crop.x.toFixed(3), crop.y.toFixed(3));
  const [left, right] = sources.map(source => source.hidden.length);
  const hidden = sources.length > 2 ? "hidden-" + sources.map(s => s.hidden.length).join("-") :
    right === undefined ? `hidden-${left}` : `hidden-L${left}-R${right}`;
  return [base, region || "full", physics ? "physics-on" : "physics-off", hidden, ...suffix].join("-");
}

// A glTF node may have several primitives. Never match by node index across files.
export function createVisibility(trackers) {
  const hidden = trackers.map(() => new Map());
  const changed = new Set();

  function hide(side, camera, pointer) {
    const tracker = trackers[side];
    const targets = tracker.parts.filter(p => p.mesh.visible);
    const part = tracker.pick(camera, pointer, targets)?.part;
    if (!part) return "未选中组件，请点在模型上。";
    const { nodeName } = part;
    const matches = trackers.map(t => new Set(t.parts.filter(p => p.nodeName === nodeName).map(p => p.node)));
    const paired = typeof nodeName === "string" && nodeName.trim() && matches.every(nodes => nodes.size === 1);
    trackers.forEach((t, index) => {
      if (!paired && side !== index) return;
      const node = side === index ? part.node : [...matches[index]][0];
      for (const p of t.parts) {
        if (p.node !== node || !p.mesh.visible) continue;
        changed.add(p.mesh);
        p.mesh.visible = false;
        hidden[index].set(node, p.name);
      }
    });
    if (trackers.length === 1) return "已隐藏 " + part.name;
    return paired ? (trackers.length === 2 ? "两侧" : "各栏") + "已隐藏 " + part.name : "名称无法唯一配对，仅隐藏所点一侧的 " + part.name;
  }

  function restore() {
    for (const mesh of changed) mesh.visible = true;
    changed.clear();
    hidden.forEach(m => m.clear());
  }

  function isolate(name) {
    const nodes = trackers.map(t => new Set(t.parts.filter(p => p.nodeName === name).map(p => p.node)));
    if (!name || nodes.some(matches => matches.size !== 1)) return false;
    restore();
    trackers.forEach((tracker, index) => {
      for (const p of tracker.parts) {
        if (nodes[index].has(p.node) || !p.mesh.visible) continue;
        changed.add(p.mesh);
        p.mesh.visible = false;
        hidden[index].set(p.node, p.name);
      }
    });
    return true;
  }

  return { hide, restore, isolate, snapshot: i => Array.from(hidden[i], ([node, name]) => ({ node, name })) };
}
