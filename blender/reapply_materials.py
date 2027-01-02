# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructively hot-swap per-material-group styles (MToon <-> PBR) on assembled or VRM-ready .blend files."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import bpy

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.assemble import (  # noqa: E402
    SKIN_MATERIAL_GROUPS,
    _convert_to_mtoon1,
    _default_mat_group,
    _ensure_vrm_addon_enabled,
)
from blender.expressions_vrm import _inspect_vrm_binary, sanitize_vrm_materials_and_uvs  # noqa: E402

PROTECTED_MAT_PREFIXES: Tuple[str, ...] = (
    "closed_lash_mtoon",
    "eyelid_curtain_mtoon",
    "eyelid_crease_mtoon",
    "face_skin_lid_cleanup",
    "mouth_cavity_mtoon",
    "oral_palate_mtoon",
    "oral_rim_mtoon",
    "oral_wall_mtoon",
    "tongue_mtoon",
    "head_skull_back_cap_mat",
    "body_midriff_skin_mat",
)

PROTECTED_OBJ_PREFIXES: Tuple[str, ...] = (
    "EyelidCurtain_",
    "EyelidCrease_",
    "head_skull_back_cap",
    "body_midriff_skin",
)


def _is_protected_obj(obj: bpy.types.Object) -> bool:
    name = obj.name
    orig = str(obj.get("acc_orig_name") or "")
    return any(name.startswith(p) or orig.startswith(p) for p in PROTECTED_OBJ_PREFIXES)


def _is_protected_mat(mat: Optional[bpy.types.Material]) -> bool:
    if mat is None:
        return True
    return any(mat.name.startswith(p) for p in PROTECTED_MAT_PREFIXES)


def _extract_images_from_material(mat: Optional[bpy.types.Material]) -> Dict[str, Optional[bpy.types.Image]]:
    """Inspect a Blender material (MToon1 or Principled BSDF) and extract base, MR, and normal images."""
    out: Dict[str, Optional[bpy.types.Image]] = {"base": None, "mr": None, "normal": None}
    if mat is None:
        return out

    ext = getattr(mat, "vrm_addon_extension", None)
    m1 = getattr(ext, "mtoon1", None)
    if m1:
        # A copied MToon material can retain the atlas in its extension after
        # the artist replaces the image node used by the VRM exporter.
        if m1.enabled and mat.node_tree:
            node = mat.node_tree.nodes.get("Mtoon1BaseColorTexture.Image")
            if node and node.type == "TEX_IMAGE" and node.image:
                out["base"] = node.image
        pbr_tex = getattr(m1.pbr_metallic_roughness.base_color_texture, "index", None)
        if out["base"] is None and pbr_tex and getattr(pbr_tex, "source", None):
            out["base"] = pbr_tex.source
        if out["base"] is None:
            shade_tex = getattr(m1.extensions.vrmc_materials_mtoon.shade_multiply_texture, "index", None)
            if shade_tex and getattr(shade_tex, "source", None):
                out["base"] = shade_tex.source

    nt = mat.node_tree
    if not nt:
        return out

    def _trace_tex_image(node: Optional[bpy.types.Node], depth: int = 0) -> Optional[bpy.types.Image]:
        if node is None or depth > 4:
            return None
        if node.type == "TEX_IMAGE" and node.image:
            return node.image
        for inp in node.inputs:
            if inp.is_linked:
                found = _trace_tex_image(inp.links[0].from_node, depth + 1)
                if found is not None:
                    return found
        return None

    # Studio's PBR shader is wired directly to the active material output.
    # Disabled MToon metadata can still reference the previous atlas.
    output = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    surface = output.inputs.get("Surface") if output else None
    bsdf = surface.links[0].from_node if surface and surface.is_linked else None
    if not bsdf or bsdf.type != "BSDF_PRINCIPLED":
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is not None:
        color = bsdf.inputs.get("Base Color")
        if color and color.is_linked and (out["base"] is None or not (m1 and m1.enabled)):
            out["base"] = _trace_tex_image(color.links[0].from_node) or out["base"]
        for sock_name in ("Roughness", "Metallic"):
            if out["mr"] is None and sock_name in bsdf.inputs and bsdf.inputs[sock_name].is_linked:
                out["mr"] = _trace_tex_image(bsdf.inputs[sock_name].links[0].from_node)
        if "Normal" in bsdf.inputs and bsdf.inputs["Normal"].is_linked:
            out["normal"] = _trace_tex_image(bsdf.inputs["Normal"].links[0].from_node)

    if out["base"] is None:
        for node in nt.nodes:
            if node.type == "TEX_IMAGE" and node.image:
                nm = node.image.name.lower()
                if "normal" not in nm and "metallic" not in nm and "roughness" not in nm:
                    out["base"] = node.image
                    break
    return out


