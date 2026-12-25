# SPDX-License-Identifier: Apache-2.0
"""Part segmentation, classification and grouped mesh export."""

from __future__ import annotations

import base64
import json
import shlex
import shutil
import struct
import tempfile
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Sequence

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore, _sha256_file
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, StaleRevision, checked_project, decode_base64_bytes,
    UV_POLYGON_WARNING, hair_rebuild, project_write, read_project, register_upload,
)
from server.services.candidate_checks import COPY_MODES, candidate_file, segment_input
from server.services.candidates import format_handoff
from server.services.pricing import lookup_enabled, price_guidance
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


def compare_parts(store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
                  *, views: bool = False) -> dict:
    """Inspect current files without applying draft offsets or publishing assets."""
    role = body.get("role")
    if role not in ("head", "body") or body.get("expected_revision") is None:
        raise InvalidInput("请指定头部或身体，并提供当前版本。")
    project = checked_project(store, project_id, body)
    slot = project["selected"].get(role)
    if not slot:
        raise InvalidInput("请先为该部位选定候选。")
    pdir = store.project_dir(project_id)
    source = candidate_file(pdir, slot, project["assets"].get(slot, {}))
    split = pdir / "parts" / f"parts_{role}_segmented.glb"
    if not split.is_file() or split.resolve() != split.absolute():
        raise InvalidInput("请先生成或导入对应的拆件 GLB。")
    hashes = [_sha256_file(f) for f in (source, split)]
    registered = [project["assets"].get(key, {}).get("sha256") for key in
                  (slot, f"parts_{role}_segmented")]
    modified = [key for key, old, actual in zip(("source", "split"), registered, hashes)
                if old and old != actual]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = runner.run(BLENDER_SCRIPTS / "segment_comparison.py",
                              [str(source), str(split), tmp], factory_startup=True)
            if proc.returncode:
                raise BlenderStepError("无法对照，请检查两份模型能否在 Blender 打开。",
                                       ((proc.stderr or "") + (proc.stdout or ""))[-1200:])
            report = json.loads((Path(tmp) / "report.json").read_text(encoding="utf-8"))
            binary = Path(tmp) / "views.bin"
            count = sum(report[k]["count"] for k in ("source", "split"))
            if not count or binary.stat().st_size != count * 3 * 9 * 4:
                raise ValueError("视图数据不完整")
            checked_project(store, project_id, body)
            if hashes != [_sha256_file(f) for f in (source, split)]:
                raise InvalidInput("对照期间模型已变化，请重新检查。")
            report.update(role=role, slot=slot, revision=project["revision"], modified=modified,
                          source_sha256=hashes[0], split_sha256=hashes[1])
            if views:
                report["views"] = base64.b64encode(binary.read_bytes()).decode("ascii")
            return report
        except (InvalidInput, StaleRevision):
            raise
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise BlenderStepError(f"无法读取拆件对照：{exc}") from exc


