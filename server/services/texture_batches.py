# SPDX-License-Identifier: Apache-2.0
"""Stage 4 only. A batch is a set of entire classified pieces, never a new rig group."""
from __future__ import annotations

import json
import tempfile
from contextlib import nullcontext
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS
from server.project_store import _sha256_file
from server.services import SAFE_SLOT_RE, BlenderStepError, InvalidInput, ProjectResult, publish_outputs
from server.services import history

PLAN = "textures/texturePlan.json"


def partition(parts, batches):
    if not isinstance(batches, list) or not 2 <= len(batches) <= len(parts):
        raise InvalidInput("请至少分成两张贴图，或选择恢复整组。")
    names, assigned = [], []
    for batch in batches:
        if not isinstance(batch, dict):
            raise InvalidInput("请检查分图清单。")
        name, picked = batch.get("name"), batch.get("parts")
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 40
                or name.strip() in names or not isinstance(picked, list) or not picked
                or not all(isinstance(p, str) for p in picked)):
            raise InvalidInput("每张图需要独立名称和至少一个零件。")
        assigned.extend(picked)
        names.append(name.strip())
    if sorted(parts) != sorted(assigned) or len(set(assigned)) != len(assigned):
        raise InvalidInput("同组每个零件必须恰好分配一次，不能遗漏、重复或跨组。")


def read(root, assets):
    path = root / PLAN
    if "texturePlan" not in assets:
        return {}
    if (path.is_symlink() or not path.is_file()
            or _sha256_file(path) != assets["texturePlan"].get("sha256")):
        raise InvalidInput("分图方案缺失或已变化，请从第 4 阶段定稿恢复。")
    return json.loads(path.read_bytes())


def key_for(group, digest, parts):
    return "batch" + history._hash([group, digest, sorted(parts)])[:20]


def active(root, assets, groups):
    """Flatten active tasks while keeping the semantic groups intact."""
    rows = {}
    for group, plan in read(root, assets).items():
        if not SAFE_SLOT_RE.fullmatch(group):
            raise InvalidInput("无效的分图来源组。")
        model = root / "parts" / f"group_{group}.glb"
        batches = plan["batches"]
        try:
            partition(groups.get(group, {}).get("parts", []), batches)
            if model.is_symlink() or not model.is_file() or _sha256_file(model) != plan["source"]:
                raise InvalidInput("阶段 3 模型已变化")
            for batch in batches:
                key = batch["group"]
                path = root / "textures" / f"{key}.glb"
                if (key != key_for(group, plan["source"], batch["parts"]) or key in groups
                        or (root / "parts" / f"group_{key}.glb").exists()
                        or not path.is_file() or path.is_symlink() or _sha256_file(path) != batch["sha256"]):
                    raise InvalidInput("分图模型缺失或已变化")
        except InvalidInput as exc:
            rows[group] = dict(parent=group, problem=f"{group} · {exc}，请重新分图或恢复整组。")
            continue
        for batch in batches:
            rows[batch["group"]] = dict(batch, parent=group)
    return rows


def apply(store, pid, body, runner):
    from server.services import impact
    with impact._locked(store, pid, body) as (root, project):
        group, batches = body.get("group"), body.get("batches")
        plans = read(root, project["assets"])
        groups = project.get("groups", {}).get("texture_groups", {})
        if not isinstance(group, str) or not SAFE_SLOT_RE.fullmatch(group):
            raise InvalidInput("请选择已导出的纹理组。")
        with tempfile.TemporaryDirectory(dir=root) as folder:
            stage = Path(folder)
            outputs = {}
            if batches == [] and group in plans:
                del plans[group]
            else:
                parts = groups.get(group, {}).get("parts", [])
                partition(parts, batches)
                model = history._path(root, f"parts/group_{group}.glb")
                classified = history._path(root, "work/parts_classified.blend")
                if not model.is_file() or not classified.is_file():
                    raise InvalidInput("请在第 3 页导出分件和分类场景。")
                digest = _sha256_file(model)
                records = []
                for batch in batches:
                    key = key_for(group, digest, batch["parts"])
                    if key in groups or (root / "parts" / f"group_{key}.glb").exists():
                        raise InvalidInput("分图编号与已有纹理组冲突。")
                    records.append(dict(group=key, name=batch["name"].strip(), parts=sorted(batch["parts"])))
                spec = dict(group=group, parts=parts, model=str(model), classified=str(classified), batches=records)
                (stage / "input.json").write_text(json.dumps(spec))
                proc = runner.run(BLENDER_SCRIPTS / "texture_batches.py", [folder], factory_startup=True)
                if proc.returncode or not (stage / "result.json").exists():
                    raise BlenderStepError("分图导出失败，请核对第 3 页分类场景和分组模型。",
                                           (proc.stdout + proc.stderr)[-1200:])
                counts = json.loads((stage / "result.json").read_bytes())
                if _sha256_file(model) != digest:
                    raise InvalidInput("导出时原组已变化，请重新分图。")
                for record in records:
                    key = record["group"]
                    src = stage / f"{key}.glb"
                    record.update(polygons=counts[key], sha256=_sha256_file(src))
                    outputs[history._path(root, f"textures/{key}.glb")] = src
                plans[group] = dict(source=digest, batches=records)
            path = stage / "plan.json"
            path.write_bytes(history._encode(plans))
            history._path(root, PLAN)
            updated = publish_outputs(store, project, stage, outputs,
                                      [("texturePlan", path, "texture_batches")], nullcontext())
    return ProjectResult(updated, dict(revision=updated["revision"], batches=plans.get(group, {}).get("batches", [])))
