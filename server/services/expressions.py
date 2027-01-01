# SPDX-License-Identifier: Apache-2.0
"""Stage 6 has one production entry: author against approved art."""

from __future__ import annotations

from typing import Any, Dict

from server.project_store import ProjectStore
from server.services import InvalidInput, checked_project, expression_art, face_topology, references


EXPRESSION_CHECKS = (
    "按 `.agents/skills/vrm-facial-expressions/SKILL.md` 制作和验收。对照确认图和修注还原表情幅度、眼线粗细和口腔明暗。先分层核实眼白覆盖和双眉重影，保留中性眼妆。\n"
    "在导出的 VRM 上打开「表情结构检查」，按改动范围对照原貌、过渡、满幅和变化图。用「面部参照」核对原貌眼位、鼻尖和唇缝，分开看眼缝落点与弧度，口型分档看开口位置并从斜侧复查嘴角。\n"
    "- 先同机位看全脸原貌、过渡、峰值与回正。复查下巴轮廓、口周偏色、贴图与左右明暗，切换底色、灰模和灯光查因。跨稿用 expression_frames.mjs --camera-from 复用机位，核对骨架警告和实际构图。\n"
    "- 逐项看睁眼、眨眼和笑眼。「眼线测量」主要用于眨眼和清晰闭眼的笑眼。在「眼线走势」核对采样落点。睁眼易混入虹膜、眼窝线或下睫毛，改看原图、斜侧和分层。粗细变化与确认图不符时定位原因。"
    "无意的变化就调整再看。对照设定图检查眼窝线位置、形状和深浅、刘海是否被面部遮断。放大眼尾，切换原件与当前，疑似遮挡时用「同位分层」定位。"
    "眼部改动用「闭眼与眼角」核对分件和睁眼对照，回完整造型复查峰值，未验证项手动补查。保持睁眼情绪不变，拖动眨眼滑杆确认能闭合再睁开。\n"
    "- 有原件时用「原件对照」核对静止唇缝的位置、宽度和弧线。检查两侧嘴角和唇缝是否连续。"
    "五元音再看正面分件着色，复核嘴角孤立色块。眼皮或嘴周改动用「肤色连续性」核对底色、灰模和材质分区。黄圈和变化量只用于定位，恢复全部分件后用原材质确认。\n"
    "- 改过脸形时，用「原貌轮廓」核对两版脸部选件和偏移处，回原材质确认。无原件用「侧脸轮廓」。左右慢转看远侧下眼睑与脸颊。眼睑截断眼线、面部接缝突起成台阶都属于结构性错误。\n\n"
    "本次范围内发现任何结构性错误都要在副本上修复并复验，包括原有缺陷。"
    "交付前用 status 核对 VRM 和 expressionReview 中的结构联动、逐图差异和证据。仍有错误或关键项未验证时，保留副本并说明问题，不能判定通过。"
    "照图偏差修后复验，结构冲突附图请用户取舍。"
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
    if art["missing"] or art["stale"]:
        # Never issue a production plan against an incomplete set, even for an
        # existing avatar. Preview and scoped edits have separate entry points.
        return dict(ok=True, agent_workflow=True, project_id=project_id, revision=proj["revision"],
                    expression_art=art, needs_expression_art=True,
                    agent_instruction=(
                        f"# 第六阶段前置 · 补齐表情设定图（{project_id} · rev {proj['revision']}）\n"
                        f"{notes_block}首次制作和全量重做共用六格。先保留已有成品，暂不制作、登记或验收。"
                        "局部修复请从第六页局部精修进入。\n"
                        + expression_art.selection(art)))
    instruction = (
        f"# 阶段 6 · VRM 1.0 表情制作（{project_id} · rev {proj['revision']}）\n"
        f"- 工作场景 `{blend}`（{'就绪' if has_ready else '需先完成第 5 页绑骨物理'}）\n"
        f"- 预览输出 `{vrm}`\n"
        f"{notes_block}{prof_block}\n"
        "本轮要求与当前确认图、修注决定表情。角色档案与旧记录只用于核对结构和保护项。先备份，在副本上操作。\n"
        "- 首次制作或用户明确要求全量重做时，从核实过的表情前场景制作 13 个预设。\n"
        "- 仅局部返工请切换到第六页局部精修任务包，从最近认可的 Blend 和同版 VRM 开始，跳过全量生成，保留未指定修改的形变和绑定。\n"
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


def build(store, project_id, body, *_unused):
    """Fail closed for old clients, even if no drawings have been registered."""
    checked_project(store, project_id, body)
    raise InvalidInput("旧版一键生成已停用。请在第一阶段确认六张表情图，使用第六阶段照图制作任务包。")
