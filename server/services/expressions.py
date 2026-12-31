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
    BlenderStepError, InvalidInput, ProjectResult, checked_project, publish_outputs, expression_art, face_topology, references,
)


EXPRESSION_CHECKS = (
    "按 `.agents/skills/vrm-facial-expressions/SKILL.md` 制作和验收。对照确认图和修注还原表情幅度、眼线粗细和口腔明暗。先分层核实眼白覆盖和双眉重影，保留中性眼妆。\n"
    "在导出的 VRM 上打开「表情结构检查」，按改动范围对照原貌、过渡、满幅和变化图。用「面部参照」核对原貌眼位、鼻尖和唇缝，分开看眼缝落点与弧度，口型分档看开口位置并从斜侧复查嘴角。\n"
    "- 用「眼线测量」比较睁眼、眨眼和笑眼，在「眼线走势」看高低、弧度和细线，核对采样落点，测不准时看原图。粗细变化与确认图不符时定位原因。"
    "无意的变化就调整再看。对照设定图检查眼窝线位置、形状和深浅、刘海是否被面部遮断。放大眼尾，切换原件与当前，疑似遮挡时用「同位分层」定位。"
    "眼部改动用「闭眼与眼角」核对分件和睁眼对照，回完整造型复查峰值，未验证项手动补查。保持睁眼情绪不变，拖动眨眼滑杆确认能闭合再睁开。\n"
    "- 有原件时用「原件对照」核对静止唇缝的位置、宽度和弧线。检查两侧嘴角和唇缝是否连续。"
    "五元音再看正面分件着色，复核嘴角孤立色块。眼皮或嘴周改动用「肤色连续性」核对底色、灰模和材质分区。黄圈和变化量只用于定位，恢复全部分件后用原材质确认。\n"
    "- 改过脸形时，用「原貌轮廓」核对两版脸部选件和偏移处，回原材质确认。无原件用「侧脸轮廓」。左右慢转看远侧下眼睑与脸颊。眼睑截断眼线、面部接缝突起成台阶都属于结构性错误。\n\n"
    "本次范围内发现任何结构性错误都要在副本上修复并复验，包括原有缺陷。"
    "交付前用 status 核对 VRM。仍有错误或关键项未验证时，保留副本并说明问题，不能判定通过。"
    "照图偏差修后复验，结构冲突附图请用户取舍。"
)


# Unversioned workspaces keep their original PR106 protocol.
EXPRESSION_REVIEW = EXPRESSION_CHECKS + "\n" + (
    "按 docs/expression-review.md 组织独立验收。首次送验用 node server/expression_review.mjs start 准备首看图，"
    "请一位不继承上下文的新评审只看 blind 目录，封存第一印象后再给范围、设定和同版预览。不得转发本任务包或修复记录。"
    "由评审复用下列检查，已有同版证据按需复核。返修交原评审定向复验。不能独立评审时明确标为待验。\n"
)


def agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(store, project_id, body)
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

    blend = f"projects/{project_id}/work/character_vrm_ready.blend"
    vrm = f"projects/{project_id}/exports/avatar_preview.vrm"
    art = expression_art.targets(pdir, proj)
    instruction = (
        f"# 阶段 6 · VRM 1.0 表情制作（{project_id} · rev {proj['revision']}）\n"
        f"- 工作场景 `{blend}`（{'就绪' if has_ready else '需先完成第 5 页绑骨物理'}）\n"
        f"- 预览输出 `{vrm}`\n"
        f"{notes_block}{prof_block}\n"
        "根据当前角色的面部结构自主选择制作方法，保留角色神态。先备份，在副本上操作。\n"
        "- 首次制作或用户明确要求全量重做时，从核实过的表情前场景制作 13 个预设。\n"
        "- 局部返工从最近认可的 Blend 和同版 VRM 开始，跳过全量生成，保留未指定修改的形变和绑定。\n"
        "- 要求面部减面时，保留未减版，用第六页「面部试减」或 docs/avatar-reduction.md 的 expression-plan 和 "
        "expression-reduce 从同版登记文件生成副本。只对最终交付稿派审一次，接回由用户决定。\n"
        "- 首次制作或要求新增视线时，按眼部结构选择 VRM LookAt 眼骨或方向表情，保留基础 13 项。"
        "未要求修改视线时保留现有视线。\n\n"
        f"{expression_art.brief(art)}"
        f"{face_topology.review(pdir, proj)}"
        f"{EXPRESSION_CHECKS}\n"
        "在 Studio 第 6 页逐项看表情，再检查联动。局部返工聚焦受影响的表情。另核对 13 个预设绑定。"
        "有视线时检查四向极限、四个对角极限（横纵同时拉满）和回正。"
        "在完全睁眼及半眨眼、微笑等不同开合状态下复查对角视线。正面和斜侧面看双眼，"
        "确认虹膜和高光不穿出眼睑，也不被眼白异常遮挡。遇到残线时可用「同帧诊断」对照底色、灰模和线框。注明缺失方向或未验证项。\n"
        "仅在验收通过后登记 `work_character_vrm_ready` 和 `export_avatar_preview`，每次使用最新 `--expected-revision`，冲突时停止写入并同步。"
    )
    return {
        "ok": True, "agent_workflow": True, "project_id": project_id,
        "revision": proj["revision"], "agent_instruction": instruction, "expression_art": art,
    }


def build(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner, publish_lock: ContextManager,
) -> ProjectResult:
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    if (pdir / expression_art.ACTIVE).exists() or (pdir / expression_art.PENDING).exists():
        raise InvalidInput("已有表情设定图，请通过第六阶段任务包照图制作，不能用旧生成器覆盖。")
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
                for line in (proc.stderr or "").splitlines():
                    if line.startswith("ACC_FACE_REVIEW: "):
                        raise BlenderStepError(line.removeprefix("ACC_FACE_REVIEW: "))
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
            preview_meta = {"stage": "preview_vrm_with_expressions"}
            if "expression_surfaces" in report:
                preview_meta["expression_surfaces"] = report["expression_surfaces"]
            updated = publish_outputs(store, project, staging, outputs, [
                ("work_character_vrm_ready", blend, "expressions_13"),
                ("export_avatar_preview", outputs[out_vrm], preview_meta),
            ], publish_lock)
    except (OSError, ValueError) as exc:
        raise BlenderStepError(f"生成或保存表情预览失败：{exc}") from exc

    return ProjectResult(updated, {"revision": updated["revision"], "project": updated})
