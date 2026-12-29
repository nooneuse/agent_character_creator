# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only control rows for the local hair review tool. Run inside Blender.

Paired with an explicitly supplied +Y-up GLB exported from this scene. These
are cage positions, not a claim about the evaluated subdivision surface.
"""
import hashlib
import json
import math
from pathlib import Path

import bpy

from .hair_modeling import _joint_rings
from .hair_sections import PROFILES, landmarks, profile_points


def _row(obj, indices):
    points = []
    for i in indices:
        x, y, z = obj.matrix_world @ obj.data.vertices[i].co
        if not all(map(math.isfinite, (x, y, z))):
            raise ValueError("Non-finite hair position")
        points.append((x, z, -y))
    return points


def _check_topology(mesh, blocks, closed):
    # Applied modifiers or a reordered mesh can have the right size with
    # unrelated rows. Include both sides of each shared branch seam.
    edges = {tuple(sorted(e.vertices)) for e in mesh.edges}
    expected = set()
    for block in blocks:
        for row in block:
            expected.update(tuple(sorted(pair)) for pair in zip(row, row[1:]))
            if closed:
                expected.add(tuple(sorted((row[-1], row[0]))))
        for before, after in zip(block, block[1:]):
            expected.update(tuple(sorted(pair)) for pair in zip(before, after))
    if edges != expected:
        raise ValueError("Control topology changed. Use selected exported edges instead.")


def _rings(start, stride, count):
    return [range(i, i+stride) for i in range(start, start+stride*count, stride)]


def _read(obj, block, form, **tags):
    order = {5: range(5), 8: (0, 7, 6, 5, 4, 2), 9: (0, 2, 4, 6, 8),
             # Both shoulders on each side of the crest, then the entire back.
             10: (0, 9, 8, 7, 6, 5, 4, 3, 2, 1),
             12: (0, 10, 9, 8, 6, 3)}[len(block[0])]
    rows = [_row(obj, (ring[j] for j in order)) for ring in block]
    return dict(node=obj.name, form=form, rows=rows, **tags)


def trace(obj, form):
    """Read a strand/sheet still in the vertex order created by hair_modeling."""
    if form not in ("lock", "sheet") or obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Use a lock or sheet mesh in Object Mode")
    profile = obj.data.get("acc_hair_profile", "standard")
    if profile != "standard" and form != "lock":
        raise ValueError("Check the hair cage profile and form")
    ring = None
    if profile in PROFILES or profile == "custom":
        source = profile
        if profile == "custom":
            coords = tuple(obj.data.get("acc_hair_points", ()))
            if len(coords) % 2:
                raise ValueError("Incomplete custom hair section")
            source = list(zip(coords[::2], coords[1::2]))
        transition = obj.data.get("acc_hair_transition")
        mirror = obj.data.get("acc_hair_mirror", False)
        preserve_size = obj.data.get("acc_hair_preserve_size", False)
        ring = profile_points(source, transition=transition, mirror=mirror, preserve_size=preserve_size)
        count = len(ring)
    elif profile in ("standard", "triangle", "bevel"):
        count = {"standard": 8, "triangle": 3, "bevel": 10}[profile] if form == "lock" else 5
    else:
        raise ValueError("Unknown hair profile")
    size = len(obj.data.vertices)
    if not 3 * count <= size <= 4096 * count or size % count:
        raise ValueError("Use 3 to 4096 complete control rows before subdivision")
    block = _rings(0, count, size//count)
    _check_topology(obj.data, [block], form == "lock")
    if ring:
        return dict(node=obj.name, form=form, profile=profile, transition=transition, mirror=mirror,
                    preserve_size=preserve_size,
                    perimeter=landmarks(ring), rows=[_row(obj, row) for row in block])
    if profile == "bevel":
        return _read(obj, block, form, profile=profile)
    if profile == "triangle":
        # Sample the same five front positions and one back point on the
        # actual three edges, without adding control vertices.
        def mid(a, b):
            return tuple((x+y)*.5 for x, y in zip(a, b))
        rows = []
        for ring in block:
            a, b, peak = _row(obj, ring)
            rows.append([a, mid(a, peak), peak, mid(peak, b), b, mid(a, b)])
        return dict(node=obj.name, form=form, rows=rows)
    return _read(obj, block, form)


def fork_traces(obj):
    """Sample a connected fork as three paths meeting at the split."""
    if obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Use a fork mesh in Object Mode")
    layout = obj.data.get("acc_fork_rows", ())
    if len(layout) != 4 or not all(type(n) is int for n in layout):
        raise ValueError("Expected the editable fork created by fork_from_edges")
    stride, n, a, b = layout
    closed = stride == 12
    child = 8 if closed else 5
    start = stride*n + int(closed)
    if (stride not in (9, 12) or not 3 <= n <= 4096 or not 2 <= a < 4096 or not 2 <= b < 4096
            or len(obj.data.vertices) != start + child*(a+b)):
        raise ValueError("Use an intact fork with at least three rows on the trunk")
    trunk = _rings(0, stride, n)
    first, second = _joint_rings(trunk[-1], stride*n if closed else None)
    blocks = [trunk, [first, *_rings(start, child, a)], [second, *_rings(start+child*a, child, b)]]
    _check_topology(obj.data, blocks, closed)
    return [_read(obj, block, "lock" if closed else "sheet", region=region)
            for block, region in zip(blocks, ("trunk", "first", "second"))]


def write_traces(path, glb, objects):
    """Call immediately after glTF export, with iterable (object, form) pairs."""
    bpy.context.view_layer.update()
    cages, seen = [], set()
    for obj, form in objects:
        if obj.name in seen:
            raise ValueError("Select each object only once")
        seen.add(obj.name)
        cages.extend(fork_traces(obj) if form == "fork" else [trace(obj, form)])
        if len(cages) > 128:
            raise ValueError("Select at most 128 paths, counting forks as three")
    if not cages:
        raise ValueError("Select at least one hair part")
    digest = hashlib.sha256()
    with Path(glb).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    data = dict(version=1, sha256=digest.hexdigest(), cages=cages)
    with Path(path).open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)
