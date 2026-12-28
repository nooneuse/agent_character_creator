# SPDX-License-Identifier: GPL-3.0-or-later
"""Worker for isolated scene/VRM pairs copied by Local Core."""
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender import assemble
from blender.avatar_simplify import Surface, contacts, unsupported
from blender.morph_simplify import MorphSurface, compatible


def simplify(objects, plan):
    shared = contacts(objects.values())
    report = {}
    active = {}
    originals = {}
    for name, target in plan["budgets"].items():
        obj = objects[name]
        before = len(obj.data.loop_triangles)
        if before != plan["counts"][name]:
            raise ValueError("场景与导出面数不匹配 · " + name)
        row = report[name] = dict(before=before, planned=target, actual=before)
        if before == target and name not in plan["auto"]:
            continue
        recipe = plan.get("morphs", {}).get(name)
        reason = unsupported(obj, morph=bool(recipe))
        if recipe and not compatible(obj, recipe):
            reason = "形态键顺序、驱动、相对关系或采样规模不支持"
        if reason:
            row["locked"] = reason
            continue
        pins = plan["pins"].get(name, [])
        if recipe:
            originals[name] = obj.data
            obj.data = obj.data.copy()
            surface = MorphSurface(obj, shared, pins, recipe)
            row["poses"] = len(recipe["weights"])
        else:
            surface = Surface(obj, shared, pins)
        surface.initialize()
        active[name] = surface
        row["actual"] = surface.reduce(target)
        row["pinned"] = len(surface.pins)
    # Only non-fixed parts may donate pairs. Prefer the lowest remaining cost.
    remaining = sum(r["actual"] for r in report.values()) - plan["planned"]
    donors = set(plan["auto"]) & active.keys()
    while remaining >= 2 and donors:
        donor = min(donors, key=lambda k: (active[k].queue[0][0] if active[k].queue else float("inf"), k))
        s, row = active[donor], report[donor]
        if row["actual"] <= 13 or s.reduce(row["actual"] - 2) == row["actual"]:
            donors.remove(donor)
        else:
            row["actual"] -= 2
            remaining -= 2
    for name, s in active.items():
        row = report[name]
        row["rejected"] = dict(s.rejected)
        if row["actual"] != row["before"]:
            s.apply(objects[name])
            if name in originals:
                row["peak_error"], index = s.peak
                row["peak_pose"] = s.labels[index]
                row["error_limit"] = float(s.limit)
                old = originals[name]
                old_name = old.name
                bpy.data.meshes.remove(old)
                objects[name].data.name = old_name
        elif name in originals:
            copy = objects[name].data
            objects[name].data = originals[name]
            bpy.data.meshes.remove(copy)
    return report


def main(directory):
    settings = json.loads((directory / "scratch/request.json").read_bytes())
    blend = directory / "files/work/character_vrm_ready.blend"
    vrm = directory / "files/exports/avatar_preview.vrm"
    if not assemble._ensure_vrm_addon_enabled():
        raise RuntimeError("需要 VRM 插件")
    bpy.ops.wm.open_mainfile(filepath=str(blend), use_scripts=False, load_ui=False)
    bpy.context.preferences.filepaths.save_version = 0
    scene = bpy.context.scene
    arm, = [o for o in scene.objects if o.type == "ARMATURE" and o.visible_get()]
    meshes = {obj.name: obj for obj in scene.objects if obj.type == "MESH" and obj.visible_get()}
    if meshes.keys() != settings["budgets"].keys():
        raise ValueError("场景分件与预览不符")
    report = simplify(meshes, settings)
    if not any(r["actual"] < r["before"] for r in report.values()):
        raise ValueError("保护范围内没有可安全移除的面")
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(blend)):
        raise RuntimeError("未保存场景")
    vrm.unlink()
    if 'FINISHED' not in bpy.ops.export_scene.vrm(filepath=str(vrm), export_invisibles=False,
                                                 export_only_selections=False, armature_object_name=arm.name,
                                                 ignore_warning=True):
        raise RuntimeError("未生成 VRM")
    check = directory / "files/work/vrm_preview_check.json"
    if check.is_file():
        from blender.expressions_vrm import _inspect_vrm_binary
        check.write_text(json.dumps(_inspect_vrm_binary(str(vrm))), encoding="utf-8")
    (directory / "scratch/result.json").write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
