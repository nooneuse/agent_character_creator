# SPDX-License-Identifier: Apache-2.0
"""Read-only Stage 4 estimates on verified, whole Stage 3 pieces."""
from __future__ import annotations

import json
import math
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS
from server.project_store import _sha256_file
from server.services import SAFE_SLOT_RE, InvalidInput, checked_project, history
from server.services.candidates import format_handoff
from server.services.references import find_image_rel

# Same unwrapped-area assumption as the model view of the UV inspector.
SIZE, USAGE = 4096, .65
ASSUMPTION = "按每张 4K、利用率 65%、表面积均匀分配估算。增幅为相对整组的线性纹素密度，实际清晰度还看原画、生成质量与接缝。"


def _measure(root, groups, runner):
    classified = history._path(root, "work/parts_classified.blend")
    if not runner or not classified.is_file():
        return {}
    inputs, files = [], {classified: _sha256_file(classified)}
    for group, parts in groups.items():
        if not SAFE_SLOT_RE.fullmatch(group):
            continue
        model = history._path(root, f"parts/group_{group}.glb")
        if model.is_file():
            files[model] = _sha256_file(model)
            inputs.append(dict(group=group, parts=parts, model=str(model), classified=str(classified)))
    if not inputs:
        return {}
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        (stage / "input.json").write_text(json.dumps({"measure": inputs}))
        try:
            proc = runner.run(BLENDER_SCRIPTS / "texture_batches.py", [folder], factory_startup=True, timeout=90)
            if proc.returncode:
                return {}
            areas = json.loads((stage / "result.json").read_bytes())
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return {}
    if any(not p.is_file() or _sha256_file(p) != digest for p, digest in files.items()):
        raise InvalidInput("分析期间分组模型或分类场景已更新，请刷新重试。")
    return areas


def estimate(groups, group, areas):
    parts = groups["texture_groups"][group]["parts"]
    if (not areas or sorted(parts) != sorted(areas)
            or not all(math.isfinite(v) and v > 0 for v in areas.values())):
        return {"warning": "暂时无法核实面积，可手动分图。请核对阶段 3 分类场景、导出模型和 Blender。"}
    total = sum(areas.values())
    density = SIZE / 1000 * math.sqrt(USAGE / total)
    labels = {p: [] for p in parts}
    options, seen = [], set()
    # Compare meaningful boundaries only. The Agent may choose another partition.
    for field in ("physics_groups", "material_groups", "rig_groups"):
        for tag, meta in (groups.get(field) or {}).items():
            members = set(meta.get("parts", [])) & areas.keys()
            for p in members:
                labels[p].append(tag)
            if not members or len(members) == len(parts) or tag == "fixed" or field == "rig_groups":
                continue
            key = frozenset(members)
            if key in seen:
                continue
            rest = [p for p in parts if p not in members]
            seen.update((key, frozenset(rest)))
            picked = [p for p in parts if p in members]
            share = sum(areas[p] for p in picked) / total
            other = sum(areas[p] for p in rest) / total
            options.append(dict(label=tag, share=share, gain=1/math.sqrt(share)-1,
                                rest_gain=1/math.sqrt(other)-1, parts=picked))
    options.sort(key=lambda c: -min(c["gain"], c["rest_gain"]))
    for choice in options:
        # Only a hint for highly skewed splits (e.g. two hands vs an entire outfit).
        if min(choice["gain"], choice["rest_gain"]) < .1:
            choice["hint"] = "收益集中在小件，若无重点纹样可沿用整组。"
    return dict(area_m2=total, density=density, size=SIZE, usage=USAGE, options=options,
                parts=[dict(name=p, area_m2=areas[p], share=areas[p]/total, tags=labels[p]) for p in parts])


def analyze(store, pid, project, names, runner):
    groups = project.get("groups") or {}
    parts = {name: groups["texture_groups"][name]["parts"] for name in names}
    areas = _measure(store.project_dir(pid).resolve(), parts, runner)
    checked_project(store, pid, {"expected_revision": project["revision"]})
    return {g: estimate(groups, g, areas.get(g)) for g in names}


