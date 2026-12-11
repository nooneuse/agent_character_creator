# SPDX-License-Identifier: Apache-2.0
"""Manual candidate import, selection and removal."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.project_store import ProjectStore
from server.services import (
    SAFE_SLOT_RE, InvalidInput, ProjectResult, checked_project, decode_base64_bytes,
    project_write, register_upload,
)


def next_candidate_indices(pdir: Path, assets: Dict[str, Any], role: str) -> int:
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


def next_candidate_slot(pdir: Path, assets: Dict[str, Any], role: str) -> str:
    return f"candidate_{role}_{next_candidate_indices(pdir, assets, role) + 1:02d}"


def select_candidates(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    selections = body.get("selections")
    if not isinstance(selections, dict) or not selections:
        raise InvalidInput("selections must be a non-empty object")

    # Auto-register candidate model file on disk if user created it manually in candidates/
    pdir = store.project_dir(project_id)
    assets = proj.get("assets") or {}
    for role, slot in list(selections.items()):
        if slot not in assets:
            for ext in (".fbx", ".glb", ".gltf", ".obj"):
                cand_fp = pdir / "candidates" / f"{slot}{ext}"
                if cand_fp.is_file():
                    proj = store.register_asset(
                        project_id,
                        slot,
                        cand_fp,
                        source_meta={"role": role, "discovered_in": "candidates"},
                        expected_revision=expected_rev,
                    )
                    expected_rev = proj["revision"]
                    assets = proj.get("assets") or {}
                    break

    with project_write():
        updated = store.select_candidates(
            project_id,
            {str(k): str(v) for k, v in selections.items()},
            expected_revision=expected_rev,
        )

    new_selected = updated.get("selected") or {}
    return ProjectResult(updated, {
        "revision": updated["revision"],
        "selected": new_selected,
    })


def batch_upload_candidates(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    role = str(body.get("role") or "head").strip().lower()
    if role not in ("head", "body"):
        raise InvalidInput("role 必须为 head 或 body")
    raw_files = body.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise InvalidInput("files 必须为非空数组")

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
            raw_bytes = decode_base64_bytes(str(entry.get("content_base64") or ""))
        except Exception as exc:
            raise InvalidInput(f"{fname}: {exc}") from exc
        if ext in model_exts:
            model_items.append((fname, Path(fname).stem.lower(), raw_bytes))
        elif ext in image_exts:
            image_items.append((fname, Path(fname).stem.lower(), raw_bytes))
        else:
            raise InvalidInput(f"不支持的文件格式: {fname}")

    if not model_items:
        raise InvalidInput("请至少选择 1 个 3D 模型文件 (.fbx/.glb/.gltf/.obj)")

    pdir = store.project_dir(project_id)
    cand_dir = pdir / "candidates"
    cand_dir.mkdir(parents=True, exist_ok=True)
    max_idx = next_candidate_indices(pdir, proj.get("assets") or {}, role)
    prefix = f"candidate_{role}_"

    img_by_stem: Dict[str, Tuple[str, bytes]] = {
        stem: (fname, raw) for fname, stem, raw in image_items
    }

    imported: List[Dict[str, Any]] = []
    cur_proj = proj
    cur_rev = expected_rev
    for m_idx, (fname, m_stem, m_bytes) in enumerate(model_items):
        next_num = max_idx + m_idx + 1
        slot = f"{prefix}{next_num:02d}"
        ext = Path(fname).suffix.lower()
        cur_proj = register_upload(
            store, project_id, slot, m_bytes, ext,
            {"role": role, "uploaded_filename": fname, "via": "batch_upload"}, cur_rev,
        )
        cur_rev = cur_proj["revision"]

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

    return ProjectResult(cur_proj, {
        "revision": cur_proj["revision"],
        "imported": imported,
    })


def delete_candidate(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> ProjectResult:
    proj = checked_project(store, project_id, body)
    expected_rev = proj["revision"]

    slot = str(body.get("slot") or "").strip()
    if not slot or not SAFE_SLOT_RE.match(slot) or not slot.startswith("candidate"):
        raise InvalidInput(f"无效的候选槽位: {slot!r}")

    pdir = store.project_dir(project_id)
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

    with project_write():
        updated = store.remove_asset(project_id, slot, expected_revision=expected_rev)

    new_selected = updated.get("selected") or {}
    return ProjectResult(updated, {
        "revision": updated["revision"],
        "selected": new_selected,
    })