def _editability_hint(roles: Sequence[str]) -> str:
    examples = []
    if "head" in roles:
        examples.append("眼部先区分贴图眼线和立体睫毛，考虑眨眼时如何保留眼妆")
    if "body" in roles:
        examples.append("如有宽袖，看看能否与衣身分别调权重")
    return (
        "按贴图、绑骨、表情和局部替换需求，判断同组内哪些部位值得单独编辑。"
        + "。".join(examples) + "。按需参考 Skill 的 `references/editable-parts.md`。"
    )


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
    compare_cmds = []
    roles = []
    for role, label, model, count in (
        ("head", "头部", head_glb, head_count), ("body", "身体", body_glb, body_count)
    ):
        if not model.is_file():
            continue
        roles.append(role)
        if proj["selected"].get(role):
            compare_cmds.append(shlex.join(["python3", "-m", "server.cli", "compare-parts",
                                             "--id", project_id, "--role", role,
                                             "--expected-revision", str(proj["revision"])]))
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
    protect = ""
    if (pdir / "parts/groups.json").is_file() or (proj.get("groups") or {}).get("texture_groups"):
        protect = "替换已有分组前用 impact protect 保护 groups 阶段。"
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
        + "\n\n对照彩色 ID、原贴图四视图和清单，给 parts[].name 加对应来源前缀。\n"
        + ("如需核对原件和拆件，可用「拆件前后对照」或读取报告（未对应不一定缺面）。\n"
           + "\n".join(compare_cmds) + "\n" if compare_cmds else "")
        + _editability_hint(roles)
        + "仅做分组时沿用现有拆件，把影响后续编辑的限制留在交接里。\n"
        "结合设计判断接缝、附着与运动边界。小件看不清就单独取景，明显悬空可试调 part_nudges 并复查。"
        "只在影响外观或运动的取舍仍不明确时附图询问。\n\n"
        "## 分组与交接\n"
        "按 `.agents/skills/mesh-segmentation-and-grouping/references/group-draft.md` 准备完整草稿。"
        "新增纹理组可能增加 UV 和贴图任务。仅着色或运动方式不同，优先共享纹理，分别设置材质组或物理组。\n"
        "每件在 texture_groups、material_groups、physics_groups 中各归一组。头身坐标独立，纹理组禁止混合头身。\n"
        "可选 rig_groups 仅标注能确认的零件，按角色自身左右，每件至多一个用途。"
        "left_hand、right_hand、left_sleeve、right_sleeve、torso 仅限 upper_body。"
        "waist_chain 可标注 upper_body 或 lower_body 中随髋骨 hips 刚性运动的 fixed 腰链。"
        "随裙摆运动的饰件保留 swing_skirt。"
        "重新拆件后核对旧标注与 part_nudges，省略可能保留旧值，传对象整体替换，{} 清空。\n"
        f"核对版本后保存。{protect}此命令只保存分组。\n"
        f"python3 -m server.cli groups-set --id {shlex.quote(project_id)} --file {draft} "
        f"--expected-revision {proj['revision']}\n"
        "在第 3 页刷新分组，核对三种着色和未分配项。如要求导出，再检查覆盖范围并导出实际纹理组，核对文件、面数与警告。"
        "如有三角面预算或超出 Smart UV 约束，可在保存分组后、导出前按 docs/rework.md 试减副本，采用需由用户决定。"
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
    source_meta = {"stage": "parts_classified"}
    submitted = isinstance(body.get("texture_groups"), dict) and isinstance(body.get("physics_groups"), dict)
    for role, label in (("head", "头部"), ("body", "身体")):
        asset = proj["assets"].get(f"parts_{role}_segmented", {})
        if (asset.get("source_meta") or {}).get("stage") not in ("hair_rebuild", "face_topology", "reduction"):
            continue
        root = store.project_dir(project_id)
        path = root / f"parts/parts_{role}_segmented.glb"
        if not path.is_file() or _sha256_file(path) != asset["sha256"]:
            raise InvalidInput(f"重建后的{label}分件已变化，请重新核对。")
        existing = root / "parts/groups.json"
        groups = body if submitted else (json.loads(existing.read_bytes()) if existing.is_file() else proj["groups"])
        assigned = [part for key, group in groups["texture_groups"].items() if key != "unassigned"
                    for part in group.get("parts", []) if part.startswith(role + "__")]
        if sorted(assigned) != sorted(hair_rebuild.inventory(path, role)):
            raise InvalidInput(f"请为重建后的每个{label}零件核对唯一的纹理分组，再重新导出。")
        source_meta[role + "_sha256"] = asset["sha256"]

    if submitted:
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
            source_meta=source_meta,
            expected_revision=updated["revision"],
        )

    return ProjectResult(updated, {
        "revision": updated["revision"],
        "groups": updated["groups"],
        "exported": exported_info,
        "warnings": warnings,
    })


