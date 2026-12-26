// SPDX-License-Identifier: Apache-2.0
// Axis-aligned cuts of the evaluated world-space triangles, in glTF metres.
// Horizontal: front at the top. Vertical: up at the top.
import {requireValue as check} from "../web/part_glb.mjs";

const layouts={
  x:[2,1,"+Z","+Y"],
  y:[0,2,"+X","+Z"],
  z:[0,1,"+X","+Y"]
};

export function section(parts,groups,focus,[axis,at],draw) {
  check(["x","y","z"].includes(axis) && Number.isFinite(at),"截面需要轴 x、y 或 z 和平面坐标。");
  const [u,v,right,up]=layouts[axis], w="xyz".indexOf(axis);
  const span=focus[3], half=span/2, epsilon=span*1e-8;
  const counts=[], owners=new Map();
  groups.forEach((ids,i)=>ids.forEach(id=>owners.set(id,i)));
  let segments=0;
  for (const {id,points,idx} of parts) {
    if (!owners.has(id)) continue;
    const row={id,segments:0,coplanar:0,clipped:0};
    counts.push(row);
    const index=k=>3*(idx?idx[k]:k);
    const distance=i=>Math.abs(points[i+w]-at)<=epsilon?0:points[i+w]-at;
    const project=i=>[points[i+u]-focus[u],points[i+v]-focus[v]];
    for (let k=0;k<(idx?.length??points.length/3);k+=3) {
      const a=index(k),b=index(k+1),c=index(k+2);
      const x=distance(a),y=distance(b),z=distance(c);
      if (x===0 && y===0 && z===0) { row.coplanar++; continue; }
      if (Math.min(x,y,z)>0 || Math.max(x,y,z)<0) continue;
      const hits=[];
      function edge(i,j,d,e) {
        if (d===0) hits.push(project(i));
        else if (d*e<0) {
          const p=project(i), q=project(j);
          hits.push(p.map((n,h)=>n+(q[h]-n)*d/(d-e)));
        }
      }
      edge(a,b,x,y); edge(b,c,y,z); edge(c,a,z,x);
      if (hits.length!==2) continue; // A single tangent vertex has no span.
      const [p,q]=hits;
      // Clip the segment, not its bounding box, to the local square.
      let start=0,end=1;
      for (let h=0;h<2;h++) {
        const d=q[h]-p[h];
        if (!d) {
          if (Math.abs(p[h])>half) end=-1;
        } else {
          const left=(-half-p[h])/d, right=(half-p[h])/d;
          start=Math.max(start,Math.min(left,right));
          end=Math.min(end,Math.max(left,right));
        }
      }
      if (end<=start) continue;
      const point=t=>p.map((n,h)=>n+t*(q[h]-n));
      const first=point(start),last=point(end);
      if (Math.hypot(first[0]-last[0],first[1]-last[1])<epsilon) continue;
      if (start>0 || end<1) row.clipped++;
      check(++segments<=200000,"截面过密，请缩小范围或减少选件。");
      row.segments++;
      draw?.(first,last,owners.get(id));
    }
  }
  return {axis,at,right,up,center:[focus[u],focus[v]],span,segments,counts};
}
