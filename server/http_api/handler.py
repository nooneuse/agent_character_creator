# SPDX-License-Identifier: Apache-2.0
"""HTTP transport, settings, and project resources for the local Web Studio."""

from __future__ import annotations

import base64
import io
import json
import mimetypes
import tempfile
import zipfile
from functools import wraps
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from server.blender_runner import BlenderRunner
from server.http_api import project_views, routes
from server.project_access import project_access
from server.project_store import ProjectNotFoundError, ProjectStore, RevisionConflictError
from server.release_service import save_release_meta, preview_textures
from server.services import (
    SAFE_SLOT_RE, BlenderStepError, ImageProviderError, InvalidInput, MissingAsset, ProjectResult, StaleRevision,
    approvals, permissions, workflow, candidate_checks, candidates, expressions, history, impact, jobs, materials_and_assembly, notebook, part_assembly, parts, references, review_policy, rework, rigging, skirt_weights, texture_advice, texture_batches, texture_check,
)
from server.services.pricing import lookup_enabled
from server.settings_store import ALLOWED_MODEL_PROVIDERS, SettingsStore


ALLOWED_UPLOAD_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".fbx", ".glb", ".gltf", ".obj", ".json"}
STATIC_FILES: Dict[str, Tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/body_contact.js": ("body_contact.js", "application/javascript; charset=utf-8"),
    "/body_evidence.js": ("body_evidence.js", "application/javascript; charset=utf-8"),
    "/body_fields.js": ("body_fields.js", "application/javascript; charset=utf-8"),
    "/body_metrics.js": ("body_metrics.js", "application/javascript; charset=utf-8"),
    "/body_plan.js": ("body_plan.js", "application/javascript; charset=utf-8"),
    "/body_postures.js": ("body_postures.js", "application/javascript; charset=utf-8"),
    "/body_probes.js": ("body_probes.js", "application/javascript; charset=utf-8"),
    "/body_projection.js": ("body_projection.js", "application/javascript; charset=utf-8"),
    "/body_queue.js": ("body_queue.js", "application/javascript; charset=utf-8"),
    "/body_regions.js": ("body_regions.js", "application/javascript; charset=utf-8"),
    "/body_review.js": ("body_review.js", "application/javascript; charset=utf-8"),
    "/body_sampling.js": ("body_sampling.js", "application/javascript; charset=utf-8"),
    "/body_shape.js": ("body_shape.js", "application/javascript; charset=utf-8"),
    "/body_curves.js": ("body_curves.js", "application/javascript; charset=utf-8"),
    "/body_scan.js": ("body_scan.js", "application/javascript; charset=utf-8"),
    "/body_surface.js": ("body_surface.js", "application/javascript; charset=utf-8"),
    "/body_transition.js": ("body_transition.js", "application/javascript; charset=utf-8"),
    "/body_trial.js": ("body_trial.js", "application/javascript; charset=utf-8"),
    "/body_witness.js": ("body_witness.js", "application/javascript; charset=utf-8"),
    "/attachment_motion.js": ("attachment_motion.js", "application/javascript; charset=utf-8"),
    "/attachment_review.js": ("attachment_review.js", "application/javascript; charset=utf-8"),
    "/attachment_crossing.js": ("attachment_crossing.js", "application/javascript; charset=utf-8"),
    "/attachment_repair.js": ("attachment_repair.js", "application/javascript; charset=utf-8"),
    "/attachment_repair.css": ("attachment_repair.css", "text/css; charset=utf-8"),
    "/fit.html": ("fit.html", "text/html; charset=utf-8"),
    "/fit.css": ("fit.css", "text/css; charset=utf-8"),
    "/fit.mjs": ("fit.mjs", "application/javascript; charset=utf-8"),
    "/fit_view.mjs": ("fit_view.mjs", "application/javascript; charset=utf-8"),
    "/part_fit.mjs": ("part_fit.mjs", "application/javascript; charset=utf-8"),
    "/parts.html": ("parts.html", "text/html; charset=utf-8"),
    "/parts.css": ("parts.css", "text/css; charset=utf-8"),
    "/parts.mjs": ("parts.mjs", "application/javascript; charset=utf-8"),
    "/part_glb.mjs": ("part_glb.mjs", "application/javascript; charset=utf-8"),
    "/part_mesh.mjs": ("part_mesh.mjs", "application/javascript; charset=utf-8"),
    "/part_package.mjs": ("part_package.mjs", "application/javascript; charset=utf-8"),
    "/observe.html": ("observe.html", "text/html; charset=utf-8"),
    "/observe.css": ("observe.css", "text/css; charset=utf-8"),
    "/observe.mjs": ("observe.mjs", "application/javascript; charset=utf-8"),
    "/observe_render.mjs": ("observe_render.mjs", "application/javascript; charset=utf-8"),
    "/observation.mjs": ("observation.mjs", "application/javascript; charset=utf-8"),
    "/observe_mesh.mjs": ("observe_mesh.mjs", "application/javascript; charset=utf-8"),
    "/compare.html": ("compare.html", "text/html; charset=utf-8"),
    "/compare.css": ("compare.css", "text/css; charset=utf-8"),
    "/compare.js": ("compare.js", "application/javascript; charset=utf-8"),
    "/comparison_core.js": ("comparison_core.js", "application/javascript; charset=utf-8"),
    "/comparison_models.js": ("comparison_models.js", "application/javascript; charset=utf-8"),
    "/assembly_preview.js": ("assembly_preview.js", "application/javascript; charset=utf-8"),
    "/theme.css": ("theme.css", "text/css; charset=utf-8"),
    "/theme.js": ("theme.js", "application/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/motion_delta.js": ("motion_delta.js", "application/javascript; charset=utf-8"),
    "/motion_screen.js": ("motion_screen.js", "application/javascript; charset=utf-8"),
    "/joint_diff_sheet.js": ("joint_diff_sheet.js", "application/javascript; charset=utf-8"),
    "/joint_diff_view.js": ("joint_diff_view.js", "application/javascript; charset=utf-8"),
    "/joint_changes.js": ("joint_changes.js", "application/javascript; charset=utf-8"),
    "/joint_trace.js": ("joint_trace.js", "application/javascript; charset=utf-8"),
    "/joint_structure_view.js": ("joint_structure_view.js", "application/javascript; charset=utf-8"),
    "/pose_diagnosis.js": ("pose_diagnosis.js", "application/javascript; charset=utf-8"),
    "/pose_search.js": ("pose_search.js", "application/javascript; charset=utf-8"),
    "/pose_matrix.js": ("pose_matrix.js", "application/javascript; charset=utf-8"),
    "/weight_plan.js": ("weight_plan.js", "application/javascript; charset=utf-8"),
    "/weight_patch.js": ("weight_patch.js", "application/javascript; charset=utf-8"),
    "/weight_trial.js": ("weight_trial.js", "application/javascript; charset=utf-8"),
    "/joint_structure.js": ("joint_structure.js", "application/javascript; charset=utf-8"),
    "/joint_plan.js": ("joint_plan.js", "application/javascript; charset=utf-8"),
    "/joint_patch.js": ("joint_patch.js", "application/javascript; charset=utf-8"),
    "/joint_checks.js": ("joint_checks.js", "application/javascript; charset=utf-8"),
    "/joint_review.js": ("joint_review.js", "application/javascript; charset=utf-8"),
    "/joint_sheet.js": ("joint_sheet.js", "application/javascript; charset=utf-8"),
    "/joint_geometry.js": ("joint_geometry.js", "application/javascript; charset=utf-8"),
    "/joint_view.js": ("joint_view.js", "application/javascript; charset=utf-8"),
    "/rig_profiles.js": ("rig_profiles.js", "application/javascript; charset=utf-8"),
    "/profile_metrics.js": ("profile_metrics.js", "application/javascript; charset=utf-8"),
    "/rig_poses.js": ("rig_poses.js", "application/javascript; charset=utf-8"),
    "/rig_views.js": ("rig_views.js", "application/javascript; charset=utf-8"),
    "/regression.js": ("regression.js", "application/javascript; charset=utf-8"),
    "/face_contour.js": ("face_contour.js", "application/javascript; charset=utf-8"),
    "/contour_view.js": ("contour_view.js", "application/javascript; charset=utf-8"),
    "/expression_details.js": ("expression_details.js", "application/javascript; charset=utf-8"),
    "/expression_reduction.js": ("expression_reduction.js", "application/javascript; charset=utf-8"),
    "/avatar_reduction.js": ("avatar_reduction.js", "application/javascript; charset=utf-8"),
    "/lash_course.js": ("lash_course.js", "application/javascript; charset=utf-8"),
    "/face_guides.js": ("face_guides.js", "application/javascript; charset=utf-8"),
    "/surface_scan.js": ("surface_scan.js", "application/javascript; charset=utf-8"),
    "/motion_material.js": ("motion_material.js", "application/javascript; charset=utf-8"),
    "/motion_uv.js": ("motion_uv.js", "application/javascript; charset=utf-8"),
    "/uv_lookup.js": ("uv_lookup.js", "application/javascript; charset=utf-8"),
    "/uv_region.js": ("uv_region.js", "application/javascript; charset=utf-8"),
    "/uv_review.js": ("uv_review.js", "application/javascript; charset=utf-8"),
    "/skin_review.js": ("skin_review.js", "application/javascript; charset=utf-8"),
    "/lash_metrics.js": ("lash_metrics.js", "application/javascript; charset=utf-8"),
    "/eye_checks.js": ("eye_checks.js", "application/javascript; charset=utf-8"),
    "/eye_capture.js": ("eye_capture.js", "application/javascript; charset=utf-8"),
    "/eye_review.js": ("eye_review.js", "application/javascript; charset=utf-8"),
    "/expression_checks.js": ("expression_checks.js", "application/javascript; charset=utf-8"),
    "/expression_inspection.js": ("expression_inspection.js", "application/javascript; charset=utf-8"),
    "/regression_view.js": ("regression_view.js", "application/javascript; charset=utf-8"),
    "/vrm_guide.js": ("vrm_guide.js", "application/javascript; charset=utf-8"),
    "/rig_trials.js": ("rig_trials.js", "application/javascript; charset=utf-8"),
    "/rework_review.js": ("rework_review.js", "application/javascript; charset=utf-8"),
    "/reduction.js": ("reduction.js", "application/javascript; charset=utf-8"),
    "/rework.js": ("rework.js", "application/javascript; charset=utf-8"),
    "/impact.js": ("impact.js", "application/javascript; charset=utf-8"),
    "/poses.js": ("poses.js", "application/javascript; charset=utf-8"),
    "/notebook.js": ("notebook.js", "application/javascript; charset=utf-8"),
    "/history.js": ("history.js", "application/javascript; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/neck_fit.js": ("neck_fit.js", "application/javascript; charset=utf-8"),
    "/neck_inspection.js": ("neck_inspection.js", "application/javascript; charset=utf-8"),
    "/assembly_inspection.js": ("assembly_inspection.js", "application/javascript; charset=utf-8"),
    "/preview_lighting.js": ("preview_lighting.js", "application/javascript; charset=utf-8"),
    "/lighting_settings.js": ("lighting_settings.js", "application/javascript; charset=utf-8"),
    "/gaze.js": ("gaze.js", "application/javascript; charset=utf-8"),
    "/deformation.js": ("deformation.js", "application/javascript; charset=utf-8"),
    "/strain_metrics.js": ("strain_metrics.js", "application/javascript; charset=utf-8"),
    "/attachment_metrics.js": ("attachment_metrics.js", "application/javascript; charset=utf-8"),
    "/attachment_tracking.js": ("attachment_tracking.js", "application/javascript; charset=utf-8"),
    "/attachment_panel.js": ("attachment_panel.js", "application/javascript; charset=utf-8"),
    "/motion_library.js": ("motion_library.js", "application/javascript; charset=utf-8"),
    "/motions/accad.bin": ("motions/accad.bin", "application/octet-stream"),
    "/motions/100style.bin": ("motions/100style.bin", "application/octet-stream"),
    "/skirt_motion.js": ("skirt_motion.js", "application/javascript; charset=utf-8"),
    "/skirt_simulation.js": ("skirt_simulation.js", "application/javascript; charset=utf-8"),
    "/skirt_dynamics.js": ("skirt_dynamics.js", "application/javascript; charset=utf-8"),
    "/skirt_weights.js": ("skirt_weights.js", "application/javascript; charset=utf-8"),
    "/release_textures.js": ("release_textures.js", "application/javascript; charset=utf-8"),
    "/vrm_preview.js": ("vrm_preview.js", "application/javascript; charset=utf-8"),
    "/stage_refs.js": ("stage_refs.js", "application/javascript; charset=utf-8"),
    "/candidate_channels.js": ("candidate_channels.js", "application/javascript; charset=utf-8"),
    "/candidate_comparison.js": ("candidate_comparison.js", "application/javascript; charset=utf-8"),
    "/stage_candidates.js": ("stage_candidates.js", "application/javascript; charset=utf-8"),
    "/segment_comparison.js": ("segment_comparison.js", "application/javascript; charset=utf-8"),
    "/stage_groups.js": ("stage_groups.js", "application/javascript; charset=utf-8"),
    "/normal_scan.js": ("normal_scan.js", "application/javascript; charset=utf-8"),
    "/normal_inspection.js": ("normal_inspection.js", "application/javascript; charset=utf-8"),
    "/visual_inspection.js": ("visual_inspection.js", "application/javascript; charset=utf-8"),
    "/texture_batches.js": ("texture_batches.js", "application/javascript; charset=utf-8"),
    "/texture_check.js": ("texture_check.js", "application/javascript; charset=utf-8"),
    "/flow_guide.js": ("flow_guide.js", "application/javascript; charset=utf-8"),
    "/stage_guide.css": ("stage_guide.css", "text/css; charset=utf-8"),
    "/stage_guide.js": ("stage_guide.js", "application/javascript; charset=utf-8"),
    "/stage_materials.js": ("stage_materials.js", "application/javascript; charset=utf-8"),
    "/stage_vrm_pipeline.js": ("stage_vrm_pipeline.js", "application/javascript; charset=utf-8"),
    "/approvals.js": ("approvals.js", "application/javascript; charset=utf-8"),
    "/agent_review.js": ("agent_review.js", "application/javascript; charset=utf-8"),
    "/settings_modal.js": ("settings_modal.js", "application/javascript; charset=utf-8"),
}


def _path_parts(path: str) -> Tuple[str, ...]:
    # Decode after splitting so encoded separators keep their original segment.
    return tuple(unquote(part) for part in path.split("/") if part)


BUILD_ROUTES = {routes.PROJECT_POST_ROUTES[path].method: path for path in impact.OPERATIONS}

# Only production briefs that can replace managed outputs need a build history.
BUNDLE_STEPS = {
    "_handle_segment_agent_bundle": "groups",
    "_handle_parts_group_bundle": "groups",
    "_handle_texture_agent_bundle": "assembly",
    "_handle_proportion_agent_bundle": "proportion",
    "_handle_rig_agent_bundle": "input",
    "_handle_expressions_agent_bundle": "preview",
}


PAID_STEPS = {
    "_handle_generate_image": "refs", "_handle_generate_candidate": "candidates",
    "_handle_segment_parts": "groups", "_handle_run_texture_api": "proportion",
    "_handle_rig_run_api": "rig", "_handle_submit_job": None,
}
APPROVAL_BRIEFS = {
    "_handle_segment_agent_bundle": "groups",
    **PAID_STEPS, "_handle_candidate_agent_bundle": "candidates",
    "_handle_texture_agent_bundle": "proportion", "_handle_rig_agent_bundle": "rig",
}


NOTE_STAGES = {
    "_handle_segment_agent_bundle": "groups",
    "_handle_candidate_agent_bundle": "candidates",
    "_handle_generate_image": "refs", "_handle_profile_extract_bundle": "refs",
    "_handle_generate_candidate": "candidates", "_handle_segment_parts": "groups",
    "_handle_parts_group_bundle": "groups", "_handle_texture_advice": "proportion",
    "_handle_texture_agent_bundle": "proportion", "_handle_inspection_bundle": "proportion",
    "_handle_proportion_agent_bundle": "proportion", "_handle_neck_fix_agent_bundle": "proportion",
    "_handle_rig_agent_bundle": "rig", "_handle_expressions_agent_bundle": "expressions",
}


def local_endpoint(*, object_body: bool = True, conflict_revision: bool = True):
    """Adapt local operations to Studio's request, success and error contracts."""
    def decorate(operation):
        @wraps(operation)
        def handle(self, project_id):
            try:
                body = self._read_json_body(require_object=object_body)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            try:
                name = operation.__name__
                if name in PAID_STEPS and ("grant_id" in body or "preview_token" in body):
                    raise InvalidInput("请通过 approvals 接口使用预授权。")
                metered = False
                if name in PAID_STEPS and body.get("confirmed") is True:
                    web = body.get("provider") in (*approvals.WEB, "manual_web")
                    # Generic jobs resolve the operation inside submit_job.
                    if PAID_STEPS[name] and (not web or name in ("_handle_run_texture_api", "_handle_rig_run_api")):
                        root = self.store.project_dir(project_id)
                        metered = (getattr(self, "headers", {}).get("X-Studio-Approval") in ("direct", "once")
                                   or permissions.managed(root, PAID_STEPS[name]))
                        if not metered:
                            approvals.check_direct(root, PAID_STEPS[name])
                kind = review_policy.BUNDLES.get(name)
                if kind and "review_mode" in body:
                    review_policy.mode(body["review_mode"])
                route = BUILD_ROUTES.get(operation.__name__)
                if metered:
                    fields = permissions.direct(self, project_id, PAID_STEPS[name], body)
                elif route in impact.OPERATIONS:
                    fields = impact.run(self.store, project_id, body, route, lambda: operation(self, project_id, body))
                else:
                    fields = operation(self, project_id, body)
                step = BUNDLE_STEPS.get(operation.__name__)
                if step and not (operation.__name__ == "_handle_rig_agent_bundle" and body.get("inspection_only")):
                    fields["agent_instruction"] += impact.agent_note(self.store, project_id, step)
                if name in NOTE_STAGES and "agent_instruction" in fields:
                    fields["agent_instruction"] += notebook.brief(self.store, project_id, NOTE_STAGES[name])
                stage = APPROVAL_BRIEFS.get(name)
                if (stage and "agent_instruction" in fields and not body.get("inspection_only")
                        and fields.get("provider") != "agent_local"):
                    fields["agent_instruction"] = approvals.agent_note(self.store.project_dir(project_id), stage) + fields["agent_instruction"]
                if kind and "agent_instruction" in fields and not (
                        name == "_handle_rig_agent_bundle" and (body.get("inspection_only") or body.get("trial"))):
                    review_policy.attach(self.store.project_dir(project_id), project_id, kind, body, fields)
            except InvalidInput as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc), **exc.fields})
            except ImageProviderError as exc:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(exc), **exc.fields})
            except (ProjectNotFoundError, MissingAsset) as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except StaleRevision as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "current_revision": exc.current_revision})
            except RevisionConflictError as exc:
                if conflict_revision:
                    self._send_conflict_or_bad_request(project_id, exc)
                else:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            except BlenderStepError as exc:
                payload = {"error": str(exc)}
                if exc.detail is not None:
                    payload["detail"] = exc.detail
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, payload)
            else:
                self._send_json(HTTPStatus.OK, {"ok": True, **fields})
        return handle
    return decorate


