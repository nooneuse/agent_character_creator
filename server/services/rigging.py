# SPDX-License-Identifier: Apache-2.0
"""Local skeleton input, weight transfer and SpringBone preview workflows."""

from __future__ import annotations

import base64
import json
import shlex
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    BlenderStepError, InvalidInput, ProjectResult, checked_project, publish_outputs, read_project,
    references, register_upload, skirt_weights,
)
from server.services.candidates import format_handoff
from server.services.pricing import price_guidance


_inspection_lock = threading.Lock()

BODY_FIRST = (
    "先看一遍完整造型。按 docs/body-motion.md 打开第 5 页「全身快查」，"
    "或先运行 `node server/rig_views.mjs <本稿预览.vrm> <新证据目录> --body --project <项目名> --expected-revision <当前版本>`。"
    "先看首批疑点，再做局部精查。保持全身可见，检查明显断口、收窄和上下反折，P00 涵盖躯干及所有姿态。"
    "修复只动授权部位。只说手臂有坑时，用原动作和机位点选实际表面，沿上下段找到关节中心，分开看内折和外侧支撑。"
    "在「轮廓与左右侧」分别找两侧自己的危险动作和帧。检查肘膝转折两端的短坑、内折和外尖，胸前下缘另对照随胸廓运动的衣片。"
    "胸腹折回要跟随胸廓对照前后、左右和衣片，排除整体转身和遮挡。\n"
)

