# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare static triangle occurrences, never weld, edit or export the input meshes."""

import json
import sys
from collections import defaultdict
from pathlib import Path

import bpy
import numpy as np
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from candidate_inspection import normal_report
from render_preview import _import_model


TOLERANCE = 2e-6  # fraction of longest source dimension
ANGLE = 30


def read(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _import_model(str(path))
    bpy.context.view_layer.update()
    points, normals, parts = [], [], []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or not obj.data.loop_triangles:
            continue
        mesh = obj.data
        matrix = np.asarray(obj.matrix_world)
        linear = matrix[:3, :3]
        xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        mesh.vertices.foreach_get("co", xyz.ravel())
        normal = np.zeros((len(mesh.loops), 3), dtype=np.float32)
        if len(mesh.corner_normals) == len(normal):
            mesh.corner_normals.foreach_get("vector", normal.ravel())
        world = xyz @ linear.T + matrix[:3, 3]
        normal = normal @ np.linalg.inv(linear) if np.linalg.det(linear) else np.zeros_like(normal)
        length = np.linalg.norm(normal, axis=1, keepdims=True)
        normal = np.divide(normal, length, out=np.zeros_like(normal), where=length > 0)
        step = -1 if np.linalg.det(linear) < 0 else 1
        tris = mesh.loop_triangles
        points.append(world[[tuple(t.vertices)[::step] for t in tris]])
        normals.append(normal[[tuple(t.loops)[::step] for t in tris]])
        stats, _ = normal_report(mesh)
        parts.append(dict(name=obj.name, count=len(tris), normals={k: stats[k] for k in
                          ("corners", "opposed", "grazing", "unknown", "custom")}))
    if not points:
        raise ValueError("No triangle meshes")
    return np.concatenate(points), np.concatenate(normals), parts


def align(source, target):
    # Test quarter turns around Z, preserving aspect ratio and handedness.
    # Include unchanged coordinates for exports with a removed extremity.
    a, ai = np.unique(source.reshape(-1, 3), axis=0, return_inverse=True)
    b, bi = np.unique(target.reshape(-1, 3), axis=0, return_inverse=True)
    unit = np.ptp(a, axis=0).max()
    extent = np.ptp(b, axis=0).max()
    if not (unit > 0 and extent > 0):
        raise ValueError("No spatial extent")
    center = (a.max(0) + a.min(0)) / 2
    a = (a - center) / unit
    tree = KDTree(len(a))
    for i, p in enumerate(a):
        tree.insert(p, i)
    tree.balance()
    sample = b[np.linspace(0, len(b)-1, min(len(b), 1024), dtype=int)]
    options = []
    for turn in range(4):
        x, y = [(1, 0), (0, 1), (-1, 0), (0, -1)][turn]
        rot = np.array([[x, y, 0], [-y, x, 0], [0, 0, 1]])
        for offset, size in [(((b.max(0) + b.min(0)) / 2) @ rot, extent), (center, unit)]:
            probe = (sample @ rot - offset) / size
            hits = sum(tree.find(p)[2] <= TOLERANCE for p in probe)
            options.append((hits, turn, rot, offset, size))
    hits, turn, rot, offset, size = max(options, key=lambda item: item[0])
    ambiguous = any(t != turn and n == hits for n, t, *_ in options)
    b = (b @ rot - offset) / size
    ids = []
    for i, p in enumerate(b):
        _, j, dist = tree.find(p)
        if dist > TOLERANCE:
            j = len(a) + i
        elif dist > 0 and len(tree.find_range(p, dist + 1e-10)) > 1:
            j = -1
        ids.append(j)
    # Splitting a seam can create several near-identical copies of one position.
    # Resolve ambiguity by whole triangle occurrence in pair_faces, not vertex count.
    ids = np.asarray(ids)
    ia = ai.reshape(-1, 3)
    ib = ids[bi.reshape(-1, 3)]
    return (a[ia], b[bi.reshape(-1, 3)], ia, ib, rot,
            dict(yaw=turn*90, scale=float(unit/size), hits=hits, samples=len(sample),
                 uncertain=ambiguous or hits < .5*len(sample)))


def pair_faces(a, b):
    # Canonical cyclic order retains winding. No arbitrary pairing of duplicate layers.
    groups = defaultdict(lambda: ([], []))
    flags = [np.zeros(len(ids), dtype=np.uint8) for ids in (a, b)]
    for side, ids in enumerate((a, b)):
        for i, (x, y, z) in enumerate(ids.tolist()):
            if min(x, y, z) < 0 or x == y or x == z or y == z:
                flags[side][i] = 3
                continue
            key = min((x, y, z), (y, z, x), (z, x, y))
            groups[key][side].append(i)
    pairs, surplus = [], [0, 0]
    for key, (left, right) in groups.items():
        if len(left) == len(right) == 1:
            pairs.append((left[0], right[0]))
        elif left and right:
            flags[0][left] = flags[1][right] = 3
            surplus[0] += max(0, len(left)-len(right))
            surplus[1] += max(0, len(right)-len(left))
        else:
            reverse = groups.get((key[0], key[2], key[1]))
            changed = reverse and ((left and not reverse[0]) or (right and not reverse[1]))
            flags[0][left] = flags[1][right] = 2 if changed else 1
    return np.array(pairs, dtype=int).reshape(-1, 2), flags, surplus


def compare(original, split):
    a, na, pa = original
    b, nb, pb = split
    a, b, ia, ib, rotation, alignment = align(a, b)
    nb = nb @ rotation
    pairs, flags, surplus = pair_faces(ia, ib)
    i, j = pairs.T
    # Reorder the actual face corners, not just unique positions at a UV seam.
    seq = ia[i].argsort(axis=1)
    other = ib[j].argsort(axis=1)
    rows = np.arange(len(i))[:, None]
    u, v = na[i][rows, seq], nb[j][rows, other]
    valid = (np.linalg.norm(u, axis=2) > 0) & (np.linalg.norm(v, axis=2) > 0)
    delta = np.degrees(np.arccos(np.clip((u*v).sum(axis=2), -1, 1)))
    delta[~valid] = -1
    peak = delta.max(axis=1)
    paired = [np.full(len(a), -1), np.full(len(b), -1)]
    paired[0][i], paired[1][j] = j, i
    angles = [np.full(len(a), -1.), np.full(len(b), -1.)]
    angles[0][i] = angles[1][j] = peak
    report = dict(alignment=alignment, tolerance=TOLERANCE, angle=ANGLE, matched=len(i),
                  changed_corners=int((delta >= ANGLE).sum()), unknown_corners=int((~valid).sum()))

    def counts(mask, degrees):
        return dict(unmatched=int((mask == 1).sum()), flipped=int((mask == 2).sum()),
                    ambiguous=int((mask == 3).sum()), changed=int((degrees >= ANGLE).sum()))

    buffers = []
    for side, (key, xyz, normals, parts) in enumerate([("source", a, na, pa), ("split", b, nb, pb)]):
        mask, degrees = flags[side], angles[side]
        offset = 0
        for part in parts:
            region = slice(offset, offset+part["count"])
            part.update(start=offset, **counts(mask[region], degrees[region]))
            offset += part["count"]
        # Distinguish cleanup of collinear faces from an unmatched visible patch.
        missing = xyz[mask == 1]
        edges = np.roll(missing, -1, axis=1) - missing
        base = np.linalg.norm(edges, axis=2).max(axis=1)
        area2 = np.linalg.norm(np.cross(edges[:, 0], edges[:, 1]), axis=1)
        thin = int((area2 <= TOLERANCE * base).sum())
        report[key] = dict(count=len(mask), parts=parts, duplicate_surplus=surplus[side], thin_unmatched=thin,
                           **counts(mask, degrees))
        # XYZ and normals in Three.js coordinates, then flag, peak angle and opposite triangle index.
        buf = np.empty((len(mask), 3, 9), dtype="<f4")
        buf[:, :, :3] = xyz[:, :, [0, 2, 1]] * [1, 1, -1]
        buf[:, :, 3:6] = normals[:, :, [0, 2, 1]] * [1, 1, -1]
        buf[:, :, 6] = mask[:, None]
        buf[:, :, 7] = degrees[:, None]
        buf[:, :, 8] = paired[side][:, None]
        buffers.append(buf)
    return report, buffers


if __name__ == "__main__":
    source, split, directory = sys.argv[sys.argv.index("--")+1:]
    out = Path(directory)
    report, buffers = compare(read(source), read(split))
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, allow_nan=False))
    with (out / "views.bin").open("wb") as f:
        for buf in buffers:
            buf.tofile(f)
