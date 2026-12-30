// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { localOffset, measureTrack } from "./attachment_metrics.js";

function vertexPosition({ mesh }, index) {
  return mesh.getVertexPosition(index, new THREE.Vector3()).applyMatrix4(mesh.matrixWorld);
}

// Interpolate the deformed triangle, never skin an averaged rest position.
function position({ part, vertex, face, barycentric }) {
  if (!face) return vertexPosition(part, vertex);
  const p = new THREE.Vector3();
  face.forEach((id, i) => p.addScaledVector(vertexPosition(part, id), barycentric[i]));
  return p;
}

function describe({ part, vertex, face, barycentric }) {
  const { mesh, node, primitive, name } = part;
  const { skinIndex, skinWeight } = mesh.geometry.attributes;
  const influences = new Map();
  if (mesh.isSkinnedMesh) {
    (face || [vertex]).forEach((id, k) => {
      for (let i = 0; i < 4; i++) {
        const weight = skinWeight.getComponent(id, i) * (barycentric?.[k] ?? 1);
        const joint = skinIndex.getComponent(id, i);
        if (weight > 0) influences.set(joint, (influences.get(joint) || 0) + weight);
      }
    });
  }
  const weights = [...influences].map(([joint, weight]) => ({ joint, bone: mesh.skeleton.bones[joint].name, weight }));
  weights.sort((a, b) => b.weight - a.weight);
  const bindPositionM = mesh.isSkinnedMesh && !face ? new THREE.Vector3()
    .fromBufferAttribute(mesh.geometry.attributes.position, vertex).applyMatrix4(mesh.bindMatrix).toArray() : undefined;
  return { node, primitive, name, vertex, face, barycentric, weights, bindPositionM };
}

function triangles(part) {
  const { index, attributes } = part.mesh.geometry;
  return { count: index?.count ?? attributes.position.count, at: i => index ? index.getX(i) : i };
}

// Prefer the largest incident face in the neutral pose to avoid thin slivers.
function referenceFace(point) {
  const { count, at } = triangles(point.part);
  const origin = position(point);
  let best = null, area = 0;
  for (let i = 0; i < count; i++) {
    if (at(i) !== point.vertex) continue;
    const start = i - i % 3;
    const c = at(start + (i + 1) % 3), d = at(start + (i + 2) % 3);
    const value = vertexPosition(point.part, c).sub(origin).cross(vertexPosition(point.part, d).sub(origin)).lengthSq();
    if (value > area) { area = value; best = [point.vertex, c, d]; }
  }
  return best;
}