def _web_segment_bundle(proj, pdir, role, source, *, granularity, split_by_connectivity,
                        requested_copy, price_lookup):
    """Prepare an Agent brief only. A requested conversion is never an upload-ready file."""
    project_id, revision = proj["id"], proj["revision"]
    slot = source["slot"]
    provider = source["target_provider"]
    target = f"parts_{role}_segmented"
    site, url = (("Tripo 国际站", "https://studio.tripo3d.ai") if provider == "tripo_web_global"
                 else ("Tripo 国内站", "https://studio.tripo3d.com"))
    role_name = "头部" if role == "head" else "身体"
    number = slot.removeprefix(f"candidate_{role}_")
    label = f"{role_name} {number}" if number.isdigit() else f"{role_name}定稿（项目版本 {revision}）"
    verified = source.get("copy_mode")
    if requested_copy and verified and verified != requested_copy:
        raise InvalidInput("已验证的副本与所选转换方式不符，请重新核对。")
    mode = verified or requested_copy
    pending = bool(mode and not verified)
    upload_label = f"{label} 的{COPY_MODES[mode]}" if mode else label
    file_label = "首选文件"
    preparation = ""
    if pending:
        file_label = "本地转换源，勿直接上传"
        preparation = (
            f"先在本地准备{COPY_MODES[mode]}。若内置转换失败，可自行另做等价副本，回读验证后再使用。\n"
            f"python3 -m server.cli inspect-candidate --id {shlex.quote(project_id)} --slot {shlex.quote(slot)} "
            f"--expected-revision {revision} --copy {mode}\n"
        )
    elif verified:
        preparation = f"已回读{COPY_MODES[mode]}，排除 {source['excluded']} 个三角面。核对报告和来源。\n"

    task = source["provider_task_id"] or source.get("source_task_id")
    task_note = f"原生成任务 {task} 仅供追溯。\n" if task else ""
    profile = format_profile_for_prompt(load_character_profile(pdir), focus_role=role, heading="## 角色外观核对要点")
    handoff = format_handoff(proj, stage=3, roles=(role,))
    if source["registered_sha256"] != source["local_sha256"]:
        handoff = ""
        approval = "定稿与登记指纹不符，暂不引用修复备注。先在本地核实并重新预检，解决差异前不要上传。\n"
    else:
        approval = (
            "需要授权时按用户限制和页面实价提问，费用条件和技术详情在同一消息下方单列。获准后才上传、提交。\n"
            f"「可以在 {site}上传{upload_label}，花〈报价〉积分做 1 次〈档位〉拆件吗？"
            "遇到格式限制时，我会保留原件，改传同一模型的兼容副本。」\n"
        )
    split_goal = "核对独立配饰是否按连通性分开" if split_by_connectivity else "核对连通分组是否保留"
    protect = ""
    if (pdir / "parts" / f"{target}.glb").exists() or target in proj["assets"]:
        protect = "已有拆件先核对能否复用，替换前用 impact protect 保护 groups 阶段。"
    instruction = (
        f"# {label} · 拆件 · {project_id} · rev {revision}\n"
        f"为当前定稿制作可用于分组的 GLB，首选 {site}。按 `.agents/skills/mesh-segmentation-and-grouping/SKILL.md` 完成拆件、复验和登记。"
        f"先核实定稿、本轮授权和网页历史，已有匹配任务直接找回。{protect}\n"
        f"{_editability_hint((role,))}有需要再试切，边界不清可留待后续重建。\n"
        f"{price_guidance(price_lookup)}\n{approval}"
        "网页总价不明不提交。提交前核对实价，输入版本、站点、参数或报价改变需重新确认。记录任务号，状态或扣费不明时先查清，勿重复提交。\n"
        "网页明确拒绝格式、未创建拆件任务且未扣费时，可根据报错换用已授权、回读通过的等价副本。"
        "反复受阻或预计要花很多时间时，参照 web-segmentation.md 按用户偏好比较网页、本地试切和可用的 API，权衡质量、耗时和费用。"
        "网页授权不含 API 上传或付费。已有单独的 API 预授权和切换许可时按其范围执行。\n\n"
        f"## 本地核对（无需转述）\n{url} · `{slot}` · 建议粒度 `{granularity}`，以网页实际选项为准。\n"
        f"{file_label} `projects/{project_id}/{source['input']}` · SHA-256 `{source['input_sha256']}`。\n"
        f"{preparation}{task_note}{handoff}{profile}\n"
        f"回读拆件 GLB，检查轮廓、着色与运动边界，{split_goal}。试选需要单独编辑的部位，必要时说明留给哪一步处理。核对版本后在第 3 页导入或运行\n"
        f'python3 -m server.cli asset-register --id {shlex.quote(project_id)} --slot {target} '
        f'--file "<导出GLB路径>" --expected-revision {revision}\n'
        "登记后可用「拆件前后对照」复核疑点，未对应不一定缺面。"
    )
    return {
        "dry_run": False,
        "agent_workflow": True,
        "provider": provider,
        "role": role,
        "selected_slot": slot,
        "target_slot": target,
        "web_url": url,
        "agent_instruction": instruction,
        "input_check": None if pending else source,
        "copy_request": {"mode": requested_copy, "source": source} if pending else None,
        "revision": revision,
    }


