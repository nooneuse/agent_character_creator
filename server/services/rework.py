# SPDX-License-Identifier: Apache-2.0
"""Scoped local edits. Only a reviewed, unchanged proposal may reach production."""
from __future__ import annotations

import json
import re
import shutil
import struct
import tempfile
import uuid
from urllib.parse import urlencode
from pathlib import Path

from server.services.materials_and_assembly import ASSEMBLY_SKILL, inspect_texture_groups, texture_preview_status
from server.services.static_compare import comparison
from server.project_store import _now_iso, _sha256_file
from server.services.vrm_diff import preview_expression_count
from server.services import InvalidInput, expression_art, attachment_repair, avatar_reduction, expression_reduction, expressions, face_topology, hair_rebuild, history, impact, notebook, reduction, review_policy, rework_diff, rigging, skirt_weights

STAGES = {
    "refs": "参考图", "candidates": "候选模型", "groups": "分件分组",
    "proportion": "贴图与比例", "rig": "绑骨物理", "expressions": "表情制作",
}
ACTIONS = ("list", "create", "inspect", "diff", "handoff", "continue", "accept", "discard", "save-hair", "save-face", "face-plan",
           "reduction-plan", "reduce", "save-reduction", "avatar-plan", "avatar-reduce",
           "expression-plan", "expression-reduce", "avatar-list")
TEXTURE_DETAIL = {"hair": ("发丝", "hair-strands"), "clothing": ("服饰", "clothing-and-ornaments")}
PREVIEW = "exports/avatar_preview.vrm"
PAIR = {impact.READY, PREVIEW}
# Studio reads the working path and also maintains registered copies. The
# working file is the sole editable source for both destinations.
MIRRORS = {
    impact.CHAR: "work/work_character_blend.blend",
    impact.CLASSIFIED: "work/work_parts_classified_blend.blend",
    impact.READY: "work/work_character_vrm_ready.blend",
    PREVIEW: "exports/export_avatar_preview.vrm",
}
ID = re.compile("[0-9a-f]{32}")


def _mirrors(state):
    pairs = dict(MIRRORS)
    for rel in state["files"]:
        if rel.startswith("parts/group_"):
            pairs[rel] = rel.replace("parts/group_", "parts/part_group_")
    return pairs


def _choices(state):
    # History snapshots include the whole set. Only expression-art can publish
    # a cell and its matching manifest together, including creator decisions.
    managed = {impact.GROUPS, "textures/texturePlan.json", expression_art.ACTIVE, expression_art.PENDING}
    return sorted(p for p in state["files"].keys() - set(_mirrors(state).values()) - managed
                  if not p.startswith("work/expression_art/") and not re.fullmatch(r"textures/batch[0-9a-f]{20}\.glb", p))


def _require_text(body, key):
    value = body.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 800:
        raise InvalidInput("请填写修改目标、保护要求或继续修改意见，每项最多 800 字。")
    return value.strip()


def _save(directory, task):
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "task"
        path.write_bytes(history._encode(dict(task=task, digest=history._hash(task))))
        path.replace(directory / "task.json")


def _read(base, key, pid):
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise InvalidInput("请选择有效的返工工作区。")
    directory = base / key
    if directory.is_symlink() or not directory.is_dir():
        raise InvalidInput("找不到返工工作区。")
    record = json.loads(history._path(directory, "task.json").read_bytes())
    task = record["task"]
    if (record["digest"] != history._hash(task) or task["workspace"] != key or task["project"] != pid
            or task["stage"] not in STAGES):
        raise InvalidInput("返工清单与项目不符，请检查工作区。")
    return task


def _origin(root, project, stage):
    scope = history._scope(stage)
    state = history._state(root, project, scope)
    # Bind the stage's protected files, registrations and relevant upstream
    # inputs. Unrelated edits in other stages can survive a fresh inspection.
    files = {path: meta["sha256"] for path, meta in state["files"].items()}
    if scope in ("groups", "proportion", "rig"):
        _, observed = impact._observe(root, project)
        for step, (_, owner, _) in impact.STEPS.items():
            if history._scope(owner) == scope:
                for path, digest in observed[step]["inputs"].items():
                    # Confirmed art is versioned by the expression review plan. A new
                    # target allows a new round without rebasing the edited mesh.
                    if not expression_art.is_input(path):
                        files.setdefault(path, digest)
    return state, dict(files=files, config=history._hash(state["config"]),
                       assets={k: a["path"] for k, a in state["assets"].items()})


def _expression_problem(root):
    count = preview_expression_count(root, verify=True)
    if count is None:
        return "无法核验预览 VRM，请检查表情绑定的节点、索引、权重和形态键数据。"
    if not count:
        return "局部精修需要已有有效表情。首次制作请确认六张表情图后按图制作。"


