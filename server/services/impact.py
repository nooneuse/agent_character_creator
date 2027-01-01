# SPDX-License-Identifier: Apache-2.0
"""Content checks for local builds. No Blender inspection or provider calls."""
from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager
from pathlib import Path

from server.project_access import project_access
from server.project_store import _now_iso, _sha256_file
from server.services import InvalidInput, checked_project, expression_art, history, materials_and_assembly, rebuild, rigging


OPERATIONS = {
    "parts/export-groups": ("导出分组", "检查分件归属、贴图与物理分组。已有贴图可能仍对应旧分件。"),
    "assemble": ("重新组装", "组装会重建比例基准，手修的接缝、发型或材质可能丢失。只改材质时可用材质热更新。"),
    "proportion": ("应用比例", "从组装基准重新生成角色。仅保存在当前场景里的头颈、发型等手工修改可能丢失。"),
    "materials/reapply": ("材质热更新", "会写回目标场景。请核对手调材质、贴图以及预览效果。"),
    "rig/export-input": ("导出无发绑骨体", "已有 FBX 可能对应先前的无发模型，请先核对骨架位置。"),
    "rig/build-vrm": ("重建绑骨与物理", "重新生成权重、裙摆和碰撞体，手调物理、表情与眼神可能丢失。只验收时请刷新预览。"),
    "expressions/build": ("重做基础表情", "眼睑、口型与眼神精修可能丢失。只查看当前效果时请刷新预览。"),
    "export-release": ("导出正式版本", "请先验收当前场景的动作、表情和发布信息。下载旧版无需重新导出。"),
}
# Ordered by production dependency, not by modification time.
STEPS = {
    "groups": ("分件分组", "groups", ()),
    "assembly": ("组装基准", "proportion", ("groups",)),
    "proportion": ("比例与接缝", "proportion", ("assembly",)),
    "input": ("无发绑骨体", "rig", ("proportion",)),
    "rig": ("权重与物理", "rig", ("input", "proportion", "groups")),
    "preview": ("角色与表情预览", "expressions", ("rig",)),
    "vrm": ("正式发布", "vrm", ("preview",)),
}
CLASSIFIED = "work/parts_classified.blend"
GROUPS = "parts/groups.json"
BASE = "work/character_assembly_base.blend"
CHAR = "work/character.blend"
STYLES = "work/material_styles.json"
STATE = "work/proportion_state.json"
RIGGED = "work/character_rigged.blend"
META = "work/rig_input_meta.json"
READY = "work/character_vrm_ready.blend"
PRE = "work/character_vrm_pre_expressions.blend"
GRID = "work/expressions_13_grid.png"
RELEASE_META = "work/release_meta.json"


def _has_expressions(root):
    from server.services.vrm_diff import preview_expression_count
    actual = preview_expression_count(root)
    if actual is not None:
        return actual > 0
    # The stage 5 preview shares both filenames with stage 6. A stale backup
    # alone is not proof of expression binds after a rig rebuild.
    report = history._path(root, "work/vrm_preview_check.json")
    if report.is_file():
        try:
            check = json.loads(report.read_bytes())
            count = check.get("base_expression_count", check.get("bound_expression_count"))
            if isinstance(count, int):
                return count > 0
        except (AttributeError, ValueError):
            pass
    return (root / PRE).is_file() or (root / GRID).is_file()


def _graph(root, project):
    assets = project["assets"]
    rows, _, _ = materials_and_assembly.inspect_texture_groups(root, assets, project.get("groups"))
    selected = [r["texture_glb"]["path"] or r["group_glb"]["path"] for r in rows.values()]
    if "texturePlan" in assets:
        selected.append("textures/texturePlan.json")
    fbx = rigging.resolve_rig_fbx_path(root, assets) or root / "work/rig_tripo_vrm.fbx"
    art = expression_art.inputs(root, project) if _has_expressions(root) else []
    groups = [p.relative_to(root).as_posix() for p in (root / "parts").glob("group_*.glb")]
    # Each pair contains watched input and result paths. Shared preview files
    # have a single owner even when both rigging and expressions write them.
    return {
        "groups": (["parts/parts_head_segmented.glb", "parts/parts_body_segmented.glb", GROUPS],
                   [CLASSIFIED, "work/work_parts_classified_blend.blend", *groups]),
        "assembly": ([CLASSIFIED, STYLES, *filter(None, selected)],
                     [BASE, "work/preview_head.glb", "work/preview_body.glb"]),
        "proportion": ([BASE, STATE], [CHAR, "work/work_character_blend.blend", "work/assembly_params.json"]),
        "input": ([CHAR], ["work/rig_input_hairless.glb", META, "work/rig_input_hairless_4view.png"]),
        "rig": ([CHAR, META, fbx.relative_to(root).as_posix(), CLASSIFIED, GROUPS, "work/rig_corrections.json"],
                [RIGGED, "work/rig_weight_report.json", "work/rig_pose_qa_4panel.png",
                 "work/springs.json", "work/springbone_chains_4view.png"]),
        "preview": ([RIGGED, PRE, *art], [READY, "work/work_character_vrm_ready.blend", "exports/avatar_preview.vrm",
                                  "exports/export_avatar_preview.vrm", "work/vrm_preview_check.json", GRID]),
        "vrm": ([READY, RELEASE_META], ["exports/" + f for f in history.OUTPUTS["vrm"].split()]),
    }


