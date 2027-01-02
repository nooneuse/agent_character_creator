# SPDX-License-Identifier: Apache-2.0
"""Delivery review policy. No reviewer, provider or asset promotion runs here."""
import json
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

from server.project_access import project_access
from server.services import InvalidInput, checked_project, expression_art, history, impact

MODES = {"quick": "快速", "standard": "标准", "fine": "精细"}
STANDARD = {"hair_rebuild", "face_topology", "expressions"}
CHECKS = {
    "refs": "整组核对方向、比例、标志配件和遮挡，单张草稿只自查。",
    "candidates": "逐稿独立看正侧后与被遮面，再比较同组偏好，缺失视角列待查。",
    "groups": "复装查缺件、断口、分组归属和活动边界，保留分组清单。",
    "reduction": "对照原材质、轮廓、高曲率、接缝、线框和保护件，核对实际面数。",
    "hair_rebuild": "按 docs/hair-form.md 对实际导出件做整组审视。正面、左右斜侧、背面和高俯视看跨束明暗、"
                    "主次与分缝，沿两缘分清分叉与叠束，逐件查露尖、耳前遮挡和去掉游丝后的体量。"
                    "回完整造型确认。coverage 写所见，缺关键证据列 criticalGaps。偏好票不算技术结论。",
    "face_topology": "同姿态对照原貌、眼线、唇缝、斜下方接缝与保护区环线。静态结论移交第六阶段，"
                     "用实际眨眼、笑眼、元音和斜角复验。",
    "proportion": "先看全身原材质，再同位切换底色、灰模、分件查串色。记录静态肩肘腕手、胸腰、髋膝足的已有缺陷。遮挡区移交第五阶段换姿复看，"
                  "未绑定不得声称动态通过。",
    "rig": "先单看本稿完整动作，记录能否交付和需补证处。再按 docs/body-motion.md 全身快查。复看实际交付机位和帧段的完整造型，连同胸背腰腹、关节中心及两端。"
           "初绑或新候选逐区核对 docs/rig-first-pass.md 全身关键姿态，局部返工复查目标和联动区。"
           "先查完整人体轮廓和活动幅度，沿整条肢体追到修改两端及邻帧，衣物穿插单列。"
           "涉及髋腿时按 docs/agent-rigging.md 的姿态优先级复核。P00 全程不可塌陷或脱节，分别记录站立、半蹲、完全下蹲及双向过渡的所见与缺项。"
           "有基线再同帧查退步，复查原问题、反侧和保护动作。平举查肩根，屈肘看内外承托，深蹲连查前伸半蹲。"
           "按范围看半蹲、深蹲、跑、俯身与物理开关。裙摆查行走、静止横拖和回落。抽帧不能证明连续运动通过。",
    "expressions": "按 docs/expression-review.md 核对同版 VRM。只查结构、联动和与确认图及用户修注的符合程度，不评审美。",
    "release": "只读核对实际 exports/avatar.vrm、元信息和同版发布包。按发布清单复核几何来源、三角面、贴图策略和高清 Blend。"
               "实机看压缩后关键材质、表情、动作及物理。",
}
BUNDLES = {
    "_handle_generate_image": "refs", "_handle_candidate_agent_bundle": "candidates",
    "_handle_generate_candidate": "candidates", "_handle_parts_group_bundle": "groups",
    "_handle_segment_agent_bundle": "groups", "_handle_texture_agent_bundle": "proportion",
    "_handle_proportion_agent_bundle": "proportion", "_handle_rig_agent_bundle": "rig",
    "_handle_expressions_agent_bundle": "expressions",
}
ACTIONS = ("get", "save", "plan", "status")


def mode(value):
    if not isinstance(value, str) or value not in MODES:
        raise InvalidInput("请选择快速、标准或精细验收。")
    return value


def preferences(root):
    path = history._path(root, ".review/preferences.json")
    if not path.exists():
        return dict(mode="standard", rig_mode="fine", preference_version=0)
    try:
        data = json.loads(path.read_bytes())
        version = data["preference_version"]
        if type(version) is int and version > 0:
            # Preserve an explicit project-wide choice saved before per-stage defaults.
            return dict(mode=mode(data["mode"]), rig_mode=mode(data.get("rig_mode", data["mode"])),
                        preference_version=version)
    except (KeyError, TypeError, ValueError):
        pass
    raise InvalidInput("项目验收偏好损坏，请核对备份。")


