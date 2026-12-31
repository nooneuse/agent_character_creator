// SPDX-License-Identifier: Apache-2.0
// Read glTF rest weights before a viewer can reset the expression manager.
import {readFile} from "node:fs/promises";
import {pathToFileURL} from "node:url";
import {parse, requireValue as check} from "../web/part_glb.mjs";

export function expressionDefaults(doc) {
  const active = [];
  for (const [nodeIndex, node] of doc.nodes.entries()) {
    if (node.mesh === undefined) continue;
    const mesh = doc.meshes?.[node.mesh];
    check(mesh, "找不到节点对应的网格。");
    // A node can deliberately override all its mesh weights with zeros.
    const source = node.weights !== undefined ? "node" : "mesh";
    const weights = source === "node" ? node.weights : mesh.weights;
    if (weights === undefined) continue;
    const name = node.name || mesh.name || "#" + nodeIndex;
    check(Array.isArray(weights) && weights.every(Number.isFinite) &&
      mesh.primitives?.length && mesh.primitives.every(p => (p.targets?.length ?? 0) === weights.length),
      name + " 的默认权重和形变键不匹配。");
    const keys = [];
    for (const [index, value] of weights.entries()) {
      if (value !== 0) keys.push({index, name:mesh.extras?.targetNames?.[index] ?? "#" + index, value});
    }
    if (keys.length) active.push({nodeIndex, name, source, keys});
  }
  return active;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const files = process.argv.slice(2);
    check(files.length, "node server/expression_defaults.mjs FILE.vrm ...");
    for (const path of files) {
      const {doc} = parse(await readFile(path));
      check(doc.extensions?.VRMC_vrm?.specVersion === "1.0", "需要 VRM 1.0。");
      console.log(JSON.stringify({path, initialMorphs:expressionDefaults(doc)}));
    }
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
