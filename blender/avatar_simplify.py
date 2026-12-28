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


def uv_area(chart, face):
    a, b, c = (chart[k] for k in face)
    return (b-a).cross(c-a)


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


def unsupported(obj, *, morph=False):
    mesh = obj.data
    if mesh.users != 1 or any(m.type != 'ARMATURE' for m in obj.modifiers):
        return "共享网格或未支持的修改器"
    if (len(mesh.materials) > 1 and not morph) or mesh.color_attributes:
        return "多材质或顶点色"
    if (not morph and any(len(f.vertices) != 3 for f in mesh.polygons)) or any(e.is_loose for e in mesh.edges):
        return "非三角面或游离边"
    known = {"position", "sharp_edge", "sharp_face", "material_index", "custom_normal"}
    if any(not a.name.startswith(".") and a.name not in known and a.name not in mesh.uv_layers
           for a in mesh.attributes):
        return "自定义属性"
    if mesh.shape_keys and not morph:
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
        self.contact = {i for i, p in enumerate(self.points) if world_key(obj.matrix_world @ p) in shared}
        self.pins.update(self.contact)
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
        if len(mesh.materials) > 1:
            # Neither endpoint may cross a boundary between skin and mouth.
            self.split.update(i for i, ring in self.ring.items()
                              if len({mesh.polygons[f].material_index for f in ring}) > 1)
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

    def check(self, i, j, updates):
        # A new shared edge requires two coincident endpoints. Do not create
        # one even when each piece separately remains manifold.
        if j in self.contact:
            return "contact"
        # A continuous UV fan with a fixed boundary and consistent triangle
        # orientation covers exactly the same region after retriangulation.
        # Reject folded charts and bound local area distortion separately.
        for chart in self.uv:
            if self.adjacent(i) & self.split:
                return "seam"
            areas = [uv_area(chart, self.faces[fid]) for fid in self.ring[i]]
            if min(areas) <= 1e-14 and max(areas) >= -1e-14:
                return "uv-fold"
            for fid, face in updates.items():
                ratio = uv_area(chart, face) / uv_area(chart, self.faces[fid])
                if not .125 <= ratio <= 8:
                    return "uv-coverage"
        for fid, face in updates.items():
            before = normal(self.points, self.faces[fid])
            after = normal(self.points, face)
            if (after.length_squared < 1e-24 or before.length_squared < 1e-24 or
                    before.normalized().dot(after.normalized()) < .88):
                return "normal"
        return ""

    def collapse(self, i, j):
        common = self.ring[i] & self.ring[j]
        if len(common) != 2 or len(self.adjacent(i) & self.adjacent(j)) != 2:
            return "link"
        updates = {fid: tuple(j if k == i else k for k in self.faces[fid])
                   for fid in self.ring[i] - common}
        occupied = {frozenset(self.faces[fid]) for fid in self.ring[j] - common}
        if not updates or any(frozenset(f) in occupied for f in updates.values()):
            return "duplicate"
        reason = self.check(i, j, updates)
        if reason:
            return reason
        affected = self.adjacent(i)
        for fid in common:
            for v in self.faces.pop(fid):
                self.ring[v].remove(fid)
        self.faces.update(updates)
        self.ring[j].update(updates)
        self.ring[i].clear()
        self.versions[i] += 1
        for v in affected:
            self.schedule(v)
        return ""

    def reduce(self, target):
        while self.queue and len(self.faces) >= target + 2:
            _, i, j, version = heappop(self.queue)
            if self.versions[i] != version:
                continue
            reason = self.collapse(i, j)
            if reason:
                self.rejected[reason] += 1
        return len(self.faces)

    def apply(self, obj):
        """Keep original BMVerts (including deform and shape layers) and loop provenance."""
        import bmesh
        mesh = obj.data
        bm = bmesh.new()
        try:
            bm.from_mesh(mesh)
            bm.verts.ensure_lookup_table()
            verts = list(bm.verts)
            mapping = {v: i for i, v in enumerate(verts)}
            old_faces = list(bm.faces)
            normals = {}
            for fid, f in enumerate(old_faces):
                if self.faces.get(fid) == self.original[fid]:
                    normals[f] = self.loop_normals[3*fid:3*fid+3]
                else:
                    bm.faces.remove(f)
            for fid, tri in self.faces.items():
                if self.original[fid] == tri:
                    continue
                f = bm.faces.new([verts[v] for v in tri])
                f.material_index = mesh.polygons[fid].material_index
                f.smooth = mesh.polygons[fid].use_smooth
                for loop, v in zip(f.loops, tri):
                    for chart, layer in zip(self.uv, mesh.uv_layers):
                        loop[bm.loops.layers.uv[layer.name]].uv = chart[v]
                normals[f] = [self.normals[v] for v in tri]
            for e in list(bm.edges):
                if not e.link_faces:
                    bm.edges.remove(e)
            for i, v in enumerate(verts):
                if not self.ring[i]:
                    bm.verts.remove(v)
            indices = [mapping[v] for v in bm.verts]
            custom = [n for f in bm.faces for n in normals[f]]
            bm.to_mesh(mesh)
            mesh.update()
            if len(mesh.polygons) != len(self.faces) or len(indices) != len(mesh.vertices):
                raise ValueError("网格回读不符")
            mesh.normals_split_custom_set(custom)
            for v, i in zip(mesh.vertices, indices):
                if (v.co != self.points[i] or
                        {g.group: g.weight for g in v.groups} != self.weights[i]):
                    raise ValueError("顶点或蒙皮来源不符")
            return indices
        finally:
            bm.free()
