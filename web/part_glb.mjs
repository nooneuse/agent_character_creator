// SPDX-License-Identifier: Apache-2.0
// Binary glTF subset shared by the offline parts page and the Node CLI.
const utf8 = new TextEncoder();
const header = 28;
const jsonTag = 0x4e4f534a, binTag = 0x004e4942;
export const copy = value => structuredClone(value);
export function requireValue(ok, message) {
  if (!ok) throw new Error(message);
}
export function at(rows, i, what) {
  requireValue(Array.isArray(rows) && Number.isInteger(i) && i >= 0 && rows[i] != null,
    (what || "资源") + "索引无效 " + i);
  return rows[i];
}
export function parse(bytes) {
  requireValue(bytes.length<=512*1024**2, "文件超过 512 MiB。");
  const d = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u = i => d.getUint32(i, true);
  requireValue(bytes.length >= header && u(0) === 0x46546c67 && u(4) === 2 &&
    bytes.length % 4 === 0 && u(8) === bytes.length && u(16) === jsonTag, "需要完整的二进制 VRM 或 GLB。");
  const n = u(12);
  requireValue(n <= 32 * 1024 ** 2 && n % 4 === 0 && n + header <= bytes.length &&
    u(24 + n) === binTag && u(20 + n) === bytes.length - n - header, "内嵌缓冲区长度异常。");
  const doc = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(20,20+n)), (key, val) => {
    requireValue(!["__proto__", "constructor", "prototype", "uri"].includes(key) &&
      !(typeof val === "number" && !Number.isFinite(val)), "仅支持内嵌资源和有效数值。");
    return val;
  });
  const bin = bytes.subarray(header + n);
  requireValue(doc.asset?.version === "2.0" && doc.buffers?.length === 1 &&
    Number.isInteger(doc.buffers[0].byteLength) && bin.length >= doc.buffers[0].byteLength &&
    bin.length - doc.buffers[0].byteLength < 4, "需要一个有效的内嵌缓冲区。");
  const parent = new Map();
  for (const [i, node] of doc.nodes.entries()) {
    for (const c of node.children || []) {
      at(doc.nodes, c, "子节点");
      requireValue(!parent.has(c), "节点有多个父级。");
      parent.set(c, i);
    }
  }
  const path = i => {
    const chain = [];
    while (i !== undefined) {
      at(doc.nodes, i, "节点");
      requireValue(chain.length < 128, "骨架循环或层级过深。");
      chain.push(i);
      i = parent.get(i);
    }
    return chain;
  };
  const roots = new Set(at(doc.scenes, doc.scene ?? 0, "场景").nodes);
  for (const i of roots) {
    at(doc.nodes,i);
    requireValue(!parent.has(i), "场景根节点不能有父级。");
  }
  return { doc, bin, path, parent, roots };
}

export class Output {
  constructor(base) {
    this.doc = base?.doc ?? { asset: { version: "2.0" }, scene: 0, scenes: [{ nodes: [0] }],
      nodes: [{name:"Mount"}], buffers: [{}] };
    this.chunks = base ? [base.bin] : [];
    this.size = base?.bin.length ?? 0;
  }
  add(key, value) {
    return (this.doc[key] ??= []).push(value) - 1;
  }
  append(data) {
    const byteOffset = this.size;
    const pad = new Uint8Array((-data.length) & 3);
    this.chunks.push(data, pad);
    this.size += data.length + pad.length;
    requireValue(this.size <= 512 * 1024 ** 2, "组合数据超过 512 MiB，请拆分部件。");
    return this.add("bufferViews", { buffer: 0, byteOffset, byteLength: data.length });
  }
  bytes() {
    this.doc.buffers[0].byteLength = this.size;
    const meta = utf8.encode(JSON.stringify(this.doc)), n = (meta.length + 3) & ~3;
    requireValue(n <= 32*1024**2 && header+n+this.size <= 512*1024**2,"组合模型超出大小限制。");
    const result = new Uint8Array(header + n + this.size);
    const d = new DataView(result.buffer);
    [0x46546c67,2,result.length,n,jsonTag].forEach((x,i) => d.setUint32(4*i,x,true));
    result.set(meta,20);
    result.fill(32,20+meta.length,20+n);
    d.setUint32(20+n,this.size,true);
    d.setUint32(24+n,binTag,true);
    let start = header+n;
    for (const block of this.chunks) { result.set(block,start); start += block.length; }
    return result;
  }
}