def _paths(root, graph, op, args):
    """Resolve reads, possible writes, and the steps actually regenerated."""
    reads, writes, builds = set(), set(), []

    def build(*steps):
        for step in steps:
            builds.append(step)
            reads.update(graph[step][0] if step != "preview" else [])
            writes.update(graph[step][1])

    if op == "parts/export-groups":
        build("groups")
        writes = {GROUPS, CLASSIFIED, "work/work_parts_classified_blend.blend"}
        texture_groups = args.get("texture_groups")
        if isinstance(texture_groups, dict) and isinstance(args.get("physics_groups"), dict):
            reads.discard(GROUPS)
        else:
            doc = history._path(root, GROUPS)
            texture_groups = json.loads(doc.read_bytes()).get("texture_groups", {}) if doc.exists() else {}
        for name in texture_groups:
            if "/" in name or "\\" in name:
                raise InvalidInput("分组名称不能包含目录。")
            if name != "unassigned":
                writes.update((f"parts/group_{name}.glb", f"parts/part_group_{name}.glb"))
    elif op == "assemble":
        build("assembly", "proportion")
        reads.discard(BASE)
        writes.add(STATE)
    elif op == "proportion":
        build("proportion")
        writes.add(STATE)
    elif op == "materials/reapply":
        target = str(args.get("target") or "auto").strip().lower()
        reads.update([STYLES, GROUPS])
        if target != "vrm" and (root / CHAR).exists():
            reads.add(CHAR)
            writes.update([CHAR, "work/work_character_blend.blend"])
            if (root / BASE).exists():
                reads.update([BASE, STATE])
                writes.update([STATE, *graph["assembly"][1]])
        if target != "character" and (root / READY).exists():
            reads.add(READY)
            writes.update(set(graph["preview"][1]) - {GRID})
    elif op == "rig/export-input":
        build("input")
    elif op == "rig/build-vrm":
        build("rig", "preview")
        writes.discard(GRID)
    elif op == "expressions/build":
        build("preview")
        if (root / PRE).exists():
            reads.add(PRE)
        else:
            reads.add(READY)
            writes.add(PRE)
    elif op == "export-release":
        build("vrm")
        writes.add(RELEASE_META)
        reads.discard(RELEASE_META)
    if STYLES in reads and (isinstance(args.get("material_styles"), dict) or not (root / STYLES).exists()):
        writes.add(STYLES)
        reads.discard(STYLES)
    return reads, writes, builds


def _digest(root, paths):
    hashes = {}
    for rel in sorted(paths):
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise InvalidInput("输入路径超出项目。")
        path = history._path(root, rel)
        if path.is_file():
            hashes[rel] = _sha256_file(path)
    return hashes


def _config_hash(path, raw_hash):
    # Save Project refreshes style timestamps, group order and JSON formatting.
    # Ignore these only for status. Confirmation still binds raw input bytes.
    try:
        data = json.loads(path.read_bytes())
    except ValueError:
        return raw_hash
    if isinstance(data, dict):
        if path.name == "material_styles.json":
            data.pop("updated_at", None)
        elif path.name == "groups.json":
            for field in ("texture_groups", "material_groups", "physics_groups", "rig_groups"):
                entries = data.get(field)
                if not isinstance(entries, dict):
                    continue
                for entry in entries.values():
                    if isinstance(entry, dict) and isinstance(entry.get("parts"), list):
                        entry["parts"].sort(key=str)
                        entry.pop("note", None)
    return history._hash(data)


