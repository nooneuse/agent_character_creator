---
name: uv-texture-and-mtoon-assembly
description: Run Stage 4 Smart UV & 4K dual-view PBR retexturing per texture group using clean white-background 3D guides to avoid neighbor bleed, assemble un-normalized groups into Blender with VRM 1.0 MToon materials, provide the interactive 3D Proportion Studio, and fix waist/skull/hair-cavity mesh gaps before rigging.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 4: Part Smart UV, Zero-Bleed 4K Retexturing, MToon Assembly & Proportion Studio (`uv-texture-and-mtoon-assembly`)

Use this skill after Stage 3 (`projects/<id>/work/parts_classified.blend` and `parts/group_*.glb` are registered).

## 1. Zero-Bleed Part Reference Strategy (Critical Lesson)

Feeding full-head or full-body views directly into `POST /v3/models/texture` causes **cross-part color bleed** (e.g., hair bangs projecting onto a hairless face mesh like a "Doraemon helmet", or skirt/leg pixels bleeding onto back ribbons). Follow these iron laws:

1. **Export 100%-aligned pure-white unlit 3D projection guides** for `hair`, `upper_body`, `lower_body`, and `accessories` via:
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background \
     --python blender/render_preview.py -- guides \
     --model projects/<id>/parts/group_<group>.glb \
     --out-front projects/<id>/textures/guides/guide_<group>_front.png \
     --out-back  projects/<id>/textures/guides/guide_<group>_back.png \
     --front-axis +X --size 1024
   ```
   > **Blender 5.2 i18n gotcha**: Always locate the World Background shader node by `n.type == "BACKGROUND"`, never by `.get("Background")`, or localized Blender installs render dark grey instead of `#FFFFFF`.
2. **Generate clean neighbor-free reference pairs** (keep 100% original silhouette, scale, and spatial layout on `#FFFFFF` background):
   - **`head`**: Generate/provide a **100% hairless bald head** front reference (`texture_ref_head_bald`) so forehead/temples/cheeks stay spotless skin.
   - **`hair`**: Front + Back (`head_back` already has no face; `hair_front` replaces face/eyes/neck inside the bangs with pure `#FFFFFF` — note that large flat `#FFFFFF` face-cutout pixels will project onto hidden interior hair-shell parts behind the skull, which Stage 4 §6 cleanly darkens in Blender).
   - **`upper_body` & `lower_body`**: Redraw strictly inside the orthographic Front + Back silhouettes without adding head, tail, or outer ribbons.
   - **`accessories`**: Keep back bow + tail + trailing ribbons in their **exact 3D relative positions** on `#FFFFFF` (NEVER rearrange them into a flat catalog collage, because `models/texture` projects spatially by 3D group bounding box!).
3. **Zero-cost Alignment QA**: Before spending Tripo credits, compute foreground IoU (`> 0.85`), centroid shift (`< 2%`), and render a cyan guide-silhouette overlay (`qa_part_refs.py`).

## 2. Smart UV + Dual-View 4K Retexturing (`Tripo v3`)

For each of the 5 texture groups (`head`, `hair`, `upper_body`, `lower_body`, `accessories`), verify polygon count is `< 80,000` equiv tris, confirm with the user (`--confirmed`), and run:

1. **`POST /v3/mesh/uv`** (`model: "default"`, `bake: true`):
   - Upload `parts/group_<group>.glb` via `server.cli file-upload` and submit `job-submit --stage uv --confirmed`.
   - Download via `job-wait-download` into `uv_<group>_01` (`textures/uv_<group>_01.glb` + `uv_atlas.png`).
   - *Credit-saving rule*: If you later iterate on reference images for a group, **reuse the already-unwrapped `uv_<group>_01.glb` (or its `provider_task_id`)** and re-run ONLY `models/texture`.
2. **`POST /v3/models/texture`** (`model: "v3.5-20260815"`, `texture_quality: "detailed"`, `pbr: true`, `texture_alignment: "original_image"`):
   - Pass `uv`'s `provider_task_id` directly as `"input"` (no need to re-upload huge multi-MB UV GLBs!).
   - For `head`, pass single `"texture_prompt": {"image": "<HEAD_BALD_TOKEN>"}`.
   - For `hair`, `upper_body`, `lower_body`, and `accessories`, pass dual views:
     ```json
     "texture_prompt": {
       "images": [
         {"front": "<FRONT_TOKEN>"},
         {"back": "<BACK_TOKEN>"}
       ]
     }
     ```
   - Download immediately into `texture_<group>_01` (`texture_head_02` for re-runs) and verify 4-view neutral-lit QA renders (`blender/render_preview.py render`).

## 3. Blender Un-Normalization, MToon Assembly & Orientation (`blender/assemble.py`)

`models/texture` normalizes each group GLB to unit height `1.0` centered at `(0, 0, 0)`. Never inspect geometry transforms naively—always fit back to Stage 3 coordinates:

```bash
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender/assemble.py -- \
  --classified-blend projects/<id>/work/parts_classified.blend \
  --group-glb head=projects/<id>/textures/texture_head_02.glb \
  --group-glb hair=projects/<id>/textures/texture_hair_01.glb \
  --group-glb upper_body=projects/<id>/textures/texture_upper_body_01.glb \
  --group-glb lower_body=projects/<id>/textures/texture_lower_body_01.glb \
  --group-glb accessories=projects/<id>/textures/texture_accessories_01.glb \
  --exclude-submeshes <optional_stray_shards> \
  --out-blend projects/<id>/work/character.blend \
  --out-params-json projects/<id>/work/assembly_params.json \
  --qa-three-view-ref projects/<id>/images/concept_three_view.jpg \
  --qa-three-view-out <qa_dir>/assembled_vs_three_view.png
```