def summary(group, report):
    if report.get("warning"):
        return f"- {group} · 面积未核实，按设计判断。"
    text = f"- {group} · 整组约 {report['density']:.2f} px/mm"
    if report["options"]:
        opt = report["options"][0]
        text += (f"。若单列 {opt['label']}（面积 {opt['share']:.1%}），"
                 f"该部分约 +{opt['gain']:.0%}，其余约 +{opt['rest_gain']:.0%}。")
        text += opt.get("hint", "")
    return text


def automatic(store, pid, project, pending, runner):
    groups = (project.get("groups") or {}).get("texture_groups") or {}
    names = [g for g in pending if len(groups.get(g, {}).get("parts", [])) > 1]
    if not names:
        return ""
    reports = analyze(store, pid, project, names, runner)
    return ("\n\n## 首次分图判断\n在做引导图和 Smart UV 前，结合设计、常用视距和接缝判断一次。"
            "保留用户分图与可复用结果。收益小就沿用整组，不必另问。\n"
            + "\n".join(summary(g, r) for g, r in reports.items())
            + "\n" + ASSUMPTION + " 每多一张，从头制作多一次 UV 和一次贴图。"
            "有需要再按 docs/texture-batches.md 调用 textures/advice 看逐件数据。"
            "需新增付费任务时说明收益与新增次数，按实时授权处理。改分图后重新获取贴图任务包，按最新版本、编号和授权继续，停用旧清单。")


def advice(store, pid, body, runner):
    from server.services.materials_and_assembly import inspect_texture_groups

    group = body.get("group")
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("请提供当前 expected_revision。")
    project = checked_project(store, pid, body)
    groups = (project.get("groups") or {}).get("texture_groups") or {}
    if not isinstance(group, str) or not SAFE_SLOT_RE.fullmatch(group) or len(groups.get(group, {}).get("parts", [])) < 2:
        raise InvalidInput("请选择包含多个零件的原纹理组。")
    root = store.project_dir(pid)
    assets = project["assets"]
    rows = inspect_texture_groups(root, assets, project["groups"])[0]
    active = [r for r in rows.values() if r.get("parent", r["group"]) == group]
    if not active or any(not r["group_glb"]["exists"] for r in active):
        raise InvalidInput("请核对阶段 3 的原组导出与当前分图。")
    report = analyze(store, pid, project, [group], runner)[group]
    ref = find_image_rel(root, assets, "concept_three_view")
    context = dict(project=pid, revision=project["revision"], group=group)
    template = json.dumps(dict(**context, batches=[]), ensure_ascii=False)
    lines = [f"# 第四阶段 · 只为 {pid} 的 {group} 设计分图方案",
             "仅做本地分析，不保存、不上传、不付费。先看角色设计、常见视距、纹样和跨件接缝。"
             "已有方案和可用结果优先复用。不要按皮肤或材质标签机械拆分。",
             f"项目目录 projects/{pid}，原组 parts/group_{group}.glb，零件见 parts/groups.json。",
             f"设计图 {ref}" if ref else "可参考项目内角色设计图。",
             format_handoff(project, stage=4), summary(group, report), report.get("warning") or ASSUMPTION]
    for row in active:
        existing = [k for k in ("uv", "texture") if row[k + "_glb"]["exists"]]
        lines.append(f"当前任务 {row['group']} · 已有文件 {', '.join(existing) or '无'}")
        if row.get("parent"):
            lines.append(f"{row['name']} · {', '.join(row['parts'])}")
    if report.get("warning"):
        lines.append("原组零件 " + ", ".join(groups[group]["parts"]))
    for p in report.get("parts", []):
        lines.append(f"{p['name']} · {p['share']:.2%} · {', '.join(p['tags'])}")
    lines.extend(["简要说明建议、各张预计密度变化、接缝风险、可复用结果及增加的 UV 与贴图任务数。"
                  "维持现状时直接说明。改动时另附一段供 Studio 预览的 JSON，格式如下。",
                  template, 'batches 中每张写成 {"name":"名称","parts":["完整零件名"]}。'
                  "分图至少两张，原组每件恰好一次。空数组表示恢复整组。"])
    return dict(**context, **report, agent_instruction="\n".join(filter(None, lines)))
