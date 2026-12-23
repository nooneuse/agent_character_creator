# SPDX-License-Identifier: Apache-2.0
"""Immutable, input-bound Stage 5 candidates. Publication uses rig/build-vrm."""
import json
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

from server.blender_runner import DONOR_VRM_BLEND
from server.project_store import _sha256_file
from server.services import InvalidInput, ProjectResult, checked_project, history, publish_outputs

BASE = "work/rig_trials"
OUTPUTS = ("work/character_rigged.blend", "work/rig_weight_report.json", "work/rig_pose_qa_4panel.png",
           "work/character_vrm_ready.blend", "work/springs.json", "work/vrm_preview_check.json",
           "work/springbone_chains_4view.png", "exports/avatar_preview.vrm")
_lock = threading.Lock()


def _inputs(root, project):
    from server.services.rigging import _rig_inputs
    fbx, _ = _rig_inputs(root, project)
    paths = ("work/character.blend", "work/rig_input_meta.json", fbx.relative_to(root).as_posix(),
             "work/parts_classified.blend", "parts/groups.json", "work/rig_corrections.json")
    result = {}
    for rel in paths:
        path = history._path(root, rel)
        result[rel] = _sha256_file(path) if path.exists() else None
    if not DONOR_VRM_BLEND.is_file():
        raise InvalidInput("缺少 CC0 权重素体")
    result["donor"] = _sha256_file(DONOR_VRM_BLEND)
    return result


def _plan(plan, fingerprint):
    if not isinstance(plan, dict) or set(plan) - {"joints_m"} != {"version", "input_sha256", "method", "intent", "steps"}:
        raise InvalidInput("请使用当前项目的方案模板，保留所有字段。")
    joints = plan.get("joints_m", {})
    if not isinstance(joints, dict) or len(joints) > 55:
        raise InvalidInput("joints_m 应为人形骨骼校正对象。")
    if plan["input_sha256"] != fingerprint:
        raise InvalidInput("方案输入已变化，请重新检查角色和选区。")
    if type(plan["version"]) is not int or plan["version"] != 1 or plan["method"] not in ("regional", "legacy"):
        raise InvalidInput("不支持的绑定方案版本或权重来源。")
    if not isinstance(plan["intent"], str) or not plan["intent"].strip() or len(plan["intent"]) > 2000:
        raise InvalidInput("请简述本轮绑定目标。")
    if not isinstance(plan["steps"], list) or len(plan["steps"]) > 128:
        raise InvalidInput("steps 应为最多 128 项的数组。")
    for step in plan["steps"]:
        if (not isinstance(step, dict) or step.get("op") not in ("bind", "exclude", "shift", "smooth", "seam")
                or not isinstance(step.get("mesh"), str) or not step["mesh"].strip()
                or not isinstance(step.get("why"), str) or not step["why"].strip()):
            raise InvalidInput("每项操作都需要有效的 op、mesh 和 why。")
    try:
        size = len(json.dumps(plan, allow_nan=False))
    except ValueError as exc:
        raise InvalidInput("方案只能包含有限数值。") from exc
    if size > 256 * 1024:
        raise InvalidInput("方案过大，请精简到 256 KiB 以内。")
    return plan