- Computes each group's full tight bbox **before** dropping `--exclude-submeshes` (e.g. `group_head_018`) so the fit never shifts.
- Propagates `acc_texture_group` and `acc_physics_group` (`fixed`, `swing_hair`, `swing_skirt`, `swing_tail`, `swing_ribbons`) to every fitted sub-mesh by nearest center + dimensions.
- Seats `Tex_head` + `Tex_hair` rigidly onto the upper-body neck socket, rotates `-90°` around `Z` into VRM 1.0 **`-Y`-facing** (`+X` left, `Z = 0` grounded), and converts all materials to VRM Add-on **`mtoon1`** (`outline_width_mode = "none"`, `double_sided = True`, softer matte anime shading on `Tex_head` skin/eyes so eye whites stay snow-white).

## 4. Interactive 3D Head-Body Proportion Studio (`server/web_server.py` + `blender/apply_proportion.py`)

Head-to-body ratio varies per character style (`~5.4` childlike vs `~6.0–7.0` teen/adult). Let the user tune proportions visually against `concept_three_view.jpg`:

1. Export immutable baseline (`work/character_assembly_base.blend`) + separated `preview_body.glb` / `preview_head.glb`:
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background \
     --python blender/apply_proportion.py -- export-preview \
     --character-blend projects/<id>/work/character.blend \
     --base-blend projects/<id>/work/character_assembly_base.blend \
     --out-body-glb projects/<id>/work/preview_body.glb \
     --out-head-glb projects/<id>/work/preview_head.glb \
     --out-state-json projects/<id>/work/proportion_state.json
   ```
2. Launch `python3 -m server.web_server --port 8788` and open `http://127.0.0.1:8788/?project=<id>`.
3. User adjusts Head Scale, Front/Back, Up/Down, Left/Right, and Pitch (with optional orthographic 3-view overlay) and clicks **Save** (`POST /api/projects/<id>/proportion`), which transforms `character_assembly_base.blend` into `work/character.blend` with `expected_revision` optimistic locking (zero cumulative floating-point drift, all MToon1 shaders preserved).

## 5. Pre-Rigging Gap, Skull & Hair-Cavity QA (`blender/patch_mesh_gaps.py`)

After assembly and before accepting a proportion change, use Studio's [局部视觉检查](../../../docs/assembly-inspection.md) or inspect a supplied `views.png` with its adjacent `settings.json`. Confirm the project revision, preview inputs, unsaved parameters and hidden parts. Compare upward eye closeups, hair silhouettes and both sides of the neck. Toggle gray shading and restore occluders before judging a gap. Describe what changes by angle and get the user's choice before editing. These checks use the Stage 4 preview and do not establish final VRM appearance or motion.

Before entering Stage 5 rigging, always inspect upward-angled chin/hair closeups and exposed midriff/cutouts:
- Run `blender/patch_mesh_gaps.py --blend <blend>` on both `character_assembly_base.blend` and `character.blend` (then refresh `export-preview` GLBs) whenever needed to:
  1. **Darken white inner-hair cavity pixels** (e.g., `group_hair_045`, `group_hair_059`) caused by the `#FFFFFF` face-hole cutout (strictly keeping inner cat-ear fur untouched);
  2. **Close open back/underside of `group_head_010`** (`head_skull_back_cap`, skin MToon1) so upward camera angles never peer inside an open skull;
  3. **Fill hollow midriff/waist cutouts** (`body_midriff_skin`, closed quad-ring torso fitted behind front belts/waistband and inside back bodice/bow, with subtle navel shadow & matching skin MToon1).
- Re-register `work/character.blend` under `work_character_blend` before Stage 5.

## 6. Non-Destructive Material Hot-Swap After Rigging / Expressions (`blender/reapply_materials.py`)

When the user tweaks `material_groups` (`parts/groups.json`) or `material_styles.json` later—even after Stage 5 rigging and Stage 6 facial expressions/eyelid polish—never re-run assembly/rigging/expressions from scratch:

```bash
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender/reapply_materials.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --material-styles-json projects/<id>/work/material_styles.json \
  --groups-json projects/<id>/parts/groups.json \
  --textures-dir projects/<id>/textures \
  --out-vrm projects/<id>/exports/avatar_preview.vrm \
  --out-vrm-check-json projects/<id>/work/vrm_preview_check.json
```

- Preserves 100% of `AvatarArmature`, weights, SpringBones, colliders, Shape Keys, VRM expression binds, and Stage 4/6 bespoke materials (`eyelid_curtain_mtoon`, `eyelid_crease_mtoon`, `closed_lash_mtoon`, `face_skin_lid_cleanup`, `mouth_cavity_mtoon`, `oral_*`, `tongue_mtoon`, `head_skull_back_cap_mat`, `body_midriff_skin_mat`).
- Automatically recovers 4K PBR `MetallicRoughness` + `Normal` textures from `textures/texture_<tex_grp>_*.glb` whenever a group switches from MToon1 back to `pbr_gloss`, and routes `head`/`upper_skin`/`lower_skin` to soft skin MToon shading.
- In Web Studio, trigger via `POST /api/projects/<id>/materials/reapply` (Stage 4「热更新材质」or Stage 7「同步最新材质混搭到当前 VRM」).