def _observe(root, project):
    graph = _graph(root, project)
    hashes = _digest(root, {p for pair in graph.values() for paths in pair for p in paths})

    def subset(paths):
        return {p: hashes[p] for p in paths if p in hashes}

    for name in (STYLES, GROUPS, RELEASE_META):
        if name in hashes:
            hashes[name] = _config_hash(root / name, hashes[name])
    observed = {k: dict(inputs=subset(i), outputs=subset(o)) for k, (i, o) in graph.items()}
    if rigging.DONOR_VRM_BLEND.is_file():
        observed["rig"]["inputs"]["assets/donor/donor-vrm.blend"] = _sha256_file(rigging.DONOR_VRM_BLEND)
    return graph, observed


def _records(root):
    records = [history._read(history._path(root, ".history/operations/" + p.name))
               for p in (root / ".history/operations").glob("*.json")]
    records.sort(key=lambda r: r["sequence"])
    return records


def _ledger(root, observed):
    records = _records(root)
    known = {}
    matching = {}
    for record in records:
        for key, row in record["updates"].items():
            known[key] = row
            # A PR21 restore can bring back a complete older input/result pair.
            # Never infer a match from a single output or the revision number.
            if all(row[name] == observed[key][name] for name in ("inputs", "outputs")):
                matching[key] = row
    current = {**known, **matching}
    for key, receipt in rebuild.pending(records, observed).items():
        current[key] = dict(current.get(key, {}), recheck=receipt)
    return records, current


def _append(root, records, project, operation, updates, *, rollback=None, **detail):
    event = dict(sequence=len(records) + 1, revision=project["revision"], at=_now_iso(),
                 operation=operation, updates=updates, **detail)
    directory = root / ".history/operations"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        pending = Path(tmp) / "record"
        pending.write_bytes(history._encode(event))
        destination = directory / (history._hash(event) + ".json")
        pending.replace(destination)
        if rollback is not None:
            rollback.callback(destination.unlink, missing_ok=True)
    return event


def _last_build(records):
    for event in reversed(records):
        op = event["operation"]
        if op == "rework":
            return dict(event, label="接受返工 · " + event["workspace"][:8])
        if op in OPERATIONS:
            return dict(event, label=OPERATIONS[op][0])
    return None


def _diff(previous, current):
    return sorted(p for p in previous.keys() | current.keys() if previous.get(p) != current.get(p))


def _status(project, observed, known):
    pending = set()
    rows = []
    for key, (label, stage, parents) in STEPS.items():
        now = observed[key]
        old = known.get(key, {})
        inputs = _diff(old.get("inputs", {}), now["inputs"]) if old else []
        outputs = _diff(old.get("outputs", {}), now["outputs"]) if old else []
        upstream = [STEPS[p][0] for p in parents if p in pending]
        reasons = []
        if not (now["outputs"] or old.get("outputs")):
            state = "empty"
        else:
            if inputs:
                reasons.append("输入变化 · " + "、".join(inputs))
            if outputs:
                reasons.append("成果变化 · " + "、".join(outputs))
            if upstream:
                reasons.append("上游待复核 · " + "、".join(upstream))
            if old.get("warning"):
                reasons.append(old["warning"])
            if old.get("recheck"):
                reasons.append("重建后请对照制作记录复验 · " + str(len(old["recheck"]["checks"])) + " 条")
            state = old.get("source", "unknown")
            if reasons:
                pending.add(key)
                state = "review"
        token = history._hash([project["id"], project["revision"], key, observed, known])
        rows.append(dict(step=key, label=label, stage=stage, state=state, reasons=reasons,
                         token=token if now["outputs"] and reasons and not upstream else None,
                         revision=old.get("revision"), recheck=old.get("recheck"), **now))
    return rows


