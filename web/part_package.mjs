// SPDX-License-Identifier: Apache-2.0
import { parse, at, Output, requireValue as check } from "./part_glb.mjs";
import { transform, palette, meshWriter } from "./part_mesh.mjs";

import { placement, recipe, sha256 } from "./part_fit.mjs";

const magic = new TextEncoder().encode("ACCPART1");
const digest = async bytes => new Uint8Array(await crypto.subtle.digest("SHA-256",bytes));
const hex = bytes => Array.from(bytes,x=>x.toString(16).padStart(2,"0")).join("");
const child = (parent,i) => (parent.children ??= []).push(i);
const vrm = src => src.doc.extensions?.VRMC_vrm;
const physics = src => src.doc.extensions?.VRMC_springBone;
const scene = doc => doc.scenes[doc.scene ?? 0];

// Attachment points use the humanoid role even when authoring a rigid GLB
// with no skeleton. The page and the CLI accept the same vocabulary.
export const anchors = ["hips","spine","chest","upperChest","neck","head","jaw"];
for (const side of ["left","right"]) {
  for (const bone of ["Eye","Shoulder","UpperArm","LowerArm","Hand","UpperLeg","LowerLeg","Foot","Toes"])
    anchors.push(side+bone);
  for (const finger of ["Thumb","Index","Middle","Ring","Little"]) {
    const segments = finger==="Thumb" ? ["Metacarpal","Proximal","Distal"] : ["Proximal","Intermediate","Distal"];
    for (const segment of segments) anchors.push(side+finger+segment);
  }
}

function roles(src) {
  const human = vrm(src)?.humanoid?.humanBones;
  check(vrm(src)?.specVersion === "1.0" && human?.hips, "请使用带人形骨架的 VRM 1.0。");
  const names = new Map();
  for (const [name,{node}] of Object.entries(human)) {
    check(src.roots.has(src.path(node).at(-1)) && !names.has(node), "人形骨骼重复或未挂入场景 " + name);
    names.set(node,name);
  }
  return names;
}

export function describe(bytes) {
  const src = parse(bytes);
  const kind = vrm(src) ? "VRM" : "GLB";
  check(!src.doc.extensions?.VRM, "不支持 VRM 0.x，请先转换成 VRM 1.0。");
  const available = vrm(src) ? [...roles(src).values()].filter(role=>anchors.includes(role)) : [];
  const nodes = src.doc.nodes.flatMap((n,i) => n.mesh == null ? [] : [{
    i, name:n.name || src.doc.meshes[n.mesh].name || "Mesh",
    group:n.extras?.acc_physics_group ?? "", skinned:n.skin != null,
  }]);
  return {kind, name:vrm(src)?.meta?.name, nodes, anchors:available};
}

function colliderIndex(sb, node, shape, bone) {
  const found = (sb?.colliders ?? []).flatMap((c,i) => c.node === node && c.shape[shape] ? [i] : []);
  check(found.length === 1, bone + " · " + shape + " 匹配到 " + found.length + " 个碰撞体，需要唯一匹配。");
  return found[0];
}

function collect(src, selected, requested) {
  const {doc} = src;
  const isVrm = !!vrm(src);
  const names = isVrm ? roles(src) : new Map();
  check(isVrm || (requested && !doc.animations?.length), "静态 GLB 请指定挂点，并移除动画。");
  const nodes = new Set(), bindings = new Map();
  let anchor;
  function include(i) {
    const path = src.path(i);
    check(src.roots.has(path.at(-1)), "所选节点不在当前场景。");
    const bone = path.find(j=>names.has(j));
    check(!isVrm || bone != null, "找不到上级人形骨骼，请使用独立静态 GLB 或绑定部件。");
    if (anchor == null) anchor = bone;
    check(anchor === bone, "选择跨越多个挂点，请分开导出。");
    for (const j of path) {
      if (j === bone) break;
      nodes.add(j);
    }
  }
  for (const i of selected) {
    const n = at(doc.nodes,i,"部件");
    check(n.mesh != null && !names.has(i), "请选择独立网格节点。");
    const binding = palette(src,n);
    bindings.set(i,binding);
    if (binding) {
      check(isVrm && src.roots.has(i) && !n.children?.length,"蒙皮部件需要 VRM 场景根下的独立网格。");
      nodes.add(i);
      for (const slot of binding.slots.keys()) include(binding.skin.joints[slot]);
    } else include(i);
  }
  const role = names.get(anchor) ?? requested;
  check(!requested || requested === role,"指定挂点与实际绑定不符，检测到 " + role);
  check(anchors.includes(role), "未知的 VRM 人形挂点 " + role);
  const sb = physics(src);
  const chains = new Set();
  for (const i of nodes) {
    for (const s of sb?.springs ?? []) {
      if (chains.has(s) || !s.joints.some(j=>j.node===i)) continue;
      chains.add(s);
      for (const joint of s.joints) {
        check(!names.has(joint.node), "物理链使用人体骨骼，无法独立拆出。");
        include(joint.node);
      }
    }
  }
  const map = new Map([...nodes].map((i,k)=>[i,k+1]));
  if (isVrm) map.set(anchor,0);
  const springs = [...chains].map(s => {
    const center = names.get(s.center);
    check(s.center == null || center, "物理中心需要人形骨骼。");
    const groups = (s.colliderGroups ?? []).map(g => at(sb.colliderGroups,g,"碰撞组").colliders.map(i => {
      const c = at(sb.colliders,i,"碰撞体"), bone = names.get(c.node);
      const shape = Object.keys(c.shape)[0];
      check(bone && !c.extensions, "仅支持挂在人形骨骼上的标准碰撞体。");
      colliderIndex(sb,c.node,shape,bone);
      return {bone,shape};
    }));
    return {name:s.name,center,groups,joints:s.joints.map(j=>({...j,node:map.get(j.node)}))};
  });
  return {role,nodes,map,bindings,springs};
}

