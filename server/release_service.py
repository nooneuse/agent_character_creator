# SPDX-License-Identifier: Apache-2.0
"""Shared Stage 7 VRM 1.0 release export orchestration for Local Core CLI and Web Studio."""

from __future__ import annotations

import json
from contextlib import contextmanager
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.project_access import project_access
from server.project_store import ProjectStore, RevisionConflictError, _sha256_file
from server.services import InvalidInput, checked_project, read_project, publish_outputs, release_geometry
from server.release_textures import preview_key, validate_options
from server.services.avatar_reduction import BLEND, VRM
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


def _release_meta(raw: Dict[str, Any], *, draft: bool) -> Dict[str, Any]:
    name = str(raw.get("name") or "").strip()
    if not draft and not name:
        raise ValueError("模型名称（name）不能为空")
    authors = _parse_str_list(raw.get("authors"))
    if not draft and not authors:
        raise ValueError("作者名（authors）不能为空，请显式填写创作者署名")

    def enum_value(field: str, allowed: set[str], default: str) -> str:
        value = str(raw.get(field) or default)
        if draft:
            value = value.strip()
            return value if value in allowed else default
        if value not in allowed:
            raise ValueError(f"Unsupported {field}: {value!r}")
        return value

    return {
        **({"texture_compression": validate_options(raw["texture_compression"])}
           if "texture_compression" in raw else {}),
        "name": name,
        "version": str(raw.get("version") or "1.0.0").strip() or "1.0.0",
        "authors": authors,
        "references": _parse_str_list(raw.get("references")),
        "copyright_information": str(raw.get("copyright_information") or "").strip(),
        "contact_information": str(raw.get("contact_information") or "").strip(),
        "third_party_licenses": str(raw.get("third_party_licenses") or "").strip(),
        "other_license_url": str(raw.get("other_license_url") or "").strip(),
        "avatar_permission": enum_value("avatar_permission", VALID_AVATAR_PERMS, "onlyAuthor"),
        "commercial_usage": enum_value("commercial_usage", VALID_COMMERCIAL_USAGES, "personalNonProfit"),
        "credit_notation": enum_value("credit_notation", VALID_CREDIT_NOTATIONS, "required"),
        "allow_redistribution": bool(raw.get("allow_redistribution", False)),
        "modification": enum_value("modification", VALID_MODIFICATIONS, "prohibited"),
        "allow_excessively_violent_usage": bool(raw.get("allow_excessively_violent_usage", False)),
        "allow_excessively_sexual_usage": bool(raw.get("allow_excessively_sexual_usage", False)),
        "allow_political_or_religious_usage": bool(raw.get("allow_political_or_religious_usage", False)),
        "allow_antisocial_or_hate_usage": bool(raw.get("allow_antisocial_or_hate_usage", False)),
    }