class StudioHTTPHandler(BaseHTTPRequestHandler):
    server_version = "AgentCharacterCreatorStudio/0.1"
    body_limit = routes.DEFAULT_BODY_LIMIT
    web_root: Path
    donor_blend: Path

    @property
    def blender_runner(self) -> BlenderRunner:
        return self.server.blender_runner  # type: ignore[attr-defined]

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

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        # Fixed GET and static paths use the raw spelling, including trailing slashes.
        static = STATIC_FILES.get(url.path)
        if static is not None:
            rel, content_type = static
            self._send_file(self.web_root / rel, content_type)
            return
        parts = _path_parts(url.path)
        project_id = parts[2] if parts[:2] == ("api", "projects") and len(parts) >= 3 else None
        with project_access(getattr(self, "store", None), project_id):
            routes.dispatch_get(self, url.path, parts, url.query)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        parts = _path_parts(path)
        # Checkpoint and build services hold an exclusive lock through publication.
        route = "/".join(parts[3:])
        if (parts[:2] == ("api", "projects") and len(parts) >= 4
                and route not in ("workflow", "history", "impact", "notebook", "poses", "review", "rework", "parts/prepare", "approvals", "textures/batches", "release-textures") and route not in impact.OPERATIONS):
            paid = route in ("images/generate", "candidates/generate", "parts/segment",
                             "textures/run-api", "rig/run-api")
            try:
                with project_access(getattr(self, "store", None), parts[2], exclusive=paid):
                    routes.dispatch_post(self, path, parts)
            except BlockingIOError:
                self._send_json(HTTPStatus.CONFLICT, {"error": "项目正在读写，请稍后重试。"})
        else:
            routes.dispatch_post(self, path, parts)

    def _send_bytes(
        self, status: int, data: bytes, content_type: str, *, filename: Optional[str] = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename is not None:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, raw, "application/json; charset=utf-8")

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
        self._send_bytes(HTTPStatus.OK, path.read_bytes(), content_type)

    def _read_json_body(self, *, require_object: bool = False) -> Any:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > self.body_limit:
            raise ValueError("Invalid request body length")
        raw = self.rfile.read(length)
        body = json.loads(raw.decode("utf-8"))
        if require_object and not isinstance(body, dict):
            raise ValueError("JSON body must be an object")
        return body

    def _parse_json_or_400(self) -> Optional[Dict[str, Any]]:
        try:
            return self._read_json_body(require_object=True)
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

    def _handle_list_projects(self) -> None:
        self._send_json(
            HTTPStatus.OK,
            {
                "projects": self.store.list_projects(),
                "provider_status": self.settings_store.inspect_providers(),
                "settings_defaults": self.settings_store.load().get("defaults", {}),
            },
        )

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

    def _handle_project_get(self, project_id: str) -> None:
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        payload = project_views.build_project_detail(
            self.store.project_dir(project_id), project_id, proj, self.settings_store, self.donor_blend
        )
        self._send_json(HTTPStatus.OK, payload)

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
        if (pdir / workflow.DIRECTORY) in (target, *target.parents):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "请通过 workflow 查询主持记录。"})
            return
        if target == pdir / approvals.FILE:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "请通过阶段预授权查询记录。"})
            return
        self._send_file(target)

    def _handle_export_candidate_views(self, project_id: str, query_str: str) -> None:
        try:
            proj = self.store.get_project(project_id)
        except (ProjectNotFoundError, ValueError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        qs = parse_qs(query_str or "")
        role = str((qs.get("role") or ["head"])[0]).strip().lower()
        if role not in ("head", "body"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "role 必须为 head 或 body"})
            return

        pdir = self.store.project_dir(project_id)
        assets = proj.get("assets") or {}
        slots = [f"{role}_front", f"{role}_left", f"{role}_back", f"{role}_right"]
        found: List[Tuple[str, Path]] = []
        for idx, slot in enumerate(slots, 1):
            rel = project_views.find_image_rel(pdir, assets, slot)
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
        self._send_bytes(HTTPStatus.OK, buf.getvalue(), "application/zip", filename=f"{project_id}_{role}_4views.zip")

    def _handle_get_settings(self) -> None:
        self._send_json(HTTPStatus.OK, self._build_settings_payload())

    def _handle_provider_status(self) -> None:
        self._send_json(HTTPStatus.OK, {"providers": self.settings_store.inspect_providers()})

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

    def _handle_asset_upload(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        project, _ = loaded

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
                expected_revision=project["revision"],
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
                "reference_images": project_views.build_reference_images_payload(pdir, project_id, assets),
                "candidates": project_views.build_candidates_payload(pdir, project_id, assets, selected),
                "files": project_views.build_files_payload(pdir, project_id, assets),
            },
        )

    def _handle_set_provider(self, project_id: str) -> None:
        body = self._parse_json_or_400()
        if body is None:
            return
        loaded = self._load_proj_and_check_rev(project_id, body)
        if loaded is None:
            return
        project, _ = loaded
        provider = str(body.get("provider") or "").strip()
        try:
            updated = self.store.set_default_provider(
                project_id, provider, expected_revision=project["revision"], candidate_mode=body.get("candidate_mode")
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
                "candidate_mode": updated["candidate_mode"],
            },
        )

    def _with_project_views(self, project_id: str, result: ProjectResult, *views: str) -> Dict[str, Any]:
        project, fields = result
        pdir = self.store.project_dir(project_id)
        assets = project.get("assets") or {}
        builders = {
            "files": lambda: project_views.build_files_payload(pdir, project_id, assets),
            "reference_images": lambda: project_views.build_reference_images_payload(pdir, project_id, assets),
            "candidates": lambda: project_views.build_candidates_payload(pdir, project_id, assets, project.get("selected") or {}),
            "part_groups_exported": lambda: project_views.build_exported_part_groups(pdir, project_id),
            "stage4_textures": lambda: project_views.build_stage4_textures_payload(pdir, project_id, assets, project.get("groups") or {}),
            "stage56_vrm": lambda: project_views.build_stage56_payload(pdir, project_id, assets, self.donor_blend),
        }
        return {**fields, **{key: builders[key]() for key in views}}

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
    def _handle_candidate_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return candidates.agent_bundle(self.provider_jobs, project_id, body)

    @local_endpoint()
    def _handle_generate_candidate(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.generate_candidate(self.provider_jobs, project_id, body)
        if (result.get("dry_run") and getattr(self, "headers", {}).get("X-Studio-Approval") != "direct"
                and not permissions.managed(self.store.project_dir(project_id), "candidates")):
            try:
                approvals.check_direct(self.store.project_dir(project_id), "candidates")
            except InvalidInput as exc:
                result["direct_blocked"] = str(exc)
        return result

    @local_endpoint()
    def _handle_batch_upload_candidates(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.batch_upload_candidates(self.store, project_id, body)
        return self._with_project_views(project_id, result, "candidates")

    @local_endpoint()
    def _handle_inspect_candidate(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return candidate_checks.inspect_candidate(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_delete_candidate(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = candidates.delete_candidate(self.store, project_id, body)
        return self._with_project_views(project_id, result, "candidates")

    @local_endpoint()
    def _handle_save_groups(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.save_groups(self.store, project_id, body)

    @local_endpoint()
    def _handle_segment_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.segment_agent_bundle(self.provider_jobs, project_id, body)

    @local_endpoint()
    def _handle_segment_parts(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.segment_parts(self.provider_jobs, project_id, body)

    @local_endpoint()
    def _handle_upload_segmented_part(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = parts.upload_segmented_part(self.store, project_id, body)
        return self._with_project_views(project_id, result, "files")

    @local_endpoint()
    def _handle_compare_parts(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.compare_parts(self.store, project_id, body, self.blender_runner, views=True)

    @local_endpoint()
    def _handle_parts_group_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return parts.parts_group_bundle(self.store, project_id, body, self.blender_bin)

    @local_endpoint()
    def _handle_export_part_groups(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = parts.export_part_groups(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "part_groups_exported", "files", "stage4_textures")

    @local_endpoint()
    def _handle_generate_texture_guides(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = materials_and_assembly.generate_texture_guides(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage4_textures")

    @local_endpoint()
    def _handle_texture_advice(self, project_id, body):
        return texture_advice.advice(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_texture_batches(self, project_id, body):
        result = texture_batches.apply(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage4_textures")

    @local_endpoint()
    def _handle_inspect_texture(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return texture_check.inspect_texture(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_texture_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        managed = bool(approvals.agent_note(self.store.project_dir(project_id), "proportion"))
        return materials_and_assembly.texture_agent_bundle(self.store, project_id, body, self.settings_store, managed=managed, runner=self.blender_runner)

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

    @local_endpoint()
    def _handle_rig_run_api(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return jobs.run_rig_api(self.provider_jobs, project_id, body)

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
            **self.image_client_factories,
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

    @local_endpoint()
    def _handle_inspection_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.inspection_bundle(self.store, project_id, body)

    @local_endpoint()
    def _handle_proportion_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.proportion_agent_bundle(self.store, project_id, body)

    @local_endpoint()
    def _handle_neck_fix_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.neck_fix_agent_bundle(self.store, project_id, body)

    @local_endpoint(conflict_revision=False)
    def _handle_apply_proportion(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return materials_and_assembly.apply_proportion(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_rig_export_input(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = rigging.export_input(self.store, project_id, self.blender_runner)
        return self._with_project_views(project_id, result, "stage56_vrm")

    @local_endpoint()
    def _handle_rig_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return rigging.agent_bundle(self.store, project_id, body, price_lookup=lookup_enabled(self.settings_store))

    @local_endpoint()
    def _handle_rig_upload_fbx(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = rigging.upload_fbx(self.store, project_id, body)
        return self._with_project_views(project_id, result, "stage56_vrm")

    @local_endpoint()
    def _handle_prepare_parts(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return part_assembly.prepare(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_rework(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return rework.execute(self.store, project_id, body,
                              self.blender_runner if body.get("blend") is True or body.get("action") in ("reduce", "avatar-reduce", "expression-reduce") else None, studio=True)

    @local_endpoint()
    def _handle_impact(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return impact.execute(self.store, project_id, body)

    @local_endpoint()
    def _handle_approvals(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        if self.headers.get_content_type() != "application/json":
            raise InvalidInput("请使用 application/json。")
        if body.get("action") in ("grant", *permissions.CHANGES) and getattr(self, "headers", {}).get("X-Studio-Approval") != "confirm":
            raise InvalidInput("需要明确的用户确认和授权来源。")
        return approvals.execute(self, project_id, body)

    @local_endpoint()
    def _handle_review(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return review_policy.execute(self.store, project_id, body)

    @local_endpoint()
    def _handle_poses(self, project_id, body):
        from server.services import poses
        return poses.execute(self.store, project_id, body)

    @local_endpoint()
    def _handle_workflow(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        if self.headers.get_content_type() != "application/json":
            raise InvalidInput("请使用 application/json。")
        return workflow.execute(self.store, project_id, body, settings=self.settings_store)

    @local_endpoint()
    def _handle_notebook(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return notebook.execute(self.store, project_id, body)

    @local_endpoint()
    def _handle_history(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return history.execute(self.store, project_id, body)

    @local_endpoint()
    def _handle_skirt_dynamics(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return skirt_weights.save_dynamics(self.store, project_id, body)

    @local_endpoint()
    def _handle_skirt_weights(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return skirt_weights.inspect_skirt(self.store, project_id, body, with_geometry=True)

    @local_endpoint()
    def _handle_rig_inspect(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = rigging.inspect_rig(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage56_vrm")

    @local_endpoint()
    def _handle_rig_plan(self, project_id, body):
        from server.services import rig_trials
        return rig_trials.run(self.store, project_id, body, self.blender_runner)

    @local_endpoint()
    def _handle_rig_build_vrm(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = rigging.build_vrm(self.store, project_id, body, self.blender_runner)
        return self._with_project_views(project_id, result, "stage56_vrm", "files")

    @local_endpoint()
    def _handle_expressions_agent_bundle(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        return expressions.agent_bundle(self.store, project_id, body)

    @local_endpoint()
    def _handle_expressions_build(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        result = expressions.build(
            self.store, project_id, body, self.blender_runner, self.server.expression_publish_lock
        )
        return self._with_project_views(project_id, result, "stage56_vrm", "files")

    @local_endpoint()
    def _handle_save_release_meta(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return save_release_meta(self.store, project_id, body)
        except ValueError as exc:
            raise InvalidInput(str(exc)) from exc

    @local_endpoint()
    def _handle_release_textures(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            return preview_textures(self.store, project_id, body, self.blender_bin)
        except RevisionConflictError:
            raise
        except RuntimeError as exc:
            raise BlenderStepError(str(exc)) from exc

    @local_endpoint()
    def _handle_export_release(self, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
        try:
            out = self.release_export(self.store, project_id, body, expected_revision=body["expected_revision"],
                                      blender_bin=self.blender_bin)
        except (ValueError, FileNotFoundError) as exc:
            raise InvalidInput(str(exc)) from exc
        except RevisionConflictError:
            raise
        except RuntimeError as exc:
            raise BlenderStepError(str(exc)) from exc
        project = self.store.get_project(project_id)
        return self._with_project_views(project_id, ProjectResult(project, out), "files", "stage56_vrm")