def _create(root, base, project, body, *, reduce_options=None, avatar_plan=None, expression_plan=None, runner=None, assembly=False):
    stage = body["stage"]
    state, origin = _origin(root, project, stage)
    paths = body.get("paths")
    if (not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths)
            or not set(paths).issubset(_choices(state))):
        raise InvalidInput("请从当前阶段选择已有工作文件，登记副本和正式发布包不可单独编辑。")
    if PAIR.intersection(paths) and not PAIR.issubset(paths):
        raise InvalidInput("角色场景和预览 VRM 必须成对返工，请先准备好两个文件。")
    if stage == "expressions" and not assembly:
        if not PAIR.issubset(paths):
            raise InvalidInput("局部精修需要角色场景和预览 VRM。")
        problem = _expression_problem(root)
        if problem:
            raise InvalidInput(problem)
    key = uuid.uuid4().hex
    task = dict(project=project["id"], workspace=key, stage=stage, status="open",
                goal=_require_text(body, "goal"), preserve=_require_text(body, "preserve"),
                created_at=_now_iso(), base_revision=project["revision"], feedback=[],
                paths=sorted(set(paths)), origin=origin, expected=rework_diff.scope(body.get("expected", {})))
    if assembly:
        task["assembly"] = True
    if "hair_design" in body and "hair_rebuild" not in body:
        raise InvalidInput("头发建模方案需要指定重建范围。")
    if "hair_rebuild" in body:
        task["hair_rebuild"] = hair_rebuild.prepare(
            root, project, task, body["hair_rebuild"], body.get("hair_design", {"method": "pieces"}))
    if "face_topology" in body:
        task["face_topology"] = face_topology.prepare(root, project, task, body["face_topology"])
    if "texture_detail" in body:
        mode = body["texture_detail"]
        if stage != "proportion" or not isinstance(mode, str) or mode not in TEXTURE_DETAIL:
            raise InvalidInput("请在贴图与比例阶段选择发丝或服饰精修。")
        # The assembly or textures can change on disk while the form is open.
        assets = project.get("assets") or {}
        rows, _, latest = inspect_texture_groups(root, assets, project.get("groups") or {})
        preview = texture_preview_status(root, assets, rows, latest)
        exported = [row for row in rows.values() if row["group_glb"]["exists"]]
        if (not preview["preview_exists"] or preview["preview_stale"] or not exported
                or not all(row["texture_glb"]["exists"] for row in exported)):
            raise InvalidInput("贴图尚未齐全或组装预览已过期，请核对分组并更新预览后再精修。")
        task["texture_detail"] = mode
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        pending = Path(tmp) / key
        (pending / "scratch").mkdir(parents=True)
        for rel in task["paths"]:
            dest = pending / "files" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(history._path(root, rel), dest)
            history._check(dest, origin["files"][rel])
        if avatar_plan:
            task["avatar"] = avatar_reduction.build(pending, avatar_plan, runner)
            if avatar_reduction.source(root, project) != avatar_plan["source"]:
                raise InvalidInput("减面期间母版变化，请重新核对。")
        elif reduce_options:
            task["reduction"] = reduction.build(pending, reduce_options, runner)
        else:
            if expression_plan:
                task["expression_reduction"] = expression_reduction.build(pending, expression_plan, runner)
                if avatar_reduction.source(root, project) != expression_plan["plan"]["source"]:
                    raise InvalidInput("试减期间表情来源已变化。")
            review_policy.freeze(root, pending, task, body, project)
        _save(pending, task)
        pending.rename(base / key)
    return task


def _repair(directory, source, files, report, body, project):
    if not report["can_accept"] or set(source["paths"]) != PAIR:
        raise InvalidInput("请先检查组装副本。")
    repair, fields = attachment_repair.selection(report.get("attachment_options"), body)
    key = uuid.uuid4().hex
    repair.update(source=source["workspace"], files={p: files[p]["sha256"] for p in PAIR})
    task = dict(project=source["project"], workspace=key, stage=source["stage"], status="open",
                created_at=_now_iso(), base_revision=project["revision"], feedback=[], paths=sorted(PAIR),
                origin=source["origin"], repair=repair, **fields)
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        pending = Path(tmp) / key
        (pending / "scratch").mkdir(parents=True)
        for path, digest in repair["files"].items():
            src = history._path(directory / "files", path)
            for folder in ("baseline", "files"):
                dest = pending / folder / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                history._check(dest, digest)
                src = dest
        review_policy.freeze(directory.parent.parent, pending, task, body, project)
        _save(pending, task)
        pending.rename(directory.parent / key)
    return task


def _next_round(task, body, studio):
    change = body.get("scope_change")
    if "expected" in body:
        raise InvalidInput("继续修改不能替换原预期范围。")
    if "scope_change" in body:
        if not studio or not isinstance(change, dict) or change.get("confirmed") is not True:
            raise InvalidInput("请由用户在 Studio 核对并确认补充范围。")
        reason = change.get("reason")
        if not isinstance(reason, str) or not 0 < len(reason.strip()) <= 800:
            raise InvalidInput("请填写补充范围的原因，最多 800 字。")
        additions = rework_diff.scope(change.get("add"))
        if not additions:
            raise InvalidInput("请选择要补充的对象。")
        before = task.get("expected", {})
        after = dict(before)
        for key, names in additions.items():
            old = before.get(key, [])
            if ("*" in old or "*" in names or len(set(names)) != len(names) or
                    set(old).intersection(names) or any(name.strip() != name for name in names)):
                raise InvalidInput("只可追加未声明的对象全名，不能重复或使用通配符。")
            after[key] = [*old, *names]
        event = dict(round=len(task["feedback"]) + 2, at=_now_iso(), reason=reason.strip(),
                     before=before, add=additions, after=after)
        task = dict(task, expected=after, scope_history=[*task.get("scope_history", []), event])
    return dict(task, feedback=[*task["feedback"], _require_text(body, "feedback")])


def _scope_notes(task):
    events = task.get("scope_history", [])
    if not events:
        return ""
    text = "初始预期范围 · " + json.dumps(events[0]["before"], ensure_ascii=False) + "\n"
    for event in events:
        names = json.dumps(event["add"], ensure_ascii=False)
        text += f"第 {event['round']} 轮追加范围 · {names} · 原因 · {event['reason']}\n"
    return text


