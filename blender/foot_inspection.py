# SPDX-License-Identifier: GPL-3.0-or-later
"""Local vertical samples through the forefoot. No shoe labels or rig edits."""

import numpy as np


def _low_triangles(meshes, ceiling):
    chunks = []
    for obj in meshes:
        mesh = obj.data
        if not mesh.loop_triangles:
            continue
        local = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        mesh.vertices.foreach_get("co", local.ravel())
        matrix = np.asarray(obj.matrix_world)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        if world[:, 2].min() > ceiling:
            continue
        indices = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
        mesh.loop_triangles.foreach_get("vertices", indices.ravel())
        chunks.append(world[indices[world[indices, 2].min(axis=1) <= ceiling]])
    return np.concatenate(chunks) if chunks else np.empty((0, 3, 3))


def _column(faces, x, y, ceiling, height):
    # Barycentric interpolation in XY. Shared edges can give duplicate hits.
    a, b, c = faces.transpose(1, 2, 0)
    u, v = b - a, c - a
    dx, dy = x - a[0], y - a[1]
    det = u[0] * v[1] - v[0] * u[1]
    det[np.abs(det) < 1e-14 * height ** 2] = np.nan
    s = (dx * v[1] - dy * v[0]) / det
    t = (dy * u[0] - dx * u[1]) / det
    z = a[2] + s * u[2] + t * v[2]
    hits = np.sort(z[(s >= -1e-7) & (t >= -1e-7) & (s + t <= 1.0000001) & (z <= ceiling)])
    return hits[np.r_[True, np.diff(hits) > height * .0002]] if len(hits) else hits


def _sample(faces, foot, toes, height):
    x, y, pivot = toes["head"]
    tip = toes["tail"][2]
    flags, limits = [], []
    result = dict(pivot_m=pivot, tip_m=tip, flags=flags, limitations=limits)
    # A reference plane, independent of stray geometry, hanging accessories and stilts.
    tolerance = .002 * height
    if tip < -.0005 * height:
        flags.append("tip_below_ground")
    ceiling = foot["head"][2] + .025 * height
    if np.linalg.norm(np.subtract(foot["head"][:2], (x, y))) < .015 * height:
        limits.append("near_ankle")
    d = height * .003
    rays = [_column(faces, x + i, y + j, ceiling, height)
            for i, j in ((0, 0), (d, 0), (-d, 0), (0, d), (0, -d))]
    pairs = [(r[0], r[-1]) for r in rays if len(r) >= 2]
    result["sample_hits"] = list(map(len, rays))
    if len(rays[0]) < 2 or len(pairs) < 4:
        limits.append("insufficient_surface")
        return result
    lower, upper = np.median(pairs, axis=0)
    result.update(lower_m=float(lower), upper_m=float(upper))
    if any(len(r) > 2 for r in rays):
        limits.append("multiple_layers")
    if upper - lower > .065 * height:
        limits.append("tall_section")
    if np.ptp(pairs, axis=0).max() > .01 * height:
        limits.append("uneven_surface")
    if pivot > upper + tolerance:
        flags.append("pivot_above_upper")
    if pivot < lower - tolerance:
        flags.append("pivot_below_sole")
    return result


def inspect_feet(meshes, report):
    height = report["height_m"]
    versions = {k: report[k] for k in ("raw", "corrected") if k in report}
    ceiling = max([0.] + [r["head"][2] for bones in versions.values()
                          for name, r in bones.items() if name.endswith("Foot")]) + .025 * height
    faces = _low_triangles(meshes, ceiling)
    result = {}
    for version, bones in versions.items():
        result[version] = {}
        for side in ("left", "right"):
            foot, toes = bones.get(side + "Foot"), bones.get(side + "Toes")
            if not foot or not toes:
                result[version][side] = dict(flags=[], limitations=["missing_chain"])
                continue
            sample = result[version][side] = _sample(faces, foot, toes, height)
            if sample["flags"]:
                toes["flags"].extend(sample["flags"])
                if toes["severity"] == "ok":
                    toes["severity"] = "review"
    return result
