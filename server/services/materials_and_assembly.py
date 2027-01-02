# SPDX-License-Identifier: Apache-2.0
"""Local texture guides, material styles, assembly and proportion workflows."""

from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectNotFoundError, ProjectStore
from server.services import (
    SAFE_SLOT_RE, UV_POLYGON_WARNING, BlenderStepError, InvalidInput, ProjectResult, StaleRevision,
    checked_project, decode_base64_bytes, publish_outputs, read_project, register_upload,
)
from server.services import texture_advice, texture_batches
from server.services.candidates import format_handoff
from server.services.pricing import price_guidance
from server.services.references import find_image_rel, format_profile_for_prompt, load_character_profile
from server.settings_store import SettingsStore


ASSEMBLY_SKILL = ".agents/skills/uv-texture-and-mtoon-assembly/SKILL.md"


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
        matches = sorted(p for p in tex_dir.glob(f"{prefix}*.glb")
                         if p.is_file() and (p.stem == prefix or p.stem.startswith(prefix + "_")))
        if matches:
            fp = matches[-1]
            return fp.stem, fp, {}
    return None, None, {}


def file_triangles(path: Path) -> Optional[int]:
    """Count triangle instances in the actual GLB task, including split texture batches."""
    try:
        with path.open("rb") as f:
            magic, version, size, length, kind = struct.unpack("<4sIII4s", f.read(20))
            if (magic, version, size, kind) != (b"glTF", 2, path.stat().st_size, b"JSON") or length > size - 20:
                return None
            doc = json.loads(f.read(length))
        pending = list(doc["scenes"][doc.get("scene", 0)]["nodes"])
        seen = set()
        total = 0
        while pending:
            i = pending.pop()
            if i in seen or i < 0:
                return None
            seen.add(i)
            node = doc["nodes"][i]
            pending.extend(node.get("children", []))
            if "mesh" not in node:
                continue
            if "EXT_mesh_gpu_instancing" in node.get("extensions", {}):
                return None
            for prim in doc["meshes"][node["mesh"]]["primitives"]:
                index = prim.get("indices", prim["attributes"]["POSITION"])
                count = doc["accessors"][index]["count"]
                if prim.get("mode", 4) != 4 or type(count) is not int or count <= 0 or count % 3:
                    return None
                total += count // 3
        return total or None
    except (OSError, struct.error, ValueError, IndexError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def inspect_texture_groups(
    pdir: Path,
    assets: Dict[str, Any],
    groups: Dict[str, Any],
) -> Tuple[Dict[str, Any], int, float]:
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
    classified = (assets.get("work_parts_classified_blend") or {}).get("source_meta") or {}
    pending = set()
    for role in ("head", "body"):
        source = assets.get(f"parts_{role}_segmented") or {}
        if ((source.get("source_meta") or {}).get("stage") == "reduction"
                and source.get("sha256") != classified.get(role + "_sha256")):
            pending.add(role + "__")
    batches = texture_batches.active(pdir, assets, tex_meta_map)
    split = {b["parent"] for b in batches.values()}
    for grp in [g for g in canonical + extra_groups if g not in split] + list(batches):
        batch = batches.get(grp, {})
        grp_glb = pdir / "textures" / f"{grp}.glb" if batch else parts_dir / f"group_{grp}.glb"
        members = tex_meta_map.get(batch.get("parent", grp), {}).get("parts", [])
        if pending and any(part.startswith(tuple(pending)) for part in members):
            batch = dict(batch, problem="分件已减面，请先在第三阶段复核分组并重新导出。")
        present = not batch.get("problem") and grp_glb.is_file()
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
        tex_slot, tex_fp, _ = find_latest_group_asset(pdir, assets, f"texture_{grp}")
        if batch.get("problem"):
            tex_fp = uv_fp = None
        if tex_fp:
            textured_count += 1
            try:
                latest_texture_mtime = max(latest_texture_mtime, tex_fp.stat().st_mtime)
            except OSError:
                pass

        uv_task_id = str(((uv_meta or {}).get("source_meta") or {}).get("provider_task_id") or "")
        uv_provider = str(((uv_meta or {}).get("source_meta") or {}).get("provider") or "")
        polys = int((tex_meta_map.get(grp) or {}).get("polygons") or 0) if isinstance(tex_meta_map.get(grp), dict) else 0
        measured = file_triangles(grp_glb) if present else None
        group_rows[grp] = {
            "group": grp,
            **batch,
            "polygons": measured or batch.get("polygons", polys),
            "measured_triangles": measured,
            "group_glb": {
                "exists": present,
                "path": grp_glb.relative_to(pdir).as_posix() if present else None,
                "bytes": grp_glb.stat().st_size if present else 0,
            },
            "guide_front": guide_f.relative_to(pdir).as_posix() if guide_f.is_file() else None,
            "guide_back": guide_b.relative_to(pdir).as_posix() if guide_b.is_file() else None,
            "ref_front_path": ref_f.relative_to(pdir).as_posix() if ref_f else None,
            "ref_back_path": ref_b.relative_to(pdir).as_posix() if ref_b else None,
            "uv_glb": {
                "exists": bool(uv_fp),
                "slot": uv_slot,
                "path": uv_fp.relative_to(pdir).as_posix() if uv_fp else None,
                "provider_task_id": uv_task_id,
                "provider": uv_provider,
            },
            "texture_glb": {
                "exists": bool(tex_fp),
                "slot": tex_slot,
                "path": tex_fp.relative_to(pdir).as_posix() if tex_fp else None,
                "bytes": tex_fp.stat().st_size if tex_fp else 0,
            },
        }

    return group_rows, textured_count, latest_texture_mtime


def texture_preview_status(pdir, assets, group_rows, latest_texture_mtime):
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
                if isinstance(asm_doc, dict) and isinstance(asm_doc.get("textured_groups"), list):
                    assembled_textured = asm_doc["textured_groups"]
            except (OSError, ValueError):
                pass
    if not isinstance(assembled_textured, list):
        assembled_textured = []

    # Assembly records concrete task IDs, including each active split batch.
    current = {key for key, row in group_rows.items() if row["texture_glb"]["exists"]}
    preview_stale = (
        not all(isinstance(key, str) for key in assembled_textured)
        or len(assembled_textured) != len(current)
        or set(assembled_textured) != current
        or bool(current and (not preview_exists or latest_texture_mtime > preview_mtime + 0.5))
    )

    plan = pdir / "textures/texturePlan.json"
    if plan.is_file() and "texturePlan" in assets and preview_exists:
        preview_stale |= plan.stat().st_mtime > preview_mtime
    preview_stale |= any(row.get("problem") for row in group_rows.values())
    return dict(preview_exists=preview_exists, preview_stale=preview_stale,
                assembled_textured_count=len(assembled_textured))


def write_material_styles(pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    clean = normalize_material_styles_payload(payload, default_preset="custom")
    clean["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    ms_path = pdir / "work" / "material_styles.json"
    ms_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = ms_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, ms_path)
    return clean


def extract_proportion_params(src: Dict[str, Any]) -> Dict[str, float]:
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


def has_custom_proportion(p: Dict[str, float]) -> bool:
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


def append_proportion_cli_args(cmd: List[str], p: Dict[str, float]) -> None:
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


def _export_preview(runner: BlenderRunner, work: Path, *, overwrite_base: bool = False):
    args = [
        "export-preview",
        "--character-blend", str(work / "character.blend"),
        "--base-blend", str(work / "character_assembly_base.blend"),
        "--out-body-glb", str(work / "preview_body.glb"),
        "--out-head-glb", str(work / "preview_head.glb"),
        "--out-state-json", str(work / "proportion_state.json"),
    ]
    if overwrite_base:
        args.append("--overwrite-base")
    else:
        args.append("--preserve-proportion")
    return runner.run(BLENDER_SCRIPTS / "apply_proportion.py", args)


def _apply_proportion(runner: BlenderRunner, work: Path, params: Dict[str, float]):
    args = [
        "apply",
        "--base-blend", str(work / "character_assembly_base.blend"),
        "--state-json", str(work / "proportion_state.json"),
        "--out-blend", str(work / "character.blend"),
        "--out-params-json", str(work / "assembly_params.json"),
    ]
    append_proportion_cli_args(args, params)
    return runner.run(BLENDER_SCRIPTS / "apply_proportion.py", args)


def reapply_on_blend(
    runner: BlenderRunner,
    blend_path: Path,
    ms_path: Path,
    groups_json: Path,
    textures_dir: Path,
    out_blend: Path,
    out_vrm: Optional[Path] = None,
    out_check_json: Optional[Path] = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        "--blend",
        str(blend_path),
        "--out-blend", str(out_blend),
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
    return runner.run(BLENDER_SCRIPTS / "reapply_materials.py", cmd)


def generate_texture_guides(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    rows, _, _ = inspect_texture_groups(pdir, proj["assets"], proj.get("groups"))
    requested = body.get("groups")
    if requested and not isinstance(requested, list):
        raise InvalidInput("请选择需要生成引导图的任务。")
    targets = [(key, pdir / row["group_glb"]["path"]) for key, row in rows.items()
               if row["group_glb"]["exists"] and (not requested or key in requested)]

    if not targets:
        raise InvalidInput("尚未找到 parts/group_*.glb，请先在第 3 页点击「导出 5 组纹理 GLB」。")

    generated: List[str] = []
    for grp, glb_fp in targets:
        out_f = pdir / "textures" / "guides" / f"guide_{grp}_front.png"
        out_b = pdir / "textures" / "guides" / f"guide_{grp}_back.png"
        cmd = [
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
        proc = runner.run(BLENDER_SCRIPTS / "render_preview.py", cmd, factory_startup=True)
        if proc.returncode != 0:
            raise BlenderStepError(f"Blender 导出 {grp} 引导图失败 (exit {proc.returncode})", proc.stderr[-1000:])
        generated.append(grp)

    return ProjectResult(proj, {"generated": generated})


def texture_agent_bundle(
    store: ProjectStore, project_id: str, body: Dict[str, Any], settings_store: SettingsStore, *, managed=False, runner=None,
) -> Dict[str, Any]:
    uv_routes = {
        "tripo_cn": ("Tripo 官方 API · 国内站", None),
        "tripo_global": ("Tripo 官方 API · 国际站", None),
        "tripo_web_cn": ("Tripo Studio 网页端 · 国内站", "https://studio.tripo3d.com"),
        "tripo_web_global": ("Tripo Studio 网页端 · 国际站", "https://studio.tripo3d.ai"),
    }
    defaults = settings_store.load()["defaults"]
    default_route = next(
        (route for route in (defaults["model_provider"], defaults["image_provider"]) if route in uv_routes),
        "tripo_cn",
    )
    default_api = default_route.replace("tripo_web_", "tripo_")
    uv_provider = str(body.get("uv_provider") or default_api).strip()
    if uv_provider not in uv_routes:
        raise InvalidInput(f"不支持的 UV 生成通道: {uv_provider!r}")
    uv_label, studio_url = uv_routes[uv_provider]
    texture_provider = uv_provider.replace("tripo_web_", "tripo_")
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    groups = proj.get("groups") or {}
    group_rows, _, _ = inspect_texture_groups(pdir, assets, groups)
    for row in group_rows.values():
        if row.get("problem"):
            raise InvalidInput(row["problem"])
    existing = [r for r in group_rows.values() if r["group_glb"]["exists"]]
    if not existing:
        raise InvalidInput("尚未找到已导出的 parts/group_*.glb，请先完成第 3 页导出。")

    notes = str(body.get("notes") or "").strip()
    concept_rel = find_image_rel(pdir, assets, "concept_three_view")
    profile = load_character_profile(pdir)
    prof_block = format_profile_for_prompt(
        profile,
        focus_role="all",
        include_grouping=True,
        heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
    )
    lines: List[str] = []
    pending_uv: List[str] = []
    review_uv: List[str] = []
    for r in existing:
        g = r["group"]
        if r.get("parent"):
            lines.append(f"- {r['parent']} / {r['name']} · 独立任务 `{g}`，仅含 {', '.join(r['parts'])}")
        polys = f"{r['polygons']:,}" if r["polygons"] else "?"
        guides = [label for side, label in (("front", "正"), ("back", "背")) if r[f"guide_{side}"]]
        refs = [label for side, label in (("front", "正"), ("back", "背")) if r[f"ref_{side}_path"]]
        if r["uv_glb"]["exists"]:
            uv_str = f"已有 UV (`{r['uv_glb']['path']}`)"
        elif r["texture_glb"]["exists"]:
            review_uv.append(g)
            uv_str = "无独立 UV"
        else:
            pending_uv.append(g)
            uv_str = "待 UV"
        if not r["uv_glb"]["exists"] and r["polygons"] > UV_POLYGON_WARNING:
            uv_str += f"（超过本地提醒值 {UV_POLYGON_WARNING:,} 面）"
        tx_str = f"已有贴图 (`{r['texture_glb']['path']}`)" if r["texture_glb"]["exists"] else "待贴图"
        lines.append(
            f"- `{g}`: `{r['group_glb']['path']}` (polys={polys}) · 引导图 {''.join(guides) or '无'}"
            f" · 参考图 {''.join(refs) or '无'} · {uv_str} · {tx_str}"
        )
    if concept_rel:
        lines.append(f"- 原画三视图参考: `projects/{project_id}/{concept_rel}`")

    pending_steps = "\n".join(
        f"   - `{g}`：`projects/{project_id}/{group_rows[g]['group_glb']['path']}` → `uv_{g}_01`"
        for g in pending_uv
    )
    texture_api = f"/api/projects/{project_id}/textures/run-api"
    uv_steps = ""
    if review_uv:
        uv_steps += (
            f"{'、'.join(review_uv)} 已有贴图，不计入待展开任务。自行核对来源和效果，可用且无需重绘时跳过。"
            "若需重绘，先找回匹配的 UV 文件或任务，只在超出许可时询问增量费用。\n"
        )
    if pending_uv or review_uv:
        uv_steps += (
            "展开前按当前通道核对实际上传文件的面数、计数方式和上限。面数未知时检查文件，确实超限可先在副本上试修。\n"
        )
    else:
        uv_steps = "各组已有 UV 文件，核对来源和 UV 图层后复用。\n"
    if pending_uv and studio_url:
        uv_steps += (
            f"确认站点、输入版本、组数与积分后，在 {studio_url} 为下列待展开组执行 Smart UV。\n"
            f"{pending_steps}\n"
            "在第 4 页按组「上传 UV 结果 (.glb)」，检查网格、朝向与 UV 图层。缺失时先找回已有结果，勿自行改走 API。\n"
        )
    elif pending_uv:
        uv_steps += (
            f"待展开组使用 `POST {texture_api}`，指定 `stage=uv`、`provider={uv_provider}` 和 `group`。\n"
            f"{pending_steps}\n"
        )

    if managed:
        instructions = (
            "按用户制作偏好选择已授权通道，只为需要的组占次。网页和 API 分开计次。\n"
            f"待核对 UV 的组\n{pending_steps or '没有缺少 UV 和贴图的组'}\n"
            "展开前检查面数和上限。找回已有结果，网页产物按组导入。贴图前验证本地 UV 与正面参考图，"
            "head 仅用正面，其他组检查背面。每次提交后核对任务号，同步下载并刷新版本。\n"
        )
    else:
        instructions = (
            "网页授权不含 API 上传或付费。先预检，只问缺少的许可。\n"
            "先同步已有任务。API 经 Local Core，带当前 `expected_revision` 和 `confirmed=false` 预检。"
            "仅在缺少许可时一次问清站点、输入版本、任务数、已知总费用和重大风险，费用条件、接口与参数在同一消息下方单列。获准后逐项核对并用 `confirmed=true` 提交。"
            "核对 `provider_task_id` 并同步下载，每步刷新版本。\n"
            "\n## Smart UV\n"
            + uv_steps
            + "\n## 贴图与组装\n"
            f"仅对需贴图且已有匹配 UV 的组用 `POST {texture_api}`，指定 `stage=texture`、`provider={texture_provider}`、`group`、"
            "`require_uv=true`、`texture_quality=detailed`。核对 `resolved_input` 为当前 UV 文件或对应的同站点任务 ID，"
            "网页导入使用本地 GLB。检查实际参考图，head 仅用正面，其他组核对背面缺失提示。\n"
        )
    notes_block = f"\n## 用户补充要求\n{notes}\n" if notes else ""
    instruction = (
        f"# Agent 分组 Smart UV 与 4K 贴图 ({project_id} · rev {proj['revision']})\n"
        + f"- UV 通道 {uv_label} (`{uv_provider}`) · {'手选' if body.get('uv_provider') else '默认建议'}\n"
        + ("" if managed else f"- 贴图通道 {uv_routes[texture_provider][0]} (`{texture_provider}`)\n")
        + f"- 按 `{ASSEMBLY_SKILL}` 执行，导入与任务恢复见其中的 texture-delivery.md。\n\n"
        "## 现有分组资产\n"
        + "\n".join(lines)
        + notes_block
        + (f"\n{prof_block}" if prof_block else "")
        + format_handoff(proj, stage=4)
        + texture_advice.automatic(store, project_id, proj, pending_uv, runner)
        + "\n\n## 本轮范围与费用\n"
        "核对版本和实际分组，复用匹配的结果，只处理需要更新的组。要重绘的组需有正面参考图。对齐引导图，白底、原位，排除邻组串色。缺图或错位时在副本上补齐、修正并复查。\n"
        f"贴图前用 `POST /api/projects/{project_id}/textures/inspect`（group、当前 expected_revision）或 "
        f"`python3 -m server.cli inspect-texture --id {project_id} --group <组名> --expected-revision <当前版本> --out <新目录>` 检查目标组。"
        "分图时按各自编号准备参考图、UV 并逐任务计次，head 的分图也仅用正面。保留原组归属。局部高清化与跨组校色见 `docs/texture-batches.md`。"
        "查看正背面叠图、漏画与越界位置和可见小件。浅色、遮挡及同轮廓内的串色需对照设定判断。"
        "细节不清时可加 `--uv-source model|uv|texture` 检查分配，用「同帧诊断」对照底色与材质，见 `docs/texture-check.md`。\n"
        f"{price_guidance(defaults.get('agent_price_lookup') is True)}\n"
        "网页受阻先核对原因、任务和扣费，状态不明先核账。确认未下单且未扣费、输入合规时，可为未完成组建议同站点 API，复用匹配的 UV 和参考图。"
        + instructions
        + "需要组装时按 `docs/stage-impact.md` 预览影响。范围已获准时直接带 `impact_token` 调用 "
        f"`POST /api/projects/{project_id}/assemble`。检查 `assembly_params.part_recovery` 的分件数、三角面匹配、UV、底色图及物理标注，按 `docs/texture-recovery.md` 复核异常。报告缺组、`clay_fallback_groups` 和 `assembly_params.warnings`。"
        "在第 4 页刷新并做局部视觉检查。遇到黑边或突变，用「同帧诊断」对照正常材质、无光照底色与法线偏离，保留有意的风格化着色。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "uv_provider": uv_provider,
        "pending_uv_groups": pending_uv,
        "uv_review_groups": review_uv,
        "agent_instruction": instruction,
    }


def upload_stage4_asset(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    group = str(body.get("group") or "head").strip()
    if not SAFE_SLOT_RE.match(group):
        raise InvalidInput(f"Invalid group: {group!r}")
    kind = str(body.get("kind") or "texture_glb").strip()
    if kind not in ("texture_glb", "uv_glb", "ref_front", "ref_back"):
        raise InvalidInput(f"Unsupported upload kind: {kind!r}")
    fname = Path(str(body.get("filename") or "upload.bin")).name
    ext = Path(fname).suffix.lower()

    try:
        raw_bytes = decode_base64_bytes(str(body.get("content_base64") or ""))
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    pdir = store.project_dir(project_id)
    if "texturePlan" in proj["assets"]:
        rows, _, _ = inspect_texture_groups(pdir, proj["assets"], proj.get("groups"))
        if group not in rows or rows[group].get("problem"):
            raise InvalidInput("分图任务已变化，请刷新后选择当前任务。")
    if kind in ("ref_front", "ref_back"):
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            raise InvalidInput(f"参考图仅支持 PNG/JPG/WEBP: {fname}")
        refs_dir = pdir / "textures" / "refs"
        refs_dir.mkdir(parents=True, exist_ok=True)
        side = "front" if kind == "ref_front" else "back"
        for old_ext in (".png", ".jpg", ".jpeg", ".webp"):
            old_fp = refs_dir / f"ref_{group}_{side}{old_ext}"
            if old_fp.is_file() and old_ext != ext:
                old_fp.unlink(missing_ok=True)
        dest = refs_dir / f"ref_{group}_{side}{ext}"
        dest.write_bytes(raw_bytes)
        return ProjectResult(proj, {
            "kind": kind,
            "group": group,
            "path": dest.relative_to(pdir).as_posix(),
            "revision": proj["revision"],
        })

    if ext not in (".glb", ".gltf"):
        raise InvalidInput(f"3D 模型仅支持 .glb / .gltf: {fname}")
    slot = f"uv_{group}_01" if kind == "uv_glb" else f"texture_{group}_01"
    updated = register_upload(
        store, project_id, slot, raw_bytes, ext,
        {"group": group, "kind": kind, "uploaded_by": "user", "original_filename": fname}, expected_rev,
    )

    assets = updated.get("assets") or {}
    return ProjectResult(updated, {
        "kind": kind,
        "group": group,
        "slot": slot,
        "path": (assets.get(slot) or {}).get("path", ""),
        "revision": updated["revision"],
    })


def save_material_styles(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    read_project(store, project_id)
    pdir = store.project_dir(project_id)
    clean = write_material_styles(pdir, body)
    return {"material_styles": clean}


_material_publish_lock = threading.Lock()


def _refresh_state(path: Path, *, check_pivot: bool) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("invalid proportion state")
        if check_pivot:
            world, three = data["pivot_world"], data["pivot_three"]
            for coords in (world, three):
                if (not isinstance(coords, list) or len(coords) != 3 or
                        not all(type(x) in (int, float) and math.isfinite(x) for x in coords)):
                    raise ValueError("invalid pivot")
            x, y, z = world
            if three != [x, z, -y]:
                raise ValueError("inconsistent pivot")
        return data
    except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
        raise InvalidInput("无法读取比例状态或颈部枢轴不一致，请先检查第 4 页比例记录。") from exc


def reapply_materials(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    req_target = str(body.get("target") or "auto").strip().lower()
    if req_target not in ("auto", "character", "vrm", "both"):
        raise InvalidInput(f"无效的 target 参数: {req_target!r}")

    pdir = store.project_dir(project_id)
    work = pdir / "work"
    char_blend = work / "character.blend"
    base_blend = work / "character_assembly_base.blend"
    vrm_ready_blend = work / "character_vrm_ready.blend"
    state_json = work / "proportion_state.json"
    out_vrm = pdir / "exports" / "avatar_preview.vrm"

    targets: List[str] = []
    if req_target == "character":
        if not char_blend.is_file():
            raise InvalidInput("尚未找到 work/character.blend，请先组装角色模型。")
        targets.append("character")
    elif req_target == "vrm":
        if not vrm_ready_blend.is_file():
            raise InvalidInput("尚未找到 work/character_vrm_ready.blend，请先完成第 5 步绑骨物理。")
        targets.append("vrm")
    else:
        if char_blend.is_file():
            targets.append("character")
        if vrm_ready_blend.is_file():
            targets.append("vrm")
        if not targets:
            raise InvalidInput("尚未找到 work/character.blend 或 work/character_vrm_ready.blend，无法热更新材质。")

    preview = "character" in targets and base_blend.is_file()
    has_state = state_json.is_file()
    prop_state = _refresh_state(state_json, check_pivot=preview)
    with tempfile.TemporaryDirectory(dir=pdir) as tmp:
        stage = Path(tmp)
        scratch = stage / "work"
        scratch.mkdir()
        outputs: Dict[Path, Path] = {}
        registrations = []
        ms_path = work / "material_styles.json"
        if isinstance(body.get("material_styles"), dict) or not ms_path.is_file():
            payload = body.get("material_styles")
            styles = write_material_styles(stage, payload if isinstance(payload, dict) else load_material_styles(pdir))
            ms_path = scratch / ms_path.name
            outputs[work / ms_path.name] = ms_path
        else:
            styles = load_material_styles(pdir)

        def refresh_blend(source: Path, *, vrm: bool = False) -> Path:
            dest = scratch / source.name
            result = reapply_on_blend(
                runner, source, ms_path, pdir / "parts/groups.json", pdir / "textures", dest,
                out_vrm=stage / out_vrm.name if vrm else None,
                out_check_json=scratch / "vrm_preview_check.json" if vrm else None,
            )
            if result.returncode or not dest.is_file() or not dest.stat().st_size:
                raise BlenderStepError(f"热更新 {source.name} 材质失败", result.stderr[-1200:])
            outputs[source] = dest
            return dest

        meta = {"stage": "materials_reapplied", "preset": styles.get("preset")}
        if "character" in targets:
            registrations.append(("work_character_blend", refresh_blend(char_blend), meta))
            if preview:
                refresh_blend(base_blend)
                staged_state = scratch / state_json.name
                if has_state:
                    staged_state.write_text(json.dumps(prop_state), encoding="utf-8")
                result = _export_preview(runner, scratch)
                if result.returncode:
                    raise BlenderStepError("刷新第 4 页预览 GLB 失败", result.stderr[-1200:])
                for name in ("preview_head.glb", "preview_body.glb"):
                    outputs[work / name] = scratch / name
                if not has_state:
                    prop_state = _refresh_state(staged_state, check_pivot=True)
                    outputs[state_json] = staged_state

        if "vrm" in targets:
            registrations.append(("work_character_vrm_ready", refresh_blend(vrm_ready_blend, vrm=True), meta))
            report = scratch / "vrm_preview_check.json"
            try:
                check = json.loads(report.read_text(encoding="utf-8"))
                check["vrm_path"] = str(out_vrm)
                report.write_text(json.dumps(check, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except (OSError, ValueError, TypeError) as exc:
                raise BlenderStepError("材质热更新未生成有效的 VRM 检查结果") from exc
            outputs[work / report.name] = report
            outputs[out_vrm] = stage / out_vrm.name
            registrations.append(("export_avatar_preview", outputs[out_vrm],
                                  dict(meta, stage="preview_vrm_materials_reapplied")))

        # Publish source files, preview and registered copies together, after all workers succeed.
        try:
            if any(not f.is_file() or not f.stat().st_size for f in outputs.values()):
                raise BlenderStepError("材质热更新产物不完整，未写回项目。")
            updated_proj = publish_outputs(store, proj, stage, outputs, registrations, _material_publish_lock)
        except OSError as exc:
            raise BlenderStepError("保存材质热更新结果失败", str(exc)) from exc

    return ProjectResult(updated_proj, {
        "revision": updated_proj["revision"],
        "updated_targets": targets,
        "material_styles": styles,
        "proportion_state": prop_state,
    })


def assemble_character(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    pdir = store.project_dir(project_id)
    classified_blend = pdir / "work" / "parts_classified.blend"
    if not classified_blend.is_file():
        raise InvalidInput("尚未找到 work/parts_classified.blend，请先在第 3 页点击「导出 5 组纹理 GLB」。")

    if isinstance(body.get("material_styles"), dict):
        styles = write_material_styles(pdir, body["material_styles"])
    else:
        styles = load_material_styles(pdir)
    ms_path = pdir / "work" / "material_styles.json"
    if not ms_path.is_file():
        styles = write_material_styles(pdir, styles)

    assets = proj.get("assets") or {}
    groups = proj.get("groups") or {}
    group_rows, _, _ = inspect_texture_groups(pdir, assets, groups)

    group_args: List[str] = []
    subsets = {}
    textured_groups: List[str] = []
    clay_fallback_groups: List[str] = []
    for grp, row in group_rows.items():
        if row.get("problem"):
            raise InvalidInput(row["problem"])
        if row.get("parent"):
            subsets[grp] = dict(parent=row["parent"], name=row["name"], parts=row["parts"])
        if row["texture_glb"]["exists"] and row["texture_glb"]["path"]:
            group_args.append(f"{grp}={pdir / row['texture_glb']['path']}")
            textured_groups.append(grp)
        elif row["group_glb"]["exists"] and row["group_glb"]["path"]:
            group_args.append(f"{grp}={pdir / row['group_glb']['path']}")
            clay_fallback_groups.append(grp)

    if not group_args:
        raise InvalidInput("尚未找到任何可用于组装的 group_*.glb 或 texture_*.glb。")

    out_blend = pdir / "work" / "character.blend"
    out_params = pdir / "work" / "assembly_params.json"
    state_json = pdir / "work" / "proportion_state.json"

    cmd_asm = [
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

    if subsets:
        cmd_asm.extend(["--batches", json.dumps(subsets, ensure_ascii=False)])
    proc_asm = runner.run(BLENDER_SCRIPTS / "assemble.py", cmd_asm)
    if proc_asm.returncode != 0:
        raise BlenderStepError(f"Blender 组装失败 (exit {proc_asm.returncode})", proc_asm.stderr[-1200:])

    proc_exp = _export_preview(runner, pdir / "work", overwrite_base=True)
    if proc_exp.returncode != 0:
        raise BlenderStepError(f"Blender 导出第 4 页预览 GLB 失败 (exit {proc_exp.returncode})", proc_exp.stderr[-1200:])

    prop_state = json.loads(state_json.read_text(encoding="utf-8")) if state_json.is_file() else {}
    saved_p = extract_proportion_params(prop_state.get("params") or {})
    if has_custom_proportion(saved_p):
        proc_re = _apply_proportion(runner, pdir / "work", saved_p)
        if proc_re.returncode != 0:
            raise BlenderStepError(f"恢复头身比例失败 (exit {proc_re.returncode})", proc_re.stderr[-1000:])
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

    updated = store.register_asset(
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

    asm = json.loads(out_params.read_text(encoding="utf-8")) if out_params.is_file() else {}
    return ProjectResult(updated, {
        "revision": updated["revision"],
        "textured_groups": textured_groups,
        "clay_fallback_groups": clay_fallback_groups,
        "proportion_state": prop_state,
        "assembly_params": asm,
        "material_styles": styles,
    })


def apply_proportion(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> Dict[str, Any]:
    try:
        proj = store.get_project(project_id)
    except (ProjectNotFoundError, ValueError) as exc:
        raise InvalidInput(str(exc)) from exc
    expected_rev = body.get("expected_revision")
    if expected_rev is not None and int(expected_rev) != int(proj["revision"]):
        raise StaleRevision(expected_rev, proj["revision"])

    pdir = store.project_dir(project_id)
    base_blend = pdir / "work" / "character_assembly_base.blend"
    state_json = pdir / "work" / "proportion_state.json"
    out_blend = pdir / "work" / "character.blend"
    out_params = pdir / "work" / "assembly_params.json"
    if not base_blend.is_file() or not state_json.is_file():
        raise InvalidInput("Proportion baseline not initialized for this project")

    p = extract_proportion_params(body)

    proc = _apply_proportion(runner, pdir / "work", p)
    if proc.returncode != 0:
        raise BlenderStepError(f"Blender apply failed (exit {proc.returncode})", proc.stderr[-1200:])

    prev_meta = ((proj.get("assets") or {}).get("work_character_blend") or {}).get("source_meta") or {}
    next_meta: Dict[str, Any] = {
        "stage": "assembled_mtoon_user_proportioned",
        **{k: round(v, 4 if "scale" in k else (2 if k == "pitch_deg" else 5)) for k, v in p.items()},
    }
    if isinstance(prev_meta.get("textured_groups"), list):
        next_meta["textured_groups"] = prev_meta["textured_groups"]
    if isinstance(prev_meta.get("clay_fallback_groups"), list):
        next_meta["clay_fallback_groups"] = prev_meta["clay_fallback_groups"]

    updated = store.register_asset(
        project_id,
        "work_character_blend",
        out_blend,
        source_meta=next_meta,
        expected_revision=proj["revision"],
    )

    prop_state = json.loads(state_json.read_text(encoding="utf-8"))
    asm = json.loads(out_params.read_text(encoding="utf-8")) if out_params.is_file() else {}
    return {
        "revision": updated["revision"],
        "proportion_state": prop_state,
        "assembly_params": asm,
    }


_NECK_PROFILE_CHECK = (
    "分别判断贴合与侧面曲线。命中只代表找到了交点。即使测线全部命中，也要关掉测线看左右侧影。"
    "对照设定，从领口内的颈根沿皮肤描到耳后、后脑下缘，检查有无突然内缩、台阶或尖凸。"
    "临时隐藏遮挡定位，再恢复完整造型复查。看不清的部位标为未验证。"
)


def inspection_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Keep each browser-rendered sheet with its own preview settings, outside the asset ledger."""
    if body.get("expected_revision") is None:
        raise InvalidInput("请提供 expected_revision。")
    project = checked_project(store, project_id, body)
    settings = body.get("settings")
    prompts = {
        "body": "先看完整造型正侧背，再同位看肩腋到肘腕手、胸背腰腹、髋膝到踝足。"
                "记录静态已有的断口、压扁、接缝和衣物遮挡，区分原画设计。按 docs/body-motion.md 移交换姿复查，未绑骨不判动态通过。",
        "face": "检查仰视眼缘、斜侧嘴鼻阴影和半身观感。",
        "hair": "对照参考图检查发根、弧线、发尖和侧面遮挡。黑边可用「同帧诊断」对照底色与法线偏离，先核实是否影响实际观感。",
        "neck": "对照耳下、后颈和领口，区分真实开缝和临时隐藏导致的露底。"
                "如有 settings.neck，核对所选边界与下颌表面、命中覆盖和比例变化。竖直距离以毫米计，正为间隔，负为重叠。"
                "截面估测和未命中处请结合完整造型仰视复核。" + _NECK_PROFILE_CHECK,
    }
    if not isinstance(settings, dict) or str(settings.get("area")) not in prompts:
        raise InvalidInput("请选择全身、面部、发型或头颈检查。")
    try:
        image = decode_base64_bytes(body.get("png"))
    except ValueError as exc:
        raise InvalidInput("缺少 PNG 检查图或编码不正确。") from exc
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or not image.endswith(bytes.fromhex("0000000049454e44ae426082")):
        raise InvalidInput("请提供完整的 PNG 检查图。")
    pdir = store.project_dir(project_id)
    root = pdir / "work" / "assembly_checks"
    root.mkdir(parents=True, exist_ok=True)
    dest = root / uuid4().hex
    revision = project["revision"]
    report = dict(project=project_id, revision=revision, settings=settings)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        work = Path(tmp)
        (work / "views.png").write_bytes(image)
        (work / "settings.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        checked_project(store, project_id, body)
        work.rename(dest)
    directory = dest.relative_to(pdir).as_posix()
    path = f"projects/{project_id}/{directory}"
    instruction = (
        f"# 阶段 4 局部视觉检查 · {project_id} · rev {revision}\n"
        f"参考 `{ASSEMBLY_SKILL}` 的局部视觉检查，`docs/assembly-inspection.md` 说明了视图限制。\n"
        f"查看 `{path}/views.png` 和同目录 `settings.json`，核实取景、比例参数及隐藏项。\n"
        "这是 Studio 静态预览，可能含未保存调整。请先核实项目版本，再与项目 images 下的原画对照。\n"
        f"{prompts[settings['area']]} 按视角说明可见现象、可能原因和不确定处。"
        "需要时补拍同机位灰模、贴图或恢复遮挡后的视图。只报告观察结果和建议，不修改模型。"
    )
    return dict(directory=directory, agent_instruction=instruction, revision=revision)


def proportion_agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    concept_rel = find_image_rel(pdir, assets, "concept_three_view")
    state_path = pdir / "work" / "proportion_state.json"
    prop_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    saved = prop_state.get("params")
    params_line = (
        f"- 已保存参数（缺项显示默认值，不含未保存的滑杆调整） `{json.dumps(extract_proportion_params(saved))}`\n"
        if isinstance(saved, dict) and saved else "- 未找到已保存参数，请先核对比例状态，暂停写入。\n"
    )
    cur_m = prop_state.get("current_metrics") or prop_state.get("metrics") or {}
    notes = str(body.get("notes") or "").strip()

    profile = load_character_profile(pdir)
    prof_block = format_profile_for_prompt(
        profile,
        focus_role="all",
        include_grouping=False,
        heading="## 当前角色特征档案（自动注入，来自 work/character_profile.json）",
    )
    notes_block = f"\n## 用户补充调节意向\n{notes}\n" if notes else ""
    ref_line = (
        f"- 原画全身三视图对照: `projects/{project_id}/{concept_rel}`\n"
        if concept_rel
        else "- 原画全身三视图: 暂未上传（请核对用户目标，说明缺少的对照）\n"
    )

    instruction = (
        f"# Agent 视觉校准头身与三轴比例任务包 ({project_id} · rev {proj['revision']})\n\n"
        "## 基准资产与当前数值\n"
        f"按 `{ASSEMBLY_SKILL}` 执行，保存前查看其中的 proportions.md。\n"
        f"- 基准 Blend: `projects/{project_id}/work/character_assembly_base.blend`\n"
        f"- 输出 Blend: `projects/{project_id}/work/character.blend`\n"
        f"- 比例状态 JSON: `projects/{project_id}/work/proportion_state.json`\n"
        f"{ref_line}"
        f"- 状态文件记录的指标: 头身比 `{cur_m.get('heads_tall', '?')}` · 头顶身高 `{cur_m.get('skull_total_height_m', '?')} m`\n"
        f"{params_line}"
        f"{notes_block}"
        + (f"\n{prof_block}" if prof_block else "")
        + "\n## 对照与交付\n"
        "对照正、侧、背面和原画，说明目标部位与应保留的特征。用第 4 页「局部视觉检查」对比已保存与当前比例，"
        "先用「全身」对照肩肘腕手、胸腰、髋膝与踝足的静态轮廓，已有凹陷、衣物遮挡和接缝记入交接。"
        "复查面部、发型、耳下、后颈和领口。用「头颈接合」对照调整前后的间隔与重叠，再关掉测线看两侧后颈曲线和仰视遮挡。只请求评估时停在建议。\n"
        "保存会从基准重建当前场景。先核实基准、比例状态和未回写的局部修补。基准或状态缺失时停止保存。"
        "将改动合入最新保存的全部 12 个参数，漏项会恢复默认值。按 `docs/stage-impact.md` 预览影响。"
        f"范围已获准时向 `POST /api/projects/{project_id}/proportion` 提交相同的顶层参数、当前 `expected_revision` 和 `impact_token`。"
        "有匹配的保存前保护点时，运行 history compare。确认头身组装配对 changed=true 后按 docs/static-compare.md 交付 static_comparison.url。预览相同时先核对导出。"
        "刷新并对照保存结果，说明变化和待复核项。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "agent_instruction": instruction,
    }


def neck_fix_agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    char_blend = pdir / "work" / "character.blend"
    if not char_blend.is_file():
        raise InvalidInput("尚未生成 work/character.blend，请先在第 4 页完成模型组装。")

    assets = proj.get("assets") or {}
    concept_rel = find_image_rel(pdir, assets, "concept_three_view")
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
    profile = format_profile_for_prompt(
        load_character_profile(pdir), focus_role="all", include_grouping=False,
        heading="## 角色特征（work/character_profile.json）",
    )
    notes = str(body.get("notes") or "").strip()
    notes_block = f"\n## 用户补充观察与要求\n{notes}\n" if notes else ""
    ref_line = (
        f"- 可对照 `projects/{project_id}/{concept_rel}` 中的下颌、颈部、衣领轮廓与材质。\n"
        if concept_rel
        else ""
    )
    revision = proj["revision"]

    instruction = (
        f"# Agent 头颈衔接缺口与几何过渡修复任务包 ({project_id} · rev {revision})\n\n"
        f"按 `{ASSEMBLY_SKILL}` 执行，按需参考 hair-and-neck.md 和 proportions.md。\n"
        f"- 核对 `projects/{project_id}/work/character.blend`、`work/character_assembly_base.blend` 与 `work/proportion_state.json`。\n"
        f"{pivot_line}{ref_line}{notes_block}{profile}\n"
        "\n## 诊断与局部返工\n"
        "先看 `docs/assembly-inspection.md` 的头颈案例。用第 4 页「局部视觉检查」核对比例和隐藏项，"
        "在「头颈接合」确认颈顶边界与下颌表面，仰视复核间隔、重叠和未命中处。\n"
        f"{_NECK_PROFILE_CHECK}"
        "只要求检查时给出观察和建议。\n"
        "要求修复时按 `docs/rework.md` 在 `proportion` 返工副本中自主试修、复验，保留已验收的比例、发丝轮廓、材质和分组。"
        "首轮先画出目标侧影。若仅颈顶过短，局部延展颈顶。若后颈突折，沿多层网格逐渐过渡到后脑。"
        "保留发丝和颈部之间的合理留白。复查下颌、衣领穿插及 UV、法线。"
        "核对基准与当前场景的差异，避免下次保存丢失修补。未经同意不重设基准或重置滑杆。\n"
        "在 `scratch/` 交付左右侧同机位前后对照，补看两侧微仰（方位 ±90°、仰角 -10°）及邻近角度。"
        "复查预览、重复应用比例后的接缝与变化文件，分别说明贴合和轮廓。\n"
        "完成后 rework inspect，主动给出 Studio 地址加 static_comparison.url 的可旋转对照链接，按 docs/static-compare.md 附上耳下、两侧微仰与后颈机位。无可用预览时说明原因。等待用户验收。"
        "重新组装可能覆盖本次修复，转头和抬头时的表现留待实机复查。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "agent_instruction": instruction,
    }
