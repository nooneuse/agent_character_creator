# SPDX-License-Identifier: GPL-3.0-or-later
"""Reduce independent static GLB parts with Blender, keeping the source node hierarchy."""
import base64
import json
import struct
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import barycentric_transform


class Model:
    """Keep the original GLB materials, attributes on untouched parts, node transforms and pivots."""

    def __init__(self, source):
        data = source.read_bytes()
        end = 20 + struct.unpack_from("<I", data, 12)[0]
        self.doc = json.loads(data[20:end])
        self.binary = memoryview(data)[end + 8:]
        self.nodes = {}
        self.transforms = {}
        self.importance = {}
        self.indices = {}

        def visit(i, parent):
            node = self.doc["nodes"][i]
            x, y, z, w = node.get("rotation", [0, 0, 0, 1])
            transform = Matrix.LocRotScale(Vector(node.get("translation", [0]*3)), Quaternion((w, x, y, z)),
                                           Vector(node.get("scale", [1]*3)))
            if "matrix" in node:
                transform = Matrix(np.array(node["matrix"]).reshape(4, 4).T)
            world = parent @ transform
            if "mesh" in node:
                mesh = self.doc["meshes"][node["mesh"]]
                name = node.get("name") or mesh["name"]
                self.nodes[name] = node
                self.indices[name] = i
                self.transforms[name] = np.array(world)
            for child in node.get("children", []):
                visit(child, world)

        for i in self.doc["scenes"][self.doc.get("scene", 0)]["nodes"]:
            visit(i, Matrix.Identity(4))

    def read(self, index):
        acc = self.doc["accessors"][index]
        view = self.doc["bufferViews"][acc["bufferView"]]
        if "sparse" in acc or view["buffer"] != 0 or view.get("extensions"):
            raise ValueError("unsupported buffer")
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        dtype = np.dtype({5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[acc["componentType"]])
        stride = view.get("byteStride", dtype.itemsize * width)
        offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
        return np.ndarray((acc["count"], width), dtype, self.binary, offset, (stride, dtype.itemsize))

    def geometry(self, prim):
        pos = self.read(prim["attributes"]["POSITION"]).astype(float)
        ids = self.read(prim["indices"]) if "indices" in prim else np.arange(len(pos))
        return pos, ids.reshape(-1, 3).astype(np.int32)

    def world(self, name, pos):
        m = self.transforms[name]
        return pos @ m[:3, :3].T + m[:3, 3]

    def save(self, dest, updates):
        # New accessors may replace shared or interleaved slices. Never mutate other primitives.
        doc = self.doc
        raw = bytearray(self.binary)
        def put(array, template=None, bounds=False):
            acc = dict(template or {"type": "SCALAR", "componentType": 5125})
            acc.pop("byteOffset", None)
            acc.pop("min", None)
            acc.pop("max", None)
            if bounds:
                acc.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
            acc.update(count=len(array), bufferView=len(doc["bufferViews"]))
            doc["bufferViews"].append(dict(buffer=0, byteOffset=len(raw), byteLength=array.nbytes))
            doc["accessors"].append(acc)
            raw.extend(array.tobytes())
            raw.extend(bytes(-len(raw) % 4))
            return len(doc["accessors"]) - 1

        for name, result in updates.items():
            node = self.nodes[name]
            mesh = doc["meshes"][node["mesh"]]
            prim = mesh["primitives"][0]
            xyz, faces, attributes = result
            attrs = {k: put(v, doc["accessors"][prim["attributes"][k]], k == "POSITION")
                     for k, v in dict(attributes, POSITION=xyz.astype("<f4")).items()}
            new = dict(prim, attributes=attrs, indices=put(faces.astype("<u4").ravel()))
            # Instances that share a mesh must remain independent.
            if sum(n.get("mesh") == node["mesh"] for n in doc["nodes"]) > 1:
                node["mesh"] = len(doc["meshes"])
                doc["meshes"].append(dict(mesh, primitives=[new]))
            else:
                mesh["primitives"] = [new]
        if not (doc.get("animations") or doc.get("skins") or
                set(doc.get("extensionsUsed", [])) - {"KHR_materials_unlit", "KHR_texture_transform"}):
            raw = compact(doc, raw)
        doc["buffers"][0]["byteLength"] = len(raw)
        js = json.dumps(doc, separators=(",", ":"), allow_nan=False).encode()
        js += b" " * (-len(js) % 4)
        dest.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(js)+len(raw), len(js), b"JSON")
                         + js + struct.pack("<I4s", len(raw), b"BIN\0") + raw)


