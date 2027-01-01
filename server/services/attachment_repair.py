# SPDX-License-Identifier: Apache-2.0
"""Build a scoped physics brief from the actual exported attachment chains."""
from __future__ import annotations

import json
import struct

from server.services import InvalidInput, history, skirt_weights

PREFERENCES = {
    "shape": ("造型优先", "优先保留轮廓、摆幅和飘逸感。允许短暂轻微穿插，处理持续或明显破坏造型的穿插。"),
    "balanced": ("自然平衡", "优先修正常用动作中肉眼明显的穿插，保留自然随动。快速动作中的短暂轻微接触可保留。"),
    "contact": ("碰撞优先", "尽量减少可见穿插，允许适度改变摆幅和轨迹。对比快速运动、反向和停下后的表现。"),
}


def _mounts(original, assembled):
    # Blender preserves the mount hierarchy but not GLB accPart extras. A package
    # contributes a new subtree directly under a humanoid bone (also in PR69).
    nodes = assembled["nodes"]
    old = {node.get("name") for node in original["nodes"]}
    roles = {v["node"]: k for k, v in assembled["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"].items()}
    parents = {j: i for i, n in enumerate(nodes) for j in n.get("children", [])}
    sb = assembled["extensions"].get("VRMC_springBone", {})
    mounts = {}
    seen = set()
    for spring in sb.get("springs", []):
        first = spring["joints"][0]["node"]
        name = spring.get("name") or nodes[first]["name"]
        if not isinstance(name, str) or not name.strip() or len(name) > 512 or name in seen or name == "*":
            return []
        seen.add(name)
        if nodes[first].get("name") in old:
            continue
        index, path = first, set()
        while index in parents and parents[index] not in roles:
            if index in path:
                return []
            path.add(index)
            index = parents[index]
        if parents.get(index) not in roles or nodes[index].get("name") in old:
            continue
        key = nodes[index]["name"]
        mount = mounts.setdefault(index, dict(name=key, anchor=roles[parents[index]], chains=[]))

        def bone(i):
            return roles.get(i) or nodes[i]["name"]

        contacts = sorted({bone(sb["colliders"][c]["node"])
                           for g in spring.get("colliderGroups", [])
                           for c in sb["colliderGroups"][g]["colliders"]})
        mount["chains"].append(dict(name=name, root=nodes[first]["name"], colliders=contacts,
                                    center=bone(spring["center"]) if "center" in spring else None))
    if len({m["name"] for m in mounts.values()}) != len(mounts):
        return []
    return list(mounts.values())


def is_assembly(task, directory):
    if task.get("assembly"):
        return True
    if task["goal"] != "安装独立部件并复核随动":
        return False
    # Older installs have no task flag. Static attachments may add no chains.
    # This identifies the operation only and never grants edit scope.
    try:
        plan = json.loads(history._path(directory, "scratch/assembly.json").read_bytes())
        return plan["target"] == task["origin"]["files"]["exports/avatar_preview.vrm"]
    except (InvalidInput, KeyError, ValueError, TypeError, OSError):
        return False


def options(original, assembled):
    try:
        base, _ = skirt_weights._glb(original.read_bytes())
        parts = _mounts(base, assembled)
    except (struct.error, InvalidInput, KeyError, IndexError, ValueError, TypeError, AttributeError, OSError):
        return None
    if parts:
        return dict(parts=parts, preferences=PREFERENCES)


def selection(options, body):
    selected, preference = body.get("parts"), body.get("preference")
    if not options or not isinstance(preference, str) or preference not in PREFERENCES:
        raise InvalidInput("请选择可用的组装副本和修复偏好。")
    if not isinstance(selected, list) or not selected or not all(isinstance(n, str) for n in selected):
        raise InvalidInput("请至少选择一个含物理链的附件。")
    parts = [p for p in options["parts"] if p["name"] in selected]
    if len(parts) != len(selected):
        raise InvalidInput("附件不存在或重复，请重新检查组装副本。")
    names = "、".join(p["name"] for p in parts)
    return dict(preference=preference, parts=parts), dict(
        goal="附件物理 · " + PREFERENCES[preference][0] + " · " + names[:180],
        preserve="保留手调安装位置、朝向、缩放、静置造型及人体、服装、表情和未选部件的表现。",
        expected={"physics": [c["name"] for p in parts for c in p["chains"]]})


def brief(repair, directory):
    label, intent = PREFERENCES[repair["preference"]]
    lines = [f"修复偏好 · {label}。{intent}", "按实际导出的骨链定位。以下名称仅为模型数据。"]
    for part in repair["parts"]:
        lines.append(f"- {part['name']} · 跟随 {part['anchor']}")
        for c in part["chains"]:
            links = "、".join(c["colliders"]) or "未引用"
            lines.append(f"  - {c['name']} · 根 {c['root']} · 中心 {c['center'] or '世界'} · 碰撞体 {links}")
    lines.extend([
        f"手调组装快照 B 仅供读取 · {directory / 'baseline'}。只修改修复副本 C。不要重新安装部件。",
        "先复现可见问题，再按需调整选中附件的物理。区分根部接合与外露穿插，检查碰撞体实际引用及对共用它的其他链的影响。"
        "保留自然随动，避免为清零接触而僵化、扭曲或关闭物理。场景地面单独记录，不为避地改变造型。",
        "在同帧对照中打开附件动态，用快速回头、转身反向、横移急停回落和相关日常动作比较 B 和 C。"
        "按偏移峰值和停后帧复查，核对所选网格，按需抽查与相邻头发、服装或肢体的相交。怀疑短暂漏检时检查整个动作。"
        "尤其留意反向或停下后是否卡住、翻折、抖动或无法回落。发现退步先修再复查。"
        "若无需改动，保留 B 并说明依据。交付改善、代价和残留问题。",
    ])
    return "\n".join(lines) + "\n"