def _instruction(task, directory, revision):
    if "expression_reduction" in task:
        trial = task["expression_reduction"]
        peaks = "\n".join(f"- {name} · {row['peak_pose']} · {row['peak_error']*1000:.3f} mm"
                          for name, row in trial["parts"].items() if row.get("peak_pose"))
        return (f"第六阶段 · 只读面部试减 · rev {revision} · {directory / 'files'}\n"
                f"整身 {trial['total_before']:,} → {trial['total_after']:,} 面。局部采样误差峰值\n{peaks}\n"
                "以未减版为参照，核对配对差异。将表情与视线作为一份交付验收。"
                "不得改写副本、重建表情或自动接回。未达目标或发现问题时从原件重新试减。\n"
                + expressions.EXPRESSION_CHECKS)
    if "avatar" in task:
        return "只读试减稿。请复核让面件、接缝、动作和实际面数。使用 previous 从同一母版重新分配。"
    if "reduction" in task:
        return "只读减面候选。请检查多角度轮廓、接缝和线框，核对实际面数。需调整时从原件重新试减。"
    baseline = task.get("repair", task["origin"])["files"]
    paths = "\n".join(f"- {p} · SHA-256 {baseline[p]}" for p in task["paths"])
    if any(p.startswith("textures/texture_") and p.endswith(".glb") for p in task["paths"]):
        paths += "\n可用 blender/texture_polish.py 导出独占掩码并合成底色，记录非目标像素、接缝和体积。见 docs/texture-batches.md。"
    review = ""
    title = STAGES[task["stage"]]
    if "repair" in task:
        title = "附件物理精修"
        review = attachment_repair.brief(task["repair"], directory)
    elif "face_topology" in task:
        title = "面部重拓扑与表情布线"
        review = face_topology.brief(task, revision, directory)
    elif "hair_rebuild" in task:
        title = "重建头发"
        review = hair_rebuild.brief(task, revision, directory)
    elif "texture_detail" in task:
        label, section = TEXTURE_DETAIL[task["texture_detail"]]
        title = f"{label}贴图精修"
        reference = ASSEMBLY_SKILL.removesuffix("SKILL.md") + "references/texture-detail.md"
        review = (f"按 {ASSEMBLY_SKILL} 和 {reference}#{section} 在组装副本上精修{label}。"
                  "仅用宿主内置生图，不另行上传或付费。不可用时说明限制。"
                  "核对共图保护区、重存比例后的效果，交付同机位对照。\n")
    elif task["stage"] == "rig":
        review = ("实际改动区可能远离修复目标。精查限本次范围。\n"
                  + rigging.art_brief(task.get("review", {}).get("rigArt", {}).get("extraLimit", 2), local=True)
                  + "\n" + rigging.BODY_REVIEW +
                  "\n含两份预览时可用「动态退步对照」复查，空清单不代表合格。"
                  "范围内的明确缺陷一并处理并复测，范围外问题记录交接。\n")
    elif task["stage"] == "expressions":
        review = "按局部返工范围复查目标和受影响的联动。目录和交付以本返工任务为准。\n" + expressions.EXPRESSION_CHECKS + "\n"
    return (f"# 局部返工 · {title} · {task['project']} · 基线 rev {task['base_revision']}\n"
            f"工作区 {task['workspace']} · 当前项目 rev {revision}\n"
            f"修改目标 · {task['goal']}\n必须保留 · {task['preserve']}\n"
            + "".join(f"第 {i} 轮补充 · {note}\n" for i, note in enumerate(task["feedback"], 2))
            + _scope_notes(task)
            + "预期变化仅供核对。若需追加对象，请说明原因，由用户在 Studio 确认，禁止代为扩大范围。\n"
            + f"只编辑 {directory / 'files'} 下列文件，摘要为创建时的原件。\n{paths}\n"
            f"脚本、对照图和临时结果写入 {directory / 'scratch'}。从当前副本继续，禁止覆盖原项目、"
            "登记资产、提交付费任务或自行接受、放弃。必要时先检查 Blender 外部依赖。\n"
            f"{review}如含角色场景与预览 VRM，请从同一场景导出并核对动作、物理与表情。"
            "涉及裙摆时复查行走与静止左右横拖。逐条说明保护要求的验证结果与未验证项。\n"
            "完成后用 rework inspect 核对文件。含 VRM 或场景时运行 rework diff，复查范围外变化、缺失和未验证项。"
            "有 static_comparison 时主动交付 Studio 地址加其 url，可按 docs/static-compare.md 附上局部机位。含预览 VRM 时在只读验收中做同帧对照，记录两版摘要、机位、动作、帧号和观察结果，交由用户验收。见 docs/rework.md。")


def _scan(directory, paths, subdir="files"):
    """Do not follow links or import Blender backups, scripts or generated extras."""
    folder = directory / subdir
    if folder.is_symlink() or not folder.is_dir():
        return {}, ["找不到独立副本目录或目录为链接。"]
    files, problems = {}, []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder).as_posix()
        if path.is_symlink():
            problems.append("移除链接 · " + rel)
        elif path.is_dir():
            continue
        elif rel not in paths:
            if not re.search(r"\.blend[0-9]+$", rel) and path.name != ".DS_Store":
                problems.append("范围外文件，请移至 scratch · " + rel)
        elif not path.is_file() or path.stat().st_nlink != 1:
            problems.append("仅支持独立普通文件 · " + rel)
        else:
            stat = path.stat()
            files[rel] = dict(sha256=_sha256_file(path), bytes=stat.st_size, mtime_ns=str(stat.st_mtime_ns))
            if not stat.st_size:
                problems.append("文件为空 · " + rel)
    for name in sorted(set(paths) - files.keys()):
        problems.append("缺少副本 · " + name)
    return files, problems


