# SPDX-License-Identifier: Apache-2.0
"""Reference image generation, reviews, character profiles and agent instructions."""

from __future__ import annotations

import json
import os
import shlex
import tempfile
import time
import urllib.error
import uuid
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple, Union

from server.blender_runner import BLENDER_SCRIPTS, BlenderRunner
from server.project_store import ProjectStore, RevisionConflictError
from server.providers.gemini_image import GeminiImageClient
from server.providers.openai_image import DEFAULT_MODEL as DEFAULT_OPENAI_IMAGE_MODEL, OpenAIImageClient
from server.services import (
    SAFE_SLOT_RE, BlenderStepError, ImageProviderError, InvalidInput, MissingAsset, ProjectResult,
    checked_project, project_write, read_project,
)
from server.settings_store import ALLOWED_IMAGE_PROVIDERS

if TYPE_CHECKING:
    from server.services.jobs import ProviderJobs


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
        "按 `.agents/skills/character-multiview-refs/SKILL.md` 提取特征，只更新档案。\n"
        f"- 输出文件: `projects/{project_id}/work/character_profile.json`{notes_line}\n\n"
        "## 逐张核对参考图，按角色自身左右记录不对称细节，注明视图冲突\n"
        + "\n".join(found_refs)
        + "\n\n## 请提取并写入如下 JSON 结构（简明、客观描述可见视觉特征，避免臆测）\n"
        "```json\n"
        "{\n"
        '  "summary": "角色整体身份/服装风格的 1-2 句概括",\n'
        '  "style_notes": "赛璐璐平涂/渐变/材质质感说明",\n'
        '  "head_features": "头部轮廓、发型、眼睛与装饰",\n'
        '  "body_features": "身体、衣着与配件的数量、位置和连接关系",\n'
        '  "grouping_hints": {\n'
        '    "head": "第3步应归入 head 的面部部件提示",\n'
        '    "hair": "应归入 hair 的头发及头部小发饰提示",\n'
        '    "upper_body": "应归入 upper_body 的上装/手臂部件提示",\n'
        '    "lower_body": "应归入 lower_body 的下装与腿足部件提示",\n'
        '    "accessories": "应归入 accessories 的身体大件独立配饰提示",\n'
        '    "physics_notes": "预期运动关系，注明不确定处"\n'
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


