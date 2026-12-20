// SPDX-License-Identifier: Apache-2.0
// One camera in Three.js world coordinates. Span is the smaller viewport dimension.
export function readViews(raw) {
  if (!raw) return [];
  const views = JSON.parse(raw);
  if (!Array.isArray(views) || views.length > 16 || views.some(v =>
    !Array.isArray(v) || v.length !== 7 || typeof v[0] !== "string" ||
    !v[0].trim() || v[0].length > 28 || v.slice(1).some(n => !Number.isFinite(n) || Math.abs(n) > 1e5) ||
    v[4] < 0.00001 || Math.abs(v[5]) > 360 || Math.abs(v[6]) > 89)) {
    throw Error("自定义机位无效，请检查名称、中心坐标、取景范围与角度。");
  }
  return views;
}

// Fragment-only navigation (including browser back/forward) reuses the viewer.
export function watchViews(page, apply) {
  function sync() {
    const raw = new URLSearchParams(page.location.hash.slice(1)).get("views");
    let views;
    try {
      views = readViews(raw);
    } catch {
      apply([], "链接里的机位无效，已切回全身。");
      return;
    }
    apply(views, "");
  }
  page.addEventListener("hashchange", sync);
  sync();
}

export function framing(min, max, pivot) {
  const [w, h, d] = max.map((v, i) => v - min[i]);
  const [x, y, z] = max.map((v, i) => (v + min[i]) / 2);
  const full = Math.max(w, h, d);
  if (!Number.isFinite(full) || full <= 0) throw Error("模型缺少可见几何。");
  const neck = pivot || [x, min[1] + h * 0.82, z];
  return {
    full: ["全身", x, y, z, full * 1.1, 0, 0],
    head: ["头部", neck[0], (neck[1] + max[1]) / 2, neck[2],
      Math.max(full * 0.32, (max[1] - neck[1]) * 1.4), 0, 0],
    upper: ["上半身", x, min[1] + h * 0.72, z, full * 0.64, 0, 0],
    lower: ["下半身", x, min[1] + h * 0.28, z, full * 0.64, 0, 0],
    neck: ["头颈", ...neck, full * 0.12, 90, 0],
  };
}

// Compare triangle multisets, independent of vertex/face ordering. Positions are
// in the mesh's local rest space. A different pose or UV is not a new triangle.
export function unmatchedFaces(a, b) {
  function keys({ positions, indices }) {
    const points = [];
    for (let i = 0; i < positions.length; i += 3) {
      points.push(positions[i] + "," + positions[i + 1] + "," + positions[i + 2]);
    }
    const list = [];
    const at = i => points[indices ? indices[i] : i];
    for (let i = 0; i < (indices?.length ?? points.length); i += 3) {
      list.push([at(i), at(i + 1), at(i + 2)].sort().join("|"));
    }
    return list;
  }
  const left = keys(a), right = keys(b);
  const pool = new Map(), before = new Set(), after = new Set();
  left.forEach((key, i) => {
    if (!pool.has(key)) pool.set(key, []);
    pool.get(key).push(i);
  });
  right.forEach((key, i) => {
    if (pool.get(key)?.pop() === undefined) after.add(i);
  });
  for (const remaining of pool.values()) for (const i of remaining) before.add(i);
  return [before, after];
}

export function cameraRect(width, height, span) {
  const unit = span / Math.min(width, height);
  return { x: unit * width / 2, y: unit * height / 2, unit };
}
