# SPDX-License-Identifier: Apache-2.0
"""Neutral head editing scope and expression handoff. No Blender dependency."""
from __future__ import annotations

import json
import shlex

from server.project_store import _sha256_file
from server.services import InvalidInput, hair_design, hair_rebuild as head, history
from server.services.candidates import format_handoff

REGIONS = {
    "shell": ("脸壳", "沿眼口接触边建环，保留鼻尖、下巴、颊线和颈口。正侧、斜侧与仰视检查轮廓和法线。"),
    "eyes": ("眼周", "按原眼线走势配对上下睑，核对内外眼角，眼窝线随角色确认图复验，保留虹膜与高光层次。复验眨眼、单眼、笑眼与视线联动。"),
    "mouth": ("唇口", "保留闭唇缝和嘴角，分开内封口环和口腔壁。斜仰视查下唇接缝、五元音和微笑过渡。"),
}


def plan(root):
    path = history._path(root, head.HEAD)
    if not path.is_file():
        raise InvalidInput("请先拆分头部。")
    return dict(sha256=_sha256_file(path), parts={k: v[0] for k, v in head.inventory(path).items()})


def prepare(root, project, task, options):
    if task["stage"] != "groups" or task["paths"] != [head.HEAD] or "hair_rebuild" in task:
        raise InvalidInput("面部布线请单独使用第三阶段的头部分件副本。")
    if not isinstance(options, dict) or set(options) != {"regions", "parts", "sha256"}:
        raise InvalidInput("请指定面部区域、可编辑零件和原件摘要。")
    digest = task["origin"]["files"][head.HEAD]
    asset = project["assets"].get(head.SLOT)
    if options["sha256"] != digest or (asset and (asset["path"] != head.HEAD or asset.get("sha256") != digest)):
        raise InvalidInput("头部已变化或与登记不符，请重新核对分件。")
    parts = head.inventory(root / head.HEAD)
    for key, allowed in (("regions", REGIONS), ("parts", parts)):
        values = options[key]
        if (not isinstance(values, list) or not values or not all(isinstance(v, str) and v in allowed for v in values)
                or len(values) != len(set(values))):
            raise InvalidInput("请勾选有效且不重复的布线区域与头部零件。")
    return dict(**head.inputs(root, project), **options, handoff=format_handoff(project, stage=3, roles=("head",)))


def steps(regions):
    return "".join(f"- {name} · {goal}\n" for key, (name, goal) in REGIONS.items() if key in regions)


def brief(task, revision, directory):
    info = task["face_topology"]
    refs = "\n".join(f"- {key} · {digest}" for key, digest in info["references"].items())
    source = info["source"]
    cli = f"python3 -m server.cli --projects-root {shlex.quote(str(directory.parents[2]))}"
    index = len(task["feedback"]) + 1
    recipe = shlex.quote(str(directory / "scratch" / f"face-views-{index}.json"))
    folder = shlex.quote(str(directory / "scratch" / f"face-check-{index}"))
    inputs = shlex.join([str(directory.parents[1] / head.HEAD), str(directory / "files" / head.HEAD)])
    names = shlex.quote(json.dumps(info["parts"], ensure_ascii=False))
    return (f"\n## Agent 面部重拓扑与表情布线 · 第三阶段\n"
            f"按 {head.SKILL}/SKILL.md 和 {head.SKILL}/references/face-topology.md 制作，"
            "可在 Blender 使用 blender/face_topology.py。先标原貌锚点，逐区试做并复拍。\n"
            f"可修改几何 · {'、'.join(info['parts'])}。保留原件名称和变换，其余零件几何锁定。连片内只动指定区域。\n"
            f"{steps(info['regions'])}只读参考相对项目目录 · {source.get('path', '无拆件前头模')}\n{refs}\n{info['handoff']}\n"
            "交付完整静态整头 GLB，四边面编辑稿留在 scratch/face.blend。说明接触环、分件对应、"
            "原貌偏差和未验证项。第六阶段再制作表情并动态复验。\n"
            "按 docs/model-observation.md 在仓库根目录生成机位，按实际朝向调整后复拍。已有输出先另存。\n"
            f"(set -C; node server/observe.mjs face {names} {inputs} > {recipe})\n"
            f"node server/observe.mjs run {recipe} {folder} {inputs}\n"
            f"{cli} rework inspect --id {shlex.quote(task['project'])} --expected-revision {revision} "
            f"--workspace {task['workspace']}\n")


def inspect(root, project, task, directory, files):
    info = task["face_topology"]
    delta = head.compare_geometry(root, project, task, directory, files, info, lock_transforms=True)
    outside = sorted(set(delta["modified"]) - set(info["parts"]))
    if outside or delta["removed"]:
        raise InvalidInput("请恢复锁定几何和原件名称 · " + "、".join(outside + delta["removed"]))
    if files[head.HEAD]["sha256"] != info["sha256"] and not delta["modified"]:
        raise InvalidInput("未检测到所选零件的网格变化，请检查导出。")
    observation = hair_design.observation(task, directory, info["sha256"], files[head.HEAD]["sha256"])
    return dict(**delta, observation=observation, labels=[REGIONS[k][0] for k in info["regions"]], editable=info["parts"])


def carry(project, task, report, meta):
    """Track actual changed parts across sequential passes, including later hair edits."""
    asset = project["assets"].get(head.SLOT, {})
    previous = (asset.get("source_meta") or {}).get("face_topology", {})
    if not previous and "face" not in report:
        return
    delta = report.get("face") or report.get("hair")
    kept = set(delta["kept"]) if delta else set()
    if "reduction" in task:
        # Reduction verifies every part outside its budget is unchanged.
        kept = {p for entry in previous.get("regions", {}).values() for p in entry["parts"]
                if p not in task["reduction"]["budgets"]}
    if asset.get("sha256") != task["origin"]["files"][head.HEAD]:
        kept.clear()
    regions = {k: dict(entry, stale=entry["stale"] or not kept.issuperset(entry["parts"]))
               for k, entry in previous.get("regions", {}).items() if k in REGIONS}
    if "face" in report:
        for k in task["face_topology"]["regions"]:
            regions[k] = dict(label=REGIONS[k][0], parts=delta["modified"] + delta["added"],
                              workspace=task["workspace"], preserve=task["preserve"], stale=False)
    meta["face_topology"] = dict(regions=regions)


def review(root, project):
    assets = project["assets"]
    asset = assets.get(head.SLOT, {})
    regions = (asset.get("source_meta") or {}).get("face_topology", {}).get("regions", {})
    if not regions:
        return ""
    result = "\n## 第三阶段面部布线交接 · 待动态复验\n"
    exported = assets.get("work_parts_classified_blend", {}).get("source_meta") or {}
    path = history._path(root, head.HEAD)
    if (not path.is_file() or _sha256_file(path) != asset.get("sha256")
            or exported.get("head_sha256") != asset.get("sha256") or any(r["stale"] for r in regions.values())):
        result += "来源待核对，分件或导出可能已变化。先核对当前绑骨场景的实际几何，不可直接套用旧布线。\n"
    for key, item in regions.items():
        result += (f"{item['label']} · {'、'.join(item['parts'])} · 保留 {item['preserve']} · "
                   f"原工作区 {item['workspace']}\n")
    return result + steps(regions) + (
        "GLB 已三角化，按实际顶点重新核对环线。对照原貌、25%、50%、75%、满幅和回正。"
        "在表情副本调整联动，需重做基础布线时单独回第三阶段并复核下游。\n")
