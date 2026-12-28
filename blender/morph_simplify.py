# SPDX-License-Identifier: GPL-3.0-or-later
"""Protect a common set of vertices across all sampled linear shape-key poses."""
import bmesh
import numpy as np
from mathutils.geometry import closest_point_on_tri

from blender.avatar_simplify import Surface


def coordinates(keys):
    result = np.empty((len(keys), len(keys[0].data), 3), dtype=np.float32)
    for block, out in zip(keys, result):
        block.data.foreach_get("co", out.ravel())
    return result


def compatible(obj, recipe):
    data = obj.data.shape_keys
    if not data or data.animation_data or not data.use_relative:
        return False
    keys = data.key_blocks
    return (list(keys.keys())[1:] == recipe["names"]
            and all(k.relative_key == keys[0] and not k.mute and not k.vertex_group and k.value == 0
                    for k in list(keys)[1:])
            and len(obj.data.vertices)*len(recipe["weights"]) <= 6_000_000)


def triangulate(mesh):
    """Use Blender's evaluated diagonals and copy loop normals by original corner."""
    if all(len(f.vertices) == 3 for f in mesh.polygons):
        return
    normals = [c.vector.copy() for c in mesh.corner_normals]
    lookup = {}
    for tri in mesh.loop_triangles:
        lookup[frozenset(tri.vertices)] = dict(zip(tri.vertices, tri.loops))
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bm.verts.ensure_lookup_table()
        faces = list(bm.faces)
        for tri in mesh.loop_triangles:
            src = faces[tri.polygon_index]
            if len(src.verts) == 3:
                continue
            dest = bm.faces.new([bm.verts[i] for i in tri.vertices], src)
            dest.material_index = src.material_index
            loops = {loop.vert: loop for loop in src.loops}
            for loop in dest.loops:
                loop.copy_from(loops[loop.vert])
        for f in faces:
            if len(f.verts) != 3:
                bm.faces.remove(f)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    mesh.update()
    if len(lookup) != len(mesh.polygons):
        raise ValueError("无法唯一定位三角面")
    custom = []
    for f in mesh.polygons:
        mapping = lookup.get(frozenset(f.vertices))
        if mapping is None:
            raise ValueError("三角化对角线与原件不符")
        custom.extend(normals[mapping[v]] for v in f.vertices)
    mesh.normals_split_custom_set(custom)


def unit_normals(poses, triangles):
    a, b, c = (poses[:, idx] for idx in zip(*triangles))
    cross = np.cross(b-a, c-a)
    return cross / np.maximum(np.linalg.norm(cross, axis=-1, keepdims=True), 1e-20)


class MorphSurface(Surface):
    def __init__(self, obj, shared, pins, recipe):
        self.keys = coordinates(obj.data.shape_keys.key_blocks)
        triangulate(obj.data)
        super().__init__(obj, shared, pins)
        if not np.array_equal(self.keys, coordinates(obj.data.shape_keys.key_blocks)):
            raise ValueError("三角化改变了形态键")
        base = self.keys[0]
        weights = np.asarray(recipe["weights"], dtype=np.float64)
        delta = (self.keys[1:] - base).reshape((len(weights[0]), -1))
        poses = base + (weights @ delta).reshape((len(weights), len(base), 3))
        self.poses = poses @ np.array(obj.matrix_world.to_3x3()).T
        if not np.isfinite(self.poses).all():
            raise ValueError("形态键坐标无效")
        # Dimensionless budget relative to this patch, in world coordinates.
        self.limit = .002 * np.linalg.norm(np.ptp(self.poses[0], axis=0))
        self.witnesses = {}
        self.peak = (0., 0)
        self.labels = recipe["labels"]

    def check(self, i, j, updates):
        reason = super().check(i, j, updates)
        if reason:
            return reason
        before = unit_normals(self.poses, [self.faces[fid] for fid in updates])
        after = unit_normals(self.poses, list(updates.values()))
        if (np.any(np.sum(before*after, axis=2) < .90) or
                np.any(np.sum(after[:1]*after, axis=2) <= 0)):
            return "pose-flip"

        # Re-test every displaced sample whenever its supporting triangle
        # changes again. A sequence of cheap edits must not accumulate drift.
        samples = {i}
        for fid in self.ring[i]:
            samples.update(self.witnesses.get(fid, ()))
        placed = {}
        peak = self.peak
        for sample in sorted(samples):
            error, fid, frame = self.fit(sample, updates)
            if error > self.limit:
                return "pose-error"
            peak = max(peak, (error, frame))
            placed.setdefault(fid, set()).add(sample)
        for fid in self.ring[i]:
            self.witnesses.pop(fid, None)
        self.witnesses.update(placed)
        self.peak = peak
        return ""

    def fit(self, sample, updates):
        """Keep the same barycentric coordinates at every pose, including Basis."""
        point = self.points[sample]
        def distance(item):
            a, b, c = (self.points[v] for v in item[1])
            return (point - closest_point_on_tri(point, a, b, c)).length_squared
        fid, face = min(updates.items(), key=distance)
        a, b, c = (self.points[v] for v in face)
        p = closest_point_on_tri(point, a, b, c)
        cross = (b-a).cross(c-a)
        u = (b-p).cross(c-p).dot(cross) / cross.length_squared
        v = (c-p).cross(a-p).dot(cross) / cross.length_squared
        predicted = self.poses[:, face[0]]*u + self.poses[:, face[1]]*v + self.poses[:, face[2]]*(1-u-v)
        errors = np.linalg.norm(predicted - self.poses[:, sample], axis=1)
        frame = int(errors.argmax())
        return float(errors[frame]), fid, frame

    def apply(self, obj):
        indices = super().apply(obj)
        keys = obj.data.shape_keys.key_blocks
        # BMesh can propagate Basis deltas to relative keys during compaction.
        # Recopy the exact surviving rows, including keys with a nonzero offset.
        expected = self.keys[:, indices]
        for key, rows in zip(keys, expected):
            key.data.foreach_set("co", rows.ravel())
        if not np.array_equal(expected, coordinates(keys)):
            raise ValueError("形态键顶点来源不符 · " + obj.name)
        return indices
