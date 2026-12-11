# SPDX-License-Identifier: Apache-2.0
"""Read-only project and stage payloads for the local Web Studio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.settings_store import SettingsStore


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

    # copy2 preserves mtime on registered copies. Prefer the standard filename on a tie.
    candidates = (
        "exports/avatar.vrm",
        "exports/avatar_preview.vrm",
        assets.get("export_avatar_preview", {}).get("path"),
    )
    vrm_rel = max(
        (rel for rel in candidates if rel and (pdir / rel).is_file()),
        key=lambda rel: (pdir / rel).stat().st_mtime_ns,
        default=None,
    )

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


def find_image_rel(pdir: Path, assets: Dict[str, Any], slot: str) -> Optional[str]:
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


def default_material_styles() -> Dict[str, Any]:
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


def normalize_style_entry(cfg: Dict[str, Any]) -> Dict[str, Any]:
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


def normalize_material_styles_payload(payload: Dict[str, Any], default_preset: str) -> Dict[str, Any]:
    clean = default_material_styles()
    preset = str(payload.get("preset") or default_preset).strip()
    if preset not in ("all_mtoon", "hybrid_pbr_clothes", "all_pbr", "custom"):
        preset = "custom"
    clean["preset"] = preset
    in_groups = payload.get("groups")
    if isinstance(in_groups, dict):
        for grp, cfg in in_groups.items():
            if not isinstance(cfg, dict):
                continue
            clean["groups"][str(grp)] = normalize_style_entry(cfg)
        # Legacy compatibility: mirror upper_body/lower_body into *_clothes when split keys were omitted
        if isinstance(in_groups.get("upper_body"), dict) and not isinstance(in_groups.get("upper_clothes"), dict):
            clean["groups"]["upper_clothes"] = normalize_style_entry(in_groups["upper_body"])
        if isinstance(in_groups.get("lower_body"), dict) and not isinstance(in_groups.get("lower_clothes"), dict):
            clean["groups"]["lower_clothes"] = normalize_style_entry(in_groups["lower_body"])
    if isinstance(payload.get("part_overrides"), dict):
        clean["part_overrides"] = payload["part_overrides"]
    return clean


def load_material_styles(pdir: Path) -> Dict[str, Any]:
    base = default_material_styles()
    ms_path = pdir / "work" / "material_styles.json"
    if not ms_path.is_file():
        return base
    try:
        loaded = json.loads(ms_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return base
        return normalize_material_styles_payload(loaded, default_preset=base["preset"])
    except Exception:
        return base


def find_latest_group_asset(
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


def build_stage4_textures_payload(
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

        uv_slot, uv_fp, uv_meta = find_latest_group_asset(
            pdir, assets, f"uv_{grp}", by_registration=True
        )
        tex_slot, tex_fp, tex_meta = find_latest_group_asset(pdir, assets, f"texture_{grp}")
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


def resolve_rig_fbx_path(pdir: Path, assets: Dict[str, Any]) -> Optional[Path]:
    reg = assets.get("rig_tripo_vrm")
    if isinstance(reg, dict) and isinstance(reg.get("path"), str):
        fp = pdir / reg["path"]
        if fp.is_file():
            return fp
    fallback = pdir / "work" / "rig_tripo_vrm.fbx"
    return fallback if fallback.is_file() else None


def build_stage56_payload(
    pdir: Path,
    project_id: str,
    assets: Dict[str, Any],
    donor_blend: Path,
) -> Dict[str, Any]:
    work_dir = pdir / "work"
    exports_dir = pdir / "exports"
    rig_fbx_fp = resolve_rig_fbx_path(pdir, assets)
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
        "donor_blend_exists": donor_blend.is_file(),
        "vrm_check": vrm_check,
        "weight_report": weight_report,
        "expressions_qa_url": (
            f"/api/projects/{project_id}/files/work/expressions_13_grid.png" if qa_expr_fp.is_file() else None
        ),
    }


def load_character_profile(pdir: Path) -> Dict[str, Any]:
    prof_path = pdir / "work" / "character_profile.json"
    if not prof_path.is_file():
        return {}
    try:
        loaded = json.loads(prof_path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def load_view_prefs(pdir: Path) -> Dict[str, Any]:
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
