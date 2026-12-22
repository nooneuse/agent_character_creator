// SPDX-License-Identifier: Apache-2.0
import { at, read, store, resources, requireValue as check } from "./part_glb.mjs";

export function transform(node) {
  check(!node.extensions && !node.weights && node.camera == null, "部件不支持节点约束、相机或表情。");
  const pose = {};
  for (const [key, size] of Object.entries({translation:3, rotation:4, scale:3, matrix:16})) {
    const v = node[key];
    if (v == null) continue;
    check(Array.isArray(v) && v.length === size && v.every(Number.isFinite), "部件变换无效。");
    pose[key] = v;
  }
  check(!pose.matrix || Object.keys(pose).length === 1, "不能同时指定矩阵与分量变换。");
  check(!pose.rotation || Math.abs(Math.hypot(...pose.rotation)-1) < 0.001, "旋转四元数无效。");
  check(!pose.scale?.includes(0), "缩放不能为零。");
  return {name: String(node.name ?? ""), ...pose};
}

// A VRM skin often lists the entire character. Only follow joints actually
// weighted by the selected primitives, including their shared ancestors later.
export function palette(src, node) {
  if (node.skin == null) return null;
  const {doc} = src;
  const skin = at(doc.skins,node.skin,"蒙皮");
  const slots = new Map();
  for (const {attributes:a} of at(doc.meshes,node.mesh,"网格").primitives) {
    const joints = read(src,a.JOINTS_0,"VEC4",[5121,5123]);
    const weights = read(src,a.WEIGHTS_0,"VEC4",[5121,5123,5126]);
    const w = doc.accessors[a.WEIGHTS_0];
    check(joints.length === weights.length && !doc.accessors[a.JOINTS_0].normalized &&
      Boolean(w.normalized) === (w.componentType !== 5126), "蒙皮权重格式不一致。");
    const unit = {5121:255,5123:65535,5126:1}[w.componentType];
    let sum = 0;
    for (let i=0; i<joints.length; i++) {
      const weight = weights[i]/unit;
      check(weight >= 0 && weight <= 1, "蒙皮权重无效。");
      sum += weight;
      if (i%4 === 3) {
        check(Math.abs(sum-1) < 0.01, "存在未绑定或权重不完整的顶点。");
        sum = 0;
      }
      if (weight && !slots.has(joints[i])) {
        at(skin.joints,joints[i],"骨骼");
        slots.set(joints[i],slots.size);
      }
    }
  }
  return {skin,slots};
}

const formats = {
  POSITION:["VEC3",[5126]], NORMAL:["VEC3",[5126]], TANGENT:["VEC4",[5126]],
  JOINTS_0:["VEC4",[5121,5123]], WEIGHTS_0:["VEC4",[5121,5123,5126]],
};
export function meshWriter(src, out, map) {
  const {doc} = src;
  const transfer = resources(src,out);
  return function writeMesh(node, dest, binding) {
    const mesh = at(doc.meshes,node.mesh,"网格");
    check(mesh.primitives?.length && !mesh.weights && !mesh.extensions, "部件需为独立的普通网格。");
    const primitives = mesh.primitives.map(p => {
      check(!p.targets && !p.extensions && (p.mode ?? 4) === 4, "仅支持无形态键、未压缩的三角网格。");
      const pos = at(doc.accessors,p.attributes.POSITION,"坐标");
      const result = {attributes:{}};
      for (const [key,i] of Object.entries(p.attributes)) {
        const a = at(doc.accessors,i,"属性");
        let format = Object.hasOwn(formats,key) ? formats[key] : null;
        if (/^TEXCOORD_\d+$/.test(key)) format = ["VEC2",[5121,5123,5126]];
        if (/^COLOR_\d+$/.test(key) && ["VEC3","VEC4"].includes(a.type)) format = [a.type,[5121,5123,5126]];
        check(format && a.count === pos.count, "属性不支持或顶点数不一致 " + key);
        let values = read(src,i,...format);
        if (a.componentType === 5126) check(values.every(Number.isFinite), "网格含无效浮点值。");
        if (key === "JOINTS_0" || key === "WEIGHTS_0") check(binding, "网格缺少蒙皮。");
        if (key === "JOINTS_0") values = values.map(x => binding.slots.get(x) ?? 0);
        const extra = a.normalized ? {normalized:true} : {};
        if (key === "POSITION") {
          extra.min = [Infinity,Infinity,Infinity];
          extra.max = [-Infinity,-Infinity,-Infinity];
          values.forEach((x,j) => {
            extra.min[j%3] = Math.min(extra.min[j%3],x);
            extra.max[j%3] = Math.max(extra.max[j%3],x);
          });
        }
        result.attributes[key] = store(out,values,a.type,a.componentType,extra);
      }
      if (p.indices != null) {
        const indices = read(src,p.indices,"SCALAR",[5121,5123,5125]);
        check(indices.length%3 === 0 && indices.every(i=>i<pos.count), "三角面索引越界。");
        result.indices = store(out,indices,"SCALAR",doc.accessors[p.indices].componentType);
      } else check(pos.count%3 === 0,"三角面不完整。");
      if (p.material != null) result.material = transfer("materials",p.material);
      return result;
    });
    dest.mesh = out.add("meshes",{name:dest.name,primitives});
    if (!binding) return;
    const {skin,slots} = binding;
    const joints = [...slots.keys()].map(i => {
      const joint = map.get(skin.joints[i]);
      check(joint != null,"蒙皮引用了部件外的骨骼。");
      return joint;
    });
    const matrices = read(src,skin.inverseBindMatrices,"MAT4",[5126]);
    check(matrices.length === 16*skin.joints.length, "逆绑定矩阵数与骨骼不符。");
    const subset = new Float32Array(slots.size*16);
    for (const [i,j] of slots) subset.set(matrices.subarray(i*16,i*16+16),j*16);
    check(subset.every(Number.isFinite),"逆绑定矩阵无效。");
    dest.skin = out.add("skins",{joints,inverseBindMatrices:store(out,subset,"MAT4",5126)});
  };
}