def resolve(root, kind, body):
    if not isinstance(kind, str) or kind not in CHECKS:
        raise InvalidInput("请选择待验收的交付成果。")
    override = "review_mode" in body
    choice = mode(body["review_mode"]) if override else preferences(root)["rig_mode" if kind == "rig" else "mode"]
    separate = choice == "fine" or (choice == "standard" and kind in STANDARD)
    return dict(schema=3 if kind == "rig" else 1, task=kind, mode=choice, source="once" if override else "project",
                method="independent" if separate else "self",
                profile={"hair_rebuild": "hair", "face_topology": "face"}.get(kind, kind))


def location(root, workspace):
    if workspace is None:
        return root / "work"
    if not isinstance(workspace, str) or not re.fullmatch("[0-9a-f]{32}", workspace):
        raise InvalidInput("请核对验收工作区。")
    return root / ".rework" / workspace / "scratch"


def save_plan(folder, plan):
    # The number of extra images can change mid-review. Keep it out of the
    # immutable plan so the maker, reviewer and rollback history stay together.
    limit = None
    if "rigArt" in plan:
        art = dict(plan["rigArt"])
        limit = art.pop("extraLimit")
        plan = dict(plan, rigArt=art)
    key = history._hash(plan)
    path = history._path(folder, f"agent-reviews/{key}/plan.json")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            pending = Path(tmp) / "plan"
            pending.write_bytes(history._encode(plan))
            pending.replace(path)
    if path.read_bytes() != history._encode(plan):
        raise InvalidInput("验收任务记录不一致。")
    if limit is not None:
        if not plan.get("workspace"):
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                pending = Path(tmp) / "limit"
                pending.write_bytes(history._encode(limit))
                pending.replace(path.parent / "rig-limit.json")
        plan = dict(plan, rigArt=dict(art, extraLimit=limit))
    return dict(plan, key=key)


def freeze(root, pending, task, body, project):
    kind = next((k for k in ("hair_rebuild", "face_topology") if k in task), task["stage"])
    plan = dict(resolve(root, kind, body), project=task["project"], workspace=task["workspace"],
                revision=task["base_revision"], scope=body.get("hair_rebuild", kind),
                goal=task["goal"], preserve=task["preserve"], paths=task["paths"], expected=task.get("expected", {}))
    if kind == "rig":
        from server.services.rigging import art_limit
        source = task.get("repair", task["origin"])["files"].get("exports/avatar_preview.vrm")
        plan["rigArt"] = dict(extraLimit=art_limit(body), source=source)
    if kind == "expressions":
        plan["expressionArt"] = expression_art.targets(root, project)
    if kind == "face_topology":
        plan["regions"] = task[kind]["regions"]
        plan["parts"] = task[kind]["parts"]
    if kind == "hair_rebuild":
        plan["design_digest"] = history._hash(task[kind]["design"])
    task["review"] = save_plan(pending / "scratch", plan)


