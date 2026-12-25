# SPDX-License-Identifier: Apache-2.0
"""Local candidate reports and versioned segmentation inputs."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict
from uuid import uuid4

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore, _sha256_file
from server.services import BlenderStepError, InvalidInput, checked_project

FORMATS = {".fbx", ".glb", ".gltf", ".obj"}
CHECKS = Path("work/candidate_checks")
COPY_MODES = {
    "triangulated": "三角面副本",
    "joined": "单对象副本",
    "single": "单对象三角面副本",
}


def candidate_file(pdir: Path, slot: str, asset: dict) -> Path:
    if not isinstance(slot, str) or not slot or Path(slot).name != slot or "\\" in slot or slot in (".", ".."):
        raise InvalidInput("请先选择有效的候选模型。")
    root = pdir / "candidates"
    if asset.get("path"):
        path = pdir / asset["path"]
    else:
        files = [p for p in root.iterdir() if p.stem == slot and p.suffix.lower() in FORMATS]
        if len(files) != 1:
            raise InvalidInput(f"无法唯一定位候选 {slot}，请重新登记模型。")
        path = files[0]
    if (path.resolve().parent != root.resolve() or root.resolve().parent != pdir.resolve()
            or path.suffix.lower() not in FORMATS or not path.is_file()):
        raise InvalidInput(f"候选 {slot} 缺少本地模型，请恢复文件或重新选择。")
    return path


def inspect_candidate(store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner) -> dict:
    if body.get("expected_revision") is None:
        raise InvalidInput("请提供 expected_revision。")
    project = checked_project(store, project_id, body)
    pdir = store.project_dir(project_id)
    slot = str(body.get("slot") or "")
    mode = body.get("copy")
    if mode is not None and (not isinstance(mode, str) or mode not in COPY_MODES):
        raise InvalidInput("未知的拆件副本类型。")
    src = candidate_file(pdir, slot, project["assets"].get(slot, {}))
    digest = _sha256_file(src)
    root = pdir / CHECKS
    root.mkdir(parents=True, exist_ok=True)
    # Publish a whole run together. A failed or stale run never replaces a good copy.
    dest = root / uuid4().hex
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        args = ["--model", str(src), "--out", str(work)]
        if mode:
            args += ["--copy", mode]
        try:
            proc = runner.run(BLENDER_SCRIPTS / "candidate_inspection.py", args, factory_startup=True)
        except OSError as exc:
            raise BlenderStepError(f"无法启动 Blender：{exc}") from exc
        if proc.returncode:
            raise BlenderStepError("Blender 候选检查或副本回读失败。", ((proc.stderr or "") + (proc.stdout or ""))[-1500:])
        report_path = work / "report.json"
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            if mode:
                if not (work / "upload.fbx").stat().st_size:
                    raise ValueError("副本为空")
                if report["copy"]["mode"] != mode or not report["copy"]["winding_verified"]:
                    raise ValueError("未通过面朝向验证")
                report["copy"]["sha256"] = _sha256_file(work / "upload.fbx")
            else:
                if not report["objects"] or not report["polygons"]:
                    raise ValueError("未找到可检查的网格")
                if not all(type(report["normals"][k]) is int and report["normals"][k] >= 0
                           for k in ("corners", "opposed", "grazing", "unknown")):
                    raise ValueError("法线统计不完整")
                for key in ("culling", "components", "oblique", "normals"):
                    if not (work / f"{key}.png").stat().st_size:
                        raise ValueError("空白检查图")
        except (OSError, KeyError, ValueError, TypeError) as exc:
            raise BlenderStepError(f"检查产物不完整：{exc}") from exc
        report.update(slot=slot, source_sha256=digest, revision=project["revision"])
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        checked_project(store, project_id, body)
        if _sha256_file(src) != digest:
            raise InvalidInput("检查期间候选文件发生变化，请重新检查。")
        work.rename(dest)
    summary = {k: v for k, v in report.items() if k != "objects"}
    if mode:
        summary["copy_id"] = dest.name
    return dict(summary, directory=dest.relative_to(pdir).as_posix())


def verified_copy(pdir: Path, copy_id: str, slot: str, digest: str):
    if not re.fullmatch(r"[a-f0-9]{32}", copy_id):
        raise InvalidInput("无效的副本编号。")
    directory = pdir / CHECKS / copy_id
    path = directory / "upload.fbx"
    try:
        report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
        copy = report["copy"]
        if (report["slot"] == slot and report["source_sha256"] == digest
                and copy["mode"] in COPY_MODES and isinstance(copy["excluded"], list)
                and copy["winding_verified"] and path.resolve() == path
                and _sha256_file(path) == copy["sha256"]):
            return path, copy
    except (KeyError, ValueError, TypeError, OSError):
        pass
    raise InvalidInput("上传副本缺失、已改动或不属于当前定稿，请重新制作。")


def segment_input(pdir: Path, project: dict, role: str, provider: str, body: dict):
    slot = project.get("selected", {}).get(role)
    if not slot:
        raise InvalidInput(f"请先在第 2 页选定 {role} 定稿候选模型。")
    asset = project["assets"].get(slot, {})
    src = candidate_file(pdir, slot, asset)
    digest = _sha256_file(src)
    meta = asset.get("source_meta") or {}
    task = str(meta.get("provider_task_id") or "").strip() or None
    origin = meta.get("provider")
    download = meta.get("download_sha256")
    registered = asset.get("sha256")
    requested = body.get("input_mode") or "auto"
    if requested not in ("auto", "upload_file", "task_id"):
        raise InvalidInput("未知的拆件输入来源。")

    if provider == "agent_local":
        reason = "Agent 本地拆件使用当前定稿"
    elif provider not in ("tripo_cn", "tripo_global"):
        reason = "网页拆件使用本地文件"
    elif not task:
        reason = "本地定稿没有关联的云端任务"
    elif origin != provider:
        reason = "来源通道与拆件通道不同"
    elif not download:
        reason = "缺少原任务下载指纹，无法确认云端版本"
    elif registered != digest or download != digest:
        reason = "当前文件与登记或下载版本不同"
    else:
        reason = ""
    copy_id = body.get("copy_id")
    if requested == "task_id" and (reason or copy_id):
        raise InvalidInput(f"不能复用原任务：{reason or '已指定上传副本'}。请使用本地文件。")
    mode = "upload_file" if reason or copy_id or requested == "upload_file" else "task_id"
    if provider == "agent_local":
        mode = "local"
    parent = project["assets"].get(meta.get("source_slot"), {})
    parent_meta = parent.get("source_meta") or {}
    if registered and registered != digest:
        reason = "本地文件在登记后发生变化"
    details = dict(slot=slot, target_provider=provider, local_path=src.relative_to(pdir).as_posix(), local_sha256=digest,
                   registered_sha256=registered, download_sha256=download, provider=origin,
                   provider_task_id=task, source_slot=meta.get("source_slot"),
                   source_sha256=meta.get("source_sha256"), mode=mode,
                   reason=reason or ("已选择本地上传" if mode == "upload_file" else "同通道且下载指纹一致"))
    if meta.get("source_sha256") and parent.get("sha256") == meta["source_sha256"]:
        details["source_task_id"] = parent_meta.get("provider_task_id")
        if digest != meta["source_sha256"] and registered == digest and not task and details["source_task_id"]:
            details["reason"] = "定稿有本地修订，原任务对应修订前版本"
    if copy_id:
        src, copy = verified_copy(pdir, str(copy_id), slot, digest)
        digest = copy["sha256"]
        details.update(copy_id=copy_id, copy_mode=copy["mode"], excluded=len(copy["excluded"]))
    details.update(input_sha256=digest, input=task if mode == "task_id" else src.relative_to(pdir).as_posix())
    if body.get("expected_input") is not None and body["expected_input"] != details:
        raise InvalidInput("拆件输入与预检时不同，请重新预检。")
    return src, details
