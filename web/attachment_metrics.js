// SPDX-License-Identifier: Apache-2.0
const minus = (a, b) => a.map((v, i) => v - b[i]);
const dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
const cross = ([x, y, z], [u, v, w]) => [y*w - z*v, z*u - x*w, x*v - y*u];
const length = v => Math.hypot(...v);

// Use the same triangle throughout. A common rigid transform cancels, while
// sliding tangentially around the reference at constant distance remains visible.
export function localOffset(a, b, origin, c, d) {
  const edge = minus(c, origin), other = minus(d, origin);
  const normal = cross(edge, other);
  const size = length(edge), area = length(normal);
  if (size < 1e-9 || area <= Math.max(1e-14, size * length(other) * 1e-6)) return null;
  const x = edge.map(v => v / size), z = normal.map(v => v / area);
  const offset = minus(a, b);
  return [x, cross(z, x), z].map(axis => dot(offset, axis));
}

export function measureTrack(samples, baseline) {
  let peakFrame = null, peakMm = null, gapFrame = null, maxGapMm = null;
  const frames = samples.map(({ a, b, offset }, frame) => {
    const gapMm = length(minus(a, b)) * 1000;
    if (maxGapMm === null || gapMm > maxGapMm) { maxGapMm = gapMm; gapFrame = frame; }
    const driftMm = baseline && offset ? length(minus(offset, baseline)) * 1000 : null;
    if (driftMm !== null && (peakMm === null || driftMm > peakMm)) {
      peakFrame = frame;
      peakMm = driftMm;
    }
    return { gapMm, driftMm };
  });
  return { frames, peakFrame, peakMm, gapFrame, maxGapMm };
}