def brief(root, plan):
    directory = location(root, plan.get("workspace")) / "agent-reviews" / plan["key"]
    independent = plan["method"] == "independent"
    text = (f"\n## 本次验收 · {MODES[plan['mode']]} · " + ("独立验收" if independent else "制作方自查") +
            "\n仅在完整交付时执行一次，草稿、试算、准备与报价不派审。先逐稿看完整造型，原有缺陷也记录。"
            + CHECKS[plan["task"]] + "\n按 docs/agent-review.md 在本地记录同版成果与证据。"
            f"\n任务目录 {directory}\n用 node server/agent_review.mjs self 记录实际覆盖和未验项。")
    if "rigArt" in plan:
        text += ("按 docs/rig-art.md 在 rigComparison 逐稿列出参照与同帧复验。参照缺失据实标注，"
                 "结构阻断单列。生图和对照拼图不进首看，封存后再提供。")
    if "expressionArt" in plan:
        if not plan.get("workspace") and not plan.get("readonly"):
            text += "正式验收的 files 至少包含 work/character_vrm_ready.blend 和 exports/avatar_preview.vrm。"
        text += ("自查按 docs/expression-art.md 用 artComparison 分项记录原图对照、测量文件和未测列复核或局部依据。自查结构联动问题另列 structureIssues，补交省略会沿用，撤项需 structureFollowUp 和复验依据。独审首看先查全脸轮廓与明暗，封存后逐图对照。"
                 "artComparison 记录图与修注的符合程度，照图偏差用 art 加 preset，结构问题用 technical，关键缺证填 criticalGaps。")
    if plan["task"] == "rig" and plan.get("schema") in (2, 3):
        if plan.get("readonly"):
            text += "只读复检不派修、不改写姿态记录，报告复现条件和建议。"
        elif not plan.get("workspace"):
            text += "正式验收的 files 至少包含 work/character_vrm_ready.blend 和 exports/avatar_preview.vrm，可另列对照稿。"
        text += ("自查在 openP00 数组逐项列出仍阻断的结构错误，复验确认无阻断项时填 []。"
                 "撤下此前的 P00 时按原编号在 p00FollowUp 填 fixed 或 cleared 和复验依据 check。"
                 "关键缺证另列 criticalGaps。任一 P00 未解决就先报不合格，写明复现条件。制作时另报已试办法和所需帮助。")
        if plan["schema"] == 3:
            text += "多稿时每项 openP00 填含 role 与 evidence 的对象，独审及主持人的技术问题标对应 VRM 的 role。整组非 P00 问题填 scope=group。"
            if independent:
                text += ("主会话担任主持人，按 docs/agent-review.md 分工。"
                         + ("只查指定成果，不派制作。" if plan.get("readonly") else
                            "允许委派时另请新上下文制作员先封存初检，保留修前基线、机位与保护动作。复修交原制作员。")
                         + "独审首看封存后，主持人亲自对照，逐稿在 hostForm 核对初检任务、同帧基线和保护动作，"
                           "新增退步列入 findings。制作方撤项交原评审逐条复核。submit 依次传独审报告和主持人对照表。")
    if independent:
        text += ("先用 start 准备编号图。宿主允许委派时只给一位不继承上下文的新评审 blind 目录与中性说明。"
                 "不得转发本任务包或修复史。first 封存第一印象后再给目标、保护项、授权参考和同版证据。"
                 "评审只读，submit 交报告，原评审定向复验用 recheck。无法独审时标明独立验收待完成。")
    return text + "交付前用 status 核对版本。验收不授权降档、上传、付费或自动接回。\n"


def attach(root, pid, kind, body, fields, *, readonly=False):
    plan = dict(resolve(root, kind, body), project=pid, revision=fields["revision"],
                scope=kind, readonly=readonly, brief_digest=history._hash(fields["agent_instruction"]))
    if kind == "rig" and not readonly:
        from server.services.rigging import art_brief, art_limit
        limit = art_limit(body)
        plan["rigArt"] = {"extraLimit": limit}
        plan["brief_digest"] = history._hash(fields["agent_instruction"].replace(art_brief(limit), art_brief(0), 1))
    if kind == "expressions":
        plan["expressionArt"] = fields["expression_art"]
    if readonly and body.get("new_group"):
        plan["group"] = uuid.uuid4().hex
    fields["review"] = save_plan(root / "work", plan)
    fields["agent_instruction"] += brief(root, fields["review"])
    return fields


