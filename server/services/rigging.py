# SPDX-License-Identifier: Apache-2.0
"""Local skeleton input, weight transfer and SpringBone preview workflows."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, publish_outputs, read_project,
    references, register_upload,
)


_inspection_lock = threading.Lock()


def resolve_rig_fbx_path(pdir: Path, assets: Dict[str, Any]) -> Optional[Path]:
    reg = assets.get("rig_tripo_vrm")
    if isinstance(reg, dict) and isinstance(reg.get("path"), str):
        fp = pdir / reg["path"]
        if fp.is_file():
            return fp
    fallback = pdir / "work" / "rig_tripo_vrm.fbx"
    return fallback if fallback.is_file() else None


def export_input(store: ProjectStore, project_id: str, runner: BlenderRunner) -> ProjectResult:
    project = read_project(store, project_id)
    pdir = store.project_dir(project_id)
    char_blend = pdir / "work" / "character.blend"
    if not char_blend.is_file():
        raise InvalidInput("尚未生成 work/character.blend，请先完成第 4 页「一键组装」与比例保存。")

    out_glb = pdir / "work" / "rig_input_hairless.glb"
    out_meta = pdir / "work" / "rig_input_meta.json"
    proc = runner.run(BLENDER_SCRIPTS / "rig_and_weight.py", [
        "export-rig-input",
        "--character-blend", str(char_blend),
        "--out-glb", str(out_glb),
        "--out-meta-json", str(out_meta),
        "--qa-4view", str(pdir / "work" / "rig_input_hairless_4view.png"),
    ])
    if proc.returncode:
        raise BlenderStepError(f"Blender 导出无发绑骨体失败 (exit {proc.returncode})", proc.stderr[-1200:])
    return ProjectResult(project, {
        "path": out_glb.relative_to(pdir).as_posix(),
        "meta_path": out_meta.relative_to(pdir).as_posix(),
    })


def agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)
    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    notes = str(body.get("notes") or "").strip()
    profile = references.load_character_profile(pdir)
    prof_block = references.format_profile_for_prompt(
        profile,
        focus_role="all",
        include_grouping=True,
        heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
    )
    notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""

    work = pdir / "work"
    has_character = (work / "character.blend").is_file()
    has_input = (work / "rig_input_hairless.glb").is_file()
    fbx = resolve_rig_fbx_path(pdir, assets)
    fbx_path = fbx.relative_to(pdir).as_posix() if fbx else "work/rig_tripo_vrm.fbx"
    root = f"projects/{project_id}"
    inspect = (
        f"## 传权重前检查骨架（{project_id} · rev {proj['revision']}）\n"
        "按 `.agents/skills/vrm-rigging-and-springbone/SKILL.md` 的骨架检查步骤操作。\n"
        f"在 `{root}/` 对照 images/ 原画、work/character.blend、parts/groups.json 的 rig_groups、"
        f"{fbx_path}、work/rig_input_meta.json 和已有的 work/rig_corrections.json。\n"
        f"刷新项目版本后运行 `python3 -m server.cli inspect-rig --id {project_id} --expected-revision <最新版本>`。"
        "核对 work/rig_diagnostics.json 中 rig_group_coverage 的缺失和歧义零件、raw 骨骼坐标、层级与标记，"
        "查看 work/rig_skeleton_4view.png、"
        "rig_left_hand.png 和 rig_right_hand.png。区分骨骼错位、分组错误和远处碎片。\n"
        "仅在目视和测量确认错位后，按本地网格截面定位关节。可用临时 Blender 脚本。保留原始 FBX 和网格。"
        "将完整校正方案写到独立临时 JSON，沿用报告的 version、coordinate_space、source_fbx_sha256、"
        "source_geometry_sha256，bones 只列需改的标准骨名与 head/tail 三维坐标。连续关节两端同步。\n"
        "在上述检查命令追加 `--corrections <临时文件>` 保存并复查 *_corrected.png。"
        "汇报修改依据、前后差异和待确认项。无异常时保留当前配置。\n"
    )
    if body.get("inspection_only"):
        return {"ok": True, "agent_workflow": True, "project_id": project_id, "revision": proj["revision"],
                "agent_instruction": inspect + "本次只处理本地骨架检查与校正，停在权重传递前。" + notes_block}
    instruction = (
        f"# Agent VRM 1.0 绑骨、权重传递与 SpringBone 物理装配任务包 ({project_id} · rev {proj['revision']})\n"
        "- 参考 Skill: `.agents/skills/vrm-rigging-and-springbone/SKILL.md`\n\n"
        "## 当前资产状态\n"
        f"- 源场景 Blend: `projects/{project_id}/work/character.blend` ({'就绪' if has_character else '待生成'})\n"
        f"- 无发绑骨体: `projects/{project_id}/work/rig_input_hairless.glb` ({'就绪' if has_input else '待导出'})\n"
        f"- Tripo VRM 骨骼 FBX: `{root}/{fbx_path}` ({'就绪' if fbx else '待绑骨'})\n"
        "- CC0 素体权重模板: `assets/donor/donor-vrm.blend`\n"
        f"- 目标产物: `projects/{project_id}/work/character_vrm_ready.blend` & `projects/{project_id}/exports/avatar_preview.vrm`\n"
        f"{notes_block}"
        + (f"\n{prof_block}" if prof_block else "")
        + "\n## 执行规范（严格去发导骨 + 保留本地 MToon 网格）\n"
        "1. 已有匹配的 FBX 与比例元数据时直接检查骨架。缺少输入时先在第 5 页导出无发绑骨体。\n"
        "2. 缺少 FBX 时优先同步已有任务或手动上传。新付费任务须先展示供应商、接口、输入版本与数量，"
        "获确认后通过 Local Core 提交并登记。仅取骨骼位置。\n"
        f"{inspect}"
        "3. **CC0 素体权重传递与网格安全隔离**（大腿环防粘裙、手部与袖口分离、裸肩平滑过渡）：\n"
        "   核对 `parts/groups.json` 的可选 `rig_groups` 与角色自身左右。已标注部件直接按用途赋权，其余自动分类。"
        "若报告远离主体的碎片，按部件名和顶点索引检查原网格，保留有效饰件，禁止直接删除。\n"
        f"   `BLENDER --background --python-exit-code 1 --python blender/rig_and_weight.py -- transfer --character-blend projects/{project_id}/work/character.blend --rig-fbx {root}/{fbx_path} --rig-meta-json projects/{project_id}/work/rig_input_meta.json --donor-blend assets/donor/donor-vrm.blend --out-blend projects/{project_id}/work/character_rigged.blend --out-report-json projects/{project_id}/work/rig_weight_report.json --qa-pose-png projects/{project_id}/work/rig_pose_qa_4panel.png`\n"
        "   核对权重报告 `audit.rig_groups_by_mesh` 与标注一致，检查 `unweighted == 0`、`sleeve_non_arm_verts == 0`、"
        "`sleeve_hand_or_finger_verts == 0` 且 10 枚指尖骨 `*Distal` 均有主导顶点。目视检查 `rig_pose_qa_4panel.png` 的手指和袖口。\n"
        "4. **SpringBone 骨骼本地化碰撞体 + VRM 1.0 预演导出**：\n"
        f"   `BLENDER --background --python-exit-code 1 --python blender/springs_and_vrm.py -- --blend projects/{project_id}/work/character_rigged.blend --out-blend projects/{project_id}/work/character_vrm_ready.blend --out-vrm projects/{project_id}/exports/avatar_preview.vrm --out-springs-json projects/{project_id}/work/springs.json --out-vrm-check-json projects/{project_id}/work/vrm_preview_check.json --out-qa-image projects/{project_id}/work/springbone_chains_4view.png --vrm-name \"{proj.get('name') or project_id} (Preview)\"`\n"
        f"   检查 `springbone_chains_4view.png` 后登记 `work_character_vrm_ready` 与 `export_avatar_preview`。\n"
        f"   有裙摆时运行 `python3 -m server.cli inspect-skirt --id {project_id} --expected-revision <最新版本>`，"
        "核对实际读取的 VRM、外裙与饰品的权重和峰值位置。用第五页「裙摆动态验收」"
        "对照行走、收脚、静止左右横拖和急停的物理开关，记录机位、帧号与涉及的裙链。"
        "结合接触记录检查实际网格的穿模、翻折和回落。"
        "有关联饰品时，打开「饰品跟随」指定挂点与参考面，按贴合、独立悬摆或跟腿的预期复核峰值和邻帧。\n"
        "5. 完成后请用户在第 5 页点击 **「↻ 刷新预览」** 检查行走/T-Pose/甩动物理与手部握拳效果。"
    )
    return {
        "ok": True, "agent_workflow": True, "project_id": project_id,
        "revision": proj["revision"], "agent_instruction": instruction,
    }


def upload_fbx(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    project = checked_project(store, project_id, body)
    filename = Path(str(body.get("filename") or "rig_tripo_vrm.fbx").strip()).name
    if Path(filename).suffix.lower() != ".fbx":
        raise InvalidInput("骨骼文件仅支持 .fbx 格式")
    encoded = str(body.get("content_base64") or "").strip()
    if not encoded:
        raise InvalidInput("Missing content_base64")
    if "," in encoded and encoded.startswith("data:"):
        encoded = encoded.split(",", 1)[1]
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise InvalidInput(f"Invalid base64 payload: {exc}") from exc
    if not raw:
        raise InvalidInput("Empty file payload")

    slot = "rig_tripo_vrm"
    updated = register_upload(
        store, project_id, slot, raw, ".fbx",
        {"stage": "manual_rig_fbx", "original_filename": filename}, project["revision"],
    )
    return ProjectResult(updated, {"revision": updated["revision"], "path": updated["assets"][slot]["path"]})


def _rig_inputs(pdir, project):
    work = pdir / "work"
    char_blend = work / "character.blend"
    rig_meta = work / "rig_input_meta.json"
    rig_fbx = resolve_rig_fbx_path(pdir, project.get("assets") or {})
    if not char_blend.is_file():
        raise InvalidInput("缺少 work/character.blend，请先完成第 4 页组装。")
    if not rig_meta.is_file():
        raise InvalidInput("缺少 work/rig_input_meta.json，请先导出无发绑骨体。")
    if rig_fbx is None:
        raise InvalidInput("尚未找到骨骼 FBX (work/rig_tripo_vrm.fbx)。")
    return rig_fbx, ["--character-blend", str(char_blend), "--rig-fbx", str(rig_fbx), "--rig-meta-json", str(rig_meta)]


def _inspection_inputs(work, fbx):
    # Cheap Studio freshness check. Blender separately verifies the actual hashes on every transfer.
    files = [fbx, work / "character.blend", work / "rig_input_meta.json", work / "parts_classified.blend",
             work.parent / "parts" / "groups.json", work / "rig_corrections.json"]
    return {str(p.relative_to(work.parent)): p.stat().st_mtime_ns for p in files if p and p.is_file()}


def inspection_summary(work, fbx):
    saved = work / "rig_corrections.json"
    report = work / "rig_diagnostics.json"
    state = {"saved": saved.is_file(), "stale": report.exists()}
    if saved.is_file():
        try:
            state["enabled"] = json.loads(saved.read_text(encoding="utf-8")).get("enabled", True)
        except (ValueError, OSError, AttributeError):
            state["unreadable"] = True
    try:
        if not report.is_file():
            return state
        data = json.loads(report.read_text(encoding="utf-8"))
        if data.get("inputs") != _inspection_inputs(work, fbx):
            return state
        counts = {key: sum(bool(bone["flags"]) for bone in data[key].values())
                  for key in ("raw", "corrected") if key in data}
        return {**state, "stale": False, "stamp": str(report.stat().st_mtime_ns), "counts": counts,
                "mesh_issues": data["mesh_issues"], "hand_vertices": data["hand_vertices"],
                "rig_group_coverage": data.get("rig_group_coverage"), "correction": data["correction"]}
    except (ValueError, OSError, AttributeError, KeyError, TypeError):
        return state


def inspect_rig(store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner) -> ProjectResult:
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("需要整数 expected_revision")
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    work = pdir / "work"
    fbx, args = _rig_inputs(pdir, project)
    inputs = _inspection_inputs(work, fbx)
    patch = None
    if "enabled" in body:
        if type(body["enabled"]) is not bool or "corrections" in body:
            raise InvalidInput("请单独设置 enabled 布尔值")
        try:
            patch = json.loads((work / "rig_corrections.json").read_text(encoding="utf-8"))
            patch["enabled"] = body["enabled"]
        except (OSError, ValueError, TypeError) as exc:
            raise InvalidInput("无法读取已保存的骨架校正") from exc
    elif "corrections" in body:
        patch = body["corrections"]
        if not isinstance(patch, dict) or patch.get("enabled", True) is not True:
            raise InvalidInput("请提供有效的骨架校正对象")
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        stage = Path(tmp)
        candidate = stage / "rig_corrections.json"
        if patch is not None:
            candidate.write_text(json.dumps(patch, indent=2) + "\n", encoding="utf-8")
            args.extend(["--corrections", str(candidate)])
        proc = runner.run(BLENDER_SCRIPTS / "rig_and_weight.py", [
            "inspect-rig", *args, "--out-dir", str(stage),
        ], factory_startup=True)
        if proc.returncode:
            detail = ((proc.stderr or "") + (proc.stdout or ""))[-1200:]
            raise BlenderStepError("骨架检查失败，未更新校正或诊断图", detail)
        report = stage / "rig_diagnostics.json"
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
            images = [stage / f"rig_{name}{suffix}.png"
                      for suffix in (["", "_corrected"] if "corrected" in data else [""])
                      for name in ("skeleton_4view", "left_hand", "right_hand")]
            if patch is not None and patch.get("enabled", True) and not data.get("corrected"):
                raise ValueError("Missing corrected skeleton")
            if not data.get("raw") or any(not p.is_file() or not p.stat().st_size for p in images):
                raise ValueError("Missing inspection output")
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            raise BlenderStepError("骨架检查产物不完整", str(exc)) from exc
        checked_project(store, project_id, body)
        if inputs != _inspection_inputs(work, fbx):
            raise InvalidInput("检查期间绑骨输入发生变化，请刷新后重试")
        registrations = []
        if patch is not None:
            registrations.append(("rig_corrections", candidate, "inspect_rig"))
            inputs["work/rig_corrections.json"] = candidate.stat().st_mtime_ns
        data["inputs"] = inputs
        report.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        outputs = {work / p.name: p for p in [*images, report]}
        try:
            project = publish_outputs(store, project, stage, outputs, registrations, _inspection_lock)
        except OSError as exc:
            raise BlenderStepError("保存骨架检查失败", str(exc)) from exc
    return ProjectResult(project, {"revision": project["revision"], "report": "work/rig_diagnostics.json",
                                   "inspection": inspection_summary(work, fbx)})


def build_vrm(store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner) -> ProjectResult:
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    work = pdir / "work"
    _, inputs = _rig_inputs(pdir, project)
    if not DONOR_VRM_BLEND.is_file():
        raise InvalidInput(f"缺少 CC0 素体权重文件：{DONOR_VRM_BLEND}")

    rigged = work / "character_rigged.blend"
    transfer = runner.run(BLENDER_SCRIPTS / "rig_and_weight.py", [
        "transfer", *inputs,
        "--donor-blend", str(DONOR_VRM_BLEND),
        "--out-blend", str(rigged),
        "--out-report-json", str(work / "rig_weight_report.json"),
        "--qa-pose-png", str(work / "rig_pose_qa_4panel.png"),
    ])
    if transfer.returncode:
        detail = (transfer.stdout or "") + (transfer.stderr or "")
        if "rig_corrections.json" in detail:
            raise BlenderStepError("校正与当前输入不匹配，请检查骨架后停用或更新校正。", detail[-1200:])
        raise BlenderStepError(f"Blender 权重传递失败 (exit {transfer.returncode})", detail[-1200:])

    ready = work / "character_vrm_ready.blend"
    preview = pdir / "exports" / "avatar_preview.vrm"
    springs = runner.run(BLENDER_SCRIPTS / "springs_and_vrm.py", [
        "--blend", str(rigged),
        "--out-blend", str(ready),
        "--out-vrm", str(preview),
        "--out-springs-json", str(work / "springs.json"),
        "--out-vrm-check-json", str(work / "vrm_preview_check.json"),
        "--out-qa-image", str(work / "springbone_chains_4view.png"),
        "--vrm-name", f"{project.get('name') or project_id} (Preview)",
    ])
    if springs.returncode:
        raise BlenderStepError(
            f"Blender SpringBone 与预演 VRM 导出失败 (exit {springs.returncode})", springs.stderr[-1200:]
        )

    # Verify both outputs before either registration can advance the revision.
    for path in (ready, preview):
        if not path.is_file() or not path.stat().st_size:
            raise BlenderStepError("Blender 未生成绑骨预览产物", str(path))
    updated = store.register_asset(
        project_id, "work_character_vrm_ready", ready,
        source_meta={"stage": "rig_and_springbone"}, expected_revision=project["revision"],
    )
    updated = store.register_asset(
        project_id, "export_avatar_preview", preview,
        source_meta={"stage": "preview_vrm"}, expected_revision=updated["revision"],
    )
    return ProjectResult(updated, {"revision": updated["revision"], "project": updated})