def _inspect(root, project, task, directory, *, refresh_trial=False):
    state, origin = _origin(root, project, task["stage"])
    base = task["origin"]
    files, problems = _scan(directory, task["paths"])
    if not set(task["paths"]).issubset(_choices(state)):
        problems.append("原件缺失或文件不在允许的阶段范围内。")
    repair = task.get("repair")
    reference = state["files"]
    if repair:
        reference, issues = _scan(directory, task["paths"], "baseline")
        if issues or {p: m["sha256"] for p, m in reference.items()} != repair["files"]:
            problems.append("手调组装快照已变化或缺失，请从组装副本重新生成任务包。")
        if any(m["sha256"] == base["files"][p] for p, m in files.items()):
            problems.append("修复副本中有文件退回未组装的原件，请检查附件。")
    before = repair["files"] if repair else base["files"]
    changed = sorted(p for p, meta in files.items() if meta["sha256"] != before[p])
    drift = impact._diff(base["files"], origin["files"])
    if drift:
        problems.append("原件或输入已变化，请以最新成果重新创建 · " + "、".join(drift))
    if base["config"] != origin["config"] or base["assets"] != origin["assets"]:
        problems.append("阶段配置或资产登记路径已变化，请以最新成果重新创建。")
    if PAIR.intersection(changed) and not PAIR.issubset(changed):
        problems.append("请同时更新可编辑场景和对应预览 VRM。")
    assembled = None
    if PREVIEW in changed:
        try:
            assembled, _ = skirt_weights._glb((directory / "files" / PREVIEW).read_bytes())
        except (struct.error, InvalidInput, ValueError, AttributeError, TypeError):
            problems.append("预览文件无法解析为 VRM 1.0。")
    for rel in changed:
        if rel.endswith(".blend"):
            with (directory / "files" / rel).open("rb") as source:
                magic = source.read(12)
            if not magic.startswith((b"BLENDER", b"\x28\xb5\x2f\xfd", b"\x1f\x8b")):
                problems.append("无法识别 Blender 文件头 · " + rel)
        if rel.endswith(".json"):
            try:
                json.loads((directory / "files" / rel).read_bytes())
            except ValueError:
                problems.append("JSON 无法解析 · " + rel)
    if "reduction" in task and files.get(task["paths"][0], {}).get("sha256") != task["reduction"]["sha256"]:
        problems.append("减面副本已变化，请重新生成候选。")
    if "avatar" in task:
        if task["avatar"]["plan"]["source"]["revision"] != project["revision"]:
            problems.append("项目版本变化，请从当前母版重新试减。")
        if any(files.get(path, {}).get("sha256") != digest for path, digest in task["avatar"]["files"].items()):
            problems.append("整身候选已变化，请重新生成。")
    trial = task.get("expression_reduction")
    if trial and any(files.get(k, {}).get("sha256") != v for k, v in trial["files"].items()):
        problems.append("面部试减副本已变化，请重新试减。")
    assembly = task["stage"] == "expressions" and attachment_repair.is_assembly(task, directory)
    if task["stage"] == "expressions" and not (assembly or repair):
        problem = _expression_problem(root)
        if problem:
            problems.append(problem)
    refreshed = False
    if task["stage"] == "expressions":
        art = expression_art.targets(root, project)
        if task.get("review", {}).get("expressionArt") != art:
            if not trial:
                problems.append("确认图或修注已变化，请继续返工刷新验收组并复核。")
            elif refresh_trial and not problems and trial["met"]:
                # Only the explicit inspection path can rotate the plan. Preserve
                # the original grade, immutable candidate and prior verdicts.
                if "review" in task:
                    plan = dict(task["review"], expressionArt=art, revision=project["revision"])
                    plan["previous_review"] = plan.pop("key")
                    task["review"] = review_policy.save_plan(directory / "scratch", plan)
                else:
                    review_policy.freeze(root, directory, task, {}, project)
                if "handoff" in task:
                    task["handoff"]["stale"] = True
                _save(directory, task)
                refreshed = True
            elif not problems:
                problems.append("确认图或修注已变化，请刷新检查后按新目标复验。" if trial["met"] else "面部试减未达标，请重新试减。")
    face = None
    if "face_topology" in task and not problems:
        try:
            face = face_topology.inspect(root, project, task, directory, files)
        except (InvalidInput, FileNotFoundError) as exc:
            problems.append(str(exc))
    hair = None
    if "hair_rebuild" in task and not problems:
        try:
            hair = hair_rebuild.inspect(root, project, task, directory, files)
        except (InvalidInput, FileNotFoundError) as exc:
            problems.append(str(exc))
    mirrors = _mirrors(state)
    copies = {mirrors[p]: p for p in changed if p in mirrors}
    # A draft changes the acceptance decision, not an existing model comparison.
    content = {key: value for key, value in task.items() if key != "handoff"}
    file_token = history._hash([content, project["revision"], origin, files, problems, copies])
    draft = task.get("handoff")
    token = history._hash([file_token, draft]) if draft else file_token
    report = dict(changed=changed, mirrors=copies, problems=problems, token=token,
                  can_accept=bool(changed and not problems), directory=str(directory),
                  agent_instruction=_instruction(task, directory, project["revision"]))
    if refreshed:
        report["review_refreshed"] = True
        report["agent_instruction"] += "确认图或修注已变化，试减文件保持不变。请按新验收编号重新核对。"
    if "avatar" in task or (trial and not trial["met"]):
        report["can_accept"] = False
    if task["stage"] == "expressions":
        report["agent_instruction"] += face_topology.review(root, project)
    if face:
        report["face"] = face
    if hair:
        report["hair"] = hair
    if draft:
        report["file_token"] = file_token
        if (not draft.get("stale") and draft["files"] == history._hash(files) and draft["round"] == len(task["feedback"])
                and report["can_accept"]):
            report["handoff"] = draft["note"]
        else:
            report["stale_handoff"] = True
    if assembly and assembled and not problems and not repair and not trial and set(task["paths"]) == PAIR:
        options = attachment_repair.options(root / PREVIEW, assembled)
        if options:
            report["attachment_options"] = options
    if PREVIEW in files and PREVIEW in reference and not ((repair or "avatar" in task) and problems):
        report["preview"] = files[PREVIEW]["sha256"]
        report["original"] = reference[PREVIEW]["sha256"]
        report["viewer"] = "/?" + urlencode(dict(project=project["id"], rework=task["workspace"],
            revision=project["revision"], sha=report["preview"], original=report["original"], tab="rig" if repair else task["stage"]))
        report["agent_instruction"] += "\n当前只读验收（相对 Studio，副本更新后重新 inspect） · " + report["viewer"]
    if not problems:
        view = comparison(project, task["stage"], reference, files,
                          workspace=task["workspace"], baseline=bool(repair))
        if view:
            geometry = face or hair
            cameras = geometry and geometry["observation"].get("cameras")
            observed = task.get("reduction", {}).get("review")
            if observed:
                cameras = [item["camera"] for item in observed["gaps"] + observed["angles"]][:16]
            if cameras:
                view["url"] += "#" + urlencode({"views": json.dumps(cameras, ensure_ascii=False, separators=(",", ":"))})
            report["static_comparison"] = view
            report["agent_instruction"] += "\n向用户提供静态版本对照链接（相对 Studio，修改后重新 inspect） · " + view["url"]
    return state, files, report


