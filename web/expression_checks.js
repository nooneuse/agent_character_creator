// SPDX-License-Identifier: Apache-2.0
const eyes = { blink: "双眼", blinkLeft: "角色左眼", blinkRight: "角色右眼" };
const moods = { angry: "生气", sad: "难过", surprised: "惊讶", happy: "开心", relaxed: "放松" };
const mouth = { aa: "A", ih: "I", ou: "U", ee: "E", oh: "O" };
const presets = { ...eyes, ...moods, ...mouth };

// A VRM with no expressions extension can still supply the neutral camera.
// Check every requested pose before starting a batch or creating its directory.
export function prepareCapture(manager, keys) {
  for (const key of keys) {
    if (!manager?.getExpression(key)) throw Error("缺少表情 " + key);
  }
  return (key, weight) => {
    manager?.resetValues();
    if (key !== "neutral") manager.setValue(key, weight);
    manager?.update();
  };
}

// A mixed row starts with the emotion, never neutral. Only the second input varies.
export function casesFor(group, hold, vowel) {
  const overlay = group === "mix" ? "blink" : group === "talk" ? vowel : null;
  const items = group === "eyes" ? eyes : group === "mouth" ? mouth : moods;
  return Object.entries(items).map(([name, label]) => ({
    name, label, overlay,
    weights: [0, .5, 1].map(w => overlay ? { [name]: hold, [overlay]: w } : { [name]: w }),
  }));
}

export function bindingInfo(manager) {
  return Object.fromEntries(Object.keys(presets).map(name => {
    const expr = manager?.getExpression(name);
    return [name, { binds: expr?.binds?.length || 0, binary: expr?.isBinary,
      blink: expr?.overrideBlink, mouth: expr?.overrideMouth }];
  }));
}

// Highlight RGB changes on a muted copy. Count endpoints, not disjoint areas of a mouth
// or eyelid inferred from colour. A change is evidence of motion, not correct closure.
export const threshold = 5;
export function difference(start, end, out) {
  let changed = 0;
  for (let i = 0; i < start.length; i += 4) {
    const d = Math.max(Math.abs(start[i] - end[i]), Math.abs(start[i+1] - end[i+1]), Math.abs(start[i+2] - end[i+2]));
    const gray = 36 + (end[i] + end[i+1] + end[i+2]) / 9;
    if (d >= threshold) {
      ++changed;
      out[i] = 255;
      out[i+1] = Math.max(71, 213 - d * 2);
      out[i+2] = 54;
    } else {
      out[i] = gray;
      out[i+1] = gray + 4;
      out[i+2] = gray + 19;
    }
    out[i+3] = 255;
  }
  return changed;
}

export function rowStatus(row, info, changed) {
  const missing = Object.keys(row.weights[2]).filter(name => !info[name].binds);
  if (missing.length) return "缺绑定 · " + missing.join(" / ");
  const override = row.overlay && info[row.name][row.overlay === "blink" ? "blink" : "mouth"];
  if (override === "block") return "设置 · block";
  if (!changed) return override === "blend" ? "未见变化 · blend" : "未见变化";
  return override === "blend" ? "混合 · blend" : "";
}

// Ignore labels, gutters, and the derived difference panel when picking geometry.
export function cellAt(x, y, layout, count, columns = 3) {
  const { left, top, w, h, gap } = layout;
  const col = Math.floor((x - left) / (w + gap)), row = Math.floor((y - top) / (h + gap));
  if (col < 0 || col >= columns || row < 0 || row >= count) return null;
  const u = ((x - left) % (w + gap)) / w, v = ((y - top) % (h + gap)) / h;
  return u >= 1 || v >= 1 ? null : { row, col, x: u * 2 - 1, y: 1 - v * 2 };
}

// On front-facing part views, mark small patches separated from the main opening.
// Use the dominant flat colour as the surrounding surface. Ignore cut edges,
// single-pixel noise and ambiguous crops. No assumption about the skin colour.
export function isolatedPatches(pixels, w, h) {
  const rgb = i => (pixels[4*i] << 16) | (pixels[4*i+1] << 8) | pixels[4*i+2];
  const count = w * h;
  let base = -1, votes = 0;
  for (let i = 0; i < count; ++i) {
    if (!votes) base = rgb(i);
    votes += rgb(i) === base ? 1 : -1;
  }
  const mask = new Uint8Array(count);
  let total = 0;
  for (let i = 0; i < count; ++i) {
    if (rgb(i) !== base) { mask[i] = 1; ++total; }
  }
  if (!total || total >= count / 2) return [];
  const queue = new Int32Array(total), parts = [];
  for (let i = 0; i < count; ++i) {
    if (!mask[i]) continue;
    let left = w, right = 0, top = h, bottom = 0, area = 1;
    queue[0] = i;
    mask[i] = 0;
    for (let k = 0; k < area; k++) {
      const x = queue[k] % w, y = Math.floor(queue[k] / w);
      left = Math.min(x, left);
      right = Math.max(x, right);
      top = Math.min(y, top);
      bottom = Math.max(y, bottom);
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const index = queue[k] + dy*w + dx;
        if (x + dx < 0 || x + dx >= w || !mask[index]) continue;
        mask[index] = 0;
        queue[area++] = index;
      }
    }
    if (area >= 4 && left && top && right < w - 1 && bottom < h - 1) {
      parts.push({ left, right, top, bottom, area });
    }
  }
  const main = parts.find(p => p.left <= w/2 && p.right >= w/2 && p.area > .001 * count);
  return main ? parts.filter(p => p.area < main.area / 4 &&
    (p.left > main.right || p.right < main.left) && p.top < main.bottom + h*.1 && p.bottom > main.top - h*.1) : [];
}