def compact(doc, raw):
    """Drop orphaned geometry only for known static GLB layouts."""
    fields = []
    for mesh in doc["meshes"]:
        for prim in mesh["primitives"]:
            if prim.get("targets") or prim.get("extensions"):
                return raw
            fields.extend((prim["attributes"], key) for key in prim["attributes"])
            if "indices" in prim:
                fields.append((prim, "indices"))
    original = doc["accessors"]
    if any(a.get("sparse") for a in original):
        return raw
    used = sorted({obj[key] for obj, key in fields})
    remap = {index: i for i, index in enumerate(used)}
    doc["accessors"] = [original[i] for i in used]
    for obj, key in fields:
        obj[key] = remap[obj[key]]
    refs = doc["accessors"] + doc.get("images", [])
    used = sorted({obj["bufferView"] for obj in refs})
    remap = {index: i for i, index in enumerate(used)}
    doc["bufferViews"] = [doc["bufferViews"][i] for i in used]
    result = bytearray()
    for view in doc["bufferViews"]:
        start = view.get("byteOffset", 0)
        view["byteOffset"] = len(result)
        result.extend(raw[start:start + view["byteLength"]])
        result.extend(bytes(-len(result) % 4))
    for obj in refs:
        obj["bufferView"] = remap[obj["bufferView"]]
    return result


def surface(v, f):
    return BVHTree.FromPolygons(v.tolist(), f.tolist(), all_triangles=True)


def topology(v, f):
    bm = bmesh.new()
    try:
        verts = [bm.verts.new(tuple(p)) for p in v]
        for tri in f:
            bm.faces.new([verts[i] for i in tri])
        if any(not (e.is_contiguous or e.is_boundary) for e in bm.edges):
            return None
        unseen = set(bm.verts)
        components = 0
        while unseen:
            stack = [unseen.pop()]
            components += 1
            while stack:
                point = stack.pop()
                for edge in point.link_edges:
                    other = edge.other_vert(point)
                    if other in unseen:
                        unseen.remove(other)
                        stack.append(other)
        boundary = sorted(tuple(sorted(tuple(point.co) for point in e.verts))
                          for e in bm.edges if e.is_boundary)
        return (components, len(v) - len(bm.edges) + len(f), boundary,
                np.sign(bm.calc_volume(signed=True)) if all(e.is_contiguous for e in bm.edges) else 0)
    except ValueError:
        return None
    finally:
        bm.free()


def collapse(v, f, ratio, importance=None):
    mesh = bpy.data.meshes.new("Source")
    obj = bpy.data.objects.new("Source", mesh)
    bpy.context.scene.collection.objects.link(obj)
    try:
        mesh.from_pydata(v.tolist(), [], f.tolist())
        mesh.update()
        edges = np.sort(np.vstack((f[:, :2], f[:, 1:], f[:, [2, 0]])), axis=1)
        unique, counts = np.unique(edges, axis=0, return_counts=True)
        # Lock open edges (including UV seams) and rings around high-valence tips.
        movable = np.ones(len(v), dtype=bool)
        movable[unique[counts != 2].ravel()] = False
        poles = np.bincount(f.ravel(), minlength=len(v)) >= 8
        movable[f[poles[f].any(axis=1)].ravel()] = False
        if importance is not None:
            if len(importance) != len(v):
                raise ValueError("Observation vertex count does not match the source")
            movable[importance == 255] = False
        if not movable.any():
            return v, f
        group = obj.vertex_groups.new(name="Editable")
        if importance is None:
            group.add(np.where(movable)[0].tolist(), 1, "REPLACE")
        else:
            # Fewer collapses near turns and visible boundaries. Zero-weight
            # vertices are never offered for collapse, even in tight budgets.
            bands = importance // 32
            for band in np.unique(bands[movable]):
                ids = np.flatnonzero(movable & (bands == band))
                group.add(ids.tolist(), 1 - .1 * int(band), "REPLACE")
        mod = obj.modifiers.new("Reduce", "DECIMATE")
        mod.vertex_group = group.name
        mod.use_collapse_triangulate = True
        if importance is not None:
            mod.vertex_group_factor = .002
        mod.ratio = ratio
        result = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        return np.array([p.co[:] for p in result.vertices]), np.array([p.vertices[:] for p in result.polygons])
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)


def transfer(model, prim, v, f, x, base):
    # Sample the original shading and UVs on the closest triangle. Exact matches keep seam values.
    lookup = {tuple(p): i for i, p in enumerate(v)}
    weights, ids = [], []
    for p in x:
        index = lookup.get(tuple(p))
        if index is not None:
            ids.append([index]*3)
            weights.append([1, 0, 0])
        else:
            point, _, face, _ = base.find_nearest(p)
            ids.append(f[face])
            weights.append(tuple(barycentric_transform(point, *map(Vector, v[f[face]]), *map(Vector, np.eye(3)))))
    attrs = {}
    for name, i in prim["attributes"].items():
        if name == "POSITION":
            continue
        source = model.read(i)
        data = np.einsum("ijk,ij->ik", source[np.array(ids)], np.array(weights))
        if name in ("NORMAL", "TANGENT"):
            data[:, :3] /= np.maximum(np.linalg.norm(data[:, :3], axis=1, keepdims=True), 1e-12)
            if name == "TANGENT":
                data[:, 3] = np.where(data[:, 3] < 0, -1, 1)
        if source.dtype.kind == "u":
            data = np.clip(np.rint(data), 0, np.iinfo(source.dtype).max)
        attrs[name] = data.astype(source.dtype)
    return attrs


