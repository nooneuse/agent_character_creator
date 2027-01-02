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


def art_limit(body):
    value = body.get("rig_art_extra_limit", 2)
    if type(value) is not int or not 0 <= value <= 9007199254740991:
        raise InvalidInput("自主参照上限应为非负整数。")
    return value


def art_brief(limit, *, local=False):
    scope = ("局部返工只用同版副本的改前 VRM，only 仅选涉及的部位。纯物理、挂点或与人体变形无关的任务跳过生图。"
             if local else
             "初绑、旧角色重绑和试做均冻结本轮未经手修的首轮绑定 VRM。固定六图为肩、肘、髋、膝、屈腕到指尖、前屈胸腹合图。")
    return (scope + f"本轮自主参照最多 {limit} 张，配置 extraLimit={limit}。只为未覆盖的疑点补图，每张写明原因。")


# One production path. Scope comes from the task, never from the age of a character.
BODY_REVIEW = """按 docs/agent-rigging.md 的判断边界执行。工具提供证据，Agent 看图判断并说明理由。只读任务止于观察、调查与建议。

### 冻结底稿并选取机位
制作方先自行检查，改前保留第一印象，先看本稿再看历史，不等用户画框。
先看完整造型和连续动作，按 docs/body-motion.md 打开第 5 页「全身快查」，或运行
`node server/rig_views.mjs <本稿预览.vrm> <新证据目录> --body --project <项目名> --expected-revision <当前版本>`
初绑、重绑和试做主动逐稿按 docs/rig-first-pass.md 补看全身关键姿态，局部返工复看目标及受牵连部位。逐稿独立检查头颈、双肩腋下、胸背腰腹、肘腕手指、髋膝足、挂点和衣摆。查目标以外的异常和未提示区域，记录缺测。左右各看本侧危险帧，出图不等于检查通过。
人体形态与自然运动优先。可修正人体本身的形变错误，允许软组织挤压、设计束压和风格化造型，不设固定体积阈值。没有独立人体网格时也要保住贴身衣物勾勒的身形和关节活动，不得为减少外裙穿插而压瘪裤腿。
复验时按姿态优先级和髋腿复查案例逐姿态对照历史样例。P00 全程守住人体结构，明显塌陷、脱节或异常挤扁不可抵消。P0 分别保住站立、半蹲、完全下蹲。P1 查刚下蹲、半蹲前后、接近蹲底及起身反向。P2 其余过渡只接受轻微外观取舍。

### 按图确定修形目标
初绑、重绑、试做和人体形变返工时，按 docs/rig-art.md 在手修权重前用 node server/rig_art.mjs prepare 准备同帧分色和原材质图。核对取景后逐槽 reserve，仅用宿主内置 GPT Image 局部修复分色图，再 record 生成结果。胸腹默认附原网格随胸骨的同机位投影，只定胸廓体型，腰腹允许自然弯曲。仅严重破碎时预先选小遮罩。保护遮挡、远侧肢体和角色原比例。
同轮跨稿复用，一槽一次，不因微调重抽。缺图、生成不可用或图中改姿、吞件时明确列缺口，不外发、不走付费替代。按图逐项核实可用轮廓、失真区域与真实关节支撑。历史稿只用于复查。
自己发现与用户指出的缺陷同等处理。在姿态记录或副本笔记写明版本、侧别、帧段、机位、物理、可见异常、期望轮廓、保护动作与复验条件。缺证补拍，确认 P00 即阻断，成因待查不降级。
按需选用证据，已有同版同机位记录可复用，无需逐项跑完。用 --clip 复现原动作、帧段、机位和物理，点选实际表面。沿肢段确认关节中心，内折与外侧支撑分开看，检查转折两端的短坑。胸腹折回要排除胸廓转动、衣片与遮挡。
肩肘髋膝按疑点选轮廓扫描（docs/rig-profiles.md，--profiles）、关节复查（docs/rig-joints.md，--joints）或结构定位（docs/joint-structure.md，--structure）。核对接触、截面、原边和权重。标记只定位，不照线修形，不给自然度总分。
按 docs/pose-references.md 用 poses list 查相关姿态。制作时改写前用 poses capture 留样，Agent 从对话分项 poses add，鼓励、相对改善和整版采用不代表指定参照。只读任务仅查阅。

### 在副本实现目标
先解 P00，未见改善或退步时换假设，查相邻段、骨位、权重、几何和驱动，不扩大编辑权限。
受托修形才在授权范围的独立副本试做。选一种合适的方法，也可保留原稿或另试。单项试验不叠加方案。确认有效的局部修改在同一场景整合，重导后验整件。项目内带 --project 和 --expected-revision。
- 胸前或单侧肘用 --try 看各稿，按需 --seed 展开细调。仅 python3 -m server.body_candidate 加 --variant 指定稿号才回导。
- 肩肘髋膝按 docs/weight-trial.md 用 --weight-trial 看双向响应。牵动多姿态时按 docs/multi-pose.md 复测。python3 -m server.joint_candidate 须明确 --point 和 --bones，再用 --direction 或 --coordinate --mix 指定操作才回导。
不指定就只测量。风险随稿保留，hold 逐项复看。未见改善就重新查因，不自动接回。

### 锁定同帧复验
先由制作方单看成稿自查，只有任务要求独审时才另请评审。制作方自查不能代签独审。核对初检每项去向与新增退步，记录反馈后才修好的地方。
先单看候选，判断当前版本能否交付，有动作参照时用 rig_art.mjs compare 对照修前、生成参照和交付 VRM。分别报告结构阻断、参照符合与偏差、未验证项和相对基线有何变化。用已有回导证据，按缺口补 --body-diff、poses compare 或关节变化（docs/joint-diff.md，--joint-diff）。双向补测两稿峰值、关键帧和历史反馈，核对原点与新轮廓。换点或遮挡时不直接相减。提示消失仍要复看，基线已有的缺陷同样记录。
按实际改动查两端衔接和左右独立性。接缝、贴合与轮廓分开检查。髋腿或裙摆查前伸半蹲、深蹲起身、大步跑、俯身搬取。用「放下与抬臂」查双肩接缝，「摊手与握拳」查掌缘和袖口。
「动态轮廓」「形变筛查」「贴图定位」和「点选隐藏」仅辅助排查。线索不限定检查与修复范围，扫描标记仅供复核。隐藏外裙时保留呈现腿形的裤腿。最终全部显示，回原材质与交付机位看整段、物理开关。单独记录残余穿插，证据不足标为未验证。确认的 P00 未解决先报不合格，列出所见、已试方案和受阻原因。按任务需求交付单稿或多稿，内部试算无需逐稿交付。先交付只读验收入口，同帧链接另列。"""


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
            "只验收时用只读验收组，不生图、不修模。局部修改按 `docs/rework.md` 在返工副本处理，"
            "成对更新场景和预览，核对差异并等待用户验收。以下重建流程仅用于新建或明确要求重绑。",
            "复用与当前场景匹配的 FBX 和对齐信息。仅取骨骼位置，保留本地网格、UV 和材质。"
            "缺少 FBX 时先同步已有任务或导入。需要新输入时用 `rig/export-input`，核对无发模型四视图。",
            price_guidance(price_lookup),
            "查角色与阶段授权，新付费任务经 Local Core `rig/run-api` 用 `confirmed=false` 预检。授权内直接执行，缺少许可才说明供应商、输入版本、任务数和已知费用，费用条件、接口与参数在同一消息下方单列。"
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
            art_brief(art_limit(body)),
            BODY_REVIEW,
            "在第 5 页核对文件与 SHA-256，检查 T-Pose、双手握拳、行走时抬跟与蹬地、物理开关与重置。"
            "有裙摆时核对 `center = hips` 和裙摆权重，对照收脚、静止左右横拖、急停的同帧网格。"
            "饰品按设计核对挂点与参考面，可同时追踪自由端，记录机位、帧号、峰值附近变化和未验证项。遇到亮线时可用「同帧诊断」对照底色、材质和线框。",
            "制作时发现局部拉扯或穿模，自行在副本上试修并复测同一动作。",
            ("候选实验可只交 VRM 预览，保留候选目录供对照。" if body.get("trial")
             else "交接同版工作场景与预览。制作表情前核对已有的表情前备份是否仍匹配当前骨架。"),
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