function view(src, i) {
  const v = at(src.doc.bufferViews, i, "缓冲区");
  const offset = v.byteOffset ?? 0, size = v.byteLength;
  requireValue(v.buffer === 0 && !v.extensions && Number.isInteger(offset) && offset >= 0 &&
    Number.isInteger(size) && size > 0 && offset+size <= src.doc.buffers[0].byteLength, "缓冲区越界或使用了压缩。");
  return src.bin.subarray(offset,offset+size);
}

const types = {5120:Int8Array,5121:Uint8Array,5122:Int16Array,5123:Uint16Array,5125:Uint32Array,5126:Float32Array};
export function read(src, i, shape, allowed) {
  const a = at(src.doc.accessors,i,"顶点数据");
  const Type = types[a.componentType], width = {SCALAR:1,VEC2:2,VEC3:3,VEC4:4,MAT4:16}[a.type];
  requireValue(!a.sparse && !a.extensions && allowed.includes(a.componentType) &&
    width && a.type === shape && Number.isInteger(a.count) && a.count > 0, "不支持的顶点格式 " + i);
  const data = view(src,a.bufferView), offset = a.byteOffset ?? 0;
  const size = width * Type.BYTES_PER_ELEMENT;
  const stride = src.doc.bufferViews[a.bufferView].byteStride ?? size;
  requireValue(Number.isInteger(stride) && stride >= size && stride % Type.BYTES_PER_ELEMENT === 0 &&
    Number.isInteger(offset) && offset >= 0 && (data.byteOffset + offset) % Type.BYTES_PER_ELEMENT === 0 &&
    offset + (a.count - 1)*stride + size <= data.length, "顶点数据越界 " + i);
  // Repack only the selected attribute, even for an interleaved or shared bufferView.
  const raw = new Type(data.buffer,data.byteOffset+offset, (a.count-1)*stride/Type.BYTES_PER_ELEMENT+width);
  if (stride === size) return raw;
  const values = new Type(a.count*width);
  for (let j=0; j<a.count; j++) {
    const p = j*stride/Type.BYTES_PER_ELEMENT;
    values.set(raw.subarray(p,p+width),j*width);
  }
  return values;
}
export function store(out, values, type, componentType, extra = {}) {
  const width = {SCALAR:1,VEC2:2,VEC3:3,VEC4:4,MAT4:16}[type];
  const data = new Uint8Array(values.buffer, values.byteOffset, values.byteLength);
  const count = values.length/width, size = width*values.BYTES_PER_ELEMENT;
  // Each vertex attribute must start on a four-byte boundary in glTF.
  if (type!=="SCALAR" && size%4) {
    const stride = (size+3)&~3;
    const padded = new Uint8Array(stride*count);
    for (let i=0; i<count; i++) padded.set(data.subarray(i*size,i*size+size),i*stride);
    const bufferView = out.append(padded);
    out.doc.bufferViews[bufferView].byteStride = stride;
    return out.add("accessors",{...extra,type,componentType,count,bufferView});
  }
  return out.add("accessors",{...extra,type,componentType,count,bufferView:out.append(data)});
}

const materials = new Set(["KHR_materials_unlit","KHR_materials_emissive_strength","VRMC_materials_mtoon","KHR_texture_transform"]);
export function resources(src, out) {
  const cache = new Map();
  function transfer(key,i) {
    const id = key + "/" + i;
    if (cache.has(id)) return cache.get(id);
    const item = copy(at(src.doc[key],i,key));
    delete item.extras;
    if (key === "images") {
      requireValue(["image/png","image/jpeg"].includes(item.mimeType), "仅支持内嵌 PNG 或 JPEG。");
      item.bufferView = out.append(view(src,item.bufferView));
    } else if (key === "textures") {
      item.source = transfer("images",item.source);
      if (item.sampler != null) item.sampler = transfer("samplers",item.sampler);
    } else if (key === "materials") {
      function visit(o) {
        for (const [k,v] of Object.entries(o)) {
          if (!v || typeof v !== "object") continue;
          if (k === "extensions") for (const ext of Object.keys(v)) {
            requireValue(materials.has(ext),"不支持材质扩展 " + ext);
            const used = out.doc.extensionsUsed ??= [];
            if (!used.includes(ext)) used.push(ext);
          }
          if (k.endsWith("Texture")) v.index = transfer("textures",v.index);
          visit(v);
        }
      }
      visit(item);
    }
    requireValue(key === "materials" || !item.extensions, "不支持压缩或扩展纹理。");
    const index = out.add(key,item);
    cache.set(id,index);
    return index;
  }
  return transfer;
}