def generate_image(
    jobs: ProviderJobs, project_id: str, body: Dict[str, Any], openai_image_submit_lock,
    *, gemini_factory=GeminiImageClient, openai_factory=OpenAIImageClient,
) -> Union[Dict[str, Any], ProjectResult]:
    proj = checked_project(jobs.store, project_id, body)

    provider = str(body.get("provider") or "tripo_cn").strip()
    if provider not in ALLOWED_IMAGE_PROVIDERS:
        raise InvalidInput(f"不支持的生图渠道: {provider!r}")

    mode = str(body.get("mode") or "image_to_image").strip()
    if mode not in ("text_to_image", "image_to_image", "image_to_multiview"):
        raise InvalidInput(f"Unsupported image generation mode: {mode!r}")
    provider_label = {"gemini": "Gemini", "openai": "OpenAI GPT Image"}.get(provider)
    if provider_label and mode == "image_to_multiview":
        raise InvalidInput(f"{provider_label} 渠道单次生成 1 张视图，请选择「图生图 / 拆视图」逐张生成，或切换到 Tripo v3 使用四视图衍生。")

    if provider == "gemini":
        default_model = "gemini-2.5-flash-image"
    elif provider == "openai":
        default_model = DEFAULT_OPENAI_IMAGE_MODEL
    elif provider == "manual_web":
        default_model = "agent-workflow"
    else:
        default_model = "seedream_v5" if mode != "image_to_multiview" else ""

    raw_model = body.get("model", default_model)
    model = str(raw_model if raw_model is not None else default_model).strip()
    default_target = "head" if mode == "image_to_multiview" else "head_front"
    target_slot = str(body.get("target_slot") or default_target).strip()
    if not SAFE_SLOT_RE.match(target_slot):
        raise InvalidInput(f"Invalid target_slot: {target_slot!r}")

    raw_sources = body.get("source_slots")
    if raw_sources is None and body.get("source_slot"):
        raw_sources = [body.get("source_slot")]
    source_slots = [str(s).strip() for s in (raw_sources or []) if str(s).strip()]
    prompt = str(body.get("prompt") or "").strip()
    negative_prompt = str(body.get("negative_prompt") or "").strip() or None
    aspect_ratio = str(body.get("aspect_ratio") or "3:4").strip() or None
    confirmed = bool(body.get("confirmed")) if provider == "manual_web" else body.get("confirmed") is True
    openai_preview = {}
    if provider == "openai":
        if not isinstance(raw_model, str) or not model or not all(c.isprintable() and not c.isspace() for c in model):
            raise InvalidInput("请输入有效的 GPT Image 模型 ID。")
        if len(source_slots) > 16 or len(prompt) > 32000:
            raise InvalidInput("GPT Image 最多支持 16 张参考图和 32000 字符的提示词。")
        if confirmed and body.get("expected_revision") is None:
            raise InvalidInput("提交 GPT Image 任务须提供 expected_revision。")
        sizes = {
            "1:1": "1024x1024", "3:4": "1024x1536", "2:3": "1024x1536",
            "4:3": "1536x1024", "3:2": "1536x1024", "auto": "auto",
        }
        size = sizes.get("4:3" if target_slot == "concept_three_view" and not body.get("aspect_ratio") else aspect_ratio)
        if size is None:
            raise InvalidInput("GPT Image 支持方形、横版、竖版或自动尺寸。")
        openai_preview = {
            "endpoint": "/v1/images/edits" if mode == "image_to_image" else "/v1/images/generations",
            "size": size,
        }

    if provider != "manual_web" and mode in ("text_to_image", "image_to_image") and not prompt:
        raise InvalidInput("请填写生图提示词 (prompt)")
    if mode in ("image_to_image", "image_to_multiview") and not source_slots:
        raise InvalidInput(f"{mode} 模式必须指定至少 1 张参考底图")

    pdir = jobs.store.project_dir(project_id)
    assets = proj.get("assets") or {}
    source_paths: List[Path] = []
    source_rels: List[str] = []
    for slot in source_slots:
        if not SAFE_SLOT_RE.match(slot):
            raise InvalidInput(f"Invalid source slot: {slot!r}")
        rel = find_image_rel(pdir, assets, slot)
        if not rel:
            raise MissingAsset(f"参考图槽位 {slot!r} 不存在或尚未上传")
        source_paths.append(pdir / rel)
        source_rels.append(rel)

    prov_info = jobs.settings.inspect_providers().get(provider, {})
    target_desc = (
        f"{target_slot}_{{front,left,back,right}}" if mode == "image_to_multiview" else target_slot
    )
    if not confirmed:
        return {
            **jobs.preview(proj, provider, prov_info),
            "mode": mode,
            "model": model or "(默认)",
            "target_slot": target_slot,
            "target_description": target_desc,
            "source_slots": source_slots,
            "prompt": prompt,
            "estimated_tasks": 1 if provider != "manual_web" else 0,
            **openai_preview,
        }

    if mode != "image_to_multiview" and prompt:
        update_ref_prompts_file(pdir, {target_slot: prompt})

    if provider == "manual_web":
        return _manual_image_bundle(proj, pdir, mode, target_slot, target_desc, source_slots, source_rels, prompt)

    if not prov_info.get("configured"):
        raise InvalidInput(f"Provider {provider!r} 未配置密钥，请先在右上角「设置中心」配置密钥文件路径或环境变量。")

    if provider == "openai":
        return _generate_openai_image(
            jobs, openai_factory, openai_image_submit_lock, proj, pdir, mode, model,
            target_slot, source_slots, source_paths, prompt, size,
        )

    if provider == "gemini":
        return _generate_gemini_image(
            jobs, gemini_factory, proj, pdir, mode, model, target_slot, source_slots, source_paths, prompt, aspect_ratio,
        )

    try:
        client = jobs.client(provider)
        uploaded_tokens = [client.upload_file(sp) for sp in source_paths]

        if mode == "text_to_image":
            send = partial(
                client.submit_text_to_image,
                prompt=prompt,
                model=model or "seedream_v5",
                negative_prompt=negative_prompt,
                aspect_ratio=aspect_ratio,
            )
        elif mode == "image_to_image":
            send = partial(
                client.submit_image_to_image,
                prompt=prompt,
                input=uploaded_tokens[0] if len(uploaded_tokens) == 1 else None,
                inputs=uploaded_tokens if len(uploaded_tokens) > 1 else None,
                model=model or "seedream_v5",
            )
        else:
            send = partial(
                client.submit_image_to_multiview,
                input=uploaded_tokens[0],
                model=model or None,
            )

        job, _ = jobs.submit_confirmed(
            proj, f"image_{mode}", provider, model or "tripo-v3-default",
            {"mode": mode, "target_slot": target_slot, "source_slots": source_slots, "prompt": prompt},
            send, missing_id="Tripo response missing task_id: {response}",
        )
        updated = jobs.store.get_project(project_id)
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc

    return {
        "dry_run": False,
        "confirmed": True,
        "job": job,
        "revision": updated["revision"],
    }