def _find_latest_textured_glb(textures_dir: str, tex_grp: str) -> Optional[str]:
    if not textures_dir or not os.path.isdir(textures_dir):
        return None
    matches = sorted(glob.glob(os.path.join(textures_dir, f"texture_{tex_grp}_*.glb")))
    if not matches:
        matches = sorted(glob.glob(os.path.join(textures_dir, f"texture_{tex_grp}.glb")))
    return matches[-1] if matches else None


def _recover_pbr_maps(textures_dir: str, tex_grp: str, cache: Dict[str, Dict[str, Optional[bpy.types.Image]]]) -> Dict[str, Optional[bpy.types.Image]]:
    if tex_grp in cache:
        return cache[tex_grp]

    result: Dict[str, Optional[bpy.types.Image]] = {"base": None, "mr": None, "normal": None}
    glb_path = _find_latest_textured_glb(textures_dir, tex_grp)
    if not glb_path:
        cache[tex_grp] = result
        return result

    before_objs = set(bpy.data.objects.keys())
    before_mats = set(bpy.data.materials.keys())
    before_meshes = set(bpy.data.meshes.keys())
    before_imgs = set(bpy.data.images.keys())

    bpy.ops.import_scene.gltf(filepath=glb_path)

    imported_objs = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in before_objs]
    for obj in imported_objs:
        if obj.type != "MESH":
            continue
        for slot in obj.material_slots:
            extracted = _extract_images_from_material(slot.material)
            for k in ("base", "mr", "normal"):
                if result[k] is None and extracted[k] is not None:
                    result[k] = extracted[k]
        if result["base"] and result["mr"] and result["normal"]:
            break

    keep_imgs = set()
    for k, img in list(result.items()):
        if img is None:
            continue
        stable_name = f"acc_pbr_{k}_{tex_grp}"
        existing = bpy.data.images.get(stable_name)
        if existing is not None and existing != img:
            result[k] = existing
            keep_imgs.add(existing.name)
        else:
            img.name = stable_name
            try:
                if img.packed_file is None:
                    img.pack()
            except Exception:
                pass
            keep_imgs.add(img.name)

    for obj in imported_objs:
        if obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)
    for k in list(bpy.data.meshes.keys()):
        if k not in before_meshes:
            m = bpy.data.meshes.get(k)
            if m and m.users == 0:
                bpy.data.meshes.remove(m)
    for k in list(bpy.data.materials.keys()):
        if k not in before_mats:
            mat = bpy.data.materials.get(k)
            if mat and mat.users == 0:
                bpy.data.materials.remove(mat)
    for k in list(bpy.data.images.keys()):
        if k not in before_imgs and k not in keep_imgs:
            img = bpy.data.images.get(k)
            if img and img.users == 0:
                bpy.data.images.remove(img)

    cache[tex_grp] = result
    return result


