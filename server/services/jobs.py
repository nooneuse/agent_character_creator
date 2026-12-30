# SPDX-License-Identifier: Apache-2.0
"""Confirmed provider submissions, remote task queries and project artifacts."""

from __future__ import annotations

import json
import tempfile
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple, Union
from urllib.parse import urlparse

from server.project_store import ProjectStore, RevisionConflictError, _sha256_file
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.services import (
    SAFE_SLOT_RE, UV_POLYGON_WARNING, InvalidInput, MissingAsset, ProjectResult, checked_project, read_project,
)
from server.services.candidates import next_candidate_slot
from server.services.materials_and_assembly import inspect_texture_groups
from server.services.pricing import lookup_enabled
from server.settings_store import SettingsStore


class RemoteTask(NamedTuple):
    response: Dict[str, Any]
    status: str
    output: Any


class ProviderJobs:
    """Dependencies for one project store. The CLI uses the clients' own settings defaults."""

    def __init__(
        self, store: ProjectStore, settings: Optional[SettingsStore] = None,
        *, tokenhub=TokenHubClient, tripo=TripoV3Client,
    ):
        self.store = store
        self.settings = settings
        self.tokenhub = tokenhub
        self.tripo = tripo

    def client(self, provider: str):
        kwargs = {}
        if self.settings is not None:
            kwargs["api_key"] = self.settings.resolve_provider_key(provider)
            kwargs["base_url"] = self.settings.resolve_provider_base_url(provider) or None
        if provider == "tokenhub":
            return self.tokenhub(**kwargs)
        if provider in ("tripo_cn", "tripo_global"):
            return self.tripo(region="global" if provider == "tripo_global" else "cn", **kwargs)
        if self.settings is not None:
            raise ValueError(f"Unsupported provider for sync: {provider!r}")
        raise ValueError(f"Unknown provider: {provider}")

    def preview(self, project: Dict[str, Any], provider: str, info: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "dry_run": True, "confirmed": False, "project_id": project["id"],
            "revision": project["revision"], "provider": provider,
            "agent_price_lookup": lookup_enabled(self.settings),
            "provider_configured": bool(info.get("configured")),
        }

    def submit_task(self, provider: str, stage: str, model: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch one confirmed request using the caller's resolved parameters."""
        client = self.client(provider)
        if provider == "tokenhub":
            if stage in ("candidates", "generation"):
                return client.submit_generation(model=model, **params)
            if stage in ("retopology", "texture", "format", "rig_check", "rig"):
                return getattr(client, f"submit_{stage}")(**params)
            raise ValueError(f"Unsupported TokenHub stage: {stage}")
        if stage in ("candidates", "generation"):
            return client.submit_multiview(**params)
        if stage in ("segment", "uv", "texture", "rig_check", "rig"):
            return getattr(client, f"submit_{stage}")(**params)
        raise ValueError(f"Unsupported Tripo v3 stage: {stage}")

    def submit_confirmed(
        self, project: Dict[str, Any], stage: str, provider: str, model: str,
        params: Dict[str, Any], send: Callable[[], Dict[str, Any]], *, missing_id: str,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Send once and immediately record the accepted task at its input revision."""
        response = send()
        task_id = response.get("id") if provider == "tokenhub" else None
        task_id = task_id or (response.get("data") or {}).get("task_id") or response.get("task_id")
        if not task_id:
            raise RuntimeError(missing_id.format(response=response))
        job = self.store.record_job_submitted(
            project["id"], stage, provider, model, str(task_id), project["revision"], params,
            expected_revision=project["revision"],
        )
        return job, response

    def query_job(self, job: Dict[str, Any]) -> RemoteTask:
        provider = job["provider"]
        client = self.client(provider)
        if provider == "tokenhub":
            resp = client.query_task(job["model"], job["provider_task_id"])
            status = resp.get("status") or (resp.get("data") or {}).get("status") or "unknown"
            output = resp.get("output") or (resp.get("data") or {}).get("output") or {}
        else:
            resp = client.query_task(job["provider_task_id"])
            data = resp.get("data") or {}
            status = data.get("status") or resp.get("status") or "unknown"
            output = data.get("output") or {}
        return RemoteTask(resp, str(status), output)

    @contextmanager
    def downloaded_file(
        self, url: str, suffix: Union[str, Callable[[Path, str], str]], *,
        directory: Optional[Path] = None, stem: str = "output",
    ) -> Iterator[Path]:
        """Stage a download, resolve its extension and clean up after registration."""
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            raw = Path(tmp) / "output.bin"
            self.tripo.download_file(url, raw)
            extension = suffix(raw, url) if callable(suffix) else suffix
            typed = raw.with_name(f"{stem}{extension}")
            raw.rename(typed)
            yield typed


def detect_model_suffix(downloaded: Path, remote_url: str, params: Dict[str, Any]) -> str:
    with downloaded.open("rb") as data:
        head = data.read(24)
    if head.startswith(b"Kaydara FBX Binary"):
        return ".fbx"
    if head.startswith(b"glTF"):
        return ".glb"
    url_ext = Path(urlparse(remote_url).path).suffix.lower()
    if url_ext in (".fbx", ".glb", ".gltf", ".obj"):
        return url_ext
    return ".fbx" if params.get("quad") else ".glb"


def extract_first_url(output: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
    for k in keys:
        val = output.get(k)
        if isinstance(val, str) and val.startswith("http"):
            return val
        if isinstance(val, dict):
            u = val.get("url")
            if isinstance(u, str) and u.startswith("http"):
                return u
    return None


def extract_image_urls(mode: str, target_slot: str, output: Dict[str, Any]) -> Dict[str, str]:
    """Extract slot -> remote URL mapping from Tripo v3 single-image or multiview outputs."""
    if mode == "image_to_multiview" or any(
        isinstance(output.get(k), dict) for k in ("generate_multiview_image", "multiview_image", "multiview")
    ):
        mv = (
            output.get("generate_multiview_image")
            or output.get("multiview_image")
            or output.get("multiview")
            or output
        )
        prefix = "body" if str(target_slot).startswith("body") else "head"
        view_candidates = {
            "front": ("front_view_url", "front_url", "front"),
            "left": ("left_view_url", "left_url", "left"),
            "back": ("back_view_url", "back_url", "back"),
            "right": ("right_view_url", "right_url", "right"),
        }
        urls: Dict[str, str] = {}
        if isinstance(mv, dict):
            for view_name, keys in view_candidates.items():
                url = extract_first_url(mv, keys)
                if url:
                    urls[f"{prefix}_{view_name}"] = url
        if urls:
            return urls

    keys = ("generated_image_url", "image_url", "generated_image", "url", "image", "output_url")
    url = extract_first_url(output, keys)
    return {target_slot: url} if url else {}



def detect_image_suffix(downloaded: Path, remote_url: str) -> str:
    with downloaded.open("rb") as data:
        head = data.read(16)
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    ext = Path(urlparse(remote_url).path).suffix.lower()
    return ext if ext in (".png", ".jpg", ".jpeg", ".webp") else ".png"


def submit_job(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(jobs.store, project_id, body)

    stage = str(body.get("stage") or "candidates").strip()
    provider = str(body.get("provider") or proj.get("default_provider") or "tokenhub").strip()
    model = str(body.get("model") or ("tripo3d-v3.1-fast" if provider == "tokenhub" else "v3.1-20260211")).strip()
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    confirmed = body.get("confirmed") is True

    pstatus = jobs.settings.inspect_providers()
    if provider not in pstatus or "3d" not in pstatus[provider]["capabilities"]:
        raise InvalidInput(f"Unsupported 3D job provider: {provider!r}")
    prov_info = pstatus[provider]
    cli_cmd = (
        f"python3 -m server.cli job-submit --id {project_id} --stage {stage} "
        f"--provider {provider} --model {model} --params-json '{json.dumps(params, ensure_ascii=False)}' --confirmed"
    )
    if not confirmed:
        return {
            **jobs.preview(proj, provider, prov_info),
            "input_revision": proj["revision"],
            "stage": stage,
            "model": model,
            "params": params,
            "cli_command": cli_cmd,
        }

    from server.services.approvals import check_job
    check_job(jobs.store.project_dir(project_id), stage, provider, model, params)
    if provider in ("manual_web", "tripo_web_cn", "tripo_web_global"):
        raise InvalidInput(f"{provider} 模式（网页端 / 手动工作流）不通过 API 提交，请在生成后拖入批量导入区。")
    if not prov_info["configured"]:
        raise InvalidInput(f"Provider {provider!r} 缺少凭据，请配置环境变量 {prov_info['env_var']} 后再真实提交。")

    try:
        request_params = params
        if provider != "tokenhub" and stage in ("candidates", "generation"):
            request_params = {**params, "model": model}
        job, _ = jobs.submit_confirmed(
            proj, stage, provider, model, params, partial(jobs.submit_task, provider, stage, model, request_params),
            missing_id="Provider response missing task id",
        )
        updated = jobs.store.get_project(project_id)
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {"dry_run": False, "confirmed": True, "job": job, "revision": updated["revision"]}


def run_texture_api(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(jobs.store, project_id, body)

    provider = str(body.get("provider") or "tripo_cn").strip()
    if provider not in ("tripo_cn", "tripo_global"):
        raise InvalidInput(f"云端 UV/重绘仅支持 tripo_cn 或 tripo_global，收到: {provider!r}")
    group = str(body.get("group") or "head").strip()
    if not SAFE_SLOT_RE.match(group):
        raise InvalidInput(f"Invalid group name: {group!r}")
    stage = str(body.get("stage") or "uv").strip().lower()
    if stage not in ("uv", "texture"):
        raise InvalidInput("stage 必须为 uv 或 texture")
    reuse_uv = bool(body.get("reuse_uv", True))
    texture_quality = str(body.get("texture_quality") or "detailed").strip()
    confirmed = body.get("confirmed") is True

    pdir = jobs.store.project_dir(project_id)
    assets = proj.get("assets") or {}
    groups = proj.get("groups") or {}
    rows, _, _ = inspect_texture_groups(pdir, assets, groups)
    g_row = rows.get(group)
    if g_row and g_row.get("problem"):
        raise InvalidInput(g_row["problem"])
    if not g_row or not g_row["group_glb"]["exists"]:
        raise InvalidInput(f"找不到 parts/group_{group}.glb，请先在第 3 页导出该分组 GLB。")

    polys = int(g_row.get("polygons") or 0)
    uv_warning = ""
    measured = g_row.get("measured_triangles")
    if stage == "uv":
        if measured is None:
            uv_warning = "未能读取任务文件的三角面数，请在提交前核对 Smart UV 上限。"
        elif measured > UV_POLYGON_WARNING:
            uv_warning = f"当前文件 {measured:,} 面，超过 Smart UV 上限 {UV_POLYGON_WARNING:,}，请先减面或拆组。"
            if confirmed:
                raise InvalidInput(uv_warning)
    uv_task_id = g_row["uv_glb"]["provider_task_id"]
    uv_provider = g_row["uv_glb"]["provider"]
    can_reuse_task = bool(reuse_uv and uv_task_id and uv_provider == provider)
    uv_file_rel = g_row["uv_glb"]["path"] if g_row["uv_glb"]["exists"] else None
    group_file_rel = g_row["group_glb"]["path"]
    ref_f_rel = g_row["ref_front_path"]
    ref_b_rel = None if g_row.get("parent", group) == "head" else g_row["ref_back_path"]

    if stage == "texture" and body.get("require_uv") is True and not uv_file_rel:
        raise InvalidInput(f"{group} 组缺少已登记的 UV GLB，请先展开或导入 UV 后再提交贴图。")

    if stage == "texture" and not ref_f_rel:
        raise InvalidInput(f"{group} 组缺少正面参考图 (textures/refs/ref_{group}_front.*)，请先上传或由 Agent 生成零串色参考图。")

    prov_info = jobs.settings.inspect_providers().get(provider, {})
    target_slot = f"uv_{group}_01" if stage == "uv" else f"texture_{group}_01"
    resolved_input = (
        group_file_rel
        if stage == "uv"
        else (f"task_id:{uv_task_id}" if can_reuse_task else (uv_file_rel or group_file_rel))
    )

    if not confirmed:
        warnings: List[str] = []
        if uv_warning:
            warnings.append(uv_warning)
        if stage == "texture" and g_row.get("parent", group) != "head" and not ref_b_rel:
            warnings.append("未检测到背面参考图，将仅用正面参考图进行重绘")
        return {
            **jobs.preview(proj, provider, prov_info),
            "group": group,
            "stage": stage,
            "target_slot": target_slot,
            "polygons": polys,
            "uv_over_limit": stage == "uv" and measured is not None and measured > UV_POLYGON_WARNING,
            "resolved_input": resolved_input,
            "ref_front": ref_f_rel,
            "ref_back": ref_b_rel,
            "warnings": warnings,
            "estimated_tasks": 1,
        }

    if not prov_info.get("configured"):
        raise InvalidInput(f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥后再正式提交。")

    try:
        v3 = jobs.client(provider)
        if stage == "uv":
            tok = v3.upload_file(pdir / group_file_rel)
            send = partial(v3.submit_uv, input=tok, bake=True)
            model_used = "default"
            params_summary: Dict[str, Any] = {
                "group": group,
                "target_slot": target_slot,
                "source_path": group_file_rel,
                "bake": True,
            }
        else:
            if can_reuse_task:
                mesh_input: Any = uv_task_id
            else:
                src_rel = uv_file_rel or group_file_rel
                mesh_input = v3.upload_file(pdir / src_rel)
            tok_f = v3.upload_file(pdir / ref_f_rel)
            if g_row.get("parent", group) == "head" or not ref_b_rel:
                tex_prompt: Any = {"image": tok_f}
            else:
                tok_b = v3.upload_file(pdir / ref_b_rel)
                tex_prompt = {"images": [{"front": tok_f}, {"back": tok_b}]}
            model_used = "v3.5-20260815"
            send = partial(
                v3.submit_texture,
                input=mesh_input,
                model=model_used,
                texture_prompt=tex_prompt,
                texture_quality=texture_quality,
                pbr=True,
                texture_alignment="original_image",
            )
            params_summary = {
                "group": group,
                "target_slot": target_slot,
                "resolved_input": resolved_input,
                "texture_quality": texture_quality,
                "ref_front": ref_f_rel,
                "ref_back": ref_b_rel,
            }

        job, _ = jobs.submit_confirmed(
            proj, stage, provider, model_used, params_summary, send,
            missing_id=f"Tripo v3 {stage} response missing task_id: {{response}}",
        )
        updated = jobs.store.get_project(project_id)
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {
        "dry_run": False,
        "confirmed": True,
        "job": job,
        "target_slot": target_slot,
        "revision": updated["revision"],
    }


def run_rig_api(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(jobs.store, project_id, body)

    provider = str(body.get("provider") or "tripo_cn").strip()
    if provider not in ("tripo_cn", "tripo_global"):
        raise InvalidInput(f"Tripo 绑骨 API 仅支持 tripo_cn 或 tripo_global，收到: {provider!r}")
    model = str(body.get("model") or "v3.0-20260909").strip() or "v3.0-20260909"
    confirmed = body.get("confirmed") is True

    pdir = jobs.store.project_dir(project_id)
    rig_glb = pdir / "work" / "rig_input_hairless.glb"
    prov_info = jobs.settings.inspect_providers().get(provider, {"configured": False, "env_var": ""})

    if not confirmed:
        warnings: List[str] = []
        if not (pdir / "work" / "character.blend").is_file():
            warnings.append("尚未生成 work/character.blend，请先完成第 4 页组装")
        if not rig_glb.is_file():
            warnings.append("尚未导出 work/rig_input_hairless.glb，请先点击「1) 导出无发绑骨体」")
        if not prov_info.get("configured"):
            warnings.append(f"缺少 {provider} API 密钥（{prov_info.get('env_var', '')}）")
        return {
            **jobs.preview(proj, provider, prov_info),
            "stage": "rig",
            "model": model,
            "target_slot": "rig_tripo_vrm",
            "resolved_input": "work/rig_input_hairless.glb" if rig_glb.is_file() else None,
            "params": {"rig_type": "biped", "spec": "vrm", "out_format": "fbx"},
            "warnings": warnings,
        }

    if not rig_glb.is_file():
        raise InvalidInput("尚未找到 work/rig_input_hairless.glb，请先点击「1) 导出无发绑骨体」。")
    if not prov_info.get("configured"):
        raise InvalidInput(f"Provider {provider!r} 缺少密钥，请先在右上角「⚙ 设置」完成配置。")

    try:
        client_v3 = jobs.client(provider)
        file_tok = client_v3.upload_file(rig_glb)
        rig_options = {"rig_type": "biped", "spec": "vrm", "out_format": "fbx"}
        send = partial(client_v3.submit_rig, input=file_tok, model=model, **rig_options)
        params = {"target_slot": "rig_tripo_vrm", **rig_options}
        job, _ = jobs.submit_confirmed(
            proj, "rig", provider, model, params, send,
            missing_id="Tripo rig API response missing task_id",
        )
        updated = jobs.store.get_project(project_id)
    except RevisionConflictError:
        raise
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {"dry_run": False, "confirmed": True, "job": job, "revision": updated["revision"]}


def sync_job(jobs: ProviderJobs, project_id: str, body: Dict[str, Any]) -> Union[Dict[str, Any], ProjectResult]:
    project = read_project(jobs.store, project_id)
    job_id = str(body.get("job_id") or "").strip()
    if not job_id or job_id not in (project.get("jobs") or {}):
        raise MissingAsset(f"Job {job_id!r} not found")
    job = project["jobs"][job_id]
    provider = job["provider"]
    if provider == "openai":
        return {
            "job": job, "status": job["status"], "revision": project["revision"],
            "downloaded_slots": job["output"].get("_downloaded_slots", {}),
        }

    try:
        remote = jobs.query_job(job)
        data = remote.response.get("data") or {}
        if provider == "tokenhub":
            progress = int(remote.response.get("progress") or data.get("progress") or 0)
        else:
            progress = int(data.get("progress") or (100 if remote.status == "success" else 0))
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    output = remote.output if isinstance(remote.output, dict) else {"raw": remote.output}
    revision = project["revision"]
    updated = jobs.store.update_job(project_id, job_id, status=remote.status, output=output, expected_revision=revision)
    revision += 1
    downloaded = {}
    # The download marker belongs to this provider response. A fresh success response
    # without the marker has always triggered another download and ledger update.
    marked = isinstance(output.get("_downloaded_slots"), dict) and bool(output["_downloaded_slots"])
    if body.get("auto_download", True) and remote.status == "success" and not marked:
        downloaded, revision = _download_stage_outputs(jobs, project, job_id, job, output, revision)
        if downloaded:
            updated = jobs.store.update_job(
                project_id, job_id, status=remote.status, output={**output, "_downloaded_slots": downloaded},
                expected_revision=revision,
            )
    latest = jobs.store.get_project(project_id)
    return ProjectResult(latest, {
        "job": updated, "status": remote.status, "progress": progress,
        "downloaded_slots": downloaded, "revision": latest["revision"],
    })


def _download_stage_outputs(
    jobs: ProviderJobs, project: Dict[str, Any], job_id: str, job: Dict[str, Any],
    output: Dict[str, Any], revision: int,
) -> Tuple[Dict[str, str], int]:
    project_id = project["id"]
    pdir = jobs.store.project_dir(project_id)
    stage = str(job.get("stage", ""))
    params = job.get("params") or {}
    meta = {
        "provider": job["provider"], "model": job.get("model"),
        "provider_task_id": job["provider_task_id"], "job_id": job_id,
    }
    work = pdir / "work"
    if stage.startswith("image_"):
        mode = str(params.get("mode") or stage.removeprefix("image_"))
        urls = extract_image_urls(mode, str(params.get("target_slot") or "head_front"), output)
        work.mkdir(parents=True, exist_ok=True)
        downloaded = {}
        for slot, url in urls.items():
            if SAFE_SLOT_RE.match(slot):
                with jobs.downloaded_file(url, detect_image_suffix, directory=work) as path:
                    proj = jobs.store.register_asset(
                        project_id, slot, path, source_meta={**meta, "mode": mode}, expected_revision=revision,
                    )
                downloaded[slot] = proj["assets"][slot]["path"]
                revision = proj["revision"]
        return downloaded, revision

    model_keys = ("model_url", "pbr_model", "model", "base_model")
    preview_url = None
    suffix = ".glb"
    if stage in ("candidates", "generation"):
        role = str(params.get("role") or "head")
        slot = str(params.get("target_slot") or next_candidate_slot(pdir, project.get("assets") or {}, role))
        meta["role"] = role
        model_keys += ("fbx_url", "glb_url")
        preview_url = extract_first_url(output, ("rendered_image_url", "rendered_image"))
        suffix = partial(detect_model_suffix, params=params)
    elif stage == "segment":
        role = str(params.get("role") or "head").strip().lower()
        slot = str(params.get("target_slot") or f"parts_{role}_segmented")
        meta["role"] = role
        model_keys += ("glb_url", "segmented_model")
    elif stage in ("uv", "texture"):
        group = str(params.get("group") or "head").strip()
        slot = str(params.get("target_slot") or f"{stage}_{group}_01")
        meta.update(group=group, stage=stage)
        model_keys += ("glb_url",)
    elif stage == "rig":
        slot = str(params.get("target_slot") or "rig_tripo_vrm")
        meta["stage"] = stage
        model_keys = ("fbx_url", "model_url", "model", "base_model", "rig_model")
        suffix = ".fbx"
    else:
        return {}, revision

    url = extract_first_url(output, model_keys)
    if not url or not SAFE_SLOT_RE.match(slot):
        return {}, revision
    with jobs.downloaded_file(url, suffix, directory=work) as path:
        if stage in ("candidates", "generation"):
            meta["download_sha256"] = _sha256_file(path)
        updated = jobs.store.register_asset(project_id, slot, path, source_meta=meta, expected_revision=revision)
    if preview_url:
        cand_dir = pdir / "candidates"
        cand_dir.mkdir(parents=True, exist_ok=True)
        try:
            jobs.tripo.download_file(preview_url, cand_dir / f"{slot}_tripo_preview.png")
        except Exception:
            pass  # Studio's candidate preview is best effort.
    return {slot: updated["assets"][slot]["path"]}, updated["revision"]


def download_to_slot(jobs: ProviderJobs, project_id: str, job: Dict[str, Any], slot: str) -> Dict[str, Any]:
    """Register the CLI-selected model slot and its optional preview and UV atlas."""
    output = job.get("output") or {}
    model_url = extract_first_url(
        output, ("model_url", "rigged_model_url", "pbr_model", "model", "base_model", "fbx_url", "glb_url"),
    )
    if not model_url:
        raise RuntimeError(f"Job {job['job_id']} succeeded but output missing model URL: {output}")

    meta = {"job_id": job["job_id"], "provider_task_id": job["provider_task_id"]}
    registered = {"job_id": job["job_id"], "status": job["status"]}
    model_suffix = partial(detect_model_suffix, params=job.get("params") or {})

    revision = jobs.store.get_project(project_id)["revision"]
    with jobs.downloaded_file(model_url, model_suffix, stem=slot) as path:
        if job.get("stage") in ("candidates", "generation"):
            meta.update(provider=job["provider"], download_sha256=_sha256_file(path))
        proj = jobs.store.register_asset(
            project_id, slot, path, source_meta={**meta, "model_url_ext": path.suffix}, expected_revision=revision,
        )
        registered["model_asset"] = proj["assets"][slot]

    for keys, image_slot, field in (
        (("rendered_image_url", "rendered_image"), f"{slot}_tripo_preview", "preview_asset"),
        (("uv_render_url",), f"{slot}_uv_atlas", "uv_atlas_asset"),
    ):
        url = extract_first_url(output, keys)
        if url:
            with jobs.downloaded_file(url, ".png") as path:
                proj = jobs.store.register_asset(
                    project_id, image_slot, path, source_meta=meta, expected_revision=proj["revision"],
                )
            registered[field] = proj["assets"][image_slot]
    return registered
