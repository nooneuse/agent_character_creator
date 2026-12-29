// SPDX-License-Identifier: Apache-2.0
// Static glTF, column-major matrices. Both inspection paths use the same depth
// and primitive IDs. No texture fetches, GPU readback or device-pixel scaling.
import {parse, read, at, requireValue as check} from "./part_glb.mjs";
import {transform, palette} from "./part_mesh.mjs";
import {framing} from "./comparison_core.js";

export const size = 1201;
const identity = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1];

function local({translation, rotation, scale, matrix}) {
  const pose = transform({translation, rotation, scale, matrix});
  if (pose.matrix) return matrix;
  const [x,y,z,w] = rotation ?? [0,0,0,1];
  const [a,b,c] = scale ?? [1,1,1];
  return [
    a*(1-2*(y*y+z*z)), a*2*(x*y+w*z), a*2*(x*z-w*y), 0,
    b*2*(x*y-w*z), b*(1-2*(x*x+z*z)), b*2*(y*z+w*x), 0,
    c*2*(x*z+w*y), c*2*(y*z-w*x), c*(1-2*(x*x+y*y)), 0,
    ...(translation ?? [0,0,0]), 1
  ];
}
function multiply(a,b) {
  return identity.map((_,i) => {
    const r=i%4, c=i-r;
    return a[r]*b[c]+a[r+4]*b[c+1]+a[r+8]*b[c+2]+a[r+12]*b[c+3];
  });
}

export function loadModel(bytes) {
  const src = parse(bytes), {doc} = src;
  const parts = [], cache = new Map(), warnings = new Set();
  const min = [Infinity,Infinity,Infinity], max = min.map(x=>-x);
  function world(i) {
    if (!cache.has(i)) {
      const chain = src.path(i);
      check(src.roots.has(chain.at(-1)), "蒙皮关节不在当前场景。");
      cache.set(i,chain.reverse().reduce((m,j)=>multiply(m,local(doc.nodes[j])),identity));
    }
    return cache.get(i);
  }
  let vertices = 0, triangles = 0;
  for (const [i,node] of doc.nodes.entries()) {
    if (node.mesh == null || !src.roots.has(src.path(i).at(-1))) continue;
    check(!node.extensions?.EXT_mesh_gpu_instancing, "请先展开实例。");
    const mesh = at(doc.meshes,node.mesh,"网格"), matrix = world(i);
    const binding = palette(src,node);
    let bones;
    if (binding) {
      const {joints,inverseBindMatrices} = binding.skin;
      const inv = inverseBindMatrices == null ? null : read(src,inverseBindMatrices,"MAT4",[5126]);
      check(!inv || inv.length===16*joints.length,"逆绑定矩阵数量不符。");
      bones = joints.map((j,k)=>multiply(world(j),inv?.subarray(16*k,16*k+16) ?? identity));
    }
    for (const [j,p] of mesh.primitives.entries()) {
      const a=p.attributes;
      check((p.mode??4)===4 && !p.extensions?.KHR_draco_mesh_compression && a.JOINTS_1==null,
        "仅支持未压缩三角网格，每点最多四个骨骼权重。");
      const pos=read(src,a.POSITION,"VEC3",[5126]);
      const idx=p.indices==null ? null : read(src,p.indices,"SCALAR",[5121,5123,5125]);
      const count=idx?.length ?? pos.length/3;
      vertices+=pos.length/3;
      triangles+=count/3;
      check(vertices<=5e6 && triangles<=5e6 && parts.length<10000,"请先拆分大型模型。");
      check(count%3===0 && (!idx || idx.every(k=>k<pos.length/3)),"三角面索引无效。");
      const mat = p.material == null ? null : at(doc.materials,p.material,"材质");
      if (mat?.alphaMode && mat.alphaMode!=="OPAQUE") warnings.add("透明材质按不透明几何测量。");
      const points = Float64Array.from(pos);
      for (const [t,w] of (node.weights ?? mesh.weights ?? []).entries()) {
        if (!w) continue;
        const target = at(p.targets,t,"形态键");
        if (target.POSITION==null) continue;
        const delta = read(src,target.POSITION,"VEC3",[5126]);
        check(delta.length===pos.length,"形态键长度不符。");
        for (let k=0;k<pos.length;k++) points[k]+=delta[k]*w;
      }
      const slots=bones && read(src,a.JOINTS_0,"VEC4",[5121,5123]);
      const weights=bones && read(src,a.WEIGHTS_0,"VEC4",[5121,5123,5126]);
      check(!bones || slots.length===pos.length/3*4,"权重数量不符。");
      for (let k=0;k<points.length;k+=3) {
        const x=points[k], y=points[k+1], z=points[k+2];
        for (let r=0;r<3;r++) {
          const apply=m=>m[r]*x+m[r+4]*y+m[r+8]*z+m[r+12];
          let v=0;
          if (bones) {
            let sum=0;
            for (let h=k/3*4;h<k/3*4+4;h++) if (weights[h]) {
              v+=weights[h]*apply(bones[slots[h]]);
              sum+=weights[h];
            }
            v/=sum;
          } else v=apply(matrix);
          check(Number.isFinite(v),"模型含无效坐标。");
          points[k+r]=v;
          min[r]=Math.min(min[r],v);
          max[r]=Math.max(max[r],v);
        }
      }
      parts.push({id:i+"/"+j, nodeName:node.name || mesh.name, name:[node.name || mesh.name || "网格",mat?.name].filter(Boolean).join(" · "), points, idx});
    }
  }
  return {parts, cameras:framing(min,max), warnings:[...warnings]};
}

