# SPDX-License-Identifier: Apache-2.0
"""Local texture guides, material styles, assembly and proportion workflows."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectNotFoundError, ProjectStore
from server.services import (
    SAFE_SLOT_RE, BlenderStepError, InvalidInput, ProjectResult, StaleRevision,
    checked_project, decode_base64_bytes, read_project, register_upload,
)
from server.services.references import find_image_rel, format_profile_for_prompt, load_character_profile
from server.settings_store import SettingsStore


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
        tex_slot, tex_fp, _ = find_latest_group_asset(pdir, assets, f"texture_{grp}")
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
                "bytes": grp_glb.stat().st_size if grp_glb.is_file() else 0,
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
    out_vrm: Optional[Path] = None,
    out_check_json: Optional[Path] = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [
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
    return runner.run(BLENDER_SCRIPTS / "reapply_materials.py", cmd)


def generate_texture_guides(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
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
    store: ProjectStore, project_id: str, body: Dict[str, Any], settings_store: SettingsStore,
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
        f"- 4K 贴图重绘通道: {uv_routes[texture_provider][0]} (`{texture_provider}`)\n"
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
        f"   - 通过 `POST {texture_api}` 指定 `stage=texture`、`provider={texture_provider}`、`group`、"
        "`require_uv=true`、`texture_quality=detailed` 和当前 `expected_revision`。预检确认 `resolved_input` 指向当前 UV 的本地文件或其同站点任务 ID。"
        "网页端导入的 UV 使用本地 GLB。展示任务数并经用户确认后提交，再同步登记 `texture_<group>_01`。\n"
        "5. **组装并刷新第 4 页全彩 3D 预览**\n"
        f"   - 全部贴图登记完毕后，直接调用 `POST /api/projects/{project_id}/assemble`（或依次运行 `blender/assemble.py` 与 `blender/apply_proportion.py export-preview --overwrite-base`）把贴图装配进 `work/character.blend` 并刷新 `work/preview_head.glb` / `work/preview_body.glb`。\n"
        "   - 完成后提示用户在 Web 工作室第 4 页点击 **「↻ 刷新状态」** 即可直接预览全彩贴图效果，再继续调比例和 MToon × PBR 材质混搭。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "uv_provider": uv_provider,
        "pending_uv_groups": [row["group"] for row in pending_uv],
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


def reapply_materials(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    req_target = str(body.get("target") or "auto").strip().lower()
    if req_target not in ("auto", "character", "vrm", "both"):
        raise InvalidInput(f"无效的 target 参数: {req_target!r}")

    pdir = store.project_dir(project_id)
    if isinstance(body.get("material_styles"), dict):
        styles = write_material_styles(pdir, body["material_styles"])
    else:
        styles = load_material_styles(pdir)
    ms_path = pdir / "work" / "material_styles.json"
    if not ms_path.is_file():
        styles = write_material_styles(pdir, styles)

    groups_json = pdir / "parts" / "groups.json"
    textures_dir = pdir / "textures"
    char_blend = pdir / "work" / "character.blend"
    base_blend = pdir / "work" / "character_assembly_base.blend"
    vrm_ready_blend = pdir / "work" / "character_vrm_ready.blend"
    state_json = pdir / "work" / "proportion_state.json"
    out_vrm = pdir / "exports" / "avatar_preview.vrm"
    check_json = pdir / "work" / "vrm_preview_check.json"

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

    updated_targets: List[str] = []
    cur_rev = expected_rev
    updated_proj = proj

    if "character" in targets:
        proc_c = reapply_on_blend(runner, char_blend, ms_path, groups_json, textures_dir)
        if proc_c.returncode != 0:
            raise BlenderStepError(f"热更新 character.blend 材质失败 (exit {proc_c.returncode})", proc_c.stderr[-1200:])
        if base_blend.is_file():
            proc_b = reapply_on_blend(runner, base_blend, ms_path, groups_json, textures_dir)
            if proc_b.returncode != 0:
                raise BlenderStepError(f"热更新 character_assembly_base.blend 材质失败 (exit {proc_b.returncode})", proc_b.stderr[-1200:])
            proc_exp = _export_preview(runner, pdir / "work")
            if proc_exp.returncode != 0:
                raise BlenderStepError(f"刷新第 4 页预览 GLB 失败 (exit {proc_exp.returncode})", proc_exp.stderr[-1200:])
        updated_targets.append("character")
        updated_proj = store.register_asset(
            project_id,
            "work_character_blend",
            char_blend,
            source_meta={"stage": "materials_reapplied", "preset": styles.get("preset")},
            expected_revision=cur_rev,
        )
        cur_rev = int(updated_proj["revision"])

    if "vrm" in targets:
        proc_v = reapply_on_blend(
            runner,
            vrm_ready_blend,
            ms_path,
            groups_json,
            textures_dir,
            out_vrm=out_vrm,
            out_check_json=check_json,
        )
        if proc_v.returncode != 0:
            raise BlenderStepError(f"无损热更新 VRM 材质失败 (exit {proc_v.returncode})", proc_v.stderr[-1200:])
        updated_targets.append("vrm")
        u1 = store.register_asset(
            project_id,
            "work_character_vrm_ready",
            vrm_ready_blend,
            source_meta={"stage": "materials_reapplied", "preset": styles.get("preset")},
            expected_revision=cur_rev,
        )
        updated_proj = store.register_asset(
            project_id,
            "export_avatar_preview",
            out_vrm,
            source_meta={"stage": "preview_vrm_materials_reapplied", "preset": styles.get("preset")},
            expected_revision=int(u1["revision"]),
        )

    prop_state = json.loads(state_json.read_text(encoding="utf-8")) if state_json.is_file() else {}
    return ProjectResult(updated_proj, {
        "revision": updated_proj["revision"],
        "updated_targets": updated_targets,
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
    textured_groups: List[str] = []
    clay_fallback_groups: List[str] = []
    for grp, row in group_rows.items():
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


def inspection_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Keep each browser-rendered sheet with its own preview settings, outside the asset ledger."""
    if body.get("expected_revision") is None:
        raise InvalidInput("请提供 expected_revision。")
    project = checked_project(store, project_id, body)
    settings = body.get("settings")
    prompts = {
        "face": "检查仰视眼缘、斜侧嘴鼻阴影和半身观感。",
        "hair": "对照参考图检查发根、弧线、发尖和侧面遮挡。",
        "neck": "对照耳下、后颈和领口，区分真实开缝和临时隐藏导致的露底。",
    }
    if not isinstance(settings, dict) or str(settings.get("area")) not in prompts:
        raise InvalidInput("请选择面部、发型或头颈检查。")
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
        f"查看 `{path}/views.png` 和同目录 `settings.json`，核实取景、比例参数及隐藏项。\n"
        "这是 Studio 静态预览，可能含未保存调整。请先核实项目版本，再与项目 images 下的原画对照。\n"
        f"{prompts[settings['area']]} 按视角说明可见现象、可能原因和不确定处。"
        "需要时补拍同机位灰模、贴图或恢复遮挡后的视图。只报告观察结果，等待用户选择修法。"
    )
    return dict(directory=directory, agent_instruction=instruction, revision=revision)


