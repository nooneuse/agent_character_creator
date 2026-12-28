// SPDX-License-Identifier: Apache-2.0
import * as T from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { transformPreview, applyMaterialStylesLive } from "./assembly_preview.js";
import { unmatchedFaces } from "./comparison_core.js";

async function loadScene(bytes) {
  if (new DataView(bytes).getUint32(0, true) !== 0x46546c67) throw Error("请选择二进制 GLB 或 VRM。");
  const manager = new T.LoadingManager();
  manager.setURLModifier(url => {
    if (!/^(blob:|data:)/.test(url)) throw Error("只支持内嵌资源的模型。");
    return url;
  });
  let missing = false;
  manager.onError = () => { missing = true; };
  const { scene } = await new GLTFLoader(manager).parseAsync(bytes, "");
  if (missing) throw Error("模型资源不完整，请检查内嵌贴图。");
  return scene;
}

export async function readPair(query) {
  const project = query.get("project"), revision = Number(query.get("revision"));
  const workspace = query.get("workspace"), stage = query.get("stage"), snapshot = query.get("snapshot");
  const base = "/api/projects/" + encodeURIComponent(project) + "/";
  const profile = query.get("profile");
  const body = profile ? { action: "inspect", profile } : workspace ? { action: "inspect", workspace } : { action: "compare", stage, snapshot };
  if (profile && query.has("geometry")) body.geometry = query.get("geometry");
  if (profile === "custom") body.texture_compression = {mode:profile, regions:JSON.parse(query.get("regions"))};
  const response = await fetch(base + (profile ? "release-textures" : workspace ? "rework" : "history"), {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, expected_revision: revision }),
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "版本不可用。");
  const info = data.static_comparison;
  if (!info || info.fingerprint !== query.get("pair")) throw Error("版本或文件已变化，请从 Studio 重新打开。");
  const index = Number(query.get("index") || 0);
  if (!Number.isInteger(index) || !info.pairs[index]) throw Error("找不到对应版本文件。");
  async function bytes({ path, sha256 }) {
    const file = await fetch(base + "files/" + path.split("/").map(encodeURIComponent).join("/"));
    if (!file.ok) throw Error("读取预览失败，请刷新检查。");
    const buffer = await file.arrayBuffer();
    if (!crypto.subtle) throw Error("请通过 localhost 或 127.0.0.1 打开 Studio 以核对文件。");
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", buffer));
    if (Array.from(digest, n => n.toString(16).padStart(2, "0")).join("") !== sha256) {
      throw Error("读取期间内容变化，请重新检查后再对照。");
    }
    return buffer;
  }
  async function side(files) {
    if (files.model) return { model: await loadScene(await bytes(files.model)) };
    const json = async file => JSON.parse(new TextDecoder().decode(await bytes(file)));
    const [head, body, state, styles] = await Promise.all([
      bytes(files.head).then(loadScene), bytes(files.body).then(loadScene),
      json(files.state), files.styles && json(files.styles),
    ]);
    if (!Array.isArray(state?.pivot_three) || state.pivot_three.length !== 3 || !state.pivot_three.every(Number.isFinite)) {
      throw Error("比例记录缺少有效的头颈定位坐标，请检查组装预览。");
    }
    const model = new T.Group();
    model.add(body, head);
    transformPreview(body, head, state.pivot_three, state.params);
    applyMaterialStylesLive(model, styles);
    return { model, pivot: head.position.toArray() };
  }
  const pair = info.pairs[index];
  const record = data.records?.find(r => r.id === snapshot);
  const labels = profile ? ["高清预览", "贴图试压"] : data.task?.repair ? ["手调组装", "物理修复"] : workspace ? ["原件 · rev " + revision, "返工副本"] :
    ["历史 #" + record.sequence + " · rev " + record.revision, "当前 · rev " + revision];
  const warning = pair.changed ? "" : info.warning || "这组预览文件相同。选择带 ● 的文件查看变化。";
  return { labels, index, pairs: info.pairs, warning, models: await Promise.all([side(pair.before), side(pair.after)]) };
}

export async function localPair(files) {
  return {
    labels: files.map(f => f.name),
    models: await Promise.all(files.map(async f => ({ model: await loadScene(await f.arrayBuffer()) }))),
  };
}

const gray = new T.MeshStandardMaterial({ color: 0xaaaaaa, side: T.DoubleSide, roughness: 0.9 });
const highlights = [0x35bfff, 0xff923e].map(color =>
  new T.MeshBasicMaterial({ color, side: T.DoubleSide, toneMapped: false }));

function geometryData(g) {
  const pos = g.attributes.position;
  const positions = pos.isInterleavedBufferAttribute ? pos.clone().array : pos.array;
  return { positions, indices: g.index?.array };
}

// Keep the original geometry untouched, including shared meshes, skins and morphs.
// Reorder only the index list of the temporary display geometry for two draw calls.
function markGeometry(g, changed) {
  const copy = g.clone(), normal = [], marked = [];
  for (let i = 0; i < (g.index?.count ?? g.attributes.position.count); i++) {
    (changed.has(Math.floor(i / 3)) ? marked : normal).push(g.index ? g.index.getX(i) : i);
  }
  copy.setIndex(normal.concat(marked));
  copy.clearGroups();
  if (normal.length) copy.addGroup(0, normal.length, 0);
  copy.addGroup(normal.length, marked.length, 1);
  return copy;
}

export function partsFor(models) {
  const rows = new Map();
  models.forEach(({ model }, side) => {
    let ordinal = 0;
    const seen = new Map();
    model.traverse(mesh => {
      if (!mesh.isMesh) return;
      const base = mesh.name || ("mesh #" + (++ordinal));
      const occurrence = (seen.get(base) || 0) + 1;
      seen.set(base, occurrence);
      const key = JSON.stringify([base, occurrence]);
      const name = occurrence === 1 ? base : base + " (" + occurrence + ")";
      const row = rows.get(key) || { name, groups: new Set(), sides: [], shown: true };
      const { acc_texture_group: texture, acc_material_group: material } = mesh.userData;
      if (texture) row.groups.add(texture);
      if (material) row.groups.add(material);
      if (texture === "hair" && material && material !== "hair") row.groups.add("ornaments");
      row.sides[side] = { mesh, geometry: mesh.geometry, original: mesh.material, visible: mesh.visible };
      rows.set(key, row);
    });
  });
  const parts = [...rows.values()];
  let counts;
  function mark() {
    counts = [0, 0];
    const empty = { positions: [] };
    for (const row of parts) {
      const faces = unmatchedFaces(...[0, 1].map(i =>
        row.sides[i] ? geometryData(row.sides[i].geometry) : empty));
      row.sides.forEach((part, i) => {
        if (faces[i].size) part.marked = markGeometry(part.geometry, faces[i]);
        counts[i] += faces[i].size;
      });
    }
  }
  function style(clay, highlight, wire = false) {
    if (highlight && !counts) mark();
    for (const row of parts) row.sides.forEach(({ mesh, geometry, marked, original, visible }, i) => {
      mesh.visible = visible && row.shown;
      const mat = clay ? gray : original;
      mesh.geometry = highlight && marked ? marked : geometry;
      mesh.material = highlight && marked ? [mat, highlights[i]] : mat;
      for (const material of [mesh.material].flat()) {
        if (material.wireframe !== wire) {
          material.wireframe = wire;
          material.needsUpdate = true;
        }
      }
    });
    return counts;
  }
  return { parts, style };
}