export function axes([,,,,,yaw,pitch]) {
  const a=yaw*Math.PI/180, b=pitch*Math.PI/180;
  const s=Math.sin(a), c=Math.cos(a), u=Math.sin(b), v=Math.cos(b);
  return [[c,0,-s],[u*s,-v,u*c],[v*s,u,v*c]]; // right, down, toward camera
}

export function raster(model, camera, hidden, n=size, faces=null, depth=new Float64Array(n*n), clip=null, collect=null) {
  const ids=new Uint16Array(n*n), shade=new Uint8Array(n*n);
  depth.fill(-Infinity);
  const [,cx,cy,cz,span]=camera, scale=n/span, mid=(n-1)/2;
  const basis=axes(camera), skip=new Set(hidden);
  let work=0;
  model.parts.forEach(({points,idx,id,winding=0},part)=>{
    if (skip.has(id)) return;
    const screen=new Float64Array(points.length);
    for (let k=0;k<points.length;k+=3) {
      const x=points[k]-cx,y=points[k+1]-cy,z=points[k+2]-cz;
      for (let r=0;r<3;r++) {
        const [a,b,c]=basis[r];
        screen[k+r]=(r===2 ? 0 : mid)+scale*(a*x+b*y+c*z);
      }
    }
    const vertex=k=>3*(idx ? idx[k] : k);
    for (let k=0;k<(idx?.length ?? points.length/3);k+=3) {
      const i=vertex(k),j=vertex(k+1),l=vertex(k+2);
      const x=screen[i], y=screen[i+1], z=screen[i+2];
      const ax=screen[j]-x, ay=screen[j+1]-y, az=screen[j+2]-z;
      const bx=screen[l]-x, by=screen[l+1]-y, bz=screen[l+2]-z;
      const nx=ay*bz-az*by, ny=az*bx-ax*bz, area=ax*by-ay*bx;
      // Screen Y points down. Static inspection keeps its two-sided default.
      if (Math.abs(area)<1e-12 || winding*area>0) continue;
      // Keep edges on integer pixel centres despite projection roundoff.
      const x0=Math.max(0,Math.ceil(x+Math.min(0,ax,bx)-1e-9)), x1=Math.min(n-1,Math.floor(x+Math.max(0,ax,bx)+1e-9));
      const y0=Math.max(0,Math.ceil(y+Math.min(0,ay,by)-1e-9)), y1=Math.min(n-1,Math.floor(y+Math.max(0,ay,by)+1e-9));
      // A subpixel triangle may cover a tracked edge but no pixel centres.
      if(collect) collect(part,k/3,screen,x0-1,x1+1,y0-1,y1+1);
      if (x1<x0 || y1<y0) continue;
      work+=(x1-x0+1)*(y1-y0+1);
      check(work<3e8,"重叠面过多，请缩小倍率或隐藏无关部件。");
      const light=Math.sign(area)*(.8*area-.3*nx-.5*ny)/Math.hypot(nx,ny,area);
      const value=160+85*light;
      for (let py=y0;py<=y1;py++) for (let px=x0;px<=x1;px++) {
        const u=((px-x)*by-(py-y)*bx)/area, v=((py-y)*ax-(px-x)*ay)/area;
        if (u < -1e-9 || v < -1e-9 || u+v>1+1e-9) continue;
        const d=z+u*az+v*bz, offset=py*n+px;
        if (clip && (d<clip[0] || d>clip[1])) continue;
        if (d>depth[offset]) {
          depth[offset]=d;
          ids[offset]=part+1;
          if (faces) faces[offset]=k/3;
          shade[offset]=value;
        }
      }
    }
  });
  return {ids,shade};
}
