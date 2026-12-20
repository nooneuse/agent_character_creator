// SPDX-License-Identifier: Apache-2.0

// The CSS-scaled canvas has a shared caption strip above two square views.
export function panelPoint(event, rect, size, header) {
  const x = (event.clientX - rect.left) / rect.width * 2;
  const y = ((event.clientY - rect.top) / rect.height * (size + header) - header) / size;
  if (!(x >= 0 && x < 2 && y >= 0 && y < 1)) return null;
  const side = Math.floor(x);
  return { side, pointer: { x: 2 * (x - side) - 1, y: 1 - 2 * y } };
}

// PNG and JSON describe the same rendered frame, including asymmetric hiding.
export function comparisonName({ project, mode, shot, frame, angle, region, physics, sources }) {
  const base = [project, mode, shot?.label || "F" + frame, angle].join("-");
  if (shot) return base;
  const [left, right] = sources.map(source => source.hidden.length);
  return [base, region || "full", physics ? "physics-on" : "physics-off", `hidden-L${left}-R${right}`].join("-");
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
    return paired ? "两侧已隐藏 " + part.name : "名称无法唯一配对，仅隐藏所点一侧的 " + part.name;
  }

  function restore() {
    for (const mesh of changed) mesh.visible = true;
    changed.clear();
    hidden.forEach(m => m.clear());
  }

  return { hide, restore, snapshot: i => Array.from(hidden[i], ([node, name]) => ({ node, name })) };
}