def _accept(store, root, project, task, directory, current, files, report):
    if not report["can_accept"]:
        raise InvalidInput("没有可接受的修改，或仍有问题需要处理。")
    stage, pid = task["stage"], project["id"]
    sources = {p: p for p in report["changed"]}
    sources.update(report["mirrors"])
    target = dict(current, files=dict(current["files"]), assets=dict(current["assets"]))
    for dest, src in sources.items():
        history._path(root, dest)
        target["files"][dest] = files[src]
        slots = {k for k, a in current["assets"].items() if a["path"] == dest}
        if dest in report["mirrors"]:
            slot = Path(dest).stem
            if slot in project["assets"] and project["assets"][slot]["path"] != dest:
                raise InvalidInput(f"登记槽位 {slot} 指向其他文件，请先核对。")
            slots.add(slot)
        meta = dict(stage="rework", workspace=task["workspace"])
        if "expression_reduction" in task and dest in (MIRRORS[PREVIEW], MIRRORS[impact.READY]):
            trial = task["expression_reduction"]
            surfaces = (project["assets"]["export_avatar_preview"].get("source_meta") or {}).get("expression_surfaces")
            if surfaces is not None:
                meta["expression_surfaces"] = surfaces
            meta["expression_reduction"] = dict(parts=trial["protected"],
                                                files={p: trial["files"][p] for p in PAIR})
        if "reduction" in task:
            slots.add(Path(dest).stem)
            meta.update(stage="reduction", previous_sha256=task["origin"]["files"][dest])
        if "hair" in report:
            slots.add(hair_rebuild.SLOT)
            meta.update(stage="hair_rebuild", previous_sha256=task["origin"]["files"][dest])
        if "face" in report:
            slots.add(hair_rebuild.SLOT)
            meta.update(stage="face_topology", previous_sha256=task["origin"]["files"][dest])
        if dest == hair_rebuild.HEAD:
            face_topology.carry(project, task, report, meta)
        for slot in slots:
            target["assets"][slot] = dict(path=dest, bytes=files[src]["bytes"], sha256=files[src]["sha256"],
                                          registered_at=_now_iso(), source_meta=meta)
    backup = history.protect(store, project, stage, "rework", "接受返工")
    # Establish the PR22 baseline while the original files are still in place.
    _, observed = impact._observe(root, project)
    records, known = impact._ledger(root, observed)
    initial = impact._baseline(observed, known)
    if initial:
        records.append(impact._append(root, records, project, "observe", initial, backups=[backup["id"]]))
    closed = dict(task, status="accepted", closed_at=_now_iso(), revision=project["revision"] + 1,
                  changed=report["changed"], backup=backup["id"])

    def verify(rollback):
        latest = _read(directory.parent, task["workspace"], pid)
        if _inspect(root, project, latest, directory)[2]["token"] != report["token"]:
            raise InvalidInput("复制期间文件已变化，请重新检查。")
        _save(directory, closed)
        rollback.callback(_save, directory, task)
        # Track the action without certifying any downstream step as rebuilt.
        impact._append(root, records, closed, "rework", {}, rollback=rollback, workspace=task["workspace"],
                       changes={stage: sorted(staged)}, goal=task["goal"], handoff=report.get("handoff"),
                       inputs=task["origin"]["files"],
                       before_revision=project["revision"], backups=[backup["id"]])

    with tempfile.TemporaryDirectory(dir=root / ".history") as tmp:
        staged = {p: directory / "files" / src for p, src in sources.items()}
        geometry = report.get("hair") or report.get("face")
        if geometry:
            hair_rebuild.stage_groups(root, current, target, geometry["kept"], Path(tmp), staged)
        revision = history._apply(store, project, root, history._scope(stage), current, target,
                                  [{"path": p, "action": "replace"} for p in staged], Path(tmp),
                                  sources=staged, verify=verify)
    return dict(revision=revision, backup=backup, task=_summary(closed))


