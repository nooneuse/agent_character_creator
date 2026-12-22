# SPDX-License-Identifier: Apache-2.0
"""Read-only project and stage payloads for the local Web Studio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.services.materials_and_assembly import inspect_texture_groups, load_material_styles
from server.services.references import REF_SLOTS_ORDER, find_image_rel, load_character_profile, load_view_prefs
from server.services.rigging import inspection_summary, resolve_rig_fbx_path
from server.services.skirt_weights import preview_path
from server.settings_store import SettingsStore


def build_project_detail(
    pdir: Path,
    project_id: str,
    proj: Dict[str, Any],
    settings_store: SettingsStore,
    donor_blend: Path,
) -> Dict[str, Any]:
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
    files = build_files_payload(pdir, project_id, assets)
    return {
        "project": proj,
        "assembly_params": asm,
        "proportion_state": prop_state,
        "release_meta": rel_meta,
        "release_check": rel_check,
        "ref_review": ref_review,
        "ref_prompts": ref_prompts,
        "character_profile": load_character_profile(pdir),
        "view_prefs": load_view_prefs(pdir),
        "material_styles": load_material_styles(pdir),
        "stage4_textures": build_stage4_textures_payload(
            pdir, project_id, assets, groups
        ),
        "stage56_vrm": build_stage56_payload(pdir, project_id, assets, donor_blend),
        "groups": groups,
        "reference_images": build_reference_images_payload(pdir, project_id, assets),
        "candidates": build_candidates_payload(pdir, project_id, assets, selected),
        "provider_status": settings_store.inspect_providers(),
        "settings_defaults": settings_store.load().get("defaults", {}),
        "part_groups_exported": build_exported_part_groups(pdir, project_id),
        "files": files,
    }


def build_files_payload(pdir: Path, project_id: str, assets: Dict[str, Any]) -> Dict[str, Any]:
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

    vrm_rel = preview_path(pdir, assets)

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


def build_reference_images_payload(
    pdir: Path, project_id: str, assets: Dict[str, Any]
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for slot in REF_SLOTS_ORDER:
        rel = find_image_rel(pdir, assets, slot)
        size = (pdir / rel).stat().st_size if rel and (pdir / rel).is_file() else 0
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


def build_candidates_payload(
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


def build_exported_part_groups(pdir: Path, project_id: str) -> List[Dict[str, Any]]:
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


def build_stage4_textures_payload(
    pdir: Path,
    project_id: str,
    assets: Dict[str, Any],
    groups: Dict[str, Any],
) -> Dict[str, Any]:
    from server.services import InvalidInput
    try:
        group_rows, textured_count, latest_texture_mtime = inspect_texture_groups(pdir, assets, groups)
    except InvalidInput as exc:
        # A damaged manifest must not prevent opening the project to restore a milestone.
        group_rows = {"texturePlan": dict(group="texturePlan", problem=str(exc),
                      group_glb=dict(path=None, exists=False), uv_glb=dict(path=None, exists=False),
                      texture_glb=dict(path=None, exists=False), guide_front=None, guide_back=None,
                      ref_front_path=None, ref_back_path=None)}
        textured_count, latest_texture_mtime = 0, 0
    file_url = f"/api/projects/{project_id}/files/"
    for row in group_rows.values():
        for key in ("group_glb", "uv_glb", "texture_glb"):
            rel = row[key]["path"]
            row[key]["url"] = file_url + rel if rel else None
        for key in ("guide_front", "guide_back"):
            if row[key]:
                row[key] = file_url + row[key]
        for side in ("front", "back"):
            rel = row[f"ref_{side}_path"]
            row[f"ref_{side}"] = file_url + rel if rel else None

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

    plan = pdir / "textures/texturePlan.json"
    if plan.is_file() and "texturePlan" in assets and preview_exists:
        preview_stale |= plan.stat().st_mtime > preview_mtime
    preview_stale |= any(row.get("problem") for row in group_rows.values())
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


def build_stage56_payload(
    pdir: Path,
    project_id: str,
    assets: Dict[str, Any],
    donor_blend: Path,
) -> Dict[str, Any]:
    work_dir = pdir / "work"
    exports_dir = pdir / "exports"
    rig_fbx_fp = resolve_rig_fbx_path(pdir, assets)
    preview = preview_path(pdir, assets)
    check_fp = work_dir / "vrm_preview_check.json"
    release_check = exports_dir / "release_check.json"
    if not check_fp.is_file() or (preview == "exports/avatar.vrm" and release_check.is_file()):
        check_fp = release_check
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
        "rig_inspection": inspection_summary(work_dir, rig_fbx_fp),
        # Just a discovery hint. Validate inputs and file hashes on explicit review.
        "has_rig_trials": any((work_dir / "rig_trials").glob("*/manifest.json")),
        "rig_fbx_path": rig_fbx_fp.relative_to(pdir).as_posix() if rig_fbx_fp else None,
        "rigged_blend_exists": (work_dir / "character_rigged.blend").is_file(),
        "vrm_ready_blend_exists": (work_dir / "character_vrm_ready.blend").is_file(),
        "pre_expressions_backup_exists": (work_dir / "character_vrm_pre_expressions.blend").is_file(),
        "preview_vrm_exists": bool(preview),
        "springs_json_exists": (work_dir / "springs.json").is_file(),
        "donor_blend_exists": donor_blend.is_file(),
        "vrm_check": vrm_check,
        "weight_report": weight_report,
        "expressions_qa_url": (
            f"/api/projects/{project_id}/files/work/expressions_13_grid.png" if qa_expr_fp.is_file() else None
        ),
    }
