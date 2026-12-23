// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { categories, scanNormals } from "./normal_scan.js";

const colors = [0x8c99b3, 0xb981f8, 0xffc244, 0xfb3d49].map(hex => new THREE.Color(hex));
const labels = ["无明显偏离", "未测", "近切向", "反向"];

function paintedGeometry(mesh, flags) {
  const src = mesh.geometry;
  // Split shared indices on a temporary copy to keep colours flat at boundaries.
  const copy = src.index ? src.toNonIndexed() : src.clone();
  const rgb = new Float32Array(flags.length * 9);
  flags.forEach((flag, i) => {
    for (let j = 0; j < 3; j++) colors[flag].toArray(rgb, i*9+j*3);
  });
  copy.setAttribute("color", new THREE.BufferAttribute(rgb, 3));
  return copy;
}

export function inspectNormals(meshes, partOf) {
  const rows = new Map(), groups = new Set();
  for (const mesh of meshes) {
    const part = partOf(mesh);
    const group = part.userData.acc_material_group || part.userData.acc_texture_group || "其他";
    groups.add(group);
    const posed = mesh.isSkinnedMesh || mesh.morphTargetInfluences?.some(v => v !== 0);
    const { counts, flags } = scanNormals(mesh.geometry, posed);
    rows.set(mesh, { group, name: part.name || mesh.name, counts, flags,
      geometry: paintedGeometry(mesh, flags) });
  }

  // Use geometric (flat) shading for relief. The normals under test must not darken their own markers.
  const options = { flatShading: true, side: THREE.DoubleSide, toneMapped: false };
  const marked = new THREE.MeshMatcapMaterial({ ...options, vertexColors: true });
  const muted = new THREE.MeshMatcapMaterial({ ...options, color: 0x62708c });
  function render(group, draw) {
    const originals = new Map();
    try {
      for (const [mesh, row] of rows) {
        originals.set(mesh, [mesh.geometry, mesh.material]);
        mesh.geometry = row.geometry;
        mesh.material = group && row.group !== group ? muted : marked;
      }
      return draw();
    } finally {
      for (const [mesh, pair] of originals) [mesh.geometry, mesh.material] = pair;
    }
  }

  function summary(group) {
    const total = { corners: 0, opposed: 0, grazing: 0, unknown: 0 };
    for (const row of rows.values()) {
      if (group && group !== row.group) continue;
      for (const key of Object.keys(total)) total[key] += row.counts[key];
    }
    const n = key => total[key].toLocaleString();
    return [n("corners")+" 个面角", "反向 "+n("opposed"), "近切向 "+n("grazing"), "未测 "+n("unknown")].join("  ·  ");
  }

  function describe(hit, group) {
    const row = rows.get(hit.object);
    const flag = row?.flags[hit.faceIndex];
    if (flag == null) return "";
    if (group && group !== row.group) return "所选组以外 · " + row.group;
    return "三角面 #" + hit.faceIndex + " " + labels[flag] + " · 该网格反向 " + row.counts.opposed + " 个面角";
  }

  function report(selection) {
    return Array.from(rows.values(), ({ name, group, counts, flags }, index) => {
      const faces = { opposed: [], grazing: [], unknown: [] };
      flags.forEach((flag, i) => { if (flag) faces[categories[flag]].push(i); });
      return { index, name, group, counts, faces };
    }).filter(row => !selection || row.group === selection).sort((a,b) => b.counts.opposed - a.counts.opposed || b.counts.grazing - a.counts.grazing);
  }

  function dispose() {
    for (const row of rows.values()) row.geometry.dispose();
    muted.dispose();
    marked.dispose();
  }
  return { groups, render, summary, describe, report, dispose };
}
