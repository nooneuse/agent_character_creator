// SPDX-License-Identifier: Apache-2.0
// Screen-space estimates, independent of mesh names and face topology. Work in
// render pixels. Pair columns before taking medians so a covered tip on one
// frame cannot be compared with a thick wing on another.
const median = values => {
  const sorted = [...values].sort((a, b) => a - b), i = sorted.length >> 1;
  return (sorted[i] + sorted[(sorted.length - 1) >> 1]) / 2;
};

function column(image, x) {
  const result = new Float32Array(image.height);
  for (let y = 0; y < image.height; y++) {
    const i = (y * image.width + x) * 4, p = image.data;
    result[y] = (p[i] * 2 + p[i + 1] * 7 + p[i + 2]) / 10;
  }
  return result;
}

// Find an upper dark stroke which gives way to lighter skin as the lid travels
// down. Use the same local cutoff for all frames. Reject merged iris/liner,
// low contrast, near-single-pixel lines and ambiguous motion.
function track(profiles) {
  const [open, , blink] = profiles, h = open.length;
  // Locate a broad change first, so a single dark crease above the
  // lash doesn't win just because its darkest pixel is slightly darker.
  const radius = Math.max(1, Math.round(h * .009));
  let start = 0, peak = 0;
  for (let i = Math.floor(.17*h); i < .65*h; i++) {
    let score = 0;
    for (let j = i - radius; j <= i + radius; j++) score += blink[j] - open[j];
    if (score > peak) { peak = score; start = i; }
  }
  let contrast = 0;
  const center = start;
  for (let j = center - radius; j <= center + radius; j++) {
    const d = blink[j] - open[j];
    if (d > contrast) { contrast = d; start = j; }
  }
  if (contrast < 48) return null;
  const cut = open[start] + contrast * .24;
  function stroke(line, from, to) {
    let a = Math.max(1, Math.round(from));
    while (a < to && line[a] >= cut) a++;
    if (a >= to) return null;
    while (a && line[a-1] < cut) a--;
    let b = a;
    while (b < h && line[b] < cut) b++;
    if (!a || b === h || b - a < 3 || b - a > .14*h) return null;
    // Linear subpixel crossings of the local cutoff.
    const top = a - (cut - line[a]) / (line[a-1] - line[a]);
    const bottom = b - (line[b] - cut) / (line[b] - line[b-1]);
    return { y: (top + bottom) / 2, height: bottom - top };
  }
  // If a thin crease sits just above a much wider stroke, follow the
  // wider one. Limit the search to avoid jumping across an open eye.
  function endpoint(line, from, to) {
    const p = stroke(line, from, to);
    if (!p) return null;
    const next = stroke(line, Math.ceil(p.y + p.height / 2), Math.min(to, p.y + .06*h));
    return next && next.height > 2 * p.height ? next : p;
  }
  const first = stroke(open, start, start + 1);
  if (!first) return null;
  const last = endpoint(blink, first.y + .045*h, .85*h);
  if (!last || last.y - first.y < .07*h || last.y - first.y > .46*h) return null;
  const points = [first];
  for (let i = 1; i < profiles.length; i += 2) {
    const end = i === 1 ? last : endpoint(profiles[i+1], first.y - .025*h, last.y + .08*h);
    if (!end) return null;
    // Prefer the stroke at the interpolated center over a parallel crease.
    // A binary expression can also jump directly to an endpoint.
    const mid = (first.y + end.y) / 2;
    const lo = Math.min(first.y, end.y), hi = Math.max(first.y, end.y);
    const half = stroke(profiles[i], mid, mid + 1) || stroke(profiles[i], lo - .025*h, hi + .04*h);
    if (!half || half.y < lo - .04*h || half.y > hi + .04*h) return null;
    points.push(half, end);
  }
  return points;
}

