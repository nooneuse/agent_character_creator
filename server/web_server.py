# SPDX-License-Identifier: Apache-2.0
"""Lightweight local HTTP server for interactive 3D head-body proportion studio."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.project_store import ProjectNotFoundError, ProjectStore, RevisionConflictError
from server.providers.tokenhub import TokenHubClient, load_api_key as load_tokenhub_key
from server.providers.tripo_v3 import TripoV3Client, load_api_key as load_tripo_key
from server.release_service import find_blender_bin, run_release_export


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROJECTS_ROOT = REPO_ROOT / "projects"
WEB_ROOT = REPO_ROOT / "web"
APPLY_SCRIPT = REPO_ROOT / "blender" / "apply_proportion.py"
ALIGN_SCRIPT = REPO_ROOT / "blender" / "align_views.py"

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
}

ALLOWED_UPLOAD_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".fbx", ".glb", ".gltf", ".obj", ".json"}
SAFE_SLOT_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")


def _key_configured(loader: Any) -> bool:
    try:
        return bool(loader())
    except Exception:
        return False


def _provider_status() -> Dict[str, Any]:
    """Return non-sensitive boolean credential availability for supported providers."""
    th_ok = _key_configured(load_tokenhub_key)
    tr_ok = _key_configured(load_tripo_key)
    gem_ok = bool(os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip())
    return {
        "tokenhub": {
            "configured": th_ok,
            "env_var": "TOKENHUB_API_KEY",
            "key_file_env": "TOKENHUB_KEY_FILE",
            "label": "腾讯云 TokenHub (Tripo 3D API)",
        },
        "tripo_cn": {
            "configured": tr_ok,
            "env_var": "TRIPO_API_KEY",
            "key_file_env": "TRIPO_KEY_FILE",
            "label": "Tripo 官方 API v3 (国内站)",
        },
        "tripo_global": {
            "configured": tr_ok,
            "env_var": "TRIPO_API_KEY",
            "key_file_env": "TRIPO_KEY_FILE",
            "label": "Tripo 官方 API v3 (国际站)",
        },
        "gemini": {
            "configured": gem_ok,
            "env_var": "GEMINI_API_KEY",
            "key_file_env": "GOOGLE_API_KEY",
            "label": "Gemini 生图 / 审图模型",
        },
        "manual_web": {
            "configured": True,
            "env_var": "",
            "key_file_env": "",
            "label": "手动 / Agent 浏览器工作流 (无需密钥)",
        },
    }


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "AgentCharacterCreatorStudio/0.1"

    @property
    def store(self) -> ProjectStore:
        return self.server.store  # type: ignore[attr-defined]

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
        if path == "/api/providers/status":
            self._send_json(HTTPStatus.OK, {"providers": _provider_status()})
            return
        if path == "/api/projects":
            self._send_json(HTTPStatus.OK, {"projects": self.store.list_projects(), "provider_status": _provider_status()})
            return

        parts = [urllib.parse.unquote(p) for p in path.split("/") if p]
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "projects":
            self._handle_project_get(parts[2])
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
        for cand in ("exports/avatar.vrm", "exports/avatar_preview.vrm"):
            if (pdir / cand).is_file():
                vrm_rel = cand
                break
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
            for prev_name in (f"{fp.stem}_tripo_preview.png", f"{fp.stem}_preview.png", f"{slot}_tripo_preview.png"):
                if (fp.parent / prev_name).is_file():
                    preview_rel = (fp.parent / prev_name).relative_to(pdir).as_posix()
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
                "groups": groups,
                "reference_images": self._build_reference_images_payload(pdir, project_id, assets),
                "candidates": self._build_candidates_payload(pdir, project_id, assets, selected),
                "provider_status": _provider_status(),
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
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "projects":
            project_id = parts[2]
            sub = "/".join(parts[3:])
            post_routes = {
                "proportion": self._handle_apply_proportion,
                "export-release": self._handle_export_release,
                "ref-review": self._handle_save_ref_review,
                "assets/upload": self._handle_asset_upload,
                "images/mirror": self._handle_mirror_image,
                "candidates/select": self._handle_select_candidates,
                "groups": self._handle_save_groups,
                "provider": self._handle_set_provider,
                "jobs/submit": self._handle_submit_job,
            }
            handler = post_routes.get(sub)
            if handler is not None:
                handler(project_id)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})

    def _parse_json_or_400(self) -> Optional[Dict[str, Any]]:
        try:
            body = self._read_json_body()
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
        default_provider = str(body.get("default_provider") or "tokenhub").strip()
        if default_provider not in ("tokenhub", "tripo_cn", "tripo_global", "manual_web"):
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
        try:
            updated = self.store.set_groups(
                project_id,
                texture_groups=tex_groups,
                physics_groups=phy_groups,
                expected_revision=expected_rev,
            )
        except Exception as exc:
            self._send_conflict_or_bad_request(project_id, exc)
            return
        self._send_json(
            HTTPStatus.OK,
            {"ok": True, "revision": updated["revision"], "groups": updated["groups"]},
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

        pstatus = _provider_status()
        if provider not in pstatus or provider == "gemini":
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

        if provider == "manual_web":
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "manual_web 模式不通过远端 API 提交任务，请在浏览器或本地下载后上传模型。"},
            )
            return
        if not prov_info["configured"]:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Provider {provider!r} 缺少凭据，请配置环境变量 {prov_info['env_var']} 后再真实提交。"},
            )
            return

        try:
            if provider == "tokenhub":
                client = TokenHubClient()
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
                client_v3 = TripoV3Client(region=region)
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
        out["files"] = self._build_files_payload(pdir, project_id, proj.get("assets") or {})
        self._send_json(HTTPStatus.OK, out)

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

        scale_mul = float(body.get("scale_mul", 1.0))
        offset_front_m = float(body.get("offset_front_m", 0.0))
        offset_up_m = float(body.get("offset_up_m", 0.0))
        offset_right_m = float(body.get("offset_right_m", 0.0))
        pitch_deg = float(body.get("pitch_deg", 0.0))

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
            "--scale-mul",
            f"{scale_mul:.5f}",
            "--offset-front-m",
            f"{offset_front_m:.5f}",
            "--offset-up-m",
            f"{offset_up_m:.5f}",
            "--offset-right-m",
            f"{offset_right_m:.5f}",
            "--pitch-deg",
            f"{pitch_deg:.3f}",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Blender apply failed (exit {proc.returncode})", "detail": proc.stderr[-1200:]},
            )
            return

        try:
            updated = self.store.register_asset(
                project_id,
                "work_character_blend",
                out_blend,
                source_meta={
                    "stage": "assembled_mtoon_user_proportioned",
                    "scale_mul": round(scale_mul, 4),
                    "offset_front_m": round(offset_front_m, 5),
                    "offset_up_m": round(offset_up_m, 5),
                    "offset_right_m": round(offset_right_m, 5),
                    "pitch_deg": round(pitch_deg, 2),
                },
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


class ReusableThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: Any, RequestHandlerClass: Any, store: ProjectStore, blender_bin: str) -> None:
        self.store = store
        self.blender_bin = blender_bin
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