def _build_clean_pbr_material(
    mat: bpy.types.Material,
    base_img: Optional[bpy.types.Image],
    mr_img: Optional[bpy.types.Image],
    normal_img: Optional[bpy.types.Image],
    roughness: float,
    metallic: float,
) -> None:
    ext = getattr(mat, "vrm_addon_extension", None)
    if ext and getattr(ext, "mtoon1", None):
        ext.mtoon1.enabled = False

    mat.use_nodes = True
    mat.use_backface_culling = False
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    rough = max(0.04, min(1.0, float(roughness)))
    metal = max(0.0, min(1.0, float(metallic)))

    if base_img is not None:
        base_img.colorspace_settings.name = "sRGB"
        tex_bc = nt.nodes.new("ShaderNodeTexImage")
        tex_bc.image = base_img
        nt.links.new(tex_bc.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (0.76, 0.78, 0.84, 1.0)

    if mr_img is not None:
        mr_img.colorspace_settings.name = "Non-Color"
        tex_mr = nt.nodes.new("ShaderNodeTexImage")
        tex_mr.image = mr_img
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tex_mr.outputs["Color"], sep.inputs["Color"])

        if "Roughness" in bsdf.inputs:
            mul = nt.nodes.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            mul.use_clamp = True
            mul.inputs[1].default_value = max(0.15, min(2.0, rough / 0.5))
            nt.links.new(sep.outputs["Green"], mul.inputs[0])
            nt.links.new(mul.outputs["Value"], bsdf.inputs["Roughness"])

        if "Metallic" in bsdf.inputs:
            if metal > 1e-4:
                mx = nt.nodes.new("ShaderNodeMath")
                mx.operation = "MAXIMUM"
                mx.use_clamp = True
                mx.inputs[1].default_value = metal
                nt.links.new(sep.outputs["Blue"], mx.inputs[0])
                nt.links.new(mx.outputs["Value"], bsdf.inputs["Metallic"])
            else:
                nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
    else:
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = rough
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = metal

    if normal_img is not None and "Normal" in bsdf.inputs:
        normal_img.colorspace_settings.name = "Non-Color"
        tex_n = nt.nodes.new("ShaderNodeTexImage")
        tex_n.image = normal_img
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(tex_n.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    mat["acc_material_mode"] = "pbr_gloss"
    mat["acc_material_roughness"] = rough
    mat["acc_material_metallic"] = metal


def _build_clean_mtoon_material(
    mat: bpy.types.Material,
    base_img: Optional[bpy.types.Image],
    is_skin: bool,
    gloss: bool,
) -> bool:
    ext = getattr(mat, "vrm_addon_extension", None)
    if ext and getattr(ext, "mtoon1", None):
        ext.mtoon1.enabled = False
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    if base_img is not None:
        base_img.colorspace_settings.name = "sRGB"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = base_img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (0.76, 0.78, 0.84, 1.0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return _convert_to_mtoon1(mat, is_head=is_skin, gloss=gloss)


def _sync_material_groups_from_json(groups_json: str) -> int:
    if not groups_json or not os.path.isfile(groups_json):
        return 0
    with open(groups_json, "r", encoding="utf-8") as f:
        doc = json.load(f) or {}
    mat_by_part: Dict[str, str] = {}
    for mg, gmeta in (doc.get("material_groups") or {}).items():
        if not isinstance(gmeta, dict):
            continue
        for p in gmeta.get("parts") or []:
            mat_by_part[str(p)] = str(mg)
    if not mat_by_part:
        return 0

    updated = 0
    for obj in bpy.data.objects:
        if obj.type != "MESH" or _is_protected_obj(obj):
            continue
        orig = str(obj.get("acc_orig_name") or "")
        src = str(obj.get("acc_source") or "")
        candidates = [obj.name]
        if orig:
            candidates.append(orig)
            if src and "__" not in orig:
                candidates.append(f"{src}__{orig}")
        for cand in candidates:
            if cand in mat_by_part:
                obj["acc_material_group"] = mat_by_part[cand]
                updated += 1
                break
    return updated


def _resolve_style_for_obj(
    obj: bpy.types.Object,
    tex_grp: str,
    mat_grp: str,
    styles_cfg: Dict[str, Any],
) -> Tuple[str, float, float]:
    style_groups = styles_cfg.get("groups") if isinstance(styles_cfg.get("groups"), dict) else {}
    part_overrides = styles_cfg.get("part_overrides") if isinstance(styles_cfg.get("part_overrides"), dict) else {}

    orig = str(obj.get("acc_orig_name") or obj.name)
    src = str(obj.get("acc_source") or tex_grp)
    prefixed = f"{src}__{orig}" if "__" not in orig else orig

    cfg = (
        part_overrides.get(obj.name)
        or part_overrides.get(prefixed)
        or part_overrides.get(orig)
        or style_groups.get(mat_grp)
        or style_groups.get(tex_grp)
        or {}
    )
    if not isinstance(cfg, dict):
        cfg = {}
    mode = str(cfg.get("mode") or "mtoon_matte")
    if mode not in ("mtoon_matte", "mtoon_gloss", "pbr_gloss"):
        mode = "mtoon_matte"
    rough = max(0.04, min(1.0, float(cfg.get("roughness", 0.30))))
    metal = max(0.0, min(1.0, float(cfg.get("metallic", 0.05))))
    return mode, rough, metal


def _expression_bindings():
    """Visit material bindings on both preset and custom VRM 1.0 expressions."""
    for arm in bpy.data.armatures:
        extension = getattr(arm, "vrm_addon_extension", None)
        if not extension or arm.library:
            continue
        expressions = extension.vrm1.expressions
        for expr in expressions.all_name_to_expression_dict().values():
            yield expr.material_color_binds, ("type", "target_value")
            yield expr.texture_transform_binds, ("scale", "offset")


def _retarget_bindings(bindings, replacements, active_mats):
    for collection, fields in bindings:
        # Appending can invalidate Blender RNA item references. Read by index
        # and snapshot values before expanding a binding for a split material.
        for i in range(len(collection)):
            bind = collection[i]
            source = bind.material
            targets = replacements.get(source)
            if not targets:
                continue
            values = {key: bind.type if key == "type" else tuple(getattr(bind, key)) for key in fields}
            if source not in active_mats:
                bind.material = targets[0]
                targets = targets[1:]
            for target in targets:
                extra = collection.add()
                extra.material = target
                for key, value in values.items():
                    setattr(extra, key, value)


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Hot-swap MToon/PBR materials by material_group without altering rig/expressions")
    parser.add_argument("--blend", required=True, help="Target .blend file (character.blend or character_vrm_ready.blend)")
    parser.add_argument("--out-blend", help="Write to a staging file instead of replacing the source")
    parser.add_argument("--material-styles-json", required=True, help="work/material_styles.json")
    parser.add_argument("--groups-json", default="", help="Optional parts/groups.json to sync material_groups")
    parser.add_argument("--textures-dir", default="", help="Optional textures/ directory to recover 4K PBR maps")
    parser.add_argument("--out-vrm", default="", help="Optional output VRM 1.0 path")
    parser.add_argument("--out-vrm-check-json", default="", help="Optional VRM check JSON path")
    args = parser.parse_args(argv)

    blend_path = os.path.abspath(args.blend)
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    vrm_addon_available = _ensure_vrm_addon_enabled()

    with open(os.path.abspath(args.material_styles_json), "r", encoding="utf-8") as f:
        styles_cfg = json.load(f) or {}

    synced_cnt = _sync_material_groups_from_json(os.path.abspath(args.groups_json)) if args.groups_json else 0

    pbr_cache: Dict[str, Dict[str, Optional[bpy.types.Image]]] = {}
    # Build replacements without touching any source. A later slot or a
    # protected object can still reference the original material by identity.
    styled_mats = {}
    assignments = []
    names = {}
    bindings = list(_expression_bindings())
    replacements = {bind.material: [] for group, _ in bindings for bind in group if bind.material}

    for obj in sorted([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: o.name):
        if _is_protected_obj(obj):
            continue
        tex_grp = str(obj.get("acc_texture_group") or "")
        if not tex_grp:
            for c in obj.users_collection:
                if c.name.startswith("Tex_"):
                    tex_grp = c.name[len("Tex_") :]
                    obj["acc_texture_group"] = tex_grp
                    break
        if not tex_grp:
            continue

        mat_grp = str(obj.get("acc_material_group") or _default_mat_group(tex_grp))
        obj["acc_material_group"] = mat_grp
        mode, rough, metal = _resolve_style_for_obj(obj, tex_grp, mat_grp, styles_cfg)
        texture_task = str(obj.get("acc_texture_batch") or tex_grp)
        is_skin = mat_grp in SKIN_MATERIAL_GROUPS

        for slot in obj.material_slots:
            src_mat = slot.material
            if _is_protected_mat(src_mat):
                continue

            imgs = _extract_images_from_material(src_mat)
            base_img = imgs["base"]
            mr_img = imgs["mr"]
            normal_img = imgs["normal"]

            if mode == "pbr_gloss" and (mr_img is None or normal_img is None or base_img is None) and args.textures_dir:
                recovered = _recover_pbr_maps(os.path.abspath(args.textures_dir), texture_task, pbr_cache)
                if base_img is None:
                    base_img = recovered.get("base")
                if mr_img is None:
                    mr_img = recovered.get("mr")
                if normal_img is None:
                    normal_img = recovered.get("normal")

            maps = (base_img, mr_img, normal_img) if mode == "pbr_gloss" else (base_img,)
            # Two identically textured materials can animate independently.
            bound = src_mat if src_mat in replacements else None
            sig = (texture_task, mat_grp, maps, mode, rough, metal, bound)
            target_mat = styled_mats.get(sig)
            if target_mat is None:
                mat_name = f"acc_mat_{tex_grp}__{mat_grp}"
                target_mat = bpy.data.materials.new(name=mat_name)
                names[target_mat] = mat_name
                if mode == "pbr_gloss":
                    _build_clean_pbr_material(target_mat, base_img, mr_img, normal_img, rough, metal)
                else:
                    _build_clean_mtoon_material(target_mat, base_img, is_skin=is_skin, gloss=(mode == "mtoon_gloss"))
                styled_mats[sig] = target_mat
                if bound:
                    replacements[bound].append(target_mat)
            assignments.append((obj, slot, target_mat))

    for obj, slot, target_mat in assignments:
        if obj.data.users > 1 and slot.link == "DATA":
            slot.link = "OBJECT"
        slot.material = target_mat

    # Purge unused orphan materials left from previous modes (preserving protected materials)
    active_mats = {s.material for o in bpy.data.objects if o.type == "MESH" for s in o.material_slots if s.material}
    _retarget_bindings(bindings, replacements, active_mats)
    for m in list(bpy.data.materials):
        if m not in active_mats and m.users == 0 and not _is_protected_mat(m):
            bpy.data.materials.remove(m)

    # Reclaim canonical names only after old, unused materials are gone.
    for material, name in names.items():
        if name not in bpy.data.materials:
            material.name = name

    sanitize_vrm_materials_and_uvs()
    bpy.ops.file.pack_all()
    if args.out_blend:
        # Studio moves this file back beside the source. Keep relative asset paths.
        blend_path = os.path.abspath(args.out_blend)
        bpy.ops.wm.save_as_mainfile(filepath=blend_path, copy=True, relative_remap=False)
    else:
        bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    print(
        f"Reapplied materials to {blend_path}: synced_groups={synced_cnt}, "
        f"styled_materials={len(styled_mats)}, slots_updated={len(assignments)}, vrm_addon={vrm_addon_available}"
    )

    if args.out_vrm:
        arm = bpy.data.objects.get("AvatarArmature") or next(
            (o for o in bpy.data.objects if o.type == "ARMATURE"), None
        )
        if arm is None:
            raise RuntimeError("No ARMATURE object found for VRM export")
        out_vrm = os.path.abspath(args.out_vrm)
        os.makedirs(os.path.dirname(out_vrm), exist_ok=True)
        res = bpy.ops.export_scene.vrm(
            filepath=out_vrm,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
            ignore_warning=True,
        )
        print(f"export_scene.vrm result: {res} -> {out_vrm}")

        if args.out_vrm_check_json:
            check_doc = _inspect_vrm_binary(out_vrm)
            check_path = os.path.abspath(args.out_vrm_check_json)
            os.makedirs(os.path.dirname(check_path), exist_ok=True)
            with open(check_path, "w", encoding="utf-8") as f:
                json.dump(check_doc, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"Wrote VRM check JSON -> {check_path}")


if __name__ == "__main__":
    main()