function estimate(images, side) {
  const { width, height } = images[0], traces = [];
  const count = 45;
  for (let i = 0; i < count; i++) {
    const x = Math.floor(width * (.5 + side * (.12 + .17 * i/(count - 1))));
    const points = track(images.map(image => column(image, x)));
    if (points) traces.push({ x, points });
  }
  const unavailable = () => ({ samples: [], widths: null, reason: "连续采样不足，请检查遮挡、对比度与开合" });
  if (traces.length < count / 3) return unavailable();
  // A strand, pupil or brow tends to break the local trajectory. Estimate
  // the tangent from nearby columns and project vertical widths onto its normal.
  const fittedColumns = [];
  for (const { x, points } of traces) {
    const near = traces.filter(t => Math.abs(t.x - x) < width * .016 && t.x !== x);
    if (near.length < 3) continue;
    const fitted = points.map(({ y, height: length }, i) => {
      const slope = median(near.map(t => (t.points[i].y - y) / (t.x - x)));
      const residual = median(near.map(t => Math.abs(t.points[i].y - y - slope * (t.x - x))));
      if (Math.abs(slope) > 1 || residual > height * .01) return null;
      return { y, slope, width: length / Math.hypot(1, slope) };
    });
    if (fitted.every(Boolean)) fittedColumns.push({ x, points: fitted });
  }
  if (fittedColumns.length < count / 3) return unavailable();
  // Exclude isolated hairline creases or merged patches relative to the
  // same frame only. A design change across frames must remain measurable.
  const typical = images.map((_, i) => median(fittedColumns.map(s => s.points[i].width)));
  const samples = fittedColumns.filter(s => s.points.every((p, i) =>
    p.width > typical[i] * .28 && p.width < typical[i] * 2.5));
  if (samples.length < count / 3 || Math.abs(samples.at(-1).x - samples[0].x) < width * .07) return unavailable();
  const widths = images.map((_, i) => median(samples.map(s => s.points[i].width)));
  return { samples, widths };
}

// Input order is rest, half blink, blink, half happy, happy. Screen sides.
// A cue asks for review only. There is no ratio-based pass/fail decision.
export function measureLashes(images) {
  const side = sign => {
    const all = estimate(images, sign);
    if (all.widths || images.length === 3) return all;
    // A missing or obscured smile should not suppress a usable blink.
    const blink = estimate(images.slice(0, 3), sign);
    if (blink.widths) blink.reason = "开心时采样不足";
    return blink;
  };
  return { left: side(-1), right: side(1) };
}

// Use local minima above the measured ink, not the much higher socket
// line. Require a supported valley with lighter pixels on both sides.
// This is a visual lead only: a lash or a lock of hair can also cast a line.
function foldCandidate(profile, p) {
  const top = p.y - p.width * Math.hypot(1, p.slope) / 2;
  const radius = Math.round(profile.length * .011);
  let best = null;
  for (let y = Math.max(radius, Math.ceil(top - profile.length * .075)); y <= top - radius; y++) {
    const value = profile[y];
    if (value > profile[y-1] || value >= profile[y+1]) continue;
    const contrast = Math.min(profile[y-radius], profile[y+radius]) - value;
    if (contrast >= 7 && (!best || contrast > best.contrast)) best = { y, contrast, gap: top - y };
  }
  return best;
}

function foldTrace(samples, image, index) {
  const found = samples.map(({ x, points }) => {
    const p = foldCandidate(column(image, x), points[index]);
    return p && { x, ...p };
  }).filter(Boolean);
  return found.filter(p => found.filter(q => Math.abs(p.x - q.x) <= image.width * .013 &&
    Math.abs(p.gap - q.gap) <= image.height * .009).length >= 4);
}

// Both sides are already ordered from nose to temple. Use the same
// columns for each pose and never extrapolate to hidden anatomical tips.
export function lashCourse(eye, images, span) {
  if (!eye?.widths) return null;
  const { samples } = eye, { width } = images[0], mm = span * 1000 / width;
  const bands = [.14, .205, .27].map(center =>
    samples.filter(s => Math.abs(Math.abs(s.x / width - .5) - center) < .02));
  function pose(index) {
    if (index >= eye.widths.length) return null;
    const points = samples.map(s => ({ x: s.x, y: s.points[index].y }));
    const [inner, middle, outer] = bands.map(b => b.length < 3 ? null : ({
      x: median(b.map(s => s.x)), y: median(b.map(s => s.points[index].y)),
    }));
    const fold = foldTrace(samples, images[index], index);
    const chord = inner && outer && middle ?
      inner.y + (outer.y - inner.y) * (middle.x - inner.x) / (outer.x - inner.x) : null;
    return {
      points, inner, middle, outer, fold,
      foldGapMm: fold.length >= 8 ? median(fold.map(p => p.gap)) * mm : null,
      archMm: chord == null ? null : (chord - middle.y) * mm,
      outerRiseMm: inner && outer ? (inner.y - outer.y) * mm : null,
    };
  }
  const blink = pose(2), happy = pose(4);
  const happyRiseMm = happy ? median(samples.map(s => s.points[2].y - s.points[4].y)) * mm : null;
  return { blink, happy, happyRiseMm };
}
