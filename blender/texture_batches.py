# SPDX-License-Identifier: GPL-3.0-or-later
"""Export independent Stage 4 input GLBs from verified classified meshes."""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender.group_parts import _export_group_glb
from blender.texture_check import geometry, signature, triangles
from blender.render_preview import _import_glb_baked


def areas(groups):
    from blender.uv_inspection import measure
    from blender.texture_parts import Uncertain

    result = {}
    for spec in groups:
        try:
            tris, owners, keys = geometry(spec)
            if keys:
                result[spec["group"]] = {r["name"]: r["area_m2"] for r in measure(tris, owners, keys)}
        except (RuntimeError, OSError, ValueError, Uncertain):
            # An unmatched export should not suppress estimates for unrelated groups.
            continue
    return result


def run(folder):
    inputs = json.loads((folder / "input.json").read_bytes())
    if "measure" in inputs:
        (folder / "result.json").write_text(json.dumps(areas(inputs["measure"]), allow_nan=False))
        return
    tris, owners, keys = geometry(inputs)
    if not keys:
        raise ValueError("分类场景与分组 GLB 不一致")
    counts = {}
    for batch in inputs["batches"]:
        key = batch["group"]
        path = folder / f"{key}.glb"
        objects = [bpy.data.objects[name] for name in batch["parts"]]
        _export_group_glb(objects, str(path))
        check = _import_glb_baked(str(path))
        returned = np.concatenate([triangles(obj) for obj in check])
        picked = np.isin(owners, [keys.index(name)+1 for name in batch["parts"]])
        if not np.array_equal(signature(returned), signature(tris[picked])):
            raise ValueError("分图导出后几何不一致")
        counts[key] = len(returned)
        for obj in check:
            bpy.data.objects.remove(obj, do_unlink=True)
    (folder / "result.json").write_text(json.dumps(counts))


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