def segment_agent_bundle(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Bind a handoff to the selected file. This endpoint cannot submit a job."""
    if body.get("confirmed", False) is not False or body.get("expected_revision") is None:
        raise InvalidInput("拆件任务包需要当前版本，不能提交付费任务。")
    role, provider = body.get("role"), body.get("provider")
    if role not in ("head", "body") or not provider:
        raise InvalidInput("请选择拆件部位和通道。")
    proj = checked_project(jobs.store, project_id, body)
    pdir = jobs.store.project_dir(project_id)
    revision = proj["revision"]
    target = f"parts_{role}_segmented"
    label = "头部" if role == "head" else "身体"
    protect = ""
    if target in proj["assets"] or (pdir / "parts" / f"{target}.glb").exists():
        protect = "已有分件先核对能否复用。替换前先保护 groups 阶段，等用户确认采用。"
    if provider == "agent_local":
        if body.get("copy_id") or body.get("web_copy_mode") or body.get("input_mode") not in (None, "auto"):
            raise InvalidInput("本地拆件只使用当前定稿，不能指定上传副本或云端任务。")
        _, source = segment_input(pdir, proj, role, provider, body)
        if source["registered_sha256"] != source["local_sha256"]:
            raise InvalidInput("本地文件与登记的定稿不一致，请先核对版本。")
        instruction = (
            f"# Agent 本地自行拆件 · {label} · {project_id} · rev {revision}\n"
            "仅在本机用 Blender 或本地脚本对定稿副本拆件，不上传、不付费，不转到网页或 API。"
            "按 .agents/skills/mesh-segmentation-and-grouping/SKILL.md 执行。\n"
            f"核对选定槽位 `{source['slot']}`、版本和文件 `projects/{project_id}/{source['local_path']}`"
            f" · SHA-256 `{source['local_sha256']}`。有变化先停止并同步。{protect}\n"
            f"{format_handoff(proj, stage=3, roles=(role,))}"
            f"{format_profile_for_prompt(load_character_profile(pdir), focus_role=role)}\n"
            "先观察多角度与连通块，按材质、遮挡和运动边界判断。粘连处局部试切，保留原件、比例、朝向、法线与已有 UV。"
            f"{_editability_hint((role,))}\n"
            "导出独立命名的多对象 GLB，回读检查轮廓、缺面、着色与可编辑性。交付拆件前后对照，说明疑点。"
            "核对定稿和版本后登记，冲突时停止写入。复核旧分组与偏移，不自动覆盖分组。\n"
            f'python3 -m server.cli asset-register --id {shlex.quote(project_id)} --slot {target} '
            f'--file "<导出GLB路径>" --expected-revision {revision}'
        )
        return dict(agent_workflow=True, provider=provider, role=role, selected_slot=source["slot"],
                    target_slot=target, revision=revision, input_check=source, agent_instruction=instruction)

    preview = segment_parts(jobs, project_id, body)
    if preview.get("agent_workflow"):
        return preview
    source = preview["input_check"]
    request = {k: preview[k] for k in ("provider", "role", "model", "segmentation_granularity", "split_by_connectivity")}
    request.update(expected_revision=revision, confirmed=False, input_mode=preview["resolved_input_mode"])
    if source.get("copy_id"):
        request["copy_id"] = source["copy_id"]
    instruction = (
        f"# Agent API 拆件 · {label} · {project_id} · rev {revision}\n"
        "按 .agents/skills/mesh-segmentation-and-grouping/SKILL.md 执行，任务包不代表上传或付费授权。"
        f"先核对已有任务，避免重复提交。{protect}\n"
        f"{provider} · /mesh/segment · 1 个任务 · {source['slot']} → {target}\n"
        f"预检输入 {source['input']} · SHA-256 {source['input_sha256']}。核对定稿和副本。\n"
        f"本地 POST /api/projects/{project_id}/parts/segment 重新预检\n{json.dumps(request, ensure_ascii=False)}\n"
        "按 docs/stage-approval.md 查 groups 实时授权。若覆盖同一输入、通道和参数，用 approvals 预检和提交。"
        "授权不匹配或有待核实任务先暂停。没有预授权时单独确认上传和付费，说明总费用、参数、任务数和输入版本。"
        "获准后仅以相同请求、预检 input_check 作为 expected_input 和 confirmed=true 提交一次。版本或文件变化先停止。\n"
        f"{price_guidance(preview['agent_price_lookup'])}\n"
        f"核对 provider_task_id，同步并下载到 {target}。检查拆件前后对照、运动边界与分组。{_editability_hint((role,))}"
    )
    return {**preview, "agent_workflow": True, "agent_instruction": instruction}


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
    requested_copy = body.get("web_copy_mode")
    if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
        if requested_copy is not None and (not isinstance(requested_copy, str) or requested_copy not in COPY_MODES):
            raise InvalidInput("未知的拆件副本类型。")
        return _web_segment_bundle(proj, pdir, role, source, granularity=granularity,
                                   split_by_connectivity=split_by_connectivity, requested_copy=requested_copy,
                                   price_lookup=lookup_enabled(jobs.settings))
    if requested_copy is not None:
        raise InvalidInput("API 拆件请先生成并回读副本，使用 copy_id 预检。")

    selected_slot = source["slot"]
    effective_input_mode = source["mode"]
    target_slot = f"parts_{role}_segmented"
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
