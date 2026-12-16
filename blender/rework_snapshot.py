# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare original editable data, without evaluating the modifier stack or saving."""
import hashlib
import json
import sys
from pathlib import Path

import bpy


def digest(rows):
    h = hashlib.sha256()
    for row in rows:
        h.update(repr(row).encode())
        h.update(b"\n")
    return h.hexdigest()


def matrix(value):
    return [list(row) for row in value]


def snapshot(path):
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    result = {key: {} for key in ("mesh", "skin", "skeleton", "expression", "material")}
    for obj in bpy.context.scene.objects:
        name = obj.name
        if obj.type == "ARMATURE":
            for bone in obj.data.bones:
                result["skeleton"][name + "/" + bone.name] = dict(
                    parent=bone.parent.name if bone.parent else None, rest=matrix(bone.matrix_local),
                    length=bone.length, deform=bone.use_deform, world=matrix(obj.matrix_world))
        if obj.type != "MESH":
            continue
        mesh = obj.data
        if name in result["mesh"]:
            raise ValueError("Ambiguous mesh name")
        result["mesh"][name] = dict(
            vertices=len(mesh.vertices), faces=len(mesh.polygons), transform=matrix(obj.matrix_world),
            topology=digest(tuple(f.vertices) for f in mesh.polygons),
            position=digest(tuple(v.co) for v in mesh.vertices),
            normal=digest(tuple(v.normal) for v in mesh.vertices))
        result["material"]["slots/" + name] = dict(
            slots=[slot.material.name if slot.material else None for slot in obj.material_slots],
            indices=digest(f.material_index for f in mesh.polygons),
            uv={layer.name: digest(tuple(d.uv) for d in layer.data) for layer in mesh.uv_layers})
        if obj.vertex_groups:
            names = [g.name for g in obj.vertex_groups]
            result["skin"][name] = dict(
                groups=sorted(names), weights=digest(
                    sorted((names[g.group], g.weight) for g in v.groups if g.weight) for v in mesh.vertices))
        if mesh.shape_keys:
            for key in mesh.shape_keys.key_blocks:
                result["expression"][name + "/" + key.name] = dict(
                    relative=key.relative_key.name, value=key.value, group=key.vertex_group,
                    position=digest(tuple(p.co) for p in key.data))
    return result


if __name__ == "__main__":
    original, copy, output = sys.argv[sys.argv.index("--") + 1:]
    Path(output).write_text(json.dumps([snapshot(original), snapshot(copy)], ensure_ascii=False))
