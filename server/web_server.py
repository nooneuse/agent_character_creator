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
from server.providers.openai_image import OpenAIImageClient
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.release_service import find_blender_bin, run_release_export
from server.services import ProjectResult, candidates, jobs, materials_and_assembly, parts, references
from server.settings_store import SettingsStore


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

    @property
    def provider_jobs(self) -> jobs.ProviderJobs:
        return jobs.ProviderJobs(self.store, self.settings_store, tokenhub=TokenHubClient, tripo=TripoV3Client)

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

    @local_endpoint()
    def _handle_generate_candidate(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return candidates.generate_candidate(self.provider_jobs, project_id, body)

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

    @local_endpoint()
    def _handle_segment_parts(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.segment_parts(self.provider_jobs, project_id, body)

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

    @local_endpoint()
    def _handle_run_texture_api(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return jobs.run_texture_api(self.provider_jobs, project_id, body)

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

    @local_endpoint()
    def _handle_rig_run_api(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return jobs.run_rig_api(self.provider_jobs, project_id, body)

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

    @local_endpoint()
    def _handle_submit_job(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return jobs.submit_job(self.provider_jobs, project_id, body)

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

    @local_endpoint()
    def _handle_generate_image(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = references.generate_image(
            self.provider_jobs, project_id, body, self.server.openai_image_submit_lock,
            gemini_factory=GeminiImageClient, openai_factory=OpenAIImageClient,
        )
        if isinstance(result, ProjectResult):
            return self._with_project_views(project_id, result, "reference_images", "files")
        return result

    @local_endpoint()
    def _handle_sync_job(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = jobs.sync_job(self.provider_jobs, project_id, body)
        if isinstance(result, ProjectResult):
            return self._with_project_views(
                project_id, result, "reference_images", "candidates", "part_groups_exported",
                "stage4_textures", "stage56_vrm", "files",
            )
        return result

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
