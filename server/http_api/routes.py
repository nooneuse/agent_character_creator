# SPDX-License-Identifier: Apache-2.0
"""URL dispatch for the Web Studio HTTP endpoints."""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING, NamedTuple, Tuple

if TYPE_CHECKING:
    from server.http_api.handler import StudioHTTPHandler


DEFAULT_BODY_LIMIT = 40 * 1024 * 1024
UPLOAD_BODY_LIMIT = 120 * 1024 * 1024


class PostRoute(NamedTuple):
    method: str
    body_limit: int = DEFAULT_BODY_LIMIT


GET_ROUTES = {
    "/api/settings": "_handle_get_settings",
    "/api/providers/status": "_handle_provider_status",
    "/api/projects": "_handle_list_projects",
}

PROJECT_GET_ROUTES = {
    (): lambda handler, project_id, suffix, query: handler._handle_project_get(project_id),
    ("candidates", "export-views"): lambda handler, project_id, suffix, query:
        handler._handle_export_candidate_views(project_id, query),
    ("files", "*"): lambda handler, project_id, suffix, query:
        handler._handle_project_file(project_id, "/".join(suffix[1:])),
}

POST_ROUTES = {
    ("api", "projects"): PostRoute("_handle_create_project"),
    ("api", "settings"): PostRoute("_handle_save_settings"),
    ("api", "settings", "import-key-file"): PostRoute("_handle_import_key_file"),
    ("api", "settings", "clear-key"): PostRoute("_handle_clear_key"),
}

PROJECT_POST_ROUTES = {
    "rework": PostRoute("_handle_rework"),
    "impact": PostRoute("_handle_impact"),
    "approvals": PostRoute("_handle_approvals", 65536),
    "review": PostRoute("_handle_review"),
    "poses": PostRoute("_handle_poses"),
    "workflow": PostRoute("_handle_workflow"),
    "notebook": PostRoute("_handle_notebook"),
    "history": PostRoute("_handle_history"),
    "proportion": PostRoute("_handle_apply_proportion"),
    "proportion/inspection": PostRoute("_handle_inspection_bundle"),
    "proportion/agent-bundle": PostRoute("_handle_proportion_agent_bundle"),
    "proportion/neck-fix-bundle": PostRoute("_handle_neck_fix_agent_bundle"),
    "export-release": PostRoute("_handle_export_release"),
    "release-textures": PostRoute("_handle_release_textures"),
    "release-meta": PostRoute("_handle_save_release_meta"),
    "ref-review": PostRoute("_handle_save_ref_review"),
    "ref-prompts": PostRoute("_handle_save_ref_prompts"),
    "profile/extract-bundle": PostRoute("_handle_profile_extract_bundle"),
    "profile": PostRoute("_handle_save_character_profile"),
    "view-prefs": PostRoute("_handle_save_view_prefs"),
    "assets/upload": PostRoute("_handle_asset_upload"),
    "images/mirror": PostRoute("_handle_mirror_image"),
    "images/generate": PostRoute("_handle_generate_image"),
    "candidates/inspect": PostRoute("_handle_inspect_candidate"),
    "candidates/select": PostRoute("_handle_select_candidates"),
    "candidates/agent-bundle": PostRoute("_handle_candidate_agent_bundle"),
    "candidates/generate": PostRoute("_handle_generate_candidate"),
    "candidates/batch-upload": PostRoute("_handle_batch_upload_candidates", UPLOAD_BODY_LIMIT),
    "candidates/delete": PostRoute("_handle_delete_candidate"),
    "groups": PostRoute("_handle_save_groups"),
    "parts/prepare": PostRoute("_handle_prepare_parts", UPLOAD_BODY_LIMIT),
    "parts/compare": PostRoute("_handle_compare_parts"),
    "parts/agent-bundle": PostRoute("_handle_segment_agent_bundle"),
    "parts/segment": PostRoute("_handle_segment_parts"),
    "parts/upload": PostRoute("_handle_upload_segmented_part", UPLOAD_BODY_LIMIT),
    "parts/group-bundle": PostRoute("_handle_parts_group_bundle"),
    "parts/export-groups": PostRoute("_handle_export_part_groups"),
    "textures/advice": PostRoute("_handle_texture_advice"),
    "textures/batches": PostRoute("_handle_texture_batches"),
    "textures/inspect": PostRoute("_handle_inspect_texture"),
    "textures/guides": PostRoute("_handle_generate_texture_guides"),
    "textures/agent-bundle": PostRoute("_handle_texture_agent_bundle"),
    "textures/run-api": PostRoute("_handle_run_texture_api"),
    "textures/upload": PostRoute("_handle_upload_stage4_asset", UPLOAD_BODY_LIMIT),
    "material-styles": PostRoute("_handle_save_material_styles"),
    "materials/reapply": PostRoute("_handle_reapply_materials"),
    "assemble": PostRoute("_handle_assemble_character"),
    "rig/export-input": PostRoute("_handle_rig_export_input"),
    "rig/agent-bundle": PostRoute("_handle_rig_agent_bundle"),
    "rig/run-api": PostRoute("_handle_rig_run_api"),
    "rig/upload-fbx": PostRoute("_handle_rig_upload_fbx", UPLOAD_BODY_LIMIT),
    "rig/skirt-dynamics": PostRoute("_handle_skirt_dynamics"),
    "rig/skirt-weights": PostRoute("_handle_skirt_weights"),
    "rig/plan": PostRoute("_handle_rig_plan"),
    "rig/inspect": PostRoute("_handle_rig_inspect"),
    "rig/build-vrm": PostRoute("_handle_rig_build_vrm"),
    "expressions/agent-bundle": PostRoute("_handle_expressions_agent_bundle"),
    "expressions/build": PostRoute("_handle_expressions_build"),
    "provider": PostRoute("_handle_set_provider"),
    "jobs/submit": PostRoute("_handle_submit_job"),
    "jobs/sync": PostRoute("_handle_sync_job"),
}


def dispatch_get(handler: StudioHTTPHandler, path: str, parts: Tuple[str, ...], query: str) -> None:
    method = GET_ROUTES.get(path)
    if method is not None:
        getattr(handler, method)()
        return

    if parts[:2] == ("api", "projects") and len(parts) >= 3:
        suffix = parts[3:]
        pattern = ("files", "*") if len(suffix) >= 2 and suffix[0] == "files" else suffix
        endpoint = PROJECT_GET_ROUTES.get(pattern)
        if endpoint is not None:
            endpoint(handler, parts[2], suffix, query)
            return

    handler._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})


def dispatch_post(handler: StudioHTTPHandler, path: str, parts: Tuple[str, ...]) -> None:
    route = POST_ROUTES.get(parts)
    args = ()
    if parts[:2] == ("api", "projects") and len(parts) >= 4:
        route = PROJECT_POST_ROUTES.get("/".join(parts[3:]))
        args = (parts[2],)
    if route is None:
        handler._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {path}"})
        return

    handler.body_limit = route.body_limit
    getattr(handler, route.method)(*args)
