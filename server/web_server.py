# SPDX-License-Identifier: Apache-2.0
"""Lightweight local HTTP server for interactive 3D head-body proportion studio."""

from __future__ import annotations

import argparse
import base64
import io
import json
import mimetypes
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import uuid
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.project_store import ProjectNotFoundError, ProjectStore, RevisionConflictError
from server.providers.gemini_image import GeminiImageClient
from server.providers.openai_image import DEFAULT_MODEL as DEFAULT_OPENAI_IMAGE_MODEL
from server.providers.openai_image import MODELS as OPENAI_IMAGE_MODELS
from server.providers.openai_image import OpenAIImageClient
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.release_service import find_blender_bin, run_release_export
from server.settings_store import ALLOWED_IMAGE_PROVIDERS, ALLOWED_MODEL_PROVIDERS, SettingsStore


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROJECTS_ROOT = REPO_ROOT / "projects"
WEB_ROOT = REPO_ROOT / "web"
APPLY_SCRIPT = REPO_ROOT / "blender" / "apply_proportion.py"
ALIGN_SCRIPT = REPO_ROOT / "blender" / "align_views.py"
GROUP_PARTS_SCRIPT = REPO_ROOT / "blender" / "group_parts.py"
ASSEMBLE_SCRIPT = REPO_ROOT / "blender" / "assemble.py"
RENDER_PREVIEW_SCRIPT = REPO_ROOT / "blender" / "render_preview.py"
RIG_WEIGHT_SCRIPT = REPO_ROOT / "blender" / "rig_and_weight.py"
SPRINGS_VRM_SCRIPT = REPO_ROOT / "blender" / "springs_and_vrm.py"
EXPRESSIONS_VRM_SCRIPT = REPO_ROOT / "blender" / "expressions_vrm.py"
REAPPLY_MATERIALS_SCRIPT = REPO_ROOT / "blender" / "reapply_materials.py"
DONOR_VRM_BLEND = REPO_ROOT / "assets" / "donor" / "donor-vrm.blend"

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

REF_SLOTS_ORDER: Tuple[str, ...] = (
    "concept_three_view",
    "head_front",
    "head_left",
    "head_back",
    "head_right",
    "body_front",
    "body_left",
    "body_back",
    "body_right",
)

STATIC_FILES: Dict[str, Tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/vrm_preview.js": ("vrm_preview.js", "application/javascript; charset=utf-8"),
    "/stage_refs.js": ("stage_refs.js", "application/javascript; charset=utf-8"),
    "/stage_candidates.js": ("stage_candidates.js", "application/javascript; charset=utf-8"),
    "/stage_groups.js": ("stage_groups.js", "application/javascript; charset=utf-8"),
    "/stage_materials.js": ("stage_materials.js", "application/javascript; charset=utf-8"),
    "/stage_vrm_pipeline.js": ("stage_vrm_pipeline.js", "application/javascript; charset=utf-8"),
    "/settings_modal.js": ("settings_modal.js", "application/javascript; charset=utf-8"),
}