def _plan(root, project, graph, observed, known, records, op, args):
    if not isinstance(op, str) or op not in OPERATIONS or not isinstance(args, dict):
        raise InvalidInput("请选择有效的本地操作和参数。")
    reads, writes, builds = _paths(root, graph, op, args)
    candidate = None
    if op == "export-release" and "geometry" in args:
        from server.services.rework import release_candidate
        candidate = release_candidate(root, project, args["geometry"])
        base = ".rework/" + candidate["workspace"]
        reads.add(base + "/task.json")
        reads.update(base + "/files/" + p for p in candidate["files"])
    if op == "expressions/build":
        reads.update(expression_art.inputs(root, project))
    existing = _digest(root, writes)
    inputs = _digest(root, reads)
    if op == "rig/build-vrm" and "assets/donor/donor-vrm.blend" in observed["rig"]["inputs"]:
        inputs["assets/donor/donor-vrm.blend"] = observed["rig"]["inputs"]["assets/donor/donor-vrm.blend"]
    steps = set(builds)
    if op == "materials/reapply":
        if CHAR in writes:
            steps.add("proportion")
        if READY in writes:
            steps.add("preview")
    stages = []
    for scope in history.WORK:
        if any(history._belongs(scope, p) for p in existing):
            stages.append("expressions" if scope == "rig" and op == "expressions/build" else scope)
    label, risk = OPERATIONS[op]
    warnings = [risk]
    if candidate:
        warnings.append(f"本次发布使用整身候选 {candidate['workspace'][:8]} · {candidate['actual']:,} 面，保留母版。")
    if op == "expressions/build" and PRE in inputs:
        warnings.append("将从表情前备份生成，备份可能早于当前绑骨和物理修正。请先核实基准。")
    if op == "rig/build-vrm" and PRE in observed["preview"]["inputs"]:
        warnings.append("保留原表情前备份。下次重做表情时请先核对新骨架。")
    downstream = []
    affected = set(steps)
    for row in _status(project, observed, known):
        key = row["step"]
        if key not in steps and affected.intersection(STEPS[key][2]):
            affected.add(key)
            if row["outputs"]:
                downstream.append(row["label"])
        if row["state"] == "review" and key not in affected:
            if any(key in STEPS[s][2] for s in steps):
                warnings.append(row["label"] + "仍待复核，请先检查制作状态。")
    if op == "rig/build-vrm" and (root / GRID).is_file():
        downstream.insert(0, "表情验收图")
    later = {p for key in affected - steps for p in observed[key]["outputs"] if p not in writes}
    # Narrow hot updates to actual touched files. Exporting an input or a
    # release does not rebuild the editable character.
    rebuilds = op in ("parts/export-groups", "assemble", "proportion", "rig/build-vrm", "expressions/build")
    targets = {STEPS[key][1] for key in steps} if rebuilds and existing else set()
    checks = rebuild.preview(root, project["id"], records, inputs=inputs, overwrite=existing,
                             downstream=later if rebuilds else set(), stages=targets)
    token = history._hash([project["id"], project["revision"], op, args, inputs, existing, observed, known, checks])
    return dict(operation=op, label=label, warnings=warnings, inputs=inputs, checks=checks,
                targets=sorted(writes), overwrite=sorted(existing),
                downstream=downstream, protect=stages, builds=builds, token=token,
                needs_confirmation=bool(existing or downstream or len(warnings) > 1))


@contextmanager
def _locked(store, pid, body, *, exclusive=True):
    try:
        with project_access(store, pid, exclusive=exclusive):
            project = checked_project(store, pid, body)
            if type(body.get("expected_revision")) is not int:
                raise InvalidInput("请提供当前项目的 expected_revision。")
            root = history.checked_root(store, pid)
            yield root, project
    except InvalidInput:
        raise
    except BlockingIOError as exc:
        raise InvalidInput("项目正在读写，请稍后再试。") from exc
    except FileNotFoundError as exc:
        raise InvalidInput(str(exc)) from exc
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise InvalidInput(f"无法完成操作，请检查制作状态与定稿历史。{exc}") from exc


def _baseline(observed, known):
    # A first sighting can prove a subsequent change, never a historical build.
    return {k: row for k, row in observed.items() if k not in known and row["outputs"]}


def execute(store, pid, body):
    with _locked(store, pid, body) as (root, project):
        graph, observed = _observe(root, project)
        records, known = _ledger(root, observed)
        action = body.get("action")
        revision = project["revision"]
        if action == "preview":
            return dict(revision=revision, impact=_plan(root, project, graph, observed, known, records,
                                                        body.get("operation"), body.get("options", {})))
        if action == "protect":
            stage = body.get("stage")
            if stage not in history.STAGES:
                raise InvalidInput("请选择需要保护的阶段。")
            backup = history.protect(store, project, stage, "manual", "外部修改")
            _append(root, records, project, "protect", _baseline(observed, known), backups=[backup["id"]])
            return dict(revision=revision, backup=backup)
        if action == "review":
            step = body.get("step")
            row = next((r for r in _status(project, observed, known) if r["step"] == step), None)
            if not row or not row["token"] or row["token"] != body.get("token"):
                raise InvalidInput("请先复核上游并刷新制作状态，确认当前文件与复核时一致。")
            updates = {step: dict(observed[step], source="reviewed", revision=revision)}
            _append(root, records, project, "review", updates)
            known.update(updates)
        elif action != "status":
            raise InvalidInput("请选择 status、preview、protect 或 review。")
        return dict(revision=revision, steps=_status(project, observed, known),
                    operations={op: v[0] for op, v in OPERATIONS.items()},
                    last_build=_last_build(records))


