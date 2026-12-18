# SPDX-License-Identifier: Apache-2.0
"""On-demand Stage 4 reference inspection. No project files or provider jobs are created."""
from __future__ import annotations

import base64
import json
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS
from server.project_store import _sha256_file
from server.services import SAFE_SLOT_RE, BlenderStepError, InvalidInput, checked_project
from server.services.materials_and_assembly import inspect_texture_groups


def _sources(root, project, group, uv_source):
    groups = project.get("groups") or {}
    rows, _, _ = inspect_texture_groups(root, project.get("assets") or {}, groups)
    row = rows.get(group)
    if not row or not row["group_glb"]["exists"]:
        raise InvalidInput("请先在阶段 3 导出该纹理组的 GLB。")
    paths = {"model": row["group_glb"]["path"], "classified": "work/parts_classified.blend"}
    if uv_source in ("uv", "texture"):
        paths[uv_source] = row[uv_source + "_glb"]["path"]
    for side in ("front", "back"):
        paths["reference_" + side] = row[f"ref_{side}_path"]
        paths["guide_" + side] = row[f"guide_{side}"]
    files = {}
    for name, rel in paths.items():
        if not rel or not (root / rel).is_file():
            continue
        path = (root / rel).resolve()
        if root.resolve() not in path.parents:
            raise InvalidInput("检查文件必须位于当前项目内。")
        files[name] = dict(path=rel, sha256=_sha256_file(path), mtime_ns=str(path.stat().st_mtime_ns))
    return files, row.get("parent", group), row.get("parts")


def inspect_texture(store, project_id, body, runner):
    group = body.get("group")
    if not isinstance(group, str) or not SAFE_SLOT_RE.fullmatch(group):
        raise InvalidInput("请选择要检查的纹理组。")
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("请提供当前 expected_revision。")
    project = checked_project(store, project_id, body)
    root = store.project_dir(project_id).resolve()
    uv_source = body.get("uv_source")
    if uv_source not in (None, "model", "uv", "texture"):
        raise InvalidInput("请选择分组模型、UV 或贴图结果。")
    files, parent, subset = _sources(root, project, group, uv_source)
    parts = subset or ((project.get("groups") or {}).get("texture_groups", {}).get(group) or {}).get("parts", [])
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        inputs = {key: str(root / entry["path"]) for key, entry in files.items()}
        inputs.update(group=parent, parts=parts, subset=bool(subset), uv_source=uv_source)
        (temp / "input.json").write_text(json.dumps(inputs), encoding="utf-8")
        try:
            proc = runner.run(BLENDER_SCRIPTS / "texture_check.py", [folder], factory_startup=True, timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise BlenderStepError("检查超时，请检查模型复杂度。") from exc
        if proc.returncode != 0 or not (temp / "report.json").is_file():
            raise BlenderStepError("参考图检查失败，请核对分组模型及图片能否打开。",
                                   (proc.stdout + proc.stderr)[-1500:])
        report = json.loads((temp / "report.json").read_text(encoding="utf-8"))
        current = checked_project(store, project_id, body)
        if (files, parent, subset) != _sources(root, current, group, uv_source):
            raise InvalidInput("检查期间模型或图片已更新，请重新检查。")
        if report.get("uv", {}).get("atlas"):
            for key in ("atlas", "atlas-ids"):
                report["uv"][key] = base64.b64encode((temp / f"{key}.png").read_bytes()).decode("ascii")
        for side, view in report["views"].items():
            for kind, label in (("guide", "引导图"), ("reference", "参考图")):
                source = files.get(kind + "_" + side)
                if source and int(source["mtime_ns"]) < int(files["model"]["mtime_ns"]):
                    view["warnings"].append(f"{label}早于分组模型，请核对是否仍然匹配。")
            view["images"] = {
                kind: base64.b64encode((temp / f"{side}-{kind}.png").read_bytes()).decode("ascii")
                for kind in view["images"]
            }
    views = []
    if "reference_front" not in files:
        report["warnings"].append("缺少正面参考图，暂不能提交贴图。")
    else:
        views.append("front")
        if parent != "head":
            if "reference_back" in files:
                views.append("back")
            else:
                report["warnings"].append("未提供背面参考图，贴图只会使用正面。")
    report.update(project_id=project_id, revision=project["revision"], group=group, parent=parent,
                  sources=files, texture_views=views)
    return report