def load_plan(root, pid, body):
    key = body.get("key")
    if not isinstance(key, str) or not history.DIGEST.fullmatch(key):
        raise InvalidInput("请核对验收编号。")
    folder = location(root, body.get("workspace"))
    path = history._path(folder, f"agent-reviews/{key}/plan.json")
    try:
        plan = json.loads(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise InvalidInput("找不到验收组或记录已损坏。") from exc
    if (not isinstance(plan, dict) or history._hash(plan) != key or plan.get("project") != pid
            or plan.get("workspace") != body.get("workspace")):
        raise InvalidInput("验收任务与角色或工作区不符。")
    return path, dict(plan, key=key)


def status(root, pid, body, project):
    path, plan = load_plan(root, pid, body)
    # A replacement head in another format may leave the old PNG on disk.
    if plan["task"] == "expressions" and plan.get("expressionArt") != expression_art.targets(root, project):
        return dict(review=plan, report=dict(state="stale", technicalClear=False, changedTargets=True))
    if plan["task"] == "rig" and not plan.get("readonly") and "rigArt" not in plan:
        return dict(review=plan, report=dict(state="stale", technicalClear=False, changedTargets=True))
    if plan["task"] in ("expressions", "rig") and plan.get("workspace"):
        task = json.loads(history._path(root, f".rework/{plan['workspace']}/task.json").read_bytes())["task"]
        if task.get("review", {}).get("key") != plan["key"]:
            return dict(review=plan, report=dict(state="stale", technicalClear=False, changedTargets=True))
        if "rigArt" in plan:
            plan["rigArt"]["extraLimit"] = task["review"]["rigArt"]["extraLimit"]
    elif "rigArt" in plan and "extraLimit" not in plan["rigArt"]:
        plan["rigArt"]["extraLimit"] = json.loads(history._path(path.parent, "rig-limit.json").read_bytes())
    if not (path.parent / "self-1").exists():
        return dict(review=plan, report=dict(state="new"))
    try:
        result = subprocess.run(["node", str(Path(__file__).parents[1] / "agent_review.mjs"), "status",
                                 str(path.parent)], capture_output=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidInput("无法运行本地验收检查，请确认 Node 环境和文件大小。") from exc
    if result.returncode:
        raise InvalidInput("验收记录或成果不可用，请检查文件、版本和轮次。")
    return dict(review=plan, report=json.loads(result.stdout))


def recent(root, pid):
    base = root / "work/agent-reviews"
    if base.resolve() != base:
        raise InvalidInput("验收目录不能使用链接。")
    result = []
    for path in base.glob("*/plan.json"):
        key = path.parent.name
        if history.DIGEST.fullmatch(key) and path.resolve() == path and path.is_file():
            plan = json.loads(path.read_bytes())
            if history._hash(plan) == key and plan.get("project") == pid:
                result.append((path.stat().st_mtime, dict(key=key, project=pid, task=plan["task"],
                                                         revision=plan["revision"], mode=plan["mode"],
                                                         readonly=plan.get("readonly", False))))
    return [p for _, p in sorted(result, key=lambda row: row[0], reverse=True)[:40]]


def execute(store, pid, body):
    action = body.get("action")
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("请提供当前项目的 expected_revision。")
    if action in ("get", "status"):
        with project_access(store, pid):
            root = history.checked_root(store, pid)
            project = checked_project(store, pid, body)
            revision = project["revision"]
            try:
                if action == "get":
                    return dict(revision=revision, standard=sorted(STANDARD), recent=recent(root, pid), **preferences(root))
                return dict(revision=revision, **status(root, pid, body, project))
            except (OSError, KeyError, ValueError, TypeError) as exc:
                raise InvalidInput("无法读取验收记录，请核对项目、工作区和文件。") from exc
    with impact._locked(store, pid, body) as (root, project):
        fields = dict(revision=project["revision"], standard=sorted(STANDARD))
        if action == "plan":
            fields["agent_instruction"] = (f"只读验收 · {pid} · rev {project['revision']} · {body.get('task')}\n"
                                           "只检查现有成果，停在报告。不得改模、登记、接回或发布。")
            if body.get("task") == "expressions":
                fields["expression_art"] = expression_art.targets(root, project)
                fields["agent_instruction"] += expression_art.brief(fields["expression_art"], local=True)
            if type(body.get("new_group", False)) is not bool or body.get("workspace") is not None:
                raise InvalidInput("请核对只读验收分组。")
            if body.get("key") is not None:
                if body.get("new_group") or "review_mode" in body:
                    raise InvalidInput("继续验收时请沿用原组和档位。")
                _, plan = load_plan(root, pid, body)
                if (plan.get("readonly") is not True or plan.get("task") != body.get("task")
                        or plan.get("revision") != fields["revision"]
                        or plan.get("brief_digest") != history._hash(fields["agent_instruction"])):
                    raise InvalidInput("只能继续当前角色、版本和任务的只读验收组。")
                fields["review"] = plan
                fields["agent_instruction"] += brief(root, plan)
                return fields
            return attach(root, pid, body.get("task"), body, fields, readonly=True)
        prefs = preferences(root)
        if action == "save":
            version = body.get("preference_version")
            if type(version) is not int or version != prefs["preference_version"]:
                raise InvalidInput("验收设置已变化，请重新打开设置后再保存。")
            prefs = dict(mode=mode(body.get("mode")), rig_mode=mode(body.get("rig_mode", prefs["rig_mode"])),
                         preference_version=version + 1)
            path = history._path(root, ".review/preferences.json")
            path.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                pending = Path(tmp) / "prefs"
                pending.write_bytes(history._encode(prefs))
                pending.replace(path)
        else:
            raise InvalidInput("未知验收操作。")
        return dict(fields, **prefs)
