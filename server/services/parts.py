# SPDX-License-Identifier: Apache-2.0
"""Local segmented parts, classification and grouped mesh export."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, Dict, List

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, decode_base64_bytes,
    project_write, read_project, register_upload,
)
from server.services.references import find_image_rel, format_profile_for_prompt, load_character_profile


def count_glb_mesh_nodes(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        data = path.read_bytes()
        if len(data) < 20 or data[:4] != b"glTF":
            return 0
        chunk_len = struct.unpack("<I", data[12:16])[0]
        if 20 + chunk_len > len(data):
            return 0
        doc = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
        nodes = doc.get("nodes") or []
        cnt = sum(1 for n in nodes if isinstance(n, dict) and "mesh" in n)
        return cnt if cnt > 0 else len(doc.get("meshes") or [])
    except Exception:
        return 0


def save_groups(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    tex_groups = body.get("texture_groups")
    phy_groups = body.get("physics_groups")
    if not isinstance(tex_groups, dict) or not isinstance(phy_groups, dict):
        raise InvalidInput("texture_groups and physics_groups must be objects")
    mat_groups = body.get("material_groups") if isinstance(body.get("material_groups"), dict) else None
    part_nudges = body.get("part_nudges") if isinstance(body.get("part_nudges"), dict) else None
    with project_write():
        updated = store.set_groups(
            project_id,
            texture_groups=tex_groups,
            physics_groups=phy_groups,
            expected_revision=expected_rev,
            part_nudges=part_nudges,
            material_groups=mat_groups,
        )
    return {
        "revision": updated["revision"],
        "groups": updated["groups"],
    }


def upload_segmented_part(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    role = str(body.get("role") or "head").strip().lower()
    if role not in ("head", "body"):
        raise InvalidInput("role 必须为 head 或 body")
    fname = Path(str(body.get("filename") or f"parts_{role}_segmented.glb")).name
    ext = Path(fname).suffix.lower()
    if ext not in (".glb", ".gltf"):
        raise InvalidInput(f"分件模型仅支持 .glb / .gltf 格式: {fname}")

    try:
        raw_bytes = decode_base64_bytes(str(body.get("content_base64") or ""))
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    slot = f"parts_{role}_segmented"
    updated = register_upload(
        store, project_id, slot, raw_bytes, ext,
        {"role": role, "uploaded_by": "user", "original_filename": fname}, expected_rev,
    )

    assets = updated.get("assets") or {}
    rel_path = (assets.get(slot) or {}).get("path", "")
    return ProjectResult(updated, {
        "role": role,
        "slot": slot,
        "path": rel_path,
        "revision": updated["revision"],
    })


def parts_group_bundle(
    store: ProjectStore, project_id: str, body: Dict[str, Any], blender_bin: str,
) -> Dict[str, Any]:
    proj = read_project(store, project_id)

    notes = str(body.get("notes") or "").strip()
    pdir = store.project_dir(project_id)
    head_glb = pdir / "parts" / "parts_head_segmented.glb"
    body_glb = pdir / "parts" / "parts_body_segmented.glb"
    head_exists = head_glb.is_file()
    body_exists = body_glb.is_file()
    if not head_exists and not body_exists:
        raise InvalidInput("请先在「① 分件获取与导入」生成或上传至少一个分件 GLB")

    head_count = count_glb_mesh_nodes(head_glb)
    body_count = count_glb_mesh_nodes(body_glb)
    concept_rel = find_image_rel(pdir, proj.get("assets") or {}, "concept_three_view")

    file_lines = []
    inspect_cmds = []
    if head_exists:
        file_lines.append(f"- 头部拆件 GLB: `projects/{project_id}/parts/parts_head_segmented.glb` ({head_count} 个 mesh 零件，Key 前缀 `head__`)")
        inspect_cmds.append(
            f"{blender_bin} --background --factory-startup --python-exit-code 1 --python blender/render_preview.py -- inspect-parts "
            f"--model projects/{project_id}/parts/parts_head_segmented.glb "
            f"--color-output projects/{project_id}/work/qa_parts/parts_head_colorid_4view.png "
            f"--textured-output projects/{project_id}/work/qa_parts/parts_head_textured_4view.png "
            f"--inventory-json projects/{project_id}/work/qa_parts/parts_head_inventory.json"
        )
    if body_exists:
        file_lines.append(f"- 身体拆件 GLB: `projects/{project_id}/parts/parts_body_segmented.glb` ({body_count} 个 mesh 零件，Key 前缀 `body__`)")
        inspect_cmds.append(
            f"{blender_bin} --background --factory-startup --python-exit-code 1 --python blender/render_preview.py -- inspect-parts "
            f"--model projects/{project_id}/parts/parts_body_segmented.glb "
            f"--color-output projects/{project_id}/work/qa_parts/parts_body_colorid_4view.png "
            f"--textured-output projects/{project_id}/work/qa_parts/parts_body_textured_4view.png "
            f"--inventory-json projects/{project_id}/work/qa_parts/parts_body_inventory.json"
        )
    if concept_rel:
        file_lines.append(f"- 设定三视图参考: `projects/{project_id}/{concept_rel}`")

    notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""
    profile = load_character_profile(pdir)
    prof_block = format_profile_for_prompt(
        profile,
        focus_role="all",
        include_grouping=True,
        heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
    )
    instruction = (
        f"# Agent 视觉分件与三维度分组任务包 ({project_id} · rev {proj['revision']})\n"
        f"- 参考 Skill: `.agents/skills/mesh-segmentation-and-grouping/SKILL.md`\n\n"
        f"## 输入资产\n"
        + "\n".join(file_lines)
        + notes_block
        + (f"\n{prof_block}" if prof_block else "")
        + "\n## 1. 生成分件彩色 ID / 原贴图对照四视图与零件清单（包含每个零件的空间包围盒）\n"
        + "\n".join(inspect_cmds)
        + "\n\n> 请先用 `read_file` 目视检查上述生成的 `*_colorid_4view.png`、`*_textured_4view.png` 以及参考三视图，结合 `*_inventory.json` 的空间坐标逐个归类所有 `head__*` 和 `body__*` 零件。\n\n"
        "## 2. 三维度分组规范（严禁合并不同坐标系的头/身零件）\n"
        "- **维度一 · 纹理组 (`texture_groups`，5 组，管第 4 步 Smart UV 与 4K 重贴图，绝不拆分增加积分)**：\n"
        "  - `head`: 面部皮肤、眼睛、眉睫、鼻嘴及内耳轮廓等头部主体\n"
        "  - `hair`: 全部发丝/发片、刘海、马尾/双丸子等发型结构，以及附着在头部的发饰/兽耳（**提示**：头部与身体分处各自 1m 局部坐标系，严禁把 `head__*` 与 `body__*` 混进同一个纹理组；头部小发饰应留在 `hair` 或单拆 `accessories_head`）\n"
        "  - `upper_body`: 脖颈、上装（内搭/外套/领饰/胸饰等）、衣袖、手臂与手掌\n"
        "  - `lower_body`: 下装（裙身/裤装/打底安全裤/腰链腿环等）、腿部、袜子与鞋靴（下装与腿鞋必须在同一个 `lower_body` 纹理组，避免贴图割裂）\n"
        "  - `accessories`: 身体侧独立大件配饰（如尾巴、大型背饰/腰饰、独立飘带挂件等）\n"
        "- **维度二 · 材质组 (`material_groups`，9 组，共享上述 4K 贴图，仅决定第 4/7 页 MToon × PBR 混搭归属，0 额外积分)**：\n"
        "  - `head`: 面部皮肤与眼嘴（`head` 纹理组默认继承）\n"
        "  - `hair`: 头发与发饰（或可将头饰拆进 `upper_accessories`）\n"
        "  - `upper_clothes`: 上半身衣着（毛衣/衬衫/外套/袖口等）\n"
        "  - `upper_accessories`: 上半身饰品（领结/胸针/拉链扣/金属配饰等）\n"
        "  - `upper_skin`: 上半身裸露皮肤（脖颈/锁骨/裸臂/手掌等，强烈建议单独设为卡通皮肤 MToon）\n"
        "  - `lower_clothes`: 下半身衣着（裙子/裤装/打底裤/袜子/鞋靴）\n"
        "  - `lower_accessories`: 下半身饰品（腰链/腿环/鞋扣等）\n"
        "  - `lower_skin`: 下半身裸露皮肤（大腿/小腿膝盖等，强烈建议单独设为卡通皮肤 MToon）\n"
        "  - `accessories`: 独立大件配饰（尾巴/大型背饰/飘带）\n"
        "- **维度三 · 物理组 (`physics_groups`，5 组，管第 5 步 SpringBone 飘动)**：\n"
        "  - `fixed`: 固定骨骼权重部位（脸部、头顶主体、打底安全裤、腿脚鞋袜、躯干与贴身衣物等；注意内衬打底裤建议设为 `fixed` 避免穿透）\n"
        "  - `swing_hair`: 垂坠发束、长鬓角与需要物理晃动的发尾\n"
        "  - `swing_skirt`: 下装外层裙摆、垂片或摆动衣摆\n"
        "  - `swing_tail`: 尾饰部件（如有）\n"
        "  - `swing_ribbons`: 飘带、垂坠饰带或独立悬挂配饰（如有）\n\n"
        "## 3. 悬浮饰品无损贴合检查（可选 `part_nudges`）\n"
        "- 若在渲染图中观察到少数独立饰品（如发卡、挂饰、背饰）明显悬空，可在 `parts/groups.json` 增加 `\"part_nudges\": {\"head__tripo_part_X\": [dx, dy, dz]}`（单位：glTF 米，`+X` 右 / `+Y` 上 / `+Z` 前）；无需位移时省略即可。\n\n"
        "## 4. 写入 `parts/groups.json` 并登记同步\n"
        f"1. 将完整三维度分组结果（含 `texture_groups`、`material_groups`、`physics_groups` 及可选 `part_nudges`）写入 `projects/{project_id}/parts/groups.json`（每个零件名必须带 `head__` 或 `body__` 前缀，且 100% 覆盖上述所有 mesh）。\n"
        f"2. 执行持久化同步命令：\n"
        f"   python3 -m server.cli groups-set --id {project_id} --file projects/{project_id}/parts/groups.json\n"
        f"3. 完成后提示用户在 Web 工作室第 3 页点击右上角 **「↻ 刷新分组」**，即可切换纹理/材质/物理三维着色视图核对并点击 **「导出 5 组纹理 GLB」**。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "head_parts_count": head_count,
        "body_parts_count": body_count,
        "agent_instruction": instruction,
    }


def export_part_groups(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]
    strict_coords = bool(body.get("strict_coords", True))

    if isinstance(body.get("texture_groups"), dict) and isinstance(body.get("physics_groups"), dict):
        part_nudges = body.get("part_nudges") if isinstance(body.get("part_nudges"), dict) else None
        mat_groups = body.get("material_groups") if isinstance(body.get("material_groups"), dict) else None
        with project_write():
            proj = store.set_groups(
                project_id,
                texture_groups=body["texture_groups"],
                physics_groups=body["physics_groups"],
                expected_revision=expected_rev,
                part_nudges=part_nudges,
                material_groups=mat_groups,
            )

    pdir = store.project_dir(project_id)
    head_glb = pdir / "parts" / "parts_head_segmented.glb"
    body_glb = pdir / "parts" / "parts_body_segmented.glb"
    if not head_glb.is_file() and not body_glb.is_file():
        raise InvalidInput("尚未找到 parts_head_segmented.glb 或 parts_body_segmented.glb，无法导出分组 GLB。")

    groups_json_path = pdir / "parts" / "groups.json"
    if groups_json_path.is_file():
        groups_doc = json.loads(groups_json_path.read_text(encoding="utf-8"))
    else:
        groups_doc = proj.get("groups") or {"texture_groups": {}, "physics_groups": {}}
        groups_json_path.parent.mkdir(parents=True, exist_ok=True)
        groups_json_path.write_text(json.dumps(groups_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    tex_groups = groups_doc.get("texture_groups") or {}
    if not tex_groups:
        raise InvalidInput("当前分组为空，请先点击「自动预分组」或手动分配部件后再导出。")

    if strict_coords:
        for tg, gmeta in tex_groups.items():
            if tg == "unassigned" or not isinstance(gmeta, dict):
                continue
            plist = [str(p) for p in (gmeta.get("parts") or [])]
            has_h = any(p.startswith("head__") for p in plist)
            has_b = any(p.startswith("body__") for p in plist)
            if has_h and has_b:
                raise InvalidInput(f"坐标系防呆拦截：纹理组 '{tg}' 同时包含头部 (head__) 与身体 (body__) 零件！请将头部装饰保留在 hair 或单独的 accessories_head 组，避免第 4 步位置重叠。")

    work_blend = pdir / "work" / "parts_classified.blend"
    cmd = [
        "--from-groups-json",
        str(groups_json_path),
        "--out-dir",
        str(pdir / "parts"),
        "--work-blend",
        str(work_blend),
        "--groups-json",
        str(groups_json_path),
        "--skip-qa",
    ]
    if strict_coords:
        cmd.append("--strict-coords")
    if head_glb.is_file():
        cmd.extend(["--head-glb", str(head_glb)])
    if body_glb.is_file():
        cmd.extend(["--body-glb", str(body_glb)])

    proc = runner.run(BLENDER_SCRIPTS / "group_parts.py", cmd, factory_startup=True)
    if proc.returncode != 0:
        raise BlenderStepError(f"Blender 导出分组 GLB 失败 (exit {proc.returncode})", proc.stderr[-1200:])

    out_groups = json.loads(groups_json_path.read_text(encoding="utf-8"))
    updated = store.set_groups(
        project_id,
        expected_revision=proj["revision"],
        texture_groups=out_groups.get("texture_groups") or {},
        physics_groups=out_groups.get("physics_groups") or {},
        part_nudges=out_groups.get("part_nudges") if isinstance(out_groups.get("part_nudges"), dict) else {},
        material_groups=out_groups.get("material_groups") if isinstance(out_groups.get("material_groups"), dict) else None,
    )
    exported_info: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for tg, gmeta in sorted((out_groups.get("texture_groups") or {}).items()):
        if tg == "unassigned" or not isinstance(gmeta, dict):
            if tg == "unassigned" and gmeta.get("part_count", 0) > 0:
                warnings.append(f"仍有 {gmeta['part_count']} 个未归类 (unassigned) 零件未导出 GLB。")
            continue
        rel_glb = gmeta.get("group_glb")
        if isinstance(rel_glb, str) and (pdir / rel_glb).is_file():
            updated = store.register_asset(
                project_id,
                f"part_group_{tg}",
                pdir / rel_glb,
                expected_revision=updated["revision"],
                source_meta={"group": tg, "polygons": gmeta.get("polygons", 0), "part_count": gmeta.get("part_count", 0)},
            )
            polys = int(gmeta.get("polygons") or 0)
            if polys > 80000:
                warnings.append(f"纹理组 '{tg}' 面数为 {polys:,} (> 80,000)，提交 Tripo UV 前建议精简或拆分。")
            exported_info.append(
                {
                    "group": tg,
                    "path": rel_glb,
                    "polygons": polys,
                    "vertices": int(gmeta.get("vertices") or 0),
                    "part_count": int(gmeta.get("part_count") or 0),
                }
            )
    if work_blend.is_file():
        updated = store.register_asset(
            project_id,
            "work_parts_classified_blend",
            work_blend,
            source_meta={"stage": "parts_classified"},
            expected_revision=updated["revision"],
        )

    return ProjectResult(updated, {
        "revision": updated["revision"],
        "groups": updated["groups"],
        "exported": exported_info,
        "warnings": warnings,
    })