def proportion_agent_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    concept_rel = find_image_rel(pdir, assets, "concept_three_view")
    state_path = pdir / "work" / "proportion_state.json"
    prop_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    cur_p = extract_proportion_params(prop_state.get("params") or {})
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
        "## 待修补资产与基准信息\n"
        f"- 目标场景 Blend: `projects/{project_id}/work/character.blend`\n"
        f"{pivot_line}"
        f"{ref_line}"
        f"{notes_block}{profile}\n"
        "\n## 执行步骤\n"
        "1. 在独立备份目录中保存 `work/character.blend`、现有的 `work/character_assembly_base.blend` "
        "和 `work/proportion_state.json`，在工作副本上修补。\n"
        "2. **多角度颈部特写诊断**：\n"
        "   - 在 Blender 围绕实际头颈接缝渲染正面、两侧、背面和微仰视特写，保存为 `work/qa_neck_before.png`。"
        "确认问题出在接缝、颈围过渡、局部错位还是衣领内露底。\n"
        "3. **局部修补**。在工作副本中编辑 `Tex_upper_body` 与 `Tex_head` 的接缝，保持当前头身比例和其他部位的形状。\n"
        "   - 优先延展已有颈部边界顶点，常规人形可参考向上嵌入颅底 1.5–3.0 cm，并以抬头、低头和转头约 ±25° 检查接缝。按当前角色尺度、下颌和衣领轮廓调整深度。"
        "若颈部网格缺失，仅补建连接衣领和头部所需的过渡网格，参照邻近皮肤 UV。\n"
        "   - 保持肤色区 UV 和法线连续，保留原有贴图、MToon/PBR 材质、`Tex_*` 集合与 `acc_texture_group` / `acc_physics_group` 属性。\n"
        "4. **对照检查并更新预览**。以相同机位渲染 `work/qa_neck_after.png`，"
        "对照确认缺口闭合、下巴及衣领无穿出、侧面曲线连贯。通过后核对项目仍为本包版本，再写回 `work/character.blend`。\n"
        "   - 使用 `--overwrite-base --reset-params` 将修复后的模型设为新比例基准。"
        "已保存的比例会保留在模型几何中，页面滑块回到默认值，避免重复应用旧比例。\n"
        f"     `BLENDER --background --python blender/apply_proportion.py -- export-preview --character-blend projects/{project_id}/work/character.blend --base-blend projects/{project_id}/work/character_assembly_base.blend --out-body-glb projects/{project_id}/work/preview_body.glb --out-head-glb projects/{project_id}/work/preview_head.glb --out-state-json projects/{project_id}/work/proportion_state.json --overwrite-base --reset-params`\n"
        f"   - 登记修复资产 `python3 -m server.cli asset-register --id {project_id} --slot work_character_blend --file projects/{project_id}/work/character.blend --expected-revision {revision}`。"
        "若登记产生版本冲突，停止写入并同步最新状态。\n"
        "5. **在第 4 页验收**。交付修复前后对照图，请用户点击 **「↻ 刷新状态」** 检查新预览。"
        "重新执行组装会从原始分组 GLB 重建模型，覆盖本次修复。"
    )
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "agent_instruction": instruction,
    }
