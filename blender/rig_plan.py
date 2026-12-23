# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic, ordered rest-space edits. Only operates on a candidate scene."""
import heapq
import math
from collections import defaultdict

from mathutils import Vector, kdtree


def _require(condition, message):
    if not condition:
        raise ValueError("rig_plan: " + message)


def _number(x, lo, hi):
    _require(type(x) in (int, float) and lo <= x <= hi, f"expected a number in [{lo}, {hi}]")
    return x


def _vector(x, limit=100000):
    _require(isinstance(x, list) and len(x) == 3, "expected XYZ in mm")
    return Vector([_number(t, -limit, limit) for t in x])


def _points(obj):
    world = obj.matrix_world
    return [1000 * (world @ v.co) for v in obj.data.vertices]


def _links(obj, pts, bindings=None):
    links = defaultdict(set)
    # Keep UV duplicates in the same surface neighbourhood without welding.
    first = {}
    for i, p in enumerate(pts):
        key = tuple(round(t, 3) for t in p)
        if bindings is not None:
            key = key, tuple(sorted(bindings.get(i, {}).items()))
        j = first.setdefault(key, i)
        if i != j:
            links[i].add(j)
            links[j].add(i)
    for edge in obj.data.edges:
        i, j = edge.vertices
        links[i].add(j)
        links[j].add(i)
    return links


def _walk(links, pts, seeds, limit, allowed):
    dist = dict.fromkeys(seeds, 0.)
    queue = [(0., i) for i in seeds]
    heapq.heapify(queue)
    while queue:
        cost, i = heapq.heappop(queue)
        if cost > dist[i]:
            continue
        for j in links[i]:
            if j not in allowed:
                continue
            d = cost + (pts[i] - pts[j]).length
            if d <= limit and d < dist.get(j, math.inf):
                dist[j] = d
                heapq.heappush(queue, (d, j))
    return dist


def inventory(meshes):
    rows = []
    for obj in meshes:
        pts = _points(obj)
        links = _links(obj, pts)
        unseen = set(range(len(pts)))
        islands = []
        for seed in range(len(pts)):
            if seed not in unseen:
                continue
            ids = _walk(links, pts, [seed], math.inf, unseen)
            unseen.difference_update(ids)
            # These endpoints are executable box_mm inputs. Rounding inward drops boundary vertices.
            bounds = [[fn(pts[i][axis] for i in ids) for axis in range(3)] for fn in (min, max)]
            islands.append(dict(seed=seed, vertices=len(ids), box_mm=bounds))
        rows.append(dict(mesh=obj.name, texture=obj.get("acc_texture_group"),
                         physics=obj.get("acc_physics_group"), components=islands))
    return rows


def _weights(obj, i):
    return {obj.vertex_groups[g.group].name: g.weight for g in obj.data.vertices[i].groups if g.weight > 0}


def shoulder_transition(obj, side, arm, torsos):
    """Find a mixed sleeve cap supported by a sewn edge in the final rest mesh."""
    upper = arm.data.bones.get(side + "UpperArm")
    if not upper or not torsos:
        return set(), None
    world = arm.matrix_world
    pivot = 1000 * (world @ upper.head_local)
    length = (1000 * (world @ upper.tail_local) - pivot).length
    if not length:
        return set(), None
    opposite = arm.data.bones.get("rightUpperArm" if side == "left" else "leftUpperArm")
    other = 1000 * (world @ opposite.head_local) if opposite else None
    pts = _points(obj)
    local = {i for i, pt in enumerate(pts) if (pt - pivot).length <= length * 2 / 3
             and (other is None or (pt - pivot).length < (pt - other).length)}
    chest = {"chest", "upperChest"}
    shoulder = {side + "Shoulder", side + "UpperArm"}
    mixed = {}
    for i in local:
        row = _weights(obj, i)
        active = {k for k, v in row.items() if v > 1e-4}
        if active & chest and active & shoulder and active <= chest | shoulder:
            mixed[i] = row
    if not mixed:
        return set(), None

    # A nearby surface or one accidental contact is insufficient. Require an
    # edge with matching final weights at both ends on the same fixed torso.
    links = _links(obj, pts, mixed)
    tree = kdtree.KDTree(len(mixed))
    for i in mixed:
        tree.insert(pts[i], i)
    tree.balance()
    unmatched = set()
    edges = defaultdict(set)
    for torso in torsos:
        matches = defaultdict(set)
        for j, pt in enumerate(_points(torso)):
            for _, i, _ in tree.find_range(pt, .01):  # millimetres
                row, ref = mixed[i], _weights(torso, j)
                if all(abs(row.get(k, 0) - ref.get(k, 0)) <= 1e-4 for k in row.keys() | ref.keys()):
                    matches[j].add(i)
                else:
                    unmatched.add(i)
        if not matches:
            continue
        for edge in torso.data.edges:
            a, b = edge.vertices
            if a in matches and b in matches:
                for i in matches[a]:
                    for j in links[i] & matches[b]:
                        if (pts[i] - pts[j]).length > .01:
                            edges[torso.name].add((i, j))
    sources, seeds = [], set()
    for name, pairs in edges.items():
        anchors = {k for i, j in pairs if i not in unmatched and j not in unmatched for k in (i, j)}
        if anchors:
            sources.append(name)
            seeds.update(anchors)
    if not seeds:
        return set(), None

    # Follow only a short, continuous blend of the same chest bone. Do not
    # cross an unmatched seam, an arm-only gap or another layer of cloth.
    accepted = set(mixed)
    for bone in chest:
        zone = {i for i, row in mixed.items() if row.get(bone, 0) > 1e-4}
        reached = _walk(links, pts, seeds & zone, .3 * length, zone - unmatched)
        accepted -= zone - reached.keys()
    return accepted, dict(vertices=len(accepted), seam_vertices=len(seeds), sources=sorted(sources),
                          bones=sorted(b for b in chest if any(mixed[i].get(b, 0) > 1e-4 for i in accepted)))