export async function pack(bytes,{name,nodes:selected,anchor,source,revision,usage}) {
  check(typeof name === "string" && name.trim() && name.length<=100, "请填写部件名（最多 100 字）。");
  check(Array.isArray(selected) && selected.length && new Set(selected).size === selected.length, "请选择部件，不要重复节点。");
  const src = parse(bytes), out = new Output();
  check(!src.doc.extensions?.VRM, "不支持 VRM 0.x，请先转换成 VRM 1.0。");
  const {role,nodes,map,bindings,springs} = collect(src,selected,anchor);
  const write = meshWriter(src,out,map);
  out.doc.nodes[0].name = name.trim();
  for (const i of nodes) out.add("nodes",transform(src.doc.nodes[i]));
  for (const i of nodes) {
    const n = src.doc.nodes[i], dest = out.doc.nodes[map.get(i)];
    if (bindings.has(i)) write(n,dest,bindings.get(i));
    if (dest.skin != null) scene(out.doc).nodes.push(map.get(i));
    else child(out.doc.nodes[map.get(src.parent.get(i)) ?? 0],map.get(i));
  }
  const {thumbnailImage,contactInformation,...rights} = vrm(src)?.meta ?? {};
  out.doc.asset.extras = {accPart:{
    version:1, name:name.trim(), anchor:role, springs,
    source:{name:source || rights.name || "GLB",revision,sha256:hex(await digest(bytes)),rights},
    usage:usage || "仅限本地试装，复用和发布前核对原授权",
  }};
  const payload = out.bytes();
  const result = new Uint8Array(40+payload.length);
  result.set(magic);
  result.set(await digest(payload),8);
  result.set(payload,40);
  await unpack(result);
  return result;
}

function checkSprings(src,springs) {
  const seen = new Set();
  for (const s of springs) {
    check(Array.isArray(s.joints) && s.joints.length >= 2 && Array.isArray(s.groups) &&
      (s.center == null || typeof s.center === "string"), "物理链参数不完整。");
    let prev = 0;
    for (const j of s.joints) {
      check(!seen.has(j.node) && src.path(j.node).slice(1).includes(prev) &&
        src.doc.nodes[j.node].mesh == null, "物理链断开、重复或指向部件外。");
      seen.add(j.node);
      prev = j.node;
      for (const key of ["stiffness","hitRadius","gravityPower","dragForce"]) {
        check(j[key] == null || (Number.isFinite(j[key]) && j[key]>=0),"物理参数无效 " + key);
      }
      check((j.dragForce ?? 0)<=1 && !j.extensions && (j.gravityDir == null ||
        (Array.isArray(j.gravityDir) && j.gravityDir.length===3 && j.gravityDir.every(Number.isFinite))),"不支持的物理参数。");
    }
    for (const group of s.groups) check(Array.isArray(group) && group.length && group.every(c =>
      typeof c.bone==="string" && ["sphere","capsule"].includes(c.shape)), "碰撞引用无效。");
  }
}

async function unpack(bytes) {
  check(bytes.length>40 && magic.every((x,i)=>bytes[i]===x),"不支持的部件包版本。");
  const payload = bytes.subarray(40), hash = await digest(payload);
  check(hash.every((x,i)=>bytes[i+8]===x),"部件包校验失败，请重新导出。");
  const src = parse(payload), {doc} = src, info = doc.asset?.extras?.accPart;
  check(info?.version===1 && typeof info.name==="string" && typeof info.usage==="string" &&
    anchors.includes(info.anchor) && Array.isArray(info.springs) &&
    typeof info.source?.name==="string" && /^[0-9a-f]{64}$/.test(info.source.sha256), "缺少部件来源或挂点。");
  check(src.roots.has(0) && doc.nodes[0].mesh==null && !doc.extensions && !doc.animations &&
    doc.nodes.some(n=>n.mesh!=null), "部件根或内容无效。");
  for (const [i,n] of doc.nodes.entries()) {
    transform(n);
    if (n.skin != null) check(n.mesh!=null && src.roots.has(i) && !n.children?.length &&
      at(doc.skins,n.skin,"蒙皮").joints.every(j=>src.path(j).at(-1)===0), "部件蒙皮引用越界。");
    else check(src.path(i).at(-1)===0,"节点脱离挂点。");
  }
  checkSprings(src,info.springs);
  return {src,info,id:hex(hash)};
}

