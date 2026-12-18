# SPDX-License-Identifier: GPL-3.0-or-later
"""Transfer GLB face-corner data to the classified geometry, one texture group at a time."""

from itertools import permutations

import bpy
import numpy as np
from mathutils.kdtree import KDTree


# Fractions of the group's longest side. Search centers, but decide on all three corners.
CORNER_LIMIT = 4e-5
TIE = 1e-7
ORDERS = np.array(list(permutations(range(3))))
FORWARD = np.array([tuple(order) in ((0, 1, 2), (1, 2, 0), (2, 0, 1)) for order in ORDERS])


class Uncertain(Exception):
    """The returned meshes should remain intact for inspection."""


def snapshot(obj):
    """Keep independent arrays across the scene reset, including the exporter's triangulation."""
    mesh = obj.data
    vertices = np.array([obj.matrix_world @ v.co for v in mesh.vertices], dtype=float).reshape(-1, 3)
    faces = np.array([t.vertices[:] for t in mesh.loop_triangles], dtype=int).reshape(-1, 3)
    return vertices, faces


def _normalized(triangles):
    if not triangles.size or not np.isfinite(triangles).all():
        raise Uncertain("网格为空或坐标无效")
    low, high = triangles.min(axis=(0, 1)), triangles.max(axis=(0, 1))
    scale = (high - low).max()
    if not scale:
        raise Uncertain("网格范围为零")
    return (triangles - (low + high) / 2) / scale


def correspondence(source, target, report):
    """Find a bijection without letting the iteration order settle competing claims."""
    src, dst = _normalized(source), _normalized(target)
    tree = KDTree(len(dst))
    for i, center in enumerate(dst.mean(axis=1)):
        tree.insert(center, i)
    tree.balance()
    # A sphere enclosing the per-axis rounding box, plus float32 KD-tree rounding.
    radius = np.sqrt(3) * CORNER_LIMIT + TIE
    chosen = np.full(len(src), -1, dtype=int)
    order = np.empty(len(src), dtype=int)
    ambiguous = {}
    misses = []
    max_error = 0.
    for i, center in enumerate(src.mean(axis=1)):
        ids = [j for _, j, _ in tree.find_range(center, radius)]
        if not ids:
            misses.append(i)
            continue
        errors = np.abs(dst[ids][:, ORDERS] - src[i]).max(axis=(2, 3))
        best = errors.min()
        if best > CORNER_LIMIT:
            misses.append(i)
            continue
        max_error = max(max_error, float(best))
        options = [(ids[j], k) for j, k in zip(*np.where(errors <= min(best + TIE, CORNER_LIMIT)))]
        if len(options) == 1:
            chosen[i], order[i] = options[0]
        else:
            ambiguous[i] = options

    # Opposite sides of thin surfaces may occupy exactly the same space.
    # Infer the winding convention only from unambiguous pairs in this group.
    known = set(FORWARD[order[chosen >= 0]])
    unresolved = []
    for i, options in ambiguous.items():
        aligned = [(j, k) for j, k in options if FORWARD[k] in known]
        # Winding separates two distinct faces, never repeated corners on a degenerate face.
        if len(known) == 1 and len(aligned) == 1 and len({j for j, _ in options}) == len(options):
            chosen[i], order[i] = aligned[0]
        else:
            unresolved.append(i)
    uses = np.bincount(chosen[chosen >= 0], minlength=len(dst))
    collisions = np.flatnonzero((chosen >= 0) & (uses[chosen] > 1)).tolist()
    report.update(matched_triangles=int((uses == 1).sum()), max_relative_error=max_error,
                  winding_resolved=len(ambiguous) - len(unresolved), unmatched=len(misses),
                  ambiguous=len(unresolved), competing=len(collisions))
    if misses or unresolved or collisions:
        report["examples"] = (unresolved + collisions + misses)[:5]
        reasons = []
        if unresolved:
            reasons.append(f"{len(unresolved)} 个三角面有多种匹配")
        if collisions:
            reasons.append(f"{len(collisions)} 个三角面指向重复的返回面")
        if misses:
            reasons.append(f"{len(misses)} 个三角面找不到对应面")
        raise Uncertain("，".join(reasons))
    return chosen, ORDERS[order]


def _annotate(obj, group, part):
    obj["acc_texture_group"] = group
    for key in ("orig_name", "source", "physics_group", "material_group"):
        obj["acc_" + key] = part[key]
    for key in ("acc_rig_group", "acc_rig_unresolved", "acc_recovery_review"):
        if key in obj:
            del obj[key]
    if part.get("rig_group"):
        obj["acc_rig_group"] = part["rig_group"]


