<!-- SPDX-License-Identifier: Apache-2.0 -->

# Eye Sclera Leveling, Smooth Curtain Eyelids & Moving Crease Polish

Reference guide for resolving the four recurring eye, eyelid, crease, and cheek-blush defects on AI-generated / Tripo 3D anime characters after (or right alongside) `blender/expressions_vrm.py` in Stage 6.

---

## 1. Pre-Expression Eye Sclera Step Fix (`blender/fix_eye_sclera.py`)

### Symptom
Front views look fine, but 3/4 oblique views (`左 45°` / `右 45°`) reveal a noticeable recessed step or pocket where the sclera (`head__tripo_part_9` / `head__tripo_part_37`) sits several millimeters behind the curved iris (`head__tripo_part_97` / `head__tripo_part_96`).

### Solution & Safeguards
1. Run **before** `expressions_vrm.py` (using `--backup-blend` so `work/character_vrm_pre_eye_fix.blend` is preserved on first run, and use `--restore-backup` if tuning parameters):
   ```bash
   /Applications/Blender.app/Contents/MacOS/Blender --background \
     --python blender/fix_eye_sclera.py -- \
     --blend projects/<id>/work/character_vrm_ready.blend \
     --backup-blend projects/<id>/work/character_vrm_pre_eye_fix.blend \
     --out-qa-before projects/<id>/work/qa_eye_before.png \
     --out-qa-after projects/<id>/work/qa_eye_after.png
   ```
2. **Plane fit + local backface guard**:
   - Fits a smooth tilted iris plane `y = c0 + c1*(x - cx) + c2*(z - cz)` and pulls recessed sclera forward (`avg_ny <= -0.45`) to `0.6 mm` behind the iris plane (`--clearance-mm 0.6`).
   - Hard backface depth guard clamps `y_target >= local_iris_back + 0.0012` (`+1.2 mm` behind nearest actual iris vertices) so the sclera **never pokes through the curved iris center**.
3. If `work/character_vrm_ready.blend` is leveled here, refresh `work/character_vrm_pre_expressions.blend` from it before running `blender/expressions_vrm.py`.

---

## 2. Smooth Quad Curtain Eyelids & MToon Shade Sync (`blender/fix_eyelid_curtain.py`)

### Symptoms
1. **Wavy / zig-zag upper eyelids on close**: Coarse diagonal Tripo upper-lid triangles drop unevenly during `blink` (`-11 mm` to `-27 mm` jumps across adjacent vertices), warping painted double-eyelid creases into zig-zag waves.
2. **Gray-brown smeared rim band above closed lashes**: Open-eye upper rims contain baked ~`1–2 mm` dark eyelash / socket ambient shadow that stretches into a `10–15 mm` muddy curtain when closed.
3. **Hidden shade-texture bleed**: Replacing `Mtoon1BaseColorTexture.Image` alone leaves `Mtoon1ShadeMultiplyTexture.Image` pointing to the uncleaned original `tripo_base_color_*` image, causing dark gray bleed in shadow areas.

### Solution & Architecture (`blender/fix_eyelid_curtain.py`)
Run on the authored `character_vrm_ready.blend` (always back up / restore `work/character_vrm_pre_eyelid_fix.blend`):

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

Key engineering invariants inside `fix_eyelid_curtain.py`:
1. **Dual MToon Texture Sync (`_assign_mtoon_base_and_shade_image`)**:
   - Always update BOTH shader nodes (`Mtoon1BaseColorTexture.Image`, `Mtoon1ShadeMultiplyTexture.Image`) AND Blender VRM Add-on properties (`mat.vrm_addon_extension.mtoon1.pbr_metallic_roughness.base_color_texture.index.source` and `...mtoon.shade_multiply_texture.index.source`), clearing `NormalTexture` on flat/smooth curtain & crease addons (`clear_normal=True`).