function unique(used,name) {
  let result = name;
  for (let i=2; used.has(result); i++) result = name + "_" + i;
  used.add(result);
  return result;
}

function appendPhysics(out,springs,map,resolve) {
  if (!springs.length) return;
  const doc = out.doc;
  const sb = doc.extensions.VRMC_springBone ??= {specVersion:"1.0"};
  const used = doc.extensionsUsed ??= [];
  if (!used.includes("VRMC_springBone")) used.push("VRMC_springBone");
  const names = new Set(sb.springs?.map(s=>s.name));
  for (const s of springs) {
    const name = unique(names,String(s.name || "Spring"));
    const spring = {name,joints:s.joints.map(j=>({...j,node:map.get(j.node)}))};
    if (s.center != null) spring.center = resolve(s.center);
    if (s.groups.length) spring.colliderGroups = s.groups.map(group=>{
      const colliders = group.map(({bone,shape})=>colliderIndex(sb,resolve(bone),shape,bone));
      const groups = sb.colliderGroups ??= [];
      const match = groups.findIndex(g=>JSON.stringify(g.colliders)===JSON.stringify(colliders));
      return match<0 ? groups.push({name,colliders})-1 : match;
    });
    (sb.springs ??= []).push(spring);
  }
}

function append(out,part,resolve,names,fit) {
  const {src,info,id} = part;
  const nodes = out.doc.nodes;
  check(!nodes.some(n=>n.extras?.accPart?.id===id),"已经安装此部件 " + info.name);
  const role = fit?.anchor ?? info.anchor;
  check(anchors.includes(role),"未知的 VRM 人形挂点 " + role);
  const anchor = resolve(role);
  const map = new Map();
  for (const [i,n] of src.doc.nodes.entries()) {
    const dest = transform(n);
    dest.name = unique(names,dest.name || info.name);
    if (!i) dest.extras = {accPart:{id,name:info.name,anchor:role,source:info.source,usage:info.usage}};
    map.set(i,out.add("nodes",dest));
  }
  if (fit) {
    const children = src.doc.nodes[0].children ?? [];
    const base = children.length===1 && src.doc.nodes[children[0]];
    const pivot = base && base.mesh==null && base.translation || [0,0,0];
    const root = nodes[map.get(0)];
    check(!root.matrix && !root.translation && !root.rotation && !root.scale,"部件包挂点应为单位变换。");
    Object.assign(root,placement(pivot,fit.pose));
    Object.assign(root.extras.accPart,{pivot,pose:fit.pose,meshes:src.doc.nodes.flatMap((n,i)=>n.mesh!=null?[map.get(i)]:[])});
  }
  child(nodes[anchor],map.get(0));
  const write = meshWriter(src,out,map);
  for (const [i,n] of src.doc.nodes.entries()) {
    const dest = nodes[map.get(i)];
    if (n.mesh!=null) write(n,dest,palette(src,n));
    if (n.skin!=null) scene(out.doc).nodes.push(map.get(i));
    if (n.children) dest.children = n.children.map(j=>map.get(j));
  }
  appendPhysics(out,info.springs,map,resolve);
}

export async function inspect(bytes) {
  const part = await unpack(bytes);
  const {src,info,id} = part;
  return {...info,id,meshes:src.doc.meshes.length,materials:src.doc.materials?.length ?? 0,
    images:src.doc.images?.length ?? 0};
}

export async function install(target,packages,plan) {
  check(packages.length,"请选择至少一个部件包。");
  const fits = plan===undefined ? [] : recipe(plan,await sha256(target),packages.map(b=>hex(b.subarray(8,40))));
  const src = parse(target), out = new Output(src);
  const byName = new Map([...roles(src)].map(([i,k])=>[k,i]));
  const names = new Set(src.doc.nodes.map(n=>n.name));
  const resolve = name => {
    check(byName.has(name),"目标角色缺少人形骨骼 " + name);
    return byName.get(name);
  };
  for (const [index,bytes] of packages.entries()) {
    const part = await unpack(bytes);
    try {
      append(out,part,resolve,names,fits[index]);
    } catch (e) {
      throw new Error(part.info.name + " · " + e.message);
    }
  }
  return out.bytes();
}
