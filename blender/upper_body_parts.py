# SPDX-License-Identifier: GPL-3.0-or-later
"""Recover Stage 3 part boundaries on the textured upper body, including legacy assemblies."""

from itertools import permutations

import bmesh
import bpy
from mathutils.kdtree import KDTree


# Allow GLB round-off and small local repairs, never a wholesale remesh.
CENTER_TOLERANCE = 2e-5
TIE_TOLERANCE = 1e-7  # Float round-off near a one-meter model.
MIN_FACE_COVERAGE = 0.98
RESTORE_WARNING = "上身网格与阶段 3 分件无法可靠匹配，已保留合并网格。请检查面中心、拓扑变化和孤立几何。"


def _triangle_error(target, source):
    # UV splitting, face order and winding can all differ across the GLB round trip.
    return min(max((a - b).length for a, b in zip(target, order)) for order in permutations(source))


def _choose_face(candidates, corners, owners, parts, transform):
    if len(candidates) == 1:
        return candidates[0][1]
    scores = []
    for _, candidate, _ in candidates:
        owner, local = owners[candidate]
        if "face_triangles" not in parts[owner]:
            return None
        source = parts[owner]["face_triangles"][local]
        if transform:
            source = tuple(transform(v) for v in source)
        scores.append((_triangle_error(corners, source), candidate))
    scores.sort()
    error, index = scores[0]
    if error > CENTER_TOLERANCE or scores[1][0] - error < TIE_TOLERANCE:
        return None  # Never break a geometric tie by part or vertex order.
    return index


def _match_faces(obj, parts, transform):
    count = sum(len(part["face_centers"]) for part in parts)
    if not count or not obj.data.polygons:
        return None
    owners = []
    tree = KDTree(count)
    for index, part in enumerate(parts):
        for local, center in enumerate(part["face_centers"]):
            tree.insert(transform(center) if transform else center, len(owners))
            owners.append((index, local))
    tree.balance()

    mesh = obj.data
    world = obj.matrix_world
    points = [world @ v.co for v in mesh.vertices]
    labels = [None] * len(mesh.polygons)
    matched = set()
    edits = set()
    for tri in mesh.loop_triangles:
        corners = tuple(points[i] for i in tri.vertices)
        center = (corners[0] + corners[1] + corners[2]) / 3
        candidates = tree.find_range(center, CENTER_TOLERANCE)
        if not candidates:
            _, index, _ = tree.find(center)
            edits.add(owners[index][0])
        else:
            index = _choose_face(candidates, corners, owners, parts, transform)
            if index is None or index in matched:
                return None
            matched.add(index)
        owner = owners[index][0]
        if labels[tri.polygon_index] not in (None, owner):
            return None
        labels[tri.polygon_index] = owner

    # A local repair (e.g. an extended neck) can replace triangles on one part.
    if None in labels or len(matched) < MIN_FACE_COVERAGE * max(len(mesh.loop_triangles), count):
        return None
    edits.update(owner for i, (owner, _) in enumerate(owners) if i not in matched)
    if len(edits) > 1 or len({owners[i][0] for i in matched}) != len(parts):
        return None
    return labels


def _split(obj, labels, parts):
    mesh = obj.data
    if mesh.shape_keys:
        raise RuntimeError("Cannot split an upper body with Shape Keys. Restore separate parts before rigging.")
    # Keep the textured mesh's layers, material slots, modifier stack and local transform.
    # Re-encode split normals against each new mesh's own smoothing fans.
    normals = [n.vector.copy() for n in mesh.corner_normals] if mesh.has_custom_normals else []
    source = bmesh.new()
    source.from_mesh(mesh)
    if any(not v.link_faces for v in source.verts) or any(not e.link_faces for e in source.edges):
        source.free()
        return None  # Loose geometry has no face label and would be duplicated on every part.
    # A GLB join may reuse one of the original names. Release it before naming the pieces.
    obj.name = "__joined_upper_body"
    result = []
    for index, part in enumerate(parts):
        subset = source.copy()
        subset.faces.index_update()
        discard = [face for face in subset.faces if labels[face.index] != index]
        bmesh.ops.delete(subset, geom=discard, context="FACES")
        piece = obj.copy()
        piece.data = mesh.copy()
        subset.to_mesh(piece.data)
        subset.free()
        if normals:
            piece.data.normals_split_custom_set([
                normals[loop] for face in mesh.polygons if labels[face.index] == index
                for loop in face.loop_indices
            ])
        piece.name = part["name"]
        piece["acc_texture_group"] = "upper_body"
        if "acc_rig_unresolved" in piece:
            del piece["acc_rig_unresolved"]
        if "acc_rig_group" in piece:
            del piece["acc_rig_group"]
        if part.get("rig_group"):
            piece["acc_rig_group"] = part["rig_group"]
        for key in ("orig_name", "source", "physics_group", "material_group"):
            piece["acc_" + key] = part[key]
        for collection in obj.users_collection:
            collection.objects.link(piece)
        result.append(piece)
    source.free()
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
    return result


def restore_upper_body(objects, parts, transform=None):
    """Return the restored objects, or None if there is no reliable one-to-one mapping."""
    if len(objects) != 1 or len(parts) < 2:
        return None
    labels = _match_faces(objects[0], parts, transform)
    if labels is None:
        return None
    return _split(objects[0], labels, parts)


def distant_islands(obj, height):
    """Report tiny remote components before a whole-part hand/sleeve assignment."""
    if height <= 0 or not obj.data.vertices:
        return
    mesh = obj.data
    neighbours = [[] for _ in mesh.vertices]
    for edge in mesh.edges:
        a, b = edge.vertices
        neighbours[a].append(b)
        neighbours[b].append(a)
    unseen = set(range(len(neighbours)))
    islands = []
    while unseen:
        island = [unseen.pop()]
        for i in island:
            for j in neighbours[i]:
                if j in unseen:
                    unseen.remove(j)
                    island.append(j)
        islands.append(island)
    if len(islands) == 1:
        return

    # Keep UV seams and nearby detached details. Never delete or reassign geometry.
    # Use all substantial components, not just the largest UV island.
    small = min(len(mesh.vertices) * 0.05, max(map(len, islands)) - 1)
    core = [i for island in islands if len(island) > small for i in island]
    tree = KDTree(len(core))
    for i in core:
        tree.insert(obj.matrix_world @ mesh.vertices[i].co, i)
    tree.balance()
    for island in islands:
        if len(island) > small:
            continue
        gap = min(tree.find(obj.matrix_world @ mesh.vertices[i].co)[2] for i in island)
        if gap > height * 0.15:
            yield f"{obj.name}: vertices={len(island)}, gap={gap:.3f} m, example vertex={island[0]}"
