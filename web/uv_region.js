// SPDX-License-Identifier: Apache-2.0
import { tileRanges } from "./uv_lookup.js";

// Sample the same image space as point lookup. Bits: 1 selected, 2 outside
// selection or repeated coverage. Thus 3 means a shared selected sample.
export function coverage([w,h]) {
  const scale = Math.min(1, 2048 / Math.max(w,h));
  const width = Math.max(1, Math.round(w*scale)), height = Math.max(1, Math.round(h*scale));
  return { width, height, remaining: 40_000_000, mask: new Uint8Array(width*height) };
}

// Half-open spans assign a shared edge to exactly one of two adjacent faces.
function raster(grid, corners, selected) {
  const { mask, width, height } = grid;
  const [a,b,c] = corners.sort((p,q) => p[1]-q[1]);
  const row = v => Math.max(0,Math.ceil(v[1]-.5));
  const end = Math.min(height,row(c));
  const xAt = (p,q,y) => p[0]+(q[0]-p[0])*(y+.5-p[1])/(q[1]-p[1]);
  for (let y=row(a); y<end; y++) {
    const u = xAt(a,c,y), v = y+.5 < b[1] ? xAt(a,b,y) : xAt(b,c,y);
    const first = Math.max(0, Math.ceil(Math.min(u,v)-.5));
    const last = Math.min(width, Math.ceil(Math.max(u,v)-.5));
    // Bound work for heavily tiled or repeatedly stacked geometry.
    grid.remaining -= 1 + Math.max(0,last-first);
    if (grid.remaining < 0) throw new RangeError("UV 平铺或重叠过多，无法估算覆盖。");
    for (let p=y*width+first; p<y*width+last; p++) {
      if (selected) mask[p] = mask[p] ? 3 : 1;
      else mask[p] |= 2;
    }
  }
}

export function coverFace(grid, triangle, modes, selected) {
  const ranges = tileRanges(triangle,modes);
  if (!ranges) return false;
  const [a,b,c] = triangle;
  if (!triangle.every(v => v.every(Number.isFinite)) ||
      Math.abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])) < 1e-16) return false;
  const local = (x,k,i) => modes[i] === "mirror" && k%2 ? 1-(x-k) : x-k;
  for (let u=ranges[0][0]; u<=ranges[0][1]; u++) {
    for (let v=ranges[1][0]; v<=ranges[1][1]; v++) {
      raster(grid, triangle.map(([x,y]) => [local(x,u,0)*grid.width, local(y,v,1)*grid.height]), selected);
    }
  }
  return true;
}

export function summarize({mask,width,height}) {
  let used = 0, shared = 0;
  let left = width, top = height, right = 0, bottom = 0;
  for (let i=0; i<mask.length; i++) {
    const m = mask[i];
    if (!(m & 1)) continue;
    used++;
    const x = i%width, y = Math.floor(i/width);
    left = Math.min(left,x);
    top = Math.min(top,y);
    right = Math.max(right,x+1);
    bottom = Math.max(bottom,y+1);
    if (m === 3) shared++;
  }
  const bounds = used ? [left/width, top/height, right/width, bottom/height] : null;
  return { used, shared, bounds };
}

function contrast(data, i, j) {
  return Math.max(Math.abs(data[i]-data[j]), Math.abs(data[i+1]-data[j+1]), Math.abs(data[i+2]-data[j+2]));
}

// Keep both samples and their flanks inside one covered strip. Unpainted
// margins, transparent pixels and overlapping islands are not evidence.
export function scanRegion({ width, height, mask }, data) {
  const bins = new Map();
  const valid = i => mask[i] === 1 && data[i*4+3] >= 240;
  const block = Math.max(8, Math.round(Math.max(width,height)/40));
  for (let y=3; y<height-3; y++) for (let x=3; x<width-3; x++) {
    const p = y*width+x;
    if (!valid(p) || !valid(p-1) || !valid(p+1) || !valid(p-width) || !valid(p+width)) continue;
    let best = 0, other;
    for (const step of [1,width]) {
      let last = 0;
      for (const r of [3,8,18]) {
        if (x<r || x+r>=width || y<r || y+r>=height) break;
        let ok = true;
        for (let i=last+1; i<=r; i++) {
          if (!valid(p-step*i) || !valid(p+step*i)) { ok = false; break; }
        }
        if (!ok) break;
        last = r;
        const a = p-step*r, b = p+step*r, mid = step*Math.ceil(r/2);
        const delta = contrast(data,4*a,4*b);
        const band = Math.min(contrast(data,4*a,4*p), contrast(data,4*b,4*p)) - delta;
        // Extrapolate flank variation across the full span to discount linear ramps.
        const edge = delta - (2*r/Math.floor(r/2))*Math.max(contrast(data,4*a,4*(p-mid)),contrast(data,4*b,4*(p+mid)));
        if (band > best) { best = band; other = a; }
        if (edge > best) { best = edge; other = contrast(data,4*p,4*a) > contrast(data,4*p,4*b) ? a : b; }
      }
    }
    if (best < 16) continue;
    const key = Math.floor(y/block)*width + Math.floor(x/block);
    if (!bins.has(key)) bins.set(key,{ count:0, total:0, peak:0 });
    const bin = bins.get(key);
    bin.count++;
    bin.total += Math.min(70,best);
    if (best>bin.peak) Object.assign(bin,{ x,y,other,peak:best });
  }
  const candidates = [];
  for (const b of bins.values()) {
    const score = Math.round(b.total / Math.sqrt(b.count));
    if (b.count >= 6 && score >= 100) candidates.push({ ...b,score });
  }
  const results = [];
  const rgb = p => Array.from(data.subarray(4*p,4*p+3));
  const close = (a,b) => a.every((v,i) => Math.abs(v-b[i]) < 28);
  for (const {x,y,other,score} of candidates.sort((a,b) => b.score-a.score)) {
    // A stripe may cross many bins. Suppress similar pairs over a wider radius.
    const center = rgb(y*width+x), nearby = rgb(other);
    if (results.some(r => {
      const similar = (close(r.rgb,center) && close(r.nearby,nearby)) ||
        (close(r.rgb,nearby) && close(r.nearby,center));
      return Math.hypot(r.x-x,r.y-y) < block*(similar ? 6 : 2);
    })) continue;
    results.push({ x,y, score, rgb:center, nearby,
      point:[(x+.5)/width,(y+.5)/height] });
    if (results.length === 8) break;
  }
  return results;
}