def _smooth_links(obj, pts):
    # A UV split has one surface neighbourhood. Count each neighbouring sample
    # once, without merging overlapping layers that have different bindings.
    first = {}
    roots = []
    for i, point in enumerate(pts):
        key = tuple(point), tuple(sorted(_weights(obj, i).items()))
        roots.append(first.setdefault(key, i))
    neighbours = defaultdict(set)
    for edge in obj.data.edges:
        a, b = (roots[i] for i in edge.vertices)
        if a != b:
            neighbours[a].add(b)
            neighbours[b].add(a)
    return [neighbours[root] for root in roots]


def _write(obj, i, row):
    positive = sorted(((k, v) for k, v in row.items() if v > 1e-7), key=lambda pair: (-pair[1], pair[0]))[:4]
    total = sum(v for k, v in positive)
    _require(total > 0, f"{obj.name} vertex {i} has no remaining influence")
    for g in [g.group for g in obj.data.vertices[i].groups]:
        obj.vertex_groups[g].remove([i])
    for bone, value in positive:
        group = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
        group.add([i], value / total, "REPLACE")


def _smooth(t):
    t = max(0., min(1., t))
    return t * t * (3 - 2*t)


def apply(steps, meshes, arm, protected=()):
    results = []
    objects = {o.name: o for o in meshes}
    def target(name):
        _require(isinstance(name, str) and name in objects, f"unknown mesh {name}")
        obj = objects[name]
        _require(name not in protected and obj.get("acc_texture_group") in ("upper_body", "lower_body", "accessories")
                 and obj.get("acc_physics_group", "fixed") == "fixed", f"protected mesh {name}")
        return obj

    for step in steps:
        _require(isinstance(step, dict), "expected operation object")
        mode = step.get("op")
        keys = {"bind": {"weights"}, "exclude": {"bones"}, "smooth": set(),
                "seam": {"source", "distance_mm"}, "shift": {"delta_mm"}}
        _require(isinstance(mode, str) and mode in keys, "unknown operation")
        _require(set(step) <= keys[mode] | {"op", "mesh", "box_mm", "seed", "radius_mm", "strength", "why"},
                 "unknown operation field")
        obj = target(step.get("mesh"))
        pts = _points(obj)
        strength = _number(step.get("strength", 1), .000001, 1)
        mask = dict.fromkeys(range(len(pts)), strength)
        if "box_mm" in step:
            box = step["box_mm"]
            _require(isinstance(box, list) and len(box) == 2, "expected box endpoints")
            lo, hi = map(_vector, box)
            mask = {i: strength for i, p in enumerate(pts) if all(a <= t <= b for a,t,b in zip(lo,p,hi))}
        if "seed" in step or "radius_mm" in step:
            seed = step.get("seed")
            _require(type(seed) is int and seed in mask, "invalid seed in selection")
            radius = _number(step["radius_mm"], .001, 100000) if "radius_mm" in step else math.inf
            dist = _walk(_links(obj, pts), pts, [seed], radius, mask)
            mask = {i: strength*_smooth(1-d/radius) for i,d in dist.items() if d < radius}
        if mode == "seam":
            source = target(step.get("source"))
            _require(source != obj, "seam needs distinct meshes")
            other = _points(source)
            tree = kdtree.KDTree(len(other))
            for j, pt in enumerate(other):
                tree.insert(pt, j)
            tree.balance()
            limit = _number(step.get("distance_mm"), .001, 100)
            pairs = {i: tree.find(pts[i]) for i in mask}
            mask = {i: a for i,a in mask.items() if pairs[i][2] <= limit}
        _require(mask, f"empty {mode} selection on {obj.name}")
        if mode == "bind":
            weights = step.get("weights")
            _require(isinstance(weights, dict) and 1 <= len(weights) <= 4 and
                     all(k in arm.data.bones for k in weights), "invalid bones")
            _require(abs(sum(_number(v, 0, 1) for v in weights.values())-1) < 1e-5, "weights must sum to one")
        if mode == "exclude":
            banned = step.get("bones")
            _require(isinstance(banned, list) and banned and all(isinstance(k, str) and k in arm.data.bones for k in banned),
                     "invalid exclusions")
        if mode == "shift":
            _require(not obj.data.shape_keys, "cannot shift a mesh with shape keys")
            delta = obj.matrix_world.inverted().to_3x3() @ (_vector(step.get("delta_mm"), 50) * .001)
        if mode == "smooth":
            links = _smooth_links(obj, pts)
        updates = {}
        for i, a in mask.items():
            if mode == "shift":
                obj.data.vertices[i].co += delta * a
                continue
            old = _weights(obj, i)
            if mode == "exclude":
                weights = {k: v for k,v in old.items() if k not in banned}
            if mode == "seam":
                weights = _weights(source, pairs[i][1])
            if mode == "smooth":
                weights = defaultdict(float)
                for j in sorted(links[i]):
                    for k, v in _weights(obj, j).items():
                        weights[k] += v
            total = sum(weights.values())
            _require(total > 0, f"empty target at {obj.name} vertex {i}")
            updates[i] = {k: (1-a)*old.get(k, 0)+a*weights.get(k, 0)/total for k in old.keys() | weights.keys()}
        for i, row in updates.items():
            _write(obj, i, row)
        obj.data.update()
        results.append(dict(mesh=obj.name, op=mode, selected=len(mask)))
    return results