ALLOWED_UPLOAD_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".fbx", ".glb", ".gltf", ".obj", ".json"}
SAFE_SLOT_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "AgentCharacterCreatorStudio/0.1"

    @property
    def store(self) -> ProjectStore:
        return self.server.store  # type: ignore[attr-defined]

    @property
    def settings_store(self) -> SettingsStore:
        return self.server.settings_store  # type: ignore[attr-defined]

    @property
    def blender_bin(self) -> str:
        return self.server.blender_bin  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        # Keep daemon logs tidy
        pass

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path, content_type: Optional[str] = None) -> None:
        if not path.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"File not found: {path.name}"})
            return
        ext = path.suffix.lower()
        if content_type is None:
            if ext in (".glb", ".vrm"):
                content_type = "model/gltf-binary"
            elif ext == ".fbx":
                content_type = "application/octet-stream"
            elif ext == ".webp":
                content_type = "image/webp"
            elif ext == ".zip":
                content_type = "application/zip"
            elif ext == ".blend":
                content_type = "application/octet-stream"
            elif ext == ".js":
                content_type = "application/javascript; charset=utf-8"
            elif ext == ".css":
                content_type = "text/css; charset=utf-8"
            elif ext == ".html":
                content_type = "text/html; charset=utf-8"
            elif ext == ".json":
                content_type = "application/json; charset=utf-8"
            else:
                content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self, max_bytes: int = 40 * 1024 * 1024) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > max_bytes:
            raise ValueError("Invalid request body length")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in STATIC_FILES:
            rel, ctype = STATIC_FILES[path]
            self._send_file(WEB_ROOT / rel, ctype)
            return
        if path == "/api/settings":
            self._send_json(HTTPStatus.OK, self._build_settings_payload())
            return
        if path == "/api/providers/status":
            self._send_json(HTTPStatus.OK, {"providers": self.settings_store.inspect_providers()})
            return
        if path == "/api/projects":
            self._send_json(
                HTTPStatus.OK,
                {
                    "projects": self.store.list_projects(),
                    "provider_status": self.settings_store.inspect_providers(),
                    "settings_defaults": self.settings_store.load().get("defaults", {}),
                },
            )
            return

        parts = [urllib.parse.unquote(p) for p in path.split("/") if p]
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "projects":
            self._handle_project_get(parts[2])
            return
        if len(parts) == 5 and parts[:2] == ["api", "projects"] and parts[3:] == ["candidates", "export-views"]:
            self._handle_export_candidate_views(parts[2], parsed.query)
            return
        if len(parts) >= 5 and parts[0] == "api" and parts[1] == "projects" and parts[3] == "files":
            rel = "/".join(parts[4:])
            self._handle_project_file(parts[2], rel)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})

    def _build_files_payload(self, pdir: Path, project_id: str, assets: Dict[str, Any]) -> Dict[str, Any]:
        three_view_rel = None
        for slot in ("concept_three_view", "three_view"):
            if slot in assets:
                three_view_rel = assets[slot]["path"]
                break
        if three_view_rel is None:
            for cand in ("images/concept_three_view.jpg", "images/concept_three_view.png", "images/three_view.png"):
                if (pdir / cand).is_file():
                    three_view_rel = cand
                    break

        vrm_rel = None
        preview_cand = pdir / "exports" / "avatar_preview.vrm"
        release_cand = pdir / "exports" / "avatar.vrm"
        if preview_cand.is_file() and release_cand.is_file():
            if preview_cand.stat().st_mtime > release_cand.stat().st_mtime + 0.5:
                vrm_rel = "exports/avatar_preview.vrm"
            else:
                vrm_rel = "exports/avatar.vrm"
        elif release_cand.is_file():
            vrm_rel = "exports/avatar.vrm"
        elif preview_cand.is_file():
            vrm_rel = "exports/avatar_preview.vrm"
        if vrm_rel is None:
            reg_vrm = assets.get("export_avatar_preview", {}).get("path")
            if reg_vrm and (pdir / reg_vrm).is_file():
                vrm_rel = reg_vrm

        def _opt_url(rel: str) -> Optional[str]:
            return f"/api/projects/{project_id}/files/{rel}" if (pdir / rel).is_file() else None

        return {
            "body_glb": _opt_url("work/preview_body.glb"),
            "head_glb": _opt_url("work/preview_head.glb"),
            "parts_head_glb": _opt_url("parts/parts_head_segmented.glb"),
            "parts_body_glb": _opt_url("parts/parts_body_segmented.glb"),
            "three_view": f"/api/projects/{project_id}/files/{three_view_rel}" if three_view_rel else None,
            "vrm_preview": f"/api/projects/{project_id}/files/{vrm_rel}" if vrm_rel else None,
            "vrm_filename": Path(vrm_rel).name if vrm_rel else None,
            "springs_json": _opt_url("work/springs.json"),
            "release_vrm": _opt_url("exports/avatar.vrm"),
            "release_blend": _opt_url("exports/avatar.blend"),
            "release_bundle": _opt_url("exports/bundle.zip"),
            "release_thumbnail": _opt_url("exports/thumbnail.png"),
        }

    def _find_image_rel(self, pdir: Path, assets: Dict[str, Any], slot: str) -> Optional[str]:
        reg = assets.get(slot)
        if isinstance(reg, dict) and isinstance(reg.get("path"), str):
            rel = reg["path"]
            if (pdir / rel).is_file():
                return rel
        candidates: Tuple[str, ...]
        if slot == "concept_three_view":
            candidates = (
                "images/concept_three_view.jpg",
                "images/concept_three_view.jpeg",
                "images/concept_three_view.png",
                "images/concept_three_view.webp",
                "images/three_view.png",
                "images/three_view.jpg",
            )
        else:
            candidates = tuple(f"images/{slot}{ext}" for ext in (".png", ".jpg", ".jpeg", ".webp"))
        for rel in candidates:
            if (pdir / rel).is_file():
                return rel
        return None

    def _build_reference_images_payload(
        self, pdir: Path, project_id: str, assets: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        seen_paths: set[str] = set()
        for slot in REF_SLOTS_ORDER:
            rel = self._find_image_rel(pdir, assets, slot)
            size = (pdir / rel).stat().st_size if rel and (pdir / rel).is_file() else 0
            if rel:
                seen_paths.add(rel)
            out.append(
                {
                    "slot": slot,
                    "path": rel,
                    "url": f"/api/projects/{project_id}/files/{rel}" if rel else None,
                    "bytes": size,
                    "registered": slot in assets,
                }
            )
        return out

    def _build_candidates_payload(
        self,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
        selected: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        model_exts = {".fbx", ".glb", ".gltf", ".obj"}
        by_slot: Dict[str, Path] = {}
        for slot, meta in assets.items():
            if not slot.startswith("candidate"):
                continue
            rel = meta.get("path") if isinstance(meta, dict) else None
            if rel and Path(rel).suffix.lower() in model_exts and (pdir / rel).is_file():
                by_slot[slot] = pdir / rel

        cand_dir = pdir / "candidates"
        if cand_dir.is_dir():
            for fp in sorted(cand_dir.iterdir()):
                if fp.is_file() and fp.suffix.lower() in model_exts:
                    slot = fp.stem
                    by_slot.setdefault(slot, fp)

        items: List[Dict[str, Any]] = []
        for slot in sorted(by_slot.keys()):
            fp = by_slot[slot]
            rel = fp.relative_to(pdir).as_posix()
            low = slot.lower()
            role = "head" if "head" in low else ("body" if "body" in low else "other")
            preview_rel: Optional[str] = None
            for base_name in (f"{fp.stem}_tripo_preview", f"{fp.stem}_preview", f"{slot}_tripo_preview", f"{slot}_preview"):
                for img_ext in (".png", ".jpg", ".jpeg", ".webp"):
                    prev_name = f"{base_name}{img_ext}"
                    if (fp.parent / prev_name).is_file():
                        preview_rel = (fp.parent / prev_name).relative_to(pdir).as_posix()
                        break
                if preview_rel:
                    break
            items.append(
                {
                    "slot": slot,
                    "role": role,
                    "filename": fp.name,
                    "ext": fp.suffix.lower(),
                    "path": rel,
                    "url": f"/api/projects/{project_id}/files/{rel}",
                    "preview_url": f"/api/projects/{project_id}/files/{preview_rel}" if preview_rel else None,
                    "bytes": fp.stat().st_size,
                    "registered": slot in assets,
                    "selected": selected.get(role) == slot,
                }
            )
        return items

    @staticmethod
    def _build_exported_part_groups(pdir: Path, project_id: str) -> List[Dict[str, Any]]:
        parts_dir = pdir / "parts"
        if not parts_dir.is_dir():
            return []
        out: List[Dict[str, Any]] = []
        for fp in sorted(parts_dir.glob("group_*.glb")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(pdir).as_posix()
            group_name = fp.stem.removeprefix("group_")
            out.append(
                {
                    "group": group_name,
                    "filename": fp.name,
                    "path": rel,
                    "url": f"/api/projects/{project_id}/files/{rel}",
                    "bytes": fp.stat().st_size,
                }
            )
        return out

    def _handle_project_get(self, project_id: str) -> None:
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        asm_path = pdir / "work" / "assembly_params.json"
        state_path = pdir / "work" / "proportion_state.json"
        rel_meta_path = pdir / "work" / "release_meta.json"
        rel_check_path = pdir / "exports" / "release_check.json"
        ref_review_path = pdir / "work" / "ref_review.json"
        ref_prompts_path = pdir / "work" / "ref_prompts.json"
        groups_file_path = pdir / "parts" / "groups.json"

        asm = json.loads(asm_path.read_text(encoding="utf-8")) if asm_path.is_file() else {}
        prop_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        rel_meta = json.loads(rel_meta_path.read_text(encoding="utf-8")) if rel_meta_path.is_file() else {}
        rel_check = json.loads(rel_check_path.read_text(encoding="utf-8")) if rel_check_path.is_file() else {}
        ref_review = (
            json.loads(ref_review_path.read_text(encoding="utf-8"))
            if ref_review_path.is_file()
            else {"slots": {}, "defects": [], "updated_at": None}
        )
        ref_prompts = (
            json.loads(ref_prompts_path.read_text(encoding="utf-8"))
            if ref_prompts_path.is_file()
            else {}
        )
        groups = (
            json.loads(groups_file_path.read_text(encoding="utf-8"))
            if groups_file_path.is_file()
            else (proj.get("groups") or {"texture_groups": {}, "physics_groups": {}})
        )

        assets = proj.get("assets") or {}
        selected = proj.get("selected") or {}
        files = self._build_files_payload(pdir, project_id, assets)
        self._send_json(
            HTTPStatus.OK,
            {
                "project": proj,
                "assembly_params": asm,
                "proportion_state": prop_state,
                "release_meta": rel_meta,
                "release_check": rel_check,
                "ref_review": ref_review,
                "ref_prompts": ref_prompts,
                "character_profile": self._load_character_profile(pdir),
                "view_prefs": self._load_view_prefs(pdir),
                "material_styles": self._load_material_styles(pdir),
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir, project_id, assets, groups
                ),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, assets),
                "groups": groups,
                "reference_images": self._build_reference_images_payload(pdir, project_id, assets),
                "candidates": self._build_candidates_payload(pdir, project_id, assets, selected),
                "provider_status": self.settings_store.inspect_providers(),
                "settings_defaults": self.settings_store.load().get("defaults", {}),
                "part_groups_exported": self._build_exported_part_groups(pdir, project_id),
                "files": files,
            },
        )

    def _handle_project_file(self, project_id: str, rel_path: str) -> None:
        try:
            pdir = self.store.project_dir(project_id).resolve()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        if not rel_path or rel_path.startswith("/") or "\\" in rel_path:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid relative file path"})
            return
        target = (pdir / rel_path).resolve()
        if target != pdir and pdir not in target.parents:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Path escapes project directory"})
            return
        self._send_file(target)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(p) for p in parsed.path.split("/") if p]
        if parts == ["api", "projects"]:
            self._handle_create_project()
            return
        if parts == ["api", "settings"]:
            self._handle_save_settings()
            return
        if parts == ["api", "settings", "import-key-file"]:
            self._handle_import_key_file()
            return
        if parts == ["api", "settings", "clear-key"]:
            self._handle_clear_key()
            return
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "projects":
            project_id = parts[2]
            sub = "/".join(parts[3:])
            post_routes = {
                "proportion": self._handle_apply_proportion,
                "proportion/agent-bundle": self._handle_proportion_agent_bundle,
                "proportion/neck-fix-bundle": self._handle_neck_fix_agent_bundle,
                "export-release": self._handle_export_release,
                "release-meta": self._handle_save_release_meta,
                "ref-review": self._handle_save_ref_review,
                "ref-prompts": self._handle_save_ref_prompts,
                "profile/extract-bundle": self._handle_profile_extract_bundle,
                "profile": self._handle_save_character_profile,
                "view-prefs": self._handle_save_view_prefs,
                "assets/upload": self._handle_asset_upload,
                "images/mirror": self._handle_mirror_image,
                "images/generate": self._handle_generate_image,
                "candidates/select": self._handle_select_candidates,
                "candidates/generate": self._handle_generate_candidate,
                "candidates/batch-upload": self._handle_batch_upload_candidates,
                "candidates/delete": self._handle_delete_candidate,
                "groups": self._handle_save_groups,
                "parts/segment": self._handle_segment_parts,
                "parts/upload": self._handle_upload_segmented_part,
                "parts/group-bundle": self._handle_parts_group_bundle,
                "parts/export-groups": self._handle_export_part_groups,
                "textures/guides": self._handle_generate_texture_guides,
                "textures/agent-bundle": self._handle_texture_agent_bundle,
                "textures/run-api": self._handle_run_texture_api,
                "textures/upload": self._handle_upload_stage4_asset,
                "material-styles": self._handle_save_material_styles,
                "materials/reapply": self._handle_reapply_materials,
                "assemble": self._handle_assemble_character,
                "rig/export-input": self._handle_rig_export_input,
                "rig/agent-bundle": self._handle_rig_agent_bundle,
                "rig/run-api": self._handle_rig_run_api,
                "rig/upload-fbx": self._handle_rig_upload_fbx,
                "rig/build-vrm": self._handle_rig_build_vrm,
                "expressions/agent-bundle": self._handle_expressions_agent_bundle,
                "expressions/build": self._handle_expressions_build,
                "provider": self._handle_set_provider,
                "jobs/submit": self._handle_submit_job,
                "jobs/sync": self._handle_sync_job,
            }
            handler = post_routes.get(sub)
            if handler is not None:
                handler(project_id)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})

    def _parse_json_or_400(self, max_bytes: int = 40 * 1024 * 1024) -> Optional[Dict[str, Any]]:
        try:
            body = self._read_json_body(max_bytes=max_bytes)
            if not isinstance(body, dict):
                raise ValueError("JSON body must be an object")
            return body
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return None

    def _load_proj_and_check_rev(
        self, project_id: str, body: Dict[str, Any]
    ) -> Optional[Tuple[Dict[str, Any], Optional[int]]]:
        try:
            proj = self.store.get_project(project_id)
        except ProjectNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return None
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return None

        raw_rev = body.get("expected_revision")
        expected_rev = int(raw_rev) if raw_rev is not None else None
        if expected_rev is not None and expected_rev != int(proj["revision"]):
            self._send_json(
                HTTPStatus.CONFLICT,
                {
                    "error": f"Revision conflict: expected {expected_rev}, current is {proj['revision']}",
                    "current_revision": proj["revision"],
                },
            )
            return None
        return proj, expected_rev

    def _send_conflict_or_bad_request(self, project_id: str, exc: Exception) -> None:
        if isinstance(exc, RevisionConflictError):
            cur = self.store.get_project(project_id)
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "current_revision": cur["revision"]})
        elif isinstance(exc, ProjectNotFoundError):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        else:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _handle_create_project(self) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        project_id = str(body.get("id") or "").strip()
        if not project_id or not SAFE_SLOT_RE.match(project_id):
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "项目 ID 仅允许字母、数字、下划线、短横线或点号"},
            )
            return
        name = str(body.get("name") or project_id).strip() or project_id
        raw_provider = str(body.get("default_provider") or "").strip()
        if not raw_provider:
            settings_def = str((self.settings_store.load().get("defaults") or {}).get("model_provider") or "").strip()
            default_provider = settings_def if settings_def in ALLOWED_MODEL_PROVIDERS else "tokenhub"
        else:
            default_provider = raw_provider
        if default_provider not in ALLOWED_MODEL_PROVIDERS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported provider: {default_provider!r}"})
            return
        try:
            proj = self.store.create_project(project_id, name=name, default_provider=default_provider)
        except FileExistsError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.CREATED, {"ok": True, "project": proj})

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

    def _handle_save_ref_review(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded

        slots = body.get("slots") if isinstance(body.get("slots"), dict) else {}
        defects = body.get("defects") if isinstance(body.get("defects"), list) else []
        pdir = self.store.project_dir(project_id)
        review_path = pdir / "work" / "ref_review.json"
        review_path.parent.mkdir(parents=True, exist_ok=True)
        import time

        review_doc = {
            "slots": slots,
            "defects": defects,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        tmp_path = review_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(review_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, review_path)

        try:
            updated = self.store.register_asset(
                project_id,
                "work_ref_review",
                review_path,
                source_meta={"stage": "reference_review", "defect_count": len(defects)},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return

        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "revision": updated["revision"], "ref_review": review_doc},
        )

    def _handle_asset_upload(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded

        slot = str(body.get("slot") or "").strip()
        if not slot or not SAFE_SLOT_RE.match(slot):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid asset slot: {slot!r}"})
            return
        filename = str(body.get("filename") or f"{slot}.bin").strip()
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported file extension: {ext!r}"})
            return
        b64_raw = str(body.get("content_base64") or "").strip()
        if not b64_raw:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "content_base64 is required"})
            return
        if "," in b64_raw and b64_raw.startswith("data:"):
            b64_raw = b64_raw.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(b64_raw, validate=True)
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid base64 payload: {exc}"})
            return
        if not raw_bytes:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Uploaded file is empty"})
            return

        pdir = self.store.project_dir(project_id)
        tmp_dir = pdir / "work"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=ext, delete=False) as tf:
                tf.write(raw_bytes)
                tmp_path = Path(tf.name)
            source_meta = body.get("source_meta") if isinstance(body.get("source_meta"), dict) else {}
            source_meta = {**source_meta, "uploaded_filename": Path(filename).name, "via": "web_upload"}
            updated = self.store.register_asset(
                project_id,
                slot,
                tmp_path,
                source_meta=source_meta,
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        assets = updated.get("assets") or {}
        selected = updated.get("selected") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "slot": slot,
                "asset": assets.get(slot),
                "reference_images": self._build_reference_images_payload(pdir, project_id, assets),
                "candidates": self._build_candidates_payload(pdir, project_id, assets, selected),
                "files": self._build_files_payload(pdir, project_id, assets),
            },
        )

    def _handle_mirror_image(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        source_slot = str(body.get("source_slot") or body.get("slot") or "").strip()
        target_slot = str(body.get("target_slot") or source_slot).strip()
        if not source_slot or not SAFE_SLOT_RE.match(source_slot) or not SAFE_SLOT_RE.match(target_slot):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid image slot"})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        src_rel = self._find_image_rel(pdir, assets, source_slot)
        if not src_rel:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Image for slot {source_slot!r} not found"})
            return
        src_path = pdir / src_rel

        tmp_out: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(dir=pdir / "work", suffix=".png", delete=False) as tf:
                tmp_out = Path(tf.name)
            cmd = [
                self.blender_bin,
                "--background",
                "--python",
                str(ALIGN_SCRIPT),
                "--",
                "mirror",
                "--input",
                str(src_path),
                "--output",
                str(tmp_out),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Mirror failed (exit {proc.returncode})", "detail": proc.stderr[-800:]},
                )
                return
            updated = self.store.register_asset(
                project_id,
                target_slot,
                tmp_out,
                source_meta={"derived_from": source_slot, "operation": "horizontal_mirror"},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        finally:
            if tmp_out is not None and tmp_out.exists():
                tmp_out.unlink(missing_ok=True)

        new_assets = updated.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "slot": target_slot,
                "reference_images": self._build_reference_images_payload(pdir, project_id, new_assets),
                "files": self._build_files_payload(pdir, project_id, new_assets),
            },
        )

    def _handle_select_candidates(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        selections = body.get("selections")
        if not isinstance(selections, dict) or not selections:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "selections must be a non-empty object"})
            return

        # Auto-register candidate model file on disk if user created it manually in candidates/
        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        for role, slot in list(selections.items()):
            if slot not in assets:
                for ext in (".fbx", ".glb", ".gltf", ".obj"):
                    cand_fp = pdir / "candidates" / f"{slot}{ext}"
                    if cand_fp.is_file():
                        proj = self.store.register_asset(
                            project_id,
                            slot,
                            cand_fp,
                            source_meta={"role": role, "discovered_in": "candidates"},
                            expected_revision=expected_rev,
                        )
                        expected_rev = proj["revision"]
                        assets = proj.get("assets") or {}
                        break

        try:
            updated = self.store.select_candidates(
                project_id,
                {str(k): str(v) for k, v in selections.items()},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return

        new_assets = updated.get("assets") or {}
        new_selected = updated.get("selected") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "selected": new_selected,
                "candidates": self._build_candidates_payload(pdir, project_id, new_assets, new_selected),
            },
        )

    @staticmethod
    def _next_candidate_indices(pdir: Path, assets: Dict[str, Any], role: str) -> int:
        model_exts = {".fbx", ".glb", ".gltf", ".obj"}
        cand_dir = pdir / "candidates"
        existing_slots = set(assets.keys())
        if cand_dir.is_dir():
            for fp in cand_dir.iterdir():
                if fp.is_file() and fp.suffix.lower() in model_exts:
                    existing_slots.add(fp.stem)
        prefix = f"candidate_{role}_"
        max_idx = 0
        for s in existing_slots:
            if s.startswith(prefix):
                tail = s[len(prefix) :]
                if tail.isdigit():
                    max_idx = max(max_idx, int(tail))
        return max_idx

    @classmethod
    def _next_candidate_slot(cls, pdir: Path, assets: Dict[str, Any], role: str) -> str:
        return f"candidate_{role}_{cls._next_candidate_indices(pdir, assets, role) + 1:02d}"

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

        target_slot = self._next_candidate_slot(pdir, assets, role)
        source_slots = [f"{role}_{vk}" for vk, _, _ in view_paths]

        if provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
            site_url = "https://studio.tripo3d.ai" if provider == "tripo_web_global" else "https://studio.tripo3d.com"
            view_lines = "\n".join(
                f"- {vk.upper()} (`{role}_{vk}`): `projects/{project_id}/{rel}`"
                for vk, _, rel in view_paths
            )
            role_zh = "头部" if role == "head" else "身体"
            profile = self._load_character_profile(pdir)
            prof_block = self._format_profile_for_prompt(profile, focus_role=role, heading="## 候选验收核对要点（来自角色特征档案）")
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

    @staticmethod
    def _decode_base64_bytes(b64_raw: str) -> bytes:
        text = str(b64_raw or "").strip()
        if "," in text and text.startswith("data:"):
            text = text.split(",", 1)[1]
        if not text:
            raise ValueError("content_base64 is required")
        raw_bytes = base64.b64decode(text, validate=True)
        if not raw_bytes:
            raise ValueError("Uploaded file is empty")
        return raw_bytes

    def _handle_export_candidate_views(self, project_id: str, query_str: str) -> None:
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        qs = urllib.parse.parse_qs(query_str or "")
        role = str((qs.get("role") or ["head"])[0]).strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        slots = [f"{role}_front", f"{role}_left", f"{role}_back", f"{role}_right"]
        found: List[Tuple[str, Path]] = []
        for idx, slot in enumerate(slots, 1):
            rel = self._find_image_rel(pdir, assets, slot)
            if rel and (pdir / rel).is_file():
                fp = pdir / rel
                found.append((f"{idx}_{slot}{fp.suffix.lower()}", fp))
        if not found:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"当前项目尚未准备好 {role} 四视图参考图"})
            return

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arcname, fp in found:
                zf.write(fp, arcname=arcname)
        data = buf.getvalue()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{project_id}_{role}_4views.zip"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _handle_batch_upload_candidates(self, project_id: str) -> None:
        body = self._parse_json_or_400(max_bytes=120 * 1024 * 1024)
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        role = str(body.get("role") or "head").strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return
        raw_files = body.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "files 必须为非空数组"})
            return

        model_exts = {".fbx", ".glb", ".gltf", ".obj"}
        image_exts = {".png", ".jpg", ".jpeg", ".webp"}
        model_items: List[Tuple[str, str, bytes]] = []
        image_items: List[Tuple[str, str, bytes]] = []
        for idx, entry in enumerate(raw_files):
            if not isinstance(entry, dict):
                continue
            fname = Path(str(entry.get("filename") or f"candidate_{idx}.glb")).name
            ext = Path(fname).suffix.lower()
            try:
                raw_bytes = self._decode_base64_bytes(str(entry.get("content_base64") or ""))
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"{fname}: {exc}"})
                return
            if ext in model_exts:
                model_items.append((fname, Path(fname).stem.lower(), raw_bytes))
            elif ext in image_exts:
                image_items.append((fname, Path(fname).stem.lower(), raw_bytes))
            else:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"不支持的文件格式: {fname}"})
                return

        if not model_items:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "请至少选择 1 个 3D 模型文件 (.fbx/.glb/.gltf/.obj)"})
            return

        pdir = self.store.project_dir(project_id)
        cand_dir = pdir / "candidates"
        cand_dir.mkdir(parents=True, exist_ok=True)
        max_idx = self._next_candidate_indices(pdir, proj.get("assets") or {}, role)
        prefix = f"candidate_{role}_"

        img_by_stem: Dict[str, Tuple[str, bytes]] = {
            stem: (fname, raw) for fname, stem, raw in image_items
        }
        tmp_dir = pdir / "work"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        imported: List[Dict[str, Any]] = []
        cur_proj = proj
        cur_rev = expected_rev
        for m_idx, (fname, m_stem, m_bytes) in enumerate(model_items):
            next_num = max_idx + m_idx + 1
            slot = f"{prefix}{next_num:02d}"
            ext = Path(fname).suffix.lower()
            tmp_path: Optional[Path] = None
            try:
                with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=ext, delete=False) as tf:
                    tf.write(m_bytes)
                    tmp_path = Path(tf.name)
                cur_proj = self.store.register_asset(
                    project_id,
                    slot,
                    tmp_path,
                    source_meta={"role": role, "uploaded_filename": fname, "via": "batch_upload"},
                    expected_revision=cur_rev,
                )
                cur_rev = cur_proj["revision"]
            except Exception as exc:
                self._send_conflict_or_bad_request(project_id, exc)
                return
            finally:
                if tmp_path is not None and tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)

            paired_img: Optional[Tuple[str, bytes]] = None
            for key_cand in (m_stem, f"{m_stem}_tripo_preview", f"{m_stem}_preview"):
                if key_cand in img_by_stem:
                    paired_img = img_by_stem[key_cand]
                    break
            if paired_img is None and len(image_items) == len(model_items):
                paired_img = (image_items[m_idx][0], image_items[m_idx][2])

            if paired_img is not None:
                img_ext = Path(paired_img[0]).suffix.lower() or ".png"
                (cand_dir / f"{slot}_preview{img_ext}").write_bytes(paired_img[1])

            imported.append({"slot": slot, "filename": fname, "has_preview": paired_img is not None})

        new_assets = cur_proj.get("assets") or {}
        new_selected = cur_proj.get("selected") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": cur_proj["revision"],
                "imported": imported,
                "candidates": self._build_candidates_payload(pdir, project_id, new_assets, new_selected),
            },
        )

    def _handle_delete_candidate(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        slot = str(body.get("slot") or "").strip()
        if not slot or not SAFE_SLOT_RE.match(slot) or not slot.startswith("candidate"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"无效的候选槽位: {slot!r}"})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        reg_rel = (assets.get(slot) or {}).get("path")
        cand_dir = (pdir / "candidates").resolve()

        targets: List[Path] = []
        if isinstance(reg_rel, str):
            targets.append((pdir / reg_rel).resolve())
        for ext in (".fbx", ".glb", ".gltf", ".obj"):
            targets.append((cand_dir / f"{slot}{ext}").resolve())
        for prev in (f"{slot}_tripo_preview", f"{slot}_preview"):
            for iext in (".png", ".jpg", ".jpeg", ".webp"):
                targets.append((cand_dir / f"{prev}{iext}").resolve())

        for tp in targets:
            if cand_dir in tp.parents and tp.is_file():
                tp.unlink(missing_ok=True)

        try:
            updated = self.store.remove_asset(project_id, slot, expected_revision=expected_rev)
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return

        new_assets = updated.get("assets") or {}
        new_selected = updated.get("selected") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "selected": new_selected,
                "candidates": self._build_candidates_payload(pdir, project_id, new_assets, new_selected),
            },
        )

    def _handle_save_groups(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded

        tex_groups = body.get("texture_groups")
        phy_groups = body.get("physics_groups")
        if not isinstance(tex_groups, dict) or not isinstance(phy_groups, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "texture_groups and physics_groups must be objects"})
            return
        mat_groups = body.get("material_groups") if isinstance(body.get("material_groups"), dict) else None
        part_nudges = body.get("part_nudges") if isinstance(body.get("part_nudges"), dict) else None
        try:
            updated = self.store.set_groups(
                project_id,
                texture_groups=tex_groups,
                physics_groups=phy_groups,
                expected_revision=expected_rev,
                part_nudges=part_nudges,
                material_groups=mat_groups,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "revision": updated["revision"], "groups": updated["groups"]},
        )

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
            profile = self._load_character_profile(pdir)
            prof_block = self._format_profile_for_prompt(profile, focus_role=role, heading="## 角色外观核对要点（来自角色特征档案）")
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

    def _handle_upload_segmented_part(self, project_id: str) -> None:
        body = self._parse_json_or_400(max_bytes=120 * 1024 * 1024)
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded

        role = str(body.get("role") or "head").strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return
        fname = Path(str(body.get("filename") or f"parts_{role}_segmented.glb")).name
        ext = Path(fname).suffix.lower()
        if ext not in (".glb", ".gltf"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"分件模型仅支持 .glb / .gltf 格式: {fname}"})
            return

        try:
            raw_bytes = self._decode_base64_bytes(str(body.get("content_base64") or ""))
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        tmp_dir = pdir / "work"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        slot = f"parts_{role}_segmented"
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=ext, delete=False) as tf:
                tf.write(raw_bytes)
                tmp_path = Path(tf.name)
            updated = self.store.register_asset(
                project_id,
                slot,
                tmp_path,
                source_meta={"role": role, "uploaded_by": "user", "original_filename": fname},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        assets = updated.get("assets") or {}
        rel_path = (assets.get(slot) or {}).get("path", "")
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "role": role,
                "slot": slot,
                "path": rel_path,
                "revision": updated["revision"],
                "files": self._build_files_payload(pdir, project_id, assets),
            },
        )

    @staticmethod
    def _count_glb_mesh_nodes(path: Path) -> int:
        if not path.is_file():
            return 0
        try:
            data = path.read_bytes()
            if len(data) < 20 or data[:4] != b"glTF":
                return 0
            chunk_len = struct.unpack("<I", data[12:16])[0]
            if 20 + chunk_len > len(data):
                return 0
            doc = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))
            nodes = doc.get("nodes") or []
            cnt = sum(1 for n in nodes if isinstance(n, dict) and "mesh" in n)
            return cnt if cnt > 0 else len(doc.get("meshes") or [])
        except Exception:
            return 0

    def _handle_parts_group_bundle(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        notes = str(body.get("notes") or "").strip()
        pdir = self.store.project_dir(project_id)
        head_glb = pdir / "parts" / "parts_head_segmented.glb"
        body_glb = pdir / "parts" / "parts_body_segmented.glb"
        head_exists = head_glb.is_file()
        body_exists = body_glb.is_file()
        if not head_exists and not body_exists:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "请先在「① 分件获取与导入」生成或上传至少一个分件 GLB"},
            )
            return

        head_count = self._count_glb_mesh_nodes(head_glb)
        body_count = self._count_glb_mesh_nodes(body_glb)
        concept_rel = self._find_image_rel(pdir, proj.get("assets") or {}, "concept_three_view")

        file_lines = []
        inspect_cmds = []
        if head_exists:
            file_lines.append(f"- 头部拆件 GLB: `projects/{project_id}/parts/parts_head_segmented.glb` ({head_count} 个 mesh 零件，Key 前缀 `head__`)")
            inspect_cmds.append(
                f"{self.blender_bin} --background --factory-startup --python blender/render_preview.py -- inspect-parts "
                f"--model projects/{project_id}/parts/parts_head_segmented.glb "
                f"--color-output projects/{project_id}/work/qa_parts/parts_head_colorid_4view.png "
                f"--textured-output projects/{project_id}/work/qa_parts/parts_head_textured_4view.png "
                f"--inventory-json projects/{project_id}/work/qa_parts/parts_head_inventory.json"
            )
        if body_exists:
            file_lines.append(f"- 身体拆件 GLB: `projects/{project_id}/parts/parts_body_segmented.glb` ({body_count} 个 mesh 零件，Key 前缀 `body__`)")
            inspect_cmds.append(
                f"{self.blender_bin} --background --factory-startup --python blender/render_preview.py -- inspect-parts "
                f"--model projects/{project_id}/parts/parts_body_segmented.glb "
                f"--color-output projects/{project_id}/work/qa_parts/parts_body_colorid_4view.png "
                f"--textured-output projects/{project_id}/work/qa_parts/parts_body_textured_4view.png "
                f"--inventory-json projects/{project_id}/work/qa_parts/parts_body_inventory.json"
            )
        if concept_rel:
            file_lines.append(f"- 设定三视图参考: `projects/{project_id}/{concept_rel}`")

        notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""
        profile = self._load_character_profile(pdir)
        prof_block = self._format_profile_for_prompt(
            profile,
            focus_role="all",
            include_grouping=True,
            heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
        )
        instruction = (
            f"# Agent 视觉分件与三维度分组任务包 ({project_id} · rev {proj['revision']})\n"
            f"- 参考 Skill: `.agents/skills/mesh-segmentation-and-grouping/SKILL.md`\n\n"
            f"## 输入资产\n"
            + "\n".join(file_lines)
            + notes_block
            + (f"\n{prof_block}" if prof_block else "")
            + "\n## 1. 生成分件彩色 ID / 原贴图对照四视图与零件清单（包含每个零件的空间包围盒）\n"
            + "\n".join(inspect_cmds)
            + "\n\n> 请先用 `read_file` 目视检查上述生成的 `*_colorid_4view.png`、`*_textured_4view.png` 以及参考三视图，结合 `*_inventory.json` 的空间坐标逐个归类所有 `head__*` 和 `body__*` 零件。\n\n"
            "## 2. 三维度分组规范（严禁合并不同坐标系的头/身零件）\n"
            "- **维度一 · 纹理组 (`texture_groups`，5 组，管第 4 步 Smart UV 与 4K 重贴图，绝不拆分增加积分)**：\n"
            "  - `head`: 面部皮肤、眼睛、眉睫、鼻嘴及内耳轮廓等头部主体\n"
            "  - `hair`: 全部发丝/发片、刘海、马尾/双丸子等发型结构，以及附着在头部的发饰/兽耳（**提示**：头部与身体分处各自 1m 局部坐标系，严禁把 `head__*` 与 `body__*` 混进同一个纹理组；头部小发饰应留在 `hair` 或单拆 `accessories_head`）\n"
            "  - `upper_body`: 脖颈、上装（内搭/外套/领饰/胸饰等）、衣袖、手臂与手掌\n"
            "  - `lower_body`: 下装（裙身/裤装/打底安全裤/腰链腿环等）、腿部、袜子与鞋靴（下装与腿鞋必须在同一个 `lower_body` 纹理组，避免贴图割裂）\n"
            "  - `accessories`: 身体侧独立大件配饰（如尾巴、大型背饰/腰饰、独立飘带挂件等）\n"
            "- **维度二 · 材质组 (`material_groups`，9 组，共享上述 4K 贴图，仅决定第 4/7 页 MToon × PBR 混搭归属，0 额外积分)**：\n"
            "  - `head`: 面部皮肤与眼嘴（`head` 纹理组默认继承）\n"
            "  - `hair`: 头发与发饰（或可将头饰拆进 `upper_accessories`）\n"
            "  - `upper_clothes`: 上半身衣着（毛衣/衬衫/外套/袖口等）\n"
            "  - `upper_accessories`: 上半身饰品（领结/胸针/拉链扣/金属配饰等）\n"
            "  - `upper_skin`: 上半身裸露皮肤（脖颈/锁骨/裸臂/手掌等，强烈建议单独设为卡通皮肤 MToon）\n"
            "  - `lower_clothes`: 下半身衣着（裙子/裤装/打底裤/袜子/鞋靴）\n"
            "  - `lower_accessories`: 下半身饰品（腰链/腿环/鞋扣等）\n"
            "  - `lower_skin`: 下半身裸露皮肤（大腿/小腿膝盖等，强烈建议单独设为卡通皮肤 MToon）\n"
            "  - `accessories`: 独立大件配饰（尾巴/大型背饰/飘带）\n"
            "- **维度三 · 物理组 (`physics_groups`，5 组，管第 5 步 SpringBone 飘动)**：\n"
            "  - `fixed`: 固定骨骼权重部位（脸部、头顶主体、打底安全裤、腿脚鞋袜、躯干与贴身衣物等；注意内衬打底裤建议设为 `fixed` 避免穿透）\n"
            "  - `swing_hair`: 垂坠发束、长鬓角与需要物理晃动的发尾\n"
            "  - `swing_skirt`: 下装外层裙摆、垂片或摆动衣摆\n"
            "  - `swing_tail`: 尾饰部件（如有）\n"
            "  - `swing_ribbons`: 飘带、垂坠饰带或独立悬挂配饰（如有）\n\n"
            "## 3. 悬浮饰品无损贴合检查（可选 `part_nudges`）\n"
            "- 若在渲染图中观察到少数独立饰品（如发卡、挂饰、背饰）明显悬空，可在 `parts/groups.json` 增加 `\"part_nudges\": {\"head__tripo_part_X\": [dx, dy, dz]}`（单位：glTF 米，`+X` 右 / `+Y` 上 / `+Z` 前）；无需位移时省略即可。\n\n"
            "## 4. 写入 `parts/groups.json` 并登记同步\n"
            f"1. 将完整三维度分组结果（含 `texture_groups`、`material_groups`、`physics_groups` 及可选 `part_nudges`）写入 `projects/{project_id}/parts/groups.json`（每个零件名必须带 `head__` 或 `body__` 前缀，且 100% 覆盖上述所有 mesh）。\n"
            f"2. 执行持久化同步命令：\n"
            f"   python3 -m server.cli groups-set --id {project_id} --file projects/{project_id}/parts/groups.json\n"
            f"3. 完成后提示用户在 Web 工作室第 3 页点击右上角 **「↻ 刷新分组」**，即可切换纹理/材质/物理三维着色视图核对并点击 **「导出 5 组纹理 GLB」**。"
        )
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "agent_workflow": True,
                "project_id": project_id,
                "revision": proj["revision"],
                "head_parts_count": head_count,
                "body_parts_count": body_count,
                "agent_instruction": instruction,
            },
        )

    def _handle_export_part_groups(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded
        strict_coords = bool(body.get("strict_coords", True))

        if isinstance(body.get("texture_groups"), dict) and isinstance(body.get("physics_groups"), dict):
            part_nudges = body.get("part_nudges") if isinstance(body.get("part_nudges"), dict) else None
            mat_groups = body.get("material_groups") if isinstance(body.get("material_groups"), dict) else None
            try:
                proj = self.store.set_groups(
                    project_id,
                    texture_groups=body["texture_groups"],
                    physics_groups=body["physics_groups"],
                    expected_revision=expected_rev,
                    part_nudges=part_nudges,
                    material_groups=mat_groups,
                )
            except Exception as exc:
                self._send_conflict_or_bad_request(project_id, exc)
                return

        pdir = self.store.project_dir(project_id)
        head_glb = pdir / "parts" / "parts_head_segmented.glb"
        body_glb = pdir / "parts" / "parts_body_segmented.glb"
        if not head_glb.is_file() and not body_glb.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到 parts_head_segmented.glb 或 parts_body_segmented.glb，无法导出分组 GLB。"},
            )
            return

        groups_json_path = pdir / "parts" / "groups.json"
        if groups_json_path.is_file():
            groups_doc = json.loads(groups_json_path.read_text(encoding="utf-8"))
        else:
            groups_doc = proj.get("groups") or {"texture_groups": {}, "physics_groups": {}}
            groups_json_path.parent.mkdir(parents=True, exist_ok=True)
            groups_json_path.write_text(json.dumps(groups_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        tex_groups = groups_doc.get("texture_groups") or {}
        if not tex_groups:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "当前分组为空，请先点击「自动预分组」或手动分配部件后再导出。"})
            return

        if strict_coords:
            for tg, gmeta in tex_groups.items():
                if tg == "unassigned" or not isinstance(gmeta, dict):
                    continue
                plist = [str(p) for p in (gmeta.get("parts") or [])]
                has_h = any(p.startswith("head__") for p in plist)
                has_b = any(p.startswith("body__") for p in plist)
                if has_h and has_b:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {
                            "error": f"坐标系防呆拦截：纹理组 '{tg}' 同时包含头部 (head__) 与身体 (body__) 零件！请将头部装饰保留在 hair 或单独的 accessories_head 组，避免第 4 步位置重叠。"
                        },
                    )
                    return

        work_blend = pdir / "work" / "parts_classified.blend"
        cmd = [
            self.blender_bin,
            "--background",
            "--factory-startup",
            "--python",
            str(GROUP_PARTS_SCRIPT),
            "--",
            "--from-groups-json",
            str(groups_json_path),
            "--out-dir",
            str(pdir / "parts"),
            "--work-blend",
            str(work_blend),
            "--groups-json",
            str(groups_json_path),
            "--skip-qa",
        ]
        if strict_coords:
            cmd.append("--strict-coords")
        if head_glb.is_file():
            cmd.extend(["--head-glb", str(head_glb)])
        if body_glb.is_file():
            cmd.extend(["--body-glb", str(body_glb)])

        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 导出分组 GLB 失败 (exit {proc.returncode})", "detail": proc.stderr[-1200:]},
            )
            return

        out_groups = json.loads(groups_json_path.read_text(encoding="utf-8"))
        updated = self.store.set_groups(
            project_id,
            texture_groups=out_groups.get("texture_groups") or {},
            physics_groups=out_groups.get("physics_groups") or {},
            part_nudges=out_groups.get("part_nudges") if isinstance(out_groups.get("part_nudges"), dict) else {},
            material_groups=out_groups.get("material_groups") if isinstance(out_groups.get("material_groups"), dict) else None,
        )
        exported_info: List[Dict[str, Any]] = []
        warnings: List[str] = []
        for tg, gmeta in sorted((out_groups.get("texture_groups") or {}).items()):
            if tg == "unassigned" or not isinstance(gmeta, dict):
                if tg == "unassigned" and gmeta.get("part_count", 0) > 0:
                    warnings.append(f"仍有 {gmeta['part_count']} 个未归类 (unassigned) 零件未导出 GLB。")
                continue
            rel_glb = gmeta.get("group_glb")
            if isinstance(rel_glb, str) and (pdir / rel_glb).is_file():
                updated = self.store.register_asset(
                    project_id,
                    f"part_group_{tg}",
                    pdir / rel_glb,
                    source_meta={"group": tg, "polygons": gmeta.get("polygons", 0), "part_count": gmeta.get("part_count", 0)},
                )
                polys = int(gmeta.get("polygons") or 0)
                if polys > 80000:
                    warnings.append(f"纹理组 '{tg}' 面数为 {polys:,} (> 80,000)，提交 Tripo UV 前建议精简或拆分。")
                exported_info.append(
                    {
                        "group": tg,
                        "path": rel_glb,
                        "polygons": polys,
                        "vertices": int(gmeta.get("vertices") or 0),
                        "part_count": int(gmeta.get("part_count") or 0),
                    }
                )
        if work_blend.is_file():
            updated = self.store.register_asset(
                project_id,
                "work_parts_classified_blend",
                work_blend,
                source_meta={"stage": "parts_classified"},
            )

        assets = updated.get("assets") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "groups": updated["groups"],
                "exported": exported_info,
                "warnings": warnings,
                "part_groups_exported": self._build_exported_part_groups(pdir, project_id),
                "files": self._build_files_payload(pdir, project_id, assets),
            },
        )

    @staticmethod
    def _default_material_styles() -> Dict[str, Any]:
        return {
            "preset": "all_mtoon",
            "groups": {
                "head": {"mode": "mtoon_matte", "roughness": 0.90, "metallic": 0.0},
                "hair": {"mode": "mtoon_matte", "roughness": 0.80, "metallic": 0.0},
                "upper_clothes": {"mode": "mtoon_matte", "roughness": 0.85, "metallic": 0.0},
                "upper_accessories": {"mode": "mtoon_matte", "roughness": 0.78, "metallic": 0.0},
                "upper_skin": {"mode": "mtoon_matte", "roughness": 0.90, "metallic": 0.0},
                "lower_clothes": {"mode": "mtoon_matte", "roughness": 0.85, "metallic": 0.0},
                "lower_accessories": {"mode": "mtoon_matte", "roughness": 0.78, "metallic": 0.0},
                "lower_skin": {"mode": "mtoon_matte", "roughness": 0.90, "metallic": 0.0},
                "accessories": {"mode": "mtoon_matte", "roughness": 0.78, "metallic": 0.0},
            },
            "part_overrides": {},
        }

    @staticmethod
    def _normalize_style_entry(cfg: Dict[str, Any]) -> Dict[str, Any]:
        mode = str(cfg.get("mode") or "mtoon_matte").strip()
        if mode not in ("mtoon_matte", "mtoon_gloss", "pbr_gloss"):
            mode = "mtoon_matte"
        try:
            rough = max(0.04, min(1.0, round(float(cfg.get("roughness", 0.30)), 3)))
        except (TypeError, ValueError):
            rough = 0.30
        try:
            metal = max(0.0, min(1.0, round(float(cfg.get("metallic", 0.05)), 3)))
        except (TypeError, ValueError):
            metal = 0.05
        return {"mode": mode, "roughness": rough, "metallic": metal}

    @classmethod
    def _normalize_material_styles_payload(cls, payload: Dict[str, Any], default_preset: str) -> Dict[str, Any]:
        clean = cls._default_material_styles()
        preset = str(payload.get("preset") or default_preset).strip()
        if preset not in ("all_mtoon", "hybrid_pbr_clothes", "all_pbr", "custom"):
            preset = "custom"
        clean["preset"] = preset
        in_groups = payload.get("groups")
        if isinstance(in_groups, dict):
            for grp, cfg in in_groups.items():
                if not isinstance(cfg, dict):
                    continue
                clean["groups"][str(grp)] = cls._normalize_style_entry(cfg)
            # Legacy compatibility: mirror upper_body/lower_body into *_clothes when split keys were omitted
            if isinstance(in_groups.get("upper_body"), dict) and not isinstance(in_groups.get("upper_clothes"), dict):
                clean["groups"]["upper_clothes"] = cls._normalize_style_entry(in_groups["upper_body"])
            if isinstance(in_groups.get("lower_body"), dict) and not isinstance(in_groups.get("lower_clothes"), dict):
                clean["groups"]["lower_clothes"] = cls._normalize_style_entry(in_groups["lower_body"])
        if isinstance(payload.get("part_overrides"), dict):
            clean["part_overrides"] = payload["part_overrides"]
        return clean

    @classmethod
    def _load_material_styles(cls, pdir: Path) -> Dict[str, Any]:
        base = cls._default_material_styles()
        ms_path = pdir / "work" / "material_styles.json"
        if not ms_path.is_file():
            return base
        try:
            loaded = json.loads(ms_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                return base
            return cls._normalize_material_styles_payload(loaded, default_preset=base["preset"])
        except Exception:
            return base

    @classmethod
    def _save_material_styles(cls, pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
        clean = cls._normalize_material_styles_payload(payload, default_preset="custom")
        clean["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        ms_path = pdir / "work" / "material_styles.json"
        ms_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = ms_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, ms_path)
        return clean

    @staticmethod
    def _find_latest_group_asset(
        pdir: Path, assets: Dict[str, Any], prefix: str, *, by_registration: bool = False
    ) -> Tuple[Optional[str], Optional[Path], Dict[str, Any]]:
        cands: List[Tuple[str, Path, Dict[str, Any]]] = []
        for slot, meta in (assets or {}).items():
            if not (slot == prefix or slot.startswith(prefix + "_")):
                continue
            rel = meta.get("path") if isinstance(meta, dict) else None
            if isinstance(rel, str) and (pdir / rel).is_file():
                cands.append((slot, pdir / rel, meta))
        if cands:
            if by_registration:
                return max(cands, key=lambda x: (x[2].get("registered_at") or "", x[1].stat().st_ctime_ns, x[0]))
            return max(cands, key=lambda x: x[0])
        tex_dir = pdir / "textures"
        if tex_dir.is_dir():
            matches = sorted(p for p in tex_dir.glob(f"{prefix}*.glb") if p.is_file())
            if matches:
                fp = matches[-1]
                return fp.stem, fp, {}
        return None, None, {}

    @classmethod
    def _build_stage4_textures_payload(
        cls,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
        groups: Dict[str, Any],
    ) -> Dict[str, Any]:
        canonical = ["head", "hair", "upper_body", "lower_body", "accessories"]
        seen = set(canonical)
        extra_groups = []
        parts_dir = pdir / "parts"
        if parts_dir.is_dir():
            for fp in sorted(parts_dir.glob("group_*.glb")):
                g = fp.stem.removeprefix("group_")
                if g not in seen:
                    extra_groups.append(g)
                    seen.add(g)

        tex_meta_map = (groups.get("texture_groups") or {}) if isinstance(groups, dict) else {}
        group_rows: Dict[str, Any] = {}
        textured_count = 0
        latest_texture_mtime = 0.0
        for grp in canonical + extra_groups:
            grp_glb = parts_dir / f"group_{grp}.glb"
            guide_f = pdir / "textures" / "guides" / f"guide_{grp}_front.png"
            guide_b = pdir / "textures" / "guides" / f"guide_{grp}_back.png"

            ref_f: Optional[Path] = None
            ref_b: Optional[Path] = None
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                if ref_f is None and (pdir / "textures" / "refs" / f"ref_{grp}_front{ext}").is_file():
                    ref_f = pdir / "textures" / "refs" / f"ref_{grp}_front{ext}"
                if ref_b is None and (pdir / "textures" / "refs" / f"ref_{grp}_back{ext}").is_file():
                    ref_b = pdir / "textures" / "refs" / f"ref_{grp}_back{ext}"

            uv_slot, uv_fp, uv_meta = cls._find_latest_group_asset(
                pdir, assets, f"uv_{grp}", by_registration=True
            )
            tex_slot, tex_fp, tex_meta = cls._find_latest_group_asset(pdir, assets, f"texture_{grp}")
            if tex_fp:
                textured_count += 1
                try:
                    latest_texture_mtime = max(latest_texture_mtime, tex_fp.stat().st_mtime)
                except OSError:
                    pass

            uv_task_id = str(((uv_meta or {}).get("source_meta") or {}).get("provider_task_id") or "")
            uv_provider = str(((uv_meta or {}).get("source_meta") or {}).get("provider") or "")
            polys = int((tex_meta_map.get(grp) or {}).get("polygons") or 0) if isinstance(tex_meta_map.get(grp), dict) else 0
            group_rows[grp] = {
                "group": grp,
                "polygons": polys,
                "group_glb": {
                    "exists": grp_glb.is_file(),
                    "path": f"parts/group_{grp}.glb" if grp_glb.is_file() else None,
                    "url": f"/api/projects/{project_id}/files/parts/group_{grp}.glb" if grp_glb.is_file() else None,
                    "bytes": grp_glb.stat().st_size if grp_glb.is_file() else 0,
                },
                "guide_front": f"/api/projects/{project_id}/files/{guide_f.relative_to(pdir).as_posix()}" if guide_f.is_file() else None,
                "guide_back": f"/api/projects/{project_id}/files/{guide_b.relative_to(pdir).as_posix()}" if guide_b.is_file() else None,
                "ref_front": f"/api/projects/{project_id}/files/{ref_f.relative_to(pdir).as_posix()}" if ref_f else None,
                "ref_front_path": ref_f.relative_to(pdir).as_posix() if ref_f else None,
                "ref_back": f"/api/projects/{project_id}/files/{ref_b.relative_to(pdir).as_posix()}" if ref_b else None,
                "ref_back_path": ref_b.relative_to(pdir).as_posix() if ref_b else None,
                "uv_glb": {
                    "exists": bool(uv_fp),
                    "slot": uv_slot,
                    "path": uv_fp.relative_to(pdir).as_posix() if uv_fp else None,
                    "url": f"/api/projects/{project_id}/files/{uv_fp.relative_to(pdir).as_posix()}" if uv_fp else None,
                    "provider_task_id": uv_task_id,
                    "provider": uv_provider,
                },
                "texture_glb": {
                    "exists": bool(tex_fp),
                    "slot": tex_slot,
                    "path": tex_fp.relative_to(pdir).as_posix() if tex_fp else None,
                    "url": f"/api/projects/{project_id}/files/{tex_fp.relative_to(pdir).as_posix()}" if tex_fp else None,
                    "bytes": tex_fp.stat().st_size if tex_fp else 0,
                },
            }

        preview_head = pdir / "work" / "preview_head.glb"
        preview_body = pdir / "work" / "preview_body.glb"
        preview_exists = preview_head.is_file() and preview_body.is_file()
        preview_mtime = (
            min(preview_head.stat().st_mtime, preview_body.stat().st_mtime) if preview_exists else 0.0
        )

        work_meta = (assets.get("work_character_blend") or {}).get("source_meta") or {}
        assembled_textured = work_meta.get("textured_groups")
        if not isinstance(assembled_textured, list):
            asm_path = pdir / "work" / "assembly_params.json"
            if asm_path.is_file():
                try:
                    asm_doc = json.loads(asm_path.read_text(encoding="utf-8"))
                    if isinstance(asm_doc.get("textured_groups"), list):
                        assembled_textured = asm_doc["textured_groups"]
                except Exception:
                    pass
        if not isinstance(assembled_textured, list):
            assembled_textured = []

        preview_stale = bool(
            textured_count > 0
            and (
                not preview_exists
                or latest_texture_mtime > preview_mtime + 0.5
                or len(assembled_textured) < textured_count
            )
        )

        return {
            "groups": group_rows,
            "classified_blend_exists": (pdir / "work" / "parts_classified.blend").is_file(),
            "character_blend_exists": (pdir / "work" / "character.blend").is_file(),
            "vrm_ready_blend_exists": (pdir / "work" / "character_vrm_ready.blend").is_file(),
            "preview_exists": preview_exists,
            "preview_stale": preview_stale,
            "textured_count": textured_count,
            "assembled_textured_count": len(assembled_textured),
        }

    def _handle_generate_texture_guides(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        parts_dir = pdir / "parts"
        req_groups = body.get("groups")
        targets: List[Tuple[str, Path]] = []
        if isinstance(req_groups, list) and req_groups:
            for g in req_groups:
                gs = str(g).strip()
                if not SAFE_SLOT_RE.match(gs):
                    continue
                fp = parts_dir / f"group_{gs}.glb"
                if fp.is_file():
                    targets.append((gs, fp))
        else:
            if parts_dir.is_dir():
                for fp in sorted(parts_dir.glob("group_*.glb")):
                    if fp.is_file():
                        targets.append((fp.stem.removeprefix("group_"), fp))

        if not targets:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到 parts/group_*.glb，请先在第 3 页点击「导出 5 组纹理 GLB」。"},
            )
            return

        generated: List[str] = []
        for grp, glb_fp in targets:
            out_f = pdir / "textures" / "guides" / f"guide_{grp}_front.png"
            out_b = pdir / "textures" / "guides" / f"guide_{grp}_back.png"
            cmd = [
                self.blender_bin,
                "--background",
                "--factory-startup",
                "--python",
                str(RENDER_PREVIEW_SCRIPT),
                "--",
                "guides",
                "--model",
                str(glb_fp),
                "--out-front",
                str(out_f),
                "--out-back",
                str(out_b),
                "--front-axis",
                "+X",
                "--size",
                "1024",
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Blender 导出 {grp} 引导图失败 (exit {proc.returncode})", "detail": proc.stderr[-1000:]},
                )
                return
            generated.append(grp)

        assets = proj.get("assets") or {}
        groups = proj.get("groups") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "generated": generated,
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir, project_id, assets, groups
                ),
            },
        )

    def _handle_texture_agent_bundle(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        uv_routes = {
            "tripo_cn": ("Tripo 官方 API · 国内站", None),
            "tripo_global": ("Tripo 官方 API · 国际站", None),
            "tripo_web_cn": ("Tripo Studio 网页端 · 国内站", "https://studio.tripo3d.com"),
            "tripo_web_global": ("Tripo Studio 网页端 · 国际站", "https://studio.tripo3d.ai"),
        }
        uv_provider = str(body.get("uv_provider") or "tripo_cn").strip()
        if uv_provider not in uv_routes:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"不支持的 UV 生成通道: {uv_provider!r}"})
            return
        uv_label, studio_url = uv_routes[uv_provider]
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        groups = proj.get("groups") or {}
        stage4 = self._build_stage4_textures_payload(pdir, project_id, assets, groups)
        existing = [r for r in stage4["groups"].values() if r["group_glb"]["exists"]]
        if not existing:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到已导出的 parts/group_*.glb，请先完成第 3 页导出。"},
            )
            return

        notes = str(body.get("notes") or "").strip()
        concept_rel = self._find_image_rel(pdir, assets, "concept_three_view")
        profile = self._load_character_profile(pdir)
        prof_block = self._format_profile_for_prompt(
            profile,
            focus_role="all",
            include_grouping=True,
            heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
        )
        lines: List[str] = []
        for r in existing:
            g = r["group"]
            polys = r["polygons"] or "?"
            gd_str = "已导出引导图" if r["guide_front"] else "待导出引导图"
            uv_str = f"已有 UV (`{r['uv_glb']['path']}`)" if r["uv_glb"]["exists"] else "待 UV"
            tx_str = f"已有贴图 (`{r['texture_glb']['path']}`)" if r["texture_glb"]["exists"] else "待贴图"
            lines.append(f"- `{g}`: `{r['group_glb']['path']}` (polys={polys}) · {gd_str} · {uv_str} · {tx_str}")
        if concept_rel:
            lines.append(f"- 原画三视图参考: `projects/{project_id}/{concept_rel}`")

        pending_uv = [row for row in existing if not row["uv_glb"]["exists"]]
        pending_steps = "\n".join(
            f"   - `{row['group']}`：`projects/{project_id}/{row['group_glb']['path']}`"
            f" → `uv_{row['group']}_01`"
            for row in pending_uv
        )
        texture_api = f"/api/projects/{project_id}/textures/run-api"
        uv_steps = (
            "   - 复用各组当前登记的可用 UV。检查 UV 图层，避免拿旧任务替代已导入文件。\n"
        )
        if not pending_uv:
            uv_steps += "   - 任务包生成时，各组均已有 UV 文件。\n"
        elif studio_url:
            uv_steps += (
                f"   - 以下分组等待导入。打开 {studio_url}，逐组上传源 GLB，在 UV 模块使用 Smart UV 并导出带 UV 的 GLB。\n"
                f"{pending_steps}\n"
                "   - 在第四页当前 Agent 面板选择对应纹理组和「上传 UV 结果 (.glb)」，逐组导入。"
                "对照第 3 页分组检查 UV 图层、网格和朝向。如果超出 80,000 三角面或 40,000 四边面上限，先确认如何处理网格。\n"
                "   - 网页端「生成」可能消耗积分，执行前确认输入版本和待展开组数。"
                "有缺失时等待导入并刷新项目状态，禁止改走 API 自动补跑 UV。\n"
            )
        else:
            uv_steps += (
                f"   - 待展开分组如下。逐组核对面数和输入文件，通过 `POST {texture_api}` "
                f"指定 `stage=uv`、`provider={uv_provider}`、`group` 和当前 `expected_revision`。\n"
                f"{pending_steps}\n"
                "   - 先以 `confirmed=false` 预检，展示站点、接口、输入版本与任务数。用户确认后再提交，"
                "用返回的任务 ID 同步结果直至 UV GLB 入库。恢复中断任务时先同步账本。\n"
            )

        notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""
        instruction = (
            f"# Agent 分组 Smart UV 与零串色 4K 贴图重绘任务包 ({project_id} · rev {proj['revision']})\n"
            f"- UV 生成通道: {uv_label} (`{uv_provider}`)\n"
            "- 4K 贴图重绘通道: Tripo 官方 API · 国内站 (`tripo_cn`)\n"
            "- 参考 Skill: `.agents/skills/uv-texture-and-mtoon-assembly/SKILL.md`，UV 执行以本任务包选择的通道为准。\n\n"
            f"## 现有分组资产\n"
            + "\n".join(lines)
            + notes_block
            + (f"\n{prof_block}" if prof_block else "")
            + "\n## 执行规范（严格防串色）\n"
            "1. **确保灰模纯白背景引导图**：若尚未导出，先调用 `blender/render_preview.py guides --front-axis +X --size 1024 --mode auto`（未贴图模型会自动用带立体明暗的中性灰陶材质渲染，背景严格 `#FFFFFF`）为每组导出 `textures/guides/guide_<group>_{front,back}.png`。\n"
            "2. **生成零串色参考图**（`textures/refs/ref_<group>_{front,back}.png`，100% 保持对应组轮廓、位置与纯白 `#FFFFFF` 背景）：\n"
            "   - `head`: **无发光头**正面皮肤/五官参考图（避免额头鬓角产生头发印）。\n"
            "   - `hair` / `upper_body` / `lower_body`: 前后正交参考图，仅填充本组区域材质与色彩，其余遮挡或非本组区域留 `#FFFFFF`。\n"
            "   - `accessories`: 前后参考图，保持该组内各独立配饰在原引导图上的精确相对空间位置，切勿重新排版拼图。\n"
            f"3. **Smart UV · {uv_label}**\n"
            + uv_steps
            + "4. **4K 零串色重绘**\n"
            f"   - 通过 `POST {texture_api}` 指定 `stage=texture`、`provider=tripo_cn`、`group`、"
            "`require_uv=true`、`texture_quality=detailed` 和当前 `expected_revision`。预检确认 `resolved_input` 指向当前 UV 的本地文件或其同站点任务 ID。"
            "网页端导入的 UV 使用本地 GLB。展示任务数并经用户确认后提交，再同步登记 `texture_<group>_01`。\n"
            "5. **组装并刷新第 4 页全彩 3D 预览**\n"
            f"   - 全部贴图登记完毕后，直接调用 `POST /api/projects/{project_id}/assemble`（或依次运行 `blender/assemble.py` 与 `blender/apply_proportion.py export-preview --overwrite-base`）把贴图装配进 `work/character.blend` 并刷新 `work/preview_head.glb` / `work/preview_body.glb`。\n"
            "   - 完成后提示用户在 Web 工作室第 4 页点击 **「↻ 刷新状态」** 即可直接预览全彩贴图效果，再继续调比例和 MToon × PBR 材质混搭。"
        )
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "agent_workflow": True,
                "project_id": project_id,
                "revision": proj["revision"],
                "uv_provider": uv_provider,
                "pending_uv_groups": [row["group"] for row in pending_uv],
                "agent_instruction": instruction,
            },
        )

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

    def _handle_upload_stage4_asset(self, project_id: str) -> None:
        body = self._parse_json_or_400(max_bytes=120 * 1024 * 1024)
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        group = str(body.get("group") or "head").strip()
        if not SAFE_SLOT_RE.match(group):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid group: {group!r}"})
            return
        kind = str(body.get("kind") or "texture_glb").strip()
        if kind not in ("texture_glb", "uv_glb", "ref_front", "ref_back"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Unsupported upload kind: {kind!r}"})
            return
        fname = Path(str(body.get("filename") or "upload.bin")).name
        ext = Path(fname).suffix.lower()

        try:
            raw_bytes = self._decode_base64_bytes(str(body.get("content_base64") or ""))
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        pdir = self.store.project_dir(project_id)
        if kind in ("ref_front", "ref_back"):
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"参考图仅支持 PNG/JPG/WEBP: {fname}"})
                return
            refs_dir = pdir / "textures" / "refs"
            refs_dir.mkdir(parents=True, exist_ok=True)
            side = "front" if kind == "ref_front" else "back"
            for old_ext in (".png", ".jpg", ".jpeg", ".webp"):
                old_fp = refs_dir / f"ref_{group}_{side}{old_ext}"
                if old_fp.is_file() and old_ext != ext:
                    old_fp.unlink(missing_ok=True)
            dest = refs_dir / f"ref_{group}_{side}{ext}"
            dest.write_bytes(raw_bytes)
            assets = proj.get("assets") or {}
            groups = proj.get("groups") or {}
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "kind": kind,
                    "group": group,
                    "path": dest.relative_to(pdir).as_posix(),
                    "revision": proj["revision"],
                    "stage4_textures": self._build_stage4_textures_payload(
                        pdir, project_id, assets, groups
                    ),
                },
            )
            return

        if ext not in (".glb", ".gltf"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"3D 模型仅支持 .glb / .gltf: {fname}"})
            return
        slot = f"uv_{group}_01" if kind == "uv_glb" else f"texture_{group}_01"
        tmp_dir = pdir / "work"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(dir=tmp_dir, suffix=ext, delete=False) as tf:
                tf.write(raw_bytes)
                tmp_path = Path(tf.name)
            updated = self.store.register_asset(
                project_id,
                slot,
                tmp_path,
                source_meta={"group": group, "kind": kind, "uploaded_by": "user", "original_filename": fname},
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        assets = updated.get("assets") or {}
        groups = updated.get("groups") or {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "kind": kind,
                "group": group,
                "slot": slot,
                "path": (assets.get(slot) or {}).get("path", ""),
                "revision": updated["revision"],
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir, project_id, assets, groups
                ),
                "files": self._build_files_payload(pdir, project_id, assets),
            },
        )

    def _handle_save_material_styles(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        pdir = self.store.project_dir(project_id)
        clean = self._save_material_styles(pdir, body)
        self._send_json(HTTPStatus.OK, {"ok": True, "material_styles": clean})

    def _run_reapply_on_blend(
        self,
        blend_path: Path,
        ms_path: Path,
        groups_json: Path,
        textures_dir: Path,
        out_vrm: Optional[Path] = None,
        out_check_json: Optional[Path] = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = [
            self.blender_bin,
            "--background",
            "--python",
            str(REAPPLY_MATERIALS_SCRIPT),
            "--",
            "--blend",
            str(blend_path),
            "--material-styles-json",
            str(ms_path),
        ]
        if groups_json.is_file():
            cmd.extend(["--groups-json", str(groups_json)])
        if textures_dir.is_dir():
            cmd.extend(["--textures-dir", str(textures_dir)])
        if out_vrm is not None:
            cmd.extend(["--out-vrm", str(out_vrm)])
        if out_check_json is not None:
            cmd.extend(["--out-vrm-check-json", str(out_check_json)])
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def _handle_reapply_materials(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        req_target = str(body.get("target") or "auto").strip().lower()
        if req_target not in ("auto", "character", "vrm", "both"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"无效的 target 参数: {req_target!r}"})
            return

        pdir = self.store.project_dir(project_id)
        if isinstance(body.get("material_styles"), dict):
            styles = self._save_material_styles(pdir, body["material_styles"])
        else:
            styles = self._load_material_styles(pdir)
        ms_path = pdir / "work" / "material_styles.json"
        if not ms_path.is_file():
            styles = self._save_material_styles(pdir, styles)

        groups_json = pdir / "parts" / "groups.json"
        textures_dir = pdir / "textures"
        char_blend = pdir / "work" / "character.blend"
        base_blend = pdir / "work" / "character_assembly_base.blend"
        vrm_ready_blend = pdir / "work" / "character_vrm_ready.blend"
        out_body_glb = pdir / "work" / "preview_body.glb"
        out_head_glb = pdir / "work" / "preview_head.glb"
        state_json = pdir / "work" / "proportion_state.json"
        out_vrm = pdir / "exports" / "avatar_preview.vrm"
        check_json = pdir / "work" / "vrm_preview_check.json"

        targets: List[str] = []
        if req_target == "character":
            if not char_blend.is_file():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "尚未找到 work/character.blend，请先组装角色模型。"})
                return
            targets.append("character")
        elif req_target == "vrm":
            if not vrm_ready_blend.is_file():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "尚未找到 work/character_vrm_ready.blend，请先完成第 5 步绑骨物理。"})
                return
            targets.append("vrm")
        else:
            if char_blend.is_file():
                targets.append("character")
            if vrm_ready_blend.is_file():
                targets.append("vrm")
            if not targets:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "尚未找到 work/character.blend 或 work/character_vrm_ready.blend，无法热更新材质。"},
                )
                return

        updated_targets: List[str] = []
        cur_rev = expected_rev
        updated_proj = proj

        if "character" in targets:
            proc_c = self._run_reapply_on_blend(char_blend, ms_path, groups_json, textures_dir)
            if proc_c.returncode != 0:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"热更新 character.blend 材质失败 (exit {proc_c.returncode})", "detail": proc_c.stderr[-1200:]},
                )
                return
            if base_blend.is_file():
                proc_b = self._run_reapply_on_blend(base_blend, ms_path, groups_json, textures_dir)
                if proc_b.returncode != 0:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"热更新 character_assembly_base.blend 材质失败 (exit {proc_b.returncode})", "detail": proc_b.stderr[-1200:]},
                    )
                    return
                cmd_exp = [
                    self.blender_bin,
                    "--background",
                    "--python",
                    str(APPLY_SCRIPT),
                    "--",
                    "export-preview",
                    "--character-blend",
                    str(char_blend),
                    "--base-blend",
                    str(base_blend),
                    "--out-body-glb",
                    str(out_body_glb),
                    "--out-head-glb",
                    str(out_head_glb),
                    "--out-state-json",
                    str(state_json),
                ]
                proc_exp = subprocess.run(cmd_exp, capture_output=True, text=True, check=False)
                if proc_exp.returncode != 0:
                    self._send_json(
                        HTTPStatus.INTERNAL_SERVER_ERROR,
                        {"error": f"刷新第 4 页预览 GLB 失败 (exit {proc_exp.returncode})", "detail": proc_exp.stderr[-1200:]},
                    )
                    return
            updated_targets.append("character")
            try:
                updated_proj = self.store.register_asset(
                    project_id,
                    "work_character_blend",
                    char_blend,
                    source_meta={"stage": "materials_reapplied", "preset": styles.get("preset")},
                    expected_revision=cur_rev,
                )
                cur_rev = int(updated_proj["revision"])
            except RevisionConflictError as exc:
                self._send_conflict_or_bad_request(project_id, exc)
                return

        if "vrm" in targets:
            proc_v = self._run_reapply_on_blend(
                vrm_ready_blend,
                ms_path,
                groups_json,
                textures_dir,
                out_vrm=out_vrm,
                out_check_json=check_json,
            )
            if proc_v.returncode != 0:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"无损热更新 VRM 材质失败 (exit {proc_v.returncode})", "detail": proc_v.stderr[-1200:]},
                )
                return
            updated_targets.append("vrm")
            try:
                u1 = self.store.register_asset(
                    project_id,
                    "work_character_vrm_ready",
                    vrm_ready_blend,
                    source_meta={"stage": "materials_reapplied", "preset": styles.get("preset")},
                    expected_revision=cur_rev,
                )
                updated_proj = self.store.register_asset(
                    project_id,
                    "export_avatar_preview",
                    out_vrm,
                    source_meta={"stage": "preview_vrm_materials_reapplied", "preset": styles.get("preset")},
                    expected_revision=int(u1["revision"]),
                )
                cur_rev = int(updated_proj["revision"])
            except RevisionConflictError as exc:
                self._send_conflict_or_bad_request(project_id, exc)
                return

        new_assets = updated_proj.get("assets") or {}
        new_groups = updated_proj.get("groups") or {}
        prop_state = json.loads(state_json.read_text(encoding="utf-8")) if state_json.is_file() else {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated_proj["revision"],
                "updated_targets": updated_targets,
                "material_styles": styles,
                "proportion_state": prop_state,
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir, project_id, new_assets, new_groups
                ),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, new_assets),
                "files": self._build_files_payload(pdir, project_id, new_assets),
            },
        )

    def _handle_assemble_character(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        proj, expected_rev = loaded

        pdir = self.store.project_dir(project_id)
        classified_blend = pdir / "work" / "parts_classified.blend"
        if not classified_blend.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到 work/parts_classified.blend，请先在第 3 页点击「导出 5 组纹理 GLB」。"},
            )
            return

        if isinstance(body.get("material_styles"), dict):
            styles = self._save_material_styles(pdir, body["material_styles"])
        else:
            styles = self._load_material_styles(pdir)
        ms_path = pdir / "work" / "material_styles.json"
        if not ms_path.is_file():
            styles = self._save_material_styles(pdir, styles)

        assets = proj.get("assets") or {}
        groups = proj.get("groups") or {}
        stage4 = self._build_stage4_textures_payload(pdir, project_id, assets, groups)

        group_args: List[str] = []
        textured_groups: List[str] = []
        clay_fallback_groups: List[str] = []
        for grp, row in stage4["groups"].items():
            if row["texture_glb"]["exists"] and row["texture_glb"]["path"]:
                group_args.append(f"{grp}={pdir / row['texture_glb']['path']}")
                textured_groups.append(grp)
            elif row["group_glb"]["exists"] and row["group_glb"]["path"]:
                group_args.append(f"{grp}={pdir / row['group_glb']['path']}")
                clay_fallback_groups.append(grp)

        if not group_args:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未找到任何可用于组装的 group_*.glb 或 texture_*.glb。"},
            )
            return

        out_blend = pdir / "work" / "character.blend"
        base_blend = pdir / "work" / "character_assembly_base.blend"
        out_params = pdir / "work" / "assembly_params.json"
        out_body_glb = pdir / "work" / "preview_body.glb"
        out_head_glb = pdir / "work" / "preview_head.glb"
        state_json = pdir / "work" / "proportion_state.json"

        cmd_asm = [
            self.blender_bin,
            "--background",
            "--python",
            str(ASSEMBLE_SCRIPT),
            "--",
            "--classified-blend",
            str(classified_blend),
            "--material-styles-json",
            str(ms_path),
            "--out-blend",
            str(out_blend),
            "--out-params-json",
            str(out_params),
        ]
        for pair in group_args:
            cmd_asm.extend(["--group-glb", pair])

        proc_asm = subprocess.run(cmd_asm, capture_output=True, text=True, check=False)
        if proc_asm.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 组装失败 (exit {proc_asm.returncode})", "detail": proc_asm.stderr[-1200:]},
            )
            return

        cmd_exp = [
            self.blender_bin,
            "--background",
            "--python",
            str(APPLY_SCRIPT),
            "--",
            "export-preview",
            "--character-blend",
            str(out_blend),
            "--base-blend",
            str(base_blend),
            "--out-body-glb",
            str(out_body_glb),
            "--out-head-glb",
            str(out_head_glb),
            "--out-state-json",
            str(state_json),
            "--overwrite-base",
        ]
        proc_exp = subprocess.run(cmd_exp, capture_output=True, text=True, check=False)
        if proc_exp.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 导出第 4 页预览 GLB 失败 (exit {proc_exp.returncode})", "detail": proc_exp.stderr[-1200:]},
            )
            return

        prop_state = json.loads(state_json.read_text(encoding="utf-8")) if state_json.is_file() else {}
        saved_p = self._extract_proportion_params(prop_state.get("params") or {})
        if self._has_custom_proportion(saved_p):
            cmd_reapply = [
                self.blender_bin,
                "--background",
                "--python",
                str(APPLY_SCRIPT),
                "--",
                "apply",
                "--base-blend",
                str(base_blend),
                "--state-json",
                str(state_json),
                "--out-blend",
                str(out_blend),
                "--out-params-json",
                str(out_params),
            ]
            self._append_proportion_cli_args(cmd_reapply, saved_p)
            proc_re = subprocess.run(cmd_reapply, capture_output=True, text=True, check=False)
            if proc_re.returncode != 0:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"恢复头身比例失败 (exit {proc_re.returncode})", "detail": proc_re.stderr[-1000:]},
                )
                return
            prop_state = json.loads(state_json.read_text(encoding="utf-8"))

        if out_params.is_file():
            try:
                asm_doc = json.loads(out_params.read_text(encoding="utf-8"))
                asm_doc["textured_groups"] = textured_groups
                asm_doc["clay_fallback_groups"] = clay_fallback_groups
                out_params.write_text(
                    json.dumps(asm_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            except Exception:
                pass

        try:
            updated = self.store.register_asset(
                project_id,
                "work_character_blend",
                out_blend,
                source_meta={
                    "stage": "assembled_material_mixed",
                    "preset": styles.get("preset"),
                    "textured_groups": textured_groups,
                    "clay_fallback_groups": clay_fallback_groups,
                },
                expected_revision=expected_rev,
            )
        except RevisionConflictError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return

        new_assets = updated.get("assets") or {}
        asm = json.loads(out_params.read_text(encoding="utf-8")) if out_params.is_file() else {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "textured_groups": textured_groups,
                "clay_fallback_groups": clay_fallback_groups,
                "proportion_state": prop_state,
                "assembly_params": asm,
                "material_styles": styles,
                "stage4_textures": self._build_stage4_textures_payload(
                    pdir, project_id, new_assets, updated.get("groups") or {}
                ),
                "stage56_vrm": self._build_stage56_payload(pdir, project_id, new_assets),
                "files": self._build_files_payload(pdir, project_id, new_assets),
            },
        )

    @classmethod
    def _resolve_rig_fbx_path(cls, pdir: Path, assets: Dict[str, Any]) -> Optional[Path]:
        reg = assets.get("rig_tripo_vrm")
        if isinstance(reg, dict) and isinstance(reg.get("path"), str):
            fp = pdir / reg["path"]
            if fp.is_file():
                return fp
        fallback = pdir / "work" / "rig_tripo_vrm.fbx"
        return fallback if fallback.is_file() else None

    @classmethod
    def _build_stage56_payload(
        cls,
        pdir: Path,
        project_id: str,
        assets: Dict[str, Any],
    ) -> Dict[str, Any]:
        work_dir = pdir / "work"
        exports_dir = pdir / "exports"
        rig_fbx_fp = cls._resolve_rig_fbx_path(pdir, assets)
        check_fp = work_dir / "vrm_preview_check.json"
        if not check_fp.is_file():
            check_fp = exports_dir / "release_check.json"
        vrm_check: Dict[str, Any] = {}
        if check_fp.is_file():
            try:
                vrm_check = json.loads(check_fp.read_text(encoding="utf-8"))
            except Exception:
                vrm_check = {}

        weight_fp = work_dir / "rig_weight_report.json"
        weight_report: Dict[str, Any] = {}
        if weight_fp.is_file():
            try:
                weight_report = json.loads(weight_fp.read_text(encoding="utf-8"))
            except Exception:
                weight_report = {}

        qa_expr_fp = work_dir / "expressions_13_grid.png"
        return {
            "character_blend_exists": (work_dir / "character.blend").is_file(),
            "rig_input_glb_exists": (work_dir / "rig_input_hairless.glb").is_file(),
            "rig_input_meta_exists": (work_dir / "rig_input_meta.json").is_file(),
            "rig_fbx_exists": bool(rig_fbx_fp and rig_fbx_fp.is_file()),
            "rig_fbx_path": rig_fbx_fp.relative_to(pdir).as_posix() if rig_fbx_fp else None,
            "rigged_blend_exists": (work_dir / "character_rigged.blend").is_file(),
            "vrm_ready_blend_exists": (work_dir / "character_vrm_ready.blend").is_file(),
            "pre_expressions_backup_exists": (work_dir / "character_vrm_pre_expressions.blend").is_file(),
            "preview_vrm_exists": (exports_dir / "avatar_preview.vrm").is_file() or (exports_dir / "avatar.vrm").is_file(),
            "springs_json_exists": (work_dir / "springs.json").is_file(),
            "donor_blend_exists": DONOR_VRM_BLEND.is_file(),
            "vrm_check": vrm_check,
            "weight_report": weight_report,
            "expressions_qa_url": (
                f"/api/projects/{project_id}/files/work/expressions_13_grid.png" if qa_expr_fp.is_file() else None
            ),
        }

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
            self.blender_bin,
            "--background",
            "--python",
            str(RIG_WEIGHT_SCRIPT),
            "--",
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
        profile = self._load_character_profile(pdir)
        prof_block = self._format_profile_for_prompt(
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
        body = self._parse_json_or_400(max_bytes=120 * 1024 * 1024)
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
            self.blender_bin,
            "--background",
            "--python",
            str(RIG_WEIGHT_SCRIPT),
            "--",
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
            self.blender_bin,
            "--background",
            "--python",
            str(SPRINGS_VRM_SCRIPT),
            "--",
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
        profile = self._load_character_profile(pdir)
        prof_block = self._format_profile_for_prompt(
            profile,
            focus_role="head",
            include_grouping=False,
            heading="## 当前角色头部与神态特征档案（自动注入，来自 work/character_profile.json）",
        )
        notes_block = f"\n## 用户补充观察与要求\n{notes}\n" if notes else ""

        instruction = (
            f"# Agent VRM 1.0 面部 13 套表情与口型制作任务包 ({project_id} · rev {proj['revision']})\n"
            "- 参考 Skill: `.agents/skills/vrm-facial-expressions/SKILL.md` 与精修手册 `.agents/skills/vrm-facial-expressions/references/eye-eyelid-polish.md`\n\n"
            "## 基准资产状态\n"
            f"- 已绑骨场景 Blend: `projects/{project_id}/work/character_vrm_ready.blend` ({'就绪' if stage56['vrm_ready_blend_exists'] else '需先完成第 5 页绑骨物理'})\n"
            f"- 表情制作前强制备份路径: `projects/{project_id}/work/character_vrm_pre_expressions.blend`\n"
            f"- 输出预览 VRM: `projects/{project_id}/exports/avatar_preview.vrm`\n"
            f"{notes_block}"
            + (f"\n{prof_block}" if prof_block else "")
            + "\n## 执行规范（严格备份恢复 + 适配当前角色身高/头部包围盒）\n"
            "1. **备份与版本核对**。先确认项目版本与任务包一致。首次制作时保留 `character_vrm_pre_eye_fix.blend`，并在眼白验收后更新 `character_vrm_pre_expressions.blend`，全量重跑从已核验的干净基线开始。已有表情只做局部精修时，另备份当前版本并在副本上修，保留已有 Shape Keys 和绑定。\n"
            "2. **核对可见眼白与虹膜的台阶，量出当前眼唇位置**。先看睁眼正面与左右 45°，隔离网格确认眼白实际来自哪个表面。\n"
            f"   - 先运行 `BLENDER --background --python blender/fix_eye_sclera.py -- --blend projects/{project_id}/work/character_vrm_ready.blend --inspect-only --out-report-json projects/{project_id}/work/qa_eye_depth_before.json --out-qa-before projects/{project_id}/work/qa_eye_before.png`，核对双眼的网格、样本、深度和遮挡。\n"
            f"   - 独立眼白需要修时，在工作副本上去掉 `--inspect-only`，加 `--backup-blend projects/{project_id}/work/character_vrm_pre_eye_fix.blend` 与 `--out-qa-after projects/{project_id}/work/qa_eye_after.png`，并将报告输出改为 `qa_eye_depth_after.json`。识别有误时可用 `--eye left IRIS_OBJECT SCLERA_OBJECT` 或 `--eye right IRIS_OBJECT SCLERA_OBJECT` 指定核实过的对象。脚本以虹膜边缘后约 `0.6 mm` 为初始目标。\n"
            "   - 若返回 `manual_required`，或位移为零且肉眼仍有台阶，按精修手册在 Blender 中局部推平已确认的眼白面，或对并入脸部的粗网格添加贴着虹膜曲率的平滑眼白补片。保留眼皮、虹膜轮廓和高光，补片沿用眼区权重并跟随眨眼。\n"
            "   - 对照修复前后同机位图，检查虹膜边缘无台阶、暗缝或盖色，半闭时逐步收拢，闭眼和笑眼时无露白。最后按实际 `Tex_head` 和虹膜包围盒定位眼睑、眉毛和口唇，适配当前头身比例。\n"
            "   - 眼白补片的外缘收在眼窝内。导出后从左右近侧面分别检查睁眼、半闭和全闭，画面要包含太阳穴、耳根和后脑，确认补片没有穿出头部轮廓形成尖片。\n"
            "3. **首次或全量重做时生成 13 套 VRM 1.0 表情与 4×4 QA 图**。迁移已有表情的眼线时，从当前已制作的 Blend 副本开始，保留已有闭眼覆盖和表情绑定，修后另存预览。\n"
            f"   `BLENDER --background --python blender/expressions_vrm.py -- --blend projects/{project_id}/work/character_vrm_ready.blend --out-vrm projects/{project_id}/exports/avatar_preview.vrm --out-vrm-check-json projects/{project_id}/work/vrm_preview_check.json --out-qa-image projects/{project_id}/work/expressions_13_grid.png`\n"
            "4. **沿用睁眼眼线，核验闭合与形变**。\n"
            "   - **睁眼到闭眼使用同一套眼妆**。沿用原上眼线网格和 UV，让它随着眼睑下降，主要压缩局部高度和厚度，再贴合到更平缓的闭合弧。保留角色原来的横向宽度、粗细变化和眼尾形状。全闭时应仍认得出原眼妆，眨眼中途无突缩或换线。\n"
            "   - **内眼角保留自然收尖**。检查闭眼时内侧眼线是否被压到近乎消失或断开。需要补足时只调原眼线内段的局部厚度与贴合，保持眼睑和面部交界平顺。\n"
            "   - **旧资产先做分层诊断**。在当前已制作场景的副本上分别隐藏头发、主眼线和帘片，找出露出背景的孔、皮肤或帘片上的锯齿、真正浮空的眼线。先保住已有的闭合覆盖。原眼线独立且与眼睑吻合时，才用 `BLENDER --background --python blender/fix_eyelid_curtain.py -- --blend WORK_BLEND --migrate-legacy-eyeliner --eyeliner-left LEFT_MESH --eyeliner-right RIGHT_MESH --out-vrm QA_VRM` 生成待验收副本。\n"
            "   - **脚本不适配时按精修手册局部处理**。眼白和眼线同网格时，按睁眼轮廓与 UV 隔离主眼线，只让这部分随眼睑压缩。遇到覆盖缺口或接缝先修眼睑，再做眼线贴合。以正面、左右 45°、微仰角和完整眨眼过程验收，发现浮空、锯齿、碎片、露白或眼妆明显变形时保留测试副本，暂停登记。\n"
            "   - 检查 `work/expressions_13_grid.png`：半眨眼不出现双线分离、闭眼睫毛紧贴无浮空、开心笑眼 `happy` 无下方杂线、`aa/oh/ou` 口型呈圆润拱形且口腔内壁红润无白斑。\n"
            f"   - 首次制作或从对应备份重跑帘片时，若粗糙脸部三角面导致闭眼后上眼皮纹理拉伸成波浪线、拖出灰褐阴影边或半闭眼高处残留旧眼线，运行 `BLENDER --background --python blender/fix_eyelid_curtain.py -- --blend projects/{project_id}/work/character_vrm_ready.blend --backup-blend projects/{project_id}/work/character_vrm_pre_eyelid_fix.blend --restore-backup --crease-style moving_crease --out-vrm projects/{project_id}/exports/avatar_preview.vrm --out-vrm-check-json projects/{project_id}/work/vrm_preview_check.json --out-qa-before projects/{project_id}/work/qa_eyelid_before.png --out-qa-after projects/{project_id}/work/qa_eyelid_after.png`（如需极简纯肤色闭眼可改用 `--crease-style clean`），安装平滑纯肤色眼睑帘片、动态跟随双眼皮并同步 MToon 阴影贴图。\n"
            "   - **眼睑和眼线贴合**。在正面、左右 45° 和微仰角检查 `blink=0.00/0.50/1.00`。量眼线到当前眼睑的局部深度，沿变形后的眼睑逐点投射并平滑。眼线可从约 `0.12–0.35 mm` 的局部离面量起调。验收时全闭严实，正面、左右斜视和微仰角均无浮空、露白、穿插或闪烁。\n"
            "   - **眼角交错露出**。从正面和左右 45° 拖动 `blink=0.50/0.75/0.84/0.90/0.95/1.00`，逐段看内外眼角。定位交错的多余残片或帘片后，局部增加眼睑覆盖并将残片收进眼皮。让过渡向两侧平滑衰减，保留主眼线及眼尾，确保过程中无断层、缝隙或旧线闪露。\n"
            "   - **上眼皮硬棱**。用同色漫反射和无光照对照区分几何接缝与色差。把补片上边缘贴回脸部表面并顺着切线过渡，必要时仅柔化最上沿。半闭与全闭正斜视都应没有宽硬边或亮边，盖住眼球的部位保持实心。\n"
            "   - **保留下睫毛**。用修前同姿势特写区分残线和原有眼妆。清理前确认线条来自网格还是贴图，保护原有下睫毛的网格和贴图区域。具体诊断见精修手册。\n"
            "   - **局部精修验收**。和最近通过验收的版本同机位对照，从正面、左右 45° 和微仰角连续拖动眨眼，核对睁眼、半闭、将闭和全闭。目标硬边应有可见改善，半闭无新增碎片，原有下睫毛在应可见的阶段保持轮廓和细节。任一项退化即暂停登记。若已登记，同步恢复上次验收通过的 Blend、VRM 和验收图，按当前版本重新登记两项资产。\n"
            "   - 复查 `work/qa_eyelid_after.png` 和导出的 VRM。睁眼双眼皮居中并保留腮红，半闭无高处残影，笑眼两侧干净，五种口型和 13 个表情绑定完整。\n"
            f"   - 目视验收通过且本轮授权使用修复版后，依次登记 `work_character_vrm_ready` 和 `export_avatar_preview`，使用 `python3 -m server.cli asset-register --id {project_id} --slot SLOT --file VERIFIED_FILE --expected-revision <当前版本>`。第二次使用第一次返回的 revision。遇到冲突即停止登记并同步状态。\n"
            "5. 在第 6 页「表情制作」点击 **「↻ 刷新预览」**，复查正面特写、左 45°、右 45° 和微仰角，验收睁眼眼白、眼线贴合、眨眼过程、笑眼和口型循环。"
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
        _, expected_rev = loaded

        pdir = self.store.project_dir(project_id)
        vrm_ready = pdir / "work" / "character_vrm_ready.blend"
        pre_backup = pdir / "work" / "character_vrm_pre_expressions.blend"
        if not vrm_ready.is_file() and not pre_backup.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "尚未生成 work/character_vrm_ready.blend，请先完成第 5 页「绑骨物理」装配。"},
            )
            return

        if not pre_backup.is_file():
            shutil.copy2(vrm_ready, pre_backup)
        else:
            shutil.copy2(pre_backup, vrm_ready)

        out_vrm = pdir / "exports" / "avatar_preview.vrm"
        check_json = pdir / "work" / "vrm_preview_check.json"
        qa_grid = pdir / "work" / "expressions_13_grid.png"
        cmd = [
            self.blender_bin,
            "--background",
            "--python",
            str(EXPRESSIONS_VRM_SCRIPT),
            "--",
            "--blend",
            str(vrm_ready),
            "--out-vrm",
            str(out_vrm),
            "--out-vrm-check-json",
            str(check_json),
            "--out-qa-image",
            str(qa_grid),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender 生成 13 套表情失败 (exit {proc.returncode})", "detail": proc.stderr[-1200:]},
            )
            return

        try:
            u1 = self.store.register_asset(
                project_id,
                "work_character_vrm_ready",
                vrm_ready,
                source_meta={"stage": "expressions_13"},
                expected_revision=expected_rev,
            )
            updated = self.store.register_asset(
                project_id,
                "export_avatar_preview",
                out_vrm,
                source_meta={"stage": "preview_vrm_with_expressions"},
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

    def _handle_set_provider(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        _, expected_rev = loaded
        provider = str(body.get("provider") or "").strip()
        try:
            updated = self.store.set_default_provider(
                project_id, provider, expected_revision=expected_rev
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "default_provider": updated["default_provider"],
            },
        )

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

    @staticmethod
    def _update_ref_prompts_file(pdir: Path, updates: Dict[str, str]) -> Dict[str, str]:
        prompts_path = pdir / "work" / "ref_prompts.json"
        prompts_path.parent.mkdir(parents=True, exist_ok=True)
        cur: Dict[str, str] = {}
        if prompts_path.is_file():
            try:
                loaded = json.loads(prompts_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cur = {str(k): str(v) for k, v in loaded.items() if isinstance(k, str)}
            except Exception:
                cur = {}
        for k, v in updates.items():
            if not SAFE_SLOT_RE.match(k):
                continue
            val = str(v or "")
            if val.strip():
                cur[k] = val
            else:
                cur.pop(k, None)
        tmp = prompts_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, prompts_path)
        return cur

    @staticmethod
    def _load_character_profile(pdir: Path) -> Dict[str, Any]:
        prof_path = pdir / "work" / "character_profile.json"
        if not prof_path.is_file():
            return {}
        try:
            loaded = json.loads(prof_path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _save_character_profile(pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
        prof_path = pdir / "work" / "character_profile.json"
        hints_raw = payload.get("grouping_hints")
        hints: Dict[str, str] = {}
        if isinstance(hints_raw, dict):
            for k in ("head", "hair", "upper_body", "lower_body", "accessories", "physics_notes"):
                v = str(hints_raw.get(k) or "").strip()
                if v:
                    hints[k] = v
        elif isinstance(hints_raw, str) and hints_raw.strip():
            hints["physics_notes"] = hints_raw.strip()

        doc: Dict[str, Any] = {
            "summary": str(payload.get("summary") or "").strip(),
            "style_notes": str(payload.get("style_notes") or "").strip(),
            "head_features": str(payload.get("head_features") or "").strip(),
            "body_features": str(payload.get("body_features") or "").strip(),
            "grouping_hints": hints,
        }
        has_any = any([doc["summary"], doc["style_notes"], doc["head_features"], doc["body_features"], hints])
        if not has_any:
            prof_path.unlink(missing_ok=True)
            return {}
        doc["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        prof_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = prof_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, prof_path)
        return doc

    @staticmethod
    def _format_profile_for_prompt(
        profile: Dict[str, Any],
        *,
        focus_role: str = "all",
        include_grouping: bool = False,
        heading: str = "## 角色特征档案",
    ) -> str:
        if not isinstance(profile, dict) or not profile:
            return ""
        lines: List[str] = []
        if profile.get("summary"):
            lines.append(f"- 角色概述: {profile['summary']}")
        if focus_role in ("all", "head") and profile.get("head_features"):
            lines.append(f"- 头部与发型特征: {profile['head_features']}")
        if focus_role in ("all", "body") and profile.get("body_features"):
            lines.append(f"- 身体与服装特征: {profile['body_features']}")
        if profile.get("style_notes"):
            lines.append(f"- 画风与材质: {profile['style_notes']}")
        if include_grouping and isinstance(profile.get("grouping_hints"), dict):
            hints = profile["grouping_hints"]
            for k in ("head", "hair", "upper_body", "lower_body", "accessories", "physics_notes"):
                if hints.get(k):
                    lines.append(f"- 分组提示 ({k}): {hints[k]}")
        if not lines:
            return ""
        return heading + "\n" + "\n".join(lines) + "\n"

    @staticmethod
    def _load_view_prefs(pdir: Path) -> Dict[str, Any]:
        vp_path = pdir / "work" / "view_prefs.json"
        if not vp_path.is_file():
            return {"model_yaw_deg": -90}
        try:
            loaded = json.loads(vp_path.read_text(encoding="utf-8"))
            yaw = int(loaded.get("model_yaw_deg", -90))
            if yaw not in (-90, 0, 90, 180):
                yaw = -90
            return {"model_yaw_deg": yaw}
        except Exception:
            return {"model_yaw_deg": -90}

    @staticmethod
    def _save_view_prefs(pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            yaw = int(payload.get("model_yaw_deg", -90))
        except (TypeError, ValueError):
            raise ValueError("model_yaw_deg must be one of -90, 0, 90, 180")
        if yaw not in (-90, 0, 90, 180):
            raise ValueError("model_yaw_deg must be one of -90, 0, 90, 180")
        doc = {
            "model_yaw_deg": yaw,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        vp_path = pdir / "work" / "view_prefs.json"
        vp_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = vp_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, vp_path)
        return {"model_yaw_deg": yaw}

    def _handle_profile_extract_bundle(self, project_id: str) -> None:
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
        found_refs: List[str] = []
        for slot in REF_SLOTS_ORDER:
            rel = self._find_image_rel(pdir, assets, slot)
            if rel and (pdir / rel).is_file():
                found_refs.append(f"- `{slot}`: `projects/{project_id}/{rel}`")
        if not found_refs:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "请先在第 1 页上传参考图（至少上传全身三视图参考或任意视图），再生成特征提取任务包。"},
            )
            return

        notes = str(body.get("notes") or "").strip()
        notes_line = f"\n- 补充关注点：{notes}" if notes else ""
        instruction = (
            f"# Agent 角色视觉特征提取任务包 ({project_id} · rev {proj['revision']})\n"
            f"- 输出文件: `projects/{project_id}/work/character_profile.json`{notes_line}\n\n"
            f"## 待识别参考图（请用 `read_file` 逐张目视检查）\n"
            + "\n".join(found_refs)
            + "\n\n## 请提取并写入如下 JSON 结构（简明、客观描述可见视觉特征，避免臆测）\n"
            "```json\n"
            "{\n"
            '  "summary": "角色整体身份/服装风格的 1-2 句概括",\n'
            '  "style_notes": "赛璐璐平涂/渐变/材质质感说明",\n'
            '  "head_features": "发色渐变、发型/发束/刘海、瞳色特征（含左右异色眼）、耳饰或头饰",\n'
            '  "body_features": "上衣/外套/领饰、下装/裙裤、袜鞋与尾饰等身体可见服装配件",\n'
            '  "grouping_hints": {\n'
            '    "head": "第3步应归入 head 的面部部件提示",\n'
            '    "hair": "应归入 hair 的头发及头部小发饰提示",\n'
            '    "upper_body": "应归入 upper_body 的上装/手臂部件提示",\n'
            '    "lower_body": "应归入 lower_body 的下装/内衬裤/腿袜鞋提示",\n'
            '    "accessories": "应归入 accessories 的身体大件独立配饰提示",\n'
            '    "physics_notes": "哪些柔性部件需绑物理骨（长发/裙摆/尾/飘带），哪些需保持 fixed"\n'
            "  }\n"
            "}\n"
            "```\n\n"
            "## 完成后步骤\n"
            f"1. 将上述 JSON 写入 `projects/{project_id}/work/character_profile.json`。\n"
            "2. 提醒用户在 Web 工作室第 1 页点击 **「↻ 刷新特征」**，之后第 1~3 页的生成提示词与任务包会自动融入这些特征！"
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

    def _handle_save_character_profile(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        pdir = self.store.project_dir(project_id)
        doc = self._save_character_profile(pdir, body)
        self._send_json(HTTPStatus.OK, {"ok": True, "character_profile": doc})

    def _handle_save_view_prefs(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        pdir = self.store.project_dir(project_id)
        try:
            prefs = self._save_view_prefs(pdir, body)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, {"ok": True, "view_prefs": prefs})

    def _handle_save_ref_prompts(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        updates: Dict[str, str] = {}
        if isinstance(body.get("prompts"), dict):
            updates.update({str(k): str(v or "") for k, v in body["prompts"].items()})
        elif body.get("slot"):
            updates[str(body["slot"]).strip()] = str(body.get("prompt") or "")
        else:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Provide 'prompts' object or 'slot'+'prompt'"})
            return

        pdir = self.store.project_dir(project_id)
        doc = self._update_ref_prompts_file(pdir, updates)
        self._send_json(HTTPStatus.OK, {"ok": True, "ref_prompts": doc})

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

        model = str(body.get("model") if body.get("model") is not None else default_model).strip()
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
            model = model or default_model
            if model not in OPENAI_IMAGE_MODELS:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"不支持的 GPT Image 模型 {model!r}"})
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
            self._update_ref_prompts_file(pdir, {target_slot: prompt})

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
            profile = self._load_character_profile(pdir)
            prof_block = self._format_profile_for_prompt(profile, focus_role=focus_role, heading="## 角色特征档案（自动注入）")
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
            target_slot = str(params.get("target_slot") or self._next_candidate_slot(pdir, proj.get("assets") or {}, role))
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

    @staticmethod
    def _extract_proportion_params(src: Dict[str, Any]) -> Dict[str, float]:
        def _f(key: str, default: float) -> float:
            try:
                val = src.get(key, default)
                return float(default if val is None else val)
            except (TypeError, ValueError):
                return float(default)

        return {
            "scale_mul": _f("scale_mul", 1.0),
            "head_scale_width": _f("head_scale_width", 1.0),
            "head_scale_depth": _f("head_scale_depth", 1.0),
            "head_scale_height": _f("head_scale_height", 1.0),
            "body_scale_mul": _f("body_scale_mul", 1.0),
            "body_scale_width": _f("body_scale_width", 1.0),
            "body_scale_depth": _f("body_scale_depth", 1.0),
            "body_scale_height": _f("body_scale_height", 1.0),
            "offset_front_m": _f("offset_front_m", 0.0),
            "offset_up_m": _f("offset_up_m", 0.0),
            "offset_right_m": _f("offset_right_m", 0.0),
            "pitch_deg": _f("pitch_deg", 0.0),
        }

    @staticmethod
    def _has_custom_proportion(p: Dict[str, float]) -> bool:
        scale_keys = (
            "scale_mul",
            "head_scale_width",
            "head_scale_depth",
            "head_scale_height",
            "body_scale_mul",
            "body_scale_width",
            "body_scale_depth",
            "body_scale_height",
        )
        if any(abs(p.get(k, 1.0) - 1.0) > 1e-4 for k in scale_keys):
            return True
        if any(abs(p.get(k, 0.0)) > 1e-5 for k in ("offset_front_m", "offset_up_m", "offset_right_m")):
            return True
        return abs(p.get("pitch_deg", 0.0)) > 1e-3

    @staticmethod
    def _append_proportion_cli_args(cmd: List[str], p: Dict[str, float]) -> None:
        cmd.extend(
            [
                "--scale-mul",
                f"{p['scale_mul']:.5f}",
                "--head-scale-width",
                f"{p['head_scale_width']:.5f}",
                "--head-scale-depth",
                f"{p['head_scale_depth']:.5f}",
                "--head-scale-height",
                f"{p['head_scale_height']:.5f}",
                "--body-scale-mul",
                f"{p['body_scale_mul']:.5f}",
                "--body-scale-width",
                f"{p['body_scale_width']:.5f}",
                "--body-scale-depth",
                f"{p['body_scale_depth']:.5f}",
                "--body-scale-height",
                f"{p['body_scale_height']:.5f}",
                "--offset-front-m",
                f"{p['offset_front_m']:.5f}",
                "--offset-up-m",
                f"{p['offset_up_m']:.5f}",
                "--offset-right-m",
                f"{p['offset_right_m']:.5f}",
                "--pitch-deg",
                f"{p['pitch_deg']:.3f}",
            ]
        )

    def _handle_proportion_agent_bundle(self, project_id: str) -> None:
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
        concept_rel = self._find_image_rel(pdir, assets, "concept_three_view")
        state_path = pdir / "work" / "proportion_state.json"
        prop_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        cur_p = self._extract_proportion_params(prop_state.get("params") or {})
        cur_m = prop_state.get("current_metrics") or prop_state.get("metrics") or {}
        notes = str(body.get("notes") or "").strip()

        profile = self._load_character_profile(pdir)
        prof_block = self._format_profile_for_prompt(
            profile,
            focus_role="all",
            include_grouping=False,
            heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
        )
        notes_block = f"\n## 用户补充调节意向\n{notes}\n" if notes else ""
        ref_line = (
            f"- 原画全身三视图对照: `projects/{project_id}/{concept_rel}`\n"
            if concept_rel
            else "- 原画全身三视图: 暂未上传（请以人体比例美感与头身协调度为准）\n"
        )

        instruction = (
            f"# Agent 视觉校准头身与三轴比例任务包 ({project_id} · rev {proj['revision']})\n\n"
            "## 基准资产与当前数值\n"
            f"- 基准 Blend（用于 `apply_proportion.py`）: `projects/{project_id}/work/character_assembly_base.blend`\n"
            f"- 输出 Blend: `projects/{project_id}/work/character.blend`\n"
            f"- 比例状态 JSON: `projects/{project_id}/work/proportion_state.json`\n"
            f"{ref_line}"
            f"- 当前实测指标: 头身比 `{cur_m.get('heads_tall', '?')}` · 头顶身高 `{cur_m.get('skull_total_height_m', '?')} m`\n"
            f"- 当前参数: `{json.dumps(cur_p, ensure_ascii=False)}`\n"
            f"{notes_block}"
            + (f"\n{prof_block}" if prof_block else "")
            + "\n## 执行步骤（严格基于视觉对比而非硬编码比例）\n"
            "1. **渲染当前角色正/侧/背视图并与原画三视图比对**：\n"
            f"   - 若有需要，运行 `blender/render_preview.py render --model projects/{project_id}/work/preview_body.glb` 或直接用 Blender 打开 `work/character.blend` 渲染正/左/背正交对比图。\n"
            "   - 目视对比：目标角色整体头身比、头部宽度/厚度/高度是否显宽或扁、肩宽/身厚/身高比例、颈部前后/上下接缝及微仰/低头姿态。\n"
            "2. **计算适合本角色的 12 维比例参数并应用**：\n"
            "   - 头部倍率: `--scale-mul`, `--head-scale-width` (左右), `--head-scale-depth` (前后), `--head-scale-height` (上下)\n"
            "   - 身体倍率: `--body-scale-mul`, `--body-scale-width` (肩胯左右), `--body-scale-depth` (前后厚度), `--body-scale-height` (纵向身高)\n"
            "   - 颈部接缝与仰俯角: `--offset-front-m`, `--offset-up-m`, `--offset-right-m`, `--pitch-deg`\n"
            "   - 调用示例：\n"
            f"     `BLENDER --background --python blender/apply_proportion.py -- apply --base-blend projects/{project_id}/work/character_assembly_base.blend --state-json projects/{project_id}/work/proportion_state.json --out-blend projects/{project_id}/work/character.blend --out-params-json projects/{project_id}/work/assembly_params.json --scale-mul <v> --head-scale-width <v> --head-scale-depth <v> --head-scale-height <v> --body-scale-mul <v> --body-scale-width <v> --body-scale-depth <v> --body-scale-height <v> --offset-front-m <v> --offset-up-m <v> --offset-right-m <v> --pitch-deg <v>`\n"
            f"   - 也可直接 `POST /api/projects/{project_id}/proportion`（带上 `expected_revision` 和上述字段）让后端自动写回并更新 revision。\n"
            "3. **通知用户验证**：请用户在第 4 页点击 **「↻ 刷新状态」**（或刷新页面）检查最新头身比与颈部衔接效果。"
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

    def _handle_neck_fix_agent_bundle(self, project_id: str) -> None:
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
                {"error": "尚未生成 work/character.blend，请先在第 4 页完成模型组装。"},
            )
            return

        assets = proj.get("assets") or {}
        concept_rel = self._find_image_rel(pdir, assets, "concept_three_view")
        state_path = pdir / "work" / "proportion_state.json"
        try:
            prop_state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prop_state = {}
        pivot_w = prop_state.get("pivot_world") if isinstance(prop_state, dict) else None
        if isinstance(pivot_w, list) and len(pivot_w) == 3 and all(type(coord) in (int, float) for coord in pivot_w):
            pivot_line = f"- 现有比例状态中的颈部枢轴 `pivot_world` 为 `{json.dumps(pivot_w)}`，在模型上核对后使用。\n"
        else:
            pivot_line = "- 从当前模型的头颈接缝定位取景中心。\n"
        notes = str(body.get("notes") or "").strip()
        notes_block = f"\n## 用户补充观察与要求\n{notes}\n" if notes else ""
        ref_line = (
            f"- 可对照 `projects/{project_id}/{concept_rel}` 中的下颌、颈部、衣领轮廓与材质。\n"
            if concept_rel
            else ""
        )
        revision = proj["revision"]
        backup_dir = f"projects/{project_id}/work/neck_fix_backups/rev-{revision}"

        instruction = (
            f"# Agent 头颈衔接缺口与几何过渡修复任务包 ({project_id} · rev {revision})\n\n"
            "## 待修补资产与基准信息\n"
            f"- 目标场景 Blend: `projects/{project_id}/work/character.blend`\n"
            f"{pivot_line}"
            f"{ref_line}"
            f"{notes_block}"
            "\n## 执行步骤\n"
            f"1. **核对版本并备份**。用 `python3 -m server.cli project-get --id {project_id}` 核对当前版本为 rev {revision}。"
            "版本不一致时停止写入，刷新项目并重新生成任务包。\n"
            f"   - 将 `work/character.blend` 备份到 `{backup_dir}/character_pre_neck_fix.blend`，"
            "并把现有的 `work/character_assembly_base.blend` 和 `work/proportion_state.json` 按原文件名备份到同一目录。"
            "重复修复时使用新的备份目录，保留已有备份。\n"
            "2. **多角度颈部特写诊断**：\n"
            "   - 在 Blender 围绕实际头颈接缝渲染正面、两侧、背面和微仰视特写，保存为 `work/qa_neck_before.png`。"
            "确认问题出在接缝、颈围过渡、局部错位还是衣领内露底。\n"
            "3. **局部修补**。在工作副本中编辑 `Tex_upper_body` 与 `Tex_head` 的接缝，保持当前头身比例和其他部位的形状。\n"
            "   - 优先延展已有颈部边界顶点，按当前模型的下颌和后颈轮廓决定收口和衔接深度。"
            "若颈部网格缺失，仅补建连接衣领和头部所需的过渡网格，参照邻近皮肤 UV。\n"
            "   - 保持肤色区 UV 和法线连续，保留原有贴图、MToon/PBR 材质、`Tex_*` 集合与 `acc_texture_group` / `acc_physics_group` 属性。\n"
            "4. **对照检查并更新预览**。以相同机位渲染 `work/qa_neck_after.png`，"
            "对照确认缺口闭合、下巴及衣领无穿出、侧面曲线连贯。通过后再次确认版本一致，再将修复结果写回 `work/character.blend`。\n"
            "   - 使用 `--overwrite-base --reset-params` 将修复后的模型设为新比例基准。"
            "已保存的比例会保留在模型几何中，页面滑块回到默认值，避免重复应用旧比例。\n"
            f"     `BLENDER --background --python blender/apply_proportion.py -- export-preview --character-blend projects/{project_id}/work/character.blend --base-blend projects/{project_id}/work/character_assembly_base.blend --out-body-glb projects/{project_id}/work/preview_body.glb --out-head-glb projects/{project_id}/work/preview_head.glb --out-state-json projects/{project_id}/work/proportion_state.json --overwrite-base --reset-params`\n"
            f"   - 登记修复资产 `python3 -m server.cli asset-register --id {project_id} --slot work_character_blend --file projects/{project_id}/work/character.blend --expected-revision {revision}`。"
            "若登记产生版本冲突，停止写入并同步最新状态。\n"
            "5. **在第 4 页验收**。交付修复前后对照图，请用户点击 **「↻ 刷新状态」** 检查新预览。"
            "重新执行组装会从原始分组 GLB 重建模型，覆盖本次修复。"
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

    def _handle_apply_proportion(self, project_id: str) -> None:
        try:
            body = self._read_json_body()
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        expected_rev = body.get("expected_revision")
        if expected_rev is not None and int(expected_rev) != int(proj["revision"]):
            self._send_json(
                HTTPStatus.CONFLICT,
                {
                    "error": f"Revision conflict: expected {expected_rev}, current is {proj['revision']}",
                    "current_revision": proj["revision"],
                },
            )
            return

        pdir = self.store.project_dir(project_id)
        base_blend = pdir / "work" / "character_assembly_base.blend"
        state_json = pdir / "work" / "proportion_state.json"
        out_blend = pdir / "work" / "character.blend"
        out_params = pdir / "work" / "assembly_params.json"
        if not base_blend.is_file() or not state_json.is_file():
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "Proportion baseline not initialized for this project"},
            )
            return

        p = self._extract_proportion_params(body)

        cmd = [
            self.blender_bin,
            "--background",
            "--python",
            str(APPLY_SCRIPT),
            "--",
            "apply",
            "--base-blend",
            str(base_blend),
            "--state-json",
            str(state_json),
            "--out-blend",
            str(out_blend),
            "--out-params-json",
            str(out_params),
        ]
        self._append_proportion_cli_args(cmd, p)
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender apply failed (exit {proc.returncode})", "detail": proc.stderr[-1200:]},
            )
            return

        prev_meta = ((proj.get("assets") or {}).get("work_character_blend") or {}).get("source_meta") or {}
        next_meta: Dict[str, Any] = {
            "stage": "assembled_mtoon_user_proportioned",
            **{k: round(v, 4 if "scale" in k else (2 if k == "pitch_deg" else 5)) for k, v in p.items()},
        }
        if isinstance(prev_meta.get("textured_groups"), list):
            next_meta["textured_groups"] = prev_meta["textured_groups"]
        if isinstance(prev_meta.get("clay_fallback_groups"), list):
            next_meta["clay_fallback_groups"] = prev_meta["clay_fallback_groups"]

        try:
            updated = self.store.register_asset(
                project_id,
                "work_character_blend",
                out_blend,
                source_meta=next_meta,
                expected_revision=expected_rev,
            )
        except RevisionConflictError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return

        prop_state = json.loads(state_json.read_text(encoding="utf-8"))
        asm = json.loads(out_params.read_text(encoding="utf-8")) if out_params.is_file() else {}
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "revision": updated["revision"],
                "proportion_state": prop_state,
                "assembly_params": asm,
            },
        )

    def _build_settings_payload(self) -> Dict[str, Any]:
        return {
            "settings": self.settings_store.load(),
            "providers": self.settings_store.inspect_providers(),
            "blender": self.settings_store.inspect_blender(self.blender_bin),
            "config_path": self.settings_store.display_config_path(),
        }

    def _handle_save_settings(self) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        try:
            self.settings_store.save(body)
            cfg_bin = self.settings_store.load().get("blender_bin", "")
            if cfg_bin:
                resolved_bin = self.settings_store.resolve_path(cfg_bin)
                if resolved_bin.exists():
                    self.server.blender_bin = str(resolved_bin)  # type: ignore[attr-defined]
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, {"ok": True, **self._build_settings_payload()})

    def _handle_import_key_file(self) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        provider = str(body.get("provider") or "").strip()
        filename = str(body.get("filename") or "").strip()
        content = body.get("content")
        if content is None and body.get("content_base64"):
            b64_raw = str(body.get("content_base64") or "").strip()
            if "," in b64_raw and b64_raw.startswith("data:"):
                b64_raw = b64_raw.split(",", 1)[1]
            try:
                content = base64.b64decode(b64_raw, validate=True).decode("utf-8")
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"无效的文本密钥文件编码: {exc}"})
                return
        try:
            self.settings_store.import_key_file(provider, str(content or ""), filename=filename)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, {"ok": True, **self._build_settings_payload()})

    def _handle_clear_key(self) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        provider = str(body.get("provider") or "").strip()
        delete_file = bool(body.get("delete_managed_file", True))
        try:
            self.settings_store.clear_key_file(provider, delete_managed_file=delete_file)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, {"ok": True, **self._build_settings_payload()})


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
        self.settings_store = settings_store or SettingsStore()
        self.openai_image_submit_lock = threading.Lock()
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