# Keep the same priorities when a fresh agent starts directly from a rework bundle.
BODY_REVIEW = (
    "按 docs/pose-references.md 用 poses list 调取相关姿态及需保护的其他部位。只读任务仅查阅。"
    "制作中由 Agent 从对话分项记录，改写试稿前用 poses capture 留存，用 poses add 区分缺陷、相对变化、明确容许与指定参照。"
    "鼓励和整版采用不代表局部认可。定位不明记 pending，不要求用户标注。用 poses compare 同帧复验。\n"
    "肩肘髋膝发现疑点，按 docs/joint-structure.md 在关节复查打开「结构定位」或用 --structure 定点核对原边、权重、同位点和姿态轨迹。只读证据不判定成因。\n"
    "受托修形时，胸前上下反折或单侧肘中心收窄可按 docs/body-motion.md 用 --try 试验，再用 python3 -m server.body_candidate 在独立副本回导。"
    "hold 逐项查因，未见改善就换假设，不叠加无效试稿。交付前用 --body-diff 复核两稿，--clip 带原动作、帧段、机位、物理与疑点坐标。"
    "检查整段画面中目标以外的部位。提示消失、只动了点或仅有量值变化均不足以判定修好。\n"
    "四类关节按 docs/weight-trial.md 用 --weight-trial 在内存中双向试调，分别查原点和新轮廓。"
    "多姿态互相牵动时按 docs/multi-pose.md 用 --pose-search 或 --pose-pair 复测组合，先排查原稿换点和接触。不得降级保护姿态。"
    "只读任务止于观察和建议。受托修形且证据支持时，用 python3 -m server.joint_candidate 在 scratch 新目录试做一份，传 --project 和 --expected-revision。"
    "先查跨姿态退步、未验项和原有缺陷，不叠加方案，不自动接回。\n"
    "有两稿时，先逐稿独立检查，再按 docs/joint-diff.md 在同帧对照打开「关节变化」，或用 rig_views.mjs 的 --joint-diff 加 --project 和 --expected-revision。"
    "双向补测关键帧、两稿峰值和姿态记录，分别追踪原点与新轮廓。换点或遮挡时不直接相减。提示消失仍要复看，原有与新增问题分开记录。\n"
    "人体形态与自然运动优先于其他所有 P00 要求。人体选稿不得按相交数量降级或淘汰。冲突时保留合理的人体形态，单独处理服装。"
    "先看完整造型。这个动作下，衣物里能容纳姿势和形态合理的人体吗？"
    "可修正人体本身的形变错误。不得为了服装轮廓、避让或物理稳定而损害身形、肢体轮廓或关节活动。"
    "没有独立人体网格时也要保护勾勒肢体的衣物，不得为减少外裙穿插而压瘪裤腿。"
    "允许自然屈伸、软组织挤压、设计明确的束压和风格化造型。厚度变化只作线索，不设固定体积阈值。\n"
    "先单看候选，按实际改动复查完整轮廓、两端衔接和原本正常的动作，可用「动态轮廓」切剪影放大，再回原材质。核对关节、接缝和左右独立性后再看挂点与外层衣物。涉及髋腿或裙摆时，复测前伸半蹲、深蹲起身、大步跑和俯身搬取。"
    "\n涉及髋腿时，按 docs/agent-rigging.md 的姿态优先级和髋腿复查案例复验。P00 全程守住人体结构，明显塌陷、脱节或异常挤扁不可用其他帧抵消。"
    "P0 分别保住站立、半蹲、完全下蹲。P1 查刚下蹲、半蹲前后、接近蹲底及起身反向。P2 其余过渡只接受轻微外观取舍。"
    "接缝、贴合与轮廓分开检查。大腿上缘提前下沉时，检查是否过早随骨盆转动。有参照时逐姿态对照历史样例，记录退步和未验项。\n"
    "涉及衣身或手臂时，用「放下与抬臂」看双肩接缝和衣领，用「摊手与握拳」看两侧掌缘与袖口。可在「手部与肩部」查看拉伸热力图和接缝（docs/deformation.md）。"
    "单份预览可用「形变筛查」定位肩袖、掌缘和躯干峰值，复看邻帧。线索不限定检查与修复范围。"
    "动作露出异常色带时，可用「材质检查」对照同帧底色与灰模，或在「贴图定位」按分件扫贴图。扫描标记仅供复核，按常见动作中的可见影响判断。"
    "「点选隐藏」仅辅助排查，可隐藏外裙，保留呈现腿形的裤腿。若出现空洞，恢复显示，结合关节轨迹、相邻轮廓和前后帧判断。"
    "最终全部显示，复查物理开关。证据不足标为未验证。\n"
    "先独立判断当前版本能否交付。有基线时，再用同机位同帧说明相对基线有何变化。基线已有的缺陷即使没变也不能算通过，记录并按任务范围处理。"
    "若服装改善却损害人体，保留人体表现更好的方案，另查衣物权重与碰撞，单独记录残余穿插。"
    "交付时先给可自由操作的只读验收入口，同帧定位链接另列。"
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
        raise InvalidInput("尚未生成 work/character.blend，请先在第 4 阶段组装模型。如有调整，请保存比例。")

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


def agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any], *,
                 price_lookup: bool = False) -> Dict[str, Any]:
    proj = read_project(store, project_id)
    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    notes = str(body.get("notes") or "").strip()
    inspection_only = bool(body.get("inspection_only"))
    profile = {} if inspection_only else references.load_character_profile(pdir)
    prof_block = references.format_profile_for_prompt(
        profile,
        focus_role="all",
        include_grouping=True,
        heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
    )
    notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""

    work = pdir / "work"
    fbx = resolve_rig_fbx_path(pdir, assets)
    inputs = [work / "character.blend", work / "rig_input_meta.json", fbx or work / "rig_tripo_vrm.fbx"]
    revision = proj["revision"]
    title = "本地骨架检查与校正" if inspection_only else "VRM 1.0 绑骨、权重与 SpringBone 验收"
    lines = [
        f"# {title} · {project_id} · rev {revision}",
        "按 `.agents/skills/vrm-rigging-and-springbone/SKILL.md` 执行。先核对项目版本和输入来源，冲突时停止写入。",
        f"项目目录 `{pdir}`",
    ]
    lines.append("\n## 骨架检查输入")
    for path in inputs:
        lines.append(f"- `{path.relative_to(pdir).as_posix()}` · {'已有' if path.is_file() else '缺少'}")
    lines.append("对照 `parts/groups.json` 的可选 `rig_groups` 和已有的 `work/rig_corrections.json`。")
    if not inspection_only:
        if proj.get("groups", {}).get("rig_groups", {}).get("waist_chain", {}).get("parts"):
            lines.append("核对 waist_chain 标注、原件对应关系和 waist_chain_meshes。"
                         "固定腰链应只跟随 hips。查看 waist_chain_deviations，逐件确认偏离是否符合绑定意图。"
                         "步行和静止横拖时检查与裙摆的相对运动。")
        handoff = format_handoff(proj, stage=5)
        if handoff:
            lines.append(handoff)
        preview = skirt_weights.preview_path(pdir, assets)
        lines.append("\n## 绑骨与表情资产")
        lines.append(f"当前 Studio 选用 `{preview}`" if preview else "当前没有可供验收的 VRM。")
        for path in (work / "rig_input_hairless.glb", work / "character_vrm_ready.blend",
                     pdir / "exports/avatar_preview.vrm", work / "character_vrm_pre_expressions.blend"):
            lines.append(f"- `{path.relative_to(pdir).as_posix()}` · {'已有' if path.is_file() else '暂无'}")
        lines.extend([
            "\n## 按本次目标执行",
            "只验收时跳到「动作验收」。局部修改按 `docs/rework.md` 在返工副本处理，"
            "成对更新场景和预览，核对差异并等待用户验收。以下重建流程仅用于新建或明确要求重绑。",
            "复用与当前场景匹配的 FBX 和对齐信息。仅取骨骼位置，保留本地网格、UV 和材质。"
            "缺少 FBX 时先同步已有任务或导入。需要新输入时用 `rig/export-input`，核对无发模型四视图。",
            price_guidance(price_lookup),
            "没有阶段预授权时，新付费任务经 Local Core `rig/run-api` 用 `confirmed=false` 预检。先说明供应商、输入版本、任务数和已知费用，费用条件、接口与参数在同一消息下方单列。"
            "获确认后才用 `confirmed=true`，核对 `provider_task_id` 并同步下载。",
            "导出输入和重建各自按 `docs/stage-impact.md` 预览影响。仅需用户决定新增的覆盖风险。用相同参数、当前 `expected_revision` 和 `impact_token` 提交。"
            "注意阶段 5、6 共用场景与预览，手调权重、物理、表情和视线可能被覆盖。",
        ])

    lines.append("\n## 传权重前检查骨架")
    if all(path.is_file() for path in inputs):
        command = shlex.join([
            "python3", "-m", "server.cli", "--projects-root", str(store.projects_root),
            "inspect-rig", "--id", project_id, "--expected-revision", str(revision),
        ])
        lines.append(f"在仓库根目录运行 `{command}`。版本变化时先同步，核实输入仍匹配后更新命令中的版本。")
    elif inspection_only:
        lines.append("本地检查需要场景、对齐信息和 FBX。")
    else:
        lines.append("制作时按上面的流程补齐匹配的输入，再带最新 `expected_revision` 调用 "
                     f"`POST /api/projects/{project_id}/rig/inspect` 继续检查。")
    lines.extend([
        "对照 `work/rig_diagnostics.json`、全身四视图与双手正侧图。检查 `rig_group_coverage`、`mesh_issues` 和手部标注，"
        "区分骨架错位、分件歧义与远处碎片。无异常时保留现状。",
        "看 `work/rig_left_foot.png`、`rig_right_foot.png` 和诊断 `feet`。对照原造型独立判断前掌转轴和趾端。"
        "高跟、厚底、饰件或高跷可能让采样误判，不能只凭数字移骨或放行。",
        "只检查时报告证据和未验证项。制作或受托校正时，按 `skeleton-checks.md` 修正确认错位的关节，"
        "`--corrections` 会替换完整校正集并更新版本。对照原始与校正结果。",
    ])
    if inspection_only:
        lines.append("本次仅限本地骨架检查与校正。缺少输入时报告缺项，禁止下单、传权重或重建预览。")
    else:
        lines.extend([
            "\n## 生成与验收",
            ("先解决标注缺失、歧义和网格异常，复查后只生成候选。在候选目录中检查以下文件。" if body.get("trial")
             else "初次装配或重绑时解决标注缺失、歧义和网格异常，复查后继续 `rig/build-vrm`。"),
            "核对 `work/rig_weight_report.json`、姿势四联图、"
            "十根指尖骨的主导顶点、袖口隔离与左右肢体。有袖山过渡时复核与衣身相接的两侧权重。对照 `work/springs.json` 与 `work/vrm_preview_check.json` 的碰撞体引用。",
            "\n## 动作验收",
            BODY_FIRST,
            "初绑、重绑或试做均由 Agent 主动逐稿检查全身关键姿态，不等用户指出。"
            "按 docs/rig-first-pass.md 用本稿导出的预览 VRM 运行 `node server/rig_views.mjs <预览.vrm> <新证据目录>`，"
            "或在第 5 页单份「动态轮廓 · 形变 · 材质 → 全身关键姿态」逐页检查。"
            "对上摘要，先看完整动作，再查头颈、双肩腋下、胸腰、肘腕手指、髋膝足、挂件和衣摆。"
            "参照历史案例复查受牵连部位，写明各区所见和未验项。出图不等于检查通过，需回看连续动作。\n",
            "按 docs/rig-profiles.md 另做轮廓扫描（同页或另用新目录加 `--profiles`）。查双侧髋膝、肩腋与肘。回看持续下沉和单帧折点，换机位区分自然挤压与异常。提示值不能判定合格或缺陷，记录缺测。\n",
            "按 docs/rig-joints.md 做关节复查（同页或新目录加 `--joints`）。查关键姿态与峰值，需要时定点复查。"
            "同帧核对原材质、可见分件、深度、接触和截面。内折与外侧支撑分开看，遮挡与多层难分处列为未验证。"
            "标记只定位，不照线修形。独立判断后再按 docs/pose-references.md 调取同姿态参照，不给自然度总分。\n",
            BODY_REVIEW,
            "在第 5 页核对文件与 SHA-256，检查 T-Pose、双手握拳、行走时抬跟与蹬地、物理开关与重置。"
            "有裙摆时核对 `center = hips` 和裙摆权重，对照收脚、静止左右横拖、急停的同帧网格。"
            "饰品按设计核对挂点与参考面，可同时追踪自由端，记录机位、帧号、峰值附近变化和未验证项。遇到亮线时可用「同帧诊断」对照底色、材质和线框。",
            "制作时发现局部拉扯或穿模，自行在副本上试修并复测同一动作。交接同版工作场景与预览。制作表情前核对已有的表情前备份是否仍匹配当前骨架。",
        ])
    if not inspection_only and body.get("trial"):
        lines.extend([
            "\n## 本轮只生成 Agent 绑定候选，等待创作者验收",
            "按 docs/agent-rigging.md 读 mesh_inventory、分件连接和动作意图。"
            f"POST /api/projects/{project_id}/rig/plan，带当前 expected_revision，先 action=list 取模板，"
            "再 action=try 提交角色专属 plan。用第 5 页「刷新候选」只读回放，复测旧问题和其他动作。"
            "本次不调用 rig/build-vrm，不接回。已有表情的局部返工请按 docs/rework.md 在同版副本操作。",
        ])
    if not inspection_only:
        from server.services import poses
        lines.append(poses.brief(pdir))
    instruction = "\n".join(lines) + notes_block + (f"\n{prof_block}" if prof_block else "")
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
                "feet": data.get("feet"),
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
                      for name in ("skeleton_4view", "left_hand", "right_hand", "left_foot", "right_foot")]
            for version in ("raw", "corrected"):
                if version in data and not all(data["feet"][version].get(side) for side in ("left", "right")):
                    raise ValueError("Missing foot inspection")
            if patch is not None and patch.get("enabled", True) and not data.get("corrected"):
                raise ValueError("Missing corrected skeleton")
            if not data.get("raw") or any(not p.is_file() or not p.stat().st_size for p in images):
                raise ValueError("Missing inspection output")
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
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
    if "trial_id" in body:
        from server.services.rig_trials import publish
        return publish(store, project, body)
    render_candidate(pdir, project, pdir, runner)
    ready = pdir / "work/character_vrm_ready.blend"
    preview = pdir / "exports/avatar_preview.vrm"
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