export function createTracker(gltf, restore) {
  const parts = [];
  const { associations, json } = gltf.parser;
  gltf.scene.traverse(mesh => {
    if (!mesh.isMesh || !mesh.geometry.attributes.position) return;
    const { meshes, primitives } = associations.get(mesh) || {};
    if (primitives == null) return;
    // GLTFLoader puts multi-primitive meshes below the actual glTF node.
    const node = associations.get(mesh)?.nodes ?? associations.get(mesh.parent)?.nodes;
    if (node == null || json.nodes[node].mesh !== meshes) return;
    // GLTFLoader can synthesize mesh.name from a file-local index.
    const nodeName = json.nodes[node].name;
    const name = nodeName || mesh.name || "mesh";
    const materialIndex = json.meshes[meshes].primitives[primitives].material;
    const textureIndex = json.materials?.[materialIndex]?.pbrMetallicRoughness?.baseColorTexture?.index;
    const imageIndex = json.textures?.[textureIndex]?.source;
    parts.push({ mesh, name, nodeName, node, meshIndex: meshes, materialIndex, textureIndex, imageIndex,
      primitive: primitives, id: node + ":" + primitives });
  });
  parts.sort((a, b) => a.node - b.node || a.primitive - b.primitive);

  function anchor(part, vertex) {
    if (!part) return null;
    const { count, at } = triangles(part);
    if (vertex === undefined) vertex = at(0);
    if (!Number.isInteger(vertex) || vertex < 0 || vertex >= part.mesh.geometry.attributes.position.count) return null;
    for (let i = 0; i < count; i++) {
      if (at(i) === vertex) return { part, vertex, info: describe({ part, vertex }) };
    }
    return null;
  }

  function nearest(take, a, part) {
    restore(take.frames[0][0]);
    const target = position(a);
    const { count, at } = triangles(part);
    const cache = new Map();
    const corner = i => {
      if (!cache.has(i)) cache.set(i, vertexPosition(part, i));
      return cache.get(i);
    };
    const triangle = new THREE.Triangle(), point = new THREE.Vector3();
    let distance = Infinity, closest;
    for (let i = 0; i + 2 < count; i += 3) {
      const u = at(i), v = at(i + 1), w = at(i + 2);
      triangle.set(corner(u), corner(v), corner(w));
      if (triangle.getArea() < 1e-14) continue;
      triangle.closestPointToPoint(target, point);
      const d = point.distanceToSquared(target);
      if (d >= distance) continue;
      const bary = triangle.getBarycoord(point, new THREE.Vector3());
      if (!bary) continue;
      distance = d;
      closest = { part, face: [u, v, w], barycentric: bary.toArray() };
    }
    return closest ? { ...closest, info: describe(closest) } : null;
  }

  function measure(take, a, b, c) {
    restore(take.frames[0][0]);
    const face = b.face || referenceFace(b);
    const sample = pose => {
      restore(pose);
      const p = position(a).toArray(), q = position(b).toArray();
      const surface = face?.map(i => vertexPosition(b.part, i).toArray());
      const relative = a => ({ a, b: q, offset: surface && localOffset(a, q, ...surface) });
      return { root: relative(p), tip: c && relative(position(c).toArray()) };
    };
    const off = take.frames[0].map(sample), on = take.frames[1].map(sample);
    const pair = key => {
      const baseline = off[0][key].offset;
      return { off: measureTrack(off.map(s => s[key]), baseline), on: measureTrack(on.map(s => s[key]), baseline) };
    };
    return { a: a.info, b: b.info, referenceFace: face, ...pair("root"),
      tip: c ? { c: c.info, ...pair("tip") } : undefined };
  }

  function pick(camera, pointer, selected, surface = false) {
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, camera);
    const targets = selected || parts;
    // A cached skinned bounding sphere from another frame can reject a moving limb.
    for (const { mesh } of targets) if (mesh.isSkinnedMesh) mesh.boundingSphere = null;
    const hit = ray.intersectObjects(targets.map(p => p.mesh), false)[0];
    if (!hit?.face) return null;
    const part = targets.find(p => p.mesh === hit.object);
    const { a, b, c } = hit.face;
    if (surface) {
      const face = [a,b,c];
      const triangle = new THREE.Triangle(...face.map(vertex => position({part,vertex})));
      const bary = triangle.getBarycoord(hit.point, new THREE.Vector3());
      if (!bary) return null;
      const target = {part, face, barycentric:bary.toArray()};
      return {...target, info:describe(target)};
    }
    const distance = vertex => position({ part, vertex }).distanceToSquared(hit.point);
    return anchor(part, [a, b, c].sort((i, j) => distance(i) - distance(j))[0]);
  }

  const bindPoint = (part, vertex) => new THREE.Vector3()
    .fromBufferAttribute(part.mesh.geometry.attributes.position, vertex).applyMatrix4(part.mesh.bindMatrix);
  return { parts, anchor, nearest, measure, pick, position, bindPoint };
}

export function renderSelection(stage, setup, render) {
  const hidden = [];
  if (setup?.isolated) {
    const visible = setup.points.map(p => p?.part.mesh);
    stage.traverse(obj => {
      if (obj.isMesh && obj.visible && !visible.includes(obj)) {
        hidden.push(obj);
        obj.visible = false;
      }
    });
  }
  try { render(); }
  finally { for (const mesh of hidden) mesh.visible = true; }
}

export function attachmentCenter({ points }) {
  const point = points[1] || points[0];
  return point && position(point);
}

export function drawAnchors(ctx, camera, x, y, size, setup) {
  const anchors = setup.points.map(point => {
    if (!point) return null;
    const p = position(point).project(camera);
    return [(1 + p.x) * size / 2, (1 - p.y) * size / 2];
  });
  ctx.save();
  ctx.translate(x, y);
  ctx.beginPath();
  ctx.rect(0, 0, size, size);
  ctx.clip();
  const [a, b, c] = anchors;
  if (a && b) {
    ctx.beginPath();
    ctx.moveTo(...a);
    ctx.lineTo(...b);
    ctx.lineWidth = 5;
    ctx.strokeStyle = "white";
    ctx.stroke();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#262b50";
    ctx.stroke();
  }
  if (a && c) {
    ctx.beginPath();
    ctx.moveTo(...a);
    ctx.lineTo(...c);
    ctx.strokeStyle = "#6341b3";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 5]);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  anchors.forEach((p, i) => {
    if (!p) return;
    const color = ["#c43b65", "#006c84", "#6341b3"][i];
    ctx.fillStyle = color;
    ctx.strokeStyle = "white";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(...p, i ? 9 : 5, 0, Math.PI * 2);
    if (!i) ctx.fill();
    ctx.stroke();
    if (i) {
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.arc(...p, 11, 0, Math.PI * 2);
      ctx.stroke();
    }
    if (p[0] < 0 || p[0] > size || p[1] < 0 || p[1] > size) return;
    const tx = Math.max(14, Math.min(size - 14, p[0] + (i ? 20 : -20)));
    const ty = Math.max(16, Math.min(size - 4, p[1] + (i ? 23 : -12)));
    ctx.font = "bold 18px system-ui";
    ctx.textAlign = "center";
    ctx.strokeStyle = "white";
    ctx.lineWidth = 4;
    ctx.strokeText("ABC"[i], tx, ty);
    ctx.fillText("ABC"[i], tx, ty);
  });
  ctx.restore();
}