def _summary(task):
    summary = {k: v for k, v in task.items() if k not in ("origin", "handoff")}
    if hair_rebuild.independent(task) and task["hair_rebuild"].get("handoff"):
        # Older workspaces embedded candidate notes. Keep the original manifest intact.
        summary["hair_rebuild"] = dict(task["hair_rebuild"], handoff="")
    return summary


def _avatar_candidate(base, key, pid, identity):
    task = _read(base, key, pid)
    return _checked_avatar(base / key, task, identity)


def _checked_avatar(directory, task, identity):
    if "avatar" not in task or task["status"] != "open":
        raise InvalidInput("请选择未丢弃的整身减面稿。")
    result = task["avatar"]
    if result["plan"]["source"] != identity:
        raise InvalidInput("候选和当前母版或项目版本不同，请重新试算。")
    files, problems = _scan(directory, sorted(PAIR))
    if problems:
        raise InvalidInput("候选副本不完整 · " + "、".join(problems))
    if any(files[p]["sha256"] != result["files"][p] for p in PAIR):
        raise InvalidInput("候选文件已变化，请核对后再试。")
    return result


def _current_avatar(root, project, key):
    base = root / ".rework"
    if base.is_symlink():
        raise InvalidInput("工作区目录不能是链接。")
    task = _read(base, key, project["id"])
    result = _checked_avatar(base / key, task, avatar_reduction.source(root, project))
    if task["stage"] != "rig" or task["origin"] != _origin(root, project, "rig")[1]:
        raise InvalidInput("候选依赖的附件、输入或登记已变化，请重新试减。")
    return result


def preview_candidate(root, project, key):
    """Unmet budgets may still be inspected. Never accept a client-supplied path."""
    _current_avatar(root, project, key)
    return f".rework/{key}/files/{avatar_reduction.VRM}"


def release_candidate(root, project, key):
    """Resolve only a complete, still-current Stage 7 trial under the project lock."""
    result = _current_avatar(root, project, key)
    plan, count = result["plan"], result["actual"]
    if (not result["met"] or result["missed"] or count > plan["target"]
            or (plan["mode"] != "limit" and count != plan["target"])
            or count != sum(row["actual"] for row in result["parts"].values())):
        raise InvalidInput("所选整身候选未达标，请调整预算或改选母版。")
    return dict(workspace=key, plan=plan["token"], source=plan["source"],
                files=result["files"], mode=plan["mode"], target=plan["target"], actual=count)


def _avatar_list(root, project, base):
    snapshot = avatar_reduction.inspect(root, project)
    candidates = []
    for path in base.glob("*"):
        if not ID.fullmatch(path.name):
            continue
        task = _read(base, path.name, project["id"])
        if "avatar" not in task or task["status"] != "open":
            continue
        result = task["avatar"]
        plan = result["plan"]
        candidates.append(dict(workspace=task["workspace"], created=task["created_at"],
                               target=plan["target"], actual=result["actual"], met=result["met"],
                               stale=plan["source"] != snapshot["source"]))
    return dict(revision=project["revision"], **snapshot,
                candidates=sorted(candidates, key=lambda c: c["created"], reverse=True))


def _comparison(root, project, task, directory, report, body, runner):
    if report["problems"]:
        raise InvalidInput("请先处理文件检查问题，再比较模型。")
    expected = task.get("expected") or {}
    if "expected" in body and body["expected"] != expected:
        raise InvalidInput("比较不能更改预期范围。请在 Studio 继续修改时确认补充。")
    diff = rework_diff.build(root, directory, task, report, expected,
                             body.get("blend") is True, runner, PREVIEW)
    latest = _read(directory.parent, task["workspace"], project["id"])
    if _inspect(root, project, latest, directory)[2]["token"] != report["token"]:
        raise InvalidInput("比较期间文件已变化，请重新检查。")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp) / "result"
        path.write_bytes(history._encode(dict(diff=diff, digest=history._hash(diff))))
        path.replace(history._path(directory, "diff.json"))


