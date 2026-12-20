# SPDX-License-Identifier: GPL-3.0-or-later
"""Experimental anatomical correspondence for upright, Z-up VRM characters.

All dimensions below are fractions of local segment lengths. Donor data stays
in rest space. Query that space independently for each anatomical region.
"""
from __future__ import annotations

import bpy
import numpy as np
from mathutils import Vector, kdtree

SIDES = ("left", "right")
CORE = ("hips", "spine", "chest", "upperChest", "neck", "head")
ARM = ("Shoulder", "UpperArm", "LowerArm", "Hand")
LEG = ("UpperLeg", "LowerLeg", "Foot", "Toes")
NAMES = CORE + tuple(side + bone for side in SIDES for bone in ARM + LEG)


def _points(obj):
    return np.array([obj.matrix_world @ v.co for v in obj.data.vertices], dtype=float)


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def _length(v):
    size = float(np.linalg.norm(v))
    if not np.isfinite(size) or size < 1e-6:
        raise ValueError("Regional transfer requires finite, nonzero bone lengths")
    return size


def _validate(joints):
    for name in NAMES:
        if name not in joints or not np.isfinite(joints[name]).all():
            raise ValueError(f"Missing or invalid VRM joint: {name}")
    for side in SIDES:
        for chain in (ARM, LEG):
            for a, b in zip(chain, chain[1:]):
                _length(joints[side + a] - joints[side + b])
        levels = [joints[side + n][2] for n in ("Foot", "LowerLeg", "UpperLeg")]
        levels += [joints[n][2] for n in ("spine", "chest", "upperChest", "neck", "head")]
        if np.any(np.diff(levels) <= 1e-6):
            raise ValueError(f"Regional transfer needs an upright rest pose ({side})")
    if joints["leftUpperLeg"][0] <= joints["rightUpperLeg"][0]:
        raise ValueError("Expected character left at positive X")


def _donor(path):
    # Read an unlinked snapshot. No donor modifiers, objects or materials in the export.
    with bpy.data.libraries.load(path, link=False) as (_, data):
        data.objects = ["DonorArmature", "DonorBody"]
    arm, body = data.objects
    try:
        if arm is None or body is None:
            raise ValueError("Expected DonorArmature and DonorBody")
        joints = {b.name: np.array(arm.matrix_world @ b.head_local) for b in arm.data.bones}
        _validate(joints)
        columns = {g.index: NAMES.index(g.name) for g in body.vertex_groups if g.name in NAMES}
        weights = np.zeros((len(body.data.vertices), len(NAMES)))
        for v in body.data.vertices:
            for group in v.groups:
                if group.group in columns:
                    weights[v.index, columns[group.group]] = group.weight
        return joints, _points(body), weights
    finally:
        for obj in (body, arm):
            if obj is not None:
                bpy.data.objects.remove(obj, do_unlink=True)


def _posterior(points, joints, side):
    """Estimate the broad rear silhouette peak, excluding the centre and outer edge."""
    h = joints[side + "UpperLeg"]
    size = _length(h - joints[side + "LowerLeg"])
    section = (points - h) / size
    x, y, z = section.T
    band = (abs(x) < .08) & (abs(z) < .32) & (y > .08) & (y < .42)
    if band.sum() < 10:
        return None
    top = z[band & (y >= np.max(y[band]) - .018)]
    if len(top) < 3 or np.ptp(top) > .25 or abs(np.median(top)) > .22:
        return None
    return float(np.median(top))


def fit_hips(bones, points, donor, protected):
    """Conservative bilateral estimate. Preserve manual edits and ambiguous inputs."""
    target = {n: np.array(pair[0]) for n, pair in bones.items()}
    _validate(target)
    if any(side + "UpperLeg" in protected for side in SIDES):
        return bones, {"state": "explicit_correction"}
    if not len(points):
        return bones, {"state": "no_fixed_lower_body"}
    offsets = []
    for side in SIDES:
        src = _posterior(donor[1], donor[0], side)
        dst = _posterior(points, target, side)
        if src is None or dst is None:
            return bones, {"state": "insufficient_surface"}
        offsets.append(dst - src)
    if abs(offsets[0] - offsets[1]) > .06:
        return bones, {"state": "asymmetric_surface", "offset_fractions": offsets}
    fraction = float(np.clip(np.mean(offsets), -.15, .04))
    result = bones.copy()
    report = {"state": "estimated", "offset_fractions": offsets, "delta_z_m": {}}
    for side in SIDES:
        name = side + "UpperLeg"
        head, tail = bones[name]
        delta = fraction * _length(target[name] - target[side + "LowerLeg"])
        result[name] = head + Vector((0, 0, delta)), tail
        report["delta_z_m"][name] = delta
    return result, report


