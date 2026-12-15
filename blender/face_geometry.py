# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only measurements on assembled Stage 6 heads (front -Y, up +Z)."""

import bpy
from mathutils import Vector


def head_meshes():
    return [
        obj for obj in bpy.context.scene.objects
        if obj.type == "MESH" and not obj.hide_render and obj.data.polygons
        and (obj.get("acc_texture_group") == "head" or any(c.name == "Tex_head" for c in obj.users_collection))
    ]


def bounds(points):
    return tuple(Vector(tuple(fn(p[i] for p in points) for i in range(3))) for fn in (min, max))


def world_bbox(obj):
    return bounds([obj.matrix_world @ v.co for v in obj.data.vertices])


def face_mesh(objects):
    """Prefer frontal extent over tessellation density. Avoid guessing between similar shells."""
    areas = []
    for obj in objects:
        if "cap" in obj.name.lower():
            continue
        lo, hi = world_bbox(obj)
        areas.append(((hi.x - lo.x) * (hi.z - lo.z), obj))
    areas.sort(key=lambda item: item[0], reverse=True)
    if not areas or not areas[0][0] or (len(areas) > 1 and areas[1][0] >= 0.9 * areas[0][0]):
        return None
    return areas[0][1]


def face_components(obj):
    """Join coincident UV seam vertices in the connectivity graph only."""
    points = [obj.matrix_world @ v.co for v in obj.data.vertices]
    neighbours = [set() for _ in points]
    for edge in obj.data.edges:
        a, b = edge.vertices
        neighbours[a].add(b)
        neighbours[b].add(a)
    first = {}
    for i, point in enumerate(points):
        other = first.setdefault(tuple(round(x, 5) for x in point), i)
        neighbours[i].add(other)
        neighbours[other].add(i)
    unseen = set(range(len(points)))
    while unseen:
        component = [unseen.pop()]
        for vertex in component:
            new = neighbours[vertex] & unseen
            component.extend(new)
            unseen.difference_update(new)
        yield component, *bounds([points[i] for i in component])


def audit_mouth(face):
    """Measure vertical stretch on faces touching moving lower-front aa vertices."""
    report = {"mesh": face.name if face else None, "status": "not_sampled",
              "sampled_faces": 0, "stretched_faces": None}
    if face is None:
        return {**report, "reason": "face_missing_or_ambiguous"}
    keys = face.data.shape_keys
    aa = keys.key_blocks.get("aa") if keys else None
    if not aa:
        return {**report, "reason": "missing_aa"}
    if not keys.use_relative or aa.relative_key != keys.reference_key:
        return {**report, "reason": "unsupported_aa_basis"}

    world = face.matrix_world
    rest = [world @ v.co for v in keys.reference_key.data]
    opened = [world @ v.co for v in aa.data]
    lo, hi = bounds(rest)
    mid = (lo + hi) * 0.5
    height = hi.z - lo.z
    # A few moving neighbours can enter the window even when the template
    # deforms the chin. Report that mismatch separately from zero coverage.
    dz = [abs(a.z - b.z) for a, b in zip(opened, rest)]
    moving = {
        i for i, p in enumerate(rest)
        if abs(p.x - mid.x) <= 0.22 * height and p.y <= mid.y
        and 0.05 * height <= p.z - lo.z <= 0.35 * height
        and dz[i] > 0.0005 * height
    }
    sampled = [p for p in face.data.polygons if not moving.isdisjoint(p.vertices)]
    if not sampled:
        return {**report, "reason": "no_lower_face_aa_motion"}

    def span(points, polygon):
        z = [points[i].z for i in polygon.vertices]
        return max(z) - min(z)

    stretched = [p.index for p in sampled if span(opened, p) > max(0.006, 2.5 * span(rest, p))]
    report.update(status="sampled", sampled_faces=len(sampled), stretched_faces=len(stretched),
                  stretched_face_indices=stretched,
                  motion_bounds_m=[list(v) for v in bounds([rest[i] for i in moving])])
    peak = max(range(len(dz)), key=dz.__getitem__)
    if max(dz[i] for i in moving) < dz[peak]:
        report.update(status="inconclusive", reason="peak_motion_outside_mouth_region",
                      peak_vertex=peak, peak_position_m=list(rest[peak]))
    return report
