// SPDX-License-Identifier: Apache-2.0
// Sample triangle edges at shared world heights. Unlike vertex matching, this
// tolerates a newly built lid with a different vertex count or triangulation.
export const profileAngles = [28, 30, 32, 34, 35, 36, 38, 40, 42, 44, 45, 46, 48, 50, 52, 54, 55, 56, 58, 60, 62, 64, 65];
const directions = [-1, 1].flatMap(sign => profileAngles.map(a => {
  const angle = sign * a, rad = angle * Math.PI / 180;
  // Fold the outward direction into each precomputed projection.
  return { angle, cos: sign * Math.cos(rad), sin: sign * Math.sin(rad) };
}));

// Positions in metres relative to the shared framing centre. A camera to
// the right sees the far cheek on the left, so outward is negative screen X.
export function sliceProfiles(parts, bottom, top, samples = 161) {
  const step = (top - bottom) / (samples - 1);
  const profiles = directions.map(() => new Float64Array(samples).fill(-Infinity));
  for (const { positions: p, indices } of parts) {
    const length = indices ? indices.length : p.length / 3;
    for (let i = 0; i + 2 < length; i += 3) {
      for (let edge = 0; edge < 3; edge++) {
        const a = i + edge, b = i + (edge + 1) % 3;
        let u = 3 * (indices ? indices[a] : a), v = 3 * (indices ? indices[b] : b);
        if (p[u+1] > p[v+1]) [u, v] = [v, u];
        const low = p[u+1], high = p[v+1];
        if (!(high > low && high >= bottom && low <= top)) continue;
        const start = Math.max(0, Math.ceil((low - bottom) / step));
        const end = Math.min(samples - 1, Math.floor((high - bottom) / step));
        for (let j = start; j <= end; j++) {
          const t = (bottom + j * step - low) / (high - low);
          const x = p[u] + t * (p[v] - p[u]), z = p[u+2] + t * (p[v+2] - p[u+2]);
          for (let k = 0; k < directions.length; k++) {
            const d = directions[k];
            const outward = z * d.sin - x * d.cos;
            if (outward > profiles[k][j]) profiles[k][j] = outward;
          }
        }
      }
    }
  }
  return profiles;
}

export function compareProfiles(before, after, bottom, top) {
  const scans = directions.map(({ angle }, k) => {
    const a = before[k], b = after[k];
    let valid = 0, peak = null;
    const trace = Array.from(a, (v, j) => {
      if (!Number.isFinite(v) || !Number.isFinite(b[j])) return null;
      valid++;
      const y = bottom + j * (top - bottom) / (a.length - 1);
      const sign = -Math.sign(angle);
      const point = { y, originalX: sign * v, currentX: sign * b[j], deltaMm: (b[j] - v) * 1000 };
      if (!peak || Math.abs(point.deltaMm) > Math.abs(peak.deltaMm)) peak = point;
      return point;
    });
    // A few intersecting slices on a small accessory are not a cheek profile.
    return { angle, valid, peak: valid >= a.length * .6 ? peak : null, trace };
  });
  const best = scans.filter(s => s.peak).sort((a, b) => Math.abs(b.peak.deltaMm) - Math.abs(a.peak.deltaMm))[0];
  return { scans, peakAngle: best?.angle ?? null };
}

export function signedMm(v) {
  return (v >= .005 ? "+" : "") + v.toFixed(2) + " mm";
}

// Convert the pointer's normalized vertical position to the nearest slice.
// Keep missing samples distinct from a measured zero.
export function profileReading(record, cell) {
  const { band: [bottom, top], trace, crop, span, width, height, center, peak } = record;
  const y = cell && crop.y + cell.y * span * height / (2 * width * crop.zoom);
  const point = cell ? trace[Math.round((y - bottom) * (trace.length - 1) / (top - bottom))] : peak;
  if (!point) return "此高度没有共同采样";
  const mm = ((center[1] + point.y) * 1000).toFixed(1);
  return (cell ? "指向" : "峰值") + " · 高 " + mm + " mm · " + signedMm(point.deltaMm);
}