def _manual_image_bundle(
    proj: Dict[str, Any], pdir: Path, mode: str, target_slot: str, target_desc: str,
    source_slots: List[str], source_rels: List[str], prompt: str,
) -> Dict[str, Any]:
    project_id = proj["id"]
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
    else:
        slots = [target_slot]
        task = ""
    commands = "\n".join(
        f'python3 -m server.cli asset-register --id {shlex.quote(project_id)} --slot {slot} '
        f'--file "<{slot} 生成图路径>" --expected-revision {proj["revision"] if i == 0 else "<上次登记返回的版本号>"}'
        for i, slot in enumerate(slots)
    )
    reg_hint = "用每次返回的版本号逐张登记。" if len(slots) > 1 else "登记前核对当前版本。"
    if any(find_image_rel(pdir, proj["assets"], slot) for slot in slots):
        reg_hint += "替换已有目标图前用 impact protect 保护 refs 阶段。"
    reg_hint += f"\n\n```sh\n{commands}\n```"
    side_check = ""
    if "head_left" in slots or "head_right" in slots:
        side_check = "生成侧视图前，对照原画侧影，避免把长后发画到下颌前方，保留设计中的前发束。\n"
    elif "body_left" in slots or "body_right" in slots:
        side_check = "生成侧视图前，核对正背面手臂的侧向投影。若为向两侧展开的 A-Pose，手腕通常靠近髋部，避免误画成向前平举。\n"
    prompt_text = "\n\n".join(filter(None, (task, prompt))) or "（请按对应视图生成正交白底参考图）"
    from server.services.expression_art import NEXT
    focus_role = "body" if target_slot.startswith("body") else ("head" if target_slot.startswith("head") else "all")
    profile = load_character_profile(pdir)
    prof_block = format_profile_for_prompt(profile, focus_role=focus_role, heading="## 角色特征档案（自动注入）")
    instruction = (
        f"# Agent / 手动生图任务包 ({project_id} · rev {proj['revision']})\n"
        "按 `.agents/skills/character-multiview-refs/SKILL.md` 制作目标视图，保留其他已确认视图。"
        "对照原画自行修正方向、姿势和细节偏差，复验后展示对照。勿自行改用付费通道。\n"
        f"- 目标槽位: `{target_desc}`\n"
        f"- 生图模式: `{mode}`\n"
        f"- 参考底图:\n{src_lines}\n"
        f"{prof_block}\n"
        f"{side_check}"
        f"## 提示词 (Prompt)\n{prompt_text}\n\n"
        f"## 完成后登记命令（或直接在网页上传图片）\n{reg_hint}"
        + (NEXT if "head_front" in slots else "")
    )
    return {
        "dry_run": False,
        "agent_workflow": True,
        "provider": "manual_web",
        "target_slot": target_slot,
        "target_description": target_desc,
        "agent_instruction": instruction,
        "revision": proj["revision"],
    }