2. **Calm Upper-Lid Skin (`_calm_skin_upper_eyelids`)**:
   - Replaces coarse Tripo upper-lid vertex drops on `skin_obj` (`blink`, `blinkLeft`, `blinkRight`, `happy`, `relaxed`) with a tiny smooth micro-settle (`-1.8 mm` / `-1.2 mm` / `-0.5 mm`), strictly leaving lower-eyelid and mouth/cheek vertices untouched.
3. **Smooth `28×16` Quad Curtain Eyelids (`head__eyelid_curtain_l`/`r`)**:
   - Samples clean forehead skin color above both eyes (`skin_rgb`) to generate a packed `256×256` `sRGB` image (`eyelid_curtain_skin_tex`) with pure sampled skin above `v >= 0.25` and subtle warm rosy shading near the bottom lash line (`v -> 0`), using `Alpha Mode = OPAQUE` (avoids Three.js transparent sorting artifacts with hair bangs).
   - **`Basis` (open eye)**: BVH-raycasts `skin_obj` and parks cleanly behind the skin rim (`+2.4–3.0 mm` in `+Y`, completely invisible when open).
   - **Closed poses (`blink`, `blinkLeft`/`Right`, `happy`, `relaxed`)**:
     - Tracks `head__closed_lash_{l,r}` down to `z_lash - bot_margin` (`1.4 mm` for `blink`/`relaxed`, **`3.6 mm` for `happy`** so inner smile corners leave zero gap into the dark socket!).
     - Clamps depth behind the closed lash ribbon (`y >= y_lash + 0.50 mm` smoothly blended over `dz_above_lash <= 4.0 mm`) so black closed lashes always render crisply in front.
     - Tucks open-eye sclera/lash meshes (`head__tripo_part_9`/`37`) back **`+6.0 mm` in `+Y`** in closed poses so open eye corners never poke through `happy` or outer corners.

---

## 3. Static Crease Erasure & Cheek-Blush / Eyebrow Red-Line Protection

When using continuous moving double-eyelid creases (`moving_crease`), the old static crease painted onto `skin_obj`'s UV texture must be softly erased so no ghost crease remains frozen up high during half-blink (`blink = 0.50`).

### Pitfall Avoided: Lower-Lid / Cheek Blush Sawtooth Cutoff
- Checking only eye bounding-box `z_min` catches ~120 lower-eyelid / upper-cheek triangles, painting flat forehead skin across the upper cheek blush and carving an abrupt sawtooth line right beneath both eyes!