def _attach_diff(directory, task, report):
    if task.get("expected"):
        report["agent_instruction"] += "\n预期修改范围 · " + json.dumps(task["expected"], ensure_ascii=False)
    path = directory / "diff.json"
    if not path.exists():
        return
    report["diff_stale"] = True
    try:
        record = json.loads(history._path(directory, "diff.json").read_bytes())
        diff = record["diff"]
        if (diff["version"] != rework_diff.REPORT_VERSION or record["digest"] != history._hash(diff)
                or diff["token"] != report.get("file_token", report["token"])):
            return
    except (ValueError, KeyError, OSError, TypeError):
        return
    # Derived on read so existing v2 reports retain their original evidence and digest.
    diff["review"] = rework_diff.review(diff)
    diff["scope_history"] = task.get("scope_history", [])
    report.update(diff=diff, diff_stale=False, review_digest=record["digest"])
    scope = (f"范围外 {diff['review']['counts'].get('unexpected', 0)} 项（按类别和对象名汇总），"
             f"各文件合计 {diff['counts'].get('unexpected', 0)} 条记录"
             if diff["expected"] else "未声明预期范围，请逐项核对")
    report["agent_instruction"] += f"\n本轮差异 · {path} · {scope}"
    if diff["review"]["discrepancies"]:
        report["agent_instruction"] += (f"。有 {diff['review']['discrepancies']} 项在不同文件中的记录有差异，"
                                        "请核对 rework inspect 返回的 diff.review.items 中 discrepancy 为 true 的项，"
                                        "包括预期内的变化")
    if diff["binding_counts"]:
        counts = diff["binding_counts"]
        outside = f"（范围外 {counts.get('unexpected', 0)} 件）" if diff["expected"] else ""
        report["agent_instruction"] += f"。另有 {sum(counts.values())} 件仅绑定表变化{outside}，详见 skin.binding_only"
    if diff["checks"]:
        report["agent_instruction"] += "\n建议复查（验收链接追加 &compare=项目名） · " + " → ".join(diff["checks"])