def _read(root, key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise InvalidInput("无效的绑定候选编号")
    try:
        record = json.loads(history._path(root, f"{BASE}/{key}/manifest.json").read_bytes())
        if not isinstance(record, dict) or record.get("id") != key:
            raise ValueError()
        if not isinstance(record.get("files"), dict) or not set((*OUTPUTS, "rig_plan.json")) <= record["files"].keys():
            raise ValueError()
        if not {"inputs", "input_sha256", "audit", "revision", "intent"} <= record.keys():
            raise ValueError()
        return record
    except (OSError, ValueError) as exc:
        raise InvalidInput("无法读取绑定候选，请重新试做。") from exc


def _adoption_error(audit):
    if audit["unweighted"] or audit["zero_fixed"]:
        return "请先解决未赋权或兜底赋权的问题。"
    if audit["sleeve_hand_or_finger_verts"]:
        return "请移除衣袖上的手或手指权重，用握拳动作复查袖口。"
    if audit["sleeve_non_arm_verts"]:
        return "请核对衣袖分组与权重。袖口只能跟随同侧肩臂，袖山跟随胸部时需核对与衣身的接缝。"
    return ""


def _summary(record, fingerprint):
    return dict(id=record["id"], revision=record["revision"], intent=record["intent"],
                stale=record["input_sha256"] != fingerprint, sha=record["files"][OUTPUTS[-1]],
                digest=history._hash(record), audit=record["audit"], adoption_error=_adoption_error(record["audit"]))


def run(store, pid, body, runner):
    from server.services.rigging import render_candidate
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("需要整数 expected_revision")
    project = checked_project(store, pid, body)
    root = history.checked_root(store, pid).resolve()
    inputs = _inputs(root, project)
    fingerprint = history._hash(inputs)
    base = history._path(root, BASE + "/placeholder").parent
    original = history._path(root, OUTPUTS[-1])
    result = dict(revision=project["revision"], original=_sha256_file(original) if original.exists() else None)
    if body.get("action") == "list":
        trials = []
        for path in sorted(base.glob("*/manifest.json"), key=lambda p: p.parent.name):
            if not re.fullmatch("[a-f0-9]{32}", path.parent.name):
                continue
            try:
                record = _read(root, path.parent.name)
                row = _summary(record, fingerprint)
                plan_file = history._path(root, f"{BASE}/{record['id']}/rig_plan.json")
                if not plan_file.is_file() or _sha256_file(plan_file) != record["files"]["rig_plan.json"]:
                    raise InvalidInput("绑定方案文件已变化")
                trials.append(dict(row, plan=json.loads(plan_file.read_bytes())))
            except (OSError, ValueError, KeyError, TypeError):
                result.setdefault("unreadable", []).append(path.parent.name)
        result.update(trials=trials, template=dict(version=1, input_sha256=fingerprint, method="regional", joints_m={},
                      intent="分区绑定基线，检查肩袖、髋腿和手指", steps=[]))
        return result
    if body.get("action") != "try":
        raise InvalidInput("请选择 list 或 try。")
    plan = _plan(body.get("plan"), fingerprint)
    key = uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        staging = Path(tmp)
        (staging / "work").mkdir()
        (staging / "exports").mkdir()
        (staging / "rig_plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        render_candidate(root, project, staging, runner, plan)
        # Use paths relative to the bundle root so references survive adoption.
        for report, field, target in [(OUTPUTS[1], "out_blend", OUTPUTS[0]), (OUTPUTS[5], "vrm_path", OUTPUTS[-1])]:
            path = history._path(staging, report)
            if not path.is_file():
                raise InvalidInput(f"候选缺少 {report}")
            data = json.loads(path.read_bytes())
            data[field] = target
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        files = {}
        for rel in (*OUTPUTS, "rig_plan.json"):
            file = history._path(staging, rel)
            if not file.is_file() or not file.stat().st_size:
                raise InvalidInput(f"候选缺少 {rel}")
            files[rel] = _sha256_file(file)
        audit = json.loads((staging / OUTPUTS[1]).read_bytes())["audit"]
        summary = {k: audit[k] for k in ("operations", "unweighted", "zero_fixed", "sleeve_non_arm_verts",
                                         "sleeve_hand_or_finger_verts", "distal_finger_dominant_counts")}
        for field in ("waist_chain_deviations", "sleeve_shoulder_transitions", "sleeve_violation_examples"):
            summary[field] = audit.get(field, {})
        record = dict(id=key, revision=project["revision"], inputs=inputs, input_sha256=fingerprint,
                      files=files, intent=plan["intent"], audit=summary)
        checked_project(store, pid, body)
        if _inputs(root, project) != inputs:
            raise InvalidInput("试做期间输入变化，请重新检查。")
        (staging / "manifest.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        staging.rename(base / key)
    return dict(result, trial=_summary(record, fingerprint))


def publish(store, project, body):
    root = store.project_dir(project["id"]).resolve()
    key = body["trial_id"]
    record = _read(root, key)
    inputs = _inputs(root, project)
    if (history._hash(record) != body.get("trial_digest") or inputs != record["inputs"]
            or history._hash(inputs) != record["input_sha256"]):
        raise InvalidInput("绑定候选或输入已变化，请刷新后重新试做。")
    error = _adoption_error(record["audit"])
    if error:
        raise InvalidInput(error)
    if not (root / "exports").exists():
        (root / "exports").mkdir()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        outputs = {}
        for rel in (*OUTPUTS, "rig_plan.json"):
            source = history._path(root, f"{BASE}/{key}/{rel}")
            copy = stage / Path(rel).name
            if not source.is_file():
                raise InvalidInput(f"候选缺少 {rel}")
            shutil.copyfile(source, copy)
            if _sha256_file(copy) != record["files"][rel]:
                raise InvalidInput(f"候选文件变化，请重新试做 {rel}")
            if rel in OUTPUTS:
                outputs[history._path(root, rel)] = copy
        updated = publish_outputs(store, project, stage, outputs, [
            ("work_character_vrm_ready", stage / "character_vrm_ready.blend", "rig_and_springbone"),
            ("export_avatar_preview", stage / "avatar_preview.vrm", "preview_vrm"),
        ], _lock)
    return ProjectResult(updated, dict(project=updated, revision=updated["revision"], trial_id=key))
