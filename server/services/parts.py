# SPDX-License-Identifier: Apache-2.0
"""Part segmentation, classification and grouped mesh export."""

from __future__ import annotations

import json
import struct
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, decode_base64_bytes,
    project_write, read_project, register_upload,
)
from server.services.references import find_image_rel, format_profile_for_prompt, load_character_profile

if TYPE_CHECKING:
    from server.services.jobs import ProviderJobs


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
            rig_groups=body.get("rig_groups"),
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
        f"# Agent 视觉分件与分组任务包 ({project_id} · rev {proj['revision']})\n"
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
        "## 3. 上身绑骨标注（可选 `rig_groups`）\n"
        "结合四视图和清单，按角色自身左右标注能确认的 upper_body 零件。可用 left_hand、right_hand"
        "（含独立指尖）、left_sleeve、right_sleeve（含袖口）、torso、waist_chain。每件至多一个用途。"
        "不要把含躯干的整件上衣指定为袖子。遇到远离主体的碎片请先检查，无法确认时留空走自动分类。\n"
        '示例 `"rig_groups": {"left_hand": {"parts": ["body__实际零件名"]}}`。省略此字段会继承原标注，重新分件后请核对并完整替换，传空对象可清除旧标注。\n\n'
        "## 4. 悬浮饰品无损贴合检查（可选 `part_nudges`）\n"
        "- 若在渲染图中观察到少数独立饰品（如发卡、挂饰、背饰）明显悬空，可在分组草稿中增加 `\"part_nudges\": {\"head__tripo_part_X\": [dx, dy, dz]}`（单位：glTF 米，`+X` 右 / `+Y` 上 / `+Z` 前）；无需位移时省略即可。\n\n"
        "## 5. 保存分组并登记同步\n"
        f"1. 将三维度分组、可选 `rig_groups` 及 `part_nudges` 写入临时文件 `projects/{project_id}/work/groups_draft.json`。"
        "纹理、材质、物理分组须覆盖所有 mesh，使用带 head__ 或 body__ 前缀的零件名。\n"
        f"2. 执行持久化同步命令：\n"
        f"   python3 -m server.cli groups-set --id {project_id} --file projects/{project_id}/work/groups_draft.json --expected-revision {proj['revision']}\n"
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
                rig_groups=body.get("rig_groups"),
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
        rig_groups=out_groups.get("rig_groups"),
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


