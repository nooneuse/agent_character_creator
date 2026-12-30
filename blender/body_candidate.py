# SPDX-License-Identifier: GPL-3.0-or-later
"""Reversibly test one anatomical field across adjoining source meshes."""
import json
import sys
from pathlib import Path

import bpy
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender import assemble, joint_candidate, rig_plan


def close(a, b):
    return a.keys() == b.keys() and all(abs(a[k]-b[k]) < 1e-6 for k in a)


def exported(weights):
    # The add-on omits very small influences before normalisation.
    kept = {k: v for k, v in weights.items() if v >= 1e-4}
    return {k: v/sum(kept.values()) for k, v in kept.items()}


def object_for(name, arm):
    obj = bpy.context.scene.objects.get(name)
    if (not obj or obj.type != "MESH" or obj.find_armature() != arm or not obj.visible_get()
            or obj.library or obj.data.library or obj.data.users != 1 or obj.mode != "OBJECT"):
        raise ValueError("无法唯一确认可编辑的独立网格")
    return obj


def resolve(obj, arm, rows, allowed):
    points = rig_plan._points(obj)
    tree = KDTree(len(points))
    for index, point in enumerate(points):
        tree.insert(point, index)
    tree.balance()
    targets = {}
    for row in rows:
        x, y, z = row["bindM"]
        before, after = row["before"], row["after"]
        candidates = tree.find_range((1000*x, -1000*z, 1000*y), .001)
        matched = False
        for _, index, _ in candidates:
            old = rig_plan._weights(obj, index)
            if not close(before, old) and not close(before, exported(old)):
                continue
            # VRM splits a vertex at UV seams. Only identical source rows
            # at the same position can share a change. Preserve all weights
            # outside the specified role set, including sub-export weights.
            matched = True
            values = {k: v for k, v in old.items() if k not in allowed or (v < 1e-4 and k not in after)}
            total = sum(v for k, v in old.items() if k not in values)
            mass = sum(v for k, v in after.items() if k in allowed)
            if not total or not mass:
                raise ValueError("候选缺少允许的骨骼")
            values.update({k: v*total/mass for k, v in after.items() if k in allowed})
            if not close(after, exported(values)) or (index in targets and not close(targets[index], values)):
                raise ValueError("候选与原场景的有效权重或同位点不符")
            for name in (old.keys() | values.keys()) & allowed:
                group = obj.vertex_groups.get(name)
                if not group or not arm.data.bones.get(name) or group.lock_weight:
                    raise ValueError("骨骼或可写顶点组缺失")
            targets[index] = values
        if not matched:
            raise ValueError("找不到位置、权重同时匹配的顶点")
    return targets


def main(original, folder):
    request = json.loads((folder / "request.json").read_bytes())
    parts, allowed = request["parts"], set(request["allowed"])
    if not 1 <= len(parts) <= 4 or not 0 < sum(map(len, parts.values())) <= 4096 or len(allowed) not in (2, 4):
        raise ValueError("试验越界")
    if not assemble._ensure_vrm_addon_enabled():
        raise RuntimeError("需要本机 VRM 插件")
    _, arm = joint_candidate.open_rig(original, next(iter(parts)))
    joint_candidate.export(folder / "control.vrm", arm)
    _, arm = joint_candidate.open_rig(original, next(iter(parts)))
    changes = {name: resolve(object_for(name, arm), arm, rows, allowed) for name, rows in parts.items()}
    if sum(map(len, changes.values())) > 4096:
        raise ValueError("同位点展开超出上限")
    for name, targets in changes.items():
        obj = object_for(name, arm)
        for index, values in targets.items():
            for bone in (rig_plan._weights(obj, index).keys() | values.keys()) & allowed:
                group = obj.vertex_groups[bone]
                if bone in values:
                    group.add([index], values[bone], "REPLACE")
                else:
                    group.remove([index])
    blend, preview = folder / "work/character_vrm_ready.blend", folder / "exports/avatar_preview.vrm"
    blend.parent.mkdir()
    preview.parent.mkdir()
    bpy.context.preferences.filepaths.save_version = 0
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(blend), relative_remap=True):
        raise RuntimeError("未保存候选场景")
    _, arm = joint_candidate.open_rig(blend, next(iter(parts)))
    for name, targets in changes.items():
        obj = object_for(name, arm)
        for i, expected in targets.items():
            if not close(expected, rig_plan._weights(obj, i)):
                raise ValueError("场景回读权重不符")
    joint_candidate.export(preview, arm)
    (folder / "vertices.json").write_text(json.dumps({k: list(v) for k, v in changes.items()}), encoding="utf-8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[sys.argv.index("--")+1:]))
