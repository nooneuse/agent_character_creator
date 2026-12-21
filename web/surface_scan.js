// SPDX-License-Identifier: Apache-2.0
// Left and right refer to the avatar. These are frames in the procedural clips.
export const surfaceShots = [
  ["raise", 0, "Arm", "臂内侧", 90, -78],
  ["raise", 0, "Sleeve", "袖底", 55, -26],
  ["raise", 96, "Sleeve", "高举", 75, -18],
  ["grasp", 30, "Hand", "掌缘", 90, -75],
  ["wide", 119, "Leg", "腿内侧", -90, -20],
].flatMap(([mode, frame, region, label, angle, tilt]) => ["left", "right"].map((side, i) => ({
  label: (i ? "右" : "左") + label, mode, frame: i && mode === "wide" ? 163 : frame,
  region: side + region, angle: i ? -angle : angle, tilt,
})));

// These two additional angles require the optional local motion bank.
export const flexionShots = [90, -90].map((angle, i) => ({
  label: (i ? "右" : "左") + "髋半蹲", mode: "squat", frame: 112,
  region: "hips", angle, tilt: 0, zoom: 2,
}));

// Compare a narrow mark with two similar flanks within the same visible part.
// These are screen-space cues, including deliberate markings, never a verdict.
function distance(data, a, b) {
  return Math.max(Math.abs(data[a] - data[b]), Math.abs(data[a+1] - data[b+1]), Math.abs(data[a+2] - data[b+2]));
}

// For broad steps, prefer lightness changes over a change of motif color.
function isShadeChange(data, a, b) {
  const r = data[a] - data[b], g = data[a+1] - data[b+1], blue = data[a+2] - data[b+2];
  return Math.max(r, g, blue) - Math.min(r, g, blue) <= 24;
}

export function scanSurface(base, parts, focused = false) {
  const { width, height, data } = base;
  const mask = new Uint32Array(parts.data.buffer, parts.data.byteOffset, width * height);
  // Presets aim at a joint. Avoid unrelated trim, hair and limbs near the edges.
  const focus = new Set();
  if (focused) {
    for (let y = .45; y <= .55; y += .01) for (let x = .45; x <= .55; x += .01) {
      focus.add(mask[Math.floor(y*height)*width + Math.floor(x*width)]);
    }
  }
  const bins = new Map();
  for (let y = 3; y < height-3; y++) for (let x = 3; x < width-3; x++) {
    const p = y * width + x, id = mask[p], rgb = p * 4;
    if (focused && (!focus.has(id) || (x/width-.5)**2 + (y/height-.5)**2 > .21**2)) continue;
    if (mask[p-1] !== id || mask[p+1] !== id || mask[p-width] !== id || mask[p+width] !== id) continue;
    let peak = 0;
    for (const step of [1, width, width+1, width-1]) {
      for (const r of [3, 8, 16, 24]) {
        if (x < r || x >= width-r || y < r || y >= height-r) break;
        const d = step * r;
        if (mask[p-d] !== id || mask[p+d] !== id) break;
        const a = rgb - d*4, b = rgb + d*4, spread = distance(data, a, b);
        // A step between two flat colors has no matching far flank. Check
        // that the change is concentrated in the middle, not a smooth ramp.
        if (r === 8 && spread >= 20 && isShadeChange(data, a, b)) {
          const near = step * 4;
          if (mask[p-near] === id && mask[p+near] === id) {
            const noise = Math.max(distance(data, a, rgb-near*4), distance(data, b, rgb+near*4));
            if (noise <= 5 && spread >= 5 * noise) peak = Math.max(peak, spread - 2 * noise);
          }
        }
        if (spread > 14) continue;
        const contrast = Math.min(distance(data, rgb, a), distance(data, rgb, b));
        if (contrast > spread * 1.5) peak = Math.max(peak, contrast - spread);
      }
    }
    if (peak < 10) continue;
    const key = (y >> 5) * width + (x >> 5);
    if (!bins.has(key)) bins.set(key, { x, y, peak, total: 0, count: 0 });
    const bin = bins.get(key);
    bin.total += Math.min(peak, 60);
    bin.count++;
    if (peak > bin.peak) Object.assign(bin, { x, y, peak });
  }
  const candidates = [];
  for (const b of bins.values()) {
    const center = Math.hypot(b.x/width-.5, b.y/height-.5);
    const score = b.total / Math.sqrt(b.count) / (1 + (focused ? 32 : 4) * center ** 2);
    if (score >= 160 && b.count >= 5) candidates.push({ x: b.x, y: b.y, score: Math.round(score) });
  }
  const out = [];
  for (const p of candidates.sort((a,b) => b.score - a.score)) {
    if (out.every(q => Math.hypot(q.x-p.x, q.y-p.y) > 95)) out.push(p);
    if (out.length === 3) break;
  }
  return out;
}
