# SPDX-License-Identifier: Apache-2.0
"""Local skeleton input, weight transfer and SpringBone preview workflows."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, Optional

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, read_project, references, register_upload,
)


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
    has_fbx = resolve_rig_fbx_path(pdir, assets) is not None
    instruction = (
        f"# Agent VRM 1.0 绑骨、权重传递与 SpringBone 物理装配任务包 ({project_id} · rev {proj['revision']})\n"
        "- 参考 Skill: `.agents/skills/vrm-rigging-and-springbone/SKILL.md`\n\n"
        "## 当前资产状态\n"
        f"- 源场景 Blend: `projects/{project_id}/work/character.blend` ({'就绪' if has_character else '待生成'})\n"
        f"- 无发绑骨体: `projects/{project_id}/work/rig_input_hairless.glb` ({'就绪' if has_input else '待导出'})\n"
        f"- Tripo VRM 骨骼 FBX: `projects/{project_id}/work/rig_tripo_vrm.fbx` ({'就绪' if has_fbx else '待绑骨'})\n"
        "- CC0 素体权重模板: `assets/donor/donor-vrm.blend`\n"
        f"- 目标产物: `projects/{project_id}/work/character_vrm_ready.blend` & `projects/{project_id}/exports/avatar_preview.vrm`\n"
        f"{notes_block}"
        + (f"\n{prof_block}" if prof_block else "")
        + "\n## 执行规范（严格去发导骨 + 保留本地 MToon 网格）\n"
        "1. **导出无发/无长饰绑骨体**（避免长发/裙尾混淆肩胯骨点）：\n"
        f"   `BLENDER --background --python blender/rig_and_weight.py -- export-rig-input --character-blend projects/{project_id}/work/character.blend --out-glb projects/{project_id}/work/rig_input_hairless.glb --out-meta-json projects/{project_id}/work/rig_input_meta.json --qa-4view projects/{project_id}/work/rig_input_hairless_4view.png`\n"
        "2. **Tripo v3 VRM 仅取骨骼位置**（提交 `POST /v3/animations/rig`, `model=\"v3.0-20260909\"`, `rig_type=\"biped\"`, `spec=\"vrm\"`, `out_format=\"fbx\"`）：\n"
        f"   将返回的 FBX 下载保存至 `projects/{project_id}/work/rig_tripo_vrm.fbx` 并登记：`python3 -m server.cli asset-register --id {project_id} --slot rig_tripo_vrm --file projects/{project_id}/work/rig_tripo_vrm.fbx`。\n"
        "3. **CC0 素体权重传递与网格安全隔离**（大腿环防粘裙、手部与袖口分离、裸肩平滑过渡）：\n"
        "   核对 `parts/groups.json` 的可选 `rig_groups` 与角色自身左右。已标注部件直接按用途赋权，其余自动分类。"
        "若报告远离主体的碎片，按部件名和顶点索引检查原网格，保留有效饰件，禁止直接删除。\n"
        f"   `BLENDER --background --python blender/rig_and_weight.py -- transfer --character-blend projects/{project_id}/work/character.blend --rig-fbx projects/{project_id}/work/rig_tripo_vrm.fbx --rig-meta-json projects/{project_id}/work/rig_input_meta.json --donor-blend assets/donor/donor-vrm.blend --out-blend projects/{project_id}/work/character_rigged.blend --out-report-json projects/{project_id}/work/rig_weight_report.json --qa-pose-png projects/{project_id}/work/rig_pose_qa_4panel.png`\n"
        "   核对权重报告 `audit.rig_groups_by_mesh` 与标注一致，检查 `unweighted == 0`、`sleeve_non_arm_verts == 0`、"
        "`sleeve_hand_or_finger_verts == 0` 且 10 枚指尖骨 `*Distal` 均有主导顶点。目视检查 `rig_pose_qa_4panel.png` 的手指和袖口。\n"
        "4. **SpringBone 骨骼本地化碰撞体 + VRM 1.0 预演导出**：\n"
        f"   `BLENDER --background --python blender/springs_and_vrm.py -- --blend projects/{project_id}/work/character_rigged.blend --out-blend projects/{project_id}/work/character_vrm_ready.blend --out-vrm projects/{project_id}/exports/avatar_preview.vrm --out-springs-json projects/{project_id}/work/springs.json --out-vrm-check-json projects/{project_id}/work/vrm_preview_check.json --out-qa-image projects/{project_id}/work/springbone_chains_4view.png --vrm-name \"{proj.get('name') or project_id} (Preview)\"`\n"
        f"   检查 `springbone_chains_4view.png` 后登记 `work_character_vrm_ready` 与 `export_avatar_preview`。\n"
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


def build_vrm(store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner) -> ProjectResult:
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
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
    if not DONOR_VRM_BLEND.is_file():
        raise InvalidInput(f"缺少 CC0 素体权重文件：{DONOR_VRM_BLEND}")

    rigged = work / "character_rigged.blend"
    transfer = runner.run(BLENDER_SCRIPTS / "rig_and_weight.py", [
        "transfer",
        "--character-blend", str(char_blend),
        "--rig-fbx", str(rig_fbx),
        "--rig-meta-json", str(rig_meta),
        "--donor-blend", str(DONOR_VRM_BLEND),
        "--out-blend", str(rigged),
        "--out-report-json", str(work / "rig_weight_report.json"),
        "--qa-pose-png", str(work / "rig_pose_qa_4panel.png"),
    ])
    if transfer.returncode:
        raise BlenderStepError(f"Blender 权重传递失败 (exit {transfer.returncode})", transfer.stderr[-1200:])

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
