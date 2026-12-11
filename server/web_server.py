# SPDX-License-Identifier: Apache-2.0
"""Lightweight local HTTP server for interactive 3D head-body proportion studio."""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import uuid
from contextlib import ExitStack
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, REPO_ROOT, BlenderRunner
from server.http_api import project_views
from server.http_api.handler import StudioHTTPHandler, local_endpoint
from server.project_store import ProjectNotFoundError, ProjectStore, RevisionConflictError
from server.providers.gemini_image import GeminiImageClient
from server.providers.openai_image import DEFAULT_MODEL as DEFAULT_OPENAI_IMAGE_MODEL
from server.providers.openai_image import OpenAIImageClient
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.release_service import find_blender_bin, run_release_export
from server.services import SAFE_SLOT_RE, candidates, materials_and_assembly, parts, references
from server.settings_store import ALLOWED_IMAGE_PROVIDERS, SettingsStore


DEFAULT_PROJECTS_ROOT = REPO_ROOT / "projects"
WEB_ROOT = REPO_ROOT / "web"
RIG_WEIGHT_SCRIPT = BLENDER_SCRIPTS / "rig_and_weight.py"
SPRINGS_VRM_SCRIPT = BLENDER_SCRIPTS / "springs_and_vrm.py"
EXPRESSIONS_VRM_SCRIPT = BLENDER_SCRIPTS / "expressions_vrm.py"


CANONICAL_MATERIAL_GROUPS: Tuple[str, ...] = (
    "head",
    "hair",
    "upper_clothes",
    "upper_accessories",
    "upper_skin",
    "lower_clothes",
    "lower_accessories",
    "lower_skin",
    "accessories",
)


def _default_material_group_for_texture(tex_grp: str) -> str:
    if tex_grp == "upper_body":
        return "upper_clothes"
    if tex_grp == "lower_body":
        return "lower_clothes"
    return tex_grp


