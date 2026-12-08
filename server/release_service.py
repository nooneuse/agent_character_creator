# SPDX-License-Identifier: Apache-2.0
"""Shared Stage 7 VRM 1.0 release export orchestration for Local Core CLI and Web Studio."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.project_store import ProjectStore, RevisionConflictError
from server.settings_store import SettingsStore


REPO_ROOT = Path(__file__).resolve().parent.parent
EXPORT_SCRIPT = REPO_ROOT / "blender" / "export_release.py"

VALID_AVATAR_PERMS = {"onlyAuthor", "onlySeparatelyLicensedPerson", "everyone"}
VALID_COMMERCIAL_USAGES = {"personalNonProfit", "personalProfit", "corporation"}
VALID_CREDIT_NOTATIONS = {"required", "unnecessary"}
VALID_MODIFICATIONS = {"prohibited", "allowModification", "allowModificationRedistribution"}


def find_blender_bin(explicit: Optional[str] = None) -> str:
    """Locate Blender executable from explicit arg, BLENDER env, local settings, macOS app, or PATH."""
    cfg_blender = SettingsStore().load().get("blender_bin", "")
    candidates = [
        explicit,
        os.environ.get("BLENDER"),
        cfg_blender,
        "/Applications/Blender.app/Contents/MacOS/Blender",
        shutil.which("blender"),
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            return str(cand)
    raise FileNotFoundError("Blender executable not found; pass --blender or set BLENDER env var")


def _parse_str_list(raw_val: Any) -> List[str]:
    if isinstance(raw_val, str):
        return [a.strip() for a in raw_val.split(",") if a.strip()]
    if isinstance(raw_val, list):
        return [str(a).strip() for a in raw_val if str(a).strip()]
    return []


def validate_release_meta(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Validate user-supplied VRM 1.0 release metadata without inventing author/license info."""
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("模型名称（name）不能为空")

    authors = _parse_str_list(raw.get("authors"))
    if not authors:
        raise ValueError("作者名（authors）不能为空，请显式填写创作者署名")
    references = _parse_str_list(raw.get("references"))

    avatar_perm = str(raw.get("avatar_permission") or "onlyAuthor")
    if avatar_perm not in VALID_AVATAR_PERMS:
        raise ValueError(f"Unsupported avatar_permission: {avatar_perm!r}")

    commercial = str(raw.get("commercial_usage") or "personalNonProfit")
    if commercial not in VALID_COMMERCIAL_USAGES:
        raise ValueError(f"Unsupported commercial_usage: {commercial!r}")

    credit = str(raw.get("credit_notation") or "required")
    if credit not in VALID_CREDIT_NOTATIONS:
        raise ValueError(f"Unsupported credit_notation: {credit!r}")

    mod = str(raw.get("modification") or "prohibited")
    if mod not in VALID_MODIFICATIONS:
        raise ValueError(f"Unsupported modification: {mod!r}")

    return {
        "name": name,
        "version": str(raw.get("version") or "1.0.0").strip() or "1.0.0",
        "authors": authors,
        "references": references,
        "copyright_information": str(raw.get("copyright_information") or "").strip(),
        "contact_information": str(raw.get("contact_information") or "").strip(),
        "third_party_licenses": str(raw.get("third_party_licenses") or "").strip(),
        "other_license_url": str(raw.get("other_license_url") or "").strip(),
        "avatar_permission": avatar_perm,
        "commercial_usage": commercial,
        "credit_notation": credit,
        "allow_redistribution": bool(raw.get("allow_redistribution", False)),
        "modification": mod,
        "allow_excessively_violent_usage": bool(raw.get("allow_excessively_violent_usage", False)),
        "allow_excessively_sexual_usage": bool(raw.get("allow_excessively_sexual_usage", False)),
        "allow_political_or_religious_usage": bool(raw.get("allow_political_or_religious_usage", False)),
        "allow_antisocial_or_hate_usage": bool(raw.get("allow_antisocial_or_hate_usage", False)),
    }


def run_release_export(
    store: ProjectStore,
    project_id: str,
    raw_meta: Dict[str, Any],
    *,
    expected_revision: Optional[int] = None,
    blender_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """Run Blender Stage 7 exporter and register avatar.vrm, avatar.blend, thumbnail, and bundle.zip."""
    proj = store.get_project(project_id)
    if expected_revision is not None and int(expected_revision) != int(proj["revision"]):
        raise RevisionConflictError(
            f"Revision conflict: expected {expected_revision}, current is {proj['revision']}"
        )

    meta = validate_release_meta(raw_meta)
    pdir = store.project_dir(project_id)
    src_blend = pdir / "work" / "character_vrm_ready.blend"
    if not src_blend.is_file():
        raise FileNotFoundError(
            f"Source rigged Blend not found: {src_blend}. Run Stages 5–6 before release export."
        )

    blender = find_blender_bin(blender_bin)
    meta_path = pdir / "work" / "release_meta.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    exports_dir = pdir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    out_vrm = exports_dir / "avatar.vrm"
    out_blend = exports_dir / "avatar.blend"
    out_thumb = exports_dir / "thumbnail.png"
    out_check = exports_dir / "release_check.json"
    out_manifest = exports_dir / "release_manifest.json"
    out_zip = exports_dir / "bundle.zip"

    cmd = [
        blender,
        "--background",
        "--python",
        str(EXPORT_SCRIPT),
        "--",
        "--blend",
        str(src_blend),
        "--meta-json",
        str(meta_path),
        "--out-vrm",
        str(out_vrm),
        "--out-blend",
        str(out_blend),
        "--out-thumbnail",
        str(out_thumb),
        "--out-check-json",
        str(out_check),
        "--out-manifest-json",
        str(out_manifest),
        "--out-bundle-zip",
        str(out_zip),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout)[-1400:]
        raise RuntimeError(f"Blender export_release failed (exit {proc.returncode}): {detail}")

    check_data = json.loads(out_check.read_text(encoding="utf-8"))
    manifest_data = json.loads(out_manifest.read_text(encoding="utf-8"))

    # Re-check revision right before registering to guard against concurrent writes while Blender ran
    cur_proj = store.get_project(project_id)
    cur_rev = int(cur_proj["revision"])
    if expected_revision is not None and int(expected_revision) != cur_rev:
        raise RevisionConflictError(
            f"Revision conflict after Blender export: expected {expected_revision}, current is {cur_rev}"
        )

    slot_items = [
        ("export_avatar_vrm", out_vrm, {"stage": "release", "version": meta["version"], "name": meta["name"]}),
        ("export_avatar_blend", out_blend, {"stage": "release", "version": meta["version"], "name": meta["name"]}),
        ("export_thumbnail", out_thumb, {"stage": "release", "size": "512x512"}),
        ("export_release_bundle", out_zip, {"stage": "release", "version": meta["version"], "name": meta["name"]}),
    ]
    for slot, fpath, smeta in slot_items:
        updated = store.register_asset(
            project_id,
            slot,
            fpath,
            source_meta=smeta,
            expected_revision=cur_rev,
        )
        cur_rev = int(updated["revision"])

    return {
        "ok": True,
        "project_id": project_id,
        "revision": cur_rev,
        "release_meta": meta,
        "release_check": check_data,
        "release_manifest": manifest_data,
    }