def segment_parts(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(jobs.store, project_id, body)

    role = str(body.get("role") or "head").strip().lower()
    if role not in ("head", "body"):
        raise InvalidInput("role 必须为 head 或 body")

    provider = str(body.get("provider") or proj.get("default_provider") or "tripo_cn").strip()
    if provider not in ("tripo_cn", "tripo_global", "tripo_web_cn", "tripo_web_global", "manual_web"):
        raise InvalidInput(f"第 3 页拆件不支持通道 {provider!r}，请选择 Tripo 官方 API 或 Tripo 网页端 / Agent。")

    model = str(body.get("model") or "v2.0-20260430").strip()
    granularity = str(body.get("segmentation_granularity") or "balanced").strip().lower()
    if granularity not in ("simple", "balanced", "detailed"):
        granularity = "balanced"
    split_by_connectivity = bool(body.get("split_by_connectivity", True))
    req_input_mode = str(body.get("input_mode") or "auto").strip().lower()
    if req_input_mode not in ("auto", "upload_file", "task_id"):
        req_input_mode = "auto"
    confirmed = body.get("confirmed") is True

    pdir = jobs.store.project_dir(project_id)
    assets = proj.get("assets") or {}
    selected = proj.get("selected") or {}
    selected_slot = str(selected.get(role) or "").strip()
    cand_meta = assets.get(selected_slot) if selected_slot else None
    cand_rel = (cand_meta or {}).get("path") if isinstance(cand_meta, dict) else None
    if not cand_rel and selected_slot:
        for ext in (".fbx", ".glb", ".gltf", ".obj"):
            rel_try = f"candidates/{selected_slot}{ext}"
            if (pdir / rel_try).is_file():
                cand_rel = rel_try
                break
    cand_path = (pdir / cand_rel) if isinstance(cand_rel, str) and (pdir / cand_rel).is_file() else None
    src_meta = (cand_meta or {}).get("source_meta") if isinstance(cand_meta, dict) else {}
    cand_task_id = str((src_meta or {}).get("provider_task_id") or "").strip()
    cand_provider = str((src_meta or {}).get("provider") or "").strip()
    target_slot = f"parts_{role}_segmented"

    if not selected_slot or (cand_path is None and not cand_task_id):
        raise InvalidInput(f"请先在第 2 页选定 {role} 定稿候选模型，再发起拆件。")

    if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
        site_url = "https://studio.tripo3d.ai" if provider == "tripo_web_global" else "https://studio.tripo3d.com"
        role_zh = "头部" if role == "head" else "身体"
        src_desc = f"`projects/{project_id}/{cand_rel}`" if cand_rel else selected_slot
        tid_line = f"\n- 原候选 Task ID: `{cand_task_id}`（来源 `{cand_provider or 'unknown'}`）" if cand_task_id else ""
        profile = load_character_profile(pdir)
        prof_block = format_profile_for_prompt(profile, focus_role=role, heading="## 角色外观核对要点（来自角色特征档案）")
        instruction = (
            f"# Agent 浏览器 / Tripo 网页端智能拆件任务包 ({project_id} · {role_zh})\n"
            f"- 目标网址: {site_url}（{provider}）\n"
            f"- 定稿候选: `{selected_slot}` ({src_desc}){tid_line}\n"
            f"- 拆件建议参数: model=`{model}`, granularity=`{granularity}`, split_by_connectivity=`{split_by_connectivity}`, 导出格式 `.glb`\n"
            f"{prof_block}\n"
            f"## 操作步骤（可手动或由 Browser Use 执行）\n"
            f"1. 在 {site_url} 打开该候选模型或上传 {src_desc}。\n"
            f"2. 执行「智能拆件 / Segment Mesh」（建议粒度 `{granularity}`，保持离散连通部件拆分）。\n"
            f"3. 将拆件结果导出为 `.glb` 文件，直接拖入本页「上传已拆件 GLB」区域（自动保存为 `parts/{target_slot}.glb`），或运行命令登记：\n"
            f"   python3 -m server.cli asset-register --id {project_id} --slot {target_slot} --file <导出GLB路径>"
        )
        return {
            "dry_run": False,
            "agent_workflow": True,
            "provider": provider,
            "role": role,
            "selected_slot": selected_slot,
            "target_slot": target_slot,
            "web_url": site_url,
            "agent_instruction": instruction,
            "revision": proj["revision"],
        }

    if req_input_mode == "task_id":
        if not cand_task_id:
            raise InvalidInput(f"{selected_slot} 缺少 provider_task_id，无法使用 task_id 直传，请改为上传本地候选文件。")
        effective_input_mode = "task_id"
    elif req_input_mode == "upload_file":
        if cand_path is None:
            raise InvalidInput(f"{selected_slot} 缺少本地候选文件，无法上传。")
        effective_input_mode = "upload_file"
    else:
        if cand_task_id and cand_provider == provider:
            effective_input_mode = "task_id"
        elif cand_path is not None:
            effective_input_mode = "upload_file"
        else:
            effective_input_mode = "task_id"

    prov_info = jobs.settings.inspect_providers().get(provider, {})
    params_summary: Dict[str, Any] = {
        "role": role,
        "selected_slot": selected_slot,
        "target_slot": target_slot,
        "input_mode": effective_input_mode,
        "segmentation_granularity": granularity,
        "split_by_connectivity": split_by_connectivity,
    }
    if not confirmed:
        return {
            **jobs.preview(proj, provider, prov_info),
            "role": role,
            "selected_slot": selected_slot,
            "resolved_input_mode": effective_input_mode,
            "target_slot": target_slot,
            "model": model,
            "segmentation_granularity": granularity,
            "split_by_connectivity": split_by_connectivity,
            "estimated_tasks": 1,
        }

    if not prov_info.get("configured"):
        raise InvalidInput(f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥后再正式提交。")

    try:
        v3 = jobs.client(provider)
        if effective_input_mode == "task_id":
            input_source: Any = cand_task_id
        else:
            if cand_path is None:
                raise FileNotFoundError(f"找不到候选文件: {selected_slot}")
            input_source = v3.upload_file(cand_path)
        send = partial(
            v3.submit_segment,
            input=input_source,
            model=model,
            segmentation_granularity=granularity,
            split_by_connectivity=split_by_connectivity,
        )
        job, _ = jobs.submit_confirmed(
            proj, "segment", provider, model, params_summary, send,
            missing_id="Tripo v3 segment response missing task_id: {response}",
        )
        updated = jobs.store.get_project(project_id)
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {
        "dry_run": False,
        "confirmed": True,
        "job": job,
        "target_slot": target_slot,
        "revision": updated["revision"],
    }
