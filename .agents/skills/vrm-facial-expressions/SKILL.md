---
name: vrm-facial-expressions
description: Run Stage 6 VRM 1.0 facial expression authoring: manage the non-destructive backup chain (pre_eye_fix -> pre_expressions -> pre_eyelid_fix), optionally level recessed eye sclera behind curved irises (fix_eye_sclera.py), measure actual Tex_head bounds (respecting Stage 4 12-axis height/head scaling), generate 13 VRM 1.0 Shape Keys and binds using parabolic iris-centered curves and welded-graph Laplacian lip/eyelid fields with clean anime inner mouths, install smooth quad curtain eyelids + continuous moving double-eyelid creases (fix_eyelid_curtain.py, protecting cheek blush and open-eye arch curvature), verify via 4x4 + 6-view QA renders and binary GLB audit, and test interactively in Web Studio Tab 6 (?tab=expressions).
---
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Stage 6: 13 VRM 1.0 Facial Expressions, Eyelid Polish & Live Studio Test (`vrm-facial-expressions`)

Use this skill in Stage 6 (`6. 表情制作`, after `projects/<id>/work/character_vrm_ready.blend` has passed Stage 5 rigging, weight isolation, SpringBone physics setup, and Web Studio drag/motion verification).

## 1. Mandatory Pre-Edit Backup Chain & Dynamic Scale Awareness

Never iterate Shape Keys or eye fixes directly onto an unbacked `work/character_vrm_ready.blend`—repeated edits without restoring cleanly can compound displacements or corrupt geometry:

1. **Preserve strict non-destructive backups** across Stage 6 sub-steps:
   - Before pre-expression eye sclera leveling: `work/character_vrm_pre_eye_fix.blend` (`--backup-blend` on `blender/fix_eye_sclera.py`).
   - Before generating 13 expressions: `work/character_vrm_pre_expressions.blend` (refresh this if `fix_eye_sclera.py` modified `character_vrm_ready.blend`).
   - Before eyelid curtain & crease polish: `work/character_vrm_pre_eyelid_fix.blend` (`--backup-blend` / `--restore-backup` on `blender/fix_eyelid_curtain.py`).
2. **Never hardcode Stage 6 world Z thresholds**: Stage 4 (`4. 贴图与比例`) supports free body scaling and 3-axis head scaling (`scale_x`, `scale_y`, `scale_z`). Always measure current `Tex_head` head height, iris bounding boxes, and blink displacement bounds before tuning `blender/expressions_vrm.py`, never disturbing bones, `SpringBone`, colliders, or body/hair MToon materials.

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

## 6. Eye Sclera Leveling, Smooth Curtain Eyelids & Moving Double-Eyelid Creases

For full implementation details, geometry/MToon invariants, and edge-case rules, see [references/eye-eyelid-polish.md](references/eye-eyelid-polish.md).

1. **Pre-expression eye sclera leveling (`blender/fix_eye_sclera.py`)**:
   - Inspect left/right 3/4 oblique views before authoring blink keys. If eye sclera sits recessed behind the curved iris (`head__tripo_part_9`/`37` vs `97`/`96`), level it forward (`0.6 mm` clearance behind the fitted iris plane with `+1.2 mm` local backface protection against iris center poke-through) and refresh `character_vrm_pre_expressions.blend`:
     ```bash
     /Applications/Blender.app/Contents/MacOS/Blender --background \
       --python blender/fix_eye_sclera.py -- \
       --blend projects/<id>/work/character_vrm_ready.blend \
       --backup-blend projects/<id>/work/character_vrm_pre_eye_fix.blend \
       --out-qa-before projects/<id>/work/qa_eye_before.png \
       --out-qa-after projects/<id>/work/qa_eye_after.png
     ```
2. **Smooth quad curtain eyelids & moving creases (`blender/fix_eyelid_curtain.py`)**:
   - Coarse Tripo upper-lid triangles warp painted double-eyelid creases into waves and smear baked open-eye rim shadow when closed, while static creases/3D crease fragments linger high near the eye socket at `blink = 0.50`.
   - Run `blender/fix_eyelid_curtain.py` (default `--crease-style moving_crease`; use `--crease-style clean` for minimal pure-skin closed lids) to sync `Mtoon1ShadeMultiplyTexture`, install `28×16` opaque smooth curtain eyelids (`head__eyelid_curtain_{l,r}`), softly erase static face creases (strictly gated above lower-eyelid/cheek blush and below eyebrows), park coarse 3D crease fragments, and build `28×4` smooth moving crease ribbons (`head__eyelid_crease_{l,r}`) with a gentle anti-"catfish-whisker" open-eye arch:
     ```bash
     /Applications/Blender.app/Contents/MacOS/Blender --background \
       --python blender/fix_eyelid_curtain.py -- \
       --blend projects/<id>/work/character_vrm_ready.blend \
       --backup-blend projects/<id>/work/character_vrm_pre_eyelid_fix.blend \
       --restore-backup \
       --crease-style moving_crease \
       --out-vrm projects/<id>/exports/avatar_preview.vrm \
       --out-vrm-check-json projects/<id>/work/vrm_preview_check.json \
       --out-qa-before projects/<id>/work/qa_eyelid_before.png \
       --out-qa-after projects/<id>/work/qa_eyelid_after.png
     ```

## 7. Authoring, Binary Audit & Live Web Studio QA (`web/stage_vrm_pipeline.js`, `web/vrm_preview.js`)

Run `blender/expressions_vrm.py` to generate the 13 VRM 1.0 preset binds (`aa`, `ih`, `ou`, `ee`, `oh`, `blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`, `surprised`, `angry`, `sad`), export `exports/avatar_preview.vrm`, write `work/vrm_preview_check.json`, and render the 4×4 close-up sheet (`work/expressions_13_grid.png`):

```bash
cp projects/<id>/work/character_vrm_pre_expressions.blend projects/<id>/work/character_vrm_ready.blend && \
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python blender/expressions_vrm.py -- \
  --blend projects/<id>/work/character_vrm_ready.blend \
  --out-vrm projects/<id>/exports/avatar_preview.vrm \
  --out-vrm-check-json projects/<id>/work/vrm_preview_check.json \
  --out-qa-image projects/<id>/work/expressions_13_grid.png
```

After running `blender/fix_eyelid_curtain.py`, inspect `work/qa_eyelid_after.png` (6 panels), register `work_character_vrm_ready` and `export_avatar_preview`, and verify live in Web Studio Tab 6 (`http://127.0.0.1:8790/?project=<id>&tab=expressions`):
- **`Basis` (`正面特写`)**: Gentle, broad, symmetric open-eye crease arch over iris (zero steep outer bend or drooping corner tail), zero faint remnant line above it, and **smooth cheek blush directly under both eyes** (zero sawtooth boundary).
- **`blink = 0.50` (`正面特写`)**: Zero high-socket ghost crease; moving crease glides smoothly right above descending upper lashes.
- **`blink = 1.00` (`正面特写` & `左 45°`)** and **`relaxed = 1.00`**: Flush closed lash lines, zero texture stretching, zero gray rim smear, zero eyeball/sclera poke-through.
- **`happy = 1.00` (`正面特写`)**: Unbroken smiling `^ ^` lash arcs, matching upward moving creases, zero inner-corner dots.
- **Vowels & Mouth (`微仰角检视` & `正面特写`)**: `aa = 1.00`, `oh = 1.00`, `ou = 1.00`, auto-blink, and vowel lip-sync loop (`A/I/U/E/O`) with luminous red-rose oral interior, zero white palate spots, intact expressions/springs/colliders, and zero console/HTTP errors.