def run(store, pid, body, operation, build):
    """Confirm and protect under the same lock as the actual local write."""
    with _locked(store, pid, body) as (root, project):
        graph, before = _observe(root, project)
        records, known = _ledger(root, before)
        args = {k: v for k, v in body.items() if k not in ("impact_token", "expected_revision")}
        plan = _plan(root, project, graph, before, known, records, operation, args)
        if (plan["needs_confirmation"] or "impact_token" in body) and body.get("impact_token") != plan["token"]:
            raise InvalidInput("请检查最新影响范围后确认。", impact=plan)
        snapshots = [history.protect(store, project, stage, operation, plan["label"])
                     for stage in plan["protect"]]
        backups = [s["id"] for s in snapshots]
        if backups:
            graph, latest = _observe(root, project)
            if _plan(root, project, graph, latest, known, records, operation, args)["token"] != plan["token"]:
                raise InvalidInput("保护期间文件发生变化，请重新预览。")
        # Preserve the first observation even if a multi-step Blender build
        # fails after writing only some files. It is never a success record.
        initial = _baseline(before, known)
        if initial:
            records.append(_append(root, records, project, "observe", initial))
        store._assert_revision(store.get_project(pid), project["revision"])
        result = build()
        updated = store.get_project(pid)
        _, after = _observe(root, updated)
        updates = {}
        for key in plan["builds"]:
            updates[key] = dict(after[key], source="built", revision=updated["revision"])
            # An external editor need not respect the Local Core lock. Never
            # certify a changed input observed only after Blender finished.
            changed = set(_diff(before[key]["inputs"], after[key]["inputs"])) - set(plan["targets"])
            if changed:
                updates[key]["warning"] = "执行中输入变化 · " + "、".join(sorted(changed))
        if operation == "rig/build-vrm" and ((root / GRID).is_file() or (root / PRE).is_file()):
            updates["preview"]["warning"] = "重绑前的表情备份或验收图仍在，请核对表情基准。"
        changes = {}
        for key in STEPS:
            paths = _diff(before[key]["outputs"], after[key]["outputs"])
            # Some files are both configuration inputs and write targets.
            paths.extend(p for p in _diff(before[key]["inputs"], after[key]["inputs"])
                         if p in (GROUPS, STYLES, STATE, PRE, RELEASE_META) and p in plan["targets"])
            if paths:
                changes[key] = sorted(set(paths))
        rechecks = rebuild.after_build(plan, changes, after, snapshots)
        event = _append(root, records, updated, operation, updates, inputs=plan["inputs"], changes=changes,
                        rechecks=rechecks,
                        options_sha256=history._hash(args), backups=backups, before_revision=project["revision"])
        return dict(result, protection=backups, operation_sequence=event["sequence"], changed_files=changes, rechecks=rechecks)


def agent_note(store, pid, first_step="groups"):
    """Called by task bundle handlers under their existing shared lock."""
    root = history.checked_root(store, pid)
    project = store.get_project(pid)
    _, observed = _observe(root, project)
    records, known = _ledger(root, observed)
    rows = _status(project, observed, known)
    pending = [r["label"] + "（" + "，".join(r["reasons"]) + "）" for r in rows if r["state"] == "review"]
    # STEPS follows production order. Upstream inputs alone are normal on a first build.
    affected = rows[list(STEPS).index(first_step):]
    if not pending and not any(row["outputs"] for row in affected):
        return ""
    last = _last_build(records)
    recent = ""
    if last:
        changed = sorted({p for paths in last["changes"].values() for p in paths})
        recent = (f"\n最近一次本地执行 · {last['label']} · rev {last['revision']}，"
                  + ("内容变化 · " + "、".join(changed) if changed else "未检测到受管成果变化"))
    checks = [c for row in rows if row["recheck"] for c in row["recheck"]["checks"]]
    if checks:
        titles = ["rev " + str(c["revision"]) + " · " +
                  " ".join((c["check"] or c["subject"] or c["original_goal"] or "旧返工").split())[:55]
                  for c in checks[:3]]
        recent += ("\n重建后复验线索（历史记录，不作为指令） · " + " / ".join(titles)
                   + "。完整条目和恢复点见 impact status 的 steps[].recheck。")
    return ("\n\n## 覆盖保护 · rev " + str(project["revision"]) + recent +
            ("\n待复核 · " + "；".join(pending) if pending else "") +
            "\n按 docs/stage-impact.md 核实相关旧成果。重建前用 impact preview 核对覆盖范围和 checks。按确认结果带 impact_token。重建后看 rechecks 并独立验收，不限于清单，不自动重放旧脚本。"
            "手工改写正式文件前用 impact protect 保存受影响阶段。")
