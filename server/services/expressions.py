# SPDX-License-Identifier: Apache-2.0
"""Stage 6 expression authoring and transactional publication of local previews."""

from __future__ import annotations

import json
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, ContextManager, Dict

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, publish_outputs, read_project, references,
)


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
        "先说明本次改动范围。已有用户认可的睁眼、闭眼、静态唇形或口型时，分别注明保留项和参考版本。\n"
        "按当前 `Tex_head`、虹膜与唇角定位，核实面部网格。保留原上眼线网格和 UV、眼尾和中性唇缘体积。\n"
        "眼部问题先逐层隐藏几何再查贴图，参见 `.agents/skills/vrm-facial-expressions/references/eye-eyelid-polish.md`。"
        "嘴部精修参见 `.agents/skills/vrm-facial-expressions/references/mouth-polish.md`。\n\n"
        "## 局部返工\n"
        "从最近认可的 Blend 和同版 VRM 的副本开始，在项目 work/ 内按次备份可能覆盖的模型、贴图、报告和验收图。"
        "只修改目标区域和相关 Shape Keys，保留其他形变和 VRM 绑定。跳过下方生成步骤，导出修订版并验收。\n\n"
        "## 仅首次制作或用户明确要求全量重做时使用\n"
        "全量重做前保留当前版本，核实表情前备份内容后恢复到工作副本。按实际执行的步骤保留备份。\n"
        "1. 检查眼白与虹膜的深度。需要修复独立眼白时，去掉 `--inspect-only`，用 `--backup-blend` 保存 "
        f"`{work}/character_vrm_pre_eye_fix.blend` 并核对修复结果。\n"
        f"   `BLENDER --background --python-exit-code 1 --python blender/fix_eye_sclera.py -- --blend {blend} --inspect-only "
        f"--out-report-json {work}/qa_eye_depth_before.json`\n"
        "2. 从通过验收的眼白基线生成 13 个表情、预览 VRM 和表情图。\n"
        f"   `BLENDER --background --python-exit-code 1 --python blender/expressions_vrm.py -- --blend {blend} "
        f"--backup-blend {work}/character_vrm_pre_expressions.blend --out-vrm {vrm} "
        f"--out-vrm-check-json {check} --out-qa-image {work}/expressions_13_grid.png`\n"
        "3. 仅在确认需要眼皮帘片时，在表情制作后的副本上试跑，核对睁眼妆容有无误擦。\n"
        f"   `BLENDER --background --python-exit-code 1 --python blender/fix_eyelid_curtain.py -- --blend {blend} "
        f"--backup-blend {work}/character_vrm_pre_eyelid_fix.blend --out-vrm {vrm} "
        f"--out-vrm-check-json {check} --out-qa-after {work}/qa_eyelid_after.png`\n\n"
        "## 导出与验收（含局部返工）\n"
        "核对导出的 13 个表情绑定、骨架、弹簧和碰撞体。刷新第 6 页并确认加载本次预览。关闭自动眨眼和循环口型，逐项重置权重。"
        "在正面和斜侧分别从 0 拖动 `blink` 和 `happy` 到 1，重点看 0.30、0.50、0.65、0.85 附近。"
        "用正常眨眼对照笑眼，检查虹膜中央是否提前被皮肤遮住、闭眼有无残影、睁眼下睫毛是否保留。\n"
        "检查放松、左右单眼眨眼与五个元音，缺少滑块的中间态在 Blender 补查。"
        "侧面和微仰角检查闭嘴双缝、唇缘前突和口腔外露，再试开心叠加说话、自动眨眼和循环口型。恢复原播放设置。"
        "同机位对照已认可版本，复核同一表情中未修改的区域，说明改动、保留项和未验证项。\n"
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
            updated = publish_outputs(store, project, staging, outputs, [
                ("work_character_vrm_ready", blend, "expressions_13"),
                ("export_avatar_preview", outputs[out_vrm], "preview_vrm_with_expressions"),
            ], publish_lock)
    except (OSError, ValueError) as exc:
        raise BlenderStepError(f"生成或保存表情预览失败：{exc}") from exc

    return ProjectResult(updated, {"revision": updated["revision"], "project": updated})