def render_candidate(pdir, project, dest, runner, plan=None):
    work = dest / "work"
    _, inputs = _rig_inputs(pdir, project)
    if not DONOR_VRM_BLEND.is_file():
        raise InvalidInput(f"缺少 CC0 素体权重文件：{DONOR_VRM_BLEND}")

    rigged = work / "character_rigged.blend"
    options = ["--weight-method", plan["method"], "--rig-plan", str(dest / "rig_plan.json")] if plan else []
    transfer = runner.run(BLENDER_SCRIPTS / "rig_and_weight.py", [
        "transfer", *inputs, *options,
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
    preview = dest / "exports" / "avatar_preview.vrm"
    springs = runner.run(BLENDER_SCRIPTS / "springs_and_vrm.py", [
        "--blend", str(rigged),
        "--out-blend", str(ready),
        "--out-vrm", str(preview),
        "--out-springs-json", str(work / "springs.json"),
        "--out-vrm-check-json", str(work / "vrm_preview_check.json"),
        "--out-qa-image", str(work / "springbone_chains_4view.png"),
        "--vrm-name", f"{project.get('name') or project['id']} (Preview)",
    ])
    if springs.returncode:
        raise BlenderStepError(
            f"Blender SpringBone 与预演 VRM 导出失败 (exit {springs.returncode})", springs.stderr[-1200:]
        )
