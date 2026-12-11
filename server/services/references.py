# SPDX-License-Identifier: Apache-2.0
"""Local reference images, reviews, character profiles and agent instructions."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore
from server.services import (
    SAFE_SLOT_RE, BlenderStepError, InvalidInput, MissingAsset, ProjectResult,
    checked_project, project_write, read_project,
)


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


def update_ref_prompts_file(pdir: Path, updates: Dict[str, str]) -> Dict[str, str]:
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


def write_character_profile(pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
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


def format_profile_for_prompt(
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


def write_view_prefs(pdir: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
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


def save_ref_review(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    slots = body.get("slots") if isinstance(body.get("slots"), dict) else {}
    defects = body.get("defects") if isinstance(body.get("defects"), list) else []
    pdir = store.project_dir(project_id)
    review_path = pdir / "work" / "ref_review.json"
    review_path.parent.mkdir(parents=True, exist_ok=True)

    review_doc = {
        "slots": slots,
        "defects": defects,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    tmp_path = review_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(review_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, review_path)

    with project_write():
        updated = store.register_asset(
            project_id,
            "work_ref_review",
            review_path,
            source_meta={"stage": "reference_review", "defect_count": len(defects)},
            expected_revision=expected_rev,
        )

    return {
        "revision": updated["revision"],
        "ref_review": review_doc,
    }


def save_ref_prompts(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    read_project(store, project_id)

    updates: Dict[str, str] = {}
    if isinstance(body.get("prompts"), dict):
        updates.update({str(k): str(v or "") for k, v in body["prompts"].items()})
    elif body.get("slot"):
        updates[str(body["slot"]).strip()] = str(body.get("prompt") or "")
    else:
        raise InvalidInput("Provide 'prompts' object or 'slot'+'prompt'")

    pdir = store.project_dir(project_id)
    doc = update_ref_prompts_file(pdir, updates)
    return {"ref_prompts": doc}


def profile_extract_bundle(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    proj = read_project(store, project_id)

    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    found_refs: List[str] = []
    for slot in REF_SLOTS_ORDER:
        rel = find_image_rel(pdir, assets, slot)
        if rel and (pdir / rel).is_file():
            found_refs.append(f"- `{slot}`: `projects/{project_id}/{rel}`")
    if not found_refs:
        raise InvalidInput("请先在第 1 页上传参考图（至少上传全身三视图参考或任意视图），再生成特征提取任务包。")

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
    return {
        "agent_workflow": True,
        "project_id": project_id,
        "revision": proj["revision"],
        "agent_instruction": instruction,
    }


def save_character_profile(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    read_project(store, project_id)
    pdir = store.project_dir(project_id)
    doc = write_character_profile(pdir, body)
    return {"character_profile": doc}


def save_view_prefs(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    read_project(store, project_id)
    pdir = store.project_dir(project_id)
    try:
        prefs = write_view_prefs(pdir, body)
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    return {"view_prefs": prefs}


def mirror_image(
    store: ProjectStore, project_id: str, body: Dict[str, Any], runner: BlenderRunner,
) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    source_slot = str(body.get("source_slot") or body.get("slot") or "").strip()
    target_slot = str(body.get("target_slot") or source_slot).strip()
    if not source_slot or not SAFE_SLOT_RE.match(source_slot) or not SAFE_SLOT_RE.match(target_slot):
        raise InvalidInput("Invalid image slot")

    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    src_rel = find_image_rel(pdir, assets, source_slot)
    if not src_rel:
        raise MissingAsset(f"Image for slot {source_slot!r} not found")
    src_path = pdir / src_rel

    tmp_out: Optional[Path] = None
    try:
        with project_write():
            with tempfile.NamedTemporaryFile(dir=pdir / "work", suffix=".png", delete=False) as tf:
                tmp_out = Path(tf.name)
            cmd = [
                "mirror",
                "--input",
                str(src_path),
                "--output",
                str(tmp_out),
            ]
            proc = runner.run(BLENDER_SCRIPTS / "align_views.py", cmd)
            if proc.returncode != 0:
                raise BlenderStepError(f"Mirror failed (exit {proc.returncode})", proc.stderr[-800:])
            updated = store.register_asset(
                project_id,
                target_slot,
                tmp_out,
                source_meta={"derived_from": source_slot, "operation": "horizontal_mirror"},
                expected_revision=expected_rev,
            )
    finally:
        if tmp_out is not None and tmp_out.exists():
            tmp_out.unlink(missing_ok=True)

    return ProjectResult(updated, {
        "revision": updated["revision"],
        "slot": target_slot,
    })
