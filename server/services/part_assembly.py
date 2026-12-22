# SPDX-License-Identifier: Apache-2.0
"""Prepare a reviewable assembly. Only the existing rework acceptance path publishes it."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from server.blender_runner import BLENDER_SCRIPTS, REPO_ROOT
from server.services import BlenderStepError, InvalidInput, decode_base64_bytes, impact, rework, skirt_weights


def _check(fit, exported):
    def stats(path):
        doc, _ = skirt_weights._glb(path.read_bytes())
        ext = doc["extensions"]
        vrm = ext["VRMC_vrm"]
        sb = ext.get("VRMC_springBone", {})
        roles = {bone["node"]: name for name, bone in vrm["humanoid"]["humanBones"].items()}

        def role(index):
            return roles.get(index, doc["nodes"][index].get("name", "")) if index is not None else ""

        def links(chain):
            refs = []
            for group in chain.get("colliderGroups", []):
                for index in sb["colliderGroups"][group]["colliders"]:
                    collider = sb["colliders"][index]
                    refs.append((role(collider["node"]), sorted(collider["shape"])))
            return sorted(refs)

        return {
            "人形骨骼": sorted(vrm["humanoid"]["humanBones"]),
            "预设表情": sorted(vrm.get("expressions", {}).get("preset", {})),
            "网格": sum("mesh" in n for n in doc["nodes"]),
            "MToon": sum("VRMC_materials_mtoon" in m.get("extensions", {}) for m in doc.get("materials", [])),
            "物理链": sorted((len(s["joints"]), role(s.get("center")), links(s))
                           for s in sb.get("springs", [])),
        }
    before, after = stats(fit), stats(exported)
    changed = [key for key in before if before[key] != after[key]]
    if changed:
        raise InvalidInput("重新导出后不一致，请核对原工程和部件 · " + "、".join(changed))


def _build(work, files, plan, packages, runner):
    node = shutil.which("node")
    if not node:
        raise InvalidInput("生成可编辑副本需要 Node.js 22 或更新版本。仍可保存草稿和下载试装 VRM。")
    fitted = work / "installed.vrm"
    recipe = work / "plan.json"
    recipe.write_text(json.dumps(plan, allow_nan=False), encoding="utf8")
    paths = []
    for i, data in enumerate(packages):
        path = work / f"{i}.accpart"
        path.write_bytes(decode_base64_bytes(data))
        paths.append(path)
    try:
        res = subprocess.run([node, REPO_ROOT / "server/parts.mjs", "fit",
                              files / rework.PREVIEW, recipe, fitted, *paths],
                             capture_output=True, text=True, timeout=120)
        if res.returncode:
            raise InvalidInput("试装失败 · " + res.stderr.strip()[-500:])
        blend, preview = work / "assembled.blend", work / "assembled.vrm"
        res = runner.run(BLENDER_SCRIPTS / "attach_parts.py",
                         list(map(str, (files / impact.READY, files / rework.PREVIEW, fitted, blend, preview))),
                         timeout=600)
    except subprocess.TimeoutExpired as exc:
        raise BlenderStepError("组装超时，原件未修改。") from exc
    if res.returncode or not blend.is_file() or not preview.is_file():
        raise BlenderStepError("Blender 组装失败，原件未修改。", (res.stdout + res.stderr)[-1500:])
    _check(fitted, preview)
    blend.replace(files / impact.READY)
    preview.replace(files / rework.PREVIEW)


def prepare(store, pid, body, runner):
    plan, packages = body.get("plan"), body.get("packages")
    if not isinstance(plan, dict) or not isinstance(packages, list) or not 1 <= len(packages) <= 32:
        raise InvalidInput("请选择 1 到 32 个部件。")
    with impact._locked(store, pid, body) as (root, project):
        base = root / ".rework"
        if base.is_symlink():
            raise InvalidInput("工作区目录不能是链接。")
        base.mkdir(exist_ok=True)
        # Keep incomplete builds invisible to rework list/accept, including on failure.
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            task = rework._create(root, Path(tmp), project, dict(
                stage="expressions", paths=sorted(rework.PAIR), goal="安装独立部件并复核随动",
                preserve="保留身体、表情、材质和现有物理"))
            if task["origin"]["files"][rework.PREVIEW] != plan.get("target"):
                raise InvalidInput("预览已变，请重新打开组装台。")
            directory = Path(tmp) / task["workspace"]
            work = directory / "scratch"
            with tempfile.TemporaryDirectory(dir=work) as build:
                _build(Path(build), directory / "files", plan, packages, runner)
            (work / "assembly.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf8")
            task["assembly"] = True
            rework._save(directory, task)
            _, _, report = rework._inspect(root, project, task, directory)
            if not report["can_accept"]:
                raise InvalidInput("组装副本未通过检查 · " + "、".join(report["problems"]))
            directory.rename(base / task["workspace"])
            return dict(revision=project["revision"], workspace=task["workspace"], token=report["token"],
                        attachment_options=report.get("attachment_options"),
                        viewer=report["viewer"], comparison=report.get("static_comparison", {}).get("url"))