class StudioHandler(StudioHTTPHandler):
    web_root = WEB_ROOT
    donor_blend = DONOR_VRM_BLEND

    @property
    def blender_runner(self) -> BlenderRunner:
        return self.server.blender_runner  # type: ignore[attr-defined]

    def _blender_script_command(self, script: Path, *, factory_startup: bool = False) -> List[str]:
        return self.blender_runner.command(script, factory_startup=factory_startup)

    def _build_files_payload(self, pdir: Path, project_id: str, assets: Dict[str, Any]) -> Dict[str, Any]:
        return project_views.build_files_payload(pdir, project_id, assets)

    def _build_reference_images_payload(
        self, pdir: Path, project_id: str, assets: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        return project_views.build_reference_images_payload(pdir, project_id, assets)

    def _build_candidates_payload(
        self,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
        selected: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        return project_views.build_candidates_payload(pdir, project_id, assets, selected)

    @staticmethod
    def _build_exported_part_groups(pdir: Path, project_id: str) -> List[Dict[str, Any]]:
        return project_views.build_exported_part_groups(pdir, project_id)

    def _handle_save_release_meta(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        def _str_list(val: Any) -> List[str]:
            if isinstance(val, list):
                return [str(x).strip() for x in val if str(x).strip()]
            if isinstance(val, str):
                return [x.strip() for x in val.split(",") if x.strip()]
            return []

        avatar_perm = str(body.get("avatar_permission") or "onlyAuthor").strip()
        if avatar_perm not in ("onlyAuthor", "onlySeparatelyLicensedPerson", "everyone"):
            avatar_perm = "onlyAuthor"
        commercial = str(body.get("commercial_usage") or "personalNonProfit").strip()
        if commercial not in ("personalNonProfit", "personalProfit", "corporation"):
            commercial = "personalNonProfit"
        credit = str(body.get("credit_notation") or "required").strip()
        if credit not in ("required", "unnecessary"):
            credit = "required"
        mod = str(body.get("modification") or "prohibited").strip()
        if mod not in ("prohibited", "allowModification", "allowModificationRedistribution"):
            mod = "prohibited"

        clean = {
            "name": str(body.get("name") or "").strip(),
            "version": str(body.get("version") or "1.0.0").strip() or "1.0.0",
            "authors": _str_list(body.get("authors")),
            "references": _str_list(body.get("references")),
            "copyright_information": str(body.get("copyright_information") or "").strip(),
            "contact_information": str(body.get("contact_information") or "").strip(),
            "third_party_licenses": str(body.get("third_party_licenses") or "").strip(),
            "other_license_url": str(body.get("other_license_url") or "").strip(),
            "avatar_permission": avatar_perm,
            "commercial_usage": commercial,
            "credit_notation": credit,
            "allow_redistribution": bool(body.get("allow_redistribution", False)),
            "modification": mod,
            "allow_excessively_violent_usage": bool(body.get("allow_excessively_violent_usage", False)),
            "allow_excessively_sexual_usage": bool(body.get("allow_excessively_sexual_usage", False)),
            "allow_political_or_religious_usage": bool(body.get("allow_political_or_religious_usage", False)),
            "allow_antisocial_or_hate_usage": bool(body.get("allow_antisocial_or_hate_usage", False)),
        }
        pdir = self.store.project_dir(project_id)
        meta_path = pdir / "work" / "release_meta.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = meta_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, meta_path)
        self._send_json(HTTPStatus.OK, {"ok": True, "release_meta": clean})

    @local_endpoint()
    def _handle_save_ref_review(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return references.save_ref_review(self.store, project_id, body)

    @local_endpoint()
    def _handle_mirror_image(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = references.mirror_image(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "reference_images", "files")

    @local_endpoint()
    def _handle_select_candidates(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.select_candidates(self.store, project_id, body)
        return self._with_project_views(project_id, result, "candidates")

    def _handle_generate_candidate(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, _ = loaded

        provider = str(body.get("provider") or proj.get("default_provider") or "tripo_web_cn").strip()
        if provider not in ("tokenhub", "tripo_cn", "tripo_global", "tripo_web_cn", "tripo_web_global", "manual_web"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"不支持的 3D 候选生成通道: {provider!r}"})
            return

        role = str(body.get("role") or "head").strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return

        default_model = "tripo3d-v3.1-fast" if provider == "tokenhub" else "P2-20260801"
        model = str(body.get("model") or default_model).strip()
        quad = bool(body.get("quad", True))
        face_limit = max(1000, min(500000, int(body.get("face_limit") or 25000)))
        texture = bool(body.get("texture", True))
        pbr = bool(body.get("pbr", True))
        raw_seed = body.get("model_seed")
        model_seed = int(raw_seed) if raw_seed not in (None, "") else None
        raw_public_urls = body.get("public_urls")
        public_urls = (
            [str(u).strip() for u in raw_public_urls if str(u).strip()]
            if isinstance(raw_public_urls, list)
            else []
        )
        confirmed = bool(body.get("confirmed", False))

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        view_paths: List[Tuple[str, Path, str]] = []
        for view_key in ("front", "left", "back", "right"):
            slot = f"{role}_{view_key}"
            rel = self._find_image_rel(pdir, assets, slot)
            if rel and (pdir / rel).is_file():
                view_paths.append((view_key, pdir / rel, rel))

        if not view_paths or view_paths[0][0] != "front":
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"缺少 {role}_front 正视图，请先在第 1 页准备好正面及四视图参考图。"},
            )
            return

        target_slot = candidates.next_candidate_slot(pdir, assets, role)
        source_slots = [f"{role}_{vk}" for vk, _, _ in view_paths]

        if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
            site_url = "https://studio.tripo3d.ai" if provider == "tripo_web_global" else "https://studio.tripo3d.com"
            view_lines = "\n".join(
                f"- {vk.upper()} (`{role}_{vk}`): `projects/{project_id}/{rel}`"
                for vk, _, rel in view_paths
            )
            role_zh = "头部" if role == "head" else "身体"
            profile = references.load_character_profile(pdir)
            prof_block = references.format_profile_for_prompt(profile, focus_role=role, heading="## 候选验收核对要点（来自角色特征档案）")
            instruction = (
                f"# Agent 浏览器 / Tripo 网页端 4 选 1 省积分任务包 ({project_id} · {role_zh})\n"
                f"- 目标网址: {site_url}（{provider}）\n"
                f"- 生成目标: {role_zh}多视图 3D 候选 4 个（建议拓扑：{'Quad 四边面' if quad else 'Tri 三角面'}，face_limit={face_limit}）\n"
                f"- 输入四视图文件（共 {len(view_paths)} 张）：\n{view_lines}\n"
                f"{prof_block}\n"
                f"## 操作步骤（可由用户操作或配合 Browser Use 执行）\n"
                f"1. 打开 {site_url}，选择「多视图生成 3D / Multiview to 3D」，按 Front/Left/Back/Right 拖入上方 {len(view_paths)} 张图。\n"
                f"2. 发起一次 4 候选并发生成（仅扣 1 份基础积分），将满意的 1~4 个草模导出为 `.fbx` 或 `.glb`（可附带预览图）。\n"
                f"3. 直接拖入本页面右侧「批量导入区」，自动编号写入 `projects/{project_id}/candidates/{target_slot}...`，或用命令登记：\n"
                f"   python3 -m server.cli asset-register --id {project_id} --slot {target_slot} --file <导出模型路径>"
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": False,
                    "agent_workflow": True,
                    "provider": provider,
                    "role": role,
                    "target_slot": target_slot,
                    "source_slots": source_slots,
                    "agent_instruction": instruction,
                    "revision": proj["revision"],
                },
            )
            return

        prov_info = self.settings_store.inspect_providers().get(provider, {})
        params_summary: Dict[str, Any] = {
            "role": role,
            "target_slot": target_slot,
            "source_slots": source_slots,
            "quad": quad,
            "face_limit": face_limit,
            "texture": texture,
            "pbr": pbr,
        }
        if model_seed is not None:
            params_summary["model_seed"] = model_seed

        cli_cmd = (
            f"python3 -m server.cli job-submit --id {project_id} --stage candidates "
            f"--provider {provider} --model {model} --params-json '{json.dumps(params_summary, ensure_ascii=False)}' --confirmed"
        )
        if not confirmed:
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "project_id": project_id,
                    "revision": proj["revision"],
                    "provider": provider,
                    "provider_configured": bool(prov_info.get("configured")),
                    "role": role,
                    "target_slot": target_slot,
                    "source_slots": source_slots,
                    "model": model,
                    "params": params_summary,
                    "estimated_tasks": 1,
                    "cli_command": cli_cmd,
                },
            )
            return

        if not prov_info.get("configured"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥文件路径或环境变量。"},
            )
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            if provider == "tokenhub":
                if not public_urls:
                    raise ValueError(
                        "TokenHub 接口需要公开图片 URL / 预签名 URL；如仅使用本地图片，请切换为 Tripo 官方 API (tripo_cn / tripo_global) 或 Tripo 网页端 4 选 1。"
                    )
                th = TokenHubClient(api_key=resolved_key, base_url=resolved_base or None)
                extra = {"model_seed": model_seed} if model_seed is not None else None
                resp = th.submit_generation(
                    model=model,
                    inputs=public_urls,
                    quad=quad,
                    face_limit=face_limit,
                    texture=texture,
                    pbr=pbr,
                    extra=extra,
                )
                task_id = str(resp.get("id") or (resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            else:
                region = "global" if provider == "tripo_global" else "cn"
                v3 = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
                mv_inputs = [{vk: v3.upload_file(fp)} for vk, fp, _ in view_paths]
                extra = {"model_seed": model_seed} if model_seed is not None else None
                resp = v3.submit_multiview(
                    inputs=mv_inputs,
                    model=model,
                    quad=quad,
                    face_limit=face_limit,
                    texture=texture,
                    pbr=pbr,
                    extra=extra,
                )
                task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")

            if not task_id:
                raise RuntimeError(f"Provider response missing task_id: {resp}")

            job = self.store.record_job_submitted(
                project_id=project_id,
                stage="candidates",
                provider=provider,
                model=model,
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params=params_summary,
                expected_revision=proj["revision"],
            )
            updated = self.store.get_project(project_id)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "dry_run": False,
                "confirmed": True,
                "job": job,
                "target_slot": target_slot,
                "revision": updated["revision"],
            },
        )

    @staticmethod
    def _detect_model_suffix(downloaded: Path, remote_url: str, params: Dict[str, Any]) -> str:
        head = downloaded.read_bytes()[:24]
        if head.startswith(b"Kaydara FBX Binary"):
            return ".fbx"
        if head.startswith(b"glTF"):
            return ".glb"
        url_ext = Path(urllib.parse.urlparse(remote_url).path).suffix.lower()
        if url_ext in (".fbx", ".glb", ".gltf", ".obj"):
            return url_ext
        return ".fbx" if params.get("quad") else ".glb"

    @staticmethod
    def _extract_first_url(output: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[str]:
        for k in keys:
            val = output.get(k)
            if isinstance(val, str) and val.startswith("http"):
                return val
            if isinstance(val, dict):
                u = val.get("url")
                if isinstance(u, str) and u.startswith("http"):
                    return u
        return None

    @local_endpoint()
    def _handle_batch_upload_candidates(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.batch_upload_candidates(self.store, project_id, body)
        return self._with_project_views(project_id, result, "candidates")

    @local_endpoint()
    def _handle_delete_candidate(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.delete_candidate(self.store, project_id, body)
        return self._with_project_views(project_id, result, "candidates")

    @local_endpoint()
    def _handle_save_groups(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.save_groups(self.store, project_id, body)

    def _handle_segment_parts(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, _ = loaded

        role = str(body.get("role") or "head").strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return

        provider = str(body.get("provider") or proj.get("default_provider") or "tripo_cn").strip()
        if provider not in ("tripo_cn", "tripo_global", "tripo_web_cn", "tripo_web_global", "manual_web"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"第 3 页拆件不支持通道 {provider!r}，请选择 Tripo 官方 API 或 Tripo 网页端 / Agent。"},
            )
            return

        model = str(body.get("model") or "v2.0-20260430").strip()
        granularity = str(body.get("segmentation_granularity") or "balanced").strip().lower()
        if granularity not in ("simple", "balanced", "detailed"):
            granularity = "balanced"
        split_by_connectivity = bool(body.get("split_by_connectivity", True))
        req_input_mode = str(body.get("input_mode") or "auto").strip().lower()
        if req_input_mode not in ("auto", "upload_file", "task_id"):
            req_input_mode = "auto"
        confirmed = bool(body.get("confirmed", False))

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        selected = proj.get("selected") or {}
        selected_slot = str(selected.get(role) or "").strip()
        cand_meta = assets.get(selected_slot) if selected_slot else None
        cand_rel = (cand_meta or {}).get("path") if isinstance(cand_meta, dict) else None
        if not cand_rel and selected_slot:
            for ext in (".fbx", ".glb", ".gltf", ".obj"):
                rel_try = f"candidates/{selected_slot}{ext}"
                if (pdir / rel_try).is_file():
                    cand_rel = rel_try
                    break
        cand_path = (pdir / cand_rel) if isinstance(cand_rel, str) and (pdir / cand_rel).is_file() else None
        src_meta = (cand_meta or {}).get("source_meta") if isinstance(cand_meta, dict) else {}
        cand_task_id = str((src_meta or {}).get("provider_task_id") or "").strip()
        cand_provider = str((src_meta or {}).get("provider") or "").strip()
        target_slot = f"parts_{role}_segmented"

        if not selected_slot or (cand_path is None and not cand_task_id):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"请先在第 2 页选定 {role} 定稿候选模型，再发起拆件。"},
            )
            return

        if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
            site_url = "https://studio.tripo3d.ai" if provider == "tripo_web_global" else "https://studio.tripo3d.com"
            role_zh = "头部" if role == "head" else "身体"
            src_desc = f"`projects/{project_id}/{cand_rel}`" if cand_rel else selected_slot
            tid_line = f"\n- 原候选 Task ID: `{cand_task_id}`（来源 `{cand_provider or 'unknown'}`）" if cand_task_id else ""
            profile = references.load_character_profile(pdir)
            prof_block = references.format_profile_for_prompt(profile, focus_role=role, heading="## 角色外观核对要点（来自角色特征档案）")
            instruction = (
                f"# Agent 浏览器 / Tripo 网页端智能拆件任务包 ({project_id} · {role_zh})\n"
                f"- 目标网址: {site_url}（{provider}）\n"
                f"- 定稿候选: `{selected_slot}` ({src_desc}){tid_line}\n"
                f"- 拆件建议参数: model=`{model}`, granularity=`{granularity}`, split_by_connectivity=`{split_by_connectivity}`, 导出格式 `.glb`\n"
                f"{prof_block}\n"
                f"## 操作步骤（可手动或由 Browser Use 执行）\n"
                f"1. 在 {site_url} 打开该候选模型或上传 {src_desc}。\n"
                f"2. 执行「智能拆件 / Segment Mesh」（建议粒度 `{granularity}`，保持离散连通部件拆分）。\n"
                f"3. 将拆件结果导出为 `.glb` 文件，直接拖入本页「上传已拆件 GLB」区域（自动保存为 `parts/{target_slot}.glb`），或运行命令登记：\n"
                f"   python3 -m server.cli asset-register --id {project_id} --slot {target_slot} --file <导出GLB路径>"
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": False,
                    "agent_workflow": True,
                    "provider": provider,
                    "role": role,
                    "selected_slot": selected_slot,
                    "target_slot": target_slot,
                    "web_url": site_url,
                    "agent_instruction": instruction,
                    "revision": proj["revision"],
                },
            )
            return

        if req_input_mode == "task_id":
            if not cand_task_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"{selected_slot} 缺少 provider_task_id，无法使用 task_id 直传，请改为上传本地候选文件。"})
                return
            effective_input_mode = "task_id"
        elif req_input_mode == "upload_file":
            if cand_path is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"{selected_slot} 缺少本地候选文件，无法上传。"})
                return
            effective_input_mode = "upload_file"
        else:
            if cand_task_id and cand_provider == provider:
                effective_input_mode = "task_id"
            elif cand_path is not None:
                effective_input_mode = "upload_file"
            else:
                effective_input_mode = "task_id"

        prov_info = self.settings_store.inspect_providers().get(provider, {})
        params_summary: Dict[str, Any] = {
            "role": role,
            "selected_slot": selected_slot,
            "target_slot": target_slot,
            "input_mode": effective_input_mode,
            "segmentation_granularity": granularity,
            "split_by_connectivity": split_by_connectivity,
        }
        if not confirmed:
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "project_id": project_id,
                    "revision": proj["revision"],
                    "provider": provider,
                    "provider_configured": bool(prov_info.get("configured")),
                    "role": role,
                    "selected_slot": selected_slot,
                    "resolved_input_mode": effective_input_mode,
                    "target_slot": target_slot,
                    "model": model,
                    "segmentation_granularity": granularity,
                    "split_by_connectivity": split_by_connectivity,
                    "estimated_tasks": 1,
                },
            )
            return

        if not prov_info.get("configured"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥后再正式提交。"},
            )
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            region = "global" if provider == "tripo_global" else "cn"
            v3 = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
            if effective_input_mode == "task_id":
                input_source: Any = cand_task_id
            else:
                if cand_path is None:
                    raise FileNotFoundError(f"找不到候选文件: {selected_slot}")
                input_source = v3.upload_file(cand_path)
            resp = v3.submit_segment(
                input=input_source,
                model=model,
                segmentation_granularity=granularity,
                split_by_connectivity=split_by_connectivity,
            )
            task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            if not task_id:
                raise RuntimeError(f"Tripo v3 segment response missing task_id: {resp}")

            job = self.store.record_job_submitted(
                project_id=project_id,
                stage="segment",
                provider=provider,
                model=model,
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params=params_summary,
                expected_revision=proj["revision"],
            )
            updated = self.store.get_project(project_id)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "dry_run": False,
                "confirmed": True,
                "job": job,
                "target_slot": target_slot,
                "revision": updated["revision"],
            },
        )

    @local_endpoint()
    def _handle_upload_segmented_part(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = parts.upload_segmented_part(self.store, project_id, body)
        return self._with_project_views(project_id, result, "files")

    @local_endpoint()
    def _handle_parts_group_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.parts_group_bundle(self.store, project_id, body, self.blender_bin)

    @local_endpoint()
    def _handle_export_part_groups(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = parts.export_part_groups(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "part_groups_exported", "files")

    @classmethod
    def _build_stage4_textures_payload(
        cls,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
        groups: Dict[str, Any],
    ) -> Dict[str, Any]:
        return project_views.build_stage4_textures_payload(pdir, project_id, assets, groups)

    @local_endpoint()
    def _handle_generate_texture_guides(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = materials_and_assembly.generate_texture_guides(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage4_textures")

    @local_endpoint()
    def _handle_texture_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.texture_agent_bundle(self.store, project_id, body, self.settings_store)

    def _handle_run_texture_api(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, _ = loaded

        provider = str(body.get("provider") or "tripo_cn").strip()
        if provider not in ("tripo_cn", "tripo_global"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"云端 UV/重绘仅支持 tripo_cn 或 tripo_global，收到: {provider!r}"},
            )
            return
        group = str(body.get("group") or "head").strip()
        if not SAFE_SLOT_RE.match(group):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid group name: {group!r}"})
            return
        stage = str(body.get("stage") or "uv").strip().lower()
        if stage not in ("uv", "texture"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "stage 必须为 uv 或 texture"})
            return
        reuse_uv = bool(body.get("reuse_uv", True))
        texture_quality = str(body.get("texture_quality") or "detailed").strip()
        confirmed = bool(body.get("confirmed", False))

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        groups = proj.get("groups") or {}
        stage4 = self._build_stage4_textures_payload(pdir, project_id, assets, groups)
        g_row = stage4["groups"].get(group)
        if not g_row or not g_row["group_glb"]["exists"]:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"找不到 parts/group_{group}.glb，请先在第 3 页导出该分组 GLB。"},
            )
            return

        polys = int(g_row.get("polygons") or 0)
        uv_task_id = g_row["uv_glb"]["provider_task_id"]
        uv_provider = g_row["uv_glb"]["provider"]
        can_reuse_task = bool(reuse_uv and uv_task_id and uv_provider == provider)
        uv_file_rel = g_row["uv_glb"]["path"] if g_row["uv_glb"]["exists"] else None
        group_file_rel = g_row["group_glb"]["path"]
        ref_f_rel = g_row["ref_front_path"]
        ref_b_rel = g_row["ref_back_path"]

        if stage == "texture" and body.get("require_uv") is True and not uv_file_rel:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"{group} 组缺少已登记的 UV GLB，请先展开或导入 UV 后再提交贴图。"},
            )
            return

        if stage == "texture" and not ref_f_rel:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"{group} 组缺少正面参考图 (textures/refs/ref_{group}_front.*)，请先上传或由 Agent 生成零串色参考图。"},
            )
            return

        prov_info = self.settings_store.inspect_providers().get(provider, {})
        target_slot = f"uv_{group}_01" if stage == "uv" else f"texture_{group}_01"
        resolved_input = (
            group_file_rel
            if stage == "uv"
            else (f"task_id:{uv_task_id}" if can_reuse_task else (uv_file_rel or group_file_rel))
        )

        if not confirmed:
            warnings: List[str] = []
            if polys > 80000:
                warnings.append(f"该组三角面数 {polys:,} > 80,000，Tripo UV 可能失败或自动降面")
            if stage == "texture" and group != "head" and not ref_b_rel:
                warnings.append("未检测到背面参考图，将仅用正面参考图进行重绘")
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "project_id": project_id,
                    "revision": proj["revision"],
                    "provider": provider,
                    "provider_configured": bool(prov_info.get("configured")),
                    "group": group,
                    "stage": stage,
                    "target_slot": target_slot,
                    "polygons": polys,
                    "resolved_input": resolved_input,
                    "ref_front": ref_f_rel,
                    "ref_back": ref_b_rel,
                    "warnings": warnings,
                    "estimated_tasks": 1,
                },
            )
            return

        if not prov_info.get("configured"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥后再正式提交。"},
            )
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            region = "global" if provider == "tripo_global" else "cn"
            v3 = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
            if stage == "uv":
                tok = v3.upload_file(pdir / group_file_rel)
                resp = v3.submit_uv(input=tok, bake=True)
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
                if group == "head" or not ref_b_rel:
                    tex_prompt: Any = {"image": tok_f}
                else:
                    tok_b = v3.upload_file(pdir / ref_b_rel)
                    tex_prompt = {"images": [{"front": tok_f}, {"back": tok_b}]}
                model_used = "v3.5-20260815"
                resp = v3.submit_texture(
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

            task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            if not task_id:
                raise RuntimeError(f"Tripo v3 {stage} response missing task_id: {resp}")
            job = self.store.record_job_submitted(
                project_id=project_id,
                stage=stage,
                provider=provider,
                model=model_used,
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params=params_summary,
                expected_revision=proj["revision"],
            )
            updated = self.store.get_project(project_id)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "dry_run": False,
                "confirmed": True,
                "job": job,
                "target_slot": target_slot,
                "revision": updated["revision"],
            },
        )

    @local_endpoint()
    def _handle_upload_stage4_asset(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = materials_and_assembly.upload_stage4_asset(self.store, project_id, body)
        views = ("stage4_textures", "files") if "slot" in result.fields else ("stage4_textures",)
        return self._with_project_views(project_id, result, *views)

    @local_endpoint()
    def _handle_save_material_styles(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.save_material_styles(self.store, project_id, body)

    @local_endpoint()
    def _handle_reapply_materials(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = materials_and_assembly.reapply_materials(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage4_textures", "stage56_vrm", "files")

    @local_endpoint(conflict_revision=False)
    def _handle_assemble_character(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = materials_and_assembly.assemble_character(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage4_textures", "stage56_vrm", "files")

    @classmethod
    def _resolve_rig_fbx_path(cls, pdir: Path, assets: Dict[str, Any]) -> Optional[Path]:
        return project_views.resolve_rig_fbx_path(pdir, assets)

    @classmethod
    def _build_stage56_payload(
        cls,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
    ) -> Dict[str, Any]:
        return project_views.build_stage56_payload(pdir, project_id, assets, DONOR_VRM_BLEND)

    def _handle_rig_export_input(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        char_blend = pdir / "work" / "character.blend"
        if not char_blend.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未生成 work/character.blend，请先完成第 4 页「一键组装」与比例保存。"},
            )
            return

        out_glb = pdir / "work" / "rig_input_hairless.glb"
        out_meta = pdir / "work" / "rig_input_meta.json"
        out_qa = pdir / "work" / "rig_input_hairless_4view.png"
        cmd = [
            *self._blender_script_command(RIG_WEIGHT_SCRIPT),
            "export-rig-input",
            "--character-blend",
            str(char_blend),
            "--out-glb",
            str(out_glb),
            "--out-meta-json",
            str(out_meta),
            "--qa-4view",
            str(out_qa),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 导出无发绑骨体失败 (exit {proc.returncode})", "detail": proc.stderr[-1200:]},
            )
            return

        assets = proj.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "path": out_glb.relative_to(pdir).as_posix(),
                "meta_path": out_meta.relative_to(pdir).as_posix(),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, assets),
            },
        )

    def _handle_rig_agent_bundle(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        notes = str(body.get("notes") or "").strip()
        profile = references.load_character_profile(pdir)
        prof_block = references.format_profile_for_prompt(
            profile,
            focus_role="all",
            include_grouping=True,
            heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
        )
        notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""
        stage56 = self._build_stage56_payload(pdir, project_id, assets)

        instruction = (
            f"# Agent VRM 1.0 绑骨、权重传递与 SpringBone 物理装配任务包 ({project_id} · rev {proj['revision']})\n"
            "- 参考 Skill: `.agents/skills/vrm-rigging-and-springbone/SKILL.md`\n\n"
            "## 当前资产状态\n"
            f"- 源场景 Blend: `projects/{project_id}/work/character.blend` ({'就绪' if stage56['character_blend_exists'] else '待生成'})\n"
            f"- 无发绑骨体: `projects/{project_id}/work/rig_input_hairless.glb` ({'就绪' if stage56['rig_input_glb_exists'] else '待导出'})\n"
            f"- Tripo VRM 骨骼 FBX: `projects/{project_id}/work/rig_tripo_vrm.fbx` ({'就绪' if stage56['rig_fbx_exists'] else '待绑骨'})\n"
            "- CC0 素体权重模板: `assets/donor/donor-vrm.blend`\n"
            f"- 目标产物: `projects/{project_id}/work/character_vrm_ready.blend` & `projects/{project_id}/exports/avatar_preview.vrm`\n"
            f"{notes_block}"
            + (f"\n{prof_block}" if prof_block else "")
            + "\n## 执行规范（严格去发导骨 + 保留本地 MToon 网格）\n"
            "1. **导出无发/无长饰绑骨体**（避免长发/裙尾混淆肩胯骨点）：\n"
            f"   `BLENDER --background --python blender/rig_and_weight.py -- export-rig-input --character-blend projects/{project_id}/work/character.blend --out-glb projects/{project_id}/work/rig_input_hairless.glb --out-meta-json projects/{project_id}/work/rig_input_meta.json --qa-4view projects/{project_id}/work/rig_input_hairless_4view.png`\n"
            "2. **Tripo v3 VRM 仅取骨骼位置**（提交 `POST /v3/animations/rig`, `model=\"v3.0-20260909\"`, `rig_type=\"biped\"`, `spec=\"vrm\"`, `out_format=\"fbx\"`）：\n"
            f"   将返回的 FBX 下载保存至 `projects/{project_id}/work/rig_tripo_vrm.fbx` 并登记：`python3 -m server.cli asset-register --id {project_id} --slot rig_tripo_vrm --file projects/{project_id}/work/rig_tripo_vrm.fbx`。\n"
            "3. **CC0 素体权重传递与网格安全隔离**（大腿环防粘裙、手部与袖口分离、裸肩平滑过渡）：\n"
            f"   `BLENDER --background --python blender/rig_and_weight.py -- transfer --character-blend projects/{project_id}/work/character.blend --rig-fbx projects/{project_id}/work/rig_tripo_vrm.fbx --rig-meta-json projects/{project_id}/work/rig_input_meta.json --donor-blend assets/donor/donor-vrm.blend --out-blend projects/{project_id}/work/character_rigged.blend --out-report-json projects/{project_id}/work/rig_weight_report.json --qa-pose-png projects/{project_id}/work/rig_pose_qa_4panel.png`\n"
            "   目视确认 `rig_pose_qa_4panel.png` 与 `rig_weight_report.json` 中 `unweighted == 0`、`sleeve_non_arm_verts == 0` 且 10 枚指尖骨 `*Distal` 均分到顶点。\n"
            "4. **SpringBone 骨骼本地化碰撞体 + VRM 1.0 预演导出**：\n"
            f"   `BLENDER --background --python blender/springs_and_vrm.py -- --blend projects/{project_id}/work/character_rigged.blend --out-blend projects/{project_id}/work/character_vrm_ready.blend --out-vrm projects/{project_id}/exports/avatar_preview.vrm --out-springs-json projects/{project_id}/work/springs.json --out-vrm-check-json projects/{project_id}/work/vrm_preview_check.json --out-qa-image projects/{project_id}/work/springbone_chains_4view.png --vrm-name \"{proj.get('name') or project_id} (Preview)\"`\n"
            f"   检查 `springbone_chains_4view.png` 后登记 `work_character_vrm_ready` 与 `export_avatar_preview`。\n"
            "5. 完成后请用户在第 5 页点击 **「↻ 刷新预览」** 检查行走/T-Pose/甩动物理与手部握拳效果。"
        )
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "agent_workflow": True,
                "project_id": project_id,
                "revision": proj["revision"],
                "agent_instruction": instruction,
            },
        )

    def _handle_rig_run_api(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        provider = str(body.get("provider") or "tripo_cn").strip()
        if provider not in ("tripo_cn", "tripo_global"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Tripo 绑骨 API 仅支持 tripo_cn 或 tripo_global，收到: {provider!r}"},
            )
            return
        model = str(body.get("model") or "v3.0-20260909").strip() or "v3.0-20260909"
        confirmed = bool(body.get("confirmed", False))

        pdir = self.store.project_dir(project_id)
        rig_glb = pdir / "work" / "rig_input_hairless.glb"
        prov_info = self.settings_store.inspect_providers().get(provider, {"configured": False, "env_var": ""})

        if not confirmed:
            warnings: List[str] = []
            if not (pdir / "work" / "character.blend").is_file():
                warnings.append("尚未生成 work/character.blend，请先完成第 4 页组装")
            if not rig_glb.is_file():
                warnings.append("尚未导出 work/rig_input_hairless.glb，请先点击「1) 导出无发绑骨体」")
            if not prov_info.get("configured"):
                warnings.append(f"缺少 {provider} API 密钥（{prov_info.get('env_var', '')}）")
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "stage": "rig",
                    "provider": provider,
                    "model": model,
                    "target_slot": "rig_tripo_vrm",
                    "provider_configured": bool(prov_info.get("configured")),
                    "resolved_input": "work/rig_input_hairless.glb" if rig_glb.is_file() else None,
                    "params": {"rig_type": "biped", "spec": "vrm", "out_format": "fbx"},
                    "warnings": warnings,
                },
            )
            return

        if not rig_glb.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到 work/rig_input_hairless.glb，请先点击「1) 导出无发绑骨体」。"},
            )
            return
        if not prov_info.get("configured"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 缺少密钥，请先在右上角「⚙ 设置」完成配置。"},
            )
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            region = "global" if provider == "tripo_global" else "cn"
            client_v3 = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
            file_tok = client_v3.upload_file(rig_glb)
            resp = client_v3.submit_rig(
                input=file_tok,
                model=model,
                rig_type="biped",
                spec="vrm",
                out_format="fbx",
            )
            task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            if not task_id:
                raise RuntimeError("Tripo rig API response missing task_id")
            job = self.store.record_job_submitted(
                project_id=project_id,
                stage="rig",
                provider=provider,
                model=model,
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params={
                    "target_slot": "rig_tripo_vrm",
                    "rig_type": "biped",
                    "spec": "vrm",
                    "out_format": "fbx",
                },
                expected_revision=expected_rev,
            )
            updated = self.store.get_project(project_id)
        except RevisionConflictError as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "dry_run": False, "confirmed": True, "job": job, "revision": updated["revision"]},
        )

    def _handle_rig_upload_fbx(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded

        filename = os.path.basename(str(body.get("filename") or "rig_tripo_vrm.fbx").strip())
        if Path(filename).suffix.lower() != ".fbx":
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "骨骼文件仅支持 .fbx 格式"})
            return

        b64_raw = str(body.get("content_base64") or "").strip()
        if not b64_raw:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing content_base64"})
            return
        if "," in b64_raw and b64_raw.startswith("data:"):
            b64_raw = b64_raw.split(",", 1)[1]
        try:
            raw = base64.b64decode(b64_raw, validate=True)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid base64 payload: {exc}"})
            return
        if not raw:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Empty file payload"})
            return

        pdir = self.store.project_dir(project_id)
        dest = pdir / "work" / "rig_tripo_vrm.fbx"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)

        try:
            updated = self.store.register_asset(
                project_id,
                "rig_tripo_vrm",
                dest,
                source_meta={"stage": "manual_rig_fbx", "original_filename": filename},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return

        assets = updated.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "path": dest.relative_to(pdir).as_posix(),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, assets),
            },
        )

    def _handle_rig_build_vrm(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        char_blend = pdir / "work" / "character.blend"
        rig_meta = pdir / "work" / "rig_input_meta.json"
        rig_fbx = self._resolve_rig_fbx_path(pdir, assets)
        if not char_blend.is_file():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "缺少 work/character.blend，请先完成第 4 页组装。"})
            return
        if not rig_meta.is_file():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "缺少 work/rig_input_meta.json，请先导出无发绑骨体。"})
            return
        if not rig_fbx or not rig_fbx.is_file():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "尚未找到骨骼 FBX (work/rig_tripo_vrm.fbx)。"})
            return
        if not DONOR_VRM_BLEND.is_file():
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"缺少 CC0 素体权重文件：{DONOR_VRM_BLEND}"})
            return

        rigged_blend = pdir / "work" / "character_rigged.blend"
        weight_report = pdir / "work" / "rig_weight_report.json"
        qa_pose = pdir / "work" / "rig_pose_qa_4panel.png"
        cmd_transfer = [
            *self._blender_script_command(RIG_WEIGHT_SCRIPT),
            "transfer",
            "--character-blend",
            str(char_blend),
            "--rig-fbx",
            str(rig_fbx),
            "--rig-meta-json",
            str(rig_meta),
            "--donor-blend",
            str(DONOR_VRM_BLEND),
            "--out-blend",
            str(rigged_blend),
            "--out-report-json",
            str(weight_report),
            "--qa-pose-png",
            str(qa_pose),
        ]
        proc_tr = subprocess.run(cmd_transfer, capture_output=True, text=True, check=False)
        if proc_tr.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 权重传递失败 (exit {proc_tr.returncode})", "detail": proc_tr.stderr[-1200:]},
            )
            return

        vrm_ready_blend = pdir / "work" / "character_vrm_ready.blend"
        out_vrm = pdir / "exports" / "avatar_preview.vrm"
        springs_json = pdir / "work" / "springs.json"
        check_json = pdir / "work" / "vrm_preview_check.json"
        qa_springs = pdir / "work" / "springbone_chains_4view.png"
        vrm_name = f"{proj.get('name') or project_id} (Preview)"
        cmd_sb = [
            *self._blender_script_command(SPRINGS_VRM_SCRIPT),
            "--blend",
            str(rigged_blend),
            "--out-blend",
            str(vrm_ready_blend),
            "--out-vrm",
            str(out_vrm),
            "--out-springs-json",
            str(springs_json),
            "--out-vrm-check-json",
            str(check_json),
            "--out-qa-image",
            str(qa_springs),
            "--vrm-name",
            vrm_name,
        ]
        proc_sb = subprocess.run(cmd_sb, capture_output=True, text=True, check=False)
        if proc_sb.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender SpringBone 与预演 VRM 导出失败 (exit {proc_sb.returncode})", "detail": proc_sb.stderr[-1200:]},
            )
            return

        try:
            u1 = self.store.register_asset(
                project_id,
                "work_character_vrm_ready",
                vrm_ready_blend,
                source_meta={"stage": "rig_and_springbone"},
                expected_revision=expected_rev,
            )
            updated = self.store.register_asset(
                project_id,
                "export_avatar_preview",
                out_vrm,
                source_meta={"stage": "preview_vrm"},
                expected_revision=int(u1["revision"]),
            )
        except RevisionConflictError as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return

        new_assets = updated.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "project": updated,
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, new_assets),
                "files": self._build_files_payload(pdir, project_id, new_assets),
            },
        )

    def _handle_expressions_agent_bundle(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        stage56 = self._build_stage56_payload(pdir, project_id, assets)
        notes = str(body.get("notes") or "").strip()
        profile = references.load_character_profile(pdir)
        prof_block = references.format_profile_for_prompt(
            profile,
            focus_role="head",
            include_grouping=False,
            heading="## 当前角色头部与神态特征档案（自动注入，来自 work/character_profile.json）",
        )
        notes_block = f"\n## 用户补充观察与要求\n{notes}\n" if notes else ""

        work = f"projects/{project_id}/work"
        blend = f"{work}/character_vrm_ready.blend"
        vrm = f"projects/{project_id}/exports/avatar_preview.vrm"
        check = f"{work}/vrm_preview_check.json"
        instruction = (
            f"# 阶段 6 · VRM 1.0 表情制作（{project_id} · rev {proj['revision']}）\n"
            f"- 绑骨场景 `{blend}`（{'就绪' if stage56['vrm_ready_blend_exists'] else '需先完成第 5 页绑骨物理'}）\n"
            "- 制作流程见 `.agents/skills/vrm-facial-expressions/SKILL.md`。\n"
            f"{notes_block}{prof_block}\n"
            "按当前 `Tex_head` 和虹膜包围盒定位眼睑与口唇。睁眼到闭眼沿用原上眼线网格和 UV，保留眼尾形状。\n"
            "首次制作按眼白、表情、眼睑精修的顺序保留三份备份。已有表情的局部修改在当前版本副本上进行，保留 Shape Keys 和 VRM 绑定。\n\n"
            "1. 检查眼白与虹膜的深度。需要修复独立眼白时，去掉 `--inspect-only`，用 `--backup-blend` 保存 "
            f"`{work}/character_vrm_pre_eye_fix.blend` 并核对修复结果。\n"
            f"   `BLENDER --background --python blender/fix_eye_sclera.py -- --blend {blend} --inspect-only "
            f"--out-report-json {work}/qa_eye_depth_before.json`\n"
            "2. 首次制作从通过验收的眼白基线生成 13 个表情、预览 VRM 和表情图。全量重做时先恢复对应基线。\n"
            f"   `BLENDER --background --python blender/expressions_vrm.py -- --blend {blend} "
            f"--backup-blend {work}/character_vrm_pre_expressions.blend --out-vrm {vrm} "
            f"--out-vrm-check-json {check} --out-qa-image {work}/expressions_13_grid.png`\n"
            "3. 需要精修眼睑时，从表情制作后的基线运行。\n"
            f"   `BLENDER --background --python blender/fix_eyelid_curtain.py -- --blend {blend} "
            f"--backup-blend {work}/character_vrm_pre_eyelid_fix.blend --out-vrm {vrm} "
            f"--out-vrm-check-json {check} --out-qa-after {work}/qa_eyelid_after.png`\n\n"
            "在第 6 页从正面和两侧拖动眨眼，检查眼线贴合、全闭覆盖、笑眼和五种口型，核对导出的 13 个表情绑定。"
            "遇到视觉缺陷或历史旧资产迁移时，查阅 `.agents/skills/vrm-facial-expressions/references/eye-eyelid-polish.md` 对应章节。\n"
            "验收后登记 `work_character_vrm_ready` 和 `export_avatar_preview`，每次带上 `--expected-revision`，冲突时先同步项目状态。"
        )
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "agent_workflow": True,
                "project_id": project_id,
                "revision": proj["revision"],
                "agent_instruction": instruction,
            },
        )

    def _handle_expressions_build(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        project, _ = loaded

        pdir = self.store.project_dir(project_id)
        vrm_ready = pdir / "work" / "character_vrm_ready.blend"
        pre_backup = pdir / "work" / "character_vrm_pre_expressions.blend"
        if not vrm_ready.is_file() and not pre_backup.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未生成 work/character_vrm_ready.blend，请先完成第 5 页「绑骨物理」装配。"},
            )
            return

        out_vrm = pdir / "exports" / "avatar_preview.vrm"
        check_json = pdir / "work" / "vrm_preview_check.json"
        qa_grid = pdir / "work" / "expressions_13_grid.png"
        try:
            with tempfile.TemporaryDirectory(dir=pdir, prefix=".expressions-") as tmp, ExitStack() as cleanup:
                staging = Path(tmp)
                # Blender resolves // paths relative to the open blend. Keep the copy beside the original.
                blend = vrm_ready.with_name(f"{staging.name}.blend")
                cleanup.callback(blend.unlink, missing_ok=True)
                cleanup.callback(Path(f"{blend}1").unlink, missing_ok=True)
                outputs = {
                    vrm_ready: blend,
                    out_vrm: staging / out_vrm.name,
                    check_json: staging / check_json.name,
                }
                baseline = pre_backup if pre_backup.is_file() else vrm_ready
                shutil.copy2(baseline, blend)
                if baseline == vrm_ready:
                    outputs[pre_backup] = staging / pre_backup.name
                    shutil.copy2(blend, outputs[pre_backup])

                cmd = [
                    *self._blender_script_command(EXPRESSIONS_VRM_SCRIPT),
                    "--blend", str(blend),
                    "--out-vrm", str(outputs[out_vrm]),
                    "--out-vrm-check-json", str(outputs[check_json]),
                    "--out-qa-image", str(staging / qa_grid.name),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if proc.returncode:
                    raise subprocess.CalledProcessError(proc.returncode, cmd, proc.stdout, proc.stderr)
                if not outputs[out_vrm].is_file() or not outputs[out_vrm].stat().st_size:
                    raise ValueError("Blender 未生成新的预览 VRM")
                if not outputs[check_json].is_file():
                    raise ValueError("Blender 未生成新的 VRM 检查报告")
                report = json.loads(outputs[check_json].read_text(encoding="utf-8"))
                if not isinstance(report, dict):
                    raise ValueError("Blender 未生成有效的 VRM 检查报告")
                report["vrm_path"] = str(out_vrm)
                outputs[check_json].write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
                if (staging / qa_grid.name).is_file():
                    outputs[qa_grid] = staging / qa_grid.name
                updated = self._publish_expression_build(project, staging, outputs, blend, outputs[out_vrm])
        except subprocess.CalledProcessError as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "error": f"Blender 生成 13 套表情失败 (exit {exc.returncode})",
                    "detail": (exc.stderr or exc.stdout or "")[-1200:],
                },
            )
            return
        except RevisionConflictError as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        except (OSError, ValueError) as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"生成或保存表情预览失败：{exc}"})
            return

        new_assets = updated.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "project": updated,
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, new_assets),
                "files": self._build_files_payload(pdir, project_id, new_assets),
            },
        )

    def _publish_expression_build(
        self, project: Dict[str, Any], staging: Path, outputs: Dict[Path, Path], blend: Path, vrm: Path
    ) -> Dict[str, Any]:
        # Prepare both slot copies and their manifest together. Neither registration is visible on its own.
        project_id = project["id"]
        pdir = self.store.project_dir(project_id)
        staged_store = ProjectStore(staging / "registry")
        manifest = staged_store.manifest_path(project_id)
        manifest.parent.mkdir()
        manifest.write_text(json.dumps(project), encoding="utf-8")
        updated = project
        for slot, source, stage in (
            ("work_character_vrm_ready", blend, "expressions_13"),
            ("export_avatar_preview", vrm, "preview_vrm_with_expressions"),
        ):
            updated = staged_store.register_asset(
                project_id, slot, source, source_meta={"stage": stage}, expected_revision=updated["revision"]
            )
            rel = updated["assets"][slot]["path"]
            outputs[pdir / rel] = manifest.parent / rel

        # Keep a rollback link to each previous file until the manifest swap succeeds.
        with self.server.expression_publish_lock, ExitStack() as rollback:
            self.store._assert_revision(self.store.get_project(project_id), project["revision"])
            for index, (dest, source) in enumerate(outputs.items()):
                if dest.exists():
                    previous = staging / f"previous-{index}"
                    try:
                        os.link(dest, previous)
                    except OSError:
                        shutil.copy2(dest, previous)
                    source.replace(dest)
                    rollback.callback(previous.replace, dest)
                else:
                    source.replace(dest)
                    rollback.callback(dest.unlink, missing_ok=True)
            self.store._assert_revision(self.store.get_project(project_id), project["revision"])
            manifest.replace(self.store.manifest_path(project_id))
            rollback.pop_all()
        return updated

    def _handle_submit_job(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, _ = loaded

        stage = str(body.get("stage") or "candidates").strip()
        provider = str(body.get("provider") or proj.get("default_provider") or "tokenhub").strip()
        model = str(body.get("model") or ("tripo3d-v3.1-fast" if provider == "tokenhub" else "v3.1-20260211")).strip()
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        confirmed = bool(body.get("confirmed", False))

        pstatus = self.settings_store.inspect_providers()
        if provider not in pstatus or "3d" not in pstatus[provider]["capabilities"]:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported 3D job provider: {provider!r}"})
            return
        prov_info = pstatus[provider]
        cli_cmd = (
            f"python3 -m server.cli job-submit --id {project_id} --stage {stage} "
            f"--provider {provider} --model {model} --params-json '{json.dumps(params, ensure_ascii=False)}' --confirmed"
        )
        if not confirmed:
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "project_id": project_id,
                    "revision": proj["revision"],
                    "input_revision": proj["revision"],
                    "stage": stage,
                    "provider": provider,
                    "provider_configured": bool(prov_info["configured"]),
                    "model": model,
                    "params": params,
                    "cli_command": cli_cmd,
                },
            )
            return

        if provider in ("manual_web", "tripo_web_cn", "tripo_web_global"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": f"{provider} 模式（Tripo 网页端 4 选 1 省积分 / 手动工作流）无需远端 API 扣费，请在生成后拖入批量导入区。"
                },
            )
            return
        if not prov_info["configured"]:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 缺少凭据，请配置环境变量 {prov_info['env_var']} 后再真实提交。"},
            )
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            if provider == "tokenhub":
                client = TokenHubClient(api_key=resolved_key, base_url=resolved_base or None)
                if stage in ("candidates", "generation"):
                    resp = client.submit_generation(model=model, **params)
                elif stage == "retopology":
                    resp = client.submit_retopology(**params)
                elif stage == "texture":
                    resp = client.submit_texture(**params)
                elif stage == "format":
                    resp = client.submit_format(**params)
                elif stage == "rig_check":
                    resp = client.submit_rig_check(**params)
                elif stage == "rig":
                    resp = client.submit_rig(**params)
                else:
                    raise ValueError(f"Unsupported TokenHub stage: {stage}")
                task_id = str(resp.get("id") or (resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            else:
                region = "global" if provider == "tripo_global" else "cn"
                client_v3 = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
                if stage in ("candidates", "generation"):
                    resp = client_v3.submit_multiview(**{**params, "model": model})
                elif stage == "segment":
                    resp = client_v3.submit_segment(**params)
                elif stage == "uv":
                    resp = client_v3.submit_uv(**params)
                elif stage == "texture":
                    resp = client_v3.submit_texture(**params)
                elif stage == "rig_check":
                    resp = client_v3.submit_rig_check(**params)
                elif stage == "rig":
                    resp = client_v3.submit_rig(**params)
                else:
                    raise ValueError(f"Unsupported Tripo v3 stage: {stage}")
                task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            if not task_id:
                raise RuntimeError("Provider response missing task id")
            job = self.store.record_job_submitted(
                project_id=project_id,
                stage=stage,
                provider=provider,
                model=model,
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params=params,
                expected_revision=proj["revision"],
            )
            updated = self.store.get_project(project_id)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "dry_run": False, "confirmed": True, "job": job, "revision": updated["revision"]},
        )

    @staticmethod
    def _extract_image_urls(mode: str, target_slot: str, output: Dict[str, Any]) -> Dict[str, str]:
        """Extract slot -> remote URL mapping from Tripo v3 single-image or multiview outputs."""
        def _url_val(val: Any) -> Optional[str]:
            if isinstance(val, str) and val.startswith("http"):
                return val
            if isinstance(val, dict):
                u = val.get("url")
                if isinstance(u, str) and u.startswith("http"):
                    return u
            return None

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
                    for k in keys:
                        u = _url_val(mv.get(k))
                        if u:
                            urls[f"{prefix}_{view_name}"] = u
                            break
            if urls:
                return urls

        for key in ("generated_image_url", "image_url", "generated_image", "url", "image", "output_url"):
            u = _url_val(output.get(key))
            if u:
                return {target_slot: u}
        return {}

    @staticmethod
    def _detect_image_suffix(downloaded: Path, remote_url: str) -> str:
        head = downloaded.read_bytes()[:16]
        if head.startswith(b"\x89PNG"):
            return ".png"
        if head.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            return ".webp"
        ext = Path(urllib.parse.urlparse(remote_url).path).suffix.lower()
        return ext if ext in (".png", ".jpg", ".jpeg", ".webp") else ".png"

    @local_endpoint()
    def _handle_profile_extract_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return references.profile_extract_bundle(self.store, project_id, body)

    @local_endpoint()
    def _handle_save_character_profile(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return references.save_character_profile(self.store, project_id, body)

    @local_endpoint()
    def _handle_save_view_prefs(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return references.save_view_prefs(self.store, project_id, body)

    @local_endpoint()
    def _handle_save_ref_prompts(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return references.save_ref_prompts(self.store, project_id, body)

    def _handle_generate_image(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, _ = loaded

        provider = str(body.get("provider") or "tripo_cn").strip()
        if provider not in ALLOWED_IMAGE_PROVIDERS:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"不支持的生图渠道: {provider!r}"},
            )
            return

        mode = str(body.get("mode") or "image_to_image").strip()
        if mode not in ("text_to_image", "image_to_image", "image_to_multiview"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported image generation mode: {mode!r}"})
            return
        provider_label = {"gemini": "Gemini", "openai": "OpenAI GPT Image"}.get(provider)
        if provider_label and mode == "image_to_multiview":
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"{provider_label} 渠道单次生成 1 张视图，请选择「图生图 / 拆视图」逐张生成，或切换到 Tripo v3 使用四视图衍生。"},
            )
            return

        if provider == "gemini":
            default_model = "gemini-2.5-flash-image"
        elif provider == "openai":
            default_model = DEFAULT_OPENAI_IMAGE_MODEL
        elif provider == "manual_web":
            default_model = "agent-workflow"
        else:
            default_model = "seedream_v5" if mode != "image_to_multiview" else ""

        raw_model = body.get("model", default_model)
        model = str(raw_model if raw_model is not None else default_model).strip()
        default_target = "head" if mode == "image_to_multiview" else "head_front"
        target_slot = str(body.get("target_slot") or default_target).strip()
        if not SAFE_SLOT_RE.match(target_slot):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid target_slot: {target_slot!r}"})
            return

        raw_sources = body.get("source_slots")
        if raw_sources is None and body.get("source_slot"):
            raw_sources = [body.get("source_slot")]
        source_slots = [str(s).strip() for s in (raw_sources or []) if str(s).strip()]
        prompt = str(body.get("prompt") or "").strip()
        negative_prompt = str(body.get("negative_prompt") or "").strip() or None
        aspect_ratio = str(body.get("aspect_ratio") or "3:4").strip() or None
        confirmed = bool(body.get("confirmed", False))
        openai_preview = {}
        if provider == "openai":
            if not isinstance(raw_model, str) or not model or not all(c.isprintable() and not c.isspace() for c in model):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请输入有效的 GPT Image 模型 ID。"})
                return
            if len(source_slots) > 16 or len(prompt) > 32000:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "GPT Image 最多支持 16 张参考图和 32000 字符的提示词。"})
                return
            confirmed = body.get("confirmed") is True
            if confirmed and body.get("expected_revision") is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "提交 GPT Image 任务须提供 expected_revision。"})
                return
            sizes = {
                "1:1": "1024x1024", "3:4": "1024x1536", "2:3": "1024x1536",
                "4:3": "1536x1024", "3:2": "1536x1024", "auto": "auto",
            }
            size = sizes.get("4:3" if target_slot == "concept_three_view" and not body.get("aspect_ratio") else aspect_ratio)
            if size is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "GPT Image 支持方形、横版、竖版或自动尺寸。"})
                return
            openai_preview = {
                "endpoint": "/v1/images/edits" if mode == "image_to_image" else "/v1/images/generations",
                "size": size,
            }

        if provider != "manual_web" and mode in ("text_to_image", "image_to_image") and not prompt:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请填写生图提示词 (prompt)"})
            return
        if mode in ("image_to_image", "image_to_multiview") and not source_slots:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"{mode} 模式必须指定至少 1 张参考底图"})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        source_paths: List[Path] = []
        source_rels: List[str] = []
        for slot in source_slots:
            if not SAFE_SLOT_RE.match(slot):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid source slot: {slot!r}"})
                return
            rel = self._find_image_rel(pdir, assets, slot)
            if not rel:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"参考图槽位 {slot!r} 不存在或尚未上传"})
                return
            source_paths.append(pdir / rel)
            source_rels.append(rel)

        prov_info = self.settings_store.inspect_providers().get(provider, {})
        target_desc = (
            f"{target_slot}_{{front,left,back,right}}" if mode == "image_to_multiview" else target_slot
        )
        if not confirmed:
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": True,
                    "confirmed": False,
                    "project_id": project_id,
                    "revision": proj["revision"],
                    "provider": provider,
                    "provider_configured": bool(prov_info.get("configured")),
                    "mode": mode,
                    "model": model or "(默认)",
                    "target_slot": target_slot,
                    "target_description": target_desc,
                    "source_slots": source_slots,
                    "prompt": prompt,
                    "estimated_tasks": 1 if provider != "manual_web" else 0,
                    **openai_preview,
                },
            )
            return

        if mode != "image_to_multiview" and prompt:
            references.update_ref_prompts_file(pdir, {target_slot: prompt})

        if provider == "manual_web":
            src_lines = "\n".join(
                f"- `{s}`: `projects/{project_id}/{r}`" for s, r in zip(source_slots, source_rels)
            ) or "- （纯文本从零生成，无需参考底图）"
            if mode == "image_to_multiview":
                slots = [f"{target_slot}_{view}" for view in ("front", "left", "back", "right")]
                slot_labels = ", ".join(f"`{slot}`" for slot in slots)
                task = (
                    "请根据上方参考图生成并登记全部四张正交白底参考图，"
                    f"分别保存为独立图片，按正面、左侧、背面、右侧对应 {slot_labels}。"
                    "左右以角色自身为准。"
                )
                commands = "\n".join(
                    f'python3 -m server.cli asset-register --id {project_id} --slot {slot} '
                    f'--file "<{slot} 生成图路径>" --expected-revision <当前版本号>'
                    for slot in slots
                )
                reg_hint = (
                    f"首次登记前读取项目当前版本号，确认与任务包的 rev {proj['revision']} 一致。"
                    "每登记一张后使用返回的 revision 作为下一张的版本号。"
                    "遇到版本冲突时停止写入并同步最新状态。\n\n"
                    f"```sh\n{commands}\n```"
                )
            else:
                task = ""
                reg_hint = (
                    f"python3 -m server.cli asset-register --id {project_id} "
                    f"--slot {target_slot} --file <生成图路径>"
                )
            prompt_text = "\n\n".join(filter(None, (task, prompt))) or "（请按对应视图生成正交白底参考图）"
            focus_role = "body" if target_slot.startswith("body") else ("head" if target_slot.startswith("head") else "all")
            profile = references.load_character_profile(pdir)
            prof_block = references.format_profile_for_prompt(profile, focus_role=focus_role, heading="## 角色特征档案（自动注入）")
            instruction = (
                f"# Agent / 手动生图任务包 ({project_id})\n"
                f"- 目标槽位: `{target_desc}`\n"
                f"- 生图模式: `{mode}`\n"
                f"- 参考底图:\n{src_lines}\n"
                f"{prof_block}\n"
                f"## 提示词 (Prompt)\n{prompt_text}\n\n"
                f"## 完成后登记命令（或直接在网页上传图片）\n{reg_hint}"
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": False,
                    "agent_workflow": True,
                    "provider": provider,
                    "target_slot": target_slot,
                    "target_description": target_desc,
                    "agent_instruction": instruction,
                    "revision": proj["revision"],
                },
            )
            return

        if not prov_info.get("configured"):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥文件路径或环境变量。"},
            )
            return

        if provider == "openai":
            self._handle_openai_image(proj, pdir, mode, model, target_slot, source_slots, source_paths, prompt, size)
            return

        if provider == "gemini":
            tmp_raw: Optional[Path] = None
            try:
                resolved_key = self.settings_store.resolve_provider_key("gemini")
                resolved_base = self.settings_store.resolve_provider_base_url("gemini")
                g_client = GeminiImageClient(api_key=resolved_key, base_url=resolved_base or None)
                img_bytes, mime_type, resp_text = g_client.generate_image(
                    prompt=prompt,
                    reference_paths=source_paths if mode == "image_to_image" else [],
                    model=model or "gemini-2.5-flash-image",
                    aspect_ratio=aspect_ratio,
                )
                ext = ".png"
                if "jpeg" in mime_type or "jpg" in mime_type or img_bytes[:3] == b"\xff\xd8\xff":
                    ext = ".jpg"
                elif "webp" in mime_type or (img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP"):
                    ext = ".webp"
                tmp_dir = pdir / "work"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=ext, delete=False) as tf:
                    tf.write(img_bytes)
                    tmp_raw = Path(tf.name)

                job = self.store.record_job_submitted(
                    project_id=project_id,
                    stage=f"image_{mode}",
                    provider="gemini",
                    model=model or "gemini-2.5-flash-image",
                    provider_task_id=f"gemini_{int(time.time())}",
                    input_revision=proj["revision"],
                    params={
                        "mode": mode,
                        "target_slot": target_slot,
                        "source_slots": source_slots,
                        "prompt": prompt,
                    },
                    expected_revision=proj["revision"],
                )
                proj_after = self.store.register_asset(
                    project_id,
                    target_slot,
                    tmp_raw,
                    source_meta={
                        "provider": "gemini",
                        "model": model or "gemini-2.5-flash-image",
                        "mode": mode,
                        "job_id": job["job_id"],
                    },
                )
                rel_saved = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
                updated_job = self.store.update_job(
                    project_id,
                    job["job_id"],
                    status="success",
                    output={"_downloaded_slots": {target_slot: rel_saved}, "text": resp_text},
                )
                latest_proj = self.store.get_project(project_id)
                latest_assets = latest_proj.get("assets") or {}
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            finally:
                if tmp_raw is not None and tmp_raw.exists():
                    tmp_raw.unlink(missing_ok=True)

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "dry_run": False,
                    "confirmed": True,
                    "completed": True,
                    "status": "success",
                    "job": updated_job,
                    "downloaded_slots": {target_slot: rel_saved},
                    "revision": latest_proj["revision"],
                    "reference_images": self._build_reference_images_payload(pdir, project_id, latest_assets),
                    "files": self._build_files_payload(pdir, project_id, latest_assets),
                },
            )
            return

        region = "global" if provider == "tripo_global" else "cn"
        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            client = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
            uploaded_tokens = [client.upload_file(sp) for sp in source_paths]

            if mode == "text_to_image":
                resp = client.submit_text_to_image(
                    prompt=prompt,
                    model=model or "seedream_v5",
                    negative_prompt=negative_prompt,
                    aspect_ratio=aspect_ratio,
                )
            elif mode == "image_to_image":
                resp = client.submit_image_to_image(
                    prompt=prompt,
                    input=uploaded_tokens[0] if len(uploaded_tokens) == 1 else None,
                    inputs=uploaded_tokens if len(uploaded_tokens) > 1 else None,
                    model=model or "seedream_v5",
                )
            else:
                resp = client.submit_image_to_multiview(
                    input=uploaded_tokens[0],
                    model=model or None,
                )

            task_id = str((resp.get("data") or {}).get("task_id") or resp.get("task_id") or "")
            if not task_id:
                raise RuntimeError(f"Tripo response missing task_id: {resp}")

            job = self.store.record_job_submitted(
                project_id=project_id,
                stage=f"image_{mode}",
                provider=provider,
                model=model or "tripo-v3-default",
                provider_task_id=task_id,
                input_revision=proj["revision"],
                params={
                    "mode": mode,
                    "target_slot": target_slot,
                    "source_slots": source_slots,
                    "prompt": prompt,
                },
                expected_revision=proj["revision"],
            )
            updated = self.store.get_project(project_id)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "dry_run": False,
                "confirmed": True,
                "job": job,
                "revision": updated["revision"],
            },
        )

    def _handle_openai_image(
        self, proj: Dict[str, Any], pdir: Path, mode: str, model: str, target_slot: str,
        source_slots: List[str], source_paths: List[Path], prompt: str, size: str,
    ) -> None:
        project_id = proj["id"]
        revision = proj["revision"]
        client_request_id = uuid.uuid4().hex
        saved_image = None
        try:
            client = OpenAIImageClient(
                api_key=self.settings_store.resolve_provider_key("openai"),
                base_url=self.settings_store.resolve_provider_base_url("openai"),
            )
            request = client.build_request(
                prompt, model, size, source_paths if mode == "image_to_image" else [], client_request_id,
            )
            with self.server.openai_image_submit_lock:
                job = self.store.record_job_submitted(
                    project_id, f"image_{mode}", "openai", model, "", revision,
                    {"mode": mode, "target_slot": target_slot, "source_slots": source_slots,
                     "prompt": prompt, "size": size, "client_request_id": client_request_id},
                    expected_revision=revision,
                )
            revision += 1
            try:
                image, provider_request_id = client.generate(request)
            except (OSError, ValueError) as exc:
                # Images API has no result lookup endpoint. A lost response can still be billable.
                status = "failed" if isinstance(exc, urllib.error.HTTPError) and exc.code < 500 else "unknown"
                message = f"OpenAI Images API 返回 HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else "未收到可用的 OpenAI 图像"
                if status == "unknown":
                    message += "。请求结果未确认，请先根据请求 ID 核对后再重新提交。"
                self.store.update_job(
                    project_id, job["job_id"], status, error=message, expected_revision=revision,
                    provider_task_id=exc.headers.get("x-request-id", "") if isinstance(exc, urllib.error.HTTPError) and exc.headers else None,
                )
                self._send_json(HTTPStatus.BAD_GATEWAY, {
                    "error": message, "job_id": job["job_id"], "client_request_id": client_request_id,
                    "revision": revision + 1,
                })
                return

            saved_image = f"work/{job['job_id']}.png"
            image_path = pdir / saved_image
            image_path.parent.mkdir(parents=True, exist_ok=True)
            image_path.write_bytes(image)
            self.store.update_job(
                project_id, job["job_id"], "downloaded", output={"pending_asset": saved_image},
                expected_revision=revision, provider_task_id=provider_request_id,
            )
            revision += 1
            updated = self.store.register_asset(
                project_id, target_slot, image_path,
                source_meta={"provider": "openai", "model": model, "mode": mode, "job_id": job["job_id"]},
                expected_revision=revision,
            )
            assets = updated["assets"]
            downloaded = {target_slot: assets[target_slot]["path"]}
            job = self.store.update_job(
                project_id, job["job_id"], "success", output={"_downloaded_slots": downloaded},
                expected_revision=updated["revision"],
            )
            image_path.unlink(missing_ok=True)
        except RevisionConflictError as exc:
            self._send_json(HTTPStatus.CONFLICT, {
                "error": str(exc) + (f"。生成图已保存到 {saved_image}，可从网页上传登记。" if saved_image else ""),
                "current_revision": self.store.get_project(project_id)["revision"],
            })
            return
        except (OSError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc), "revision": revision})
            return

        self._send_json(HTTPStatus.OK, {
            "ok": True, "confirmed": True, "completed": True, "status": "success", "job": job,
            "downloaded_slots": downloaded, "revision": updated["revision"] + 1,
            "reference_images": self._build_reference_images_payload(pdir, project_id, assets),
            "files": self._build_files_payload(pdir, project_id, assets),
        })

    def _handle_sync_job(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        job_id = str(body.get("job_id") or "").strip()
        if not job_id or job_id not in (proj.get("jobs") or {}):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Job {job_id!r} not found"})
            return
        auto_download = bool(body.get("auto_download", True))
        job = proj["jobs"][job_id]
        provider = job["provider"]
        task_id = job["provider_task_id"]
        if provider == "openai":
            self._send_json(HTTPStatus.OK, {
                "ok": True, "job": job, "status": job["status"], "revision": proj["revision"],
                "downloaded_slots": job["output"].get("_downloaded_slots", {}),
            })
            return

        try:
            resolved_key = self.settings_store.resolve_provider_key(provider)
            resolved_base = self.settings_store.resolve_provider_base_url(provider)
            if provider == "tokenhub":
                th_client = TokenHubClient(api_key=resolved_key, base_url=resolved_base or None)
                resp = th_client.query_task(job["model"], task_id)
                status = str(resp.get("status") or (resp.get("data") or {}).get("status") or "unknown")
                progress = int(resp.get("progress") or (resp.get("data") or {}).get("progress") or 0)
                output = resp.get("output") or (resp.get("data") or {}).get("output") or {}
            elif provider in ("tripo_cn", "tripo_global"):
                region = "global" if provider == "tripo_global" else "cn"
                v3_client = TripoV3Client(api_key=resolved_key, region=region, base_url=resolved_base or None)
                resp = v3_client.query_task(task_id)
                data = resp.get("data") or {}
                status = str(data.get("status") or resp.get("status") or "unknown")
                progress = int(data.get("progress") or (100 if status == "success" else 0))
                output = data.get("output") or {}
            else:
                raise ValueError(f"Unsupported provider for sync: {provider!r}")
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if not isinstance(output, dict):
            output = {"raw": output}
        updated_job = self.store.update_job(project_id, job_id, status=status, output=output)

        downloaded_slots: Dict[str, str] = {}
        pdir = self.store.project_dir(project_id)
        already_downloaded = isinstance(output.get("_downloaded_slots"), dict) and bool(output["_downloaded_slots"])

        if (
            auto_download
            and status == "success"
            and str(job.get("stage", "")).startswith("image_")
            and not already_downloaded
        ):
            params = job.get("params") or {}
            mode = str(params.get("mode") or job["stage"].removeprefix("image_"))
            target_slot = str(params.get("target_slot") or "head_front")
            url_map = self._extract_image_urls(mode, target_slot, output)
            tmp_dir = pdir / "work"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            for slot, remote_url in url_map.items():
                if not SAFE_SLOT_RE.match(slot):
                    continue
                tmp_raw: Optional[Path] = None
                tmp_typed: Optional[Path] = None
                try:
                    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".bin", delete=False) as tf:
                        tmp_raw = Path(tf.name)
                    TripoV3Client.download_file(remote_url, tmp_raw)
                    real_ext = self._detect_image_suffix(tmp_raw, remote_url)
                    tmp_typed = tmp_raw.with_suffix(real_ext)
                    os.replace(tmp_raw, tmp_typed)
                    tmp_raw = None
                    proj_after = self.store.register_asset(
                        project_id,
                        slot,
                        tmp_typed,
                        source_meta={
                            "provider": provider,
                            "model": job.get("model"),
                            "mode": mode,
                            "provider_task_id": task_id,
                            "job_id": job_id,
                        },
                    )
                    downloaded_slots[slot] = (proj_after.get("assets") or {}).get(slot, {}).get("path", "")
                finally:
                    if tmp_raw is not None and tmp_raw.exists():
                        tmp_raw.unlink(missing_ok=True)
                    if tmp_typed is not None and tmp_typed.exists():
                        tmp_typed.unlink(missing_ok=True)

            if downloaded_slots:
                updated_job = self.store.update_job(
                    project_id,
                    job_id,
                    status=status,
                    output={**output, "_downloaded_slots": downloaded_slots},
                )

        if (
            auto_download
            and status == "success"
            and str(job.get("stage", "")) in ("candidates", "generation")
            and not already_downloaded
        ):
            params = job.get("params") or {}
            role = str(params.get("role") or "head")
            target_slot = str(params.get("target_slot") or candidates.next_candidate_slot(pdir, proj.get("assets") or {}, role))
            model_url = self._extract_first_url(
                output, ("model_url", "pbr_model", "model", "base_model", "fbx_url", "glb_url")
            )
            preview_url = self._extract_first_url(output, ("rendered_image_url", "rendered_image"))
            if model_url and SAFE_SLOT_RE.match(target_slot):
                tmp_dir = pdir / "work"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp_raw: Optional[Path] = None
                tmp_typed: Optional[Path] = None
                try:
                    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".bin", delete=False) as tf:
                        tmp_raw = Path(tf.name)
                    TripoV3Client.download_file(model_url, tmp_raw)
                    real_ext = self._detect_model_suffix(tmp_raw, model_url, params)
                    tmp_typed = tmp_raw.with_suffix(real_ext)
                    os.replace(tmp_raw, tmp_typed)
                    tmp_raw = None
                    proj_after = self.store.register_asset(
                        project_id,
                        target_slot,
                        tmp_typed,
                        source_meta={
                            "role": role,
                            "provider": provider,
                            "model": job.get("model"),
                            "provider_task_id": task_id,
                            "job_id": job_id,
                        },
                    )
                    downloaded_slots[target_slot] = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
                finally:
                    if tmp_raw is not None and tmp_raw.exists():
                        tmp_raw.unlink(missing_ok=True)
                    if tmp_typed is not None and tmp_typed.exists():
                        tmp_typed.unlink(missing_ok=True)

                if preview_url:
                    cand_dir = pdir / "candidates"
                    cand_dir.mkdir(parents=True, exist_ok=True)
                    prev_tmp = cand_dir / f"{target_slot}_tripo_preview.png"
                    try:
                        TripoV3Client.download_file(preview_url, prev_tmp)
                    except Exception:
                        pass

                if downloaded_slots:
                    updated_job = self.store.update_job(
                        project_id,
                        job_id,
                        status=status,
                        output={**output, "_downloaded_slots": downloaded_slots},
                    )

        if (
            auto_download
            and status == "success"
            and str(job.get("stage", "")) == "segment"
            and not already_downloaded
        ):
            params = job.get("params") or {}
            role = str(params.get("role") or "head").strip().lower()
            target_slot = str(params.get("target_slot") or f"parts_{role}_segmented")
            seg_url = self._extract_first_url(
                output, ("model_url", "pbr_model", "model", "base_model", "glb_url", "segmented_model")
            )
            if seg_url and SAFE_SLOT_RE.match(target_slot):
                tmp_dir = pdir / "work"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp_raw = None
                tmp_typed = None
                try:
                    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".bin", delete=False) as tf:
                        tmp_raw = Path(tf.name)
                    TripoV3Client.download_file(seg_url, tmp_raw)
                    tmp_typed = tmp_raw.with_suffix(".glb")
                    os.replace(tmp_raw, tmp_typed)
                    tmp_raw = None
                    proj_after = self.store.register_asset(
                        project_id,
                        target_slot,
                        tmp_typed,
                        source_meta={
                            "role": role,
                            "provider": provider,
                            "model": job.get("model"),
                            "provider_task_id": task_id,
                            "job_id": job_id,
                        },
                    )
                    downloaded_slots[target_slot] = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
                finally:
                    if tmp_raw is not None and tmp_raw.exists():
                        tmp_raw.unlink(missing_ok=True)
                    if tmp_typed is not None and tmp_typed.exists():
                        tmp_typed.unlink(missing_ok=True)

                if downloaded_slots:
                    updated_job = self.store.update_job(
                        project_id,
                        job_id,
                        status=status,
                        output={**output, "_downloaded_slots": downloaded_slots},
                    )

        if (
            auto_download
            and status == "success"
            and str(job.get("stage", "")) in ("uv", "texture")
            and not already_downloaded
        ):
            params = job.get("params") or {}
            group = str(params.get("group") or "head").strip()
            stage_name = str(job.get("stage"))
            target_slot = str(params.get("target_slot") or f"{stage_name}_{group}_01")
            glb_url = self._extract_first_url(
                output, ("model_url", "pbr_model", "model", "base_model", "glb_url")
            )
            if glb_url and SAFE_SLOT_RE.match(target_slot):
                tmp_dir = pdir / "work"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp_raw = None
                tmp_typed = None
                try:
                    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".bin", delete=False) as tf:
                        tmp_raw = Path(tf.name)
                    TripoV3Client.download_file(glb_url, tmp_raw)
                    tmp_typed = tmp_raw.with_suffix(".glb")
                    os.replace(tmp_raw, tmp_typed)
                    tmp_raw = None
                    proj_after = self.store.register_asset(
                        project_id,
                        target_slot,
                        tmp_typed,
                        source_meta={
                            "group": group,
                            "stage": stage_name,
                            "provider": provider,
                            "model": job.get("model"),
                            "provider_task_id": task_id,
                            "job_id": job_id,
                        },
                    )
                    downloaded_slots[target_slot] = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
                finally:
                    if tmp_raw is not None and tmp_raw.exists():
                        tmp_raw.unlink(missing_ok=True)
                    if tmp_typed is not None and tmp_typed.exists():
                        tmp_typed.unlink(missing_ok=True)

                if downloaded_slots:
                    updated_job = self.store.update_job(
                        project_id,
                        job_id,
                        status=status,
                        output={**output, "_downloaded_slots": downloaded_slots},
                    )

        if (
            auto_download
            and status == "success"
            and str(job.get("stage", "")) == "rig"
            and not already_downloaded
        ):
            params = job.get("params") or {}
            target_slot = str(params.get("target_slot") or "rig_tripo_vrm")
            fbx_url = self._extract_first_url(
                output, ("fbx_url", "model_url", "model", "base_model", "rig_model")
            )
            if fbx_url and SAFE_SLOT_RE.match(target_slot):
                tmp_dir = pdir / "work"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                tmp_raw = None
                tmp_typed = None
                try:
                    with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=".bin", delete=False) as tf:
                        tmp_raw = Path(tf.name)
                    TripoV3Client.download_file(fbx_url, tmp_raw)
                    tmp_typed = tmp_raw.with_suffix(".fbx")
                    os.replace(tmp_raw, tmp_typed)
                    tmp_raw = None
                    proj_after = self.store.register_asset(
                        project_id,
                        target_slot,
                        tmp_typed,
                        source_meta={
                            "stage": "rig",
                            "provider": provider,
                            "model": job.get("model"),
                            "provider_task_id": task_id,
                            "job_id": job_id,
                        },
                    )
                    downloaded_slots[target_slot] = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
                finally:
                    if tmp_raw is not None and tmp_raw.exists():
                        tmp_raw.unlink(missing_ok=True)
                    if tmp_typed is not None and tmp_typed.exists():
                        tmp_typed.unlink(missing_ok=True)

                if downloaded_slots:
                    updated_job = self.store.update_job(
                        project_id,
                        job_id,
                        status=status,
                        output={**output, "_downloaded_slots": downloaded_slots},
                    )

        latest_proj = self.store.get_project(project_id)
        assets = latest_proj.get("assets") or {}
        selected = latest_proj.get("selected") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "job": updated_job,
                "status": status,
                "progress": progress,
                "downloaded_slots": downloaded_slots,
                "revision": latest_proj["revision"],
                "reference_images": self._build_reference_images_payload(pdir, project_id, assets),
                "candidates": self._build_candidates_payload(pdir, project_id, assets, selected),
                "part_groups_exported": self._build_exported_part_groups(pdir, project_id),
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir,
                    project_id,
                    assets,
                    latest_proj.get("groups") or {},
                ),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, assets),
                "files": self._build_files_payload(pdir, project_id, assets),
            },
        )

    def _handle_export_release(self, project_id: str) -> None:
        try:
            body = self._read_json_body()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        expected_rev = body.get("expected_revision")
        try:
            out = run_release_export(
                self.store,
                project_id,
                body,
                expected_revision=int(expected_rev) if expected_rev is not None else None,
                blender_bin=self.blender_bin,
            )
        except ProjectNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        except RevisionConflictError as exc:
            cur = self.store.get_project(project_id)
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "current_revision": cur["revision"]})
            return
        except (ValueError, FileNotFoundError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
            return

        proj = self.store.get_project(project_id)
        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        out["files"] = self._build_files_payload(pdir, project_id, assets)
        out["stage56_vrm"] = self._build_stage56_payload(pdir, project_id, assets)
        self._send_json(HTTPStatus.OK, out)

    @local_endpoint()
    def _handle_proportion_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.proportion_agent_bundle(self.store, project_id, body)

    @local_endpoint()
    def _handle_neck_fix_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.neck_fix_agent_bundle(self.store, project_id, body)

    @local_endpoint(object_body=False, conflict_revision=False)
    def _handle_apply_proportion(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.apply_proportion(self.store, project_id, body, self.blender_runner)


class ReusableThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Any,
        RequestHandlerClass: Any,
        store: ProjectStore,
        blender_bin: str,
        settings_store: Optional[SettingsStore] = None,
    ) -> None:
        self.store = store
        self.blender_bin = blender_bin
        self.blender_runner = BlenderRunner(lambda: self.blender_bin)
        self.settings_store = settings_store or SettingsStore()
        self.openai_image_submit_lock = threading.Lock()
        self.expression_publish_lock = threading.Lock()
        super().__init__(server_address, RequestHandlerClass)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Agent Character Creator local proportion studio web server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--projects-root", default=str(DEFAULT_PROJECTS_ROOT))
    parser.add_argument("--blender", default=None)
    args = parser.parse_args()

    store = ProjectStore(args.projects_root)
    blender_bin = find_blender_bin(args.blender)
    srv = ReusableThreadingServer((args.host, args.port), StudioHandler, store, blender_bin)
    print(f"Studio server listening on http://{args.host}:{args.port} (Blender: {blender_bin})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