def _layers(objects):
    """Flatten the returned triangles in snapshot order. Never use vertex indices for UVs."""
    names = [layer.name for layer in objects[0].data.uv_layers]
    uvs = {name: [] for name in names}
    normals, materials = [], []
    for obj in objects:
        mesh = obj.data
        if mesh.shape_keys or mesh.color_attributes:
            raise Uncertain("返回件带形态键或顶点色，保留原网格")
        if ([layer.name for layer in mesh.uv_layers] != names
                or mesh.uv_layers.active_index != objects[0].data.uv_layers.active_index):
            raise Uncertain("返回件的 UV 层不一致")
        loops = np.array([t.loops[:] for t in mesh.loop_triangles])
        for layer in mesh.uv_layers:
            values = np.empty((len(mesh.loops), 2), dtype=np.float32)
            layer.uv.foreach_get("vector", values.ravel())
            uvs[layer.name].append(values[loops])
        vectors = np.empty((len(mesh.loops), 3), dtype=np.float32)
        mesh.corner_normals.foreach_get("vector", vectors.ravel())
        normals.append(vectors[loops])
        slots = [slot.material for slot in obj.material_slots]
        materials.extend(slots[t.material_index] if t.material_index < len(slots) else None
                         for t in mesh.loop_triangles)
    if any(mat is None for mat in materials) and any(mat is not None for mat in materials):
        raise Uncertain("部分三角面缺少材质")
    return {k: np.concatenate(v) for k, v in uvs.items()}, np.concatenate(normals), materials


def _transfer(objects, group, parts, chosen, order):
    uvs, normals, materials = _layers(objects)
    layers = {k: v[chosen[:, None], order] for k, v in uvs.items()}
    normals = normals[chosen[:, None], order]
    pieces = []
    offset = 0
    for part in parts:
        vertices, faces = part["geometry"]
        span = slice(offset, offset + len(faces))
        offset = span.stop
        mesh = bpy.data.meshes.new(part["name"])
        # Use the Stage 3 vertex connectivity. Export triangles can have separate
        # UVs and materials even on the diagonal of a single original quad.
        mesh.from_pydata(vertices.tolist(), [], faces.tolist(), shade_flat=False)
        for name, data in layers.items():
            layer = mesh.uv_layers.new(name=name, do_init=False)
            layer.uv.foreach_set("vector", data[span].ravel())
        by_material = {}
        for poly, index in zip(mesh.polygons, chosen[span]):
            mat = materials[index]
            if mat is None:
                continue
            if mat not in by_material:
                by_material[mat] = len(by_material)
                mesh.materials.append(mat)
            poly.material_index = by_material[mat]
        if layers:
            mesh.uv_layers.active_index = objects[0].data.uv_layers.active_index
            mesh.uv_layers.active.active_render = True
        mesh.update()
        mesh.normals_split_custom_set(normals[span].reshape(-1, 3).tolist())
        piece = bpy.data.objects.new(part["name"], mesh)
        _annotate(piece, group, part)
        pieces.append(piece)

    # All correspondence and data checks precede replacement of the imported meshes.
    for obj in objects:
        bpy.data.objects.remove(obj, do_unlink=True)
    for piece, part in zip(pieces, parts):
        piece.name = part["name"]
        bpy.context.scene.collection.objects.link(piece)
    bpy.context.view_layer.update()
    return pieces


def recover(objects, group, parts, report, *, batch=False):
    """Match before the assembly bbox fit, which can mask a change in proportions."""
    original = [p["geometry"] for p in parts]
    returned = [snapshot(o) for o in objects]
    src_count = sum(len(f) for _, f in original)
    dst_count = sum(len(f) for _, f in returned)
    report.update(status="review", input_meshes=len(objects), expected_parts=len(parts),
                  source_triangles=src_count, returned_triangles=dst_count, matched_triangles=0)
    try:
        if not objects or any(not len(f) or len(np.unique(f)) != len(v) for v, f in original + returned):
            raise Uncertain("存在空网格或孤立顶点")
        if any(part.get("loose_edges") for part in parts) or any(e.is_loose for o in objects for e in o.data.edges):
            raise Uncertain("存在孤立边")
        for obj in objects:
            for layer in obj.data.uv_layers:
                values = np.empty(2 * len(obj.data.loops), dtype=np.float32)
                layer.uv.foreach_get("vector", values)
                if not np.isfinite(values).all():
                    raise Uncertain("存在无效 UV")
        if src_count != dst_count:
            report["topology_changed"] = True
            raise Uncertain(f"三角面数量变化，阶段 3 有 {src_count} 面，返回 {dst_count} 面")
        chosen, order = correspondence(np.concatenate([v[f] for v, f in original]),
                                       np.concatenate([v[f] for v, f in returned]), report)
        # Exact part boundaries already present, possibly in a different object order.
        owners = np.repeat(np.arange(len(objects)), [len(f) for _, f in returned])[chosen]
        groups = np.split(owners, np.cumsum([len(f) for _, f in original])[:-1])
        if (len(objects) == len(parts) and len({g[0] for g in groups}) == len(parts)
                and all(np.all(g == g[0]) for g in groups)):
            if batch:
                # Providers may return generic or swapped node names.
                for obj in objects:
                    obj.name = "_batch_import"
            for g, part in zip(groups, parts):
                if batch:
                    objects[g[0]].name = part["name"]
                _annotate(objects[g[0]], group, part)
            report["status"] = "retained"
            return objects
        if any(part.get("shape_keys") for part in parts):
            raise Uncertain("阶段 3 含形态键，请在副本上检查")
        pieces = _transfer(objects, group, parts, chosen, order)
        report["status"] = "restored"
        return pieces
    except Uncertain as exc:
        if "examples" in report:
            offsets = np.cumsum([0] + [len(f) for _, f in original])
            examples = []
            for index in report["examples"]:
                owner = np.searchsorted(offsets, index, side="right") - 1
                examples.append(dict(part=parts[owner]["name"], triangle=int(index - offsets[owner])))
            report["examples"] = examples
        report["reason"] = str(exc)
        return None
