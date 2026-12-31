# SPDX-License-Identifier: Apache-2.0
"""Stage-scoped, content-addressed checkpoints for the local production files."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import ExitStack
from pathlib import Path

from server.services.static_compare import comparison
from server.project_store import _now_iso, _sha256_file
from server.services import InvalidInput, checked_project
from server.project_access import project_access


# Fixed working paths are distinct from registered copies. Preserve both, including
# an artist's unregistered edits. Never recursively collect work/ or personal backups.
WORK = {
    "refs": "expression_art.json expression_drafts.json ref_review.json work_ref_review.json ref_prompts.json character_profile.json view_prefs.json",
    "candidates": "",
    "groups": "parts_classified.blend work_parts_classified_blend.blend",
    "proportion": ("character.blend work_character_blend.blend character_assembly_base.blend "
                   "assembly_params.json material_styles.json proportion_state.json preview_body.glb preview_head.glb"),
    "rig": ("rig_input_hairless.glb rig_input_meta.json rig_input_hairless_4view.png rig_tripo_vrm.fbx "
            "rig_diagnostics.json rig_corrections.json character_rigged.blend rig_weight_report.json "
            "rig_pose_qa_4panel.png character_vrm_ready.blend work_character_vrm_ready.blend "
            "character_vrm_pre_expressions.blend springs.json vrm_preview_check.json "
            "springbone_chains_4view.png expressions_13_grid.png"),
    "vrm": "release_meta.json",
}
STAGES = (*WORK, "expressions")
DIRECTORIES = {"images": "refs", "candidates": "candidates", "parts": "groups", "textures": "proportion"}
OUTPUTS = {
    "rig": "avatar_preview.vrm export_avatar_preview.vrm",
    "vrm": ("avatar.vrm avatar.blend thumbnail.png release_check.json release_manifest.json bundle.zip "
            "export_avatar_vrm.vrm export_avatar_blend.blend export_thumbnail.png export_release_bundle.zip"),
}
FIELDS = {"groups": "groups", "candidates": "selected"}
DIGEST = re.compile("[a-f0-9]{64}")


def _scope(stage):
    # Expressions are built in the stage 5 files, including the pre-expression baseline.
    return "rig" if stage == "expressions" else stage


def _belongs(scope, rel, registered=False):
    if scope == "refs" and rel.startswith("work/expression_art/"):
        return bool(re.fullmatch(r"work/expression_art/(blink|happy|angry|sad|surprised|relaxed)(_draft)?\.png", rel))
    if scope == "proportion" and rel.startswith(("textures/refs/", "textures/guides/")):
        return bool(re.fullmatch(r"textures/(refs/ref|guides/guide)_[\w.-]+_(front|back)\.(png|jpe?g|webp)", rel))
    folder, _, name = rel.partition("/")
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return False
    if folder == "work":
        return name in WORK[scope].split() or (
            scope == "rig" and bool(re.fullmatch(r"rig_(skeleton_4view|(?:left|right)_(?:hand|foot))(_corrected)?\.png", name)))
    if folder == "exports":
        return name in OUTPUTS.get(scope, "").split()
    if DIRECTORIES.get(folder) != scope:
        return False
    if registered:
        return True
    if folder == "images":
        return bool(re.fullmatch(r"(concept_three_view|three_view|(head|body)_(front|back|left|right))\.(png|jpe?g|webp)", name))
    if folder == "parts":
        return name == "groups.json" or (name.startswith(("parts_", "group_", "part_group_")) and name.endswith(".glb"))
    if folder == "candidates":
        return name.startswith("candidate_") and name.lower().endswith((".glb", ".gltf", ".fbx", ".obj", ".png", ".jpg", ".jpeg", ".webp"))
    if re.fullmatch(r"batch[0-9a-f]{20}\.glb", name):
        return True
    return name.startswith(("uv_", "texture_")) and name.endswith((".glb", ".gltf"))


def _path(root, rel):
    path = root / rel
    if path.resolve() != path or path.is_symlink() or (path.exists() and not path.is_file()):
        raise InvalidInput(f"请检查文件路径，无法保存或恢复 {rel}。")
    return path


def _state(root, project, scope):
    assets = {slot: asset for slot, asset in project["assets"].items()
              if _belongs(scope, asset["path"], registered=True)}
    paths = {asset["path"] for asset in assets.values()}
    folders = ["work", "exports", *(d for d, owner in DIRECTORIES.items() if owner == scope)]
    if scope == "proportion":
        folders.extend(("textures/refs", "textures/guides"))
    if scope == "refs":
        folders.append("work/expression_art")
    for folder in folders:
        directory = root / folder
        if directory.is_symlink():
            raise InvalidInput(f"无法对链接目录 {folder} 执行定稿操作。")
        if directory.exists():
            paths.update(p.relative_to(root).as_posix() for p in directory.iterdir()
                         if _belongs(scope, folder + "/" + p.name))
    files = {}
    for rel in sorted(paths):
        path = _path(root, rel)
        if path.exists():
            stat = path.stat()
            files[rel] = dict(sha256=_sha256_file(path), bytes=stat.st_size, mtime_ns=str(stat.st_mtime_ns))
    field = FIELDS.get(scope)
    return dict(files=files, assets=assets, config=project.get(field) if field else None)


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _hash(value):
    return hashlib.sha256(_encode(value)).hexdigest()


def _read(path):
    record = json.loads(path.read_bytes())
    if _hash(record) != path.stem:
        raise InvalidInput("定稿清单校验失败，未覆盖当前文件。")
    return record


def _records(root, stage, current):
    directory = root / ".history/snapshots"
    entries, matching = [], []
    for path in directory.glob("*.json"):
        record = _read(_path(root, ".history/snapshots/" + path.name))
        entries.append(dict(record["summary"], id=path.stem))
        if record["summary"]["stage"] == stage and not any(_diff(current, record["state"]).values()):
            matching.append(path.stem)
    return sorted(entries, key=lambda r: r["sequence"], reverse=True), matching


def _object(root, digest):
    if not DIGEST.fullmatch(digest):
        raise InvalidInput("历史文件摘要无效。")
    return _path(root, ".history/objects/" + digest)


def _check(path, digest):
    if not path.is_file() or _sha256_file(path) != digest:
        raise InvalidInput(f"文件缺失或内容已改变（{path.name}），操作已停止。")


def _archive(store, root, project, stage, state, records, note, *, before=None):
    history = root / ".history"
    for folder in ("objects", "snapshots"):
        (history / folder).mkdir(parents=True, exist_ok=True)
    added = 0
    checked = set()
    with tempfile.TemporaryDirectory(dir=history) as tmp:
        for rel, meta in state["files"].items():
            digest = meta["sha256"]
            if digest in checked:
                continue
            dest = _object(root, digest)
            if dest.exists():
                _check(dest, digest)
            else:
                # No links to mutable workspace files, even on the same volume.
                pending = Path(tmp) / digest
                shutil.copyfile(_path(root, rel), pending)
                _check(pending, digest)
                pending.replace(dest)
                added += meta["bytes"]
            checked.add(digest)
        sequence = 1 + max((r["sequence"] for r in records), default=0)
        version = None if before else 1 + sum(r["stage"] == stage and not r["before"] for r in records)
        summary = dict(stage=stage, sequence=sequence, version=version, before=before, note=note,
                       created_at=_now_iso(), revision=project["revision"], count=len(state["files"]),
                       bytes=sum(m["bytes"] for m in state["files"].values()), added_bytes=added)
        record = dict(summary=summary, state=state)
        digest = _hash(record)
        pending = Path(tmp) / "snapshot"
        pending.write_bytes(_encode(record))
        if _state(root, project, _scope(stage)) != state:
            raise InvalidInput("保存期间文件有变化，请重新检查。")
        store._assert_revision(store.get_project(project["id"]), project["revision"])
        pending.replace(history / "snapshots" / (digest + ".json"))
    return dict(summary, id=digest)


def _diff(current, target):
    changes = []
    for path in sorted(current["files"].keys() | target["files"].keys()):
        old, new = current["files"].get(path), target["files"].get(path)
        if not old or not new or old["sha256"] != new["sha256"]:
            changes.append(dict(path=path, action="add" if not old else "remove" if not new else "replace",
                                old_bytes=old and old["bytes"], new_bytes=new and new["bytes"]))
    return dict(changes=changes, config_changed=current["config"] != target["config"],
                assets_changed=current["assets"] != target["assets"])


def _apply(store, project, root, scope, current, target, changes, staging, *, sources=None, verify=None):
    # Stage independent, verified copies before moving any current file.
    prepared = {}
    for i, change in enumerate(changes):
        rel = change["path"]
        if change["action"] == "remove":
            continue
        meta = target["files"][rel]
        staged = staging / str(i)
        source = sources[rel] if sources is not None else _object(root, meta["sha256"])
        shutil.copyfile(source, staged)
        _check(staged, meta["sha256"])
        # Studio selects the most recently modified VRM. Show newly restored
        # previews even if a newer release remains safely in exports/.
        if rel not in ("exports/avatar_preview.vrm", "exports/avatar.vrm"):
            os.utime(staged, ns=(staged.stat().st_atime_ns, int(meta["mtime_ns"])))
        prepared[rel] = staged

    project_id = project["id"]
    store._assert_revision(store.get_project(project_id), project["revision"])
    if _state(root, project, scope) != current:
        raise InvalidInput("工作文件已变化，请重新对比。")
    updated = dict(project, revision=project["revision"] + 1, updated_at=_now_iso())
    assets = {k: v for k, v in project["assets"].items() if k not in current["assets"]}
    assets.update(target["assets"])
    updated["assets"] = assets
    if scope in FIELDS:
        updated[FIELDS[scope]] = target["config"]
    with ExitStack() as rollback:
        if verify is not None:
            verify(rollback)
        for i, change in enumerate(changes):
            rel = change["path"]
            dest = _path(root, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                previous = staging / f"previous-{i}"
                dest.replace(previous)
                rollback.callback(previous.replace, dest)
            else:
                rollback.callback(dest.unlink, missing_ok=True)
            if rel in prepared:
                prepared[rel].replace(dest)
        store._assert_revision(store.get_project(project_id), project["revision"])
        store._atomic_write(project_id, updated)
        rollback.pop_all()
    return updated["revision"]


def checked_root(store, project_id):
    root = store.project_dir(project_id)
    for name in ("", "objects", "snapshots", "operations"):
        if root.is_symlink() or (root / ".history" / name).is_symlink():
            raise InvalidInput("历史目录不能是符号链接。")
    return root


def protect(store, project, stage, operation, label):
    """Caller holds the exclusive project lock. Reuse only verified snapshots."""
    root = checked_root(store, project["id"])
    current = _state(root, project, _scope(stage))
    records, matching = _records(root, stage, current)
    if matching:
        for digest in {f["sha256"] for f in current["files"].values()}:
            _check(_object(root, digest), digest)
        return next(r for r in records if r["id"] in matching)
    return _archive(store, root, project, stage, current, records,
                    label + "前自动保护", before="operation:" + operation)


def _run(store, project_id, body):
    from server.services.approvals import close_stage
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("请提供当前项目的 expected_revision。")
    project = checked_project(store, project_id, body)
    root = checked_root(store, project_id)
    action, stage = body.get("action"), body.get("stage")
    if stage not in STAGES:
        raise InvalidInput("请选择有效的制作阶段。")
    scope = _scope(stage)
    current = _state(root, project, scope)
    records, matching = _records(root, stage, current)
    result = dict(revision=project["revision"], records=records, matching=matching, files=sorted(current["files"]),
                  bytes=sum(f["bytes"] for f in current["files"].values()))
    if action == "list":
        return result
    if action == "save":
        note = body.get("note", "")
        if not isinstance(note, str) or len(note) > 240:
            raise InvalidInput("定稿说明最长 240 字。")
        if not current["files"] and not any((current["config"] or {}).values()):
            raise InvalidInput("本阶段还没有可定稿的文件或配置。")
        saved = _archive(store, root, project, stage, current, records, note.strip())
        close_stage(root, stage, "阶段已定稿")
        return dict(result, saved=saved, records=[saved, *records], matching=[saved["id"], *matching])

    key = body.get("snapshot")
    item = next((r for r in records if r["id"] == key and r["stage"] == stage), None)
    if action not in ("compare", "restore") or not item:
        raise InvalidInput("请指定该阶段的历史版本。")
    target = _read(_path(root, ".history/snapshots/" + key + ".json"))["state"]
    registered = {asset["path"] for asset in target["assets"].values()}
    for rel in target["files"].keys() | registered:
        if not _belongs(scope, rel, rel in registered):
            raise InvalidInput("定稿路径与阶段不符。")
        _path(root, rel)
    for digest in {m["sha256"] for m in target["files"].values()}:
        _check(_object(root, digest), digest)
    diff = _diff(current, target)
    token = _hash([project_id, project["revision"], key, current])
    if action == "compare":
        return dict(result, **diff, token=token, files=sorted(target["files"]), bytes=item["bytes"],
                    static_comparison=comparison(project, stage, target["files"], current["files"], snapshot=key))
    if token != body.get("token"):
        raise InvalidInput("预览后文件已变化或未预览，请重新对比后恢复。")
    if not any(diff.values()):
        raise InvalidInput("该版本与当前工作一致，无需恢复。")

    before = _archive(store, root, project, stage, current, records, "恢复前自动保存", before=key)
    with tempfile.TemporaryDirectory(dir=root / ".history") as tmp:
        revision = _apply(store, project, root, scope, current, target, diff["changes"], Path(tmp))
    close_stage(root, None, "已恢复历史版本")
    return dict(revision=revision, restored=key, backup=before)


def execute(store, project_id, body):
    try:
        with project_access(store, project_id, exclusive=True):
            return _run(store, project_id, body)
    except InvalidInput:
        raise
    except BlockingIOError as exc:
        raise InvalidInput("项目正在读写，请稍后再试。") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise InvalidInput(f"版本操作失败，未完成恢复。{exc}") from exc