def _sample(points, weights, queries, radius, count=12):
    """Blend local samples in the allowed region only, preserving exact matches."""
    if len(points) == 0:
        raise ValueError("No weighted donor vertices in the requested body region")
    tree = kdtree.KDTree(len(points))
    for i, p in enumerate(points):
        tree.insert(p, i)
    tree.balance()
    out = np.empty((len(queries), weights.shape[1]))
    for i, q in enumerate(queries):
        hits = tree.find_n(q, min(count, len(points)))
        ids = [hit[1] for hit in hits]
        d = np.array([hit[2] for hit in hits])
        if d[0] < radius * 1e-5:
            out[i] = weights[ids[0]]
        else:
            factors = (d * d + radius * radius) ** -1.5
            out[i] = factors @ weights[ids] / factors.sum()
    return out


def _leg_coordinates(p, target, source, side, target_foot, source_foot):
    """Map offsets from each leg's own centreline and preserve foot-length fractions."""
    chain = [side + n for n in ("Foot", "LowerLeg", "UpperLeg")] + ["spine"]
    a, b = (np.array([j[n] for n in chain]) for j in (target, source))
    size = _length(b[1] - b[0]) / _length(a[1] - a[0])
    z = p[:, 2]
    q = np.empty_like(p, dtype=float)
    q[:, 2] = np.interp(z, a[:, 2], b[:, 2])
    for axis in (0, 1):
        delta = p[:, axis] - np.interp(z, a[:, 2], a[:, axis])
        q[:, axis] = np.interp(q[:, 2], b[:, 2], b[:, axis]) + size * delta
    if target_foot is not None and source_foot is not None:
        # Anchor low vertices by sole and toe extents. Fade to the ankle frame above it.
        lo, hi, floor = target_foot
        start, end, base = source_foot
        blend = _smooth(1 - (z - a[0, 2]) / (.22 * (a[1, 2] - a[0, 2])))
        q[:, 1] += blend * (np.interp(p[:, 1], [lo, hi], [start, end]) - q[:, 1])
        q[:, 2] += blend * (np.interp(z, [floor, a[0, 2]], [base, b[0, 2]]) - q[:, 2])
    return q


def _foot_extent(p, j, side):
    ankle = j[side + "Foot"]
    length = _length(ankle - j[side + "LowerLeg"])
    zone = p[(p[:, 2] < ankle[2]) & (abs(p[:, 0] - ankle[0]) < .3 * length)]
    if len(zone) < 3 or np.ptp(zone[:, 1]) < .12 * length:
        return None
    return float(zone[:, 1].min()), float(zone[:, 1].max()), float(zone[:, 2].min())


def _leg_sides(parts, lower, joints):
    """An inner thigh may cross the midplane. Keep unilateral leg parts together."""
    left, right = (joints[s + "UpperLeg"][0] for s in SIDES)
    mid = (left + right) / 2
    masks = []
    for part, is_leg in zip(parts, lower):
        x = part[:, 0]
        own = x >= mid
        if is_leg and len(x):
            # Require a clear majority and no surface near the opposite leg axis.
            share = own.mean()
            if share > .9 and x.min() > (right + mid) / 2:
                own[:] = True
            elif share < .1 and x.max() < (left + mid) / 2:
                own[:] = False
        masks.append(own)
    return np.concatenate(masks)


def _arm_coordinates(p, a, b, side):
    joint, elbow = side + "UpperArm", side + "LowerArm"
    v, u = a[elbow] - a[joint], b[elbow] - b[joint]
    rotation = Vector(v).rotation_difference(Vector(u)).to_matrix()
    return (p - a[joint]) @ np.array(rotation).T * (_length(u) / _length(v)) + b[joint]


