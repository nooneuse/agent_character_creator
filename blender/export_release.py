# SPDX-License-Identifier: GPL-3.0-or-later
"""Formal Stage 7 VRM 1.0 release exporter: write user metadata & thumbnail, pack assets, export same-version avatar.vrm + avatar.blend + bundle.zip."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
from pathlib import Path
import zipfile
from datetime import datetime, timezone
from mathutils import Vector
import sys

import bpy

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.expressions_vrm import (  # noqa: E402
    EXPRESSION_PRESETS, audit_vrm_gltf_uv_normals, sanitize_vrm_materials_and_uvs,
)
from blender.vrm_gaze import bind_count, inspect_gaze  # noqa: E402


from blender.release_textures import optimize, encode  # noqa: E402


VALID_AVATAR_PERMS = {"onlyAuthor", "onlySeparatelyLicensedPerson", "everyone"}
VALID_COMMERCIAL_USAGES = {"personalNonProfit", "personalProfit", "corporation"}
VALID_CREDIT_NOTATIONS = {"required", "unnecessary"}
VALID_MODIFICATIONS = {"prohibited", "allowModification", "allowModificationRedistribution"}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser(description="Export formal same-version VRM 1.0, Blend, Thumbnail, and release bundle.zip")
    p.add_argument("--blend", required=True, help="Source character_vrm_ready.blend")
    p.add_argument("--meta-json", required=True, help="User-confirmed VRM 1.0 metadata JSON file")
    p.add_argument("--out-vrm", required=True, help="Output exports/avatar.vrm")
    p.add_argument("--out-blend", required=True, help="Output exports/avatar.blend")
    p.add_argument("--out-thumbnail", required=True, help="Output 512x512 exports/thumbnail.png")
    p.add_argument("--out-check-json", required=True, help="Output exports/release_check.json")
    p.add_argument("--out-manifest-json", default="", help="Output exports/release_manifest.json")
    p.add_argument("--out-bundle-zip", required=True, help="Output exports/bundle.zip")
    return p.parse_args(argv)


def _sha256_file(path: str) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _parse_str_list(raw_val: object) -> list[str]:
    if isinstance(raw_val, str):
        return [a.strip() for a in raw_val.split(",") if a.strip()]
    if isinstance(raw_val, list):
        return [str(a).strip() for a in raw_val if str(a).strip()]
    return []


def _validate_meta(raw: dict) -> dict:
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("Missing required VRM metadata field: 'name'")

    authors = _parse_str_list(raw.get("authors"))
    if not authors:
        raise ValueError("Missing required VRM metadata field: 'authors' (must be non-empty)")
    references = _parse_str_list(raw.get("references"))

    avatar_perm = str(raw.get("avatar_permission") or "onlyAuthor")
    if avatar_perm not in VALID_AVATAR_PERMS:
        raise ValueError(f"Invalid avatar_permission: {avatar_perm!r}")

    commercial = str(raw.get("commercial_usage") or "personalNonProfit")
    if commercial not in VALID_COMMERCIAL_USAGES:
        raise ValueError(f"Invalid commercial_usage: {commercial!r}")

    credit = str(raw.get("credit_notation") or "required")
    if credit not in VALID_CREDIT_NOTATIONS:
        raise ValueError(f"Invalid credit_notation: {credit!r}")

    mod = str(raw.get("modification") or "prohibited")
    if mod not in VALID_MODIFICATIONS:
        raise ValueError(f"Invalid modification: {mod!r}")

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


def _set_all_shape_keys(weights: dict[str, float]) -> None:
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.data.shape_keys is None:
            continue
        for kb in obj.data.shape_keys.key_blocks:
            if kb.name == "Basis":
                continue
            kb.value = float(weights.get(kb.name, 0.0))


def _render_thumbnail(arm: bpy.types.Object, out_png: str) -> None:
    """Render a clean 512x512 square bust portrait with a gentle smile, then reset all expressions."""
    scene = bpy.context.scene
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)

    # Locate head bone center & upper body span
    bpy.context.view_layer.update()
    head_bone = arm.pose.bones.get("head")
    head_pos = (arm.matrix_world @ head_bone.head) if head_bone else Vector((0.0, 0.0, 1.32))
    focus = Vector((0.0, head_pos.y - 0.02, head_pos.z + 0.05))

    orig_engine = scene.render.engine
    orig_rx = scene.render.resolution_x
    orig_ry = scene.render.resolution_y
    orig_pct = scene.render.resolution_percentage
    orig_cam = scene.camera
    orig_bg_col = None
    orig_bg_str = None

    if scene.world is None:
        scene.world = bpy.data.worlds.new("_ReleaseWorld")
    scene.world.use_nodes = True
    bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        orig_bg_col = tuple(bg.inputs["Color"].default_value[:])
        orig_bg_str = float(bg.inputs["Strength"].default_value)
        bg.inputs["Color"].default_value = (0.93, 0.94, 0.98, 1.0)
        bg.inputs["Strength"].default_value = 1.0

    cam_data = bpy.data.cameras.new("_ThumbCam")
    cam_data.type = "PERSP"
    cam_data.lens = 58.0
    cam = bpy.data.objects.new("_ThumbCam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = Vector((0.0, focus.y - 0.72, focus.z + 0.02))
    cam.rotation_euler = (focus - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam

    key_data = bpy.data.lights.new("_ThumbKey", type="SUN")
    key_data.energy = 1.35
    key_light = bpy.data.objects.new("_ThumbKey", key_data)
    scene.collection.objects.link(key_light)
    key_light.rotation_euler = (Vector((0.25, 0.85, -0.45))).to_track_quat("-Z", "Y").to_euler()

    try:
        # Subtle warm smile for portrait thumbnail only
        _set_all_shape_keys({"happy": 0.30})
        bpy.context.view_layer.update()

        scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_x = 512
        scene.render.resolution_y = 512
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.filepath = out_png
        bpy.ops.render.render(write_still=True)
    finally:
        # Strictly restore neutral Shape Keys & scene settings before saving Blend/VRM
        _set_all_shape_keys({})
        bpy.context.view_layer.update()
        scene.camera = orig_cam
        scene.render.engine = orig_engine
        scene.render.resolution_x = orig_rx
        scene.render.resolution_y = orig_ry
        scene.render.resolution_percentage = orig_pct
        if bg and orig_bg_col is not None:
            bg.inputs["Color"].default_value = orig_bg_col
            bg.inputs["Strength"].default_value = orig_bg_str
        bpy.data.objects.remove(cam, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        bpy.data.objects.remove(key_light, do_unlink=True)
        bpy.data.lights.remove(key_data)


def _apply_vrm1_meta(arm: bpy.types.Object, meta: dict, thumb_path: str) -> None:
    vrm_meta = arm.data.vrm_addon_extension.vrm1.meta
    vrm_meta.vrm_name = meta["name"]
    vrm_meta.version = meta["version"]
    vrm_meta.authors.clear()
    for author in meta["authors"]:
        vrm_meta.authors.add().value = author
    vrm_meta.references.clear()
    for ref in meta.get("references", []):
        vrm_meta.references.add().value = ref
    vrm_meta.copyright_information = meta["copyright_information"]
    vrm_meta.contact_information = meta["contact_information"]
    vrm_meta.third_party_licenses = meta["third_party_licenses"]
    vrm_meta.other_license_url = meta["other_license_url"]

    vrm_meta.avatar_permission = meta["avatar_permission"]
    vrm_meta.commercial_usage = meta["commercial_usage"]
    vrm_meta.credit_notation = meta["credit_notation"]
    vrm_meta.allow_redistribution = meta["allow_redistribution"]
    vrm_meta.modification = meta["modification"]
    vrm_meta.allow_excessively_violent_usage = meta["allow_excessively_violent_usage"]
    vrm_meta.allow_excessively_sexual_usage = meta["allow_excessively_sexual_usage"]
    vrm_meta.allow_political_or_religious_usage = meta["allow_political_or_religious_usage"]
    vrm_meta.allow_antisocial_or_hate_usage = meta["allow_antisocial_or_hate_usage"]

    if thumb_path and os.path.isfile(thumb_path):
        img = bpy.data.images.load(os.path.abspath(thumb_path), check_existing=True)
        img.colorspace_settings.name = "sRGB"
        img.pack()
        vrm_meta.thumbnail_image = img


def _inspect_release_vrm(vrm_path: str) -> dict:
    with open(vrm_path, "rb") as f:
        data = f.read()
    magic, gltf_version, total_len = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise RuntimeError(f"Not a valid GLB/VRM binary: magic=0x{magic:08x}")
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:
        raise RuntimeError(f"Chunk 0 is not JSON: 0x{chunk_type:08x}")
    gltf = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))

    exts = gltf.get("extensions", {})
    vrm_ext = exts.get("VRMC_vrm", {})
    sb_ext = exts.get("VRMC_springBone", {})
    meta = vrm_ext.get("meta", {})
    expr_preset = vrm_ext.get("expressions", {}).get("preset", {})
    bound_exprs = sorted(
        k for k, v in expr_preset.items() if bind_count(gltf, v)
    )
    mtoon_count = sum(
        1 for m in gltf.get("materials", [])
        if "VRMC_materials_mtoon" in m.get("extensions", {})
    )
    uv_normal_mismatch, missing_uv = audit_vrm_gltf_uv_normals(gltf)

    triangles = 0
    for node in gltf.get("nodes", []):
        if "mesh" not in node:
            continue
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            if primitive.get("mode", 4) != 4:
                raise RuntimeError("Unexpected non-triangle primitive in release")
            index = primitive.get("indices", primitive["attributes"]["POSITION"])
            triangles += gltf["accessors"][index]["count"] // 3
    return {
        "triangles": triangles,
        "vrm_path": vrm_path,
        "vrm_spec_version": vrm_ext.get("specVersion"),
        "spring_spec_version": sb_ext.get("specVersion"),
        "extensions_used": gltf.get("extensionsUsed", []),
        "meta": meta,
        "thumbnail_embedded": meta.get("thumbnailImage") is not None,
        "humanoid_bone_count": len(vrm_ext.get("humanoid", {}).get("humanBones", {})),
        "expression_preset_count": len(expr_preset),
        "bound_expression_count": len(bound_exprs),
        "bound_expressions": bound_exprs,
        "base_expression_count": sum(key in bound_exprs for key, _, _ in EXPRESSION_PRESETS),
        "gaze": inspect_gaze(gltf),
        "mesh_count": len(gltf.get("meshes", [])),
        "material_count": len(gltf.get("materials", [])),
        "mtoon_material_count": mtoon_count,
        "uv_normal_mismatch_count": uv_normal_mismatch,
        "missing_uv_primitive_count": missing_uv,
        "spring_count": len(sb_ext.get("springs", [])),
        "collider_count": len(sb_ext.get("colliders", [])),
        "total_length": total_len,
    }


def _write_bundle(
    out_zip: str,
    out_vrm: str,
    out_blend: str,
    out_thumb: str,
    out_check: str,
    out_manifest: str,
    meta: dict,
    check_data: dict,
) -> dict:
    vrm_sha, vrm_bytes = _sha256_file(out_vrm)
    blend_sha, blend_bytes = _sha256_file(out_blend)
    thumb_sha, thumb_bytes = _sha256_file(out_thumb)

    manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "release_meta": meta,
        "geometry": check_data["geometry"],
        "texture_compression": check_data["texture_compression"],
        "verification": {
            "triangles": check_data["triangles"],
            "vrm_spec_version": check_data["vrm_spec_version"],
            "humanoid_bone_count": check_data["humanoid_bone_count"],
            "bound_expression_count": check_data["bound_expression_count"],
            "spring_count": check_data["spring_count"],
            "collider_count": check_data["collider_count"],
            "mtoon_material_count": check_data["mtoon_material_count"],
            "uv_normal_mismatch_count": check_data.get("uv_normal_mismatch_count", 0),
            "missing_uv_primitive_count": check_data.get("missing_uv_primitive_count", 0),
            "thumbnail_embedded": check_data["thumbnail_embedded"],
        },
        "artifacts": {
            "avatar.vrm": {"sha256": vrm_sha, "bytes": vrm_bytes},
            "avatar.blend": {"sha256": blend_sha, "bytes": blend_bytes},
            "thumbnail.png": {"sha256": thumb_sha, "bytes": thumb_bytes},
        },
    }
    if out_manifest:
        os.makedirs(os.path.dirname(os.path.abspath(out_manifest)), exist_ok=True)
        with open(out_manifest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

    readme_text = "\n".join([
        f"Character Release Bundle: {meta['name']} (v{meta['version']})",
        f"Generated At: {manifest['generated_at']}",
        f"Authors: {', '.join(meta['authors'])}",
        f"References: {', '.join(meta.get('references') or []) or '(none)'}",
        f"Copyright: {meta['copyright_information'] or '(none)'}",
        f"Contact: {meta['contact_information'] or '(none)'}",
        "",
        "VRM 1.0 License Terms:",
        f"  avatarPermission: {meta['avatar_permission']}",
        f"  commercialUsage: {meta['commercial_usage']}",
        f"  creditNotation: {meta['credit_notation']}",
        f"  allowRedistribution: {meta['allow_redistribution']}",
        f"  modification: {meta['modification']}",
        f"  otherLicenseUrl: {meta['other_license_url'] or '(none)'}",
        f"  thirdPartyLicenses: {meta['third_party_licenses'] or '(none)'}",
        "",
        "Model Spec Summary:",
        f"  VRM Spec: {check_data['vrm_spec_version']} | SpringBone Spec: {check_data['spring_spec_version']}",
        f"  Humanoid Bones: {check_data['humanoid_bone_count']} | Bound Expressions: {check_data['bound_expression_count']}",
        f"  Spring Chains: {check_data['spring_count']} | Colliders: {check_data['collider_count']} | MToon Materials: {check_data['mtoon_material_count']}",
        "",
        f"VRM texture profile: {check_data['texture_compression']['options']['mode']}",
        "The editable Blender file keeps full resolution textures.",
        "Files & SHA-256 Checksums:",
        f"  avatar.vrm     ({vrm_bytes:,} bytes)  sha256={vrm_sha}",
        f"  avatar.blend   ({blend_bytes:,} bytes)  sha256={blend_sha}",
        f"  thumbnail.png  ({thumb_bytes:,} bytes)  sha256={thumb_sha}",
        "  release_check.json",
        "  release_manifest.json",
        "",
    ])

    os.makedirs(os.path.dirname(os.path.abspath(out_zip)), exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(out_vrm, arcname="avatar.vrm")
        zf.write(out_blend, arcname="avatar.blend")
        zf.write(out_thumb, arcname="thumbnail.png")
        zf.write(out_check, arcname="release_check.json")
        zf.writestr("release_manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        zf.writestr("README.txt", readme_text)

    zip_sha, zip_bytes = _sha256_file(out_zip)
    manifest["artifacts"]["bundle.zip"] = {"sha256": zip_sha, "bytes": zip_bytes}
    if out_manifest:
        with open(out_manifest, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
    return manifest


def main() -> None:
    args = _parse_args(sys.argv)
    with open(args.meta_json, "r", encoding="utf-8") as f:
        raw = json.load(f)
        meta = _validate_meta(raw)
        options = raw.get("texture_compression", {"mode": "original"})

    blend_in = os.path.abspath(args.blend)
    out_vrm = os.path.abspath(args.out_vrm)
    out_blend = os.path.abspath(args.out_blend)
    out_thumb = os.path.abspath(args.out_thumbnail)
    out_check = os.path.abspath(args.out_check_json)
    out_manifest = os.path.abspath(args.out_manifest_json) if args.out_manifest_json else ""
    out_zip = os.path.abspath(args.out_bundle_zip)

    bpy.ops.wm.open_mainfile(filepath=blend_in)
    arm = bpy.data.objects.get("AvatarArmature")
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError("AvatarArmature not found")

    _render_thumbnail(arm, out_thumb)
    _apply_vrm1_meta(arm, meta, out_thumb)
    sanitize_vrm_materials_and_uvs()
    if "FINISHED" not in bpy.ops.file.pack_all():
        raise RuntimeError("Could not pack full-resolution Blender textures")

    os.makedirs(os.path.dirname(out_blend), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend)

    os.makedirs(os.path.dirname(out_vrm), exist_ok=True)
    res = bpy.ops.export_scene.vrm(
        filepath=out_vrm,
        export_invisibles=False,
        export_only_selections=False,
        armature_object_name=arm.name,
        ignore_warning=True,
    )
    print(f"export_scene.vrm result: {res}")

    if "FINISHED" not in res:
        raise RuntimeError("VRM export cancelled")
    report = optimize(Path(out_vrm), Path(out_vrm), options, encode)
    check_data = _inspect_release_vrm(out_vrm)
    check_data["vrm_path"] = "exports/avatar.vrm"
    check_data["texture_compression"] = report
    check_data["geometry"] = raw.get("release_source", {"kind": "master"})
    if check_data["geometry"].get("actual", check_data["triangles"]) != check_data["triangles"]:
        raise RuntimeError("Exported triangle count differs from the selected trial")
    os.makedirs(os.path.dirname(out_check), exist_ok=True)
    with open(out_check, "w", encoding="utf-8") as f:
        json.dump(check_data, f, indent=2, ensure_ascii=False)

    manifest = _write_bundle(
        out_zip=out_zip,
        out_vrm=out_vrm,
        out_blend=out_blend,
        out_thumb=out_thumb,
        out_check=out_check,
        out_manifest=out_manifest,
        meta=meta,
        check_data=check_data,
    )
    print(
        f"DONE RELEASE name={meta['name']!r} version={meta['version']!r} "
        f"bones={check_data['humanoid_bone_count']} exprs={check_data['bound_expression_count']} "
        f"springs={check_data['spring_count']} colliders={check_data['collider_count']} "
        f"mtoon={check_data['mtoon_material_count']} thumb={check_data['thumbnail_embedded']} "
        f"bundle_bytes={manifest['artifacts']['bundle.zip']['bytes']}"
    )


if __name__ == "__main__":
    main()