def simplify(model, name, budget, tolerance, blockers):
    node = model.nodes[name]
    primitives = model.doc["meshes"][node["mesh"]]["primitives"]
    if len(primitives) != 1 or primitives[0].get("extensions"):
        return None, "多材质或扩展网格保留", 0
    prim = primitives[0]
    v, f = model.geometry(prim)
    if len(f) <= max(12, budget):
        return None, "已在预算内", 0
    if any(not k.startswith(("POSITION", "NORMAL", "TEXCOORD_", "TANGENT", "COLOR_"))
           for k in prim["attributes"]):
        return None, "特殊属性保留", 0
    if len(np.unique(v, axis=0)) != len(v):
        return None, "重合顶点或接缝保留", 0
    original = topology(v, f)
    if not original:
        return None, "原件存在非流形边", 0
    world = model.world(name, v)
    tree = surface(world, f)
    baseline = surface(v, f)
    intersections = {key for key, target in blockers.items() if tree.overlap(target)}
    limit = min(tolerance, np.linalg.norm(np.ptp(world, axis=0)) * .025)
    reason = ""
    start = budget / len(f)
    attempts = [start, start**.72, (1 + start) * .5]
    if len(f) < 1000:
        attempts.append(.85 + start * .15)
    importance = model.importance.get(name)
    for ratio in sorted(set(attempts)):
        x, y = collapse(v, f, ratio, importance)
        if not len(y) or len(y) >= len(f) or topology(x, y) != original:
            reason = "保护边界或连通性"
            continue
        new = model.world(name, x)
        result = surface(new, y)
        if result.overlap(result) or any(result.overlap(b) for key, b in blockers.items() if key not in intersections):
            reason = "避免自交或新增穿插"
            continue
        error = max(t.find_nearest(p)[3] for points, faces, t in [(world, f, result), (new, y, tree)]
                    for p in np.vstack((points, points[faces].mean(axis=1))))
        if error > limit:
            reason = "保护轮廓"
            continue
        return (x, y, transfer(model, prim, v, f, x, baseline)), reason, error
    return None, reason, 0


def main(folder):
    request = json.loads((folder / "request.json").read_bytes())
    model = Model(folder / "source.glb")
    keys = {name if name.startswith(request["role"] + "__") else request["role"] + "__" + name: name
            for name in model.nodes}
    if request.get("strategy") == "adaptive":
        visibility = json.loads((folder / "visibility.json").read_bytes())
        for key in request["budgets"]:
            name = keys[key]
            item = visibility[str(model.indices[name]) + "/0"]
            model.importance[name] = np.frombuffer(base64.b64decode(item["mask"], validate=True), dtype="u1")
    blockers, bounds = {}, []
    for key, name in keys.items():
        mesh = model.doc["meshes"][model.nodes[name]["mesh"]]
        for j, prim in enumerate(mesh["primitives"]):
            pos, ids = model.geometry(prim)
            world = model.world(name, pos)
            if key in request["budgets"]:
                bounds.extend([world.min(axis=0), world.max(axis=0)])
            else:
                blockers[key, j] = surface(world, ids)
    span = np.linalg.norm(np.ptp(bounds, axis=0))
    tolerance = span * request["tolerance"]
    updates, details = {}, {}
    budgets = request["budgets"]
    target = sum(budgets.values())
    counts = {key: sum(len(model.geometry(p)[1]) for p in
                       model.doc["meshes"][model.nodes[keys[key]]["mesh"]]["primitives"]) for key in budgets}
    priority = set(request.get("priority", []))
    priority.update(key for key in budgets if keys[key] in model.importance and
                    np.any(model.importance[keys[key]] == 255))
    # Rebalance around pieces that needed more detail. Each attempt starts from the original.
    for step in range(3):
        for key, count in budgets.items():
            name = keys[key]
            limit = tolerance * (.55 if key in priority else 1)
            proposal, reason, error = simplify(model, name, count, limit, blockers)
            if proposal and len(proposal[1]) < counts[key]:
                updates[name] = proposal
                counts[key] = len(proposal[1])
                details[key] = dict(reason=reason, deviation=error/span if span else 0)
            elif not step:
                details[key] = dict(reason=reason or "保留原件", deviation=0)
            elif reason:
                details[key]["reason"] = reason
        over = sum(counts.values()) - target
        if over <= 0:
            break
        free = {k: n - 12 for k, n in counts.items() if n > 12 and not details[k]["reason"]}
        if not free:
            break
        regular = {k: size for k, size in free.items() if k not in priority}
        if sum(regular.values()) >= over:
            free = regular
        fraction = min(1, over / sum(free.values()))
        budgets = {k: max(12, int(counts[k] - size * fraction)) for k, size in free.items()}
    model.save(folder / "preview.glb", updates)
    (folder / "report.json").write_text(json.dumps(details, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
