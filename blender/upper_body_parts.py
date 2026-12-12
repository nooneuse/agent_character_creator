# SPDX-License-Identifier: GPL-3.0-or-later
"""Recover Stage 3 part boundaries on the textured upper body, including legacy assemblies."""

import bmesh
import bpy
from mathutils.kdtree import KDTree


# Allow GLB round-off and small local repairs, never a wholesale remesh.
CENTER_TOLERANCE = 2e-5
MIN_FACE_COVERAGE = 0.98
RESTORE_WARNING = "上身网格与阶段 3 分件无法可靠匹配，已保留合并网格。请检查面中心、拓扑变化和孤立几何。"


def _match_faces(obj, parts, transform):
    # UV seams change vertex indices. Face centers survive the grouped GLB round trip.
    count = sum(len(part["face_centers"]) for part in parts)
    if not count or not obj.data.polygons:
        return None
    owners = []
    tree = KDTree(count)
    for index, part in enumerate(parts):
        for center in part["face_centers"]:
            tree.insert(transform(center) if transform else center, len(owners))
            owners.append(index)
    tree.balance()
    labels = []
    matched = set()
    edits = set()
    world = obj.matrix_world
    for face in obj.data.polygons:
        point = world @ face.center
        _, index, distance = tree.find(point)
        if distance <= CENTER_TOLERANCE:
            if index in matched:
                return None
            matched.add(index)
        else:
            edits.add(owners[index])
        labels.append(owners[index])

    # A local repair (e.g. an extended neck) can replace faces on one part.
    # Reject unrelated references, ambiguous edits and missing parts.
    if len(matched) < MIN_FACE_COVERAGE * max(len(labels), len(owners)):
        return None
    edits.update(owner for i, owner in enumerate(owners) if i not in matched)
    if len(edits) > 1 or len({owners[i] for i in matched}) != len(parts):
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