def validate_release_meta(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Validate the metadata for a formal release."""
    return _release_meta(raw, draft=False)


def save_release_meta(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Save an incomplete Studio draft without writing the project manifest."""
    read_project(store, project_id)
    meta = _release_meta(body, draft=True)
    path = store.project_dir(project_id) / "work" / "release_meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        draft_path = Path(tmp) / path.name
        draft_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        draft_path.replace(path)
    return {"release_meta": meta}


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
    if "geometry" in raw_meta and type(expected_revision) is not int:
        raise InvalidInput("选择整身候选时请提供当前项目版本。")
    directory, source = release_geometry.resolve(pdir, proj, raw_meta)
    src_blend = directory / BLEND
    if not src_blend.is_file():
        raise FileNotFoundError(
            f"Source rigged Blend not found: {src_blend}. Run Stages 5–6 before release export."
        )

    if source["kind"] == "master":
        source.update(revision=proj["revision"], files={BLEND: _sha256_file(src_blend)})
    blender = find_blender_bin(blender_bin)
    with tempfile.TemporaryDirectory(dir=pdir) as tmp:
        staging = Path(tmp)
        meta_path = staging / "release_meta.json"
        meta_path.write_text(json.dumps(dict(meta, release_source=source), ensure_ascii=False), encoding="utf-8")
        exports = pdir / "exports"
        exports.mkdir(exist_ok=True)
        names = ("avatar.vrm", "avatar.blend", "thumbnail.png", "release_check.json",
                 "release_manifest.json", "bundle.zip")
        files = [staging / name for name in names]
        _export(blender, src_blend, meta_path, *files)
        check_data = json.loads(files[3].read_text(encoding="utf-8"))
        manifest_data = json.loads(files[4].read_text(encoding="utf-8"))
        for path in (files[0], files[1], files[2], files[5]):
            artifact = manifest_data["artifacts"][path.name]
            if artifact["bytes"] != path.stat().st_size or artifact["sha256"] != _sha256_file(path):
                raise RuntimeError(f"发布清单与 {path.name} 不匹配。")
        store._assert_revision(store.get_project(project_id), proj["revision"])
        release_geometry.verify_release(directory, source, meta.get("texture_compression", {"mode": "original"}),
                                        files, check_data, manifest_data)
        # Geometry is a single-release choice. Never persist it in the next draft.
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        info = {"stage": "release", "version": meta["version"], "name": meta["name"],
                "geometry": source, "triangles": check_data["triangles"]}
        registrations = [
            ("export_avatar_vrm", files[0], info),
            ("export_avatar_blend", files[1], info),
            ("export_thumbnail", files[2], {"stage": "release", "size": "512x512"}),
            ("export_release_bundle", files[5], info),
        ]
        outputs = {exports / path.name: path for path in files}
        outputs[pdir / "work/release_meta.json"] = meta_path
        # The outer impact transaction already holds the project lock.
        guard = release_geometry.unchanged(pdir, proj, raw_meta, source)
        updated = publish_outputs(store, proj, staging, outputs, registrations, guard)

    return {
        "ok": True,
        "project_id": project_id,
        "revision": updated["revision"],
        "release_meta": meta,
        "release_check": check_data,
        "release_manifest": manifest_data,
    }


def _export(blender, src_blend, meta_path, out_vrm, out_blend, out_thumb, out_check, out_manifest, out_zip):
    cmd = [
        blender,
        "--background",
        "--python-exit-code", "1",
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


@contextmanager
def _preview_access(store, project_id, body):
    # Inspection may wait for a concurrent trial, just like a normal file read.
    if type(body.get("expected_revision")) is not int:
        raise InvalidInput("请提供当前项目的 expected_revision。")
    try:
        with project_access(store, project_id, exclusive=body.get("action") != "inspect"):
            project = checked_project(store, project_id, body)
            root = store.project_dir(project_id)
            if root.is_symlink():
                raise InvalidInput("试压项目不能使用符号链接。")
            yield root, project
    except BlockingIOError as exc:
        raise InvalidInput("项目正在读写，请稍后再试。") from exc
    except (OSError, ValueError) as exc:
        raise InvalidInput(str(exc)) from exc


def preview_textures(store, project_id, body, blender_bin=None):
    """Isolate trials by geometry, HD preview and normalized texture settings. Re-read both hashes when opening a comparison."""
    from server.services.static_compare import pair_links

    with _preview_access(store, project_id, body) as (root, project):
        action = body.get("action")
        if action not in ("preview", "inspect"):
            raise ValueError("请选择试压或查看对照。")
        if (root / "work").is_symlink() or (root / "exports").is_symlink():
            raise ValueError("试压目录不能使用符号链接。")
        directory, geometry = release_geometry.resolve(root, project, body)
        source = directory / VRM
        if geometry["kind"] == "master" and not source.is_file():
            source = root / "exports/export_avatar_preview.vrm"
        if not source.is_file() or source.is_symlink():
            raise ValueError("请先在绑骨或表情阶段生成高清 VRM 预览。")
        original = _sha256_file(source)
        default = {"mode": body.get("profile")} if action == "inspect" else None
        options = validate_options(body.get("texture_compression", default))
        mode = options["mode"]
        params = {"profile": mode}
        if mode == "custom":
            params["regions"] = json.dumps(options["regions"], sort_keys=True, separators=(",", ":"))
        if "geometry" in body:
            params["geometry"] = body["geometry"]
        if mode == "original" or body.get("profile", mode) != mode:
            raise ValueError("请选择与试压设置相符的压缩模式。")
        key = preview_key(geometry, original, options)
        target = root / "work" / f"texture-preview-{mode}-{key}.vrm"
        if target.is_symlink():
            raise ValueError("试压文件不能使用符号链接。")
        result = {}
        if action == "preview":
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                candidate, report = Path(tmp) / "preview.vrm", Path(tmp) / "report.json"
                cmd = [find_blender_bin(blender_bin), "--background", "--factory-startup",
                       "--python-exit-code", "1", "--python", str(EXPORT_SCRIPT.with_name("release_textures.py")),
                       "--", str(source), str(candidate), json.dumps(options), str(report)]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if proc.returncode or not report.is_file() or not candidate.is_file():
                    raise RuntimeError("贴图试压失败，原件未改动。" + (proc.stderr or proc.stdout)[-800:])
                result["texture_compression"] = json.loads(report.read_text(encoding="utf-8"))
                store._assert_revision(store.get_project(project_id), project["revision"])
                if (_sha256_file(source) != original
                        or release_geometry.resolve(root, project, body)[1] != geometry):
                    raise ValueError("高清预览已变化，请重新试压。")
                candidate.replace(target)
        if not target.is_file():
            raise ValueError("找不到此模式的试压文件，请重新试压。")
        after = _sha256_file(target)
        pair = dict(label="贴图试压", changed=original != after,
                    before=dict(model=dict(path=source.relative_to(root).as_posix(), sha256=original)),
                    after=dict(model=dict(path=target.relative_to(root).as_posix(), sha256=after)))
        result["static_comparison"] = pair_links(project, "vrm", [pair], **params)
        return result
