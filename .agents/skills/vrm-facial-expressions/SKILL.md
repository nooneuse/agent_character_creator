---
name: vrm-facial-expressions
description: Run Stage 6 VRM 1.0 facial expression authoring: back up work/character_vrm_ready.blend, classify head sub-meshes (separating eyelid_crease from upper_lash), generate 13 VRM 1.0 Shape Keys and binds using smooth parabolic iris-centered eye curves (flush lash clearance + watertight lid overlap) and welded-graph Laplacian lip/eyelid fields (cosine-arch vowel roundness, zero stretched face strips), replace dark inner-mouth textures with clean luminous anime MToon materials, verify via 4x4 QA grid + binary GLB inspection, and test interactively in the Web Studio VRM expression & lip-sync panel across front and upward-tilted angles.
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 6: 13 VRM 1.0 Facial Expressions, Clean Oral Cavity & Live Studio Test (`vrm-facial-expressions`)

Use this skill after Stage 5 (`projects/<id>/work/character_vrm_ready.blend` has passed bone alignment, weight isolation, SpringBone physics setup, and Web Studio motion/drag verification).

## 1. Mandatory Pre-Edit Backup & Existing Rig/Physics Preservation

Never author or iterate Shape Keys directly onto an unbacked `work/character_vrm_ready.blend`—repeated edits without resetting to Basis can compound displacements or contaminate vertex data:

1. **Create clean pre-expression backup first** (if not already present):
   ```bash
   cp projects/<id>/work/character_vrm_ready.blend projects/<id>/work/character_vrm_pre_expressions.blend
   ```
2. **Every iteration restores cleanly from `character_vrm_pre_expressions.blend`** before invoking `blender/expressions_vrm.py` (never disturb bones, `SpringBone`, colliders, or body/hair MToon materials).

## 2. Head Sub-Mesh Semantic Classification (`_classify_head_meshes`)

Auto-classify all `head` meshes (`acc_texture_group == "head"`) from evaluated world bounding boxes and vertex counts:

- **`skin`**: Largest non-cap face mesh (holds eyelids, nose, cheeks, outer lips, and inner oral pocket).
- **`eyelid_crease_{l,r}`** (`min_z >= 1.370`, `vertices < 200`): Upper eyelid crease strip. **Must be split out of `upper_lash`** so half-blinks (`blink = 0.5`) and closed eyes never display two diverging black lines.
- **`upper_lash_{l,r}`**: Main thick upper lash strip (`min_z >= 1.353`, `max_z >= 1.378`, `dx >= 0.032`).
- **`lower_lash_{l,r}`**: Lower eyelash accent strips (`max_z <= 1.354`, `min_z <= 1.351`, `dx >= 0.012`).
- **`brow_{l,r}`**: High eyebrow pieces (`min_z >= 1.390`, `|cx| > 0.010`).
- **`eye_{l,r}`**: Iris, sclera, and eye highlight overlays inside the eye socket.
- **`mouth_upper`, `mouth_lower`, `tongue`**: Pre-existing 3D inner mouth plates and tongue centered near `x = 0`.

## 3. Synced Watertight Eyelids & Flush Lashes (`_make_parabolic_eye_fns`, `_eye_blink_displacement`)

On segmented head shells with UV seams, raw `bmesh` `e.is_boundary` edges include internal UV-island boundaries above and below the eye—binning them creates a sawtooth curve that warps closed lashes into a jagged `W` shape. Always drive eyelids and lashes from **smooth analytic geometry + topological graph fields**:

1. **Iris-centered parabolic rim curves (`u_rim(x)`, `l_rim(x)`)**:
   - Center `eye_cx` and half-width `eye_hw` on the actual **iris bounding box** (`eye_{l,r}`), not the wide wing-extended `upper_lash` bbox.
2. **Welded-graph Laplacian eyelid field (`eye_lid_sign`)**:
   - Weld coincident UV-split vertices at `0.05 mm` precision to recover true topological skin connectivity, pin `+1.0` at `p.z >= mid_z + 0.0020` and `-1.0` at `p.z <= mid_z - 0.0020`, and relax corner vertices with Jacobi iterations.
