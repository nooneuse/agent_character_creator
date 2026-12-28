# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative endpoint collapses on a triangle mesh, in Blender object space."""
from collections import Counter, defaultdict
from heapq import heappop, heappush


def edges(face):
    a, b, c = face
    return ((a, b), (b, c), (c, a))


def normal(points, face):
    a, b, c = (points[i] for i in face)
    return (b-a).cross(c-a)


def weight_delta(a, b):
    return sum(abs(a.get(k, 0) - b.get(k, 0)) for k in a.keys() | b.keys())


def world_key(point):
    return tuple(round(v, 7) for v in point)


def contacts(objects):
    """Coincident vertices across different meshes cannot move or disappear."""
    owners = {}
    shared = set()
    for obj in objects:
        matrix = obj.matrix_world
        for v in obj.data.vertices:
            key = world_key(matrix @ v.co)
            if owners.setdefault(key, obj.name) != obj.name:
                shared.add(key)
    return shared


def unsupported(obj):
    mesh = obj.data
    if mesh.users != 1 or any(m.type != 'ARMATURE' for m in obj.modifiers):
        return "共享网格或未支持的修改器"
    if len(mesh.materials) > 1 or mesh.color_attributes or mesh.has_custom_normals and not mesh.loops:
        return "多材质或顶点色"
    if any(len(f.vertices) != 3 for f in mesh.polygons) or any(e.is_loose for e in mesh.edges):
        return "非三角面或游离边"
    if mesh.shape_keys:
        return "形态键"
    return ""


class Surface:
    def __init__(self, obj, shared, pins):
        mesh = obj.data
        self.points = [v.co.copy() for v in mesh.vertices]
        self.weights = [{g.group: g.weight for g in v.groups} for v in mesh.vertices]
        self.faces = {f.index: tuple(f.vertices) for f in mesh.polygons}
        self.original = self.faces.copy()
        self.pins = set(pins)
        if any(not 0 <= i < len(self.points) for i in self.pins):
            raise ValueError("保护顶点越界 · " + obj.name)
        self.pins.update(i for i, p in enumerate(self.points) if world_key(obj.matrix_world @ p) in shared)
        self.ring = defaultdict(set)
        for fid, face in self.faces.items():
            for i in face:
                self.ring[i].add(fid)
        counts = Counter(tuple(sorted(e)) for f in self.faces.values() for e in edges(f))
        for e in mesh.edges:
            a, b = e.vertices
            if (counts[e.key] != 2 or e.use_seam or e.use_edge_sharp or
                    weight_delta(self.weights[a], self.weights[b]) > .35):
                self.pins.update((a, b))
        self.normals = {}
        self.uv = [{} for layer in mesh.uv_layers]
        self.split = set()
        self.loop_normals = [n.vector.copy() for n in mesh.corner_normals]
        for loop in mesh.loops:
            i, j = loop.vertex_index, loop.index
            n = self.loop_normals[j]
            if self.normals.setdefault(i, n).dot(n) < .9999:
                self.split.add(i)
            for chart, layer in zip(self.uv, mesh.uv_layers):
                uv = layer.data[j].uv.copy()
                if chart.setdefault(i, uv) != uv:
                    self.split.add(i)
        self.pins.update(self.split)
        self.queue = []
        self.versions = Counter()
        self.rejected = Counter()

    def adjacent(self, i):
        return {v for fid in self.ring[i] for v in self.faces[fid]} - {i}

    def score(self, i, j):
        d = self.points[i] - self.points[j]
        bend = max(0, 1 - self.normals[i].dot(self.normals[j]))
        weight = weight_delta(self.weights[i], self.weights[j])
        return d.length_squared * (1 + 40*bend + 20*weight) + 10*d.dot(self.normals[j])**2

    def schedule(self, i):
        self.versions[i] += 1
        if i in self.pins:
            return
        for j in self.adjacent(i) - self.split:
            heappush(self.queue, (self.score(i, j), i, j, self.versions[i]))

    def initialize(self):
        for i in self.ring:
            self.schedule(i)
