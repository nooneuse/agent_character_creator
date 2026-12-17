# SPDX-License-Identifier: Apache-2.0
"""Part segmentation, classification and grouped mesh export."""

from __future__ import annotations

import json
import shlex
import shutil
import struct
import tempfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore, _sha256_file
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, StaleRevision, checked_project, decode_base64_bytes,
    UV_POLYGON_WARNING, project_write, read_project, register_upload,
)
from server.services.candidate_checks import segment_input
from server.services.candidates import format_handoff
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
    if not head_glb.is_file() and not body_glb.is_file():
        raise InvalidInput("请先在「① 分件获取与导入」生成或上传至少一个分件 GLB")

    head_count = count_glb_mesh_nodes(head_glb)
    body_count = count_glb_mesh_nodes(body_glb)
    concept_rel = find_image_rel(pdir, proj.get("assets") or {}, "concept_three_view")

    file_lines = []
    inspect_cmds = []
    roles = []
    for role, label, model, count in (
        ("head", "头部", head_glb, head_count), ("body", "身体", body_glb, body_count)
    ):
        if not model.is_file():
            continue
        roles.append(role)
        path = f"projects/{project_id}/parts/{model.name}"
        qa = f"projects/{project_id}/work/qa_parts/parts_{role}"
        file_lines.append(f"- {label}拆件 GLB `{path}` ({count} 个 mesh，前缀 `{role}__`)")
        inspect_cmds.append(shlex.join([
            blender_bin, "--background", "--factory-startup", "--python-exit-code", "1",
            "--python", "blender/render_preview.py", "--", "inspect-parts", "--model", path,
            "--color-output", f"{qa}_colorid_4view.png", "--textured-output", f"{qa}_textured_4view.png",
            "--inventory-json", f"{qa}_inventory.json",
        ]))
    if concept_rel:
        file_lines.append(f"- 设定三视图参考: `projects/{project_id}/{concept_rel}`")

    draft = shlex.quote(f"projects/{project_id}/work/groups_draft.json")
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
        + format_handoff(proj, stage=3, roles=roles)
        + "\n## 核对零件\n"
        + "\n".join(inspect_cmds)
        + "\n\n对照彩色 ID、原贴图四视图和清单，给 parts[].name 加对应来源前缀。"
        "结合设计判断接缝、附着与运动边界。小件看不清就单独取景，明显悬空可试调 part_nudges 并复查。"
        "只在影响外观或运动的取舍仍不明确时附图询问。\n\n"
        "## 分组与交接\n"
        "按 `.agents/skills/mesh-segmentation-and-grouping/references/group-draft.md` 准备完整草稿。"
        "新增纹理组可能增加 UV 和贴图任务。仅着色或运动方式不同，优先共享纹理，分别设置材质组或物理组。\n"
        "每件在 texture_groups、material_groups、physics_groups 中各归一组。头身坐标独立，纹理组禁止混合头身。\n"
        "可选 rig_groups 仅标注能确认的 upper_body 零件，按角色自身左右，每件至多一个用途"
        "（left_hand、right_hand、left_sleeve、right_sleeve、torso、waist_chain）。"
        "重新拆件后核对旧标注与 part_nudges，省略可能保留旧值，传对象整体替换，{} 清空。\n"
        "核对版本后保存。替换已有分组前按 docs/stage-impact.md 保护原稿。此命令只保存分组。\n"
        f"python3 -m server.cli groups-set --id {shlex.quote(project_id)} --file {draft} "
        f"--expected-revision {proj['revision']}\n"
        "在第 3 页刷新分组，核对三种着色和未分配项。如要求导出，再检查覆盖范围并导出实际纹理组，核对文件、面数与警告。"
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
            if polys > UV_POLYGON_WARNING:
                warnings.append(f"纹理组 '{tg}' 面数为 {polys:,} (> {UV_POLYGON_WARNING:,})，提交 Tripo UV 前建议精简或拆分。")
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
    pdir = jobs.store.project_dir(project_id)
    cand_path, source = segment_input(pdir, proj, role, provider, body)
    selected_slot = source["slot"]
    effective_input_mode = source["mode"]
    target_slot = f"parts_{role}_segmented"

    if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
        site_url = "https://studio.tripo3d.ai" if provider == "tripo_web_global" else "https://studio.tripo3d.com"
        role_zh = "头部" if role == "head" else "身体"
        src_desc = f"`projects/{project_id}/{source['input']}`"
        task = source["provider_task_id"] or source.get("source_task_id")
        tid_line = f"\n- 原任务 {task} 仅供追溯。" if task else ""
        copy_line = (f"\n- 已回读的纯几何 FBX，转换模式 {source['copy_mode']}，排除 {source['excluded']} 个三角面。"
                     if source.get("copy_id") else "")
        profile = load_character_profile(pdir)
        prof_block = format_profile_for_prompt(profile, focus_role=role, heading="## 角色外观核对要点（来自角色特征档案）")
        handoff = format_handoff(proj, stage=3, roles=(role,))
        if handoff and source["registered_sha256"] != source["local_sha256"]:
            handoff = "定稿文件与登记指纹不符，暂不引用修复备注。请先核实实际版本。\n"
        instruction = (
            f"# Agent 浏览器 / Tripo 网页端智能拆件任务包 ({project_id} · {role_zh})\n"
            f"- 目标网址: {site_url}（{provider}）\n"
            "按 `.agents/skills/mesh-segmentation-and-grouping/SKILL.md` 核对输入与结果。\n"
            f"- 定稿候选: `{selected_slot}` （rev {proj['revision']}）{tid_line}{copy_line}\n"
            f"- 上传文件 {src_desc}，SHA-256 `{source['input_sha256']}`。{source['reason']}。\n"
            f"- 拆件建议参数: model=`{model}`, granularity=`{granularity}`, split_by_connectivity=`{split_by_connectivity}`, 导出格式 `.glb`\n"
            f"{prof_block}\n"
            f"{handoff}"
            "核对版本、指纹和已有任务。输入变化时重新预检。向用户展示站点、文件、拆件参数、任务数和页面计费，"
            "获准后才上传并执行智能拆件。记录任务号，中断先同步，避免重复扣费。\n"
            "回读拆件 GLB 核对轮廓和运动边界。通过第 3 页导入或使用以下命令，版本冲突时停止并同步。\n"
            f'python3 -m server.cli asset-register --id {shlex.quote(project_id)} --slot {target_slot} '
            f'--file "<导出GLB路径>" --expected-revision {proj["revision"]}'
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
            "input_check": source,
            "revision": proj["revision"],
        }

    prov_info = jobs.settings.inspect_providers().get(provider, {})
    params_summary: Dict[str, Any] = {
        "role": role,
        "selected_slot": selected_slot,
        "target_slot": target_slot,
        "input_mode": effective_input_mode,
        "input_check": source,
        "segmentation_granularity": granularity,
        "split_by_connectivity": split_by_connectivity,
    }
    if body.get("confirmed") is not True:
        return {
            **jobs.preview(proj, provider, prov_info),
            "role": role,
            "selected_slot": selected_slot,
            "resolved_input_mode": effective_input_mode,
            "input_check": source,
            "target_slot": target_slot,
            "model": model,
            "segmentation_granularity": granularity,
            "split_by_connectivity": split_by_connectivity,
            "estimated_tasks": 1,
        }

    if body.get("expected_revision") is None or not body.get("expected_input"):
        raise InvalidInput("请先预检并携带当前版本与 input_check 结果确认拆件。")
    if not prov_info.get("configured"):
        raise InvalidInput(f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥后再正式提交。")

    try:
        v3 = jobs.client(provider)
        if effective_input_mode == "task_id":
            input_source: Any = source["input"]
        else:
            # Upload exactly the bytes reviewed, even if the source is edited during I/O.
            with tempfile.TemporaryDirectory() as tmp:
                snapshot = Path(tmp) / cand_path.name
                shutil.copyfile(cand_path, snapshot)
                if _sha256_file(snapshot) != source["input_sha256"]:
                    raise InvalidInput("上传前文件发生变化，请重新预检。")
                input_source = v3.upload_file(snapshot)
        current = checked_project(jobs.store, project_id, {"expected_revision": proj["revision"]})
        # A long upload can overlap an unregistered edit, even at the same revision.
        segment_input(pdir, current, role, provider, body)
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
    except (StaleRevision, InvalidInput):
        raise
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {
        "dry_run": False,
        "confirmed": True,
        "job": job,
        "target_slot": target_slot,
        "revision": updated["revision"],
    }