### Mandatory Guardrails (`_erase_static_skin_crease_texture`)
1. **Strict Polygon Lower Bound**: After assigning `side_idx` (`left` / `right`), skip any polygon with `poly_z_max < z_upper(poly_x) - 0.0035` (`3.5 mm` below the eye's actual upper rim curve at that X).
2. **Per-Pixel Lower Smooth Gate (`wz_lo`)**:
   - Compute `z_above = wz_px - z_upper(wx_px)`.
   - Fade out downward via `tz_lo = clip((z_above + 0.0030) / 0.0020, 0, 1)` -> `wz = wz * wz_lo`. Zero cheek-blush or lower-lid pixels are ever touched.
3. **Upper Eyebrow Guard**: Fade out upward across `z_above ∈ [7.2 mm, 10.2 mm]` and hard-clamp `wz = 0` at `wz_px >= z_brow_min - 4.5 mm`.
4. **Column-Wise Forehead Tone Preservation**: Sample clean skin RGB per X column right above `z_upper(x) + 9.5 mm` and horizontally smooth before blending over UV triangle pixel boxes (with `+2 px` seam padding).

---

## 4. Crease Modes (`moving_crease` vs `clean`) & Anti-Whisker Open-Eye Arch

### Mode A: `--crease-style moving_crease` (Recommended Default)
1. **Park Static 3D Crease Fragments (`_find_upper_crease_meshes`, `_park_upper_crease_meshes_permanently`)**:
   - Auto-detect small `Tex_head` meshes sitting between mid-eye and `z_brow_min - 4 mm` that do **not** have a `blink` key (e.g., `head__tripo_part_108/109/133/135/136/137`; verify solid `skin_obj` exists behind them) and shift them `+8.0 mm` in `+Y` across `Basis` and all shape keys.
   - Do **not** include iris (`part_96/97`) or highlight/lower-lash (`part_112/125/126/127/129/130`) meshes (they carry `blink` keys and sit lower).
2. **Build Smooth Moving Double-Eyelid Crease Ribbons (`head__eyelid_crease_{l,r}`)**:
   - `28×4` quad grid with dedicated `eyelid_crease_mtoon` material (`256×64` packed `sRGB` Gaussian crease line centered at `v = 0.5`, `(r0*0.80, g0*0.61, b0*0.63)` tapering smoothly to exact `skin_rgb` at all 4 UV edges, `Alpha Mode = OPAQUE`).
   - Clamp `np.maximum(0.0, np.sin(...))` before fractional powers to prevent `NaN` border pixels.
   - **Gentle Anti-"Catfish-Whisker" Open-Eye Arch**:
     - Inset horizontally from the lash span (`11%` inner, `9%` outer) so tails never droop outward past the eye.
     - Never follow jagged Tripo boundary peaks (`v715`-style local spikes create sharp outer kinks). Fit a broad, gentle quadratic arch centered over the iris (`peak_u = 0.48`, `z_peak = percentile(z_up_c, 92) + 2.4 mm`, drops `6.8 mm` inner / `5.6 mm` outer), enforce floor `z_up_c + 1.8 mm`, and smooth 3 passes.
   - **Full Expression Tracking**:
     - Closed keys (`blink`, `blinkLeft`/`Right`, `happy`, `relaxed`): BVH-raycast `curtain_obj` in that closed shape key along `z_lash + 2.4 mm * (0.45 + 0.55 * sin^0.5)`, hovering `0.12–0.35 mm` cleanly in front of the curtain.
     - Open emotion keys (`surprised`, `angry`, `sad`): track brow/lid tilts over `bvh_basis`.
     - Register all shape keys onto `AvatarArmature`'s `vrm1.expressions.preset`.

### Mode B: `--crease-style clean` (Optional Minimal Pure-Skin Closed Lids)
- Leaves open-eye 3D crease fragments and face texture untouched in `Basis`; extends the BVH-raycasted curtain up to `min(z_upper + 9.8 mm, z_brow_min - 4.5 mm)` in closed poses and tucks 3D crease fragments (`_tuck_upper_crease_meshes`) behind the curtain only when closed (`--crease-style soft_crease` adds a faint static closed-lid fold onto that curtain).

---

## 5. Mandatory 6-View QA & Live Web Studio Verification

Inspect all 6 panels in `work/qa_eyelid_after.png` AND verify live in Web Studio (`http://127.0.0.1:8790/?project=<id>&tab=expressions`):
1. **`Basis` (`blink=0.00`, `正面特写`)**: Gentle symmetric open double-eyelid arch centered over the iris, zero faint ghost line above it, and silky smooth cheek blush directly under both eyes (zero sawtooth edge).
2. **`Half-Blink` (`blink=0.50`, `正面特写`)**: Zero lingering crease left up high near the open socket; moving crease tracks smoothly `~2.5–3 mm` above the descending upper eyelash.
3. **`Full-Blink` (`blink=1.00`, `正面特写` & `左 45°`)**: Smooth pure skin above, delicate moving crease hugging closed lashes, zero gray rim smear, zero eyeball poke-through or side gaps.
4. **`Happy` (`happy=1.00`, `正面特写`)**: Clean unbroken `^ ^` smiling lash line, upward-curving moving crease, zero inner-corner dots.
5. **`Relaxed` (`relaxed=1.00`, `正面特写`)**: Smooth relaxed closed eyelid.
6. Register `work_character_vrm_ready` and `export_avatar_preview`, and confirm `work/vrm_preview_check.json` reports intact expressions (`>= 13`), SpringBones, colliders, and MToon materials with zero browser console/HTTP errors.