def _torso_coordinates(p, a, b):
    def anchors(j):
        return np.array([(j["leftUpperLeg"] + j["rightUpperLeg"]) / 2] + [j[n] for n in CORE[1:]])
    x, y = anchors(a), anchors(b)
    q = np.empty_like(p)
    q[:, 2] = np.interp(p[:, 2], x[:, 2], y[:, 2])
    scale = _length(y[-2] - y[0]) / _length(x[-2] - x[0])
    for axis in (0, 1):
        delta = p[:, axis] - np.interp(p[:, 2], x[:, 2], x[:, axis])
        q[:, axis] = np.interp(q[:, 2], y[:, 2], y[:, axis]) + scale * delta
    return q


class RegionalTransfer:
    """Batch adjacent body pieces before pruning, leaving dedicated rig roles alone."""

    def __init__(self, path, meshes, bones, correction):
        self.source, self.points, self.weights = donor = _donor(path)
        lower = [_points(o) for o in meshes if o.get("acc_texture_group") == "lower_body"
                 and o.get("acc_physics_group", "fixed") == "fixed" and len(o.data.vertices)]
        self.lower = np.concatenate(lower) if lower else np.empty((0, 3))
        self.bones, estimate = fit_hips(bones, self.lower, donor, correction.get("bones", []))
        self.target = {n: np.array(pair[0]) for n, pair in self.bones.items()}
        _validate(self.target)
        self.report = {"hip_fit": estimate, "regions": {}, "foot_extent": {}}
        self.results = {}

    def _query(self, q, mask, allowed, length):
        w = self.weights * np.array([n in allowed for n in NAMES])
        total = w.sum(axis=1)
        valid = mask & (total > .1)
        return _sample(self.points[valid], w[valid] / total[valid, None], q, .014 * length)

    def prepare(self, objects, sleeves):
        if not objects:
            raise ValueError("Regional transfer found no body parts")
        parts = [_points(o) for o in objects]
        p = np.concatenate(parts)
        a, b = self.target, self.source
        x, _, z = p.T
        mid = (a["leftUpperLeg"][0] + a["rightUpperLeg"][0]) / 2
        ref_mid = (b["leftUpperLeg"][0] + b["rightUpperLeg"][0]) / 2
        lower = [o.get("acc_texture_group") == "lower_body" for o in objects]
        left_leg = _leg_sides(parts, lower, a)
        # Suppress conflicting thigh rotations across a continuous garment.
        # A separate inner thigh must instead rotate with the rest of its leg.
        cuts = np.cumsum([len(part) for part in parts])[:-1]
        separate = np.repeat(
            [is_leg and (mask.all() or not mask.any())
             for is_leg, mask in zip(lower, np.split(left_leg, cuts))],
            [len(part) for part in parts],
        )
        self.report["midplane_reassigned"] = int(np.count_nonzero(left_leg != (x >= mid)))
        core = _torso_coordinates(p, a, b)
        size = _length(b["neck"] - b["hips"])
        weights = self._query(core, self.points[:, 2] >= b["hips"][2] - .25 * size,
                              CORE + ("leftShoulder", "rightShoulder"), size)
        self.report["upper_arm_sleeves"] = []
        for side, sign in zip(SIDES, (1, -1)):
            own = (x >= mid) if sign > 0 else (x < mid)
            same = (self.points[:, 0] - ref_mid) * sign > 0
            h, k = side + "UpperLeg", side + "LowerLeg"
            leg = (left_leg if side == "left" else ~left_leg) & (z < a["spine"][2])
            if leg.any():
                feet = (_foot_extent(self.lower[(self.lower[:, 0] - mid) * sign > 0], a, side),
                        _foot_extent(self.points[same], b, side))
                self.report["foot_extent"][side] = all(v is not None for v in feet)
                q = _leg_coordinates(p[leg], a, b, side, *feet)
                allowed = CORE[:3] + tuple(side + n for n in LEG)
                w = self._query(q, same & (self.points[:, 2] <= b["chest"][2]), allowed,
                                _length(b[h] - b[k]))
                # Keep the garment centreline continuous across the two thigh fields.
                across = _smooth(abs(x[leg] - mid) / (.8 * abs(a[h][0] - mid)))
                height = (z[leg] - a[k][2]) / (a[h][2] - a[k][2])
                shared = (1 - across) * w[:, NAMES.index(h)]
                removed = shared * _smooth(height) ** 8
                w[:, NAMES.index(h)] -= removed
                w[:, NAMES.index("hips")] += removed
                # Blend across the midline of a joined hem without pinning it to the
                # pelvis during a squat. Do not blend the two leg shafts or feet.
                cross = .5 * (shared - removed) * _smooth((height - .25) / .22)
                cross[separate[leg]] = 0
                opposite = "rightUpperLeg" if side == "left" else "leftUpperLeg"
                w[:, NAMES.index(h)] -= cross
                w[:, NAMES.index(opposite)] += cross
                blend = _smooth((a["spine"][2] - z[leg]) / (a["spine"][2] - a[h][2]))
                weights[leg] += blend[:, None] * (w - weights[leg])
            self.report["regions"][side + "_leg"] = int(leg.sum())

            joint, elbow = side + "UpperArm", side + "LowerArm"
            axis = a[elbow] - a[joint]
            length = _length(axis)
            along = (p - a[joint]) @ axis / (length * length)
            # A full separate sleeve owns the arm. A wristband alone does not.
            covered = any(np.min(np.linalg.norm(surface - a[elbow], axis=1)) < .42 * length
                          for surface in sleeves[side] if len(surface))
            if covered:
                self.report["upper_arm_sleeves"].append(side)
            # In an A pose the chest can be as close to the arm axis as the deltoid.
            # Prefer a separate arm surface when it spans the upper arm up to the elbow.
            arm = np.zeros(len(p), dtype=bool)
            cursor = 0
            for part in parts:
                sl = slice(cursor, cursor + len(part))
                cursor += len(part)
                if covered or not len(part) or not own[sl].any():
                    continue
                lateral = sign * (part[:, 0] - a[joint][0]) / length
                if np.min(np.linalg.norm(part - a[elbow], axis=1)) > .36 * length:
                    continue
                if own[sl].all() and lateral.min() > -.32 and along[sl].max() > .65:
                    arm[sl] = True
                else:
                    arm[sl] = (lateral > .1) & (along[sl] > -.22) & (along[sl] < 1.15)
            arm &= own & (z > a["spine"][2])
            if arm.any():
                q = _arm_coordinates(p[arm], a, b, side)
                allowed = CORE + tuple(side + n for n in ARM)
                weights[arm] = self._query(q, same & (self.points[:, 2] > b["chest"][2]),
                                           allowed, _length(b[elbow] - b[joint]))
            self.report["regions"][side + "_arm"] = int(arm.sum())
            dist = np.linalg.norm(p - a[joint], axis=1) / length
            zone = own & (dist < .9)
            if zone.any():
                weights[zone] = _smooth_socket(p[zone], weights[zone], length, dist[zone])

        if (not np.isfinite(weights).all() or weights.min() < -1e-7
                or not np.allclose(weights.sum(axis=1), 1, atol=1e-5)):
            raise ValueError("Invalid regional skin weights")
        self.results = dict(zip((o.name for o in objects), np.split(weights, cuts)))
        self.report["meshes"] = list(self.results)

    def apply(self, obj):
        obj.vertex_groups.clear()
        groups = [obj.vertex_groups.new(name=n) for n in NAMES]
        for i, row in enumerate(self.results[obj.name]):
            for col in np.flatnonzero(row > 1e-5):
                groups[col].add([i], float(row[col]), "REPLACE")


def _smooth_socket(points, weights, length, distances):
    """Share weights across nearby shoulder seams with a compact, scale-relative kernel."""
    tree = kdtree.KDTree(len(points))
    for i, p in enumerate(points):
        tree.insert(p, i)
    tree.balance()
    out = weights.copy()
    sigma = .16 * length
    for i, p in enumerate(points):
        hits = tree.find_range(p, 3 * sigma)
        ids = [hit[1] for hit in hits]
        kernel = np.exp(-.5 * (np.array([hit[2] for hit in hits]) / sigma) ** 2)
        mean = kernel @ weights[ids] / kernel.sum()
        out[i] += _smooth((.9 - distances[i]) / .3) * (mean - out[i])
    return out
