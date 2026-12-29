# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply one local, two-bone trial to a new scene. Never save the input."""
import json
import sys
from pathlib import Path

import bpy
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender import assemble, rig_plan


def open_rig(path, name):
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    arm, = [o for o in bpy.context.scene.objects if o.type == "ARMATURE" and o.visible_get()]
    obj = bpy.context.scene.objects.get(name)
    if (not obj or obj.type != "MESH" or not obj.visible_get() or obj.find_armature() != arm
            or obj.library or obj.data.library or obj.data.users != 1 or obj.mode != "OBJECT"):
        raise ValueError("场景中无法唯一定位独立的可编辑网格及骨架")
    return obj, arm


def export(path, arm):
    if path.exists() or 'FINISHED' not in bpy.ops.export_scene.vrm(
            filepath=str(path), export_invisibles=False, export_only_selections=False,
            armature_object_name=arm.name, ignore_warning=True):
        raise RuntimeError("无法从场景导出新的 VRM")


def transfer(obj, arm, request):
    source, dest = request["from"], request["to"]
    groups = obj.vertex_groups
    if (source == dest or not 2 <= len(request["edits"]) <= 128
            or any(not arm.data.bones.get(b) or not groups.get(b) or groups[b].lock_weight
                   for b in (source, dest))):
        raise ValueError("骨对、影响范围或顶点组锁定状态不允许试调")
    points = rig_plan._points(obj)
    tree = KDTree(len(points))
    for index, point in enumerate(points):
        tree.insert(point, index)
    tree.balance()

    # Export can reorder or split vertices. Resolve by world-space bind
    # position first, then check *all* positive groups before any write.
    updates = {}
    for row in request["edits"]:
        x, y, z = row["bindM"]
        matches = tree.find_range((1000*x, -1000*z, 1000*y), .01)
        if len(matches) != 1 or matches[0][1] in updates:
            raise ValueError("绑定位置缺失、重复或存在同位点")
        i = matches[0][1]
        old = rig_plan._weights(obj, i)
        step = row["fraction"]
        if (old.keys() != row["before"].keys() or any(abs(w-row["before"][b]) > 1e-6 for b, w in old.items())
                or not 0 < abs(step) <= .02 or (step < 0 and not request.get("coordinate"))
                or not all(2*abs(step) <= old[b]+1e-6 for b in (source, dest))):
            raise ValueError("原场景的骨骼或权重不符合本次试验")
        updates[i] = {**old, source: old[source]-step, dest: old[dest]+step}
    for i, values in updates.items():
        for bone in (source, dest):
            groups[bone].add([i], values[bone], "REPLACE")
    return updates


def main(original, folder):
    request = json.loads((folder / "request.json").read_bytes())
    if not assemble._ensure_vrm_addon_enabled():
        raise RuntimeError("需要本机 VRM 插件")
    obj, arm = open_rig(original, request["part"])
    export(folder / "control.vrm", arm)
    # Discard any side effects of the exporter before changing the copy.
    obj, arm = open_rig(original, request["part"])
    updates = transfer(obj, arm, request)
    blend = folder / "work/character_vrm_ready.blend"
    preview = folder / "exports/avatar_preview.vrm"
    blend.parent.mkdir()
    preview.parent.mkdir()
    bpy.context.preferences.filepaths.save_version = 0
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(blend), relative_remap=True):
        raise RuntimeError("未保存独立试验场景")
    obj, arm = open_rig(blend, request["part"])
    for i, expected in updates.items():
        actual = rig_plan._weights(obj, i)
        if actual.keys() != expected.keys() or any(abs(actual[b]-w) > 1e-7 for b, w in expected.items()):
            raise ValueError("重开试验场景后权重不符")
    export(preview, arm)
    (folder / "vertices.json").write_text(json.dumps(list(updates)), encoding="utf-8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[sys.argv.index("--")+1:]))