3. **100% synced lash translation + watertight overlap + flush upward-view clearance**:
   - **Never scale total downward lash displacement** (doing `dz * 0.72` detaches lashes `~7–11 mm` above the skin rim during blinks!). Instead apply full rigid shift `seam_z - lash_mid_z` minus local ribbon flattening (`-0.60 * (p.z - lash_mid_z)`).
   - Use a **flat-top `1.0` horizontal plateau** (`|dx_n| <= 0.95`) on upper/lower skin lids plus `±1.0 mm` overlap across `seam_z` so closed eyes never leave corner gaps or iris bleed.
   - Keep `upper_lash` forward offset flush (`lash_dy = -0.0020` to `-0.0024` m, skin `dy = +0.0004` to `+0.0005` m) so upward-tilted cameras see zero floating gap between lashes and closed eyelids.
   - **`happy` (`override_blink = "block"`)**: Use a gentle anime crescent (`mid_rim + 0.0005 - 0.0052 * dx_n^2`), bring lower lid + upper cheek up to `seam_z`, and tuck `eyelid_crease` + `lower_lash` behind closed skin so zero secondary dark seam shows underneath. Set `override_blink = "block"` on `happy` and `relaxed` to prevent auto-blink jitter.

## 4. Topological Lip Separation & Round Vowels (`mouth_lip_sign`, `_mouth_arch`)

Character face shells from 3D generators often have upper and lower lip rims that overlap slightly in world Z (`~0.3 mm`) around a pre-cut oral pocket, connecting ONLY at mouth corners (`|x| ≈ 10 mm`):

1. **Topological Laplace lip split (`mouth_lip_sign`)**:
   - Never separate upper/lower lips with a flat Z-plane cutoff (slices inward lip turns and creates 100+ vertically stretched "囧" skin strips when `aa = 1.0`).
   - Solve `mouth_lip_sign ∈ [-1.0, +1.0]` on the spatial-welded face graph, pinning upper/lower inner/outer lip walls and zeroing corners outside `|x| >= 16.5 mm`.
   - Enforce automated QA gate **`Mouth stretched faces (aa=1.0) <= 2`**.
2. **Cosine-arch lip profiles (`_mouth_arch`)**:
   - Match horizontal opening falloff radius directly to real mouth half-width (`10.2–13.5 mm`), broadening smoothly below the lip (`chin_mix`) so chin shading stays seamless:
     - `aa`: deep U-curved lower lip (`dn_dz = -0.0135`, `dn_r = 0.0112`, `dn_p = 1.45`).
     - `oh` / `ou` / `surprised`: inward mouth-corner narrowing (`width_mul = 0.74 / 0.62 / 0.76`) with arched top & bottom lips for crisp round `O`/`o` ovals rather than flat-edged boxes.

## 5. Luminous Anime Inner Mouth & Palate Slot (`_tint_inner_mouth_materials`)

Closed-mouth baked textures often bake dark shadows into oral pockets and leave unprojected bright white spots deep on the upper palate:

1. **Strip dark baked textures on inner oral cavity & tongue**: Set `base_color_texture.index.source = None` and `shade_multiply_texture.index.source = None`, using luminous anime MToon colors (`gi_equalization_factor = 0.95`, `shading_shift_factor = -0.35`, `mouth_upper/lower` rose-coral `(0.70, 0.26, 0.31)`, `tongue` strawberry-pink `(0.96, 0.54, 0.60)`).
2. **Dedicated `mouth_cavity_mtoon` slot on `skin`**: Copy the head MToon material onto a new `mouth_cavity_mtoon` slot and assign it strictly to interior oral polygons (using tight bounds `|cx| < 0.0155`, `1.3075 < cz < 1.3345`, `-0.1315 < cy < -0.090` and normal guard `nw.y > -0.30` / `nw.y > 0.35` near front lips) so **outer chin/jaw triangles stay 100% untouched** while upward-tilted views show zero white palate patches.

## 6. Authoring, Binary Audit & Live Web Studio QA (`web/vrm_preview.js`)

Run `blender/expressions_vrm.py` to generate all 13 VRM 1.0 preset binds (`aa`, `ih`, `ou`, `ee`, `oh`, `blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`, `surprised`, `angry`, `sad`), export `exports/avatar_preview.vrm`, write `vrm_preview_check.json`, and render the 4×4 close-up sheet (`stage6_qa/expressions_13_grid.png`):

```bash
cp projects/<id>/work/character_vrm_pre_expressions.blend projects/<id>/work/character_vrm_ready.blend && \
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender/expressions_vrm.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --out-vrm projects/<id>/exports/avatar_preview.vrm \
  --out-vrm-check-json <qa_dir>/vrm_preview_check.json \
  --out-qa-image <qa_dir>/expressions_13_grid.png
```

Register updated `work_character_vrm_ready` and `export_avatar_preview`, then verify live in Web Studio (`http://127.0.0.1:8788/?project=<id>&tab=vrm`):
- Inspect **both front and upward-tilted camera angles** across `blink = 0.50` / `1.00`, `happy = 1.00`, `aa = 1.00`, `oh = 1.00`, auto-blink, and the vowel lip-sync loop (`A/I/U/E/O`), checking `#vrmMetaSummary` reports `表情：13` with zero console/page errors.
