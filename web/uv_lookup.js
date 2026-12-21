// SPDX-License-Identifier: Apache-2.0
// Work in the image's upper-left convention. Keep UVs unwrapped through
// interpolation so faces crossing a repeat boundary don't span the atlas.
const EPS = 1e-8;

export function barycentric([x, y], [[ax, ay], [bx, by], [cx, cy]]) {
  const det = (bx-ax)*(cy-ay) - (by-ay)*(cx-ax);
  if (!Number.isFinite(det) || Math.abs(det) < 1e-16) return null;
  const b = ((x-ax)*(cy-ay) - (y-ay)*(cx-ax)) / det;
  const c = ((y-ay)*(bx-ax) - (x-ax)*(by-ay)) / det;
  const a = 1-b-c;
  return Math.min(a,b,c) >= -EPS ? [a,b,c] : null;
}

export function interpolate(uv, weights) {
  return [0,1].map(i => uv.reduce((s, v, j) => s + v[i]*weights[j], 0));
}

function wrap(x, mode) {
  if (mode === "clamp") return Math.max(0, Math.min(1, x));
  const tile = Math.floor(x), f = x - tile;
  return mode === "mirror" && tile % 2 ? 1-f : f;
}

export function imagePoint(uv, modes) {
  return uv.map((v,i) => wrap(v, modes[i]));
}

export function pixelAt(point, size) {
  return point.map((v,i) => Math.max(0, Math.min(size[i]-1, Math.floor(v*size[i]))));
}

// Enumerate all copies of the clicked position inside the triangle's bounds.
// An extreme tiled mesh must not lock up the viewer.
export function tileRanges(triangle, modes) {
  const ranges = modes.map((mode,i) => {
    const [a,b,c] = triangle.map(v => v[i]);
    return mode === "clamp" ? [0,0] : [Math.floor(Math.min(a,b,c)), Math.floor(Math.max(a,b,c))];
  });
  const count = ranges.reduce((n,[a,b]) => n*(b-a+1), 1);
  if (!Number.isSafeInteger(count) || count > 256 ||
      ranges.some(r => !r.every(Number.isSafeInteger))) return null;
  return ranges;
}

export function reverseFace(point, triangle, modes) {
  const ranges = tileRanges(triangle, modes);
  if (!ranges) return null;
  const hits = [];
  const copy = (i, k) => k + (modes[i] === "mirror" && k % 2 ? 1-point[i] : point[i]);
  for (let u=ranges[0][0]; u<=ranges[0][1]; u++) {
    for (let v=ranges[1][0]; v<=ranges[1][1]; v++) {
      const p = [copy(0,u), copy(1,v)];
      const weights = barycentric(p, triangle);
      if (weights && !hits.some(h => h.point[0] === p[0] && h.point[1] === p[1])) {
        hits.push({ point: p, weights });
      }
    }
  }
  return hits;
}
