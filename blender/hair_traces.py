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


def _row(obj, indices):
    points = []
    for i in indices:
        x, y, z = obj.matrix_world @ obj.data.vertices[i].co
        if not all(map(math.isfinite, (x, y, z))):
            raise ValueError("Non-finite hair position")
        points.append((x, z, -y))
    return points


def trace(obj, form):
    """Read a strand/sheet still in the vertex order created by hair_modeling."""
    if form not in ("lock", "sheet") or obj.type != "MESH" or obj.mode != "OBJECT":
        raise ValueError("Use a lock or sheet mesh in Object Mode")
    mesh = obj.data
    count = 8 if form == "lock" else 5
    size = len(mesh.vertices)
    if not 3 * count <= size <= 4096 * count or size % count:
        raise ValueError("Use 3 to 4096 complete control rows before subdivision")
    # Only read an intact sweep. Applied modifiers or a reordered mesh can
    # produce an equally divisible vertex count with unrelated row indices.
    edges = {tuple(sorted(e.vertices)) for e in mesh.edges}
    expected = {(i, i + count) for i in range(size - count)}
    expected.update((i, i + 1) for i in range(size) if (i + 1) % count)
    if form == "lock":
        expected.update((i, i + count - 1) for i in range(0, size, count))
    if edges != expected:
        raise ValueError("Control topology changed. Use selected exported edges instead.")
    order = (0, 7, 6, 5, 4, 2) if form == "lock" else range(count)
    rows = [_row(obj, (start + j for j in order)) for start in range(0, size, count)]
    return dict(node=obj.name, form=form, rows=rows)


def write_traces(path, glb, objects):
    """Call immediately after glTF export, with iterable (object, form) pairs."""
    bpy.context.view_layer.update()
    cages = [trace(obj, form) for obj, form in objects]
    if not 1 <= len(cages) <= 128 or len({c["node"] for c in cages}) != len(cages):
        raise ValueError("Select 1 to 128 uniquely named hair parts")
    digest = hashlib.sha256()
    with Path(glb).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    data = dict(version=1, sha256=digest.hexdigest(), cages=cages)
    with Path(path).open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)