def _generate_gemini_image(
    jobs: ProviderJobs, gemini_factory, proj: Dict[str, Any], pdir: Path, mode: str, model: str,
    target_slot: str, source_slots: List[str], source_paths: List[Path], prompt: str, aspect_ratio: Optional[str],
) -> ProjectResult:
    project_id = proj["id"]
    tmp_raw: Optional[Path] = None
    try:
        g_client = gemini_factory(
            api_key=jobs.settings.resolve_provider_key("gemini"),
            base_url=jobs.settings.resolve_provider_base_url("gemini") or None,
        )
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

        job = jobs.store.record_job_submitted(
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
        proj_after = jobs.store.register_asset(
            project_id,
            target_slot,
            tmp_raw,
            source_meta={
                "provider": "gemini",
                "model": model or "gemini-2.5-flash-image",
                "mode": mode,
                "job_id": job["job_id"],
            },
            expected_revision=proj["revision"] + 1,
        )
        rel_saved = (proj_after.get("assets") or {}).get(target_slot, {}).get("path", "")
        updated_job = jobs.store.update_job(
            project_id,
            job["job_id"],
            status="success",
            output={"_downloaded_slots": {target_slot: rel_saved}, "text": resp_text},
            expected_revision=proj_after["revision"],
        )
        latest_proj = jobs.store.get_project(project_id)
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc
    finally:
        if tmp_raw is not None and tmp_raw.exists():
            tmp_raw.unlink(missing_ok=True)

    return ProjectResult(latest_proj, {
        "dry_run": False,
        "confirmed": True,
        "completed": True,
        "status": "success",
        "job": updated_job,
        "downloaded_slots": {target_slot: rel_saved},
        "revision": latest_proj["revision"],
    })


def _generate_openai_image(
    jobs: ProviderJobs, openai_factory, openai_image_submit_lock,
    proj: Dict[str, Any], pdir: Path, mode: str, model: str, target_slot: str,
    source_slots: List[str], source_paths: List[Path], prompt: str, size: str,
) -> ProjectResult:
    project_id = proj["id"]
    revision = proj["revision"]
    client_request_id = uuid.uuid4().hex
    saved_image = None
    try:
        client = openai_factory(
            api_key=jobs.settings.resolve_provider_key("openai"),
            base_url=jobs.settings.resolve_provider_base_url("openai"),
        )
        request = client.build_request(
            prompt, model, size, source_paths if mode == "image_to_image" else [], client_request_id,
        )
        with openai_image_submit_lock:
            job = jobs.store.record_job_submitted(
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
                jobs.store.update_job(
                    project_id, job["job_id"], status, error=message, expected_revision=revision,
                    provider_task_id=exc.headers.get("x-request-id", "") if isinstance(exc, urllib.error.HTTPError) and exc.headers else None,
                )
                raise ImageProviderError(message, job["job_id"], client_request_id, revision + 1) from exc

        saved_image = f"work/{job['job_id']}.png"
        image_path = pdir / saved_image
        image_path.parent.mkdir(parents=True, exist_ok=True)
        image_path.write_bytes(image)
        jobs.store.update_job(
            project_id, job["job_id"], "downloaded", output={"pending_asset": saved_image},
            expected_revision=revision, provider_task_id=provider_request_id,
        )
        revision += 1
        updated = jobs.store.register_asset(
            project_id, target_slot, image_path,
            source_meta={"provider": "openai", "model": model, "mode": mode, "job_id": job["job_id"]},
            expected_revision=revision,
        )
        assets = updated["assets"]
        downloaded = {target_slot: assets[target_slot]["path"]}
        job = jobs.store.update_job(
            project_id, job["job_id"], "success", output={"_downloaded_slots": downloaded},
            expected_revision=updated["revision"],
        )
        image_path.unlink(missing_ok=True)
    except RevisionConflictError as exc:
        message = str(exc) + (f"。生成图已保存到 {saved_image}，可从网页上传登记。" if saved_image else "")
        raise RevisionConflictError(message) from exc
    except (OSError, ValueError) as exc:
        raise InvalidInput(str(exc), revision=revision) from exc

    return ProjectResult(updated, {
        "confirmed": True, "completed": True, "status": "success", "job": job,
        "downloaded_slots": downloaded, "revision": updated["revision"] + 1,
    })
