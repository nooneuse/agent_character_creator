# SPDX-License-Identifier: Apache-2.0
"""Stage 6 expression authoring and transactional publication of local previews."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, ContextManager, Dict

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore
from server.services import BlenderStepError, InvalidInput, ProjectResult, checked_project, read_project, references


def agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)
    pdir = store.project_dir(project_id)
    has_ready = (pdir / "work" / "character_vrm_ready.blend").is_file()
    notes = str(body.get("notes") or "").strip()
    profile = references.load_character_profile(pdir)
    prof_block = references.format_profile_for_prompt(
        profile,
        focus_role="head",
        include_grouping=False,
        heading="## 当前角色头部与神态特征档案（自动注入，来自 work/character_profile.json）",
    )
    notes_block = f"\n## 用户补充观察与要求\n{notes}\n" if notes else ""

    work = f"projects/{project_id}/work"
    blend = f"{work}/character_vrm_ready.blend"
    vrm = f"projects/{project_id}/exports/avatar_preview.vrm"
    check = f"{work}/vrm_preview_check.json"
    instruction = (
        f"# 阶段 6 · VRM 1.0 表情制作（{project_id} · rev {proj['revision']}）\n"
        f"- 绑骨场景 `{blend}`（{'就绪' if has_ready else '需先完成第 5 页绑骨物理'}）\n"
        "- 制作流程见 `.agents/skills/vrm-facial-expressions/SKILL.md`。\n"
        f"{notes_block}{prof_block}\n"
        "按当前 `Tex_head` 和虹膜包围盒定位眼睑与口唇。睁眼到闭眼沿用原上眼线网格和 UV，保留眼尾形状。\n"
        "首次制作按眼白、表情、眼睑精修的顺序保留三份备份。已有表情的局部修改在当前版本副本上进行，保留 Shape Keys 和 VRM 绑定。\n\n"
        "1. 检查眼白与虹膜的深度。需要修复独立眼白时，去掉 `--inspect-only`，用 `--backup-blend` 保存 "
        f"`{work}/character_vrm_pre_eye_fix.blend` 并核对修复结果。\n"
        f"   `BLENDER --background --python blender/fix_eye_sclera.py -- --blend {blend} --inspect-only "
        f"--out-report-json {work}/qa_eye_depth_before.json`\n"
        "2. 首次制作从通过验收的眼白基线生成 13 个表情、预览 VRM 和表情图。全量重做时先恢复对应基线。\n"
        f"   `BLENDER --background --python blender/expressions_vrm.py -- --blend {blend} "
        f"--backup-blend {work}/character_vrm_pre_expressions.blend --out-vrm {vrm} "
        f"--out-vrm-check-json {check} --out-qa-image {work}/expressions_13_grid.png`\n"
        "3. 需要精修眼睑时，从表情制作后的基线运行。\n"
        f"   `BLENDER --background --python blender/fix_eyelid_curtain.py -- --blend {blend} "
        f"--backup-blend {work}/character_vrm_pre_eyelid_fix.blend --out-vrm {vrm} "
        f"--out-vrm-check-json {check} --out-qa-after {work}/qa_eyelid_after.png`\n\n"
        "在第 6 页从正面和两侧拖动眨眼，检查眼线贴合、全闭覆盖、笑眼和五种口型，核对导出的 13 个表情绑定。"
        "遇到视觉缺陷或历史旧资产迁移时，查阅 `.agents/skills/vrm-facial-expressions/references/eye-eyelid-polish.md` 对应章节。\n"
        "验收后登记 `work_character_vrm_ready` 和 `export_avatar_preview`，每次带上 `--expected-revision`，冲突时先同步项目状态。"
    )
    return {
        "ok": True, "agent_workflow": True, "project_id": project_id,
        "revision": proj["revision"], "agent_instruction": instruction,
    }


def build(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner, publish_lock: ContextManager,
) -> ProjectResult:
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    vrm_ready = pdir / "work" / "character_vrm_ready.blend"
    pre_backup = pdir / "work" / "character_vrm_pre_expressions.blend"
    if not vrm_ready.is_file() and not pre_backup.is_file():
        raise InvalidInput("尚未生成 work/character_vrm_ready.blend，请先完成第 5 页「绑骨物理」装配。")

    out_vrm = pdir / "exports" / "avatar_preview.vrm"
    check_json = pdir / "work" / "vrm_preview_check.json"
    qa_grid = pdir / "work" / "expressions_13_grid.png"
    try:
        with tempfile.TemporaryDirectory(dir=pdir, prefix=".expressions-") as tmp, ExitStack() as cleanup:
            staging = Path(tmp)
            # Blender resolves // paths relative to the open blend. Keep the copy beside the original.
            blend = vrm_ready.with_name(f"{staging.name}.blend")
            cleanup.callback(blend.unlink, missing_ok=True)
            cleanup.callback(Path(f"{blend}1").unlink, missing_ok=True)
            outputs = {
                vrm_ready: blend,
                out_vrm: staging / out_vrm.name,
                check_json: staging / check_json.name,
            }
            baseline = pre_backup if pre_backup.is_file() else vrm_ready
            shutil.copy2(baseline, blend)
            if baseline == vrm_ready:
                outputs[pre_backup] = staging / pre_backup.name
                shutil.copy2(blend, outputs[pre_backup])

            proc = runner.run(BLENDER_SCRIPTS / "expressions_vrm.py", [
                "--blend", str(blend),
                "--out-vrm", str(outputs[out_vrm]),
                "--out-vrm-check-json", str(outputs[check_json]),
                "--out-qa-image", str(staging / qa_grid.name),
            ])
            if proc.returncode:
                raise BlenderStepError(
                    f"Blender 生成 13 套表情失败 (exit {proc.returncode})", (proc.stderr or proc.stdout or "")[-1200:]
                )
            if not blend.is_file() or not blend.stat().st_size:
                raise ValueError("Blender 未生成有效的工作 Blend")
            if not outputs[out_vrm].is_file() or not outputs[out_vrm].stat().st_size:
                raise ValueError("Blender 未生成新的预览 VRM")
            if not outputs[check_json].is_file():
                raise ValueError("Blender 未生成新的 VRM 检查报告")
            report = json.loads(outputs[check_json].read_text(encoding="utf-8"))
            if not isinstance(report, dict):
                raise ValueError("Blender 未生成有效的 VRM 检查报告")
            report["vrm_path"] = str(out_vrm)
            outputs[check_json].write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
            outputs[qa_grid] = staging / qa_grid.name
            if not outputs[qa_grid].is_file() or not outputs[qa_grid].stat().st_size:
                raise ValueError("Blender 未生成新的表情 QA 图")
            updated = _publish(store, project, staging, outputs, blend, outputs[out_vrm], publish_lock)
    except (OSError, ValueError) as exc:
        raise BlenderStepError(f"生成或保存表情预览失败：{exc}") from exc

    return ProjectResult(updated, {"revision": updated["revision"], "project": updated})


def _publish(
    store: ProjectStore, project: Dict[str, Any], staging: Path, outputs: Dict[Path, Path],
    blend: Path, vrm: Path, publish_lock: ContextManager,
) -> Dict[str, Any]:
    # Prepare both slot copies and their manifest together. Neither registration is visible on its own.
    project_id = project["id"]
    pdir = store.project_dir(project_id)
    staged_store = ProjectStore(staging / "registry")
    manifest = staged_store.manifest_path(project_id)
    manifest.parent.mkdir()
    manifest.write_text(json.dumps(project), encoding="utf-8")
    updated = project
    for slot, source, stage in (
        ("work_character_vrm_ready", blend, "expressions_13"),
        ("export_avatar_preview", vrm, "preview_vrm_with_expressions"),
    ):
        updated = staged_store.register_asset(
            project_id, slot, source, source_meta={"stage": stage}, expected_revision=updated["revision"]
        )
        rel = updated["assets"][slot]["path"]
        outputs[pdir / rel] = manifest.parent / rel

    # Keep a rollback link to each previous file until the manifest swap succeeds.
    with publish_lock, ExitStack() as rollback:
        store._assert_revision(store.get_project(project_id), project["revision"])
        for index, (dest, source) in enumerate(outputs.items()):
            if dest.exists():
                previous = staging / f"previous-{index}"
                try:
                    os.link(dest, previous)
                except OSError:
                    shutil.copy2(dest, previous)
                source.replace(dest)
                rollback.callback(previous.replace, dest)
            else:
                source.replace(dest)
                rollback.callback(dest.unlink, missing_ok=True)
        store._assert_revision(store.get_project(project_id), project["revision"])
        manifest.replace(store.manifest_path(project_id))
        rollback.pop_all()
    return updated
