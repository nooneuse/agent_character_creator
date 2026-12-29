// SPDX-License-Identifier: Apache-2.0
// Only run on explicitly selected posed primitives and sampled frames.
// A strict segment/triangle crossing excludes a shared seam or coplanar touch.
function edge(p, q, [a,b,c]) {
  const x = b[0]-a[0], y = b[1]-a[1], z = b[2]-a[2];
  const X = c[0]-a[0], Y = c[1]-a[1], Z = c[2]-a[2];
  const nx = y*Z-z*Y, ny = z*X-x*Z, nz = x*Y-y*X;
  const d = nx*(p[0]-a[0])+ny*(p[1]-a[1])+nz*(p[2]-a[2]);
  const e = nx*(q[0]-a[0])+ny*(q[1]-a[1])+nz*(q[2]-a[2]);
  const norm = nx*nx+ny*ny+nz*nz;
  if (!norm || d*e >= 0 || Math.min(d*d,e*e) <= norm*1e-16) return;
  const t = d/(d-e);
  const hit = p.map((v,i) => v+(q[i]-v)*t);
  const u = hit[0]-a[0], v = hit[1]-a[1], w = hit[2]-a[2];
  const s = (v*Z-w*Y)*nx+(w*X-u*Z)*ny+(u*Y-v*X)*nz;
  const r = (y*w-z*v)*nx+(z*u-x*w)*ny+(x*v-y*u)*nz;
  if (s > 0 && r > 0 && s+r < norm) return hit;
}

function bounds(items) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const item of items) for (let i=0; i<3; i++) {
    lo[i] = Math.min(lo[i], item.lo[i]);
    hi[i] = Math.max(hi[i], item.hi[i]);
  }
  return { lo, hi };
}

function overlaps(a,b,pad=0) {
  for (let i=0; i<3; i++) if (a.hi[i]+pad < b.lo[i] || a.lo[i] > b.hi[i]+pad) return false;
  return true;
}

function faces({ points, indices }) {
  const result = [];
  for (let i=0; i<indices.length; i+=3) {
    const tri = [points[indices[i]], points[indices[i+1]], points[indices[i+2]]];
    const [a,b,c] = tri;
    const x = b[0]-a[0], y = b[1]-a[1], z = b[2]-a[2];
    const u = c[0]-a[0], v = c[1]-a[1], w = c[2]-a[2];
    if ((y*w-z*v)**2+(z*u-x*w)**2+(x*v-y*u)**2 < 1e-28) continue;
    const lo = [], hi = [];
    for (let k=0; k<3; k++) {
      lo.push(Math.min(tri[0][k],tri[1][k],tri[2][k]));
      hi.push(Math.max(tri[0][k],tri[1][k],tri[2][k]));
    }
    result.push({ tri, lo, hi, index:i/3 });
  }
  return result;
}

// Split the larger set lazily. Keep the original side and face identities
// even when the two subtrees are visited in the opposite order.
export function visitPairs(left, right, pad, callback) {
  // Bound pathological inputs (e.g. many coincident triangles).
  let candidates = 0;
  function visit(a,b) {
    if (!overlaps(a,b,pad)) return;
    if (a.items.length < b.items.length) return visit(b,a);
    if (a.items.length > 12) {
      if (!a.children) {
        const widths = a.hi.map((x,i) => x-a.lo[i]);
        const k = widths.indexOf(Math.max(...widths));
        a.items.sort((p,q) => (p.lo[k]+p.hi[k])-(q.lo[k]+q.hi[k]));
        const mid = a.items.length >> 1;
        a.children = [a.items.slice(0,mid), a.items.slice(mid)].map(items => ({ items, side:a.side, ...bounds(items) }));
      }
      for (const child of a.children) visit(child,b);
      return;
    }
    for (const p of a.items) for (const q of b.items) {
      if (!overlaps(p,q,pad)) continue;
      if (++candidates > 1000000) throw Error("重叠候选过多");
      callback(a.side===0?p:q, a.side===0?q:p);
    }
  }
  const prepare=(mesh,side)=>{
    const items=faces(mesh);
    return {items,side,...bounds(items)};
  };
  const a=prepare(left,0), b=prepare(right,1);
  if (!a.items.length || !b.items.length) return false;
  visit(a,b);
  return true;
}

export function crossing(p,q) {
  for(let i=0; i<3; i++) {
    const hit=edge(p[i],p[(i+1)%3],q) || edge(q[i],q[(i+1)%3],p);
    if(hit) return hit;
  }
}

// Count intersecting triangle pairs once each, and retain a point for inspection.
export function intersections(left, right) {
  const result = { pairs: 0, point: null };
  if (overlaps(left,right)) visitPairs(left,right,0,(p,q)=>{
    const hit=crossing(p.tri,q.tri);
    if(hit) {
      result.pairs++;
      result.point ??= hit;
    }
  });
  return result;
}

// Stream deformed vertices to the crossing test or a flat raster buffer.
// The temporary vector belongs to the iterator.
export function worldVertices(mesh, visit) {
  const p = mesh.position.clone();
  for (let i=0; i<mesh.geometry.attributes.position.count; i++) {
    mesh.getVertexPosition(i,p).applyMatrix4(mesh.matrixWorld);
    if (!Number.isFinite(p.x) || !Number.isFinite(p.y) || !Number.isFinite(p.z)) throw Error("网格坐标无效");
    visit(p,i);
  }
}

export function posed(mesh) {
  const { index } = mesh.geometry;
  const points = [];
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  let lowest;
  worldVertices(mesh, p => {
    const v = p.toArray();
    if (v[1] < lo[1]) lowest = v;
    for (let k=0; k<3; k++) {
      lo[k] = Math.min(lo[k],v[k]);
      hi[k] = Math.max(hi[k],v[k]);
    }
    points.push(v);
  });
  const indices = index?.array ?? points.map((_,i) => i);
  if (!lowest || !indices.length || indices.length%3) throw Error("没有可用三角面");
  return { points, indices, lo, hi, lowest };
}