def execute(store, pid, body, runner=None, *, studio=False):
    with impact._locked(store, pid, body) as (root, project):
        base = root / ".rework"
        if base.is_symlink():
            raise InvalidInput("工作区目录不能是链接。")
        action = body.get("action")
        if "face_topology" in body and action != "create":
            raise InvalidInput("请在创建面部布线任务时选择范围。")
        if ("hair_design" in body or "hair_rebuild" in body) and action != "create":
            raise InvalidInput("请在创建头发任务时选择建模方案。")
        if "note" in body and action != "handoff":
            raise InvalidInput("请用 handoff 保存交接草稿。")
        if "scope_change" in body and action != "continue":
            raise InvalidInput("仅继续修改时可补充预期范围。")
        revision = project["revision"]
        if action not in ACTIONS and not (studio and action == "repair"):
            raise InvalidInput("请选择有效的返工操作。")
        if action in ("list", "create"):
            stage = body.get("stage")
            if not isinstance(stage, str) or stage not in STAGES:
                raise InvalidInput("请选择返工阶段。")
        if action == "list":
            state = history._state(root, project, history._scope(stage))
            tasks = [_summary(_read(base, p.name, pid)) for p in base.glob("*") if ID.fullmatch(p.name)]
            tasks.sort(key=lambda t: t["created_at"], reverse=True)
            return dict(revision=revision, tasks=tasks, choices=_choices(state))
        if action == "avatar-list":
            return _avatar_list(root, project, base)
        if action == "face-plan":
            return dict(revision=revision, **face_topology.plan(root))
        if action == "expression-plan":
            return dict(revision=revision, **expression_reduction.inventory(root, project)[0])
        if action == "expression-reduce":
            options = expression_reduction.prepare(root, project, body.get("face_reduction"))
            paths = sorted(PAIR)
            if (root / expression_reduction.CHECK).is_file():
                paths.append(expression_reduction.CHECK)
            request = dict(stage="expressions", paths=paths, expected=options["expected"],
                           goal=f"面部试减 · 选中件 {options['before']:,} → {options['target']:,} 面",
                           preserve="保护原貌、眼妆、唇缘、全部形态键和视线，保留选区外网格与绑定")
            if "review_mode" in body:
                request["review_mode"] = body["review_mode"]
            task = _create(root, base, project, request, expression_plan=options, runner=runner)
        elif action in ("avatar-plan", "avatar-reduce"):
            request = body.get("avatar")
            if not isinstance(request, dict):
                raise InvalidInput("请提供整身预算。")
            previous = None
            if "previous" in request:
                identity = avatar_reduction.source(root, project)
                previous = request["previous"]
                prior = _avatar_candidate(base, previous, pid, identity)
                request = avatar_reduction.retry(request, prior, identity)
            if action == "avatar-plan":
                return dict(revision=revision, **avatar_reduction.prepare(root, project, request, preview=True))
            plan = avatar_reduction.prepare(root, project, request, preview=False)
            if previous:
                plan["previous"] = previous
                plan["original_brief"] = prior["plan"].get("original_brief", prior["plan"]["brief"])
                plan["prior_counts"] = {k: v["actual"] for k, v in prior["parts"].items()}
            trial = dict(stage="rig", paths=sorted(PAIR), expected=plan.get("expected", {}),
                         goal=f"整身试减 · {plan['target']:,} 面",
                         preserve="保留母版、蒙皮、物理、表情和视线")
            task = _create(root, base, project, trial, avatar_plan=plan, runner=runner)
        elif action == "reduction-plan":
            return dict(revision=revision, **reduction.plan(root, project))
        elif action == "reduce":
            options = reduction.prepare(root, project, body.get("reduction"))
            request = dict(stage="groups", paths=[reduction.path_for(options["role"])],
                           goal=f"智能减面 · {options['group']} · 目标 {options['target']:,} 面",
                           preserve="保留分件、分组、保护件和组外网格")
            task = _create(root, base, project, request, reduce_options=options, runner=runner)
        elif action == "create":
            task = _create(root, base, project, body)
        else:
            task = _read(base, body.get("workspace"), pid)
            if task["status"] != "open":
                raise InvalidInput("此返工已经结束。")
        if "expression_reduction" in task:
            if action not in ("expression-reduce", "inspect", "diff", "discard", "accept", "handoff"):
                raise InvalidInput("面部试减副本只供验收，请从当前原件重新试减。")
            if action == "accept" and not studio:
                raise InvalidInput("请由创作者在 Studio 核对同版表情后接回。")
        if "avatar" in task and action not in ("avatar-reduce", "inspect", "diff", "discard"):
            raise InvalidInput("整身试减稿只供对照，不可直接覆盖母版。")
        directory = base / task["workspace"]
        state, files, report = _inspect(root, project, task, directory, refresh_trial=action == "inspect")
        if action == "diff":
            _comparison(root, project, task, directory, report, body, runner)
        elif action not in ("create", "inspect", "reduce", "avatar-reduce", "expression-reduce"):
            if body.get("token") != report["token"]:
                raise InvalidInput("工作区或原件已变化，请刷新并重新检查。")
            if action == "repair":
                task = _repair(directory, task, files, report, body, project)
                directory = base / task["workspace"]
            elif action == "accept":
                if "review_digest" in body:
                    _attach_diff(directory, task, report)
                    if body["review_digest"] != report.get("review_digest"):
                        raise InvalidInput("差异报告已变化，请刷新检查并重新确认。")
                return _accept(store, root, project, task, directory, state, files, report)
            if action == "save-reduction":
                if "reduction" not in task or task.get("saved_reduction") or not report["can_accept"]:
                    raise InvalidInput("请先检查减面候选。")
                saved = hair_rebuild.save(directory, report, files, role=task["reduction"]["role"])
                task = dict(task, saved_reduction=saved)
                _save(directory, task)
            if action in ("save-hair", "save-face"):
                kind = action.removeprefix("save-")
                saved = hair_rebuild.save(directory, report, files, kind=kind)
                field = "saved_" + kind
                task = dict(task, **{field: [*task.get(field, []), saved]})
                _save(directory, task)
            if action == "discard":
                task = dict(task, status="discarded", closed_at=_now_iso(), changed=report["changed"])
                _save(directory, task)
                return dict(revision=revision, task=_summary(task))
            if action == "handoff":
                if body.get("note") == {}:
                    task.pop("handoff", None)
                else:
                    if not report["can_accept"]:
                        raise InvalidInput("请先完成副本修改并处理文件检查问题。")
                    task["handoff"] = dict(note=notebook.validate(body.get("note"), task["stage"]),
                                           files=history._hash(files), round=len(task["feedback"]))
                _save(directory, task)
            if action == "continue":
                if "reduction" in task:
                    raise InvalidInput("请从原件重新试减。")
                task = _next_round(task, body, studio)
                if task["stage"] == "expressions":
                    if "review" not in task:
                        review_policy.freeze(root, directory, task, {}, project)
                    task["review"]["expressionArt"] = expression_art.targets(root, project)
                    task["review"]["feedback_digest"] = history._hash(task["feedback"])
                migrate_rig = False
                if task["stage"] == "rig":
                    if "review" not in task:
                        review_policy.freeze(root, directory, task, body, project)
                    review = task["review"]
                    if "rigArt" not in review:
                        migrate_rig = True
                        baseline = task.get("repair", task["origin"])["files"]
                        review.update(schema=3, rigArt=dict(extraLimit=rigging.art_limit(body),
                                                            source=baseline.get(PREVIEW)))
                    elif "rig_art_extra_limit" in body:
                        review["rigArt"]["extraLimit"] = rigging.art_limit(body)
                if "review" in task and ("scope_change" in body or "expressionArt" in task["review"]
                                         or migrate_rig):
                    plan = dict(task["review"], expected=task.get("expected", {}))
                    del plan["key"]
                    task["review"] = review_policy.save_plan(directory / "scratch", plan)
                _save(directory, task)
            _, _, report = _inspect(root, project, task, directory)
        _attach_diff(directory, task, report)
        if "avatar" in task:
            plan = task["avatar"]["plan"]
            if not report["problems"] and "previous" in plan:
                try:
                    prior = _avatar_candidate(base, plan["previous"], pid, plan["source"])
                    report["previous"] = dict(workspace=plan["previous"], sha=prior["files"][PREVIEW],
                                              actual=prior["actual"])
                except (InvalidInput, FileNotFoundError):
                    report["previous_warning"] = "前稿已变化或不可用，仅与母版对照。"
            return dict(revision=revision, task=_summary(task), **report)
        report["agent_instruction"] += ("\n有后续阶段要复查的细节时，用 rework handoff 留下交接草稿，"
                                        "接回后才进入制作记录。见 docs/character-notebook.md。")
        if report.get("stale_handoff"):
            report["agent_instruction"] += "旧草稿已失效，需按最新副本重新核验。"
        if task["stage"] == "rig":
            from server.services import poses
            report["agent_instruction"] += poses.brief(root)
            if "rigArt" not in task.get("review", {}):
                report["agent_instruction"] += "旧工作区请先继续返工，保留原档位并刷新动作参照验收计划。\n"
        if not hair_rebuild.independent(task):
            report["agent_instruction"] += notebook.brief(store, pid, task["stage"])
        if task["stage"] == "expressions":
            art = expression_art.targets(root, project)
            report["agent_instruction"] += expression_art.brief(art, local=True)
            if task.get("review", {}).get("expressionArt") != art:
                report["agent_instruction"] += ("试减稿请先解决检查问题并刷新检查，按最新目标重新验收。"
                                                 if "expression_reduction" in task else
                                                 "设定图已更换，请继续返工刷新验收组后再交付。")
        if "review" in task and (task["stage"] != "rig" or "rigArt" in task["review"]):
            report["review"] = task["review"]
            report["agent_instruction"] += review_policy.brief(root, task["review"])
        return dict(revision=revision, task=_summary(task), **report)
