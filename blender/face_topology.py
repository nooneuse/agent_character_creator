# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender helpers for an Agent-authored face. All coordinates use the same frame.

Supply ordered contact loops and matching corner landmarks. Nothing here guesses
a face from a part name, changes the reference, or implicitly welds UV seams.
"""
from bisect import bisect_right
from math import ceil, isfinite
from random import Random

from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _points(values, minimum=2):
    points = [Vector(p) for p in values]
    if len(points) < minimum or any(len(p) != 3 or not all(map(isfinite, p)) for p in points):
        raise ValueError("Supply finite 3D points in contact order")
    if any(a == b for a, b in zip(points, points[1:])):
        raise ValueError("Remove consecutive duplicates before building a strip")
    return points


def _arc(points, segments):
    length = [0.0]
    for a, b in zip(points, points[1:]):
        length.append(length[-1] + (b - a).length)
    out = [points[0].copy()]
    for i in range(1, segments):
        t = length[-1] * i / segments
        j = bisect_right(length, t) - 1
        out.append(points[j].lerp(points[j+1], (t - length[j]) / (length[j+1] - length[j])))
    return out + [points[-1].copy()]


def paired_rims(upper, lower, segments, closure=0.5):
    """Resample two corner-to-corner arcs, returning a common *trial* closing curve."""
    if segments < 2 or not 0 <= closure <= 1:
        raise ValueError("Check segment count and closure fraction")
    a, b = (_arc(_points(row), segments) for row in (upper, lower))
    if a[0] != b[0] or a[-1] != b[-1]:
        raise ValueError("Match both corner anchors and arc orientation first")
    return a, b, [u.lerp(v, closure) for u, v in zip(a, b)]


def bridge(rows, *, closed=True):
    """Join nested rings or open rows without moving any supplied contact point.

    Spread one-sided steps evenly over unequal rows. Align index 0 and winding
    before calling. Split at landmarks and use open strips for extra anchors.
    """
    rings = [_points(row, 3 if closed else 2) for row in rows]
    if len(rings) < 2 or any(row[0] == row[-1] for row in rings):
        raise ValueError("Supply at least two rows without repeating the first point")
    points = [p for row in rings for p in row]
    faces, offset = [], 0
    for a, b in zip(rings, rings[1:]):
        m, n = len(a) - int(not closed), len(b) - int(not closed)
        i = j = 0
        steps = max(m, n)
        for k in range(1, steps + 1):
            u, v = round(k*m/steps), round(k*n/steps)
            face = [offset + i % len(a)]
            if u != i:
                face.append(offset + u % len(a))
            base = offset + len(a)
            if v != j:
                face.append(base + v % len(b))
            face.append(base + j % len(b))
            if any(points[x] == points[y] for x, y in zip(face, face[1:] + face[:1])):
                raise ValueError("Coincident rows. Exclude shared corners from the bridge")
            faces.append(tuple(face))
            i, j = u, v
        offset += len(a)
    return points, faces


def _surface(obj):
    mesh = obj.data
    mesh.calc_loop_triangles()
    vertices = [obj.matrix_world @ v.co for v in mesh.vertices]
    triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
    if not triangles:
        raise ValueError("No triangles on " + obj.name)
    return BVHTree.FromPolygons(vertices, triangles, all_triangles=True), vertices, triangles


def deviation(original, candidate, samples=10000, seed=0):
    """Bidirectional area sampling on matching mesh objects. Distances in scene units."""
    if samples < 1:
        raise ValueError("Positive sample count required")
    a, b = _surface(original), _surface(candidate)

    def measure(src, dst):
        _, vertices, indices = src
        rng = Random(seed)
        weights = []
        for i, j, k in indices:
            weights.append((vertices[j]-vertices[i]).cross(vertices[k]-vertices[i]).length)
        distances = []
        for i, j, k in rng.choices(indices, weights=weights, k=samples):
            u, v = rng.random(), rng.random()
            if u + v > 1:
                u, v = 1-u, 1-v
            point = vertices[i]*(1-u-v) + vertices[j]*u + vertices[k]*v
            distances.append(dst[0].find_nearest(point)[3])
        distances.sort()
        return dict(mean=sum(distances)/samples, p95=distances[ceil(samples*.95)-1], maximum=distances[-1])

    return dict(before_to_after=measure(a, b), after_to_before=measure(b, a))


def replace_parts(source, output, edits):
    """Write new local glTF triangles into a fresh static GLB, preserving all other meshes.

    edits maps raw node names to (xyz, triangle indices, attributes). An explicit
    attribute dict preserves authored UV/normal seams. None requests nearest
    surface transfer on a single continuous patch.
    """
    import numpy as np
    from blender.reduce_parts import Model, surface, transfer

    if not edits or output.exists():
        raise ValueError("Supply edits and a fresh scratch output")
    model = Model(source)
    updates = {}
    for name, (vertices, triangles, attributes) in edits.items():
        node = model.nodes[name]
        primitives = model.doc["meshes"][node["mesh"]]["primitives"]
        if len(primitives) != 1 or "skin" in node:
            raise ValueError("Expected one static primitive per edited node")
        prim = primitives[0]
        if prim.get("targets") or prim.get("extensions") or prim.get("mode", 4) != 4:
            raise ValueError("Unsupported primitive")
        xyz = np.asarray(vertices, dtype="<f4")
        faces = np.asarray(triangles)
        if (xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all()
                or faces.ndim != 2 or faces.shape[1] != 3 or faces.dtype.kind not in "iu"
                or not faces.size or faces.min() < 0 or faces.max() >= len(xyz)):
            raise ValueError("Invalid positions or indices")
        a, b, c = xyz[faces].transpose(1, 0, 2)
        if (np.linalg.norm(np.cross(b-a, c-a), axis=1) == 0).any():
            raise ValueError("Degenerate triangle")
        if attributes is None:
            v, f = model.geometry(prim)
            attributes = transfer(model, prim, v, f, xyz, surface(v, f))
        if set(attributes) != set(prim["attributes"]) - {"POSITION"}:
            raise ValueError("Missing or unexpected vertex attribute")
        for key, values in attributes.items():
            before = model.read(prim["attributes"][key])
            if (values.shape != (len(xyz), before.shape[1]) or values.dtype != before.dtype
                    or not np.isfinite(values).all()):
                raise ValueError("Invalid vertex attribute " + key)
        updates[name] = xyz, faces, attributes
    model.save(output, updates)
